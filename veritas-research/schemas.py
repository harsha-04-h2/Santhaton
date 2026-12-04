"""Pydantic schemas for VERITAS request/response contracts, pipeline data, and SSE events."""

from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator


class ResearchDepth(str, Enum):
    STANDARD = "standard"
    DEEP = "deep"


class SearchAngle(str, Enum):
    NEUTRAL = "neutral"
    SUPPORTING = "supporting"
    CONTRADICTING = "contradicting"
    OFFICIAL_PRIMARY = "official_primary"
    FACT_CHECK = "fact_check"
    FOLLOWUP = "followup"


class SourceAuthorityTier(str, Enum):
    PRIMARY_OFFICIAL = "primary_official"
    SCIENTIFIC_ACADEMIC = "scientific_academic"
    FACT_CHECKER = "fact_checker"
    ESTABLISHED_NEWS = "established_news"
    REFERENCE_ENCYCLOPEDIA = "reference_encyclopedia"
    GENERAL_WEB = "general_web"
    LOW_CREDIBILITY_OR_SATIRE = "low_credibility_or_satire"


class EvidenceClassification(str, Enum):
    SUPPORTS = "SUPPORTS"
    CONTRADICTS = "CONTRADICTS"
    INCONCLUSIVE = "INCONCLUSIVE"
    IRRELEVANT = "IRRELEVANT"


class EvidenceDirectness(str, Enum):
    DIRECT = "direct"
    INDIRECT = "indirect"
    CONTEXTUAL = "contextual"


class ContextIssueFlag(str, Enum):
    OUTDATED_AS_RECENT = "outdated_as_recent"
    MISLEADING_HEADLINE = "misleading_headline"
    INCORRECT_DATE = "incorrect_date"
    MISATTRIBUTED_STATEMENT = "misattributed_statement"
    MISLEADING_STATISTICS = "misleading_statistics"
    FALSE_CONTEXT = "false_context"
    SATIRE_AS_FACT = "satire_as_fact"


class VerdictType(str, Enum):
    SUPPORTED = "SUPPORTED"
    CONTRADICTED = "CONTRADICTED"
    MISLEADING = "MISLEADING"
    MIXED = "MIXED"
    UNVERIFIED = "UNVERIFIED"


