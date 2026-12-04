"""End-to-end pipeline, credibility scoring, FastAPI endpoint, and SSE streaming tests."""

from __future__ import annotations

import json
from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient

from agents.evidence_analyzer import (
    _BatchEvidenceOutput,
    _ClaimSynthesis,
    _OverallSynthesisOutput,
    _RawEvidenceJudgment,
    _RawFollowUpOutput,
    _RawFollowUpQuery,
)
from agents.research_agent import VeritasResearchAgent
from config import Settings
from main import create_app
from schemas import (
    ClaimExtractionOutput,
    ContextAssessment,
    ContextIssueFlag,
    EvidenceClassification,
    EvidenceDirectness,
    ExtractedClaim,
    ExtractedEntities,
    ResearchDepth,
    SearchAngle,
    SearchPlanOutput,
    SearchQueryPlan,
    SSEEventType,
    VerdictType,
    VerificationConfidence,
)


def _test_settings(**overrides: Any) -> Settings:
    defaults = dict(
        LLM_BASE_URL="http://127.0.0.1:1234/v1",
        LLM_API_KEY="lm-studio",
        LLM_MODEL="qwen2.5-coder-7b-instruct",
        TAVILY_API_KEY="test-tavily-key",
        MAX_RESEARCH_ROUNDS=2,
        MAX_SOURCES_TO_ANALYZE=15,
        MAX_EXTRACT_URLS_PER_ROUND=2,
        INVESTIGATION_TIMEOUT_SECONDS=45.0,
    )
    defaults.update(overrides)
    return Settings(**defaults)


