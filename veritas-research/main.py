"""FastAPI entrypoint for VERITAS Autonomous Deep Web Fact-Verification Engine."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import AsyncGenerator, List, Optional

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from agents.research_agent import VeritasResearchAgent
from config import Settings, get_settings
from schemas import (
    HealthResponse,
    ResearchDepth,
    SSEEvent,
    SSEEventType,
    VerificationResponse,
    VerifyRequest,
    VideoVerificationResponse,
)
from services.source_ranker import is_safe_public_url
from services.video_service import VideoService

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("veritas")


def create_app(settings_override: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application."""
    settings = settings_override or get_settings()

    app = FastAPI(
        title="VERITAS Autonomous Fact-Verification Engine",
        description="Autonomous multi-round deep web research and evidence-based fact verification backend.",
        version="1.0.0",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )

    def _get_active_settings() -> Settings:
        return settings_override or get_settings()

    def _validate_request_and_keys(payload: VerifyRequest, cfg: Settings) -> None:
        if payload.url is not None and not is_safe_public_url(payload.url):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Rejected URL: only public HTTP(S) URLs are permitted (internal/private hosts blocked).",
            )
        if payload.text is not None:
            text_len = len(payload.text)
            if text_len < cfg.min_input_length:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=f"Input text must be at least {cfg.min_input_length} characters.",
                )
            if text_len > cfg.max_input_length:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=f"Input text exceeds maximum allowed length of {cfg.max_input_length} characters.",
                )
        missing: List[str] = []
        if not cfg.has_llm_config:
            missing.append("LLM_BASE_URL / LLM_MODEL")
        if not cfg.has_tavily_key:
            missing.append("TAVILY_API_KEY")
        if missing:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Required configuration missing: {', '.join(missing)}.",
            )

    @app.get("/health", response_model=HealthResponse, tags=["System"])
    async def health(cfg: Settings = Depends(_get_active_settings)) -> HealthResponse:
        return HealthResponse(
            status="ok" if cfg.is_ready else "degraded",
            llm_configured=cfg.has_llm_config,
            llm_base_url=cfg.llm_base_url,
            llm_model=cfg.llm_model,
            tavily_configured=cfg.has_tavily_key,
            firecrawl_configured=cfg.has_firecrawl_key,
            trafilatura_fallback_available=True,
            hybrid_scoring_enabled=cfg.hybrid_scoring_enabled,
        )

    @app.post("/api/verify", response_model=VerificationResponse, tags=["Verification"])
    async def verify_news(
        payload: VerifyRequest,
        cfg: Settings = Depends(_get_active_settings),
    ) -> VerificationResponse:
        _validate_request_and_keys(payload, cfg)
        agent = VeritasResearchAgent(cfg)
        try:
            return await asyncio.wait_for(
                agent.investigate(
                    text=payload.text,
                    url=payload.url,
                    research_depth=payload.research_depth,
                    nlp_score=payload.nlp_score,
                ),
                timeout=cfg.investigation_timeout_seconds + 15.0,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(exc),
            ) from exc
        except asyncio.TimeoutError as exc:
            logger.error("Verification timed out: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                detail="Verification investigation exceeded maximum allowed timeout.",
            ) from exc
        except HTTPException:
            raise
        except Exception as exc:
            logger.exception("Verification pipeline error: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Verification failed: {exc}",
            ) from exc

    @app.post("/api/verify/stream", tags=["Verification"])
    async def verify_news_stream(
        payload: VerifyRequest,
        request: Request,
        cfg: Settings = Depends(_get_active_settings),
    ) -> StreamingResponse:
        _validate_request_and_keys(payload, cfg)
        queue: asyncio.Queue[SSEEvent | None] = asyncio.Queue()
        agent = VeritasResearchAgent(cfg)

        async def _emit(event: SSEEvent) -> None:
            await queue.put(event)

        async def _run_pipeline() -> None:
            try:
                await asyncio.wait_for(
                    agent.investigate(
                        text=payload.text,
                        url=payload.url,
                        research_depth=payload.research_depth,
                        nlp_score=payload.nlp_score,
                        on_event=_emit,
                    ),
                    timeout=cfg.investigation_timeout_seconds + 15.0,
                )
            except asyncio.TimeoutError:
                await queue.put(
                    SSEEvent(
                        event=SSEEventType.ERROR,
                        investigation_id="unknown",
                        timestamp=datetime.now(timezone.utc).isoformat(),
                        data={
                            "error": "Investigation timed out before completion.",
                            "code": "TIMEOUT",
                        },
                    )
                )
            except Exception as exc:
                logger.exception("Streaming verification error: %s", exc)
                await queue.put(
                    SSEEvent(
                        event=SSEEventType.ERROR,
                        investigation_id="unknown",
                        timestamp=datetime.now(timezone.utc).isoformat(),
                        data={
                            "error": str(exc),
                            "code": "PIPELINE_ERROR",
                        },
                    )
                )
            finally:
                await queue.put(None)

        async def _event_generator() -> AsyncGenerator[str, None]:
            task = asyncio.create_task(_run_pipeline())
            try:
                while True:
                    if await request.is_disconnected():
                        task.cancel()
                        break
                    item = await queue.get()
                    if item is None:
                        break
                    payload_json = json.dumps(item.model_dump(mode="json"), ensure_ascii=False)
                    yield f"event: {item.event.value}\ndata: {payload_json}\n\n"
            finally:
                if not task.done():
                    task.cancel()

        return StreamingResponse(
            _event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.post(
        "/api/verify/video",
        response_model=VideoVerificationResponse,
        tags=["Verification"],
    )
    async def verify_video(
        file: UploadFile = File(..., description="Uploaded MP4, MOV, or WebM video (max 60s)."),
        research_depth: ResearchDepth = Form(default=ResearchDepth.DEEP),
        nlp_score: Optional[float] = Form(default=None, ge=0.0, le=100.0),
        cfg: Settings = Depends(_get_active_settings),
    ) -> VideoVerificationResponse:
        missing: List[str] = []
        if not cfg.has_llm_config:
            missing.append("LLM_BASE_URL / LLM_MODEL")
        if not cfg.has_tavily_key:
            missing.append("TAVILY_API_KEY")
        if missing:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Required configuration missing: {', '.join(missing)}.",
            )

        video_service = VideoService(cfg)
        try:
            video_service.validate_upload_metadata(file.filename or "", file.content_type)
            raw_bytes = await file.read()
            video_analysis = await video_service.process_video_bytes(
                filename=file.filename or "upload.mp4",
                content_type=file.content_type,
                data=raw_bytes,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(exc),
            ) from exc
        finally:
            await file.close()

        agent = VeritasResearchAgent(cfg)
        try:
            verification = await asyncio.wait_for(
                agent.investigate(
                    text=video_analysis.combined_text[: cfg.max_input_length],
                    research_depth=research_depth,
                    nlp_score=nlp_score,
                ),
                timeout=cfg.investigation_timeout_seconds + 15.0,
            )
        except asyncio.TimeoutError as exc:
            raise HTTPException(
                status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                detail="Video verification investigation exceeded maximum allowed timeout.",
            ) from exc
        except Exception as exc:
            logger.exception("Video verification pipeline error: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Video verification failed: {exc}",
            ) from exc

        combined_limitations = list(
            dict.fromkeys([*verification.limitations, *video_analysis.warnings])
        )
        return VideoVerificationResponse(
            **verification.model_dump(exclude={"limitations"}),
            limitations=combined_limitations,
            video_analysis=video_analysis,
        )

    return app


app = create_app()

if __name__ == "__main__":
    import uvicorn

    cfg = get_settings()
    uvicorn.run("main:app", host=cfg.host, port=cfg.port, reload=False)
