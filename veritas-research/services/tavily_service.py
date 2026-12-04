"""Asynchronous Tavily Search and Extract client with caching, concurrency limits, and retries."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
from typing import Any, Callable, Coroutine, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import httpx

from config import Settings
from schemas import RetrievedSource, SearchQueryPlan
from services.source_ranker import (
    assess_source_authority,
    canonicalize_url,
    compute_content_hash,
    extract_domain,
    infer_publisher_name,
    is_safe_public_url,
)

logger = logging.getLogger(__name__)

TAVILY_SEARCH_URL = "https://api.tavily.com/search"
TAVILY_EXTRACT_URL = "https://api.tavily.com/extract"


def _normalize_query_key(query: str) -> str:
    return re.sub(r"\s+", " ", query.strip().lower())


def _clean_text(text: Optional[str], max_chars: int = 12000) -> str:
    if not text:
        return ""
    cleaned = re.sub(r"\r\n?", "\n", str(text))
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return cleaned[:max_chars]


class TavilyService:
    """Async Tavily Search + Extract service with per-investigation caching and bounded concurrency."""

    def __init__(self, settings: Settings, client: Optional[httpx.AsyncClient] = None) -> None:
        self.settings = settings
        self._external_client = client
        self._semaphore = asyncio.Semaphore(settings.max_concurrent_tavily_calls)

    async def _post_with_retry(
        self,
        client: httpx.AsyncClient,
        url: str,
        payload: Dict[str, Any],
    ) -> Dict[str, Any]:
        if not self.settings.has_tavily_key:
            raise RuntimeError("TAVILY_API_KEY is not configured.")

        last_exc: Optional[Exception] = None
        attempts = max(1, self.settings.api_retry_attempts + 1)

        for attempt in range(attempts):
            try:
                async with self._semaphore:
                    resp = await client.post(
                        url,
                        json=payload,
                        headers={"Content-Type": "application/json"},
                        timeout=self.settings.tavily_timeout_seconds,
                    )
                if resp.status_code in {429, 500, 502, 503, 504} and attempt < attempts - 1:
                    await asyncio.sleep(0.6 * (2**attempt))
                    continue
                resp.raise_for_status()
                return resp.json()
            except (httpx.TimeoutException, httpx.TransportError, httpx.HTTPStatusError) as exc:
                last_exc = exc
                if attempt < attempts - 1:
                    await asyncio.sleep(0.5 * (2**attempt))
                    continue
                break

        raise RuntimeError(f"Tavily request failed after {attempts} attempts: {last_exc}")

    async def search_query(
        self,
        plan: SearchQueryPlan,
        round_num: int,
        cache: Dict[str, List[Dict[str, Any]]],
        client: Optional[httpx.AsyncClient] = None,
    ) -> Tuple[List[RetrievedSource], Optional[str]]:
        """Execute a single Tavily advanced search with investigation-scoped caching."""
        q_key = _normalize_query_key(plan.query)
        raw_results: List[Dict[str, Any]]

        if q_key in cache:
            raw_results = cache[q_key]
        else:
            payload = {
                "api_key": self.settings.tavily_api_key,
                "query": plan.query,
                "search_depth": "advanced",
                "topic": "general",
                "max_results": self.settings.max_search_results_per_query,
                "include_raw_content": True,
                "include_answer": False,
                "include_images": False,
            }
            try:
                if client is not None:
                    data = await self._post_with_retry(client, TAVILY_SEARCH_URL, payload)
                else:
                    async with httpx.AsyncClient() as temp_client:
                        data = await self._post_with_retry(temp_client, TAVILY_SEARCH_URL, payload)
                raw_results = data.get("results") or []
                cache[q_key] = raw_results
            except Exception as exc:
                logger.warning("Tavily search failed for query '%s': %s", plan.query, exc)
                return [], f"Search failed for query '{plan.query}': {exc}"

        sources: List[RetrievedSource] = []
        for item in raw_results:
            url = str(item.get("url") or "").strip()
            if not url or not is_safe_public_url(url):
                continue

            title = _clean_text(item.get("title"), max_chars=300) or urlparse(url).netloc
            snippet = _clean_text(item.get("content"), max_chars=2500)
            raw_content = _clean_text(item.get("raw_content"), max_chars=12000)
            best_content = raw_content if len(raw_content) > len(snippet) else snippet
            published_date = item.get("published_date")
            if published_date is not None:
                published_date = str(published_date).strip() or None

            domain = extract_domain(url)
            publisher = infer_publisher_name(domain)
            tier, auth_score, auth_reason = assess_source_authority(url, title)
            canon = canonicalize_url(url)
            url_digest = hashlib.sha256(canon.encode("utf-8")).hexdigest()[:10]
            content_hash = compute_content_hash(title, best_content)
            src_id = f"src_{url_digest}"

            sources.append(
                RetrievedSource(
                    source_id=src_id,
                    url=url,
                    canonical_url=canon,
                    domain=domain,
                    title=title,
                    publisher=publisher,
                    published_date=published_date,
                    snippet=snippet,
                    content=best_content,
                    content_hash=content_hash,
                    authority_tier=tier,
                    authority_score=auth_score,
                    authority_assessment=auth_reason,
                    tavily_score=float(item.get("score") or 0.0),
                    extraction_used=bool(raw_content),
                    matched_queries=[plan.query],
                    claim_ids=[plan.claim_id],
                    round_discovered=round_num,
                )
            )

        return sources, None

    async def search_many(
        self,
        plans: List[SearchQueryPlan],
        round_num: int,
        cache: Dict[str, List[Dict[str, Any]]],
        on_query_started: Optional[
            Callable[[SearchQueryPlan], Coroutine[Any, Any, None]]
        ] = None,
        on_sources_batch: Optional[
            Callable[[SearchQueryPlan, List[RetrievedSource]], Coroutine[Any, Any, None]]
        ] = None,
    ) -> Tuple[List[RetrievedSource], List[str]]:
        """Run independent search queries concurrently with graceful partial failure handling."""
        all_sources: List[RetrievedSource] = []
        warnings: List[str] = []

        async def _run_one(plan: SearchQueryPlan, client: httpx.AsyncClient) -> None:
            if on_query_started is not None:
                await on_query_started(plan)
            sources, err = await self.search_query(plan, round_num, cache, client=client)
            if err:
                warnings.append(err)
            if sources:
                all_sources.extend(sources)
                if on_sources_batch is not None:
                    await on_sources_batch(plan, sources)

        if self._external_client is not None:
            await asyncio.gather(*(_run_one(p, self._external_client) for p in plans))
        else:
            async with httpx.AsyncClient() as client:
                await asyncio.gather(*(_run_one(p, client) for p in plans))

        return all_sources, warnings

    async def extract_urls(
        self,
        sources: List[RetrievedSource],
        max_urls: Optional[int] = None,
    ) -> Tuple[int, Optional[str]]:
        """
        Use Tavily Extract API for high-value sources whose content is truncated or thin.
        Returns (extracted_count, warning_or_none).
        """
        limit = max_urls if max_urls is not None else self.settings.max_extract_urls_per_round
        if limit <= 0 or not sources:
            return 0, None

        candidates = [
            s
            for s in sources
            if not s.is_syndicated_duplicate
            and len(s.content or "") < 1200
            and is_safe_public_url(s.url)
        ]
        # Prioritize higher-authority domains for full extraction
        candidates.sort(key=lambda s: (s.authority_score, len(s.matched_queries)), reverse=True)
        selected = candidates[:limit]
        if not selected:
            return 0, None

        urls = [s.url for s in selected]
        payload = {
            "api_key": self.settings.tavily_api_key,
            "urls": urls,
        }

        try:
            if self._external_client is not None:
                data = await self._post_with_retry(
                    self._external_client, TAVILY_EXTRACT_URL, payload
                )
            else:
                async with httpx.AsyncClient() as client:
                    data = await self._post_with_retry(client, TAVILY_EXTRACT_URL, payload)
        except Exception as exc:
            logger.warning("Tavily extract failed: %s", exc)
            return 0, f"Full-page extraction partially unavailable: {exc}"

        extracted_map: Dict[str, str] = {}
        for res in data.get("results") or []:
            u = str(res.get("url") or "").strip()
            raw = _clean_text(res.get("raw_content") or res.get("content"), max_chars=12000)
            if u and raw:
                extracted_map[canonicalize_url(u)] = raw

        updated = 0
        for src in selected:
            extracted_text = extracted_map.get(src.canonical_url)
            if extracted_text and len(extracted_text) > len(src.content or ""):
                src.content = extracted_text
                src.extraction_used = True
                src.content_hash = compute_content_hash(src.title, extracted_text)
                updated += 1

        return updated, None