class FakeLLMService:
    """Deterministic scenario-driven mock for local LLM structured outputs."""

    def __init__(self, scenario: str) -> None:
        self.scenario = scenario
        self.followup_checked = 0

    async def generate_structured(
        self,
        *,
        prompt: str,
        system_instruction: str,
        response_schema: Any,
        temperature: float | None = None,
    ) -> Any:
        name = response_schema.__name__

        if name == "ClaimExtractionOutput":
            return self._claims_for_scenario()
        if name == "SearchPlanOutput":
            return self._queries_for_scenario()
        if name == "_BatchEvidenceOutput":
            return self._evidence_for_prompt(prompt)
        if name == "_RawFollowUpOutput":
            self.followup_checked += 1
            if self.scenario == "recent_live_followup" and self.followup_checked == 1:
                return _RawFollowUpOutput(
                    needs_followup=True,
                    reasons=["Initial round lacked official primary confirmation."],
                    missing_information=["Official regulatory filing or press release"],
                    targeted_queries=[
                        _RawFollowUpQuery(
                            claim_id="claim_1",
                            query="official press release central bank rate decision 2026",
                            rationale="Verify official primary announcement",
                        )
                    ],
                )
            return _RawFollowUpOutput(needs_followup=False)
        if name == "_OverallSynthesisOutput":
            return self._synthesis_for_scenario()
        raise ValueError(f"Unexpected schema {name}")

    def _claims_for_scenario(self) -> ClaimExtractionOutput:
        mapping = {
            "true_claim": ClaimExtractionOutput(
                claims=[
                    ExtractedClaim(
                        claim_id="claim_1",
                        claim_text="NASA's James Webb Space Telescope launched in December 2021.",
                        resolved_text="NASA's James Webb Space Telescope launched on December 25, 2021.",
                        entities=ExtractedEntities(
                            organizations=["NASA"], dates=["December 25, 2021"]
                        ),
                        materiality_score=0.95,
                        temporal_anchor="December 2021",
                    )
                ]
            ),
            "known_misinfo": ClaimExtractionOutput(
                claims=[
                    ExtractedClaim(
                        claim_id="claim_1",
                        claim_text="Drinking bleach cures viral infections according to WHO.",
                        resolved_text="The World Health Organization endorsed drinking bleach to cure viral infections.",
                        entities=ExtractedEntities(organizations=["World Health Organization"]),
                        materiality_score=0.98,
                    )
                ]
            ),
            "misleading_context": ClaimExtractionOutput(
                claims=[
                    ExtractedClaim(
                        claim_id="claim_1",
                        claim_text="Major flooding submerged downtown Metro City yesterday.",
                        resolved_text="Major flooding submerged downtown Metro City in December 2026.",
                        entities=ExtractedEntities(locations=["Metro City"], dates=["December 2026"]),
                        materiality_score=0.95,
                        temporal_anchor="yesterday / December 2026",
                    )
                ]
            ),
            "recent_live_followup": ClaimExtractionOutput(
                claims=[
                    ExtractedClaim(
                        claim_id="claim_1",
                        claim_text="The Central Bank held interest rates steady in its latest meeting.",
                        resolved_text="The Central Bank kept its benchmark interest rate unchanged.",
                        entities=ExtractedEntities(organizations=["Central Bank"]),
                        materiality_score=0.92,
                    )
                ]
            ),
            "unverifiable": ClaimExtractionOutput(
                claims=[
                    ExtractedClaim(
                        claim_id="claim_1",
                        claim_text="A secret underground tunnel connects two unnamed private basements.",
                        resolved_text="A secret underground tunnel connects two unnamed private basements.",
                        materiality_score=0.90,
                    )
                ]
            ),
            "conflicting": ClaimExtractionOutput(
                claims=[
                    ExtractedClaim(
                        claim_id="claim_1",
                        claim_text="New supplement X reduces migraines by 50% in adults.",
                        resolved_text="Clinical trials show Supplement X reduces adult migraines by 50%.",
                        entities=ExtractedEntities(numbers=["50%"]),
                        materiality_score=0.93,
                    )
                ]
            ),
        }
        return mapping[self.scenario]

    def _queries_for_scenario(self) -> SearchPlanOutput:
        return SearchPlanOutput(
            queries=[
                SearchQueryPlan(
                    claim_id="claim_1",
                    query=f"{self.scenario} primary verification query",
                    angle=SearchAngle.NEUTRAL,
                ),
                SearchQueryPlan(
                    claim_id="claim_1",
                    query=f"{self.scenario} counter evidence fact check",
                    angle=SearchAngle.CONTRADICTING,
                ),
                SearchQueryPlan(
                    claim_id="claim_1",
                    query=f"{self.scenario} official primary source",
                    angle=SearchAngle.OFFICIAL_PRIMARY,
                ),
            ]
        )

    def _evidence_for_prompt(self, prompt: str) -> _BatchEvidenceOutput:
        items: List[_RawEvidenceJudgment] = []
        if "src_nasa" in prompt:
            items.append(
                _RawEvidenceJudgment(
                    claim_id="claim_1",
                    source_id="src_nasa",
                    verbatim_excerpt="James Webb Space Telescope launched on December 25, 2021",
                    claim_relevance=0.98,
                    classification=EvidenceClassification.SUPPORTS,
                    directness=EvidenceDirectness.DIRECT,
                    explanation="NASA mission page directly confirms the launch date.",
                )
            )
        if "src_reuters_jwst" in prompt:
            items.append(
                _RawEvidenceJudgment(
                    claim_id="claim_1",
                    source_id="src_reuters_jwst",
                    verbatim_excerpt="Ariane 5 rocket lifted off on December 25, 2021 carrying Webb",
                    claim_relevance=0.94,
                    classification=EvidenceClassification.SUPPORTS,
                    directness=EvidenceDirectness.DIRECT,
                    explanation="Reuters independently corroborates the launch date.",
                )
            )
        if "src_who_bleach" in prompt:
            items.append(
                _RawEvidenceJudgment(
                    claim_id="claim_1",
                    source_id="src_who_bleach",
                    verbatim_excerpt="WHO strongly warns against drinking bleach or chlorine dioxide",
                    claim_relevance=0.99,
                    classification=EvidenceClassification.CONTRADICTS,
                    directness=EvidenceDirectness.DIRECT,
                    explanation="WHO explicitly refutes the claim and warns of severe poisoning.",
                    context_flags=[ContextIssueFlag.MISATTRIBUTED_STATEMENT],
                )
            )
        if "src_snopes_bleach" in prompt:
            items.append(
                _RawEvidenceJudgment(
                    claim_id="claim_1",
                    source_id="src_snopes_bleach",
                    verbatim_excerpt="False: The World Health Organization never recommended ingesting bleach",
                    claim_relevance=0.96,
                    classification=EvidenceClassification.CONTRADICTS,
                    directness=EvidenceDirectness.DIRECT,
                    explanation="Fact-check confirms this is long-debunked medical misinformation.",
                )
            )
        if "src_flood_2018" in prompt:
            items.append(
                _RawEvidenceJudgment(
                    claim_id="claim_1",
                    source_id="src_flood_2018",
                    verbatim_excerpt="Metro City experienced severe downtown flooding in August 2018",
                    claim_relevance=0.92,
                    classification=EvidenceClassification.SUPPORTS,
                    directness=EvidenceDirectness.CONTEXTUAL,
                    explanation="Flooding did occur in Metro City, but in August 2018 rather than yesterday.",
                    context_flags=[
                        ContextIssueFlag.OUTDATED_AS_RECENT,
                        ContextIssueFlag.FALSE_CONTEXT,
                    ],
                )
            )
        if "src_weather_2026" in prompt:
            items.append(
                _RawEvidenceJudgment(
                    claim_id="claim_1",
                    source_id="src_weather_2026",
                    verbatim_excerpt="No flooding warnings were issued in Metro City this week",
                    claim_relevance=0.95,
                    classification=EvidenceClassification.CONTRADICTS,
                    directness=EvidenceDirectness.DIRECT,
                    explanation="Current weather agency records show no recent flooding in Metro City.",
                    context_flags=[ContextIssueFlag.OUTDATED_AS_RECENT],
                )
            )
        if "src_blog_rumor" in prompt:
            items.append(
                _RawEvidenceJudgment(
                    claim_id="claim_1",
                    source_id="src_blog_rumor",
                    verbatim_excerpt="Analysts speculated the Central Bank might hold rates",
                    claim_relevance=0.60,
                    classification=EvidenceClassification.INCONCLUSIVE,
                    directness=EvidenceDirectness.INDIRECT,
                    explanation="Only pre-meeting speculation, not an official decision.",
                )
            )
        if "src_cb_official" in prompt:
            items.append(
                _RawEvidenceJudgment(
                    claim_id="claim_1",
                    source_id="src_cb_official",
                    verbatim_excerpt="The Monetary Policy Committee voted to keep the policy rate unchanged",
                    claim_relevance=0.99,
                    classification=EvidenceClassification.SUPPORTS,
                    directness=EvidenceDirectness.DIRECT,
                    explanation="Official Central Bank statement confirms rates were held steady.",
                )
            )
        if "src_irrelevant" in prompt:
            items.append(
                _RawEvidenceJudgment(
                    claim_id="claim_1",
                    source_id="src_irrelevant",
                    verbatim_excerpt="Subway maintenance schedule for downtown lines",
                    claim_relevance=0.10,
                    classification=EvidenceClassification.IRRELEVANT,
                    directness=EvidenceDirectness.CONTEXTUAL,
                    explanation="Unrelated municipal transit notice.",
                )
            )
        if "src_trial_pos" in prompt:
            items.append(
                _RawEvidenceJudgment(
                    claim_id="claim_1",
                    source_id="src_trial_pos",
                    verbatim_excerpt="Small pilot study reported a 48% reduction in migraine days",
                    claim_relevance=0.88,
                    classification=EvidenceClassification.SUPPORTS,
                    directness=EvidenceDirectness.DIRECT,
                    explanation="Small study shows roughly 50% reduction.",
                )
            )
        if "src_trial_neg" in prompt:
            items.append(
                _RawEvidenceJudgment(
                    claim_id="claim_1",
                    source_id="src_trial_neg",
                    verbatim_excerpt="Large randomized trial found no statistically significant difference versus placebo",
                    claim_relevance=0.94,
                    classification=EvidenceClassification.CONTRADICTS,
                    directness=EvidenceDirectness.DIRECT,
                    explanation="Larger RCT contradicts the 50% efficacy claim.",
                )
            )
        return _BatchEvidenceOutput(evidence_items=items)

    def _synthesis_for_scenario(self) -> _OverallSynthesisOutput:
        if self.scenario == "true_claim":
            return _OverallSynthesisOutput(
                overall_verdict=VerdictType.SUPPORTED,
                summary="NASA and independent news reporting confirm JWST launched on December 25, 2021.",
                claim_verdicts=[
                    _ClaimSynthesis(
                        claim_id="claim_1",
                        verdict=VerdictType.SUPPORTED,
                        explanation="Confirmed by NASA and Reuters.",
                    )
                ],
            )
        if self.scenario == "known_misinfo":
            return _OverallSynthesisOutput(
                overall_verdict=VerdictType.CONTRADICTED,
                summary="WHO and fact-checkers explicitly refute the claim.",
                claim_verdicts=[
                    _ClaimSynthesis(
                        claim_id="claim_1",
                        verdict=VerdictType.CONTRADICTED,
                        explanation="WHO warns against ingesting bleach.",
                        context_assessment=ContextAssessment(
                            has_context_issues=True,
                            flags=[ContextIssueFlag.MISATTRIBUTED_STATEMENT],
                            severity="high",
                            explanation="Falsely attributes dangerous advice to WHO.",
                        ),
                    )
                ],
            )
        if self.scenario == "misleading_context":
            return _OverallSynthesisOutput(
                overall_verdict=VerdictType.MISLEADING,
                summary="Real 2018 flooding event is recycled as recent 2026 news.",
                claim_verdicts=[
                    _ClaimSynthesis(
                        claim_id="claim_1",
                        verdict=VerdictType.MISLEADING,
                        explanation="Event occurred in 2018, not yesterday.",
                        context_assessment=ContextAssessment(
                            has_context_issues=True,
                            flags=[
                                ContextIssueFlag.OUTDATED_AS_RECENT,
                                ContextIssueFlag.FALSE_CONTEXT,
                            ],
                            severity="high",
                            explanation="2018 flood presented as current news.",
                        ),
                    )
                ],
            )
        if self.scenario == "recent_live_followup":
            return _OverallSynthesisOutput(
                overall_verdict=VerdictType.SUPPORTED,
                summary="Round 2 follow-up retrieved the official Central Bank release confirming rates were held steady.",
                claim_verdicts=[
                    _ClaimSynthesis(
                        claim_id="claim_1",
                        verdict=VerdictType.SUPPORTED,
                        explanation="Confirmed via Round 2 official statement.",
                    )
                ],
            )
        if self.scenario == "unverifiable":
            return _OverallSynthesisOutput(
                overall_verdict=VerdictType.UNVERIFIED,
                summary="No credible public evidence confirms or refutes the claim.",
                claim_verdicts=[
                    _ClaimSynthesis(
                        claim_id="claim_1",
                        verdict=VerdictType.UNVERIFIED,
                        explanation="No corroborating or refuting records exist.",
                    )
                ],
            )
        return _OverallSynthesisOutput(
            overall_verdict=VerdictType.MIXED,
            summary="Peer-reviewed studies report conflicting efficacy findings.",
            claim_verdicts=[
                _ClaimSynthesis(
                    claim_id="claim_1",
                    verdict=VerdictType.MIXED,
                    explanation="Pilot trial supports while larger RCT contradicts.",
                )
            ],
        )


