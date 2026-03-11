"""
Web-search discovery layer for TruckHelpNow.

Uses search results to discover public PDFs, recalls, OEM pages, and forum
threads for Volvo VN/VNL/D13 diagnostic topics. Normalizes URLs with
metadata (content type, accessibility, source type, trust score) and
optionally merges into the existing doc index for pipeline ingestion.

Discovery only: does not assume all results are ingestible. Reuse
download_docs, extract_text, extract_candidates for actual ingestion.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError

# Environment variable for Google search via SerpAPI (preferred provider)
SERPAPI_API_KEY_ENV = "SERPAPI_API_KEY"

from scripts.gather.config import DATA_ROOT
from scripts.gather.discover_docs import load_existing_index, save_index
from scripts.gather.models import DOWNLOAD_STATUS_PENDING, normalize_index_entry
from scripts.gather.utils import ensure_dir, normalize_domain

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
LOG = logging.getLogger(__name__)

DISCOVERY_DIR = "discovery"
VOLVO_SEARCH_RESULTS_JSON = "volvo_search_results.json"
VOLVO_DISCOVERY_REPORT_MD = "volvo_discovery_report.md"
DEFAULT_TOP_N_PER_QUERY = 50
REQUEST_DELAY_SECONDS = 1.5
USER_AGENT = (
    "TruckHelpNowDiscovery/1.0 (+documentation collection; diagnostic knowledge)"
)

# ---------------------------------------------------------------------------
# Volvo diagnostic search queries (legacy flat list; truck-specific)
# ---------------------------------------------------------------------------
QUERIES_VOLVO = (
    "volvo truck vnl fault codes",
    "volvo d13 spn fmi",
    "volvo truck vecu pdf",
    "volvo truck wiring diagram pdf",
    "volvo truck recall NHTSA",
)

# ---------------------------------------------------------------------------
# Query expansion: families by intent (truck-specific, avoid passenger-car)
# ---------------------------------------------------------------------------
QUERY_FAMILY_OEM = "oem_docs"
QUERY_FAMILY_RECALLS = "recalls_bulletins"
QUERY_FAMILY_FORUMS = "forums"
QUERY_FAMILY_FAULT_PDF = "fault_code_pdfs"
QUERY_FAMILY_ELECTRICAL_VECU = "electrical_vecu"

QUERY_FAMILIES: list[tuple[str, tuple[str, ...]]] = [
    (QUERY_FAMILY_OEM, (
        "site:volvotrucks.us volvo truck pdf",
        "site:volvotrucks.us volvo vnl body builder",
        "site:volvotrucks.com volvo truck manual pdf",
        "site:volvotrucks.us body builder wiring",
        "site:volvotrucks.us volvo vnl wiring",
    )),
    (QUERY_FAMILY_RECALLS, (
        "site:nhtsa.gov volvo truck recall",
        "site:static.nhtsa.gov volvo truck recall",
        "volvo truck recall NHTSA",
        "volvo VNL recall campaign",
        "volvo truck NHTSA recall pdf",
    )),
    (QUERY_FAMILY_FORUMS, (
        "site:thetruckersreport.com volvo d13 fault code",
        "site:heavyequipmentforums.com volvo d13 spn",
        "site:irv2.com volvo truck diagnostic",
    )),
    (QUERY_FAMILY_FAULT_PDF, (
        "volvo truck vnl fault codes",
        "volvo d13 spn fmi filetype:pdf",
        "volvo truck fault code list filetype:pdf",
        "volvo VECU fault codes PDF",
    )),
    (QUERY_FAMILY_ELECTRICAL_VECU, (
        "volvo vnl vecu pdf",
        "volvo truck vecu electrical pdf",
        "volvo truck ECU wiring diagram filetype:pdf",
        "volvo vnl electrical manual pdf",
    )),
]


def build_volvo_queries(use_expanded: bool = True) -> tuple[tuple[str, ...], dict[str, str]]:
    """
    Return (queries, query_to_family). If use_expanded True, use QUERY_FAMILIES;
    else use QUERIES_VOLVO with query_to_family empty.
    """
    if not use_expanded:
        return QUERIES_VOLVO, {}
    queries: list[str] = []
    query_to_family: dict[str, str] = {}
    for family, qs in QUERY_FAMILIES:
        for q in qs:
            queries.append(q)
            query_to_family[q] = family
    return tuple(queries), query_to_family


# ---------------------------------------------------------------------------
# Domain rules: allowlist (boost) and blocklist (skip). Configurable in one place.
# ---------------------------------------------------------------------------
# Domains or substrings that get trust boost (OEM, gov, established forums)
DOMAIN_ALLOWLIST_BOOST: tuple[str, ...] = (
    "volvotrucks.us",
    "volvotrucks.com",
    "volvogroup.com",
    "volvo.com",
    "nhtsa.gov",
    "safercar.gov",
    "static.nhtsa.gov",
    "thetruckersreport.com",
    "heavyequipmentforums.com",
    "irv2.com",
    "truckingtruth.com",
)

# Domain substrings that cause skip (low-value aggregators, SEO junk, duplicate mirrors)
DOMAIN_BLOCKLIST: tuple[tuple[str, str], ...] = (
    ("pinterest.", "aggregator"),
    ("yelp.com", "aggregator"),
    ("amazon.com", "ecommerce"),
    ("ebay.com", "ecommerce"),
    ("wikiwand.com", "mirror"),
    ("scribd.com", "paywall"),
    ("slideshare.net", "slides"),
    ("quora.com", "qna_generic"),
    ("answers.yahoo.com", "qna_generic"),
    ("tag.", "tag_page"),
    ("/tags/", "tag_page"),
    ("/search?", "search_page"),
    ("?q=", "search_page"),
    ("?s=", "search_page"),
    ("listverse.com", "listicle"),
    ("ranker.com", "listicle"),
    ("best-of-", "seo_junk"),
)

# Discovery relevance: block domains low-value for truck diagnostics (consumer/car/social)
# Checked against domain only.
DOMAIN_DENYLIST_TRUCK: tuple[tuple[str, str], ...] = (
    ("reddit.com", "social_car_forum"),
    ("redd.it", "social_car_forum"),
    ("volvocars.com", "passenger_car_oem"),
    ("polestar.com", "passenger_car"),
    ("swedespeed.com", "car_forum"),
    ("volvoforums.org", "car_forum"),
    ("volvoforums.com", "car_forum"),
    ("volvoclub.org.uk", "car_club"),
)

# Path substrings that cause skip (in addition to SKIP_PATH_KEYWORDS)
SKIP_PATH_PATTERNS: tuple[str, ...] = (
    "/tag/",
    "/tags/",
    "/search",
    "/category/",
    "/author/",
    "/page/",
    "/feed",
    "/wp-content",
    "/amp/",
)

# ---------------------------------------------------------------------------
# Source type classification (discovery layer)
# ---------------------------------------------------------------------------
SOURCE_TYPE_OEM_DOC = "oem_doc"
SOURCE_TYPE_GOVERNMENT_RECALL = "government_recall"
SOURCE_TYPE_FORUM_THREAD = "forum_thread"
SOURCE_TYPE_SERVICE_BULLETIN = "service_bulletin"
SOURCE_TYPE_WIRING_MANUAL = "wiring_manual"
SOURCE_TYPE_ELECTRICAL_ECU_MANUAL = "electrical_ecu_manual"
SOURCE_TYPE_SOCIAL_PAGE = "social_page"
SOURCE_TYPE_UNKNOWN = "unknown"

SOURCE_TYPES = (
    SOURCE_TYPE_OEM_DOC,
    SOURCE_TYPE_GOVERNMENT_RECALL,
    SOURCE_TYPE_FORUM_THREAD,
    SOURCE_TYPE_SERVICE_BULLETIN,
    SOURCE_TYPE_WIRING_MANUAL,
    SOURCE_TYPE_ELECTRICAL_ECU_MANUAL,
    SOURCE_TYPE_SOCIAL_PAGE,
    SOURCE_TYPE_UNKNOWN,
)

# Trust tiers: 4=highest (OEM/gov), 3=medium (forums), 2=low (blogs), 1=lowest (social)
TRUST_HIGHEST = 4
TRUST_MEDIUM = 3
TRUST_LOW = 2
TRUST_LOWEST = 1

# Domains / path hints for classification (lowercase)
OEM_DOMAINS = ("volvotrucks.us", "volvotrucks.com", "volvogroup.com", "volvo.com")
GOV_DOMAINS = ("nhtsa.gov", "safercar.gov", "odi.nhtsa", "static.nhtsa.gov")
FORUM_DOMAINS = (
    "truckersreport.com",
    "heavyequipmentforums.com",
    "reddit.com",
    "irv2.com",
    "truckingtruth.com",
    "thetruckersreport.com",
)
SOCIAL_KEYWORDS = ("facebook.com", "twitter.com", "instagram.com", "linkedin.com", "youtube.com", "tiktok.com")
SKIP_PATH_KEYWORDS = ("/login", "/signin", "/register", "/cart", "/checkout", "/account", "/subscribe", "/newsletter")
SKIP_DOMAIN_KEYWORDS = ("login", "signup", "paywall", "subscribe")

# Volvo truck relevance: boost for truck-diagnostic signals (title/url/snippet)
TRUCK_BOOST_TERMS: tuple[str, ...] = (
    "truck", "vnl", "vnr", "vhd", "vh", "d11", "d13", "d16",
    "vecu", "spn", "fmi", "fault code", "body builder", "body-builder",
    "recall", "nhtsa", "wiring", "schematic", "diagnostic", "ptt ",
    "premium tech tool",
)
# Penalty: passenger-car / consumer signals (cause negative relevance)
PASSENGER_CAR_PENALTY_TERMS: tuple[str, ...] = (
    "xc90", "xc60", "xc40", "s60", "s90", "v60", "v90",
    "polestar", "sedan", "suv", "t5 ", " t5", "t6 ", " t6",
    "battery replacement", "on call", "volvo on call",
)
# Min truck relevance for forum_thread to qualify in strict merge (default exclude forum unless above this)
STRICT_MERGE_MIN_TRUCK_RELEVANCE_FOR_FORUM = 2

# Provider names (used in reports and records)
PROVIDER_GOOGLE = "google"
PROVIDER_DDGS = "ddgs"


# ---------------------------------------------------------------------------
# Search result and provider abstraction
# ---------------------------------------------------------------------------
@dataclass
class SearchResult:
    """Normalized search result from any provider."""
    url: str
    title: str | None
    snippet: str | None
    provider: str
    rank: int


SearchProvider = Callable[[str, int], list[SearchResult]]


def _search_serpapi(query: str, top_n: int) -> list[SearchResult]:
    """
    Google search via SerpAPI. Reads API key from SERPAPI_API_KEY env.
    Paginates (start=0, 10, 20, ...) to gather up to top_n results.
    Returns empty list if key missing, request fails, or rate-limited.
    """
    api_key = (os.environ.get(SERPAPI_API_KEY_ENV) or "").strip()
    if not api_key:
        LOG.debug("SerpAPI: %s not set", SERPAPI_API_KEY_ENV)
        return []
    results: list[SearchResult] = []
    start = 0
    page_size = 10
    while len(results) < top_n:
        params = {
            "q": query,
            "api_key": api_key,
            "engine": "google",
            "start": start,
        }
        url = "https://serpapi.com/search.json?" + urlencode(params)
        try:
            req = Request(url, headers={"User-Agent": USER_AGENT})
            with urlopen(req, timeout=30) as resp:
                if resp.getcode() != 200:
                    break
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            # Rate limit / error response
            if data.get("error"):
                LOG.warning("SerpAPI error: %s", data.get("error"))
                break
            organic = data.get("organic_results") or []
            if not organic:
                break
            for i, item in enumerate(organic):
                if len(results) >= top_n:
                    break
                link = (item.get("link") or item.get("url") or "").strip()
                if not link or not link.startswith(("http://", "https://")):
                    continue
                title = (item.get("title") or "").strip() or None
                snippet = (item.get("snippet") or item.get("description") or "").strip() or None
                results.append(SearchResult(
                    url=link,
                    title=title,
                    snippet=snippet,
                    provider=PROVIDER_GOOGLE,
                    rank=len(results) + 1,
                ))
            if len(organic) < page_size:
                break
            start += page_size
            time.sleep(REQUEST_DELAY_SECONDS)
        except Exception as e:
            LOG.warning("SerpAPI request failed: %s", e)
            break
    return results


def _search_ddgs(query: str, top_n: int) -> list[SearchResult]:
    """DuckDuckGo/DDGS fallback. Returns list[SearchResult] with provider=ddgs and rank."""
    results: list[SearchResult] = []
    try:
        from duckduckgo_search import DDGS
        ddgs = DDGS()
        raw = list(ddgs.text(query, max_results=top_n))
    except ImportError:
        try:
            from ddgs import DDGS
            ddgs = DDGS()
            raw = list(ddgs.text(query, max_results=top_n))
        except ImportError:
            return results
    for i, r in enumerate(raw):
        url = (r.get("href") or r.get("link") or r.get("url") or "").strip()
        if not url or not url.startswith(("http://", "https://")):
            continue
        title = (r.get("title") or "").strip() or None
        snippet = (r.get("body") or r.get("snippet") or "").strip() or None
        results.append(SearchResult(
            url=url,
            title=title,
            snippet=snippet,
            provider=PROVIDER_DDGS,
            rank=i + 1,
        ))
    return results


def _get_providers_in_order() -> list[tuple[str, SearchProvider]]:
    """Provider priority: Google (SerpAPI) first if key set, then DDGS fallback."""
    providers: list[tuple[str, SearchProvider]] = []
    if (os.environ.get(SERPAPI_API_KEY_ENV) or "").strip():
        providers.append((PROVIDER_GOOGLE, _search_serpapi))
    providers.append((PROVIDER_DDGS, _search_ddgs))
    return providers


def fetch_url_metadata(url: str) -> dict:
    """
    Fetch headers (and optionally minimal body for HTML title). Uses HEAD first,
    then GET if needed for content-type or title. Returns dict with status_code,
    content_type, final_url, title (if HTML), accessibility.
    """
    result = {
        "status_code": None,
        "content_type": None,
        "final_url": url,
        "title": None,
        "accessibility": "unknown",
        "error": None,
    }
    if not url or not url.startswith(("http://", "https://")):
        result["error"] = "invalid_url"
        return result
    req = Request(url, headers={"User-Agent": USER_AGENT}, method="HEAD")
    try:
        with urlopen(req, timeout=15) as resp:
            result["status_code"] = resp.getcode()
            result["final_url"] = resp.geturl() or url
            ct = resp.headers.get("Content-Type")
            if ct:
                result["content_type"] = ct.split(";")[0].strip().lower()
            if result["status_code"] == 200:
                result["accessibility"] = "accessible"
            else:
                result["accessibility"] = "http_error"
    except HTTPError as e:
        result["status_code"] = e.code
        result["accessibility"] = "http_error"
        result["error"] = str(e.code)
    except URLError as e:
        result["accessibility"] = "unreachable"
        result["error"] = str(e.reason) if getattr(e, "reason", None) else str(e)
    except Exception as e:
        result["accessibility"] = "error"
        result["error"] = str(e)
    return result


def classify_source_type(
    url: str,
    domain: str,
    content_type: str | None,
    title: str | None,
) -> str:
    """Classify probable source type from URL, domain, content type, and title."""
    u = (url or "").lower()
    d = (domain or "").lower()
    t = (title or "").lower()
    ct = (content_type or "").lower()

    for s in SOCIAL_KEYWORDS:
        if s in u or s in d:
            return SOURCE_TYPE_SOCIAL_PAGE

    for oem in OEM_DOMAINS:
        if oem in d:
            if "pdf" in ct or ".pdf" in u:
                if "wiring" in u or "wiring" in t or "schematic" in u:
                    return SOURCE_TYPE_WIRING_MANUAL
                if "electrical" in u or "ecu" in u or "vecu" in u or "section-3" in u:
                    return SOURCE_TYPE_ELECTRICAL_ECU_MANUAL
                if "manual" in u or "manual" in t or "body-builder" in u:
                    return SOURCE_TYPE_OEM_DOC
            if "recall" in u or "campaign" in u or "bulletin" in u:
                return SOURCE_TYPE_SERVICE_BULLETIN
            return SOURCE_TYPE_OEM_DOC

    for gov in GOV_DOMAINS:
        if gov in d:
            if "rcl" in u or "recall" in u or "odi" in u:
                return SOURCE_TYPE_GOVERNMENT_RECALL
            return SOURCE_TYPE_GOVERNMENT_RECALL

    for f in FORUM_DOMAINS:
        if f in d:
            return SOURCE_TYPE_FORUM_THREAD

    if "pdf" in ct or ".pdf" in u:
        if "wiring" in u or "schematic" in u:
            return SOURCE_TYPE_WIRING_MANUAL
        if "electrical" in u or "ecu" in u or "manual" in u:
            return SOURCE_TYPE_ELECTRICAL_ECU_MANUAL
        if "recall" in u or "bulletin" in u or "tsb" in u:
            return SOURCE_TYPE_SERVICE_BULLETIN
        return SOURCE_TYPE_OEM_DOC

    if "recall" in u or "nhtsa" in u or "tsb" in u or "service bulletin" in t:
        return SOURCE_TYPE_SERVICE_BULLETIN
    if "forum" in u or "forum" in d or "reddit" in d:
        return SOURCE_TYPE_FORUM_THREAD
    if "wiring" in u or "schematic" in u:
        return SOURCE_TYPE_WIRING_MANUAL
    if "electrical" in u or "ecu" in u or "vecu" in u:
        return SOURCE_TYPE_ELECTRICAL_ECU_MANUAL

    return SOURCE_TYPE_UNKNOWN


def get_trust_score(source_type: str, domain: str) -> int:
    """Return trust tier: 4=highest, 3=medium, 2=low, 1=lowest. Allowlist domains get boost."""
    d = (domain or "").lower()
    allowlist_boost = any(x in d for x in DOMAIN_ALLOWLIST_BOOST)
    if source_type == SOURCE_TYPE_OEM_DOC or source_type == SOURCE_TYPE_GOVERNMENT_RECALL:
        return TRUST_HIGHEST
    if source_type == SOURCE_TYPE_SERVICE_BULLETIN or source_type == SOURCE_TYPE_WIRING_MANUAL or source_type == SOURCE_TYPE_ELECTRICAL_ECU_MANUAL:
        if any(x in d for x in OEM_DOMAINS + GOV_DOMAINS) or allowlist_boost:
            return TRUST_HIGHEST
        return TRUST_MEDIUM
    if source_type == SOURCE_TYPE_FORUM_THREAD:
        return TRUST_MEDIUM if not allowlist_boost else TRUST_HIGHEST
    if source_type == SOURCE_TYPE_SOCIAL_PAGE:
        return TRUST_LOWEST
    if allowlist_boost:
        return TRUST_MEDIUM
    return TRUST_LOW


def compute_truck_relevance_score(url: str, title: str | None, snippet: str | None) -> int:
    """
    Score result for Volvo truck diagnostic relevance from url/title/snippet.
    Positive = truck-relevant, negative = passenger-car/consumer, 0 = neutral.
    Used for kept/skip (negative -> skip) and strict-merge candidacy (forum needs min score).
    """
    text = " ".join((url or "", title or "", snippet or "")).lower()
    score = 0
    for term in TRUCK_BOOST_TERMS:
        if term.lower() in text:
            score += 1
    for term in PASSENGER_CAR_PENALTY_TERMS:
        if term.lower() in text:
            score -= 2  # stronger penalty so 1–2 car terms outweigh several truck terms
    return score


def is_accessible(metadata: dict) -> bool:
    """True if URL is considered accessible (200 and content type present or PDF/HTML)."""
    if metadata.get("accessibility") != "accessible":
        return False
    if metadata.get("status_code") != 200:
        return False
    return True


def should_skip(
    url: str,
    domain: str,
    content_type: str | None,
    title: str | None,
    metadata: dict,
    truck_relevance_score: int | None = None,
) -> tuple[bool, str]:
    """
    Decide if URL should be de-prioritized or skipped. Returns (skip, reason).
    Uses DOMAIN_BLOCKLIST, DOMAIN_DENYLIST_TRUCK, SKIP_PATH_PATTERNS, and truck relevance.
    """
    u = (url or "").lower()
    d = (domain or "").lower()
    for kw in SKIP_PATH_KEYWORDS:
        if kw in u:
            return True, "blocked_path"
    for pat in SKIP_PATH_PATTERNS:
        if pat in u:
            return True, "low_value_path"
    for kw in SKIP_DOMAIN_KEYWORDS:
        if kw in d:
            return True, "blocked_domain"
    for pattern, reason in DOMAIN_DENYLIST_TRUCK:
        if pattern in d:
            return True, f"denylist_truck:{reason}"
    for pattern, reason in DOMAIN_BLOCKLIST:
        if pattern in d or pattern in u:
            return True, reason
    if truck_relevance_score is not None and truck_relevance_score < 0:
        return True, "passenger_car_irrelevant"
    if metadata.get("accessibility") == "unreachable" or metadata.get("status_code") in (401, 403, 404, 500):
        return True, "inaccessible"
    ct = metadata.get("content_type") or ""
    if "image/" in ct or "video/" in ct or "audio/" in ct:
        return True, "non_document"
    return False, ""


@dataclass
class DiscoveryRecord:
    """Single discovery entry with metadata."""

    url: str
    title: str | None
    snippet: str | None
    source_query: str
    domain: str
    content_type: str | None
    status_code: int | None
    accessibility: str
    source_type: str
    trust_score: int
    skip_reason: str | None = None
    discovered_at: str = ""
    search_provider: str | None = None
    search_rank: int | None = None
    truck_relevance_score: int | None = None
    # Filled after pipeline run when merged into index
    extracted_text_length: int | None = None
    diagnostic_pattern_count: int | None = None

    def to_dict(self) -> dict:
        return {
            "url": self.url,
            "title": self.title,
            "snippet": (self.snippet or "")[:500],
            "source_query": self.source_query,
            "domain": self.domain,
            "content_type": self.content_type,
            "status_code": self.status_code,
            "accessibility": self.accessibility,
            "source_type": self.source_type,
            "trust_score": self.trust_score,
            "skip_reason": self.skip_reason,
            "discovered_at": self.discovered_at,
            "search_provider": self.search_provider,
            "search_rank": self.search_rank,
            "truck_relevance_score": self.truck_relevance_score,
            "extracted_text_length": self.extracted_text_length,
            "diagnostic_pattern_count": self.diagnostic_pattern_count,
        }


def run_discovery(
    queries: tuple[str, ...] = QUERIES_VOLVO,
    top_n_per_query: int = DEFAULT_TOP_N_PER_QUERY,
    data_root: Path | None = None,
    dedupe: bool = True,
    query_to_family: dict[str, str] | None = None,
) -> tuple[list[DiscoveryRecord], dict]:
    """
    Run search for each query (Google/SerpAPI first, DDGS fallback), fetch metadata,
    classify and score. Returns (records, run_metadata). query_to_family maps query -> family for reporting.
    """
    data_root = data_root or DATA_ROOT
    query_to_family = query_to_family or {}
    providers = _get_providers_in_order()
    if not providers:
        LOG.warning("No search provider available. Install duckduckgo-search or ddgs.")
        return [], {}

    seen_urls: set[str] = set()
    records: list[DiscoveryRecord] = []
    now = datetime.now(timezone.utc).isoformat()
    provider_per_query: list[dict] = []
    results_per_provider: dict[str, int] = {}
    duplicates_removed = 0
    fallback_used: list[str] = []

    for q in queries:
        LOG.info("Search: %s (top %d)", q, top_n_per_query)
        search_results: list[SearchResult] = []
        provider_used: str | None = None
        used_fallback = False
        for name, search_fn in providers:
            try:
                search_results = search_fn(q, top_n_per_query)
                provider_used = name
                if search_results:
                    results_per_provider[name] = results_per_provider.get(name, 0) + len(search_results)
                    if used_fallback:
                        fallback_used.append(q)
                    LOG.info("  %s: %d results", name, len(search_results))
                    break
                if name == PROVIDER_GOOGLE:
                    used_fallback = True
                    LOG.info("  %s: 0 results, trying fallback", name)
                else:
                    LOG.info("  %s: 0 results", name)
            except Exception as e:
                LOG.warning("  %s failed: %s", name, e)
                if name == PROVIDER_GOOGLE:
                    used_fallback = True
                continue
        for sr in search_results:
            url = (sr.url or "").strip()
            if not url or not url.startswith(("http://", "https://")):
                continue
            if dedupe and url in seen_urls:
                duplicates_removed += 1
                continue
            seen_urls.add(url)
            domain = normalize_domain(url)
            truck_relevance = compute_truck_relevance_score(url, sr.title, sr.snippet)
            time.sleep(REQUEST_DELAY_SECONDS)
            meta = fetch_url_metadata(url)
            content_type = meta.get("content_type")
            status_code = meta.get("status_code")
            accessibility = meta.get("accessibility", "unknown")
            skip, reason = should_skip(
                url, domain, content_type, sr.title, meta,
                truck_relevance_score=truck_relevance,
            )
            source_type = classify_source_type(url, domain, content_type, sr.title)
            trust_score = get_trust_score(source_type, domain)
            rec = DiscoveryRecord(
                url=url,
                title=sr.title,
                snippet=sr.snippet,
                source_query=q,
                domain=domain,
                content_type=content_type,
                status_code=status_code,
                accessibility=accessibility,
                source_type=source_type,
                trust_score=trust_score,
                skip_reason=reason if skip else None,
                discovered_at=now,
                search_provider=sr.provider,
                search_rank=sr.rank,
                truck_relevance_score=truck_relevance,
            )
            records.append(rec)
            if skip:
                LOG.debug("Skip %s: %s", url[:60], reason)

        kept_for_query = sum(1 for r in records if r.source_query == q and not r.skip_reason)
        provider_per_query.append({
            "query": q,
            "query_family": query_to_family.get(q, ""),
            "provider_used": provider_used or "none",
            "fallback_used": used_fallback and provider_used != PROVIDER_GOOGLE,
            "result_count": len(search_results),
            "kept_count": kept_for_query,
        })

    kept_count = sum(1 for r in records if not r.skip_reason)
    skipped_count = sum(1 for r in records if r.skip_reason)
    blocked_by_denylist = [r for r in records if r.skip_reason and "denylist_truck" in (r.skip_reason or "")]
    passenger_car_skipped = [r for r in records if r.skip_reason == "passenger_car_irrelevant"]
    blocked_domain_counts = Counter(r.domain for r in blocked_by_denylist if r.domain)
    run_metadata = {
        "provider_per_query": provider_per_query,
        "results_per_provider": results_per_provider,
        "duplicates_removed": duplicates_removed,
        "kept_count": kept_count,
        "skipped_count": skipped_count,
        "fallback_used_queries": fallback_used,
        "query_families": list({query_to_family.get(q, "") for q in queries if query_to_family.get(q, "")}),
        "blocked_domains_truck": dict(blocked_domain_counts.most_common(20)),
        "passenger_car_skipped_count": len(passenger_car_skipped),
        "passenger_car_skipped_sample": [
            {"url": r.url[:80], "title": (r.title or "")[:60], "truck_relevance_score": r.truck_relevance_score}
            for r in passenger_car_skipped[:15]
        ],
        "query_to_family": query_to_family,
    }
    return records, run_metadata


def save_discovery_results(
    data_root: Path,
    records: list[DiscoveryRecord],
    run_metadata: dict | None = None,
) -> Path:
    """Write discovery results to data/discovery/volvo_search_results.json."""
    out_dir = data_root / DISCOVERY_DIR
    ensure_dir(out_dir)
    path = out_dir / VOLVO_SEARCH_RESULTS_JSON
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "queries": list(QUERIES_VOLVO),
        "total": len(records),
        "run_metadata": run_metadata or {},
        "records": [r.to_dict() for r in records],
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)
    LOG.info("Wrote %s (%d records)", path, len(records))
    return path


def generate_report(
    data_root: Path,
    records: list[DiscoveryRecord],
    run_metadata: dict | None = None,
) -> str:
    """Produce markdown report: totals, provider per query, fallback, results per provider, kept vs skipped, top URLs, skipped."""
    run_metadata = run_metadata or {}
    kept = [r for r in records if not r.skip_reason]
    skipped = [r for r in records if r.skip_reason]
    accessible = [r for r in kept if is_accessible({"accessibility": r.accessibility, "status_code": r.status_code})]
    pdfs = [r for r in kept if r.content_type and "pdf" in r.content_type]
    forums = [r for r in kept if r.source_type == SOURCE_TYPE_FORUM_THREAD]
    gov = [r for r in kept if r.source_type == SOURCE_TYPE_GOVERNMENT_RECALL]
    oem = [r for r in kept if r.source_type == SOURCE_TYPE_OEM_DOC]
    high_trust = [r for r in kept if r.trust_score >= TRUST_MEDIUM]
    high_trust.sort(key=lambda r: (-r.trust_score, r.url))
    with_pipeline_stats = [r for r in records if r.extracted_text_length is not None or r.diagnostic_pattern_count is not None]

    lines = [
        "# Volvo Search Discovery Report",
        "",
        f"**Generated:** {datetime.now(timezone.utc).isoformat()}",
        "",
        "## Summary",
        "",
        "| Metric | Count |",
        "|--------|-------|",
        f"| Total discovered (after dedupe) | {len(records)} |",
        f"| Kept (not skipped) | {len(kept)} |",
        f"| Skipped | {len(skipped)} |",
        f"| Duplicates removed | {run_metadata.get('duplicates_removed', 0)} |",
        f"| Accessible (HTTP 200) | {len(accessible)} |",
        f"| PDFs | {len(pdfs)} |",
        f"| Forum threads | {len(forums)} |",
        f"| Government/recall | {len(gov)} |",
        f"| OEM docs | {len(oem)} |",
        f"| With pipeline stats (text length/candidates) | {len(with_pipeline_stats)} |",
        f"| Blocked (truck denylist) | {sum(1 for r in skipped if r.skip_reason and 'denylist_truck' in (r.skip_reason or ''))} |",
        f"| Passenger-car irrelevant (skipped) | {run_metadata.get('passenger_car_skipped_count', 0)} |",
        "",
    ]
    # Top domains discovered (kept only)
    domain_counts = Counter(r.domain for r in kept if r.domain)
    if domain_counts:
        lines.extend([
            "## Top domains discovered (kept)",
            "",
            "| Domain | Count |",
            "|--------|-------|",
        ])
        for dom, count in domain_counts.most_common(20):
            lines.append(f"| {dom} | {count} |")
        lines.extend(["", ""])
    # Top blocked domains (truck denylist)
    blocked_domains_truck = run_metadata.get("blocked_domains_truck") or {}
    if blocked_domains_truck:
        lines.extend([
            "## Top blocked domains (truck denylist)",
            "",
            "| Domain | Blocked count |",
            "|--------|----------------|",
        ])
        for dom, count in sorted(blocked_domains_truck.items(), key=lambda x: -x[1])[:15]:
            lines.append(f"| {dom} | {count} |")
        lines.extend(["", ""])
    # Passenger-car false positives (skipped due to negative truck relevance)
    passenger_car_count = run_metadata.get("passenger_car_skipped_count", 0)
    passenger_car_sample = run_metadata.get("passenger_car_skipped_sample") or []
    if passenger_car_count or passenger_car_sample:
        lines.extend([
            "## Passenger-car false positives (skipped)",
            "",
            f"Total skipped due to passenger-car/consumer signals (negative truck relevance): **{passenger_car_count}**",
            "",
        ])
        for s in passenger_car_sample[:12]:
            lines.append(f"- {s.get('url', '')}")
            lines.append(f"  - {s.get('title', '')} (truck_relevance={s.get('truck_relevance_score')})")
        lines.extend(["", ""])
    # Kept URLs rejected from strict merge (low truck relevance, e.g. forum)
    rejected_strict = run_metadata.get("rejected_from_strict_merge") or []
    if rejected_strict:
        lines.extend([
            "## Kept URLs rejected from strict merge (low truck relevance)",
            "",
            "Kept but would not be merged in strict mode (e.g. forum_thread below truck relevance threshold).",
            "",
        ])
        for r in rejected_strict[:25]:
            lines.append(f"- {r.get('url', '')[:75]}")
            lines.append(f"  - {r.get('reason', '')} | truck_relevance={r.get('truck_relevance_score')} | {r.get('source_type', '')}")
        if len(rejected_strict) > 25:
            lines.append(f"- ... and {len(rejected_strict) - 25} more")
        lines.extend(["", ""])
    # Query families producing most truck-relevant results
    query_to_family = run_metadata.get("query_to_family") or {}
    if query_to_family and kept:
        family_relevance: dict[str, list[int]] = {}
        for r in kept:
            fam = query_to_family.get(r.source_query, "ungrouped")
            family_relevance.setdefault(fam, []).append(r.truck_relevance_score or 0)
        family_agg = [(f, sum(scores), len(scores)) for f, scores in family_relevance.items()]
        family_agg.sort(key=lambda x: -x[1])
        lines.extend([
            "## Query families by truck relevance (kept only)",
            "",
            "| Family | Sum relevance | Kept count |",
            "|--------|----------------|------------|",
        ])
        for fam, total_rel, cnt in family_agg[:15]:
            lines.append(f"| {fam} | {total_rel} | {cnt} |")
        lines.extend(["", ""])
    # Kept URLs by source type
    by_source: dict[str, list[DiscoveryRecord]] = {}
    for r in kept:
        by_source.setdefault(r.source_type, []).append(r)
    if by_source:
        lines.extend([
            "## Kept URLs by source type",
            "",
            "| Source type | Count |",
            "|-------------|-------|",
        ])
        for st in sorted(by_source.keys()):
            lines.append(f"| {st} | {len(by_source[st])} |")
        lines.extend(["", ""])
    # Merge candidates (if present from dry-run)
    merge_candidates = run_metadata.get("merge_candidates") or []
    if merge_candidates:
        lines.extend([
            "## Merge candidates",
            "",
            "URLs that would be merged (dry-run). Reasons: trust_score, source_type, accessible, pdf_or_html.",
            "",
        ])
        for mc in merge_candidates[:40]:
            lines.append(f"- {mc.get('url', '')}")
            reasons_str = ", ".join(mc.get("reasons") or [])
            lines.append(f"  - {reasons_str} | {mc.get('source_type', '')} trust={mc.get('trust_score', '')}")
        if len(merge_candidates) > 40:
            lines.append(f"- ... and {len(merge_candidates) - 40} more")
        lines.extend(["", ""])
    # Rejected high-ranking URLs (skipped but had good rank)
    rejected_high_rank = [r for r in skipped if (r.search_rank or 99) <= 15]
    if rejected_high_rank:
        lines.extend([
            "## Rejected high-ranking URLs (rank ≤15, with reason)",
            "",
        ])
        for r in sorted(rejected_high_rank, key=lambda x: (x.search_rank or 0))[:25]:
            lines.append(f"- **Rank {r.search_rank}** {r.url[:70]}")
            lines.append(f"  - Reason: {r.skip_reason or 'unknown'}")
        if len(rejected_high_rank) > 25:
            lines.append(f"- ... and {len(rejected_high_rank) - 25} more")
        lines.extend(["", ""])
    # Query families and which produced best results
    provider_per_query = run_metadata.get("provider_per_query") or []
    if provider_per_query and any(pq.get("query_family") for pq in provider_per_query):
        family_kept: dict[str, int] = {}
        family_results: dict[str, int] = {}
        for pq in provider_per_query:
            f = pq.get("query_family") or "ungrouped"
            family_kept[f] = family_kept.get(f, 0) + (pq.get("kept_count") or 0)
            family_results[f] = family_results.get(f, 0) + (pq.get("result_count") or 0)
        lines.extend([
            "## Query families and results",
            "",
            "| Family | Total results | Kept |",
            "|--------|---------------|------|",
        ])
        for f in sorted(family_kept.keys(), key=lambda x: -family_kept.get(x, 0)):
            lines.append(f"| {f} | {family_results.get(f, 0)} | {family_kept.get(f, 0)} |")
        lines.extend(["", ""])
    # Provider used per query
    if provider_per_query:
        lines.extend([
            "## Provider used per query",
            "",
            "| Query | Family | Provider | Fallback | Result count | Kept |",
            "|-------|--------|----------|----------|--------------|------|",
        ])
        for pq in provider_per_query:
            lines.append(f"| {pq.get('query', '')[:40]} | {pq.get('query_family', '')} | {pq.get('provider_used', '')} | {pq.get('fallback_used', False)} | {pq.get('result_count', 0)} | {pq.get('kept_count', 0)} |")
        lines.extend(["", ""])
    # Fallback usage
    fallback_queries = run_metadata.get("fallback_used_queries") or []
    if fallback_queries:
        lines.extend([
            "## Fallback usage",
            "",
            "Queries for which the primary provider (Google) returned 0 results or failed; DDGS was used:",
            "",
        ])
        for q in fallback_queries:
            lines.append(f"- {q}")
        lines.append("")
    # Results per provider
    results_per_provider = run_metadata.get("results_per_provider") or {}
    if results_per_provider:
        lines.extend([
            "## Results per provider",
            "",
            "| Provider | Total results (before dedupe) |",
            "|----------|------------------------------|",
        ])
        for prov, count in sorted(results_per_provider.items()):
            lines.append(f"| {prov} | {count} |")
        lines.extend(["", ""])
    lines.extend([
        "## Top high-value URLs (by trust score)",
        "",
    ])
    for r in high_trust[:30]:
        lines.append(f"- **{r.trust_score}** [{r.source_type}] {r.url}")
        if r.title:
            lines.append(f"  - {r.title[:80]}")
    if with_pipeline_stats:
        lines.extend([
            "",
            "## URLs with pipeline stats (extracted text / candidate count)",
            "",
        ])
        for r in sorted(with_pipeline_stats, key=lambda x: (-(x.diagnostic_pattern_count or 0), -(x.extracted_text_length or 0)))[:25]:
            lines.append(f"- {r.url}")
            lines.append(f"  - text length: {r.extracted_text_length or 0}, candidates: {r.diagnostic_pattern_count or 0}")
        lines.append("")
    lines.extend(["", "## Skipped URLs and reasons", ""])
    by_reason: dict[str, list[DiscoveryRecord]] = {}
    for r in skipped:
        by_reason.setdefault(r.skip_reason or "unknown", []).append(r)
    for reason, group in sorted(by_reason.items()):
        lines.append(f"### {reason} ({len(group)})")
        for r in group[:20]:
            lines.append(f"- {r.url}")
        if len(group) > 20:
            lines.append(f"- ... and {len(group) - 20} more")
        lines.append("")
    return "\n".join(lines)


def write_report_file(
    data_root: Path,
    records: list[DiscoveryRecord],
    run_metadata: dict | None = None,
) -> Path:
    """Generate report and write to data/discovery/volvo_discovery_report.md."""
    out_dir = data_root / DISCOVERY_DIR
    ensure_dir(out_dir)
    path = out_dir / VOLVO_DISCOVERY_REPORT_MD
    report = generate_report(data_root, records, run_metadata)
    path.write_text(report, encoding="utf-8")
    LOG.info("Wrote %s", path)
    return path


def enrich_discovery_from_index(data_root: Path) -> int:
    """
    Update discovery results JSON with extracted_text_length and diagnostic_pattern_count
    from the Volvo doc index (for URLs that were merged and then run through the pipeline).
    Returns number of records updated.
    """
    discovery_path = data_root / DISCOVERY_DIR / VOLVO_SEARCH_RESULTS_JSON
    if not discovery_path.exists():
        return 0
    index_path = data_root / "doc_index" / "volvo_discovered.json"
    if not index_path.exists():
        return 0
    with open(index_path, encoding="utf-8") as f:
        entries = json.load(f)
    by_url = {}
    for e in entries:
        u = e.get("discovered_url") or e.get("source_url")
        if u:
            by_url[u] = e
    with open(discovery_path, encoding="utf-8") as f:
        payload = json.load(f)
    updated = 0
    for r in payload.get("records", []):
        u = r.get("url")
        e = by_url.get(u) if u else None
        if not e:
            continue
        changed = False
        txt_path = e.get("extracted_text_path")
        if txt_path:
            full = data_root / txt_path
            if full.exists():
                try:
                    r["extracted_text_length"] = len(full.read_text(encoding="utf-8", errors="replace"))
                    changed = True
                except OSError:
                    pass
        if e.get("candidate_count") is not None:
            r["diagnostic_pattern_count"] = e["candidate_count"]
            changed = True
        if changed:
            updated += 1
    with open(discovery_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)
    return updated


# Source types allowed in strict merge (exclude social, unknown)
STRICT_MERGE_SOURCE_TYPES = frozenset({
    SOURCE_TYPE_OEM_DOC,
    SOURCE_TYPE_GOVERNMENT_RECALL,
    SOURCE_TYPE_SERVICE_BULLETIN,
    SOURCE_TYPE_WIRING_MANUAL,
    SOURCE_TYPE_ELECTRICAL_ECU_MANUAL,
    SOURCE_TYPE_FORUM_THREAD,
})


def get_merge_candidates(
    records: list[DiscoveryRecord],
    existing_urls: set[str],
    min_trust_score: int = TRUST_LOW,
    allowed_source_types: frozenset[str] | None = None,
    only_accessible: bool = True,
    only_pdf_and_html: bool = True,
    strict_merge: bool = False,
) -> list[tuple[DiscoveryRecord, list[str]]]:
    """
    Return list of (record, reasons) that would be merged. Reasons explain why each qualifies.
    When strict_merge True, forum_thread also requires truck_relevance_score >= STRICT_MERGE_MIN_TRUCK_RELEVANCE_FOR_FORUM.
    """
    if allowed_source_types is None:
        allowed_source_types = frozenset(SOURCE_TYPES) - {SOURCE_TYPE_SOCIAL_PAGE}
    candidates: list[tuple[DiscoveryRecord, list[str]]] = []
    for r in records:
        if r.skip_reason:
            continue
        if r.url in existing_urls:
            continue
        reasons: list[str] = []
        if r.trust_score < min_trust_score:
            continue
        reasons.append(f"trust_score={r.trust_score}")
        if r.source_type not in allowed_source_types:
            continue
        reasons.append(f"source_type={r.source_type}")
        if strict_merge and r.source_type == SOURCE_TYPE_FORUM_THREAD:
            rel = r.truck_relevance_score if r.truck_relevance_score is not None else 0
            if rel < STRICT_MERGE_MIN_TRUCK_RELEVANCE_FOR_FORUM:
                continue
            reasons.append(f"truck_relevance={rel}")
        if only_accessible and not is_accessible({"accessibility": r.accessibility, "status_code": r.status_code}):
            continue
        reasons.append("accessible")
        if only_pdf_and_html:
            ct = r.content_type or ""
            if "pdf" not in ct and "html" not in ct:
                continue
            reasons.append("pdf_or_html")
        candidates.append((r, reasons))
    return candidates


def merge_into_volvo_index(
    data_root: Path,
    records: list[DiscoveryRecord],
    min_trust_score: int = TRUST_LOW,
    only_accessible: bool = True,
    only_pdf_and_html: bool = True,
    allowed_source_types: frozenset[str] | None = None,
    dry_run: bool = False,
) -> tuple[int, list[tuple[DiscoveryRecord, list[str]]]]:
    """
    Merge selected discovery records into the Volvo doc index as pending entries.
    If dry_run True, return (0, merge_candidates) and do not write. Otherwise return (added, []).
    """
    existing = load_existing_index(data_root, "volvo")
    existing = [normalize_index_entry(e) for e in existing]
    by_url = {e["discovered_url"]: e for e in existing}
    existing_urls = set(by_url)

    strict_merge = allowed_source_types is not None and allowed_source_types == STRICT_MERGE_SOURCE_TYPES
    candidates = get_merge_candidates(
        records,
        existing_urls,
        min_trust_score=min_trust_score,
        allowed_source_types=allowed_source_types,
        only_accessible=only_accessible,
        only_pdf_and_html=only_pdf_and_html,
        strict_merge=strict_merge,
    )
    if dry_run:
        for r, reasons in candidates:
            LOG.info("  [dry-run] would merge: %s", r.url[:70])
            LOG.info("    reasons: %s", ", ".join(reasons))
        LOG.info("Dry-run: %d URLs would be merged", len(candidates))
        return 0, candidates

    added = 0
    for r, _ in candidates:
        entry = {
            "brand": "volvo",
            "source_domain": r.domain,
            "seed_url": None,
            "source_url": r.url,
            "discovered_url": r.url,
            "download_status": DOWNLOAD_STATUS_PENDING,
            "local_file_path": None,
            "checksum": None,
            "doc_type": None,
            "classification_reason": None,
            "extraction_status": None,
            "extracted_text_path": None,
            "candidate_count": None,
            "review_queue_status": None,
            "import_pack_status": None,
            "discovered_at": r.discovered_at,
            "downloaded_at": None,
            "classified_at": None,
            "extracted_at": None,
            "title": r.title,
            "content_type": r.content_type,
            "content_type_guess": r.content_type,
            "file_size": None,
            "discovered_from": r.url,
            "status": "discovered",
            "notes": None,
            "download_error": None,
            "extraction_error": None,
            "extraction_page_count": None,
            "source_query": r.source_query,
            "discovery_source_type": r.source_type,
            "discovery_trust_score": r.trust_score,
            "discovery_accessibility": r.accessibility,
        }
        by_url[r.url] = entry
        added += 1
        LOG.info("  + %s", r.url[:70])

    save_index(data_root, "volvo", list(by_url.values()))
    LOG.info("Merged %d new URLs into Volvo index", added)
    return added, []


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Discover Volvo diagnostic URLs via web search and optionally merge into doc index.",
    )
    p.add_argument(
        "--queries",
        nargs="*",
        default=None,
        help="Override queries (default: built-in Volvo diagnostic queries).",
    )
    p.add_argument(
        "--top-n",
        type=int,
        default=DEFAULT_TOP_N_PER_QUERY,
        metavar="N",
        help="Max results per query (default: 50).",
        dest="top_n",
    )
    p.add_argument(
        "--data-root",
        type=Path,
        default=DATA_ROOT,
        metavar="DIR",
        help="Data root.",
    )
    p.add_argument(
        "--no-dedupe",
        action="store_true",
        help="Do not dedupe URLs across queries.",
    )
    p.add_argument(
        "--merge",
        action="store_true",
        help="Merge kept results into Volvo doc index (download_status=pending).",
    )
    p.add_argument(
        "--dry-run-merge",
        action="store_true",
        help="Show which URLs would be merged and why; do not write index. Saves merge_candidates into report.",
    )
    p.add_argument(
        "--strict-merge",
        action="store_true",
        help="Stricter merge: min trust 3, only OEM/gov/forum/bulletin/wiring/ECU source types.",
    )
    p.add_argument(
        "--no-expanded-queries",
        action="store_true",
        help="Use legacy flat query list instead of expanded query families.",
    )
    p.add_argument(
        "--min-trust",
        type=int,
        default=TRUST_LOW,
        choices=(1, 2, 3, 4),
        help="Min trust score for merge (default 2).",
    )
    p.add_argument(
        "--report-only",
        action="store_true",
        help="Only load existing results and regenerate report (no search).",
    )
    p.add_argument(
        "--merge-from-file",
        action="store_true",
        help="Load discovery results from JSON and merge into Volvo index (no search). Use with --strict-merge as needed.",
    )
    p.add_argument(
        "--enrich",
        action="store_true",
        help="Update discovery JSON from Volvo index (text length, candidate count); use after pipeline run.",
    )
    p.add_argument(
        "--require-google",
        action="store_true",
        help="Require SERPAPI_API_KEY to be set; exit with error if missing (ensures Google-first run, no silent DDGS fallback).",
    )
    p.add_argument("-v", "--verbose", action="store_true", help="Verbose logging.")
    return p.parse_args()


def main() -> None:
    args = _parse_args()
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    data_root = args.data_root.resolve()
    ensure_dir(data_root)

    if args.require_google and not args.report_only:
        api_key = (os.environ.get(SERPAPI_API_KEY_ENV) or "").strip()
        if not api_key:
            LOG.error(
                "Google-first discovery required but SERPAPI_API_KEY is not set. "
                "Set SERPAPI_API_KEY in the environment to use Google via SerpAPI; otherwise discovery will use DDGS only."
            )
            raise SystemExit(1)

    def _load_records_from_file(path: Path) -> list[DiscoveryRecord]:
        with open(path, encoding="utf-8") as f:
            payload = json.load(f)
        return [
            DiscoveryRecord(
                url=r["url"],
                title=r.get("title"),
                snippet=r.get("snippet"),
                source_query=r.get("source_query", ""),
                domain=r.get("domain", ""),
                content_type=r.get("content_type"),
                status_code=r.get("status_code"),
                accessibility=r.get("accessibility", "unknown"),
                source_type=r.get("source_type", SOURCE_TYPE_UNKNOWN),
                trust_score=r.get("trust_score", TRUST_LOW),
                skip_reason=r.get("skip_reason"),
                discovered_at=r.get("discovered_at", ""),
                search_provider=r.get("search_provider"),
                search_rank=r.get("search_rank"),
                truck_relevance_score=r.get("truck_relevance_score"),
                extracted_text_length=r.get("extracted_text_length"),
                diagnostic_pattern_count=r.get("diagnostic_pattern_count"),
            )
            for r in payload.get("records", [])
        ]

    if args.merge_from_file:
        path = data_root / DISCOVERY_DIR / VOLVO_SEARCH_RESULTS_JSON
        if not path.exists():
            LOG.error("No results file at %s. Run discovery first or use --report-only to regenerate report.", path)
            raise SystemExit(1)
        records = _load_records_from_file(path)
        min_trust = TRUST_MEDIUM if args.strict_merge else args.min_trust
        allowed = STRICT_MERGE_SOURCE_TYPES if args.strict_merge else None
        added, _ = merge_into_volvo_index(
            data_root,
            records,
            min_trust_score=min_trust,
            only_accessible=True,
            only_pdf_and_html=True,
            allowed_source_types=allowed,
            dry_run=False,
        )
        LOG.info("Merge-from-file complete: %d URLs merged into Volvo index", added)
        return

    if args.report_only:
        path = data_root / DISCOVERY_DIR / VOLVO_SEARCH_RESULTS_JSON
        if not path.exists():
            LOG.error("No results file at %s. Run without --report-only first.", path)
            raise SystemExit(1)
        if args.enrich:
            n = enrich_discovery_from_index(data_root)
            LOG.info("Enriched %d discovery records from index", n)
        with open(path, encoding="utf-8") as f:
            payload = json.load(f)
        run_metadata = payload.get("run_metadata") or {}
        records = _load_records_from_file(path)
        write_report_file(data_root, records, run_metadata)
        return

    if args.queries:
        queries = tuple(args.queries)
        query_to_family = {}
    else:
        queries, query_to_family = build_volvo_queries(use_expanded=not args.no_expanded_queries)
    records, run_metadata = run_discovery(
        queries=queries,
        top_n_per_query=args.top_n,
        data_root=data_root,
        dedupe=not args.no_dedupe,
        query_to_family=query_to_family,
    )
    if not records:
        LOG.warning("No discovery records. Set SERPAPI_API_KEY and/or install duckduckgo-search or ddgs.")
    min_trust = TRUST_MEDIUM if args.strict_merge else args.min_trust
    allowed = STRICT_MERGE_SOURCE_TYPES if args.strict_merge else None
    if args.dry_run_merge and records:
        _, candidates = merge_into_volvo_index(
            data_root,
            records,
            min_trust_score=min_trust,
            only_accessible=True,
            only_pdf_and_html=True,
            allowed_source_types=allowed,
            dry_run=True,
        )
        run_metadata["merge_candidates"] = [
            {"url": r.url, "reasons": reasons, "source_type": r.source_type, "trust_score": r.trust_score}
            for r, reasons in candidates
        ]
        candidate_urls = {c[0].url for c in candidates}
        existing = load_existing_index(data_root, "volvo")
        existing_urls = {e.get("discovered_url") or e.get("source_url") for e in existing if e.get("discovered_url") or e.get("source_url")}
        rejected_strict = [
            {
                "url": r.url,
                "reason": "forum_low_truck_relevance" if r.source_type == SOURCE_TYPE_FORUM_THREAD and (r.truck_relevance_score or 0) < STRICT_MERGE_MIN_TRUCK_RELEVANCE_FOR_FORUM else "other",
                "truck_relevance_score": r.truck_relevance_score,
                "source_type": r.source_type,
            }
            for r in records
            if not r.skip_reason and r.url not in existing_urls and r.url not in candidate_urls
        ]
        run_metadata["rejected_from_strict_merge"] = rejected_strict
    save_discovery_results(data_root, records, run_metadata)
    write_report_file(data_root, records, run_metadata)
    if args.merge and records and not args.dry_run_merge:
        merge_into_volvo_index(
            data_root,
            records,
            min_trust_score=min_trust,
            only_accessible=True,
            only_pdf_and_html=True,
            allowed_source_types=allowed,
            dry_run=False,
        )


if __name__ == "__main__":
    main()
