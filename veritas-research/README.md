# VERITAS — Autonomous Deep Web Fact-Verification Engine

Backend research and factual verification engine for **VERITAS**, built with FastAPI, `google-genai` (Gemini), Tavily Search & Extract, Pydantic, HTTPX, and Server-Sent Events (SSE).

---

## Architecture Overview

1. **Stage 1 — Claim Extraction (`agents/claim_extractor.py`)**: Extracts up to 3 prioritized, verifiable factual claims, separates opinions, resolves pronouns/references, and extracts people, organizations, locations, dates, and numerical assertions.
2. **Stage 2 — Search Planning (`agents/search_planner.py`)**: Generates multi-angle queries (`neutral`, `supporting`, `contradicting`, `official_primary`, `fact_check`) to prevent confirmation bias.
3. **Stage 3 — Deep Web Research (`services/tavily_service.py`, `services/source_ranker.py`)**: Executes concurrent Tavily `advanced` searches with per-investigation caching, extracts full article bodies when snippets are truncated, validates URLs against SSRF/internal hosts, deduplicates canonical URLs, detects syndicated wire copies, and assigns publisher authority independent of search relevance.
4. **Stage 4 & 6 — Evidence Reasoning & Context Verification (`agents/evidence_analyzer.py`)**: Evaluates sources against claims (`SUPPORTS`, `CONTRADICTS`, `INCONCLUSIVE`, `IRRELEVANT`), verifies quoted `verbatim_excerpt` strings against actual retrieved content, treats webpage content strictly as untrusted data, and checks for 7 context distortion flags (`outdated_as_recent`, `misleading_headline`, `incorrect_date`, `misattributed_statement`, `misleading_statistics`, `false_context`, `satire_as_fact`).
5. **Stage 5 — Autonomous Follow-up Loop (`agents/research_agent.py`)**: Assesses evidence sufficiency and triggers a bounded Round 2 search when evidence is weak, conflicting, outdated, or inconclusive.
6. **Stage 7 & Scoring (`services/credibility.py`)**: Produces evidence-grounded per-claim verdicts (`SUPPORTED`, `CONTRADICTED`, `MISLEADING`, `MIXED`, `UNVERIFIED`) and a deterministic heuristic `evidence_score` (`0–100`, or `null` when evidence is insufficient).

> **Scoring Disclaimer**: All `evidence_score` and `scoring_breakdown` values are deterministic heuristic estimates derived from source authority, independence, directness, relevance, and context checks. They are **not** calibrated statistical probabilities. Teammate DistilBERT NLP scores remain separate; future hybrid scoring is configurable via `HYBRID_SCORING_ENABLED`.

---

## Setup & Running Locally

```powershell
cd veritas-research
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

Edit `.env` and supply:
- `GEMINI_API_KEY` (required)
- `TAVILY_API_KEY` (required)

Start the server:

```powershell
.\.venv\Scripts\uvicorn.exe main:app --host 0.0.0.0 --port 8000 --reload
```

Run tests:

```powershell
.\.venv\Scripts\pytest.exe -v
```

---

## Frontend API Integration Guide

Base URL (local): `http://localhost:8000`

### 1. `GET /health`
Returns service readiness without exposing credentials:
```json
{
  "status": "ok",
  "service": "veritas-research",
  "gemini_configured": true,
  "tavily_configured": true,
  "gemini_model": "gemini-2.5-flash",
  "gemini_reasoning_model": "gemini-2.5-flash",
  "hybrid_scoring_enabled": false
}
```
If `status === "degraded"`, one or more API keys are missing in `.env`.

### 2. `POST /api/verify`
Synchronous JSON verification response.

**Request Body:**
```json
{
  "text": "News content to investigate",
  "research_depth": "deep"
}
```
- `research_depth`: `"deep"` (default, up to 5 angles/claim + Round 2 follow-up) or `"standard"` (up to 3 angles/claim).
- Optional `nlp_score` (`0–100`): passed only if integrating the teammate's DistilBERT classifier for configurable hybrid scoring.

**Key Response Fields:**
- `investigation_id`: Unique ID (`inv_...`)
- `overall_verdict`: `"SUPPORTED" | "CONTRADICTED" | "MISLEADING" | "MIXED" | "UNVERIFIED"`
- `evidence_score`: `number (0–100)` or `null` when evidence is insufficient
- `verification_confidence`: `"high" | "medium" | "low" | "insufficient"`
- `evidence_coverage`: `"comprehensive" | "moderate" | "limited" | "insufficient"`
- `summary`: Executive summary grounded in retrieved sources
- `claims`: Array of per-claim verdicts, explanations, `context_assessment`, and linked evidence
- `supporting_evidence` / `contradicting_evidence`: Verbatim-verified evidence items with URLs, publishers, and dates
- `sources`: Deduplicated sources with `authority_tier`, `authority_score`, and `is_syndicated_duplicate`
- `search_queries`, `research_rounds`, `sources_analyzed`, `processing_time_ms`
- `scoring_breakdown`: Sub-factor scores, independent group counts, `factors_explanation`, `heuristic_disclaimer`
- `limitations`: Explicit gaps, partial search warnings, or caveats

### 3. `POST /api/verify/stream` (Server-Sent Events)
Accepts the exact same JSON body as `POST /api/verify` and streams live progress using SSE (`text/event-stream`).

Because this is a `POST` SSE endpoint, consume it in the browser using `fetch` + `ReadableStream` (or `@microsoft/fetch-event-source`):

```ts
const response = await fetch("http://localhost:8000/api/verify/stream", {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ text, research_depth: "deep" }),
});

const reader = response.body!.getReader();
const decoder = new TextDecoder();
let buffer = "";

while (true) {
  const { value, done } = await reader.read();
  if (done) break;
  buffer += decoder.decode(value, { stream: true });
  const frames = buffer.split("\n\n");
  buffer = frames.pop() ?? "";

  for (const frame of frames) {
    const dataLine = frame.split("\n").find((l) => l.startsWith("data: "));
    if (!dataLine) continue;
    const evt = JSON.parse(dataLine.slice(6));
    // evt.event is one of the 10 SSE event types;
    // when evt.event === "investigation_completed", evt.data.result holds the full VerificationResponse
  }
}
```

**Emitted SSE Event Types (`evt.event`):**
1. `investigation_started` — `{ research_depth, text_length, max_research_rounds }`
2. `claims_extracted` — `{ claims_count, claims, opinions_filtered }`
3. `queries_generated` — `{ round, queries_count, queries }`
4. `search_started` — `{ round, claim_id, angle, query }`
5. `source_discovered` — `{ round, query, count, sources }`
6. `evidence_analyzed` — `{ round, sources_analyzed_in_round, new_evidence_items, supports, contradicts, inconclusive }`
7. `followup_research` — `{ next_round, reasons, missing_information, targeted_queries }`
8. `credibility_calculated` — `{ evidence_score, verification_confidence, evidence_coverage, overall_verdict }`
9. `investigation_completed` — `{ overall_verdict, evidence_score, research_rounds, sources_analyzed, processing_time_ms, result }`
10. `error` — `{ error, code }`
