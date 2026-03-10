"""
Review queue generator for the truck document collection tool.

Takes extracted candidate rows and splits them into likely_valid, needs_review,
and likely_junk using simple explainable rules (code plausibility, module,
title, confidence, source doc type). Outputs JSON under data/review_queue/<brand>/.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from scripts.gather.config import DATA_ROOT, get_brand_by_slug, list_brands
from scripts.gather.discover_docs import load_existing_index
from scripts.gather.utils import ensure_dir

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
import logging

LOG = logging.getLogger(__name__)

EXTRACTED_ROOT = "extracted_candidates"
CANDIDATES_DIR = "candidates"
REVIEW_QUEUE_ROOT = "review_queue"
QUEUE_FILENAME = "queue.json"

# Buckets (easy to tune: add new bucket or rename)
BUCKET_LIKELY_VALID = "likely_valid"
BUCKET_NEEDS_REVIEW = "needs_review"
BUCKET_LIKELY_JUNK = "likely_junk"

# Document types that strongly support diagnostic relevance (from classifier)
TRUSTED_DOC_TYPES = frozenset({"dtc_fault_codes", "diagnostic_software", "service_bulletin"})
WEAK_DOC_TYPES = frozenset({"manual", "wiring", "body_builder"})

# Code patterns we treat as high-plausibility (from extract_candidates)
CODE_PATTERNS_HIGH = frozenset({"spn_fmi", "mid_pid_fmi", "obd"})
CODE_PATTERNS_MEDIUM = frozenset({"spn_only", "dtc_labeled"})
CODE_PATTERNS_LOW = frozenset({"procedure", "subsystem_hint"})

# Warnings that weaken plausibility
WARNINGS_JUNK = frozenset({"subsystem_hint_only", "procedure_heuristic"})


def _normalize_source(s: str | None) -> str:
    """Normalize path/URL for matching index."""
    if not s:
        return ""
    return s.replace("\\", "/").strip()


def _build_doc_type_map(entries: list[dict]) -> dict[str, str]:
    """Map source_document (path or URL) -> doc_type from index."""
    out: dict[str, str] = {}
    for e in entries:
        doc_type = e.get("doc_type") or "unknown"
        for key in ("local_file_path", "discovered_url", "source_url", "extracted_text_path"):
            val = e.get(key)
            if val:
                out[_normalize_source(val)] = doc_type
        # Also map stem of path so candidates using local_file_path match
        local = e.get("local_file_path")
        if local:
            stem = Path(local).stem
            if stem and stem not in out:
                out[stem] = doc_type
    return out


def _get_doc_type(candidate: dict, doc_type_by_source: dict[str, str]) -> str:
    """Resolve doc_type for this candidate from index."""
    src = _normalize_source(candidate.get("source_document"))
    if src in doc_type_by_source:
        return doc_type_by_source[src]
    # Try by stem (e.g. source_document is full path, index has same stem)
    stem = Path(src).stem if src else ""
    return doc_type_by_source.get(stem, "unknown")


def _has_code_plausible(candidate: dict) -> bool:
    """True if candidate has a plausible diagnostic code (not just procedure/hint)."""
    raw = candidate.get("raw_code")
    pattern = candidate.get("pattern") or ""
    if pattern in CODE_PATTERNS_LOW:
        return False
    if raw and (pattern in CODE_PATTERNS_HIGH or pattern in CODE_PATTERNS_MEDIUM):
        return True
    if raw and isinstance(raw, str) and raw.strip():
        return True  # Other labeled code
    return False


def _has_module_plausible(candidate: dict) -> bool:
    """True if candidate has a non-empty, short module_guess (not random long text)."""
    mod = candidate.get("module_guess")
    if not mod or not isinstance(mod, str):
        return False
    mod = mod.strip()
    return 0 < len(mod) <= 30


def _has_title(candidate: dict) -> bool:
    """True if candidate has a non-empty title_guess."""
    t = candidate.get("title_guess")
    return bool(t and isinstance(t, str) and t.strip())


def _confidence_level(candidate: dict) -> str:
    """Return confidence: high, medium, or low."""
    return (candidate.get("confidence") or "low").lower()


def _has_junk_warnings(candidate: dict) -> bool:
    """True if extraction_warnings indicate low-value (hint/procedure only)."""
    warnings = candidate.get("extraction_warnings") or []
    return bool(WARNINGS_JUNK & set(warnings))


def _assign_bucket(candidate: dict, doc_type: str) -> tuple[str, list[str]]:
    """
    Assign candidate to one of likely_valid, needs_review, likely_junk.
    Returns (bucket, list of reason strings). Rules are applied in order;
    first matching bucket wins. Easy to tune by reordering or adding rules.
    """
    reasons: list[str] = []
    conf = _confidence_level(candidate)
    has_code = _has_code_plausible(candidate)
    has_module = _has_module_plausible(candidate)
    has_title = _has_title(candidate)
    junk_warnings = _has_junk_warnings(candidate)
    pattern = candidate.get("pattern") or ""

    # --- likely_junk: clear low-value ---
    if junk_warnings and not has_code:
        reasons.append("junk_warnings_no_code")
        return BUCKET_LIKELY_JUNK, reasons
    if conf == "low" and not has_code and not has_title:
        reasons.append("low_confidence_no_code_no_title")
        return BUCKET_LIKELY_JUNK, reasons
    if pattern in CODE_PATTERNS_LOW and not has_title:
        reasons.append("procedure_or_hint_no_title")
        return BUCKET_LIKELY_JUNK, reasons

    # --- likely_valid: strong code + context or trusted doc ---
    if conf == "high" and has_code and (has_title or has_module or doc_type in TRUSTED_DOC_TYPES):
        reasons.append("high_confidence_code_plus_context_or_trusted_doc")
        return BUCKET_LIKELY_VALID, reasons
    if conf == "high" and pattern in CODE_PATTERNS_HIGH and not junk_warnings:
        reasons.append("high_confidence_code_pattern_no_junk_warnings")
        return BUCKET_LIKELY_VALID, reasons
    if has_code and has_title and doc_type in TRUSTED_DOC_TYPES:
        reasons.append("code_and_title_from_trusted_doc")
        return BUCKET_LIKELY_VALID, reasons

    # --- needs_review: everything else ---
    if has_code:
        reasons.append("has_code_needs_review")
    elif has_title or has_module:
        reasons.append("has_context_needs_review")
    else:
        reasons.append("default_needs_review")
    return BUCKET_NEEDS_REVIEW, reasons


def run_review_rules(
    candidates: list[dict],
    doc_type_by_source: dict[str, str],
) -> tuple[list[dict], list[dict], list[dict]]:
    """
    Split candidates into three buckets. Each candidate gets review_bucket and
    review_reasons added (in place). Returns (likely_valid, needs_review, likely_junk).
    Reusable and easy to tune.
    """
    likely_valid: list[dict] = []
    needs_review: list[dict] = []
    likely_junk: list[dict] = []

    for c in candidates:
        doc_type = _get_doc_type(c, doc_type_by_source)
        bucket, reasons = _assign_bucket(c, doc_type)
        c["review_bucket"] = bucket
        c["review_reasons"] = reasons
        c["source_doc_type"] = doc_type
        if bucket == BUCKET_LIKELY_VALID:
            likely_valid.append(c)
        elif bucket == BUCKET_NEEDS_REVIEW:
            needs_review.append(c)
        else:
            likely_junk.append(c)

    return likely_valid, needs_review, likely_junk


def load_candidates_for_brand(data_root: Path, brand_slug: str) -> list[dict]:
    """Load all candidate JSON files from extracted_candidates/<brand>/candidates/."""
    cand_dir = data_root / EXTRACTED_ROOT / brand_slug / CANDIDATES_DIR
    if not cand_dir.exists():
        return []
    all_candidates: list[dict] = []
    for path in sorted(cand_dir.glob("*_candidates.json")):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (json.JSONDecodeError, OSError) as e:
            LOG.warning("Skip %s: %s", path.name, e)
            continue
        if isinstance(data, list):
            all_candidates.extend(data)
        else:
            all_candidates.append(data)
    return all_candidates


def generate_queue_for_brand(
    brand_slug: str,
    data_root: Path,
    dry_run: bool,
) -> tuple[int, int, int]:
    """
    Load candidates and index, run review rules, write queue JSON.
    Returns (likely_valid_count, needs_review_count, likely_junk_count).
    """
    candidates = load_candidates_for_brand(data_root, brand_slug)
    if not candidates:
        return 0, 0, 0

    entries = load_existing_index(data_root, brand_slug)
    doc_type_by_source = _build_doc_type_map(entries)

    likely_valid, needs_review, likely_junk = run_review_rules(candidates, doc_type_by_source)

    if dry_run:
        LOG.info("  [dry-run] likely_valid=%d needs_review=%d likely_junk=%d",
                 len(likely_valid), len(needs_review), len(likely_junk))
        return len(likely_valid), len(needs_review), len(likely_junk)

    out_dir = data_root / REVIEW_QUEUE_ROOT / brand_slug
    ensure_dir(out_dir)
    out_path = out_dir / QUEUE_FILENAME
    payload = {
        "brand": brand_slug,
        "likely_valid": likely_valid,
        "needs_review": needs_review,
        "likely_junk": likely_junk,
        "counts": {
            "likely_valid": len(likely_valid),
            "needs_review": len(needs_review),
            "likely_junk": len(likely_junk),
        },
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)
    LOG.debug("Wrote %s", out_path)
    return len(likely_valid), len(needs_review), len(likely_junk)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Split candidate rows into likely_valid, needs_review, likely_junk; write review queue JSON.",
    )
    p.add_argument(
        "--brand",
        type=str,
        metavar="SLUG",
        help="Generate queue for a single brand.",
    )
    p.add_argument(
        "--all-brands",
        action="store_true",
        help="Generate queue for all brands that have candidates.",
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
        help="Log only; do not write queue JSON.",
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

    totals = {BUCKET_LIKELY_VALID: 0, BUCKET_NEEDS_REVIEW: 0, BUCKET_LIKELY_JUNK: 0}
    for slug in brands:
        cand_dir = data_root / EXTRACTED_ROOT / slug / CANDIDATES_DIR
        if not cand_dir.exists():
            LOG.info("No candidates for %s, skipping", slug)
            continue
        LOG.info("Review queue for brand: %s", slug)
        a, b, c = generate_queue_for_brand(slug, data_root, args.dry_run)
        totals[BUCKET_LIKELY_VALID] += a
        totals[BUCKET_NEEDS_REVIEW] += b
        totals[BUCKET_LIKELY_JUNK] += c
        LOG.info("Brand %s: likely_valid=%d needs_review=%d likely_junk=%d", slug, a, b, c)

    LOG.info("Total: likely_valid=%d needs_review=%d likely_junk=%d",
             totals[BUCKET_LIKELY_VALID], totals[BUCKET_NEEDS_REVIEW], totals[BUCKET_LIKELY_JUNK])


if __name__ == "__main__":
    main()
