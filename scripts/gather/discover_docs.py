"""
Multi-brand public document discovery crawler.

Starting from configured seed URLs, crawls allowed domains to discover
PDF links and useful HTML document pages. Stores metadata in data/doc_index/.
Resumable, rate-limited, and respectful of robots.txt.
"""

from __future__ import annotations

import argparse
import json
import logging
import time
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen
from urllib.robotparser import RobotFileParser
from urllib.error import URLError, HTTPError

from scripts.gather.config import DATA_ROOT, load_config, get_brand_by_slug, list_brands
from scripts.gather.models import BrandConfig, BrandId, DOWNLOAD_STATUS_PENDING, normalize_index_entry
from scripts.gather.utils import ensure_dir, normalize_domain

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
LOG = logging.getLogger(__name__)

# Default User-Agent (polite, identifiable)
DEFAULT_USER_AGENT = (
    "TruckDocDiscovery/1.0 (+https://github.com/truck-doc-tool; documentation collection)"
)

# Content types we treat as documents (for discovery)
PDF_CONTENT_TYPE = "application/pdf"
HTML_CONTENT_TYPES = ("text/html", "application/xhtml+xml")

# File extensions we always treat as document targets
DOC_EXTENSIONS = (".pdf", ".PDF")


# ---------------------------------------------------------------------------
# HTML link and title extraction (stdlib only)
# ---------------------------------------------------------------------------
class _LinkTitleParser(HTMLParser):
    """Extract <a href> links and <title> from HTML."""

    def __init__(self) -> None:
        super().__init__()
        self.links: list[str] = []
        self.title: str | None = None
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a":
            for k, v in attrs:
                if k == "href" and v:
                    self.links.append(v.strip())
                    break
        elif tag == "title":
            self._in_title = True

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title = (self.title or "") + data

    def get_title(self) -> str | None:
        t = (self.title or "").strip()
        return t if t else None


# ---------------------------------------------------------------------------
# URL filtering (config-driven)
# ---------------------------------------------------------------------------
def _url_path(url: str) -> str:
    parsed = urlparse(url)
    return (parsed.path or "/").lower()


def _is_blocked_url(url: str, config: BrandConfig) -> bool:
    """True if URL should not be crawled (blocked path or keyword)."""
    path = _url_path(url)
    path_lower = path.lower()
    url_lower = url.lower()
    for pat in config.blocked_path_patterns:
        if pat.lower() in path_lower:
            return True
    for kw in config.blocked_keywords:
        if kw.lower() in path_lower or kw.lower() in url_lower:
            return True
    return False


def _is_allowed_domain(url: str, config: BrandConfig) -> bool:
    """True if URL belongs to an allowed domain."""
    return config.is_domain_allowed(normalize_domain(url))


def _scheme_allowed(url: str, config: BrandConfig) -> bool:
    parsed = urlparse(url)
    return (parsed.scheme or "").lower() in config.crawl_rule.allowed_schemes


def _is_document_url(url: str) -> bool:
    """True if URL looks like a document (PDF or similar) we want to index."""
    path = urlparse(url).path or ""
    path_lower = path.lower()
    if any(path_lower.endswith(ext) for ext in DOC_EXTENSIONS):
        return True
    if ".pdf" in path_lower or "/pdf/" in path_lower:
        return True
    return False


def _content_type_guess(url: str, response_content_type: str | None) -> str:
    """Guess content_type for index (e.g. application/pdf, text/html)."""
    if response_content_type:
        # Take first part (e.g. "application/pdf" from "application/pdf; charset=...")
        ct = response_content_type.split(";")[0].strip().lower()
        if ct:
            return ct
    path = urlparse(url).path or ""
    if path.lower().endswith(".pdf"):
        return PDF_CONTENT_TYPE
    return "text/html"


