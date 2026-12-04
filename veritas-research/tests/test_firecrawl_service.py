"""Tests for Firecrawl primary extraction, Trafilatura fallback, caching, paywall handling, and SSRF protection."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from config import Settings
from main import create_app
from schemas import RetrievedSource, SourceAuthorityTier
from services.firecrawl_service import FirecrawlService


def _settings(**overrides: Any) -> Settings:
    defaults = dict(
        LLM_BASE_URL="http://127.0.0.1:1234/v1",
        LLM_API_KEY="lm-studio",
        LLM_MODEL="qwen2.5-coder-7b-instruct",
        TAVILY_API_KEY="test-tavily",
        FIRECRAWL_API_KEY="test-firecrawl",
        API_RETRY_ATTEMPTS=0,
    )
    defaults.update(overrides)
    return Settings(**defaults)


@pytest.mark.asyncio
async def test_firecrawl_primary_extraction_and_caching() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert request.url.host == "api.firecrawl.dev"
        return httpx.Response(
            200,
            json={
                "success": True,
                "data": {
                    "markdown": "# Webb Mission Update\n\nNASA confirmed nominal operations. " * 10,
                    "metadata": {
                        "title": "Webb Mission Update",
                        "author": "Jane Reporter",
                        "publishedTime": "2024-06-15T10:00:00Z",
                        "ogSiteName": "NASA Science",
                        "statusCode": 200,
                    },
                },
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        svc = FirecrawlService(_settings(), client=client)
        a1, err1 = await svc.extract_article("https://science.nasa.gov/webb-update")
        a2, err2 = await svc.extract_article("https://science.nasa.gov/webb-update?utm_source=x")

        assert err1 is None and err2 is None
        assert a1 is not None and a2 is not None
        assert a1.extraction_method == "firecrawl"
        assert a1.title == "Webb Mission Update"
        assert a1.author == "Jane Reporter"
        assert a1.published_date == "2024-06-15T10:00:00Z"
        assert a1.publisher == "NASA Science"
        assert a1.is_paywalled_or_partial is False
        assert calls == 1  # Canonical URL cache hit on second call


@pytest.mark.asyncio
async def test_trafilatura_fallback_and_redirect_ssrf_block() -> None:
    sample_html = """
    <html>
      <head>
        <title>WHO COVID-19 PHEIC Declaration</title>
        <meta name="author" content="WHO Press" />
        <meta property="article:published_time" content="2023-05-05" />
      </head>
      <body>
        <nav>Menu Home About Contact</nav>
        <article>
          <h1>WHO declares end to COVID-19 global health emergency</h1>
          <p>The World Health Organization Director-General determined on May 5, 2023 that COVID-19 is now an established and ongoing health issue which no longer constitutes a Public Health Emergency of International Concern.</p>
          <p>Health systems worldwide are transitioning to long-term management and routine surveillance programs.</p>
        </article>
        <footer>Copyright 2023</footer>
      </body>
    </html>
    """

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.firecrawl.dev":
            return httpx.Response(500, json={"error": "firecrawl temporary outage"})
        if request.url.host == "redirector.example.com":
            return httpx.Response(
                302,
                headers={"location": "http://169.254.169.254/latest/meta-data/"},
            )
        return httpx.Response(
            200,
            text=sample_html,
            headers={"content-type": "text/html; charset=utf-8"},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        svc = FirecrawlService(_settings(), client=client)

        # Fallback to Trafilatura succeeds when Firecrawl fails
        article, err = await svc.extract_article("https://www.who.int/news/item/05-05-2023")
        assert err is None
        assert article is not None
        assert article.extraction_method == "trafilatura"
        assert "Public Health Emergency" in article.text
        assert "Menu Home About Contact" not in article.text

        # Direct SSRF rejected
        blocked, b_err = await svc.extract_article("http://127.0.0.1:8000/admin")
        assert blocked is None and b_err is not None

        # Redirect SSRF rejected
        redir_blocked, r_err = await svc.extract_article("https://redirector.example.com/go")
        assert redir_blocked is None and r_err is not None
        assert "unsafe" in r_err.lower() or "blocked" in r_err.lower()


@pytest.mark.asyncio
async def test_selective_enrich_sources_skips_rich_and_syndicated() -> None:
    scraped_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        scraped_urls.append(body["url"])
        return httpx.Response(
            200,
            json={
                "success": True,
                "data": {
                    "markdown": "Full official report content with detailed evidence. " * 40,
                    "metadata": {"title": "Official Report", "publishedTime": "2025-01-10"},
                },
            },
        )

    sources = [
        RetrievedSource(
            source_id="rich_src",
            url="https://reuters.com/rich",
            canonical_url="https://reuters.com/rich",
            domain="reuters.com",
            title="Rich",
            publisher="Reuters",
            content="Already has full content. " * 80,
            authority_tier=SourceAuthorityTier.ESTABLISHED_NEWS,
            authority_score=0.78,
        ),
        RetrievedSource(
            source_id="dup_src",
            url="https://mirror.com/dup",
            canonical_url="https://mirror.com/dup",
            domain="mirror.com",
            title="Dup",
            publisher="Mirror",
            content="Short",
            is_syndicated_duplicate=True,
            authority_tier=SourceAuthorityTier.GENERAL_WEB,
            authority_score=0.38,
        ),
        RetrievedSource(
            source_id="thin_high",
            url="https://cdc.gov/thin",
            canonical_url="https://cdc.gov/thin",
            domain="cdc.gov",
            title="CDC Thin",
            publisher="U.S. CDC",
            content="Short snippet.",
            authority_tier=SourceAuthorityTier.PRIMARY_OFFICIAL,
            authority_score=0.95,
        ),
    ]

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        svc = FirecrawlService(_settings(), client=client)
        updated, warns = await svc.enrich_sources(sources, max_urls=2)
        assert updated == 1
        assert not warns
        assert scraped_urls == ["https://cdc.gov/thin"]
        assert sources[2].extraction_used is True
        assert sources[2].published_date == "2025-01-10"


def test_api_rejects_ssrf_url_with_422() -> None:
    app = create_app(settings_override=_settings())
    client = TestClient(app)
    resp = client.post(
        "/api/verify",
        json={"url": "http://127.0.0.1:1234/v1/models", "research_depth": "standard"},
    )
    assert resp.status_code == 422
    assert "blocked" in resp.json()["detail"].lower()