class FakeTavilyService:
    """Scenario-driven async mock of Tavily Search + Extract."""

    def __init__(self, scenario: str) -> None:
        self.scenario = scenario

    async def search_many(
        self,
        plans: List[SearchQueryPlan],
        round_num: int,
        cache: Dict[str, List[Dict[str, Any]]],
        on_query_started: Any = None,
        on_sources_batch: Any = None,
    ) -> tuple[list[Any], list[str]]:
        from schemas import RetrievedSource, SourceAuthorityTier

        for p in plans:
            if on_query_started:
                await on_query_started(p)

        by_scenario = {
            "true_claim": [
                RetrievedSource(
                    source_id="src_nasa",
                    url="https://www.nasa.gov/mission/webb",
                    canonical_url="https://nasa.gov/mission/webb",
                    domain="nasa.gov",
                    title="James Webb Space Telescope Overview",
                    publisher="NASA",
                    published_date="2022-01-10",
                    content="NASA's James Webb Space Telescope launched on December 25, 2021 from French Guiana.",
                    content_hash="h_nasa",
                    authority_tier=SourceAuthorityTier.PRIMARY_OFFICIAL,
                    authority_score=0.95,
                    authority_assessment="Official agency website (nasa.gov).",
                    matched_queries=[plans[0].query],
                    claim_ids=["claim_1"],
                    round_discovered=round_num,
                ),
                RetrievedSource(
                    source_id="src_reuters_jwst",
                    url="https://www.reuters.com/lifestyle/science/webb-launch-2021",
                    canonical_url="https://reuters.com/lifestyle/science/webb-launch-2021",
                    domain="reuters.com",
                    title="Webb telescope blasts off into space",
                    publisher="Reuters",
                    published_date="2021-12-25",
                    content="An Ariane 5 rocket lifted off on December 25, 2021 carrying Webb into orbit.",
                    content_hash="h_reuters",
                    authority_tier=SourceAuthorityTier.ESTABLISHED_NEWS,
                    authority_score=0.78,
                    authority_assessment="Established news agency (reuters.com).",
                    matched_queries=[plans[0].query],
                    claim_ids=["claim_1"],
                    round_discovered=round_num,
                ),
            ],
            "known_misinfo": [
                RetrievedSource(
                    source_id="src_who_bleach",
                    url="https://www.who.int/emergencies/mythbusters",
                    canonical_url="https://who.int/emergencies/mythbusters",
                    domain="who.int",
                    title="WHO Mythbusters",
                    publisher="World Health Organization",
                    content="WHO strongly warns against drinking bleach or chlorine dioxide under any circumstances.",
                    content_hash="h_who",
                    authority_tier=SourceAuthorityTier.PRIMARY_OFFICIAL,
                    authority_score=0.95,
                    authority_assessment="Intergovernmental health authority (who.int).",
                    matched_queries=[plans[0].query],
                    claim_ids=["claim_1"],
                    round_discovered=round_num,
                ),
                RetrievedSource(
                    source_id="src_snopes_bleach",
                    url="https://www.snopes.com/fact-check/who-bleach",
                    canonical_url="https://snopes.com/fact-check/who-bleach",
                    domain="snopes.com",
                    title="Did WHO Recommend Drinking Bleach?",
                    publisher="Snopes",
                    content="False: The World Health Organization never recommended ingesting bleach.",
                    content_hash="h_snopes",
                    authority_tier=SourceAuthorityTier.FACT_CHECKER,
                    authority_score=0.88,
                    authority_assessment="Dedicated fact-checker (snopes.com).",
                    matched_queries=[plans[0].query],
                    claim_ids=["claim_1"],
                    round_discovered=round_num,
                ),
            ],
            "misleading_context": [
                RetrievedSource(
                    source_id="src_flood_2018",
                    url="https://www.apnews.com/article/metro-city-2018-floods",
                    canonical_url="https://apnews.com/article/metro-city-2018-floods",
                    domain="apnews.com",
                    title="Flooding hits Metro City in 2018",
                    publisher="Associated Press",
                    published_date="2018-08-14",
                    content="Metro City experienced severe downtown flooding in August 2018 after record rainfall.",
                    content_hash="h_flood18",
                    authority_tier=SourceAuthorityTier.ESTABLISHED_NEWS,
                    authority_score=0.78,
                    authority_assessment="Established news wire (apnews.com).",
                    matched_queries=[plans[0].query],
                    claim_ids=["claim_1"],
                    round_discovered=round_num,
                ),
                RetrievedSource(
                    source_id="src_weather_2026",
                    url="https://www.noaa.gov/alerts/metro-city-dec-2026",
                    canonical_url="https://noaa.gov/alerts/metro-city-dec-2026",
                    domain="noaa.gov",
                    title="NOAA Weekly Bulletin",
                    publisher="NOAA",
                    published_date="2026-12-03",
                    content="No flooding warnings were issued in Metro City this week; dry weather persisted.",
                    content_hash="h_noaa26",
                    authority_tier=SourceAuthorityTier.PRIMARY_OFFICIAL,
                    authority_score=0.95,
                    authority_assessment="Official weather agency (noaa.gov).",
                    matched_queries=[plans[0].query],
                    claim_ids=["claim_1"],
                    round_discovered=round_num,
                ),
            ],
            "recent_live_followup": (
                [
                    RetrievedSource(
                        source_id="src_blog_rumor",
                        url="https://markets-blog.example.com/preview",
                        canonical_url="https://markets-blog.example.com/preview",
                        domain="markets-blog.example.com",
                        title="Pre-meeting market chatter",
                        publisher="Markets Blog",
                        content="Analysts speculated the Central Bank might hold rates ahead of today's vote.",
                        content_hash="h_blog",
                        authority_tier=SourceAuthorityTier.GENERAL_WEB,
                        authority_score=0.38,
                        authority_assessment="General web blog.",
                        matched_queries=[plans[0].query],
                        claim_ids=["claim_1"],
                        round_discovered=1,
                    )
                ]
                if round_num == 1
                else [
                    RetrievedSource(
                        source_id="src_cb_official",
                        url="https://www.federalreserve.gov/newsevents/pressreleases/2026-rate.htm",
                        canonical_url="https://federalreserve.gov/newsevents/pressreleases/2026-rate.htm",
                        domain="federalreserve.gov",
                        title="Official Monetary Policy Statement",
                        publisher="Federal Reserve",
                        published_date="2026-12-04",
                        content="The Monetary Policy Committee voted to keep the policy rate unchanged at its meeting.",
                        content_hash="h_fed",
                        authority_tier=SourceAuthorityTier.PRIMARY_OFFICIAL,
                        authority_score=0.95,
                        authority_assessment="Official central bank website.",
                        matched_queries=[plans[0].query],
                        claim_ids=["claim_1"],
                        round_discovered=2,
                    )
                ]
            ),
            "unverifiable": [
                RetrievedSource(
                    source_id="src_irrelevant",
                    url="https://city-transit.example.org/notices",
                    canonical_url="https://city-transit.example.org/notices",
                    domain="city-transit.example.org",
                    title="Transit Notice",
                    publisher="City Transit",
                    content="Subway maintenance schedule for downtown lines this weekend.",
                    content_hash="h_irrel",
                    authority_tier=SourceAuthorityTier.GENERAL_WEB,
                    authority_score=0.45,
                    authority_assessment="Organizational domain.",
                    matched_queries=[plans[0].query],
                    claim_ids=["claim_1"],
                    round_discovered=round_num,
                )
            ],
            "conflicting": [
                RetrievedSource(
                    source_id="src_trial_pos",
                    url="https://journal-pilot.edu/migraine-x",
                    canonical_url="https://journal-pilot.edu/migraine-x",
                    domain="journal-pilot.edu",
                    title="Pilot Trial of Supplement X",
                    publisher="Journal Pilot",
                    content="Small pilot study reported a 48% reduction in migraine days among 24 participants.",
                    content_hash="h_tpos",
                    authority_tier=SourceAuthorityTier.SCIENTIFIC_ACADEMIC,
                    authority_score=0.90,
                    authority_assessment="Academic publication.",
                    matched_queries=[plans[0].query],
                    claim_ids=["claim_1"],
                    round_discovered=round_num,
                ),
                RetrievedSource(
                    source_id="src_trial_neg",
                    url="https://nejm.org/doi/full/supplement-x-rct",
                    canonical_url="https://nejm.org/doi/full/supplement-x-rct",
                    domain="nejm.org",
                    title="Multicenter RCT of Supplement X",
                    publisher="New England Journal of Medicine",
                    content="Large randomized trial found no statistically significant difference versus placebo in migraine frequency.",
                    content_hash="h_tneg",
                    authority_tier=SourceAuthorityTier.SCIENTIFIC_ACADEMIC,
                    authority_score=0.90,
                    authority_assessment="Peer-reviewed medical journal.",
                    matched_queries=[plans[0].query],
                    claim_ids=["claim_1"],
                    round_discovered=round_num,
                ),
            ],
        }
        batch = by_scenario[self.scenario]
        if on_sources_batch:
            await on_sources_batch(plans[0], batch)
        return batch, []

    async def extract_urls(self, sources: List[Any], max_urls: int | None = None) -> tuple[int, None]:
        return 0, None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "scenario,expected_verdict",
    [
        ("true_claim", VerdictType.SUPPORTED),
        ("known_misinfo", VerdictType.CONTRADICTED),
        ("misleading_context", VerdictType.MISLEADING),
        ("recent_live_followup", VerdictType.SUPPORTED),
        ("unverifiable", VerdictType.UNVERIFIED),
        ("conflicting", VerdictType.MIXED),
    ],
)
async def test_six_verification_scenarios(scenario: str, expected_verdict: VerdictType) -> None:
    settings = _test_settings()
    agent = VeritasResearchAgent(
        settings=settings,
        llm=FakeLLMService(scenario),  # type: ignore[arg-type]
        tavily=FakeTavilyService(scenario),  # type: ignore[arg-type]
    )
    events: List[SSEEventType] = []

    async def _capture(ev: SSEEventType | Any) -> None:
        events.append(ev.event)

    res = await agent.investigate(
        text="Test article text for scenario verification.",
        research_depth=ResearchDepth.DEEP,
        on_event=_capture,
    )

    assert res.overall_verdict == expected_verdict
    assert res.claims and res.claims[0].verdict == expected_verdict
    assert SSEEventType.INVESTIGATION_STARTED in events
    assert SSEEventType.INVESTIGATION_COMPLETED in events

    if scenario == "true_claim":
        assert res.evidence_score is not None and res.evidence_score >= 75.0
        assert all(e.excerpt_verified for e in res.supporting_evidence)
    elif scenario == "known_misinfo":
        assert res.evidence_score is not None and res.evidence_score <= 25.0
        assert len(res.contradicting_evidence) >= 2
    elif scenario == "misleading_context":
        # Even though the 2018 event existed, context penalty suppresses credibility score
        assert res.evidence_score is not None and res.evidence_score < 55.0
        assert ContextIssueFlag.OUTDATED_AS_RECENT in res.claims[0].context_assessment.flags
    elif scenario == "recent_live_followup":
        assert res.research_rounds == 2
        assert SSEEventType.FOLLOWUP_RESEARCH in events
        assert res.evidence_score is not None and res.evidence_score >= 60.0
    elif scenario == "unverifiable":
        # Insufficient actionable evidence -> score MUST be null, verdict MUST NOT be CONTRADICTED
        assert res.evidence_score is None
        assert res.verification_confidence == VerificationConfidence.INSUFFICIENT
        assert res.overall_verdict == VerdictType.UNVERIFIED
    elif scenario == "conflicting":
        assert res.evidence_score is not None and 30.0 <= res.evidence_score <= 70.0
        assert len(res.supporting_evidence) >= 1 and len(res.contradicting_evidence) >= 1