# ---------------------------------------------------------------------------
# Fetch and parse
# ---------------------------------------------------------------------------
def _fetch(
    url: str,
    user_agent: str,
    timeout: int = 30,
) -> tuple[bytes, str | None, dict]:
    """
    GET url; return (body, content_type, headers_dict).
    Does not follow redirects; returns final URL via headers if needed.
    """
    req = Request(url, headers={"User-Agent": user_agent})
    try:
        with urlopen(req, timeout=timeout) as resp:
            body = resp.read()
            ct = resp.headers.get("Content-Type")
            headers = dict(resp.headers)
            return body, ct, headers
    except (URLError, HTTPError, OSError) as e:
        LOG.debug("Fetch failed %s: %s", url, e)
        raise


def _parse_html(html_bytes: bytes, base_url: str) -> tuple[list[str], str | None]:
    """Extract absolute links and page title from HTML."""
    try:
        text = html_bytes.decode("utf-8", errors="replace")
    except Exception:
        text = html_bytes.decode("latin-1", errors="replace")
    parser = _LinkTitleParser()
    try:
        parser.feed(text)
    except Exception:
        return [], None
    links = []
    for href in parser.links:
        abs_url = urljoin(base_url, href)
        # Strip fragment
        parsed = urlparse(abs_url)
        if parsed.fragment:
            abs_url = parsed._replace(fragment="").geturl()
        if abs_url and abs_url != base_url:
            links.append(abs_url)
    return links, parser.get_title()


# ---------------------------------------------------------------------------
# Robots.txt
# ---------------------------------------------------------------------------
def _robots_allowed(url: str, user_agent: str, rp: RobotFileParser | None) -> bool:
    if rp is None:
        return True
    try:
        return rp.can_fetch(user_agent, url)
    except Exception:
        return True


def _load_robots(origin: str, user_agent: str, respect: bool) -> RobotFileParser | None:
    if not respect:
        return None
    parsed = urlparse(origin)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    rp = RobotFileParser()
    try:
        rp.set_url(robots_url)
        rp.read()
        return rp
    except Exception:
        LOG.debug("Could not load robots.txt for %s", origin)
        return None


# ---------------------------------------------------------------------------
# Discovery state and index
# ---------------------------------------------------------------------------
DOC_INDEX_DIR = "doc_index"
STATE_DIR = "doc_index"
INDEX_FILENAME = "discovered.json"
STATE_FILENAME = "crawl_state.json"


def _index_path(data_root: Path, brand_slug: str) -> Path:
    return data_root / DOC_INDEX_DIR / f"{brand_slug}_{INDEX_FILENAME}"


def _state_path(data_root: Path, brand_slug: str) -> Path:
    return data_root / STATE_DIR / f"{brand_slug}_{STATE_FILENAME}"


def load_existing_index(data_root: Path, brand_slug: str) -> list[dict]:
    """Load previously discovered entries (for merge/dedupe)."""
    path = _index_path(data_root, brand_slug)
    if not path.exists():
        return []
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return []


def load_visited_state(data_root: Path, brand_slug: str) -> set[str]:
    """Load set of already-visited page URLs (for resume)."""
    path = _state_path(data_root, brand_slug)
    if not path.exists():
        return set()
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return set(data.get("visited_urls", []))
    except (json.JSONDecodeError, OSError):
        return set()


def save_index(data_root: Path, brand_slug: str, entries: list[dict]) -> None:
    """Write discovered document index (JSON array)."""
    ensure_dir(data_root / DOC_INDEX_DIR)
    path = _index_path(data_root, brand_slug)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(entries, f, indent=2, ensure_ascii=False)


def save_state(data_root: Path, brand_slug: str, visited_urls: set[str]) -> None:
    """Write crawl state for resume."""
    ensure_dir(data_root / STATE_DIR)
    path = _state_path(data_root, brand_slug)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"visited_urls": sorted(visited_urls)}, f, indent=2)


