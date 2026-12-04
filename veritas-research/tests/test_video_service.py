"""Unit and endpoint tests for local video misinformation analysis (FFmpeg, Whisper, OpenCV, EasyOCR)."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from config import Settings
from main import create_app
from schemas import TranscriptSegment, VideoAnalysisResult, VideoCaptionFrame
from services.video_service import VideoService, _is_near_duplicate
from tests.test_credibility_and_pipeline import FakeLLMService, FakeTavilyService


def _settings(**overrides: Any) -> Settings:
    defaults = dict(
        LLM_BASE_URL="http://127.0.0.1:1234/v1",
        LLM_API_KEY="lm-studio",
        LLM_MODEL="qwen2.5-coder-7b-instruct",
        TAVILY_API_KEY="test-tavily",
        MAX_VIDEO_DURATION_SECONDS=60,
        MAX_VIDEO_UPLOAD_MB=50,
    )
    defaults.update(overrides)
    return Settings(**defaults)


def test_video_upload_validation_and_caption_dedup() -> None:
    svc = VideoService(_settings())
    assert svc.validate_upload_metadata("clip.mp4", "video/mp4") == ".mp4"
    assert svc.validate_upload_metadata("clip.MOV", "video/quicktime") == ".mov"
    assert svc.validate_upload_metadata("clip.webm", "video/webm") == ".webm"

    with pytest.raises(ValueError, match="Unsupported video format"):
        svc.validate_upload_metadata("malware.exe", "application/octet-stream")

    with pytest.raises(ValueError, match="Unsupported video content type"):
        svc.validate_upload_metadata("clip.mp4", "text/plain")

    existing = ["BREAKING: WHO ends COVID-19 global emergency"]
    assert _is_near_duplicate("breaking: who ends covid-19 global emergency", existing) is True
    assert _is_near_duplicate("NASA launches Webb telescope", existing) is False


def test_video_endpoint_rejects_invalid_file_and_verifies_valid_upload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import main as main_module
    from agents.research_agent import VeritasResearchAgent

    class PatchedAgent(VeritasResearchAgent):
        def __init__(self, cfg: Settings) -> None:
            super().__init__(
                settings=cfg,
                llm=FakeLLMService("true_claim"),  # type: ignore[arg-type]
                tavily=FakeTavilyService("true_claim"),  # type: ignore[arg-type]
            )

    class PatchedVideoService(VideoService):
        async def process_video_bytes(
            self, *, filename: str, content_type: str | None, data: bytes
        ) -> VideoAnalysisResult:
            self.validate_upload_metadata(filename, content_type)
            return VideoAnalysisResult(
                filename=filename,
                duration_seconds=12.4,
                has_audio=False,
                transcript="",
                transcript_segments=[],
                extracted_captions=["NASA James Webb Space Telescope launched December 25, 2021"],
                caption_frames=[
                    VideoCaptionFrame(
                        timestamp_seconds=0.0,
                        texts=["NASA James Webb Space Telescope launched December 25, 2021"],
                    )
                ],
                combined_text="On-Screen Captions & Headlines:\n- NASA James Webb Space Telescope launched December 25, 2021",
                warnings=["Video contains no audio stream; proceeding with visual OCR only."],
            )

    monkeypatch.setattr(main_module, "VeritasResearchAgent", PatchedAgent)
    monkeypatch.setattr(main_module, "VideoService", PatchedVideoService)

    app = create_app(settings_override=_settings())
    client = TestClient(app)

    # 1. Invalid extension rejected
    bad_resp = client.post(
        "/api/verify/video",
        files={"file": ("notes.txt", b"hello", "text/plain")},
    )
    assert bad_resp.status_code == 422

    # 2. Valid silent video verified end-to-end
    good_resp = client.post(
        "/api/verify/video",
        files={"file": ("news_clip.mp4", b"\x00\x00\x00\x18ftypmp42", "video/mp4")},
        data={"research_depth": "standard"},
    )
    assert good_resp.status_code == 200
    body = good_resp.json()
    assert body["overall_verdict"] == "SUPPORTED"
    assert body["evidence_score"] is not None
    assert body["video_analysis"]["has_audio"] is False
    assert len(body["video_analysis"]["extracted_captions"]) == 1
    assert any("no audio stream" in lim.lower() for lim in body["limitations"])
