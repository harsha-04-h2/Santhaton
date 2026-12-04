"""Asynchronous Firecrawl primary URL extraction service with Trafilatura fallback and SSRF protection."""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin

import httpx
import trafilatura

from config import Settings
from schemas import ExtractedArticle, RetrievedSource
from services.source_ranker import (
    canonicalize_url,
    compute_content_hash,
    extract_domain,
    infer_publisher_name,
    is_safe_public_url,
)

logger = logging.getLogger(__name__)

FIRECRAWL_SCRAPE_URL = "https://api.firecrawl.dev/v1/scrape"

_PAYWALL_MARKERS = (
    "subscribe to continue reading",
    "this content is for subscribers",
    "already a subscriber? sign in",
    "create a free account to continue",
    "to continue reading, please subscribe",
    "enable javascript and cookies to continue",
    "access to this page has been denied",
)


def _clean_markdown(md: Optional[str], max_chars: int = 20000) -> str:
    if not md:
        return ""
    text = str(md)
    # Remove inline base64 data URIs or empty markdown image artifacts
    text = re.sub(r"!\[[^\]]*\]\(data:image/[^)]+\)", "", text)
    text = re.sub(r"\r\n?", "\n", text)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text[:max_chars]


def _markdown_to_plain_text(md: str) -> str:
    if not md:
        return ""
    text = re.sub(r"!\[([^\]]*)\]\([^)]+\)", r"\1", md)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"^#{1,6}\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"`{1,3}", "", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text


def _detect_paywall_or_partial(status_code: Optional[int], content: str) -> bool:
    if status_code in {401, 402, 403, 451}:
        return True
    low = content.lower()
    if any(marker in low for marker in _PAYWALL_MARKERS):
        return True
    return len(content.strip()) < 180


def _pick_first_str(*values: Any) -> Optional[str]:
    for val in values:
        if isinstance(val, str) and val.strip():
            return val.strip()
        if isinstance(val, list) and val and isinstance(val[0], str) and val[0].strip():
            return val[0].strip()
    return None


class FirecrawlService:
    """Primary URL extraction via Firecrawl v1 /scrape, with Trafilatura fallback and caching."""

    def __init__(self, settings: Settings, client: Optional[httpx.AsyncClient] = None) -> None:
        self.settings = settings
        self._external_client = client
        self._semaphore = asyncio.Semaphore(settings.max_concurrent_firecrawl_calls)
        self._cache: Dict[str, ExtractedArticle] = {}

    async def _scrape_via_firecrawl(
        self, url: str, client: httpx.AsyncClient
    ) -> Tuple[Optional[ExtractedArticle], Optional[str]]:
        if not self.settings.has_firecrawl_key:
            return None, "FIRECRAWL_API_KEY is not configured."

        payload = {
            "url": url,
            "formats": ["markdown"],
            "onlyMainContent": True,
            "removeBase64Images": True,
            "timeout": int(self.settings.firecrawl_timeout_seconds * 1000),
        }
        headers = {
            "Authorization": f"Bearer {self.settings.firecrawl_api_key}",
            "Content-Type": "application/json",
        }

        attempts = max(1, self.settings.api_retry_attempts + 1)
        last_err: Optional[str] = None

        for attempt in range(attempts):
            try:
                async with self._semaphore:
                    resp = await client.post(
                        FIRECRAWL_SCRAPE_URL,
                        json=payload,
                        headers=headers,
                        timeout=self.settings.firecrawl_timeout_seconds,
                    )
                if resp.status_code in {429, 500, 502, 503, 504} and attempt < attempts - 1:
                    await asyncio.sleep(0.6 * (2**attempt))
                    continue
                if resp.status_code in {401, 403}:
                    return None, f"Firecrawl authentication/access error ({resp.status_code})."
                if resp.status_code >= 400:
                    return None, f"Firecrawl HTTP {resp.status_code}: {resp.text[:200]}"

                data = resp.json()
                if not data.get("success", True):
                    return None, f"Firecrawl returned unsuccessful response: {data.get('error', 'unknown')}"

                inner = data.get("data") or {}
                meta = inner.get("metadata") or {}
                md = _clean_markdown(inner.get("markdown"))
                plain = _markdown_to_plain_text(md)
                source_status = meta.get("statusCode")
                if not plain:
                    return None, "Firecrawl returned empty article content."

                domain = extract_domain(url)
                title = _pick_first_str(meta.get("title"), meta.get("ogTitle"))
                author = _pick_first_str(meta.get("author"), meta.get("article:author"))
                published_date = _pick_first_str(
                    meta.get("publishedTime"),
                    meta.get("publishedDate"),
                    meta.get("article:published_time"),
                    meta.get("dc.date"),
                )
                publisher = _pick_first_str(meta.get("ogSiteName"), meta.get("siteName")) or infer_publisher_name(domain)
                is_partial = _detect_paywall_or_partial(source_status, plain)

                warnings: List[str] = []
                if is_partial:
                    warnings.append(
                        "Extracted content appears truncated or paywalled; verification may be partial."
                    )

                safe_meta = {
                    k: v
                    for k, v in meta.items()
                    if isinstance(v, (str, int, float, bool)) and k not in {"scrapeId"}
                }

                return (
                    ExtractedArticle(
                        url=url,
                        title=title,
                        author=author,
                        published_date=published_date,
                        publisher=publisher,
                        markdown=md,
                        text=plain,
                        extraction_method="firecrawl",
                        is_paywalled_or_partial=is_partial,
                        metadata=safe_meta,
                        warnings=warnings,
                    ),
                    None,
                )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_err = str(exc)
                if attempt < attempts - 1:
                    await asyncio.sleep(0.5 * (2**attempt))
                    continue
            except Exception as exc:
                last_err = str(exc)
                break

        return None, f"Firecrawl extraction failed: {last_err}"

    async def _fetch_html_ssrf_safe(
        self, url: str, client: httpx.AsyncClient
    ) -> Tuple[Optional[str], Optional[int], str, Optional[str]]:
        """Fetch HTML with manual redirect hop validation to prevent SSRF via open redirects."""
        current_url = url
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        }

        for _ in range(5):
            if not is_safe_public_url(current_url):
                return None, None, current_url, "Blocked unsafe or private network redirect target."

            async with self._semaphore:
                resp = await client.get(
                    current_url,
                    headers=headers,
                    follow_redirects=False,
                    timeout=self.settings.firecrawl_timeout_seconds,
                )

            if resp.status_code in {301, 302, 303, 307, 308}:
                loc = resp.headers.get("location")
                if not loc:
                    return None, resp.status_code, current_url, f"Redirect {resp.status_code} missing Location."
                current_url = urljoin(current_url, loc)
                continue

            if resp.status_code in {401, 402, 403, 451}:
                return (
                    resp.text if len(resp.text) > 100 else None,
                    resp.status_code,
                    current_url,
                    f"Target returned HTTP {resp.status_code} (paywall or access restricted).",
                )
            if resp.status_code >= 400:
                return None, resp.status_code, current_url, f"Target returned HTTP {resp.status_code}."

            ctype = (resp.headers.get("content-type") or "").lower()
            if ctype and "html" not in ctype and "xml" not in ctype and "text/plain" not in ctype:
                return None, resp.status_code, current_url, f"Unsupported content type: {ctype}"

            return resp.text, resp.status_code, current_url, None

        return None, None, current_url, "Too many redirects."

    async def _scrape_via_trafilatura(
        self, url: str, client: httpx.AsyncClient, prior_warning: Optional[str] = None
    ) -> Tuple[Optional[ExtractedArticle], Optional[str]]:
        try:
            html, status_code, final_url, fetch_err = await self._fetch_html_ssrf_safe(url, client)
        except Exception as exc:
            return None, f"Fallback HTTP fetch failed: {exc}"

        if not html:
            return None, fetch_err or "Empty HTML response."

        def _run_trafilatura() -> Tuple[Optional[str], Any]:
            md = trafilatura.extract(
                html,
                url=final_url,
                output_format="markdown",
                include_comments=False,
                include_tables=True,
                favor_precision=True,
            )
            meta = trafilatura.extract_metadata(html, default_url=final_url)
            return md, meta

        md_raw, meta = await asyncio.to_thread(_run_trafilatura)
        md = _clean_markdown(md_raw)
        plain = _markdown_to_plain_text(md)
        if not plain:
            return None, fetch_err or "Trafilatura could not extract readable article text."

        domain = extract_domain(final_url)
        title = getattr(meta, "title", None) if meta else None
        author = getattr(meta, "author", None) if meta else None
        published_date = getattr(meta, "date", None) if meta else None
        publisher = (getattr(meta, "sitename", None) if meta else None) or infer_publisher_name(domain)

        is_partial = _detect_paywall_or_partial(status_code, plain)
        warnings: List[str] = []
        if prior_warning and self.settings.has_firecrawl_key:
            warnings.append(f"Primary Firecrawl extraction failed ({prior_warning}); used Trafilatura fallback.")
        if fetch_err:
            warnings.append(fetch_err)
        if is_partial:
            warnings.append("Extracted content may be paywalled or partial.")

        return (
            ExtractedArticle(
                url=final_url,
                title=title.strip() if isinstance(title, str) and title.strip() else None,
                author=author.strip() if isinstance(author, str) and author.strip() else None,
                published_date=str(published_date).strip() if published_date else None,
                publisher=publisher,
                markdown=md,
                text=plain,
                extraction_method="trafilatura",
                is_paywalled_or_partial=is_partial,
                metadata={
                    k: str(v)
                    for k, v in {
                        "sitename": getattr(meta, "sitename", None) if meta else None,
                        "hostname": domain,
                    }.items()
                    if v
                },
                warnings=warnings,
            ),
            None,
        )

    async def extract_article(
        self, url: str, cache: Optional[Dict[str, ExtractedArticle]] = None
    ) -> Tuple[Optional[ExtractedArticle], Optional[str]]:
        """
        Extract clean markdown and article metadata from a public URL.
        Uses Firecrawl first, falling back to Trafilatura if Firecrawl fails or is unconfigured.
        """
        clean_url = url.strip()
        if not is_safe_public_url(clean_url):
            return None, "Rejected URL: only public HTTP(S) URLs are permitted (internal/private hosts blocked)."

        canon = canonicalize_url(clean_url)
        active_cache = cache if cache is not None else self._cache
        if canon in active_cache:
            return active_cache[canon], None

        async def _run(client: httpx.AsyncClient) -> Tuple[Optional[ExtractedArticle], Optional[str]]:
            fc_err: Optional[str] = None
            if self.settings.has_firecrawl_key:
                article, fc_err = await self._scrape_via_firecrawl(clean_url, client)
                if article is not None:
                    active_cache[canon] = article
                    return article, None

            fallback_article, tf_err = await self._scrape_via_trafilatura(
                clean_url, client, prior_warning=fc_err
            )
            if fallback_article is not None:
                active_cache[canon] = fallback_article
                return fallback_article, None

            combined_err = " | ".join(filter(None, [fc_err, tf_err])) or "URL extraction failed."
            return None, combined_err

        if self._external_client is not None:
            return await _run(self._external_client)
        async with httpx.AsyncClient() as client:
            return await _run(client)

    async def enrich_sources(
        self,
        sources: List[RetrievedSource],
        max_urls: Optional[int] = None,
        cache: Optional[Dict[str, ExtractedArticle]] = None,
    ) -> Tuple[int, List[str]]:
        """
        Use Firecrawl (with Trafilatura fallback) on high-priority evidence URLs
        whose Tavily content is insufficient, avoiding unnecessary scraping of every result.
        """
        limit = max_urls if max_urls is not None else self.settings.max_extract_urls_per_round
        if limit <= 0 or not sources:
            return 0, []

        candidates = [
            s
            for s in sources
            if not s.is_syndicated_duplicate
            and len(s.content or "") < 1200
            and is_safe_public_url(s.url)
        ]
        candidates.sort(key=lambda s: (s.authority_score, len(s.matched_queries)), reverse=True)
        selected = candidates[:limit]
        if not selected:
            return 0, []

        warnings: List[str] = []
        updated = 0

        async def _enrich_one(src: RetrievedSource) -> None:
            nonlocal updated
            article, err = await self.extract_article(src.url, cache=cache)
            if err:
                warnings.append(f"Enrichment skipped for {src.domain}: {err}")
                return
            if article and len(article.text) > len(src.content or ""):
                src.content = article.text[:12000]
                src.extraction_used = True
                src.content_hash = compute_content_hash(src.title, src.content)
                if not src.published_date and article.published_date:
                    src.published_date = article.published_date
                updated += 1

        await asyncio.gather(*(_enrich_one(s) for s in selected))
        return updated, warnings
