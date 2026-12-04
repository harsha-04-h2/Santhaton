"""Deterministic Python credibility scoring engine for VERITAS."""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from config import Settings
from schemas import (
    ClaimVerificationResult,
    ContextIssueFlag,
    EvidenceClassification,
    EvidenceCoverage,
    EvidenceDirectness,
    EvidenceItem,
    HybridScoringDetails,
    RetrievedSource,
    ScoringBreakdown,
    VerdictType,
    VerificationConfidence,
)

_DIRECTNESS_WEIGHT = {
    EvidenceDirectness.DIRECT: 1.0,
    EvidenceDirectness.INDIRECT: 0.74,
    EvidenceDirectness.CONTEXTUAL: 0.52,
}

_CONTEXT_SEVERITY_PENALTY = {
    "none": 0.0,
    "low": 8.0,
    "moderate": 22.0,
    "high": 40.0,
}


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _deduplicate_independent_evidence(
    items: List[EvidenceItem],
    source_map: Dict[str, RetrievedSource],
) -> Tuple[List[EvidenceItem], int]:
    """
    Collapse syndicated duplicates so wire-service copies cannot inflate credibility.
    Keeps the highest-weighted representative per (claim_id, syndication_group_id, classification).
    Returns (independent_items, collapsed_count).
    """
    best_by_group: Dict[Tuple[str, str, EvidenceClassification], EvidenceItem] = {}
    collapsed = 0

    for item in items:
        if item.classification not in {
            EvidenceClassification.SUPPORTS,
            EvidenceClassification.CONTRADICTS,
        }:
            continue
        src = source_map.get(item.source_id)
        group_id = item.syndication_group_id or (src.syndication_group_id if src else item.source_id)
        key = (item.claim_id, group_id, item.classification)

        auth = src.authority_score if src else 0.4
        score = auth * max(item.claim_relevance, 0.1) * _DIRECTNESS_WEIGHT[item.directness]

        existing = best_by_group.get(key)
        if existing is None:
            best_by_group[key] = item
        else:
            collapsed += 1
            ex_src = source_map.get(existing.source_id)
            ex_auth = ex_src.authority_score if ex_src else 0.4
            ex_score = (
                ex_auth
                * max(existing.claim_relevance, 0.1)
                * _DIRECTNESS_WEIGHT[existing.directness]
            )
            if score > ex_score:
                best_by_group[key] = item

    return list(best_by_group.values()), collapsed


