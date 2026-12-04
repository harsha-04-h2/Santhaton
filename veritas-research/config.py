"""Configuration and environment validation for VERITAS research backend."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent


class Settings(BaseSettings):
    """Application settings loaded from environment variables and .env file."""

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Local Hosted LLM (LM Studio / OpenAI-compatible)
    llm_base_url: str = Field(default="http://127.0.0.1:1234/v1", alias="LLM_BASE_URL")
    llm_api_key: str = Field(default="lm-studio", alias="LLM_API_KEY")
    llm_model: str = Field(default="qwen2.5-coder-7b-instruct", alias="LLM_MODEL")
    llm_temperature: float = Field(default=0.1, ge=0.0, le=2.0, alias="LLM_TEMPERATURE")
    llm_timeout: float = Field(default=120.0, ge=5.0, le=600.0, alias="LLM_TIMEOUT")
    llm_max_concurrency: int = Field(default=1, ge=1, le=10, alias="LLM_MAX_CONCURRENCY")

    # Search & Extraction API Keys (never logged or returned in API responses)
    tavily_api_key: str = Field(default="", alias="TAVILY_API_KEY")
    firecrawl_api_key: str = Field(default="", alias="FIRECRAWL_API_KEY")

    # Cloud OCR for image/screenshot uploads (OCR.space REST API, server-side only)
    ocr_space_api_key: str = Field(default="", alias="OCR_SPACE_API_KEY")
    ocr_space_timeout_seconds: float = Field(default=60.0, ge=5.0, le=180.0, alias="OCR_SPACE_TIMEOUT_SECONDS")

    # Optional Teammate DistilBERT Classifier
    distilbert_api_url: str = Field(default="http://127.0.0.1:8001/predict", alias="DISTILBERT_API_URL")
    nlp_api_url: str = Field(default="", alias="NLP_API_URL")
    nlp_api_key: str = Field(default="", alias="VERITAS_CLASSIFIER_API_KEY")
    backend_token: str = Field(default="", alias="VERITAS_BACKEND_TOKEN")
    backend_auth_required: bool = Field(default=False, alias="VERITAS_REQUIRE_AUTH")
    elevenlabs_api_key: str = Field(default="", alias="ELEVENLABS_API_KEY")
    elevenlabs_stt_model: str = Field(default="scribe_v2", alias="ELEVENLABS_STT_MODEL")
    elevenlabs_timeout_seconds: float = Field(default=180.0, ge=10.0, le=600.0, alias="ELEVENLABS_TIMEOUT_SECONDS")
    max_image_upload_mb: int = Field(default=10, ge=1, le=25, alias="MAX_IMAGE_UPLOAD_MB")

    # Server & CORS
    host: str = Field(default="127.0.0.1", alias="HOST")
    port: int = Field(default=8000, alias="PORT")
    cors_origins_raw: str = Field(
        default="http://localhost:3000,http://localhost:5173,http://127.0.0.1:3000,http://127.0.0.1:5173",
        alias="CORS_ORIGINS",
    )

    # Input & Research Limits
    min_input_length: int = Field(default=10, ge=1, alias="MIN_INPUT_LENGTH")
    max_input_length: int = Field(default=15000, ge=100, le=50000, alias="MAX_INPUT_LENGTH")
    max_claims: int = Field(default=3, ge=1, le=5, alias="MAX_CLAIMS")
    max_research_rounds: int = Field(default=2, ge=1, le=2, alias="MAX_RESEARCH_ROUNDS")
    max_queries_per_claim_standard: int = Field(
        default=3, ge=1, le=6, alias="MAX_QUERIES_PER_CLAIM_STANDARD"
    )
    max_queries_per_claim_deep: int = Field(
        default=5, ge=2, le=6, alias="MAX_QUERIES_PER_CLAIM_DEEP"
    )
    max_search_results_per_query: int = Field(
        default=6, ge=1, le=10, alias="MAX_SEARCH_RESULTS_PER_QUERY"
    )
    max_extract_urls_per_round: int = Field(
        default=4, ge=0, le=10, alias="MAX_EXTRACT_URLS_PER_ROUND"
    )
    max_sources_to_analyze: int = Field(
        default=12, ge=3, le=30, alias="MAX_SOURCES_TO_ANALYZE"
    )

    # Concurrency, Caching & Timeouts
    max_concurrent_tavily_calls: int = Field(
        default=5, ge=1, le=15, alias="MAX_CONCURRENT_TAVILY_CALLS"
    )
    max_concurrent_firecrawl_calls: int = Field(
        default=4, ge=1, le=10, alias="MAX_CONCURRENT_FIRECRAWL_CALLS"
    )
    tavily_timeout_seconds: float = Field(
        default=20.0, ge=3.0, le=60.0, alias="TAVILY_TIMEOUT_SECONDS"
    )
    firecrawl_timeout_seconds: float = Field(
        default=25.0, ge=3.0, le=90.0, alias="FIRECRAWL_TIMEOUT_SECONDS"
    )
    investigation_timeout_seconds: float = Field(
        default=180.0, ge=15.0, le=600.0, alias="INVESTIGATION_TIMEOUT_SECONDS"
    )
    api_retry_attempts: int = Field(default=2, ge=0, le=4, alias="API_RETRY_ATTEMPTS")

    # Future Hybrid Scoring (Evidence + External NLP Classifier)
    hybrid_scoring_enabled: bool = Field(default=False, alias="HYBRID_SCORING_ENABLED")
    hybrid_evidence_weight: float = Field(
        default=0.65, ge=0.0, le=1.0, alias="HYBRID_EVIDENCE_WEIGHT"
    )
    hybrid_nlp_weight: float = Field(
        default=0.35, ge=0.0, le=1.0, alias="HYBRID_NLP_WEIGHT"
    )

    # Audio/Video Misinformation Analysis (ElevenLabs Scribe cloud transcription)
    max_video_duration_seconds: int = Field(
        default=60, ge=5, le=3600, alias="MAX_VIDEO_DURATION_SECONDS"
    )
    max_video_upload_mb: int = Field(default=100, ge=1, le=500, alias="MAX_VIDEO_UPLOAD_MB")

    @field_validator("tavily_api_key", "firecrawl_api_key", "ocr_space_api_key", mode="before")
    @classmethod
    def _strip_placeholder_keys(cls, v: object) -> str:
        if v is None:
            return ""
        text = str(v).strip()
        if text in {"your_tavily_api_key_here", "your_firecrawl_api_key_here", "your_ocr_space_api_key_here"}:
            return ""
        return text

    @property
    def cors_origins(self) -> List[str]:
        origins = [o.strip() for o in self.cors_origins_raw.split(",") if o.strip()]
        return origins or ["http://localhost:3000", "http://localhost:5173"]

    @property
    def has_llm_config(self) -> bool:
        return bool(self.llm_base_url.strip() and self.llm_model.strip())

    @property
    def has_tavily_key(self) -> bool:
        return bool(self.tavily_api_key)

    @property
    def has_firecrawl_key(self) -> bool:
        return bool(self.firecrawl_api_key)

    @property
    def has_ocr_space_key(self) -> bool:
        return bool(self.ocr_space_api_key.strip())

    @property
    def has_elevenlabs_key(self) -> bool:
        return bool(self.elevenlabs_api_key.strip())

    @property
    def is_ready(self) -> bool:
        return self.has_tavily_key and self.has_llm_config


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
