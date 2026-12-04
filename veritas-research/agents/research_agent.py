"""Autonomous multi-round VERITAS deep web fact-verification orchestrator."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional

import httpx

from agents.claim_extractor import ClaimExtractor
from agents.evidence_analyzer import EvidenceAnalyzer
from agents.search_planner import SearchPlanner
from config import Settings
from schemas import (
    ClaimVerificationResult,
    ContextAssessment,
    EvidenceClassification,
    EvidenceCoverage,
    EvidenceItem,
    ExtractedArticle,
    ExtractedClaim,
    ResearchDepth,
    RetrievedSource,
    ScoringBreakdown,
    SearchQueryPlan,
    SourceSummary,
    SSEEvent,
    SSEEventType,
    VerdictType,
    VerificationConfidence,
    VerificationResponse,
)
from services.credibility import compute_credibility_score
from services.firecrawl_service import FirecrawlService
from services.llm_service import LLMService
from services.source_ranker import detect_syndication_and_deduplicate, rank_sources
from services.tavily_service import TavilyService

logger = logging.getLogger(__name__)

EventCallback = Callable[[SSEEvent], Awaitable[None]]


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class VeritasResearchAgent:
    """Orchestrates claim extraction, multi-angle search, deep extraction, reasoning, follow-up, and scoring."""

    def __init__(
        self,
        settings: Settings,
        llm: Optional[LLMService] = None,
        tavily: Optional[TavilyService] = None,
        firecrawl: Optional[FirecrawlService] = None,
    ) -> None:
        self.settings = settings
        self.llm = llm or LLMService(settings)
        self.tavily = tavily or TavilyService(settings)
        self.firecrawl = firecrawl or FirecrawlService(settings)
        self.claim_extractor = ClaimExtractor(self.llm, settings)
        self.search_planner = SearchPlanner(self.llm, settings)
        self.evidence_analyzer = EvidenceAnalyzer(self.llm, settings)

    async def _emit(
        self,
        callback: Optional[EventCallback],
        investigation_id: str,
        event_type: SSEEventType,
        data: Dict[str, Any],
    ) -> None:
        if callback is None:
            return
        await callback(
            SSEEvent(
                event=event_type,
                investigation_id=investigation_id,
                timestamp=_utc_now_iso(),
                data=data,
            )
        )

    async def _score_with_distilbert(self, text: str) -> Optional[float]:
        """Optional hook to pass extracted article text to teammate's DistilBERT classifier."""
        endpoint = self.settings.distilbert_api_url.strip()
        if not endpoint:
            return None
        try:
            async with httpx.AsyncClient() as client:
                resp = await client.post(
                    endpoint,
                    json={"text": text[:10000]},
                    timeout=8.0,
                )
            if resp.status_code == 200:
                data = resp.json()
                for key in ("nlp_score", "credibility_score", "score"):
                    if isinstance(data.get(key), (int, float)):
                        return float(data[key])
        except Exception as exc:
            logger.warning("Optional DistilBERT classifier call skipped: %s", exc)
        return None

    async def investigate(
        self,
        *,
        text: Optional[str] = None,
        url: Optional[str] = None,
        research_depth: ResearchDepth = ResearchDepth.DEEP,
        nlp_score: Optional[float] = None,
        on_event: Optional[EventCallback] = None,
    ) -> VerificationResponse:
        investigation_id = f"inv_{uuid.uuid4().hex[:12]}"
        start_time = time.monotonic()
        deadline = start_time + self.settings.investigation_timeout_seconds
        warnings: List[str] = []
        article_cache: Dict[str, ExtractedArticle] = {}
        extracted_article: Optional[ExtractedArticle] = None

        working_text = (text or "").strip()
        if url:
            extracted_article, extract_err = await self.firecrawl.extract_article(
                url, cache=article_cache
            )
            if extracted_article is None:
                if not working_text:
                    raise ValueError(extract_err or f"Unable to extract article content from URL: {url}")
                warnings.append(f"URL extraction failed ({extract_err}); verified supplied text instead.")
            else:
                warnings.extend(extracted_article.warnings)
                header_parts = [
                    f"Title: {extracted_article.title}" if extracted_article.title else "",
                    f"Author: {extracted_article.author}" if extracted_article.author else "",
                    f"Published Date: {extracted_article.published_date}"
                    if extracted_article.published_date
                    else "",
                    f"Publisher: {extracted_article.publisher}" if extracted_article.publisher else "",
                ]
                meta_header = "\n".join(p for p in header_parts if p)
                article_body = extracted_article.text
                combined = f"{meta_header}\n\n{article_body}".strip() if meta_header else article_body
                if working_text:
                    working_text = f"{working_text}\n\n{combined}"
                else:
                    working_text = combined
                working_text = working_text[: self.settings.max_input_length]

        if not working_text:
            raise ValueError("No verifiable text or extractable URL content provided.")

        if nlp_score is None and self.settings.hybrid_scoring_enabled:
            nlp_score = await self._score_with_distilbert(working_text)

        await self._emit(
            on_event,
            investigation_id,
            SSEEventType.INVESTIGATION_STARTED,
            {
                "research_depth": research_depth.value,
                "text_length": len(working_text),
                "source_url": url,
                "extraction_method": extracted_article.extraction_method if extracted_article else None,
                "max_research_rounds": self.settings.max_research_rounds,
            },
        )

        # Stage 1: Claim extraction
        extraction = await self.claim_extractor.extract_claims(working_text)
        claims: List[ExtractedClaim] = extraction.claims

        await self._emit(
            on_event,
            investigation_id,
            SSEEventType.CLAIMS_EXTRACTED,
            {
                "claims_count": len(claims),
                "claims": [
                    {
                        "claim_id": c.claim_id,
                        "claim_text": c.claim_text,
                        "resolved_text": c.resolved_text,
                        "materiality_score": c.materiality_score,
                    }
                    for c in claims
                ],
                "opinions_filtered": len(extraction.opinion_statements),
            },
        )

        if not claims:
            elapsed_ms = int((time.monotonic() - start_time) * 1000)
            score, conf, cov, breakdown = compute_credibility_score(
                claims=[],
                evidence_items=[],
                sources=[],
                settings=self.settings,
                nlp_score=nlp_score,
            )
            await self._emit(
                on_event,
                investigation_id,
                SSEEventType.CREDIBILITY_CALCULATED,
                {
                    "evidence_score": score,
                    "verification_confidence": conf.value,
                    "evidence_coverage": cov.value,
                },
            )
            response = VerificationResponse(
                investigation_id=investigation_id,
                source_url=url,
                extracted_article=extracted_article,
                original_text=working_text,
                overall_verdict=VerdictType.UNVERIFIED,
                evidence_score=score,
                verification_confidence=conf,
                evidence_coverage=cov,
                summary="No verifiable factual claims could be extracted from the submitted text.",
                claims=[],
                supporting_evidence=[],
                contradicting_evidence=[],
                sources=[],
                search_queries=[],
                research_rounds=0,
                sources_analyzed=0,
                processing_time_ms=elapsed_ms,
                scoring_breakdown=breakdown,
                limitations=[
                    "Input text contained no concrete verifiable factual assertions.",
                    *(
                        [f"Extraction notes: {extraction.extraction_notes}"]
                        if extraction.extraction_notes
                        else []
                    ),
                ],
            )
            await self._emit(
                on_event,
                investigation_id,
                SSEEventType.INVESTIGATION_COMPLETED,
                {"overall_verdict": response.overall_verdict.value, "processing_time_ms": elapsed_ms},
            )
            return response

        # Stage 2: Multi-angle search planning
        all_queries: List[SearchQueryPlan] = await self.search_planner.plan_queries(
            claims, research_depth
        )
        await self._emit(
            on_event,
            investigation_id,
            SSEEventType.QUERIES_GENERATED,
            {
                "round": 1,
                "queries_count": len(all_queries),
                "queries": [q.model_dump() for q in all_queries],
            },
        )

        search_cache: Dict[str, List[Dict[str, Any]]] = {}
        raw_sources_pool: List[RetrievedSource] = []
        ranked_sources: List[RetrievedSource] = []
        analyzed_source_ids: set[str] = set()
        all_evidence: List[EvidenceItem] = []
        research_rounds_completed = 0

        pending_queries = list(all_queries)
        for round_num in range(1, self.settings.max_research_rounds + 1):
            remaining = deadline - time.monotonic()
            if remaining < 8.0:
                warnings.append(
                    f"Stopped before round {round_num} due to investigation timeout budget."
                )
                break
            if not pending_queries:
                break

            research_rounds_completed = round_num

            async def _on_q_start(q: SearchQueryPlan, r: int = round_num) -> None:
                await self._emit(
                    on_event,
                    investigation_id,
                    SSEEventType.SEARCH_STARTED,
                    {"round": r, "claim_id": q.claim_id, "angle": q.angle.value, "query": q.query},
                )

            async def _on_batch(
                q: SearchQueryPlan, batch: List[RetrievedSource], r: int = round_num
            ) -> None:
                await self._emit(
                    on_event,
                    investigation_id,
                    SSEEventType.SOURCE_DISCOVERED,
                    {
                        "round": r,
                        "query": q.query,
                        "count": len(batch),
                        "sources": [
                            {
                                "title": s.title,
                                "url": s.url,
                                "publisher": s.publisher,
                                "authority_tier": s.authority_tier.value,
                            }
                            for s in batch[:5]
                        ],
                    },
                )

            # Stage 3: Concurrent Tavily search
            round_sources, search_warnings = await self.tavily.search_many(
                pending_queries,
                round_num=round_num,
                cache=search_cache,
                on_query_started=_on_q_start,
                on_sources_batch=_on_batch,
            )
            warnings.extend(search_warnings)
            raw_sources_pool.extend(round_sources)

            # Deduplicate, detect syndication, rank
            deduped = detect_syndication_and_deduplicate(list(raw_sources_pool))
            ranked_sources = rank_sources(deduped)

            # Primary URL enrichment via Firecrawl (+ Trafilatura fallback) on top thin high-authority sources
            if (deadline - time.monotonic()) > 10.0 and self.settings.max_extract_urls_per_round > 0:
                _, ext_warns = await self.firecrawl.enrich_sources(
                    ranked_sources, cache=article_cache
                )
                warnings.extend(ext_warns)
                # Re-run syndication detection after full extraction enriches content
                deduped = detect_syndication_and_deduplicate(ranked_sources)
                ranked_sources = rank_sources(deduped)

            # Select unanalyzed non-duplicate sources (plus top sources up to cap)
            to_analyze = [
                s
                for s in ranked_sources
                if s.source_id not in analyzed_source_ids and not s.is_syndicated_duplicate
            ]
            remaining_cap = max(0, self.settings.max_sources_to_analyze - len(analyzed_source_ids))
            to_analyze = to_analyze[:remaining_cap]

            if to_analyze and (deadline - time.monotonic()) > 6.0:
                new_evidence = await self.evidence_analyzer.analyze_sources(
                    original_text=working_text,
                    claims=claims,
                    sources=to_analyze,
                )
                analyzed_source_ids.update(s.source_id for s in to_analyze)
                all_evidence.extend(new_evidence)

                await self._emit(
                    on_event,
                    investigation_id,
                    SSEEventType.EVIDENCE_ANALYZED,
                    {
                        "round": round_num,
                        "sources_analyzed_in_round": len(to_analyze),
                        "new_evidence_items": len(new_evidence),
                        "supports": sum(
                            1
                            for e in new_evidence
                            if e.classification == EvidenceClassification.SUPPORTS
                        ),
                        "contradicts": sum(
                            1
                            for e in new_evidence
                            if e.classification == EvidenceClassification.CONTRADICTS
                        ),
                        "inconclusive": sum(
                            1
                            for e in new_evidence
                            if e.classification == EvidenceClassification.INCONCLUSIVE
                        ),
                    },
                )

            # Stage 5: Autonomous follow-up decision (only if another round is allowed)
            if round_num < self.settings.max_research_rounds and (deadline - time.monotonic()) > 14.0:
                followup = await self.evidence_analyzer.assess_followup(
                    claims=claims,
                    evidence_items=all_evidence,
                    executed_queries=all_queries,
                    current_round=round_num,
                )
                if followup.needs_followup and followup.targeted_queries:
                    pending_queries = followup.targeted_queries
                    all_queries.extend(pending_queries)
                    await self._emit(
                        on_event,
                        investigation_id,
                        SSEEventType.FOLLOWUP_RESEARCH,
                        {
                            "next_round": round_num + 1,
                            "reasons": followup.reasons,
                            "missing_information": followup.missing_information,
                            "targeted_queries": [q.model_dump() for q in pending_queries],
                        },
                    )
                    continue
            break

        # Stage 7: Synthesis per claim and overall
        overall_verdict, summary, verdict_map, limitations = (
            await self.evidence_analyzer.synthesize_verdicts(
                original_text=working_text,
                claims=claims,
                evidence_items=all_evidence,
                research_rounds=research_rounds_completed,
                warnings=warnings,
            )
        )

        # Build per-claim results
        claim_results: List[ClaimVerificationResult] = []
        for c in claims:
            c_evidence = [e for e in all_evidence if e.claim_id == c.claim_id]
            supp = [e for e in c_evidence if e.classification == EvidenceClassification.SUPPORTS]
            contra = [
                e for e in c_evidence if e.classification == EvidenceClassification.CONTRADICTS
            ]
            inconc = [
                e for e in c_evidence if e.classification == EvidenceClassification.INCONCLUSIVE
            ]
            linked_ids = list(dict.fromkeys(e.source_id for e in c_evidence))
            synth_c = verdict_map.get(c.claim_id)
            claim_results.append(
                ClaimVerificationResult(
                    claim_id=c.claim_id,
                    claim_text=c.claim_text,
                    resolved_text=c.resolved_text,
                    entities=c.entities,
                    verdict=synth_c.verdict if synth_c else VerdictType.UNVERIFIED,
                    explanation=(
                        synth_c.explanation
                        if synth_c
                        else "Insufficient retrieved evidence to verify this claim."
                    ),
                    context_assessment=(
                        synth_c.context_assessment if synth_c else ContextAssessment()
                    ),
                    supporting_evidence=supp,
                    contradicting_evidence=contra,
                    inconclusive_evidence=inconc,
                    linked_source_ids=linked_ids,
                )
            )

        # Deterministic Credibility Scoring
        evidence_score, confidence, coverage, breakdown = compute_credibility_score(
            claims=claim_results,
            evidence_items=all_evidence,
            sources=ranked_sources,
            settings=self.settings,
            nlp_score=nlp_score,
        )

        # Consistency guardrail: if no actionable evidence exists and no context refutation, overall verdict should be UNVERIFIED
        top_supporting = [
            e for e in all_evidence if e.classification == EvidenceClassification.SUPPORTS
        ]
        top_contradicting = [
            e for e in all_evidence if e.classification == EvidenceClassification.CONTRADICTS
        ]
        if evidence_score is None and overall_verdict in {
            VerdictType.SUPPORTED,
            VerdictType.CONTRADICTED,
        }:
            overall_verdict = VerdictType.UNVERIFIED

        await self._emit(
            on_event,
            investigation_id,
            SSEEventType.CREDIBILITY_CALCULATED,
            {
                "evidence_score": evidence_score,
                "verification_confidence": confidence.value,
                "evidence_coverage": coverage.value,
                "overall_verdict": overall_verdict.value,
            },
        )

        source_summaries = [
            SourceSummary(
                source_id=s.source_id,
                title=s.title,
                url=s.url,
                publisher=s.publisher,
                published_date=s.published_date,
                authority_tier=s.authority_tier,
                authority_assessment=s.authority_assessment,
                authority_score=s.authority_score,
                is_syndicated_duplicate=s.is_syndicated_duplicate,
                syndication_group_id=s.syndication_group_id,
                extraction_used=s.extraction_used,
            )
            for s in ranked_sources
        ]

        elapsed_ms = int((time.monotonic() - start_time) * 1000)

        response = VerificationResponse(
            investigation_id=investigation_id,
            source_url=url,
            extracted_article=extracted_article,
            original_text=working_text,
            overall_verdict=overall_verdict,
            evidence_score=evidence_score,
            verification_confidence=confidence,
            evidence_coverage=coverage,
            summary=summary,
            claims=claim_results,
            supporting_evidence=top_supporting,
            contradicting_evidence=top_contradicting,
            sources=source_summaries,
            search_queries=all_queries,
            research_rounds=research_rounds_completed,
            sources_analyzed=len(analyzed_source_ids),
            processing_time_ms=elapsed_ms,
            scoring_breakdown=breakdown,
            limitations=limitations,
        )

        await self._emit(
            on_event,
            investigation_id,
            SSEEventType.INVESTIGATION_COMPLETED,
            {
                "overall_verdict": response.overall_verdict.value,
                "evidence_score": response.evidence_score,
                "research_rounds": response.research_rounds,
                "sources_analyzed": response.sources_analyzed,
                "processing_time_ms": response.processing_time_ms,
                "result": response.model_dump(mode="json"),
            },
        )

        return response