class VerificationConfidence(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INSUFFICIENT = "insufficient"


class EvidenceCoverage(str, Enum):
    COMPREHENSIVE = "comprehensive"
    MODERATE = "moderate"
    LIMITED = "limited"
    INSUFFICIENT = "insufficient"


class SSEEventType(str, Enum):
    INVESTIGATION_STARTED = "investigation_started"
    CLAIMS_EXTRACTED = "claims_extracted"
    QUERIES_GENERATED = "queries_generated"
    SEARCH_STARTED = "search_started"
    SOURCE_DISCOVERED = "source_discovered"
    EVIDENCE_ANALYZED = "evidence_analyzed"
    FOLLOWUP_RESEARCH = "followup_research"
    CREDIBILITY_CALCULATED = "credibility_calculated"
    INVESTIGATION_COMPLETED = "investigation_completed"
    ERROR = "error"


# --- API Request ---


class ExtractedArticle(BaseModel):
    """Structured output from Firecrawl (or Trafilatura fallback) for a submitted news URL."""

    url: str
    title: Optional[str] = None
    author: Optional[str] = None
    published_date: Optional[str] = None
    publisher: Optional[str] = None
    markdown: str = ""
    text: str = ""
    extraction_method: Literal["firecrawl", "trafilatura"] = "firecrawl"
    is_paywalled_or_partial: bool = False
    metadata: Dict[str, Any] = Field(default_factory=dict)
    warnings: List[str] = Field(default_factory=list)


class VerifyRequest(BaseModel):
    """Input payload for POST /api/verify and POST /api/verify/stream."""

    text: Optional[str] = Field(
        default=None,
        description="News article, headline, or claim text to verify.",
    )
    url: Optional[str] = Field(
        default=None,
        description="Public HTTP(S) news article URL to extract and verify.",
    )
    research_depth: ResearchDepth = Field(
        default=ResearchDepth.DEEP,
        description="Investigation depth ('standard' or 'deep').",
    )
    nlp_score: Optional[float] = Field(
        default=None,
        ge=0.0,
        le=100.0,
        description="Optional external DistilBERT credibility score (0-100) for configurable hybrid scoring. Kept separate from evidence_score.",
    )

    @field_validator("text", "url")
    @classmethod
    def _clean_optional_str(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = v.strip()
        return cleaned or None

    @model_validator(mode="after")
    def _ensure_text_or_url(self) -> "VerifyRequest":
        if not self.text and not self.url:
            raise ValueError("Either 'text' or 'url' must be provided.")
        return self


# --- Stage 1: Claim Extraction ---


class ExtractedEntities(BaseModel):
    people: List[str] = Field(default_factory=list)
    organizations: List[str] = Field(default_factory=list)
    locations: List[str] = Field(default_factory=list)
    dates: List[str] = Field(default_factory=list)
    numbers: List[str] = Field(default_factory=list)


class ExtractedClaim(BaseModel):
    claim_id: str
    claim_text: str
    resolved_text: str
    entities: ExtractedEntities = Field(default_factory=ExtractedEntities)
    is_factual: bool = True
    materiality_score: float = Field(default=0.8, ge=0.0, le=1.0)
    materiality_reason: str = ""
    temporal_anchor: Optional[str] = None


class ClaimExtractionOutput(BaseModel):
    """Structured LLM output for claim extraction."""

    claims: List[ExtractedClaim] = Field(default_factory=list)
    opinion_statements: List[str] = Field(default_factory=list)
    extraction_notes: str = ""


# --- Stage 2: Search Planning ---


class SearchQueryPlan(BaseModel):
    claim_id: str
    query: str
    angle: SearchAngle
    rationale: str = ""


class SearchPlanOutput(BaseModel):
    queries: List[SearchQueryPlan] = Field(default_factory=list)


# --- Stage 3: Retrieved Sources ---


class RetrievedSource(BaseModel):
    source_id: str
    url: str
    canonical_url: str
    domain: str
    title: str
    publisher: str
    published_date: Optional[str] = None
    snippet: str = ""
    content: str = ""
    content_hash: str = ""
    syndication_group_id: str = ""
    is_syndicated_duplicate: bool = False
    authority_tier: SourceAuthorityTier = SourceAuthorityTier.GENERAL_WEB
    authority_score: float = Field(default=0.35, ge=0.0, le=1.0)
    authority_assessment: str = ""
    tavily_score: float = 0.0  # Retrieval relevance only; never used as publisher credibility
    extraction_used: bool = False
    matched_queries: List[str] = Field(default_factory=list)
    claim_ids: List[str] = Field(default_factory=list)
    round_discovered: int = 1


class SourceSummary(BaseModel):
    """Public source metadata included in final API response."""

    source_id: str
    title: str
    url: str
    publisher: str
    published_date: Optional[str] = None
    authority_tier: SourceAuthorityTier
    authority_assessment: str
    authority_score: float = Field(ge=0.0, le=1.0)
    is_syndicated_duplicate: bool = False
    syndication_group_id: str
    extraction_used: bool = False


# --- Stage 4 & 6: Evidence Reasoning & Context Verification ---


class ContextAssessment(BaseModel):
    has_context_issues: bool = False
    flags: List[ContextIssueFlag] = Field(default_factory=list)
    severity: Literal["none", "low", "moderate", "high"] = "none"
    explanation: str = ""


class EvidenceItem(BaseModel):
    evidence_id: str
    claim_id: str
    source_id: str
    source_title: str
    url: str
    publisher: str
    published_date: Optional[str] = None
    verbatim_excerpt: str
    excerpt_verified: bool = False
    source_authority: str
    authority_tier: SourceAuthorityTier
    claim_relevance: float = Field(ge=0.0, le=1.0)
    classification: EvidenceClassification
    directness: EvidenceDirectness = EvidenceDirectness.INDIRECT
    explanation: str
    context_flags: List[ContextIssueFlag] = Field(default_factory=list)
    is_syndicated_duplicate: bool = False
    syndication_group_id: str = ""


# --- Stage 5: Follow-up Assessment ---


class FollowUpAssessment(BaseModel):
    needs_followup: bool = False
    reasons: List[str] = Field(default_factory=list)
    missing_information: List[str] = Field(default_factory=list)
    targeted_queries: List[SearchQueryPlan] = Field(default_factory=list)


# --- Stage 7 & Scoring ---


class ClaimVerificationResult(BaseModel):
    claim_id: str
    claim_text: str
    resolved_text: str
    entities: ExtractedEntities = Field(default_factory=ExtractedEntities)
    verdict: VerdictType
    explanation: str
    context_assessment: ContextAssessment = Field(default_factory=ContextAssessment)
    supporting_evidence: List[EvidenceItem] = Field(default_factory=list)
    contradicting_evidence: List[EvidenceItem] = Field(default_factory=list)
    inconclusive_evidence: List[EvidenceItem] = Field(default_factory=list)
    linked_source_ids: List[str] = Field(default_factory=list)


class HybridScoringDetails(BaseModel):
    enabled: bool = False
    evidence_score: Optional[float] = None
    nlp_score: Optional[float] = None
    evidence_weight: float = 0.65
    nlp_weight: float = 0.35
    hybrid_score: Optional[float] = None
    note: str = "Hybrid scoring combines evidence_score with external NLP score only when explicitly enabled."


class ScoringBreakdown(BaseModel):
    evidence_relevance: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    source_authority: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    source_independence: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    evidence_directness: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    contextual_accuracy: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    support_vs_contradiction_balance: Optional[float] = Field(
        default=None, ge=-100.0, le=100.0
    )
    independent_supporting_groups: int = 0
    independent_contradicting_groups: int = 0
    syndicated_duplicates_collapsed: int = 0
    factors_explanation: List[str] = Field(default_factory=list)
    heuristic_disclaimer: str = (
        "All VERITAS credibility and sub-factor scores are deterministic heuristic estimates "
        "derived from retrieved web evidence quality, independence, and context checks; "
        "they are not calibrated statistical probabilities."
    )
    hybrid_scoring: Optional[HybridScoringDetails] = None


class VerificationResponse(BaseModel):
    investigation_id: str
    source_url: Optional[str] = None
    extracted_article: Optional[ExtractedArticle] = None
    original_text: str
    overall_verdict: VerdictType
    evidence_score: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    verification_confidence: VerificationConfidence
    evidence_coverage: EvidenceCoverage
    summary: str
    claims: List[ClaimVerificationResult] = Field(default_factory=list)
    supporting_evidence: List[EvidenceItem] = Field(default_factory=list)
    contradicting_evidence: List[EvidenceItem] = Field(default_factory=list)
    sources: List[SourceSummary] = Field(default_factory=list)
    search_queries: List[SearchQueryPlan] = Field(default_factory=list)
    research_rounds: int = 0
    sources_analyzed: int = 0
    processing_time_ms: int = 0
    scoring_breakdown: ScoringBreakdown
    limitations: List[str] = Field(default_factory=list)


class TranscriptSegment(BaseModel):
    start_seconds: float
    end_seconds: float
    text: str


class VideoCaptionFrame(BaseModel):
    timestamp_seconds: float
    texts: List[str] = Field(default_factory=list)


class VideoAnalysisResult(BaseModel):
    filename: str
    duration_seconds: float
    has_audio: bool
    transcript: str = ""
    transcript_segments: List[TranscriptSegment] = Field(default_factory=list)
    extracted_captions: List[str] = Field(default_factory=list)
    caption_frames: List[VideoCaptionFrame] = Field(default_factory=list)
    combined_text: str = ""
    warnings: List[str] = Field(default_factory=list)


class VideoVerificationResponse(VerificationResponse):
    video_analysis: VideoAnalysisResult


class NLPClassification(BaseModel):
    label: str
    fake_probability: float = Field(ge=0, le=1)
    real_probability: float = Field(ge=0, le=1)
    confidence: float = Field(ge=0, le=1)
    inference_latency_ms: float = Field(ge=0)

    @model_validator(mode="after")
    def check_probabilities(self) -> "NLPClassification":
        if abs(self.fake_probability + self.real_probability - 1) > 0.02:
            raise ValueError("Classifier probabilities must sum to one.")
        return self


class AnalysisResponse(VerificationResponse):
    id: str
    input_type: Literal["text", "url", "image", "video"]
    extracted_text: str
    verdict: VerdictType
    credibility_score: Optional[float] = None
    fake_probability: Optional[float] = None
    real_probability: Optional[float] = None
    nlp_classification: Optional[NLPClassification] = None
    video_analysis: Optional[VideoAnalysisResult] = None


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    service: str = "veritas-research"
    llm_configured: bool
    llm_reachable: bool = False
    llm_model_loaded: bool = False
    ready: bool = False
    llm_base_url: str
    llm_model: str
    tavily_configured: bool
    firecrawl_configured: bool = False
    ocr_space_configured: bool = False
    elevenlabs_configured: bool = False
    trafilatura_fallback_available: bool = True
    hybrid_scoring_enabled: bool


class SSEEvent(BaseModel):
    event: SSEEventType
    investigation_id: str
    timestamp: str
    data: Dict[str, Any] = Field(default_factory=dict)
