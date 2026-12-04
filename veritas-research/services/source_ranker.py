"""Source authority classification, URL safety validation, syndication detection, and ranking."""

from __future__ import annotations

import hashlib
import ipaddress
import re
from difflib import SequenceMatcher
from typing import Dict, Iterable, List, Optional, Set, Tuple
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from schemas import RetrievedSource, SourceAuthorityTier

_TRACKING_PARAMS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "fbclid",
    "gclid",
    "mc_cid",
    "mc_eid",
    "ref",
    "ref_src",
    "s",
    "smid",
    "ocid",
}

_BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "metadata.google.internal",
    "metadata",
}

_PRIMARY_OFFICIAL_DOMAINS = {
    "who.int",
    "un.org",
    "europa.eu",
    "ecb.europa.eu",
    "imf.org",
    "worldbank.org",
    "oecd.org",
    "wto.org",
    "iaea.org",
    "nasa.gov",
    "cdc.gov",
    "nih.gov",
    "fda.gov",
    "epa.gov",
    "noaa.gov",
    "usgs.gov",
    "sec.gov",
    "whitehouse.gov",
    "supremecourt.gov",
    "congress.gov",
    "bls.gov",
    "census.gov",
    "federalreserve.gov",
    "parliament.uk",
    "gov.uk",
    "pib.gov.in",
    "rbi.org.in",
    "eci.gov.in",
}

_SCIENTIFIC_ACADEMIC_DOMAINS = {
    "nature.com",
    "science.org",
    "sciencemag.org",
    "thelancet.com",
    "nejm.org",
    "jamanetwork.com",
    "bmj.com",
    "pubmed.ncbi.nlm.nih.gov",
    "ncbi.nlm.nih.gov",
    "arxiv.org",
    "ieee.org",
    "acm.org",
    "springer.com",
    "link.springer.com",
    "sciencedirect.com",
    "plos.org",
    "journals.plos.org",
    "cell.com",
    "pnas.org",
    "academic.oup.com",
    "cambridge.org",
    "pewresearch.org",
    "ourworldindata.org",
}

_FACT_CHECKER_DOMAINS = {
    "snopes.com",
    "politifact.com",
    "factcheck.org",
    "fullfact.org",
    "factcheck.afp.com",
    "boomlive.in",
    "altnews.in",
    "vishvasnews.com",
    "leadstories.com",
    "checkyourfact.com",
    "factly.in",
    "poynter.org",
    "africacheck.org",
    "factcrescendo.com",
    "logicallyfacts.com",
}

_ESTABLISHED_NEWS_DOMAINS = {
    "reuters.com",
    "apnews.com",
    "bbc.com",
    "bbc.co.uk",
    "npr.org",
    "pbs.org",
    "nytimes.com",
    "washingtonpost.com",
    "wsj.com",
    "ft.com",
    "economist.com",
    "bloomberg.com",
    "theguardian.com",
    "aljazeera.com",
    "dw.com",
    "france24.com",
    "cbc.ca",
    "abcnews.go.com",
    "cbsnews.com",
    "nbcnews.com",
    "cnbc.com",
    "cnn.com",
    "time.com",
    "theatlantic.com",
    "thehindu.com",
    "indianexpress.com",
    "ptinews.com",
    "nikkei.com",
    "scmp.com",
    "latimes.com",
    "usatoday.com",
    "axios.com",
    "politico.com",
    "propublica.org",
}

_REFERENCE_DOMAINS = {
    "wikipedia.org",
    "en.wikipedia.org",
    "britannica.com",
    "statista.com",
}

_SATIRE_OR_LOW_CREDIBILITY_DOMAINS = {
    "theonion.com",
    "babylonbee.com",
    "clickhole.com",
    "worldnewsdailyreport.com",
    "empirenews.net",
    "newsthump.com",
    "waterfordwhispersnews.com",
    "thedailymash.co.uk",
    "infowars.com",
    "naturalnews.com",
    "beforeitsnews.com",
    "dailybuzzlive.com",
}

