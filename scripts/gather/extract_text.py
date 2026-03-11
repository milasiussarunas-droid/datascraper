"""
Text extraction layer for the truck document collection tool.

Reusable utilities to extract plain text from PDFs and HTML; script to run
extraction over the document index and store results under
data/extracted_candidates/<brand>/raw_text/. Updates index with extraction
status. Modular for reuse by later stages.
"""

from __future__ import annotations

import argparse
import gzip
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import BinaryIO

# Gzip magic bytes (RFC 1952); used to detect compressed PDFs saved on disk
_GZIP_MAGIC = b"\x1f\x8b"

from scripts.gather.config import DATA_ROOT, get_brand_by_slug, list_brands
from scripts.gather.discover_docs import load_existing_index, save_index
from scripts.gather.models import (
    DOWNLOAD_STATUS_DOWNLOADED,
    EXTRACTION_STATUS_EXTRACTED,
    EXTRACTION_STATUS_FAILED,
    EXTRACTION_STATUS_SKIPPED,
    normalize_index_entry,
)
from scripts.gather.utils import ensure_dir

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
import logging

LOG = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Extraction result (reusable)
# ---------------------------------------------------------------------------
EXTRACTED_ROOT = "extracted_candidates"
RAW_TEXT_DIR = "raw_text"


@dataclass
class ExtractionResult:
    """Result of text extraction: text and optional error."""

    text: str
    error: str | None = None
    page_count: int | None = None  # PDF only

    @property
    def success(self) -> bool:
        return self.error is None and (self.text.strip() != "" or self.page_count == 0)


# ---------------------------------------------------------------------------
# PDF input normalization (gzip fallback for already-saved compressed files)
# ---------------------------------------------------------------------------
def _pdf_bytes_from_source(source: Path | bytes | BinaryIO) -> bytes:
    """
    Read PDF bytes from path, bytes, or stream. If content starts with gzip
    magic bytes, decompress once and return. Enables reading files that were
    saved before the downloader decompressed them.
    """
    if isinstance(source, (bytes, bytearray)):
        data = bytes(source)
    elif hasattr(source, "read"):
        data = source.read()
        if not isinstance(data, bytes):
            data = data.encode("latin-1") if data else b""
    else:
        data = Path(source).read_bytes()
    if len(data) >= 2 and data[:2] == _GZIP_MAGIC:
        try:
            data = gzip.decompress(data)
        except OSError as e:
            LOG.debug("gzip decompress failed on PDF input: %s", e)
    return data


# ---------------------------------------------------------------------------
# PDF extraction (requires pypdf)
# ---------------------------------------------------------------------------
def extract_text_from_pdf(source: Path | bytes | BinaryIO) -> ExtractionResult:
    """
    Extract plain text from a PDF file. Reusable by other modules.

    Handles: normal PDFs, gzip-wrapped PDFs (decompressed before parsing),
    empty/scanned PDFs (returns empty text + no error), encrypted/corrupt (error). Uses pypdf.
    """
    try:
        from io import BytesIO
        from pypdf import PdfReader
    except ImportError:
        return ExtractionResult(
            text="",
            error="pypdf not installed; pip install pypdf",
        )

    reader = None
    try:
        data = _pdf_bytes_from_source(source)
        reader = PdfReader(BytesIO(data))
    except Exception as e:
        msg = str(e).strip()[:300]
        if "encrypted" in msg.lower() or "password" in msg.lower():
            return ExtractionResult(text="", error=f"encrypted:{msg}")
        if "invalid" in msg.lower() or "corrupt" in msg.lower():
            return ExtractionResult(text="", error=f"corrupt:{msg}")
        return ExtractionResult(text="", error=f"read_error:{msg}")

    if reader is None:
        return ExtractionResult(text="", error="no_reader")

    try:
        pages = reader.pages
        page_count = len(pages)
    except Exception as e:
        return ExtractionResult(text="", error=f"pages_error:{str(e)[:200]}")

    chunks: list[str] = []
    for i, page in enumerate(pages):
        try:
            t = page.extract_text()
            if t:
                chunks.append(t)
        except Exception as e:
            chunks.append(f"\n[Page {i + 1} extraction error: {str(e)[:100]}]\n")

    text = "\n\n".join(chunks) if chunks else ""
    text = _cleanup_text(text)

    # Empty after cleanup often means scanned/image-only PDF
    if not text.strip() and page_count > 0:
        return ExtractionResult(
            text="",
            error="no_text_likely_scanned",
            page_count=page_count,
        )

    return ExtractionResult(text=text, page_count=page_count)


# ---------------------------------------------------------------------------
# HTML extraction and cleanup (stdlib only)
# ---------------------------------------------------------------------------
class _HtmlTextExtractor(HTMLParser):
    """Extract visible text, skipping script/style."""

    def __init__(self) -> None:
        super().__init__()
        self.text: list[str] = []
        self._skip = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() in ("script", "style", "noscript"):
            self._skip = True

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in ("script", "style", "noscript"):
            self._skip = False

    def handle_data(self, data: str) -> None:
        if not self._skip and data:
            self.text.append(data)


def extract_text_from_html(source: Path | bytes) -> ExtractionResult:
    """
    Extract plain text from HTML. Strips tags, skips script/style, cleans up.
    Reusable by other modules.
    """
    if isinstance(source, (bytes, bytearray)):
        raw = source
    else:
        try:
            raw = source.read_bytes()
        except OSError as e:
            return ExtractionResult(text="", error=f"read_error:{e}")

    try:
        s = raw.decode("utf-8", errors="replace")
    except Exception:
        s = raw.decode("latin-1", errors="replace")

    parser = _HtmlTextExtractor()
    try:
        parser.feed(s)
    except Exception as e:
        return ExtractionResult(text="", error=f"parse_error:{str(e)[:200]}")

    text = " ".join(parser.text)
    text = _cleanup_text(text)
    return ExtractionResult(text=text)


