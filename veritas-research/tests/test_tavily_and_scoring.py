"""Tests for Tavily HTTPX service (caching, partial failures, SSRF filter, extract) and scoring invariants."""

from __future__ import annotations

import json
from typing import Any, Dict, List

import httpx
import pytest

from config import Settings
from schemas import (
    ClaimVerificationResult,
    EvidenceClassification,
    EvidenceDirectness,
    EvidenceItem,
    RetrievedSource,
    SearchAngle,
    SearchQueryPlan,
    SourceAuthorityTier,
    VerdictType,
)
from services.credibility import compute_credibility_score
from services.tavily_service import TavilyService


def _settings(**overrides: Any) -> Settings:
    defaults = dict(
        LLM_BASE_URL="http://127.0.0.1:1234/v1",
        LLM_API_KEY="lm-studio",
        LLM_MODEL="qwen2.5-coder-7b-instruct",
        TAVILY_API_KEY="test-tavily",
        API_RETRY_ATTEMPTS=0,
    )
    defaults.update(overrides)
    return Settings(**defaults)


@pytest.mark.asyncio
async def test_tavily_search_caching_ssrf_filter_and_partial_failure() -> None:
    call_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        body = json.loads(request.content.decode("utf-8"))
        if request.url.path == "/search":
            if "fail-query" in body["query"]:
                return httpx.Response(500, json={"error": "upstream failure"})
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "title": "Legit WHO Page",
                            "url": "https://www.who.int/news/test-item",
                            "content": "Short snippet.",
                            "score": 0.91,
                            "published_date": "2026-11-20",
                        },
                        {
                            "title": "Blocked Internal Link",
                            "url": "http://127.0.0.1:9000/secret",
                            "content": "Should be filtered out.",
                            "score": 0.99,
                        },
                    ]
                },
            )
        if request.url.path == "/extract":
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "url": "https://www.who.int/news/test-item",
                            "raw_content": "Full extracted WHO article body confirming details in depth. " * 25,
                        }
                    ]
                },
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        service = TavilyService(_settings(), client=client)
        cache: Dict[str, List[Dict[str, Any]]] = {}
        plans = [
            SearchQueryPlan(claim_id="claim_1", query="who official report", angle=SearchAngle.OFFICIAL_PRIMARY),
            SearchQueryPlan(claim_id="claim_1", query="  WHO   Official Report ", angle=SearchAngle.NEUTRAL),
            SearchQueryPlan(claim_id="claim_1", query="fail-query test", angle=SearchAngle.CONTRADICTING),
        ]

        # Run sequentially or concurrently; pre-seed cache via first call then test duplicate + failure
        s1, w1 = await service.search_query(plans[0], 1, cache, client=client)
        assert w1 is None
        assert len(s1) == 1  # Internal 127.0.0.1 URL filtered out
        assert s1[0].url == "https://www.who.int/news/test-item"
        assert call_count == 1

        # Second call with whitespace/case variant hits cache (call_count stays 1)
        s_rest, warnings = await service.search_many(plans[1:], 1, cache)
        assert call_count == 2  # Only fail-query made a network call
        assert len(s_rest) == 1
        assert len(warnings) == 1  # Partial failure captured gracefully

        # Test Tavily Extract enrichment
        extracted_count, ext_err = await service.extract_urls(s1, max_urls=2)
        assert ext_err is None
        assert extracted_count == 1
        assert s1[0].extraction_used is True
        assert len(s1[0].content) > 500


def test_syndication_does_not_inflate_credibility_and_hybrid_stays_separate() -> None:
    claim = ClaimVerificationResult(
        claim_id="claim_1",
        claim_text="Test claim",
        resolved_text="Test claim",
        verdict=VerdictType.SUPPORTED,
        explanation="Supported.",
    )
    primary_src = RetrievedSource(
        source_id="src_1",
        url="https://apnews.com/story",
        canonical_url="https://apnews.com/story",
        domain="apnews.com",
        title="AP Story",
        publisher="Associated Press",
        authority_tier=SourceAuthorityTier.ESTABLISHED_NEWS,
        authority_score=0.78,
        syndication_group_id="grp_1",
        is_syndicated_duplicate=False,
    )
    ev_primary = EvidenceItem(
        evidence_id="ev_1",
        claim_id="claim_1",
        source_id="src_1",
        source_title="AP Story",
        url=primary_src.url,
        publisher="Associated Press",
        verbatim_excerpt="Confirmed.",
        excerpt_verified=True,
        source_authority="Established news",
        authority_tier=SourceAuthorityTier.ESTABLISHED_NEWS,
        claim_relevance=0.9,
        classification=EvidenceClassification.SUPPORTS,
        directness=EvidenceDirectness.DIRECT,
        explanation="Direct confirmation.",
        is_syndicated_duplicate=False,
        syndication_group_id="grp_1",
    )

    score_single, _, _, _ = compute_credibility_score(
        claims=[claim],
        evidence_items=[ev_primary],
        sources=[primary_src],
        settings=_settings(),
    )

    # Add 5 syndicated copies in the same syndication_group_id
    dup_sources = [primary_src]
    dup_evidence = [ev_primary]
    for idx in range(2, 7):
        s_dup = RetrievedSource(
            source_id=f"src_{idx}",
            url=f"https://mirror-{idx}.com/story",
            canonical_url=f"https://mirror-{idx}.com/story",
            domain=f"mirror-{idx}.com",
            title="AP Story",
            publisher=f"Mirror {idx}",
            authority_tier=SourceAuthorityTier.GENERAL_WEB,
            authority_score=0.38,
            syndication_group_id="grp_1",
            is_syndicated_duplicate=True,
        )
        e_dup = ev_primary.model_copy(
            update={
                "evidence_id": f"ev_{idx}",
                "source_id": f"src_{idx}",
                "url": s_dup.url,
                "publisher": s_dup.publisher,
                "is_syndicated_duplicate": True,
                "syndication_group_id": "grp_1",
            }
        )
        dup_sources.append(s_dup)
        dup_evidence.append(e_dup)

    score_with_dups, _, _, breakdown = compute_credibility_score(
        claims=[claim],
        evidence_items=dup_evidence,
        sources=dup_sources,
        settings=_settings(HYBRID_SCORING_ENABLED=True),
        nlp_score=20.0,
    )

    assert score_with_dups == score_single
    assert breakdown.syndicated_duplicates_collapsed == 5
    assert breakdown.independent_supporting_groups == 1
    assert breakdown.hybrid_scoring is not None
    assert breakdown.hybrid_scoring.enabled is True
    assert breakdown.hybrid_scoring.evidence_score == score_with_dups
    assert breakdown.hybrid_scoring.nlp_score == 20.0
    assert breakdown.hybrid_scoring.hybrid_score != score_with_dups