def compute_credibility_score(
    *,
    claims: List[ClaimVerificationResult],
    evidence_items: List[EvidenceItem],
    sources: List[RetrievedSource],
    settings: Settings,
    nlp_score: Optional[float] = None,
) -> Tuple[Optional[float], VerificationConfidence, EvidenceCoverage, ScoringBreakdown]:
    """
    Compute deterministic heuristic credibility score (0-100, or None when evidence is insufficient).
    Note: Scores are heuristic estimates, NOT calibrated statistical probabilities.
    """
    source_map: Dict[str, RetrievedSource] = {s.source_id: s for s in sources}
    actionable_all = [
        e
        for e in evidence_items
        if e.classification
        in {EvidenceClassification.SUPPORTS, EvidenceClassification.CONTRADICTS}
    ]
    independent_items, collapsed_dups = _deduplicate_independent_evidence(
        actionable_all, source_map
    )

    if not claims or not independent_items:
        hybrid = _build_hybrid_details(settings, None, nlp_score)
        return (
            None,
            VerificationConfidence.INSUFFICIENT,
            EvidenceCoverage.INSUFFICIENT,
            ScoringBreakdown(
                syndicated_duplicates_collapsed=collapsed_dups,
                factors_explanation=[
                    "Insufficient independent supporting or contradicting evidence was retrieved to compute a numeric credibility score."
                ],
                hybrid_scoring=hybrid,
            ),
        )

    support_weights: List[float] = []
    contradict_weights: List[float] = []
    support_groups = set()
    contradict_groups = set()

    rel_values: List[float] = []
    auth_values: List[float] = []
    dir_values: List[float] = []

    for item in independent_items:
        src = source_map.get(item.source_id)
        auth = src.authority_score if src else 0.4
        rel = _clamp(item.claim_relevance, 0.0, 1.0)
        dir_w = _DIRECTNESS_WEIGHT[item.directness]
        quote_w = 1.0 if item.excerpt_verified else 0.85

        weight = auth * (0.4 + 0.6 * rel) * dir_w * quote_w
        group_id = item.syndication_group_id or (src.syndication_group_id if src else item.source_id)

        rel_values.append(rel * 100.0)
        auth_values.append(auth * 100.0)
        dir_values.append(dir_w * 100.0)

        if item.classification == EvidenceClassification.SUPPORTS:
            support_weights.append(weight)
            support_groups.add(group_id)
        elif item.classification == EvidenceClassification.CONTRADICTS:
            contradict_weights.append(weight)
            contradict_groups.add(group_id)

    total_support = sum(support_weights)
    total_contradict = sum(contradict_weights)
    total_weight = total_support + total_contradict

    if total_weight <= 0.0:
        hybrid = _build_hybrid_details(settings, None, nlp_score)
        return (
            None,
            VerificationConfidence.INSUFFICIENT,
            EvidenceCoverage.INSUFFICIENT,
            ScoringBreakdown(
                syndicated_duplicates_collapsed=collapsed_dups,
                factors_explanation=[
                    "Retrieved sources carried zero actionable weight after relevance and authority checks."
                ],
                hybrid_scoring=hybrid,
            ),
        )

    # Balance in [-100, +100]
    balance = ((total_support - total_contradict) / total_weight) * 100.0
    support_ratio = total_support / total_weight  # [0, 1]

    # Strength saturation: prevent 1 weak blog from scoring 100 or 0
    evidence_strength = _clamp(total_weight / 1.65, 0.0, 1.0)
    raw_score = 50.0 + evidence_strength * (support_ratio * 100.0 - 50.0)

    # Context penalty across claims
    max_context_penalty = 0.0
    flagged_issues: List[str] = []
    for c in claims:
        ca = c.context_assessment
        sev_pen = _CONTEXT_SEVERITY_PENALTY.get(ca.severity, 0.0)
        if ContextIssueFlag.SATIRE_AS_FACT in ca.flags:
            sev_pen = max(sev_pen, 45.0)
        if ContextIssueFlag.FALSE_CONTEXT in ca.flags or ContextIssueFlag.OUTDATED_AS_RECENT in ca.flags:
            sev_pen = max(sev_pen, 25.0)
        if sev_pen > max_context_penalty:
            max_context_penalty = sev_pen
        for f in ca.flags:
            if f.value not in flagged_issues:
                flagged_issues.append(f.value)

    contextual_accuracy = _clamp(100.0 - (max_context_penalty * 2.0), 0.0, 100.0)
    final_score = round(_clamp(raw_score - max_context_penalty, 0.0, 100.0), 1)

    # Source independence metric (unique groups vs total actionable items)
    unique_total_groups = len(support_groups | contradict_groups)
    independence_ratio = unique_total_groups / max(len(actionable_all), 1)
    source_independence = round(_clamp(independence_ratio * 100.0, 0.0, 100.0), 1)

    avg_rel = round(sum(rel_values) / len(rel_values), 1)
    avg_auth = round(sum(auth_values) / len(auth_values), 1)
    avg_dir = round(sum(dir_values) / len(dir_values), 1)

    # Coverage assessment
    claims_with_evidence = sum(
        1 for c in claims if (c.supporting_evidence or c.contradicting_evidence)
    )
    claim_cov_ratio = claims_with_evidence / max(len(claims), 1)
    if unique_total_groups >= 4 and claim_cov_ratio >= 0.9:
        coverage = EvidenceCoverage.COMPREHENSIVE
    elif unique_total_groups >= 2 and claim_cov_ratio >= 0.5:
        coverage = EvidenceCoverage.MODERATE
    else:
        coverage = EvidenceCoverage.LIMITED

    # Verification confidence assessment
    has_high_auth = any(
        (source_map[i.source_id].authority_score >= 0.75)
        for i in independent_items
        if i.source_id in source_map
    )
    polarity_clarity = abs(total_support - total_contradict) / total_weight
    if unique_total_groups >= 3 and has_high_auth and polarity_clarity >= 0.55 and avg_rel >= 60.0:
        confidence = VerificationConfidence.HIGH
    elif unique_total_groups >= 2 and (has_high_auth or avg_auth >= 50.0):
        confidence = VerificationConfidence.MEDIUM
    else:
        confidence = VerificationConfidence.LOW

    factors = [
        f"Evaluated {len(independent_items)} independent claim-source evidence links across {unique_total_groups} non-syndicated source group(s).",
        f"Average source authority: {avg_auth}/100; average claim relevance: {avg_rel}/100; average directness: {avg_dir}/100.",
        f"Independent groups supporting: {len(support_groups)}; contradicting: {len(contradict_groups)} (balance: {round(balance, 1)}).",
    ]
    if collapsed_dups > 0:
        factors.append(
            f"Collapsed {collapsed_dups} syndicated/duplicate evidence link(s) so repeated wire copies do not inflate score."
        )
    if flagged_issues:
        factors.append(
            f"Applied -{round(max_context_penalty, 1)} context-integrity penalty for detected issues: {', '.join(flagged_issues)}."
        )

    hybrid = _build_hybrid_details(settings, final_score, nlp_score)

    return (
        final_score,
        confidence,
        coverage,
        ScoringBreakdown(
            evidence_relevance=avg_rel,
            source_authority=avg_auth,
            source_independence=source_independence,
            evidence_directness=avg_dir,
            contextual_accuracy=round(contextual_accuracy, 1),
            support_vs_contradiction_balance=round(balance, 1),
            independent_supporting_groups=len(support_groups),
            independent_contradicting_groups=len(contradict_groups),
            syndicated_duplicates_collapsed=collapsed_dups,
            factors_explanation=factors,
            hybrid_scoring=hybrid,
        ),
    )


def _build_hybrid_details(
    settings: Settings,
    evidence_score: Optional[float],
    nlp_score: Optional[float],
) -> Optional[HybridScoringDetails]:
    if not settings.hybrid_scoring_enabled and nlp_score is None:
        return None

    hybrid_val: Optional[float] = None
    if settings.hybrid_scoring_enabled and evidence_score is not None and nlp_score is not None:
        total_w = settings.hybrid_evidence_weight + settings.hybrid_nlp_weight
        if total_w > 0:
            hybrid_val = round(
                (
                    evidence_score * settings.hybrid_evidence_weight
                    + nlp_score * settings.hybrid_nlp_weight
                )
                / total_w,
                1,
            )

    return HybridScoringDetails(
        enabled=settings.hybrid_scoring_enabled,
        evidence_score=evidence_score,
        nlp_score=nlp_score,
        evidence_weight=settings.hybrid_evidence_weight,
        nlp_weight=settings.hybrid_nlp_weight,
        hybrid_score=hybrid_val,
    )