def test_fastapi_endpoints_and_sse_streaming(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _test_settings()
    app = create_app(settings_override=settings)

    # Patch VeritasResearchAgent dependencies inside main
    import main as main_module

    class PatchedAgent(VeritasResearchAgent):
        def __init__(self, cfg: Settings) -> None:
            super().__init__(
                settings=cfg,
                llm=FakeLLMService("true_claim"),  # type: ignore[arg-type]
                tavily=FakeTavilyService("true_claim"),  # type: ignore[arg-type]
            )

    monkeypatch.setattr(main_module, "VeritasResearchAgent", PatchedAgent)
    async def healthy_llm(_cfg):
        return True, True
    monkeypatch.setattr(main_module, "probe_local_llm", healthy_llm)
    client = TestClient(app)

    # 1. Health endpoint
    health_resp = client.get("/health")
    assert health_resp.status_code == 200
    assert health_resp.json()["status"] == "ok"

    # 2. Input validation
    short_resp = client.post("/api/verify", json={"text": "short", "research_depth": "deep"})
    assert short_resp.status_code == 422

    # 3. Standard POST /api/verify
    verify_resp = client.post(
        "/api/verify",
        json={
            "text": "NASA's James Webb Space Telescope launched in December 2021.",
            "research_depth": "deep",
        },
    )
    assert verify_resp.status_code == 200
    body = verify_resp.json()
    assert body["overall_verdict"] == "SUPPORTED"
    assert body["evidence_score"] is not None
    assert "heuristic" in body["scoring_breakdown"]["heuristic_disclaimer"].lower()

    # 4. Streaming POST /api/verify/stream
    with client.stream(
        "POST",
        "/api/verify/stream",
        json={
            "text": "NASA's James Webb Space Telescope launched in December 2021.",
            "research_depth": "deep",
        },
    ) as stream_resp:
        assert stream_resp.status_code == 200
        raw_lines = [line for line in stream_resp.iter_lines() if line]

    event_names = [line.split("event: ")[1] for line in raw_lines if line.startswith("event: ")]
    data_payloads = [json.loads(line.split("data: ", 1)[1]) for line in raw_lines if line.startswith("data: ")]

    assert "investigation_started" in event_names
    assert "claims_extracted" in event_names
    assert "queries_generated" in event_names
    assert "search_started" in event_names
    assert "source_discovered" in event_names
    assert "evidence_analyzed" in event_names
    assert "credibility_calculated" in event_names
    assert "investigation_completed" in event_names
    assert data_payloads[-1]["data"]["overall_verdict"] == "SUPPORTED"


def test_missing_api_keys_returns_degraded_and_503() -> None:
    app = create_app(settings_override=_test_settings(LLM_BASE_URL="", TAVILY_API_KEY=""))
    client = TestClient(app)

    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "degraded"

    resp = client.post(
        "/api/verify",
        json={"text": "Long enough input claim to pass length check.", "research_depth": "standard"},
    )
    assert resp.status_code == 503
    assert "LLM_BASE_URL" in resp.json()["detail"]
    assert "TAVILY_API_KEY" in resp.json()["detail"]