def _cleanup_text(text: str) -> str:
    """Normalize whitespace and trim. Reusable."""
    if not text:
        return ""
    text = re.sub(r"\r\n?", "\n", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    lines = [ln.strip() for ln in text.splitlines()]
    text = "\n".join(ln for ln in lines if ln)
    return text.strip()


# ---------------------------------------------------------------------------
# Resolve output path and run extraction for one index entry
# ---------------------------------------------------------------------------
def _extracted_text_path(data_root: Path, brand_slug: str, local_file_path: str) -> Path:
    """Path under data/extracted_candidates/<brand>/raw_text/ with same base name, .txt."""
    base_dir = data_root / EXTRACTED_ROOT / brand_slug / RAW_TEXT_DIR
    # Keep same base name as source doc (e.g. manual_abc123.pdf -> manual_abc123.txt)
    stem = Path(local_file_path).stem
    return base_dir / f"{stem}.txt"


def extract_entry(
    entry: dict,
    brand_slug: str,
    data_root: Path,
    force: bool,
) -> bool:
    """
    Extract text for one index entry. Reads from entry["local_file_path"],
    writes to extracted_candidates/<brand>/raw_text/<stem>.txt, updates entry.
    Returns True if extraction succeeded (or skipped because already done).
    """
    local_rel = entry.get("local_file_path")
    if not local_rel:
        entry["extraction_status"] = EXTRACTION_STATUS_SKIPPED
        entry["extraction_error"] = "no_local_file_path"
        return False

    src_path = data_root / local_rel
    if not src_path.exists():
        entry["extraction_status"] = EXTRACTION_STATUS_FAILED
        entry["extraction_error"] = "file_not_found"
        return False

    out_path = _extracted_text_path(data_root, brand_slug, local_rel)
    if not force and entry.get("extraction_status") == EXTRACTION_STATUS_EXTRACTED and entry.get("extracted_text_path"):
        check_path = data_root / entry["extracted_text_path"]
        if check_path.exists():
            return True

    ct = (entry.get("content_type") or entry.get("content_type_guess") or "").lower()
    is_pdf = "pdf" in ct or str(src_path).lower().endswith(".pdf")

    if is_pdf:
        result = extract_text_from_pdf(src_path)
    else:
        result = extract_text_from_html(src_path)

    if result.error and not result.text:
        entry["extraction_status"] = EXTRACTION_STATUS_FAILED
        entry["extraction_error"] = result.error
        if "extracted_text_path" in entry:
            del entry["extracted_text_path"]
        return False

    ensure_dir(out_path.parent)
    out_path.write_text(result.text, encoding="utf-8")

    rel_out = out_path.relative_to(data_root)
    entry["extracted_text_path"] = str(rel_out).replace("\\", "/")
    entry["extraction_status"] = EXTRACTION_STATUS_EXTRACTED
    entry["extracted_at"] = datetime.now(timezone.utc).isoformat()
    if "extraction_error" in entry:
        del entry["extraction_error"]
    if result.page_count is not None:
        entry["extraction_page_count"] = result.page_count
    return True


def extract_brand(
    brand_slug: str,
    data_root: Path,
    force: bool,
    dry_run: bool,
) -> tuple[int, int, int]:
    """
    Load index, extract text for each downloaded entry, save index.
    Returns (extracted_count, skipped_count, failed_count).
    """
    entries = load_existing_index(data_root, brand_slug)
    entries = [normalize_index_entry(e) for e in entries]
    if not entries:
        return 0, 0, 0

    extracted = 0
    skipped = 0
    failed = 0

    for entry in entries:
        if entry.get("download_status") != DOWNLOAD_STATUS_DOWNLOADED:
            skipped += 1
            continue

        if dry_run:
            local_rel = entry.get("local_file_path")
            if local_rel and (data_root / local_rel).exists():
                LOG.info("  [dry-run] Would extract: %s", local_rel[:60])
                extracted += 1
            continue

        if extract_entry(entry, brand_slug, data_root, force):
            extracted += 1
        else:
            if entry.get("extraction_status") == "skipped":
                skipped += 1
            else:
                failed += 1

    if not dry_run and entries:
        save_index(data_root, brand_slug, entries)
    return extracted, skipped, failed


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Extract plain text from downloaded PDFs and HTML into extracted_candidates/<brand>/raw_text/.",
    )
    p.add_argument(
        "--brand",
        type=str,
        metavar="SLUG",
        help="Extract for a single brand.",
    )
    p.add_argument(
        "--all-brands",
        action="store_true",
        help="Extract for all brands that have an index.",
    )
    p.add_argument(
        "--force",
        action="store_true",
        help="Re-extract even if extracted text already exists.",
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
        help="Log what would be extracted; do not write files or index.",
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

    for slug in brands:
        index_path = data_root / "doc_index" / f"{slug}_discovered.json"
        if not index_path.exists():
            LOG.info("No index for %s, skipping", slug)
            continue
        LOG.info("Extract text for brand: %s", slug)
        n_ext, n_skip, n_fail = extract_brand(slug, data_root, args.force, args.dry_run)
        LOG.info("Brand %s: %d extracted, %d skipped, %d failed", slug, n_ext, n_skip, n_fail)


if __name__ == "__main__":
    main()
