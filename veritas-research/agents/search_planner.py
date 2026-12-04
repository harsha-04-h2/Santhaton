"""Stage 2: Multi-angle, anti-confirmation-bias search query planner."""

from __future__ import annotations

import json
import re
from typing import List, Set

from config import Settings
from schemas import (
    ExtractedClaim,
    ResearchDepth,
    SearchAngle,
    SearchPlanOutput,
    SearchQueryPlan,
)
from services.llm_service import LLMService

SEARCH_PLANNER_SYSTEM_PROMPT = """You are VERITAS Stage 2 Search Strategy Planner.
Your job is to generate focused, unbiased web search queries for factual verification.

For each claim, generate distinct queries across these angles:
1. neutral: Objective factual keywords (entities, event, date, metric) without presupposing truth or falsehood.
2. supporting: Query checking for corroborating primary reports or news coverage.
3. contradicting: Query explicitly checking for counter-evidence, corrections, refutations, or alternative context (anti-confirmation bias).
4. official_primary: Query targeting official government, regulatory, court, institutional, or peer-reviewed scientific records.
5. fact_check: Query targeting existing fact-checks or hoax analyses.

Rules:
- Keep queries concise (5-12 words), high-signal, and search-engine friendly.
- Never repeat essentially identical queries for the same claim.
- Ensure every query references the correct claim_id."""


class SearchPlanner:
    """Generates balanced multi-angle queries for extracted claims."""

    def __init__(self, llm: LLMService, settings: Settings) -> None:
        self.llm = llm
        self.settings = settings

    async def plan_queries(
        self,
        claims: List[ExtractedClaim],
        research_depth: ResearchDepth,
    ) -> List[SearchQueryPlan]:
        if not claims:
            return []

        per_claim_limit = (
            self.settings.max_queries_per_claim_deep
            if research_depth == ResearchDepth.DEEP
            else self.settings.max_queries_per_claim_standard
        )

        angles_hint = (
            "all 5 angles (neutral, supporting, contradicting, official_primary, fact_check)"
            if per_claim_limit >= 5
            else f"{per_claim_limit} distinct angles prioritizing neutral, contradicting, and official_primary/fact_check"
        )

        claims_payload = [
            {
                "claim_id": c.claim_id,
                "resolved_text": c.resolved_text,
                "entities": c.entities.model_dump(),
                "temporal_anchor": c.temporal_anchor,
            }
            for c in claims
        ]

        prompt = f"""Generate up to {per_claim_limit} distinct search queries per claim covering {angles_hint}.

Claims to investigate:
{json.dumps(claims_payload, ensure_ascii=False, indent=2)}

Return structured JSON matching SearchPlanOutput."""

        result = await self.llm.generate_structured(
            prompt=prompt,
            system_instruction=SEARCH_PLANNER_SYSTEM_PROMPT,
            response_schema=SearchPlanOutput,
            temperature=self.settings.llm_temperature,
        )

        valid_ids = {c.claim_id for c in claims}
        seen_queries: Set[str] = set()
        per_claim_counts: dict[str, int] = {c.claim_id: 0 for c in claims}
        planned: List[SearchQueryPlan] = []

        for q in result.queries:
            cid = q.claim_id if q.claim_id in valid_ids else claims[0].claim_id
            query_clean = re.sub(r"\s+", " ", q.query).strip()
            if not query_clean:
                continue
            norm_key = f"{cid}::{query_clean.lower()}"
            if norm_key in seen_queries:
                continue
            if per_claim_counts[cid] >= per_claim_limit:
                continue
            seen_queries.add(norm_key)
            per_claim_counts[cid] += 1
            planned.append(
                SearchQueryPlan(
                    claim_id=cid,
                    query=query_clean,
                    angle=q.angle,
                    rationale=q.rationale,
                )
            )

        # Guarantee at least a neutral + contradicting query if LLM under-produced for any claim
        for claim in claims:
            if per_claim_counts[claim.claim_id] == 0:
                fallback_neutral = SearchQueryPlan(
                    claim_id=claim.claim_id,
                    query=claim.resolved_text[:120],
                    angle=SearchAngle.NEUTRAL,
                    rationale="Fallback neutral factual query.",
                )
                fallback_contra = SearchQueryPlan(
                    claim_id=claim.claim_id,
                    query=f"{claim.resolved_text[:90]} fact check false",
                    angle=SearchAngle.CONTRADICTING,
                    rationale="Fallback contradicting/fact-check query.",
                )
                planned.extend([fallback_neutral, fallback_contra])

        return planned
