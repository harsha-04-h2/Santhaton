"""FastAPI entrypoint for VERITAS Autonomous Deep Web Fact-Verification Engine."""

from __future__ import annotations

import asyncio
import json
import logging
import time
import secrets
from datetime import datetime, timezone
from typing import AsyncGenerator, List, Optional, Literal

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, JSONResponse
import httpx
from urllib.parse import urlsplit

from agents.research_agent import VeritasResearchAgent
from config import Settings, get_settings
from schemas import (
    AnalysisResponse,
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
from services.image_service import extract_image_text
from services.nlp_service import classify

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("veritas")


async def probe_local_llm(cfg: Settings) -> tuple[bool, bool]:
    """Only the research backend probes its configured local model."""
    if not cfg.has_llm_config:
        return False, False
    try:
        loopback = urlsplit(cfg.llm_base_url).hostname in {"127.0.0.1", "localhost", "::1"}
        async with httpx.AsyncClient(timeout=4.0, trust_env=not loopback, follow_redirects=False) as client:
            response = await client.get(f"{cfg.llm_base_url.rstrip('/')}/models",
                                        headers={"Authorization": f"Bearer {cfg.llm_api_key}"})
            response.raise_for_status()
            ids = {item.get("id") for item in response.json().get("data", []) if isinstance(item, dict)}
            return True, cfg.llm_model in ids
    except (httpx.HTTPError, ValueError, TypeError, AttributeError):
        return False, False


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

    @app.middleware("http")
    async def require_backend_auth(request: Request, call_next):
        cfg = _get_active_settings()
        if request.method == "OPTIONS":
            return await call_next(request)
        if cfg.backend_auth_required and not cfg.backend_token:
            return JSONResponse({"detail": "Backend authentication is not configured."}, status_code=503)
        if cfg.backend_token and not secrets.compare_digest(
            request.headers.get("authorization", ""), f"Bearer {cfg.backend_token}"
        ):
            return JSONResponse({"detail": "Authentication required."}, status_code=401,
                                headers={"WWW-Authenticate": "Bearer"})
        return await call_next(request)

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
        reachable, loaded = await probe_local_llm(cfg)
        ready = cfg.is_ready and reachable and loaded
        return HealthResponse(
            status="ok" if ready else "degraded",
            llm_configured=cfg.has_llm_config,
            llm_reachable=reachable,
            llm_model_loaded=loaded,
            ready=ready,
            llm_base_url=cfg.llm_base_url,
            llm_model=cfg.llm_model,
            tavily_configured=cfg.has_tavily_key,
            firecrawl_configured=cfg.has_firecrawl_key,
            ocr_space_configured=cfg.has_ocr_space_key,
            elevenlabs_configured=cfg.has_elevenlabs_key,
            trafilatura_fallback_available=True,
            hybrid_scoring_enabled=cfg.hybrid_scoring_enabled,
        )

    @app.post("/api/analyze", response_model=AnalysisResponse, tags=["Verification"])
    async def analyze(
        input_type: Literal["text", "url", "image", "video"] = Form(...),
        text: Optional[str] = Form(None),
        url: Optional[str] = Form(None),
        file: Optional[UploadFile] = File(None),
        research_depth: ResearchDepth = Form(ResearchDepth.STANDARD),
        cfg: Settings = Depends(_get_active_settings),
    ) -> AnalysisResponse:
        started = time.monotonic()
        video = None
        try:
            if input_type == "text" and text and not url and file is None:
                payload = VerifyRequest(text=text, research_depth=research_depth)
            elif input_type == "url" and url and not text and file is None:
                payload = VerifyRequest(url=url, research_depth=research_depth)
            elif input_type in {"image", "video"} and file is not None and not text and not url:
                if not cfg.is_ready:
                    raise HTTPException(503, "Configure LM Studio and TAVILY_API_KEY first.")
                limit = (cfg.max_image_upload_mb if input_type == "image" else cfg.max_video_upload_mb) * 1024 * 1024
                raw = await file.read(limit + 1)
                if len(raw) > limit:
                    raise HTTPException(413, "Upload exceeds configured size limit.")
                if input_type == "image":
                    text = await extract_image_text(
                        raw, settings=cfg,
                        filename=file.filename or "image",
                        content_type=file.content_type)
                else:
                    video = await VideoService(cfg).process_video_bytes(
                        filename=file.filename or "", content_type=file.content_type, data=raw)
                    text = video.combined_text
                payload = VerifyRequest(text=text[:cfg.max_input_length], research_depth=research_depth)
            else:
                raise ValueError("Provide exactly the matching text, URL or file for input_type.")
            _validate_request_and_keys(payload, cfg)
            async def optional_classification(extracted: str):
                try:
                    return await classify(extracted, cfg)
                except Exception:
                    logger.warning("Optional trained classifier unavailable")
                    return None

            if payload.text is not None:
                result, classification = await asyncio.gather(
                    verify_news(payload, cfg), optional_classification(payload.text),
                )
            else:
                result = await verify_news(payload, cfg)
                classification = await optional_classification(result.original_text)
            limitations = list(result.limitations)
            if video:
                limitations.extend(video.warnings)
                limitations.append("Video analysis verifies communicated claims, not manipulated footage.")
            if classification is None:
                limitations.append("Trained NLP classifier unavailable or returned an invalid response; no classifier probabilities reported.")
            return AnalysisResponse(
                **result.model_dump(exclude={"limitations", "processing_time_ms"}),
                id=result.investigation_id, input_type=input_type,
                extracted_text=result.original_text, verdict=result.overall_verdict,
                credibility_score=result.evidence_score,
                fake_probability=classification.fake_probability if classification else None,
                real_probability=classification.real_probability if classification else None,
                nlp_classification=classification, video_analysis=video,
                processing_time_ms=int((time.monotonic() - started) * 1000),
                limitations=list(dict.fromkeys(limitations)),
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        except HTTPException:
            raise
        except Exception as exc:
            logger.exception("Analysis preprocessing failed")
            raise HTTPException(502, "Analysis preprocessing failed; check backend service configuration.") from exc
        finally:
            if file is not None:
                await file.close()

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
            raw_bytes = await file.read(cfg.max_video_upload_mb * 1024 * 1024 + 1)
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
