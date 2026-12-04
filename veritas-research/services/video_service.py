"""Cloud transcription for uploaded audio/video via the ElevenLabs Scribe API.

The original uploaded file is sent directly to Scribe — Scribe natively
supports common audio and video containers, so no local FFmpeg extraction,
Whisper model, OpenCV or EasyOCR is involved. Only if Scribe rejects the
container itself would a transcoding step be needed; that path is not
silently faked — the provider error is surfaced to the caller.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, List, Optional, Tuple

import httpx

from config import Settings
from schemas import TranscriptSegment, VideoAnalysisResult

logger = logging.getLogger(__name__)

SCRIBE_URL = "https://api.elevenlabs.io/v1/speech-to-text"

# Containers Scribe accepts directly for upload transcription.
ALLOWED_MEDIA_EXTENSIONS = {
    ".mp4", ".mov", ".webm", ".mkv", ".avi",  # video
    ".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".opus",  # audio
}
ALLOWED_MEDIA_CONTENT_TYPES = {
    "video/mp4", "video/quicktime", "video/webm", "video/x-matroska",
    "video/x-msvideo",
    "audio/mpeg", "audio/wav", "audio/x-wav", "audio/mp4", "audio/aac",
    "audio/ogg", "audio/flac", "audio/opus",
    "application/octet-stream",
}
# Backwards-compatible aliases (existing imports / tests).
ALLOWED_VIDEO_EXTENSIONS = ALLOWED_MEDIA_EXTENSIONS
ALLOWED_VIDEO_CONTENT_TYPES = ALLOWED_MEDIA_CONTENT_TYPES


def _group_words_into_segments(words: List[dict]) -> List[TranscriptSegment]:
    """Group Scribe word timestamps into readable segments (pause > 1s or 20 words)."""
    segments: List[TranscriptSegment] = []
    current: List[dict] = []

    def flush() -> None:
        if not current:
            return
        segments.append(
            TranscriptSegment(
                start_seconds=round(float(current[0]["start"]), 2),
                end_seconds=round(float(current[-1]["end"]), 2),
                text=" ".join(str(w["text"]) for w in current).strip(),
            )
        )
        current.clear()

    for word in words:
        if word.get("type") != "word":
            continue
        if word.get("start") is None or word.get("end") is None or not str(word.get("text", "")).strip():
            continue
        if current and (
            float(word["start"]) - float(current[-1]["end"]) > 1.0 or len(current) >= 20
        ):
            flush()
        current.append(word)
    flush()
    return segments


async def _transcribe_with_scribe(
    *, filename: str, content_type: Optional[str], data: bytes, settings: Settings
) -> Tuple[str, List[TranscriptSegment], float]:
    """POST the original media bytes to Scribe; return (transcript, segments, duration_s)."""
    api_key = settings.elevenlabs_api_key.strip()
    if not api_key:
        raise ValueError(
            "ELEVENLABS_API_KEY is not configured on the server; audio/video transcription is unavailable."
        )
    try:
        async with httpx.AsyncClient(timeout=settings.elevenlabs_timeout_seconds) as client:
            response = await client.post(
                SCRIBE_URL,
                headers={"xi-api-key": api_key},
                data={
                    "model_id": settings.elevenlabs_stt_model,
                    "timestamps_granularity": "word",
                },
                files={"file": (filename, data, content_type or "application/octet-stream")},
            )
        response.raise_for_status()
        body = response.json()
    except httpx.HTTPStatusError as exc:
        detail = ""
        try:
            detail = str(exc.response.json().get("detail", ""))[:300]
        except Exception:
            detail = exc.response.text[:300]
        raise ValueError(
            f"ElevenLabs Scribe rejected the upload (HTTP {exc.response.status_code}). {detail}".strip()
        ) from exc
    except httpx.HTTPError as exc:
        raise ValueError(f"ElevenLabs Scribe request failed: {exc}") from exc

    transcript = body.get("text")
    if not isinstance(transcript, str) or not transcript.strip():
        raise ValueError("Scribe returned no speech transcript for this file.")
    words = [w for w in body.get("words", []) if isinstance(w, dict)]
    segments = _group_words_into_segments(words)
    duration = 0.0
    word_ends = [float(w["end"]) for w in words if w.get("type") == "word" and w.get("end") is not None]
    if word_ends:
        duration = max(word_ends)
    return transcript.strip(), segments, duration


class VideoService:
    """Validates uploaded media and transcribes it directly with ElevenLabs Scribe."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @staticmethod
    def validate_upload_metadata(filename: str, content_type: Optional[str]) -> str:
        ext = Path(filename or "").suffix.lower()
        if ext not in ALLOWED_MEDIA_EXTENSIONS:
            raise ValueError(
                f"Unsupported media format '{ext or 'unknown'}'. Allowed formats: "
                + ", ".join(sorted(ALLOWED_MEDIA_EXTENSIONS))
                + "."
            )
        if content_type and content_type.lower() not in ALLOWED_MEDIA_CONTENT_TYPES:
            raise ValueError(
                f"Unsupported media content type '{content_type}'."
            )
        return ext

    async def process_video_bytes(
        self, *, filename: str, content_type: Optional[str], data: bytes
    ) -> VideoAnalysisResult:
        self.validate_upload_metadata(filename, content_type)
        max_bytes = self.settings.max_video_upload_mb * 1024 * 1024
        if not data:
            raise ValueError("Uploaded media file is empty.")
        if len(data) > max_bytes:
            raise ValueError(
                f"Uploaded media exceeds maximum size of {self.settings.max_video_upload_mb} MB."
            )

        transcript, segments, duration = await _transcribe_with_scribe(
            filename=filename or "upload.mp4",
            content_type=content_type,
            data=data,
            settings=self.settings,
        )
        if duration > self.settings.max_video_duration_seconds + 2:
            raise ValueError(
                f"Media duration (~{duration:.0f}s from transcript timestamps) exceeds the "
                f"{self.settings.max_video_duration_seconds}s MVP limit."
            )

        return VideoAnalysisResult(
            filename=filename,
            duration_seconds=round(duration, 2),
            has_audio=True,
            transcript=transcript,
            transcript_segments=segments,
            extracted_captions=[],
            caption_frames=[],
            combined_text=transcript,
            warnings=[
                "Transcribed directly with ElevenLabs Scribe from the uploaded file; "
                "on-screen text inside video frames is not extracted in cloud mode."
            ],
        )

    # Alias: audio uploads use the same direct-Scribe path.
    process_media_bytes = process_video_bytes
