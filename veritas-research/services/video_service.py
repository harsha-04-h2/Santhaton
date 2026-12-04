"""Local video misinformation preprocessing: FFmpeg audio extraction, Faster-Whisper INT8, OpenCV frames, and EasyOCR."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import wave
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, List, Optional, Tuple

import cv2
import imageio_ffmpeg
import numpy as np
import httpx

from config import Settings
from schemas import TranscriptSegment, VideoAnalysisResult, VideoCaptionFrame

logger = logging.getLogger(__name__)

ALLOWED_VIDEO_EXTENSIONS = {".mp4", ".mov", ".webm"}
ALLOWED_VIDEO_CONTENT_TYPES = {
    "video/mp4",
    "video/quicktime",
    "video/webm",
    "application/octet-stream",
}

_WHISPER_LOCK = threading.Lock()
_WHISPER_MODELS: dict[Tuple[str, str, str], Any] = {}

_OCR_LOCK = threading.Lock()
_OCR_READER: Any = None


def _get_ffmpeg_binary() -> str:
    system_ffmpeg = shutil.which("ffmpeg")
    if system_ffmpeg:
        return system_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def _get_whisper_model(size: str, device: str, compute_type: str) -> Any:
    key = (size, device, compute_type)
    with _WHISPER_LOCK:
        if key not in _WHISPER_MODELS:
            from faster_whisper import WhisperModel

            logger.info(
                "Loading Faster-Whisper model=%s device=%s compute_type=%s",
                size,
                device,
                compute_type,
            )
            _WHISPER_MODELS[key] = WhisperModel(
                size, device=device, compute_type=compute_type
            )
        return _WHISPER_MODELS[key]


def _get_easyocr_reader() -> Any:
    global _OCR_READER
    with _OCR_LOCK:
        if _OCR_READER is None:
            import easyocr

            logger.info("Loading EasyOCR reader (CPU mode)")
            _OCR_READER = easyocr.Reader(["en"], gpu=False, verbose=False)
        return _OCR_READER


def _normalize_ocr_text(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-zA-Z0-9\s.,:%$'-]", " ", text)).strip()


def _is_near_duplicate(candidate: str, existing: List[str]) -> bool:
    cand_low = candidate.lower()
    for prev in existing:
        prev_low = prev.lower()
        if cand_low == prev_low or cand_low in prev_low:
            return True
        if SequenceMatcher(None, cand_low, prev_low).ratio() >= 0.84:
            return True
    return False


def _probe_video_duration_seconds(video_path: str) -> float:
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise ValueError("Unable to open uploaded video file; file may be corrupted or unsupported.")
    try:
        fps = cap.get(cv2.CAP_PROP_FPS) or 0.0
        frame_count = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0.0
        if fps > 0 and frame_count > 0:
            return float(frame_count / fps)
        return 0.0
    finally:
        cap.release()


def _extract_audio_with_ffmpeg(video_path: str, wav_path: str) -> Tuple[bool, Optional[str]]:
    """
    Extract 16kHz mono PCM audio using FFmpeg.
    Returns (has_audio, warning_or_none).
    """
    ffmpeg_exe = _get_ffmpeg_binary()
    cmd = [
        ffmpeg_exe,
        "-y",
        "-i",
        video_path,
        "-vn",
        "-acodec",
        "pcm_s16le",
        "-ar",
        "16000",
        "-ac",
        "1",
        wav_path,
    ]
    proc = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=60,
    )
    stderr_low = (proc.stderr or "").lower()
    if "does not contain any stream" in stderr_low or "no audio" in stderr_low:
        return False, "Video contains no audio stream; proceeding with visual OCR only."
    if proc.returncode != 0:
        if not os.path.exists(wav_path) or os.path.getsize(wav_path) < 1024:
            return False, "Could not extract audio stream from video; proceeding with visual OCR only."
    if not os.path.exists(wav_path) or os.path.getsize(wav_path) < 1024:
        return False, "Extracted audio track is empty; proceeding with visual OCR only."
    return True, None


def _load_pcm16_wav(wav_path: str) -> np.ndarray:
    """Load 16kHz mono PCM16 WAV into float32 array in [-1, 1] without PyAV."""
    with wave.open(wav_path, "rb") as wf:
        raw = wf.readframes(wf.getnframes())
    if not raw:
        return np.zeros(0, dtype=np.float32)
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def _transcribe_wav_sync(
    wav_path: str, model_size: str, device: str, compute_type: str
) -> Tuple[str, List[TranscriptSegment]]:
    audio_arr = _load_pcm16_wav(wav_path)
    if audio_arr.size == 0:
        return "", []
    model = _get_whisper_model(model_size, device, compute_type)
    segments_iter, _ = model.transcribe(
        audio_arr,
        beam_size=1,
        vad_filter=True,
    )
    segments: List[TranscriptSegment] = []
    texts: List[str] = []
    for seg in segments_iter:
        txt = (seg.text or "").strip()
        if not txt:
            continue
        segments.append(
            TranscriptSegment(
                start_seconds=round(float(seg.start), 2),
                end_seconds=round(float(seg.end), 2),
                text=txt,
            )
        )
        texts.append(txt)
    return " ".join(texts).strip(), segments


def _extract_frames_and_ocr_sync(
    video_path: str, interval_seconds: float, max_duration: int
) -> Tuple[List[str], List[VideoCaptionFrame], Optional[str]]:
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        return [], [], "Could not open video for frame extraction."

    sampled_frames: List[Tuple[float, Any]] = []
    try:
        fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
        total_frames = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0.0
        duration = (total_frames / fps) if (fps > 0 and total_frames > 0) else float(max_duration)
        duration = min(duration, float(max_duration))

        t = 0.0
        while t <= duration + 0.01:
            cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000.0)
            ok, frame = cap.read()
            if not ok or frame is None:
                break
            sampled_frames.append((round(t, 2), frame))
            t += interval_seconds
            if len(sampled_frames) >= 15:
                break
    finally:
        cap.release()

    if not sampled_frames:
        return [], [], "No frames could be extracted from video."

    try:
        reader = _get_easyocr_reader()
    except Exception as exc:
        logger.warning("EasyOCR unavailable: %s", exc)
        return [], [], f"OCR skipped: {exc}"

    deduped_captions: List[str] = []
    caption_frames: List[VideoCaptionFrame] = []

    for ts, frame in sampled_frames:
        try:
            results = reader.readtext(frame)
        except Exception as exc:
            logger.warning("OCR failed at %.2fs: %s", ts, exc)
            continue

        frame_texts: List[str] = []
        for _, raw_text, conf in results:
            if float(conf) < 0.35:
                continue
            cleaned = _normalize_ocr_text(str(raw_text))
            if len(cleaned) < 3 or cleaned.isdigit():
                continue
            frame_texts.append(cleaned)
            if not _is_near_duplicate(cleaned, deduped_captions):
                deduped_captions.append(cleaned)

        if frame_texts:
            caption_frames.append(VideoCaptionFrame(timestamp_seconds=ts, texts=frame_texts))

    return deduped_captions, caption_frames, None


async def _transcribe_scribe(wav_path: str, settings: Settings) -> Tuple[str, List[TranscriptSegment]]:
    if not settings.elevenlabs_api_key.strip():
        raise ValueError("ELEVENLABS_API_KEY is required for video speech transcription.")
    async with httpx.AsyncClient(timeout=60) as client:
        with open(wav_path, "rb") as audio:
            response = await client.post(
                "https://api.elevenlabs.io/v1/speech-to-text",
                headers={"xi-api-key": settings.elevenlabs_api_key},
                data={"model_id": settings.elevenlabs_stt_model, "timestamps_granularity": "word"},
                files={"file": ("audio.wav", audio, "audio/wav")},
            )
        response.raise_for_status()
        body = response.json()
    transcript = body.get("text")
    if not isinstance(transcript, str):
        raise ValueError("Scribe returned no valid transcript.")
    segments = [TranscriptSegment(start_seconds=w["start"], end_seconds=w["end"], text=w["text"])
                for w in body.get("words", []) if w.get("type") == "word"
                and w.get("start") is not None and w.get("end") is not None]
    return transcript.strip(), segments


class VideoService:
    """Validates uploaded video files, extracts speech + OCR text locally, and cleans up temp files."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @staticmethod
    def validate_upload_metadata(filename: str, content_type: Optional[str]) -> str:
        ext = Path(filename or "").suffix.lower()
        if ext not in ALLOWED_VIDEO_EXTENSIONS:
            raise ValueError(
                f"Unsupported video format '{ext or 'unknown'}'. Allowed formats: .mp4, .mov, .webm."
            )
        if content_type and content_type.lower() not in ALLOWED_VIDEO_CONTENT_TYPES:
            raise ValueError(
                f"Unsupported video content type '{content_type}'. Allowed: MP4, MOV, WebM."
            )
        return ext

    async def process_video_bytes(
        self, *, filename: str, content_type: Optional[str], data: bytes
    ) -> VideoAnalysisResult:
        ext = self.validate_upload_metadata(filename, content_type)
        max_bytes = self.settings.max_video_upload_mb * 1024 * 1024
        if not data:
            raise ValueError("Uploaded video file is empty.")
        if len(data) > max_bytes:
            raise ValueError(
                f"Uploaded video exceeds maximum size of {self.settings.max_video_upload_mb} MB."
            )

        warnings: List[str] = []
        with tempfile.TemporaryDirectory(prefix="veritas_vid_") as tmpdir:
            video_path = os.path.join(tmpdir, f"input{ext}")
            wav_path = os.path.join(tmpdir, "audio.wav")

            with open(video_path, "wb") as f:
                f.write(data)

            duration = await asyncio.to_thread(_probe_video_duration_seconds, video_path)
            if not 0 < duration <= self.settings.max_video_duration_seconds:
                raise ValueError(
                    f"Video duration ({duration:.1f}s) exceeds the {self.settings.max_video_duration_seconds}s MVP limit."
                )

            # 1. Prioritize speech transcription (FFmpeg + Faster-Whisper CPU INT8)
            has_audio, audio_warn = await asyncio.to_thread(
                _extract_audio_with_ffmpeg, video_path, wav_path
            )
            if audio_warn:
                warnings.append(audio_warn)

            transcript = ""
            segments: List[TranscriptSegment] = []
            if has_audio:
                transcript, segments = await _transcribe_scribe(wav_path, self.settings)

            # 2. Extract frames every 5s and run EasyOCR
            captions: List[str] = []
            caption_frames: List[VideoCaptionFrame] = []
            if self.settings.video_ocr_enabled:
                captions, caption_frames, ocr_warn = await asyncio.to_thread(
                    _extract_frames_and_ocr_sync,
                    video_path,
                    self.settings.video_frame_interval_seconds,
                    self.settings.max_video_duration_seconds,
                )
                if ocr_warn:
                    warnings.append(ocr_warn)

            # 3. Combine transcription and extracted visual text
            parts: List[str] = []
            if transcript:
                parts.append(f"Spoken Transcript:\n{transcript}")
            if captions:
                parts.append("On-Screen Captions & Headlines:\n" + "\n".join(f"- {c}" for c in captions))
            combined_text = "\n\n".join(parts).strip()

            if not combined_text:
                raise ValueError(
                    "No speech or readable on-screen text could be extracted from the uploaded video."
                )

            return VideoAnalysisResult(
                filename=filename,
                duration_seconds=round(duration, 2),
                has_audio=has_audio,
                transcript=transcript,
                transcript_segments=segments,
                extracted_captions=captions,
                caption_frames=caption_frames,
                combined_text=combined_text,
                warnings=warnings,
            )