_SOCIAL_UGC_DOMAINS = {
    "reddit.com",
    "x.com",
    "twitter.com",
    "facebook.com",
    "instagram.com",
    "tiktok.com",
    "youtube.com",
    "youtu.be",
    "medium.com",
    "substack.com",
    "quora.com",
    "linkedin.com",
}

_PUBLISHER_NAMES = {
    "reuters.com": "Reuters",
    "apnews.com": "Associated Press",
    "bbc.com": "BBC News",
    "bbc.co.uk": "BBC News",
    "npr.org": "NPR",
    "pbs.org": "PBS",
    "nytimes.com": "The New York Times",
    "washingtonpost.com": "The Washington Post",
    "wsj.com": "The Wall Street Journal",
    "ft.com": "Financial Times",
    "economist.com": "The Economist",
    "bloomberg.com": "Bloomberg",
    "theguardian.com": "The Guardian",
    "snopes.com": "Snopes",
    "politifact.com": "PolitiFact",
    "factcheck.org": "FactCheck.org",
    "fullfact.org": "Full Fact",
    "who.int": "World Health Organization",
    "cdc.gov": "U.S. CDC",
    "nih.gov": "U.S. NIH",
    "nasa.gov": "NASA",
    "un.org": "United Nations",
    "nature.com": "Nature",
    "science.org": "Science",
    "thelancet.com": "The Lancet",
    "nejm.org": "New England Journal of Medicine",
    "thehindu.com": "The Hindu",
    "indianexpress.com": "The Indian Express",
    "altnews.in": "Alt News",
    "boomlive.in": "BOOM",
    "theonion.com": "The Onion (Satire)",
    "babylonbee.com": "The Babylon Bee (Satire)",
}


def is_safe_public_url(url: str) -> bool:
    """Validate URL is http(s) and does not point to localhost or private/internal networks."""
    try:
        parsed = urlparse(url.strip())
    except Exception:
        return False

    if parsed.scheme.lower() not in {"http", "https"}:
        return False
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return False
    if host in _BLOCKED_HOSTNAMES or host.endswith((".local", ".internal", ".localhost")):
        return False

    try:
        ip = ipaddress.ip_address(host)
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        ):
            return False
    except ValueError:
        # Hostname, not an IP literal — ensure it looks like a public domain
        if "." not in host:
            return False

    return True


def canonicalize_url(url: str) -> str:
    """Normalize URL for deduplication by removing tracking query params and fragments."""
    parsed = urlparse(url.strip())
    scheme = parsed.scheme.lower() or "https"
    netloc = parsed.netloc.lower()
    if netloc.startswith("www."):
        netloc = netloc[4:]
    path = parsed.path or "/"
    if path != "/" and path.endswith("/"):
        path = path[:-1]
    query_items = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if k.lower() not in _TRACKING_PARAMS
    ]
    query = urlencode(sorted(query_items))
    return urlunparse((scheme, netloc, path, "", query, ""))


