"""
Document downloader for the multi-brand truck document collection tool.

Reads the discovered document index, downloads PDFs and HTML pages to
data/raw_docs/<brand>/, and updates index metadata (local_file_path,
download_status, content_type, file_size, last_downloaded_at, checksum).
Skips already-downloaded files unless --force is used. Resumable.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError

from scripts.gather.config import DATA_ROOT, get_brand_by_slug, list_brands
from scripts.gather.discover_docs import load_existing_index, save_index
from scripts.gather.models import (
    DOWNLOAD_STATUS_DOWNLOADED,
    DOWNLOAD_STATUS_FAILED,
    normalize_index_entry,
)
from scripts.gather.utils import ensure_dir, url_to_safe_path

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
LOG = logging.getLogger(__name__)

DEFAULT_USER_AGENT = (
    "TruckDocDownload/1.0 (+https://github.com/truck-doc-tool; documentation collection)"
)

RAW_DOCS_DIR = "raw_docs"
PDF_CONTENT_TYPE = "application/pdf"
HTML_CONTENT_TYPES = ("text/html", "application/xhtml+xml")
REQUEST_DELAY_SECONDS = 1.0


# ---------------------------------------------------------------------------
# Download and file handling
# ---------------------------------------------------------------------------
def _compute_checksum(data: bytes) -> str:
    """Return sha256 hex digest with algorithm prefix."""
    h = hashlib.sha256(data).hexdigest()
    return f"sha256:{h}"


def _choose_extension(content_type: str | None, url: str) -> str:
    """Pick file extension from Content-Type or URL."""
    if content_type:
        ct = content_type.split(";")[0].strip().lower()
        if "pdf" in ct:
            return ".pdf"
        if "html" in ct or "xhtml" in ct:
            return ".html"
    path = url.split("?")[0]
    if path.lower().endswith(".pdf"):
        return ".pdf"
    return ".html"


# Gzip magic bytes: first two bytes of a gzip stream (RFC 1952)
_GZIP_MAGIC = b"\x1f\x8b"


def _maybe_decompress(body: bytes) -> bytes:
    """
    If body is gzip-compressed (magic bytes 1f 8b), decompress and return.
    Otherwise return body unchanged. Deterministic; one-shot decompress only.
    If decompression fails (e.g. truncated), return original body unchanged.
    """
    if len(body) >= 2 and body[:2] == _GZIP_MAGIC:
        try:
            return gzip.decompress(body)
        except OSError as e:
            LOG.debug("gzip decompress failed, using raw body: %s", e)
            return body
    return body


def _fetch(url: str, user_agent: str, timeout: int = 60) -> tuple[bytes, str | None]:
    """GET url; return (body, content_type). Body is decompressed if gzip-encoded."""
    req = Request(url, headers={"User-Agent": user_agent})
    with urlopen(req, timeout=timeout) as resp:
        body = resp.read()
        body = _maybe_decompress(body)
        ct = resp.headers.get("Content-Type")
        return body, ct


def download_entry(
    entry: dict,
    brand_slug: str,
    raw_docs_base: Path,
    data_root: Path,
    user_agent: str,
    force: bool,
) -> bool:
    """
    Download one document; update entry in place with local_file_path,
    download_status, content_type, file_size, last_downloaded_at, checksum.
    Returns True if file was written (new or re-downloaded), False if skipped or failed.
    """
    url = entry.get("discovered_url") or entry.get("source_url")
    if not url:
        LOG.warning("Entry missing discovered_url/source_url, skipping")
        entry["download_status"] = DOWNLOAD_STATUS_FAILED
        entry["download_error"] = "missing_url"
        entry["downloaded_at"] = datetime.now(timezone.utc).isoformat()
        return False

    local_rel = entry.get("local_file_path")
    if not force and entry.get("download_status") == DOWNLOAD_STATUS_DOWNLOADED and local_rel:
        full = data_root / local_rel
        if full.exists():
            LOG.debug("Already downloaded: %s", url[:70])
            return False

    LOG.info("Downloading: %s", url[:80])
    try:
        body, content_type = _fetch(url, user_agent)
    except (URLError, HTTPError, OSError) as e:
        LOG.warning("Download failed %s: %s", url[:60], e)
        entry["download_status"] = DOWNLOAD_STATUS_FAILED
        entry["download_error"] = str(e)[:200]
        entry["downloaded_at"] = datetime.now(timezone.utc).isoformat()
        return False

    ct = (content_type or "").split(";")[0].strip().lower() if content_type else None
    ext = _choose_extension(content_type, url)
    safe_path = url_to_safe_path(url, raw_docs_base)
    out_path = safe_path.with_suffix(ext)
    ensure_dir(out_path.parent)
    out_path.write_bytes(body)

    rel_path = out_path.relative_to(data_root)
    entry["local_file_path"] = str(rel_path).replace("\\", "/")
    entry["download_status"] = DOWNLOAD_STATUS_DOWNLOADED
    entry["content_type"] = ct or entry.get("content_type_guess", "application/octet-stream")
    entry["file_size"] = len(body)
    entry["downloaded_at"] = datetime.now(timezone.utc).isoformat()
    entry["checksum"] = _compute_checksum(body)
    if "download_error" in entry:
        del entry["download_error"]

    LOG.info("  -> %s (%d bytes)", entry["local_file_path"], entry["file_size"])
    return True


def download_brand(
    brand_slug: str,
    data_root: Path,
    user_agent: str,
    force: bool,
    dry_run: bool,
) -> tuple[int, int]:
    """
    Load index for brand, download each document (unless skipped), save index.
    Returns (downloaded_count, skipped_count).
    """
    raw_docs_base = data_root / RAW_DOCS_DIR / brand_slug
    ensure_dir(raw_docs_base)
    entries = load_existing_index(data_root, brand_slug)
    entries = [normalize_index_entry(e) for e in entries]
    if not entries:
        LOG.info("No index entries for brand %s", brand_slug)
        return 0, 0

    downloaded = 0
    skipped = 0
    for entry in entries:
        if dry_run:
            url = entry.get("discovered_url") or entry.get("source_url")
            if force or entry.get("download_status") != "downloaded":
                LOG.info("[dry-run] Would download: %s", (url or "")[:70])
                downloaded += 1
            else:
                skipped += 1
            continue

        if not force and entry.get("download_status") == DOWNLOAD_STATUS_DOWNLOADED and entry.get("local_file_path"):
            full = data_root / entry["local_file_path"]
            if full.exists():
                skipped += 1
                continue

        time.sleep(REQUEST_DELAY_SECONDS)
        if download_entry(entry, brand_slug, raw_docs_base, data_root, user_agent, force):
            downloaded += 1
        else:
            if entry.get("download_status") == DOWNLOAD_STATUS_DOWNLOADED:
                skipped += 1

    if not dry_run and entries:
        save_index(data_root, brand_slug, entries)
    return downloaded, skipped


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Download discovered truck documents to data/raw_docs/<brand>/.",
    )
    p.add_argument(
        "--brand",
        type=str,
        metavar="SLUG",
        help="Download for a single brand (e.g. volvo, freightliner).",
    )
    p.add_argument(
        "--all-brands",
        action="store_true",
        help="Download for all brands that have an index.",
    )
    p.add_argument(
        "--force",
        action="store_true",
        help="Re-download even if file already exists.",
    )
    p.add_argument(
        "--data-root",
        type=Path,
        default=DATA_ROOT,
        metavar="DIR",
        help="Data root (default: project data/).",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Only log what would be downloaded; do not write files or index.",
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
            get_brand_by_slug(args.brand)
        except KeyError:
            LOG.error("Unknown brand: %s", args.brand)
            raise SystemExit(1)
        brands = [args.brand]
    else:
        brands = [c.slug for c in list_brands()]

    total_downloaded = 0
    total_skipped = 0
    for slug in brands:
        index_path = data_root / "doc_index" / f"{slug}_discovered.json"
        if not index_path.exists():
            LOG.info("No index for %s, skipping", slug)
            continue
        LOG.info("Download docs for brand: %s", slug)
        n_dl, n_skip = download_brand(
            slug,
            data_root,
            user_agent=DEFAULT_USER_AGENT,
            force=args.force,
            dry_run=args.dry_run,
        )
        total_downloaded += n_dl
        total_skipped += n_skip
        LOG.info("Brand %s: %d downloaded, %d skipped", slug, n_dl, n_skip)

    LOG.info("Total: %d downloaded, %d skipped", total_downloaded, total_skipped)


if __name__ == "__main__":
    main()
