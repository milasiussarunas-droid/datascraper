"""
Document classifier for the multi-brand truck document collection tool.

Classifies downloaded documents into categories using deterministic heuristics
on title, URL, filename, and (for HTML) quick text samples. Updates the
document index with doc_type and classification_reason. Explainable and
brand-agnostic.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

from scripts.gather.config import DATA_ROOT, get_brand_by_slug, list_brands
from scripts.gather.discover_docs import load_existing_index, save_index
from scripts.gather.models import normalize_index_entry
from scripts.gather.utils import ensure_dir

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
import logging

LOG = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Categories (order: more specific first)
# ---------------------------------------------------------------------------
DOC_TYPE_DIAGNOSTIC_SOFTWARE = "diagnostic_software"
DOC_TYPE_DTC_FAULT_CODES = "dtc_fault_codes"
DOC_TYPE_RECALL = "recall"
DOC_TYPE_SERVICE_BULLETIN = "service_bulletin"
DOC_TYPE_ELECTRICAL_ECU_MANUAL = "electrical_ecu_manual"
DOC_TYPE_WIRING_DIAGRAM = "wiring_diagram"
DOC_TYPE_BODY_BUILDER_MANUAL = "body_builder_manual"
DOC_TYPE_WIRING = "wiring"
DOC_TYPE_BODY_BUILDER = "body_builder"
DOC_TYPE_MANUAL = "manual"
DOC_TYPE_UNKNOWN = "unknown"

DOC_TYPES = (
    DOC_TYPE_DIAGNOSTIC_SOFTWARE,
    DOC_TYPE_DTC_FAULT_CODES,
    DOC_TYPE_RECALL,
    DOC_TYPE_SERVICE_BULLETIN,
    DOC_TYPE_ELECTRICAL_ECU_MANUAL,
    DOC_TYPE_WIRING_DIAGRAM,
    DOC_TYPE_BODY_BUILDER_MANUAL,
    DOC_TYPE_WIRING,
    DOC_TYPE_BODY_BUILDER,
    DOC_TYPE_MANUAL,
    DOC_TYPE_UNKNOWN,
)

# ---------------------------------------------------------------------------
# Heuristics: (doc_type, list of substring/regex triggers)
# Order matters: first match wins. Prefer specific over generic.
# ---------------------------------------------------------------------------
HEURISTICS: list[tuple[str, tuple[str, ...]]] = [
    (
        DOC_TYPE_DIAGNOSTIC_SOFTWARE,
        (
            "diagnostic software",
            "diagnostic tool",
            "diagnostics software",
            "tech tool",
            "service tool",
            "multiplex",
            "insite",
            "jpro",
            "diagnostic application",
            "diagnostic guide",
        ),
    ),
    (
        DOC_TYPE_DTC_FAULT_CODES,
        (
            "dtc",
            "fault code",
            "fault codes",
            "trouble code",
            "diagnostic code",
            "fmi",
            "spn",
            "obd",
            "flash code",
            "fault code list",
            "code list",
            "trouble codes",
            "diagnostic codes",
        ),
    ),
    # NHTSA/ODI recall PDFs (URL or path contains odi/rcl/nhtsa)
    (
        DOC_TYPE_RECALL,
        (
            "nhtsa",
            "odi",
            "rcl",
            "rcrit",
        ),
    ),
    (
        DOC_TYPE_SERVICE_BULLETIN,
        (
            "service bulletin",
            "service bulletins",
            "sb-",
            "tsb",
            "technical bulletin",
            "technical service bulletin",
            "campaign",
            "bulletins",
        ),
    ),
    # Electrical/ECU-focused manuals (diagnostic weight boost)
    (
        DOC_TYPE_ELECTRICAL_ECU_MANUAL,
        (
            "section-3-electrical",
            "section-3-electronic",
            "electronic control unit",
            "electrical-electronic-control",
            "vecu",
            "section 3",
            "electrical/electronic",
        ),
    ),
    (
        DOC_TYPE_WIRING_DIAGRAM,
        (
            "wiring diagram",
            "wiring-diagram",
            "wiring diagrams",
            "schematic",
            "schematics",
            "wire diagram",
        ),
    ),
    (
        DOC_TYPE_BODY_BUILDER_MANUAL,
        (
            "body builder manual",
            "body-builder-manual",
            "body builder book",
            "body-builder-manuals",
        ),
    ),
    (
        DOC_TYPE_WIRING,
        (
            "wiring",
            "electrical diagram",
            "connector",
            "pinout",
            "harness",
            "electrical",
        ),
    ),
    (
        DOC_TYPE_BODY_BUILDER,
        (
            "bodybuilder",
            "bbb",
            "upfitter",
            "upfitter guide",
            "chassis manual",
        ),
    ),
    (
        DOC_TYPE_MANUAL,
        (
            "service manual",
            "workshop manual",
            "repair manual",
            "owner manual",
            "operator manual",
            "maintenance manual",
            "owner's manual",
            "operators manual",
            "workshop",
            "manual",
        ),
    ),
]


def _normalize(text: str | None) -> str:
    """Lowercase and collapse whitespace for matching."""
    if not text:
        return ""
    return " ".join(str(text).lower().split())


def _extract_filename(local_file_path: str | None) -> str:
    """Get filename (and path) for heuristic input."""
    if not local_file_path:
        return ""
    return local_file_path.replace("\\", "/").split("/")[-1] or ""


def _text_sample_from_html(html_bytes: bytes, max_chars: int = 2000) -> str:
    """Extract plain text from HTML (no tags) for heuristic matching."""
    class _TextExtractor(HTMLParser):
        def __init__(self) -> None:
            super().__init__()
            self.text: list[str] = []

        def handle_data(self, data: str) -> None:
            self.text.append(data)

    try:
        text = html_bytes.decode("utf-8", errors="replace")
    except Exception:
        text = html_bytes.decode("latin-1", errors="replace")
    parser = _TextExtractor()
    try:
        parser.feed(text)
    except Exception:
        return ""
    combined = " ".join(parser.text)
    return _normalize(combined)[:max_chars]


def _classify_one(
    entry: dict,
    search_text: str,
) -> tuple[str, str]:
    """
    Run deterministic heuristics on combined search text.
    Returns (doc_type, classification_reason).
    """
    normalized = _normalize(search_text)
    if not normalized:
        return DOC_TYPE_UNKNOWN, "no_text"

    for doc_type, triggers in HEURISTICS:
        for trigger in triggers:
            if trigger in normalized:
                return doc_type, f"heuristic:{trigger!r}"

    return DOC_TYPE_UNKNOWN, "no_match"


def _build_search_text(
    entry: dict,
    data_root: Path,
    include_content_sample: bool,
) -> str:
    """Build a single string from title, URL, filename, and optional file content sample."""
    parts: list[str] = []

    title = entry.get("title")
    if title:
        parts.append(str(title))

    for key in ("discovered_url", "source_url"):
        url = entry.get(key)
        if url:
            parts.append(url)

    local_path = entry.get("local_file_path")
    if local_path:
        filename = _extract_filename(local_path)
        if filename:
            parts.append(filename)
        # Also add path segments (e.g. .../wiring/xyz.pdf)
        path_no_ext = local_path.replace("\\", "/").rsplit(".", 1)[0]
        segments = path_no_ext.replace("-", " ").replace("_", " ")
        parts.append(segments)

    if include_content_sample and local_path:
        full_path = data_root / local_path
        if full_path.exists():
            try:
                raw = full_path.read_bytes()
            except OSError:
                raw = b""
            ct = (entry.get("content_type") or entry.get("content_type_guess") or "").lower()
            if "html" in ct:
                sample = _text_sample_from_html(raw)
                if sample:
                    parts.append(sample)

    return " ".join(parts)


def classify_entry(
    entry: dict,
    data_root: Path,
    include_content_sample: bool = True,
) -> tuple[str, str]:
    """
    Classify one index entry. Updates entry with doc_type and classification_reason.
    Returns (doc_type, classification_reason).
    """
    search_text = _build_search_text(entry, data_root, include_content_sample)
    doc_type, reason = _classify_one(entry, search_text)
    entry["doc_type"] = doc_type
    entry["classification_reason"] = reason
    entry["classified_at"] = datetime.now(timezone.utc).isoformat()
    return doc_type, reason


def classify_brand(
    brand_slug: str,
    data_root: Path,
    include_content_sample: bool,
    dry_run: bool,
) -> dict[str, int]:
    """
    Load index for brand, classify each entry, save index.
    Returns count per doc_type.
    """
    entries = load_existing_index(data_root, brand_slug)
    entries = [normalize_index_entry(e) for e in entries]
    if not entries:
        return {}

    counts: dict[str, int] = {}
    for entry in entries:
        doc_type, reason = classify_entry(entry, data_root, include_content_sample)
        counts[doc_type] = counts.get(doc_type, 0) + 1
        if dry_run:
            url = (entry.get("discovered_url") or entry.get("source_url") or "")[:60]
            LOG.info("  %s -> %s (%s)", url, doc_type, reason)

    if not dry_run and entries:
        save_index(data_root, brand_slug, entries)
    return counts


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Classify truck documents by title, URL, filename, and optional content sample.",
    )
    p.add_argument(
        "--brand",
        type=str,
        metavar="SLUG",
        help="Classify for a single brand.",
    )
    p.add_argument(
        "--all-brands",
        action="store_true",
        help="Classify for all brands that have an index.",
    )
    p.add_argument(
        "--no-content-sample",
        action="store_true",
        help="Do not use HTML body text for classification (title/URL/filename only).",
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
        help="Log classifications but do not write index.",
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
        LOG.info("Classify docs for brand: %s", slug)
        counts = classify_brand(
            slug,
            data_root,
            include_content_sample=not args.no_content_sample,
            dry_run=args.dry_run,
        )
        if counts:
            summary = ", ".join(f"{k}: {v}" for k, v in sorted(counts.items()))
            LOG.info("Brand %s: %s", slug, summary)


if __name__ == "__main__":
    main()