# ---------------------------------------------------------------------------
# Crawl one brand
# ---------------------------------------------------------------------------
def discover_brand(
    config: BrandConfig,
    data_root: Path,
    max_pages: int | None = None,
    dry_run: bool = False,
) -> list[dict]:
    """
    Crawl brand's seed URLs and allowed domains; discover documents.
    Returns list of discovered document entries (merged with existing index).
    """
    rule = config.crawl_rule
    user_agent = rule.user_agent or DEFAULT_USER_AGENT
    delay = max(0.5, rule.request_delay_seconds)
    limit = max_pages or rule.max_pages_per_run
    respect_robots = rule.respect_robots_txt
    max_depth = rule.max_depth

    # Resumable: load existing index and visited set (normalize so all entries have canonical keys)
    existing = load_existing_index(data_root, config.slug)
    existing = [normalize_index_entry(e) for e in existing]
    by_url: dict[str, dict] = {e["discovered_url"]: e for e in existing}
    visited: set[str] = load_visited_state(data_root, config.slug)

    # Queue: (url, depth)
    seed_tuples = [(u, 0) for u in config.seed_urls]
    queue: list[tuple[str, int]] = []
    for u, d in seed_tuples:
        if _scheme_allowed(u, config) and _is_allowed_domain(u, config) and not _is_blocked_url(u, config):
            norm = u.rstrip("/") or u
            if norm not in visited:
                queue.append((norm, d))

    pages_done = 0
    new_docs: list[dict] = []
    robots_cache: dict[str, RobotFileParser | None] = {}

    while queue and (limit is None or pages_done < limit):
        url, depth = queue.pop(0)
        if url in visited:
            continue
        if not _is_allowed_domain(url, config) or _is_blocked_url(url, config):
            continue
        if depth > max_depth:
            continue

        visited.add(url)

        # Respect robots.txt
        if respect_robots and not dry_run:
            parsed = urlparse(url)
            origin = f"{parsed.scheme}://{parsed.netloc}"
            if origin not in robots_cache:
                robots_cache[origin] = _load_robots(origin, user_agent, True)
            if not _robots_allowed(url, user_agent, robots_cache[origin]):
                LOG.debug("Robots disallow: %s", url)
                pages_done += 1
                continue

        # Rate limit
        if not dry_run:
            time.sleep(delay)

        LOG.info("Crawl [%s] depth=%d %s", config.slug, depth, url[:80])

        if dry_run:
            pages_done += 1
            continue

        try:
            body, content_type, _ = _fetch(url, user_agent)
        except Exception as e:
            LOG.warning("Fetch failed %s: %s", url, e)
            pages_done += 1
            continue

        ct_lower = (content_type or "").split(";")[0].strip().lower()

        # PDF or other binary doc: index as document, do not parse
        if ct_lower == PDF_CONTENT_TYPE or _is_document_url(url):
            seed_url = url if url in config.seed_urls else None
            entry = {
                "brand": config.slug,
                "source_domain": normalize_domain(url),
                "seed_url": seed_url,
                "source_url": url,
                "discovered_url": url,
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
                "discovered_at": datetime.now(timezone.utc).isoformat(),
                "downloaded_at": None,
                "classified_at": None,
                "extracted_at": None,
                "title": None,
                "content_type": None,
                "content_type_guess": _content_type_guess(url, content_type),
                "file_size": None,
                "discovered_from": url,
                "status": "discovered",
                "notes": None,
                "download_error": None,
                "extraction_error": None,
                "extraction_page_count": None,
            }
            if url not in by_url:
                by_url[url] = entry
                new_docs.append(entry)
                LOG.info("  -> doc: %s", url[:80])
            pages_done += 1
            continue

        # HTML: parse for links and title; index this page as doc if useful
        if ct_lower in HTML_CONTENT_TYPES:
            links, title = _parse_html(body, url)
            # Index this HTML page as a document if it looks useful (e.g. has doc-like path)
            path = _url_path(url)
            preferred = any(p in path for p in config.preferred_document_patterns)
            if preferred or any(p in url.lower() for p in config.preferred_document_patterns):
                seed_url = url if url in config.seed_urls else None
                entry = {
                    "brand": config.slug,
                    "source_domain": normalize_domain(url),
                    "seed_url": seed_url,
                    "source_url": url,
                    "discovered_url": url,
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
                    "discovered_at": datetime.now(timezone.utc).isoformat(),
                    "downloaded_at": None,
                    "classified_at": None,
                    "extracted_at": None,
                    "title": title,
                    "content_type": "text/html",
                    "content_type_guess": "text/html",
                    "file_size": None,
                    "discovered_from": url,
                    "status": "discovered",
                    "notes": None,
                    "download_error": None,
                    "extraction_error": None,
                    "extraction_page_count": None,
                }
                if url not in by_url:
                    by_url[url] = entry
                    new_docs.append(entry)
                    LOG.info("  -> doc (html): %s", title or url[:60])

            # Enqueue same-domain links for crawling (dedupe)
            for link in links:
                if not _scheme_allowed(link, config):
                    continue
                if not _is_allowed_domain(link, config):
                    continue
                if _is_blocked_url(link, config):
                    continue
                # Normalize
                parsed = urlparse(link)
                clean = parsed._replace(fragment="").geturl()
                clean = clean.rstrip("/") or clean
                if clean in visited or any(q[0] == clean for q in queue):
                    continue
                if depth + 1 <= max_depth:
                    queue.append((clean, depth + 1))

                # If it's a document URL, also add to index immediately (we won't crawl it as HTML)
                if _is_document_url(link):
                    if clean not in by_url:
                        seed_url = url if url in config.seed_urls else None
                        entry = {
                            "brand": config.slug,
                            "source_domain": normalize_domain(clean),
                            "seed_url": seed_url,
                            "source_url": clean,
                            "discovered_url": clean,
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
                            "discovered_at": datetime.now(timezone.utc).isoformat(),
                            "downloaded_at": None,
                            "classified_at": None,
                            "extracted_at": None,
                            "title": None,
                            "content_type": None,
                            "content_type_guess": _content_type_guess(clean, None),
                            "file_size": None,
                            "discovered_from": url,
                            "status": "discovered",
                            "notes": None,
                            "download_error": None,
                            "extraction_error": None,
                            "extraction_page_count": None,
                        }
                        by_url[clean] = entry
                        new_docs.append(entry)
                        LOG.info("  -> doc (link): %s", clean[:80])

        pages_done += 1

    # Persist merged index and state
    all_entries = list(by_url.values())
    if not dry_run:
        save_index(data_root, config.slug, all_entries)
        save_state(data_root, config.slug, visited)

    return all_entries


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Discover public truck documents from configured brand seed URLs.",
    )
    p.add_argument(
        "--brand",
        type=str,
        metavar="SLUG",
        help="Run discovery for a single brand (slug, e.g. volvo, freightliner).",
    )
    p.add_argument(
        "--all-brands",
        action="store_true",
        help="Run discovery for all configured brands.",
    )
    p.add_argument(
        "--max-pages",
        type=int,
        default=None,
        metavar="N",
        help="Max pages to crawl per brand (default: from config).",
    )
    p.add_argument(
        "--data-root",
        type=Path,
        default=DATA_ROOT,
        metavar="DIR",
        help="Data root directory (default: project data/).",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Only queue and log; do not fetch or write index.",
    )
    p.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Verbose (DEBUG) logging.",
    )
    args = p.parse_args()
    if not args.brand and not args.all_brands:
        p.error("Specify --brand SLUG or --all-brands")
    if args.brand and args.all_brands:
        p.error("Specify either --brand or --all-brands, not both.")
    return args


def main() -> None:
    args = _parse_args()
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    data_root = args.data_root.resolve()
    ensure_dir(data_root)

    if args.brand:
        try:
            config = get_brand_by_slug(args.brand)
        except KeyError:
            LOG.error("Unknown brand: %s", args.brand)
            raise SystemExit(1)
        brands = [config]
    else:
        brands = list(list_brands())

    for config in brands:
        LOG.info("Discover docs for brand: %s (%s)", config.display_name, config.slug)
        entries = discover_brand(
            config,
            data_root,
            max_pages=args.max_pages,
            dry_run=args.dry_run,
        )
        LOG.info("Brand %s: %d documents in index", config.slug, len(entries))


if __name__ == "__main__":
    main()