def extract_domain(url: str) -> str:
    """Extract normalized domain without leading www."""
    host = (urlparse(url).hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    return host


def _matches_domain_set(domain: str, candidates: Set[str]) -> bool:
    return any(domain == d or domain.endswith(f".{d}") for d in candidates)


def infer_publisher_name(domain: str) -> str:
    """Infer readable publisher name from domain."""
    if domain in _PUBLISHER_NAMES:
        return _PUBLISHER_NAMES[domain]
    for known_domain, name in _PUBLISHER_NAMES.items():
        if domain.endswith(f".{known_domain}"):
            return name
    parts = domain.split(".")
    if len(parts) >= 2:
        core = parts[-2]
        if core in {"co", "com", "org", "gov", "ac", "edu", "net"} and len(parts) >= 3:
            core = parts[-3]
        return core.replace("-", " ").title()
    return domain or "Unknown Publisher"


def assess_source_authority(url: str, title: str = "") -> Tuple[SourceAuthorityTier, float, str]:
    """Assess source authority independently of search engine relevance scores."""
    domain = extract_domain(url)
    url_lower = url.lower()
    title_lower = title.lower()

    # Fact-check paths on major news wires
    if (
        _matches_domain_set(domain, _FACT_CHECKER_DOMAINS)
        or ("reuters.com/fact-check" in url_lower)
        or ("apnews.com/ap-fact-check" in url_lower)
        or ("bbc.com/news/reality_check" in url_lower)
    ):
        return (
            SourceAuthorityTier.FACT_CHECKER,
            0.88,
            f"Dedicated fact-checking outlet or wire fact-check desk ({domain}).",
        )

    if _matches_domain_set(domain, _SATIRE_OR_LOW_CREDIBILITY_DOMAINS) or "satire" in domain:
        return (
            SourceAuthorityTier.LOW_CREDIBILITY_OR_SATIRE,
            0.15,
            f"Known satire or low-reliability domain ({domain}); must not be treated as factual reporting.",
        )

    if (
        _matches_domain_set(domain, _PRIMARY_OFFICIAL_DOMAINS)
        or domain.endswith(".gov")
        or ".gov." in domain
        or domain.endswith(".mil")
        or domain.endswith(".int")
    ):
        return (
            SourceAuthorityTier.PRIMARY_OFFICIAL,
            0.95,
            f"Official government, intergovernmental, or regulatory domain ({domain}).",
        )

    if (
        _matches_domain_set(domain, _SCIENTIFIC_ACADEMIC_DOMAINS)
        or domain.endswith(".edu")
        or ".ac." in domain
        or domain.endswith(".edu.au")
    ):
        return (
            SourceAuthorityTier.SCIENTIFIC_ACADEMIC,
            0.90,
            f"Peer-reviewed scientific, academic, or research institution domain ({domain}).",
        )

    if _matches_domain_set(domain, _ESTABLISHED_NEWS_DOMAINS):
        if "opinion" in url_lower or "editorial" in url_lower or title_lower.startswith("opinion:"):
            return (
                SourceAuthorityTier.ESTABLISHED_NEWS,
                0.62,
                f"Opinion/editorial section of established news organization ({domain}).",
            )
        return (
            SourceAuthorityTier.ESTABLISHED_NEWS,
            0.78,
            f"Established news organization with editorial standards ({domain}).",
        )

    if _matches_domain_set(domain, _REFERENCE_DOMAINS):
        return (
            SourceAuthorityTier.REFERENCE_ENCYCLOPEDIA,
            0.60,
            f"Secondary reference or encyclopedia source ({domain}); useful for context, verify primary citations.",
        )

    if _matches_domain_set(domain, _SOCIAL_UGC_DOMAINS):
        return (
            SourceAuthorityTier.GENERAL_WEB,
            0.25,
            f"User-generated or social platform ({domain}); low standalone authority unless primary post.",
        )

    if domain.endswith(".org"):
        return (
            SourceAuthorityTier.GENERAL_WEB,
            0.48,
            f"Non-commercial or organizational domain ({domain}); authority depends on institutional standing.",
        )

    return (
        SourceAuthorityTier.GENERAL_WEB,
        0.38,
        f"General web publisher ({domain}); moderate-to-low standalone authority.",
    )


def _normalize_for_fingerprint(text: str) -> str:
    text = text.lower()
    text = re.sub(r"\b(reuters|associated press|ap|afp|getty images)\b", " ", text)
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def compute_content_hash(title: str, text: str) -> str:
    norm = _normalize_for_fingerprint(f"{title} {text[:1500]}")
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


def _word_shingles(text: str, k: int = 5) -> Set[str]:
    words = _normalize_for_fingerprint(text).split()
    if len(words) < k:
        return {" ".join(words)} if words else set()
    return {" ".join(words[i : i + k]) for i in range(min(len(words) - k + 1, 250))}


def _jaccard(a: Set[str], b: Set[str]) -> float:
    if not a or not b:
        return 0.0
    union = a | b
    return len(a & b) / len(union) if union else 0.0


def detect_syndication_and_deduplicate(
    sources: List[RetrievedSource],
) -> List[RetrievedSource]:
    """
    Collapse exact URL duplicates and detect syndicated / substantially identical articles.
    Marks duplicates with shared syndication_group_id and keeps the highest-authority source as primary.
    """
    by_canonical: Dict[str, RetrievedSource] = {}
    for src in sources:
        canon = canonicalize_url(src.url)
        existing = by_canonical.get(canon)
        if existing is None:
            src.canonical_url = canon
            by_canonical[canon] = src
        else:
            # Merge query/claim provenance and richer content
            for q in src.matched_queries:
                if q not in existing.matched_queries:
                    existing.matched_queries.append(q)
            for cid in src.claim_ids:
                if cid not in existing.claim_ids:
                    existing.claim_ids.append(cid)
            if len(src.content) > len(existing.content):
                existing.content = src.content
            existing.extraction_used = existing.extraction_used or src.extraction_used
            existing.tavily_score = max(existing.tavily_score, src.tavily_score)

    unique_sources = list(by_canonical.values())
    # Sort highest authority first so the primary wire/publisher becomes the canonical group leader
    unique_sources.sort(
        key=lambda s: (s.authority_score, len(s.content), s.tavily_score),
        reverse=True,
    )

    shingles_cache: Dict[str, Set[str]] = {}
    title_cache: Dict[str, str] = {}
    groups: List[Tuple[str, RetrievedSource]] = []

    for src in unique_sources:
        body = src.content or src.snippet
        shingles = _word_shingles(body[:3000], k=5)
        norm_title = _normalize_for_fingerprint(src.title)
        shingles_cache[src.source_id] = shingles
        title_cache[src.source_id] = norm_title

        matched_group: Optional[str] = None
        for gid, rep in groups:
            rep_shingles = shingles_cache[rep.source_id]
            rep_title = title_cache[rep.source_id]

            shingle_sim = _jaccard(shingles, rep_shingles)
            title_sim = (
                SequenceMatcher(None, norm_title, rep_title).ratio()
                if norm_title and rep_title
                else 0.0
            )
            exact_hash_match = bool(
                src.content_hash and rep.content_hash and src.content_hash == rep.content_hash
            )

            if (
                exact_hash_match
                or shingle_sim >= 0.42
                or (title_sim >= 0.86 and shingle_sim >= 0.18)
                or (title_sim >= 0.94 and len(body) < 400)
            ):
                matched_group = gid
                break

        if matched_group is None:
            gid = f"grp_{len(groups) + 1}"
            src.syndication_group_id = gid
            src.is_syndicated_duplicate = False
            groups.append((gid, src))
        else:
            src.syndication_group_id = matched_group
            src.is_syndicated_duplicate = True

    return unique_sources


def rank_sources(sources: Iterable[RetrievedSource]) -> List[RetrievedSource]:
    """
    Rank sources by quality, authority, independence, content completeness, and query coverage.
    Intentionally down-weights syndicated duplicates and never relies solely on search relevance.
    """

    def _score(src: RetrievedSource) -> float:
        content_len = len(src.content or src.snippet)
        content_bonus = min(content_len / 2500.0, 1.0) * 0.15
        query_bonus = min(len(src.matched_queries) / 3.0, 1.0) * 0.12
        date_bonus = 0.05 if src.published_date else 0.0
        extract_bonus = 0.05 if src.extraction_used else 0.0
        retrieval_signal = min(max(src.tavily_score, 0.0), 1.0) * 0.13
        dup_penalty = -0.35 if src.is_syndicated_duplicate else 0.0
        return (
            src.authority_score * 0.50
            + content_bonus
            + query_bonus
            + date_bonus
            + extract_bonus
            + retrieval_signal
            + dup_penalty
        )

    return sorted(sources, key=_score, reverse=True)
