"""
Import-pack assembler for the truck document collection tool.

Takes reviewed candidate rows (likely_valid from the review queue), maps them
to a stable canonical import shape for the truck diagnostic KB importer, and
writes reviewable JSON packs under data/import_packs/<brand>/. No direct
Supabase insert; deterministic and auditable.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from scripts.gather.brand_heuristics import get_diagnostic_doc_weight
from scripts.gather.config import DATA_ROOT, get_brand_by_slug, list_brands
from scripts.gather.discover_docs import load_existing_index, save_index
from scripts.gather.models import (
    IMPORT_PACK_STATUS_INCLUDED,
    IMPORT_PACK_STATUS_NOT_INCLUDED,
    IMPORT_PACK_STATUS_PENDING,
    REVIEW_QUEUE_STATUS_CONTRIBUTED,
    normalize_index_entry,
)
from scripts.gather.utils import ensure_dir

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
import logging

LOG = logging.getLogger(__name__)

REVIEW_QUEUE_ROOT = "review_queue"
QUEUE_FILENAME = "queue.json"
IMPORT_PACKS_ROOT = "import_packs"
PACK_FILENAME = "pack.json"

# Canonical import record field order (stable, auditable)
def _relative_path(path: Path, base: Path) -> str:
    """Path relative to base, or path.name if not under base."""
    try:
        return str(path.relative_to(base))
    except ValueError:
        return path.name


def _normalize_source(s: str | None) -> str:
    """Normalize path/URL for matching."""
    if not s:
        return ""
    return s.replace("\\", "/").strip()


IMPORT_RECORD_FIELDS = (
    "brand",
    "module_code",
    "canonical_fault_code",
    "raw_code",
    "display_code",
    "spn",
    "fmi",
    "title",
    "description",
    "subsystem",
    "severity",
    "driveability",
    "driver_checks",
    "shop_checks",
    "source_document_title",
    "brand_override_notes",
    "procedure_codes",
    # Provenance (for audit; importer may ignore)
    "_provenance",
)


def _canonical_fault_code(c: dict) -> str:
    """Stable unique key for dedupe and sorting. Deterministic."""
    raw = c.get("raw_code")
    pattern = c.get("pattern") or ""
    spn = c.get("spn")
    fmi = c.get("fmi")
    mid = c.get("mid")
    pid = c.get("pid")
    brand = (c.get("brand") or "").lower()

    if pattern == "spn_fmi" and spn is not None and fmi is not None:
        return f"{brand}:SPN{spn}-FMI{fmi}"
    if pattern == "table_spn_fmi" and spn is not None and fmi is not None:
        return f"{brand}:SPN{spn}-FMI{fmi}"
    if pattern == "spn_only" and spn is not None:
        return f"{brand}:SPN{spn}"
    if pattern == "pid_fmi" and c.get("pid") is not None and c.get("fmi") is not None:
        return f"{brand}:PID{c.get('pid')}-FMI{c.get('fmi')}"
    if pattern in ("mid_pid_fmi", "mid_pid_fmi_table_row") and mid is not None and pid is not None:
        f = f"FMI{c.get('fmi')}" if c.get("fmi") else "FMI?"
        return f"{brand}:MID{mid}-PID{pid}-{f}"
    if pattern in ("obd", "obd_table_row") and raw:
        return f"{brand}:{raw.upper()}"
    if raw is not None and str(raw).strip():
        return f"{brand}:{str(raw).strip()}"
    # Fallback: use snippet hash placeholder so we don't drop rows
    snip = (c.get("page_or_context_snippet") or "")[:80]
    return f"{brand}:no_code:{hash(snip) % 10**8}"


def _display_code(c: dict) -> str:
    """Human-readable fault code for display."""
    raw = c.get("raw_code")
    pattern = c.get("pattern") or ""
    spn = c.get("spn")
    fmi = c.get("fmi")
    mid = c.get("mid")
    pid = c.get("pid")

    if pattern == "spn_fmi" and spn is not None and fmi is not None:
        return f"SPN {spn} FMI {fmi}"
    if pattern == "table_spn_fmi" and spn is not None and fmi is not None:
        return f"SPN {spn} FMI {fmi}"
    if pattern == "spn_only" and spn is not None:
        return f"SPN {spn}"
    if pattern == "pid_fmi" and c.get("pid") is not None and c.get("fmi") is not None:
        return f"PID {c.get('pid')} FMI {c.get('fmi')}"
    if pattern in ("mid_pid_fmi", "mid_pid_fmi_table_row"):
        parts = [f"MID {mid}", f"PID {pid}"]
        if c.get("fmi"):
            parts.append(f"FMI {c.get('fmi')}")
        return " ".join(parts)
    if raw:
        return str(raw).strip()
    return ""


def _provenance(c: dict) -> dict:
    """Provenance blob for audit; preserved in pack."""
    return {
        "source_document": c.get("source_document"),
        "pattern": c.get("pattern"),
        "review_bucket": c.get("review_bucket"),
        "review_reasons": c.get("review_reasons") or [],
        "source_doc_type": c.get("source_doc_type"),
    }


def candidate_to_import_record(c: dict) -> dict:
    """
    Map one reviewed candidate to the canonical import shape. Deterministic.
    All fields present; null/empty where not available.
    """
    canonical = _canonical_fault_code(c)
    display = _display_code(c)
    raw = c.get("raw_code")
    title = c.get("title_guess")
    desc = c.get("page_or_context_snippet") or ""
    if desc and len(desc) > 2000:
        desc = desc[:2000] + "…"
    subsystem = c.get("subsystem_guess")
    module = c.get("module_guess")
    source_doc = c.get("source_document") or ""

    # brand_override_notes: audit trail (warnings, review reasons)
    notes_parts = []
    for w in (c.get("extraction_warnings") or []):
        notes_parts.append(f"warning:{w}")
    for r in (c.get("review_reasons") or []):
        notes_parts.append(f"review:{r}")
    brand_override_notes = " | ".join(notes_parts) if notes_parts else None

    record = {
        "brand": c.get("brand") or "",
        "module_code": module.strip() if module else None,
        "canonical_fault_code": canonical,
        "raw_code": str(raw).strip() if raw is not None else None,
        "display_code": display or None,
        "spn": str(c["spn"]) if c.get("spn") is not None else None,
        "fmi": str(c["fmi"]) if c.get("fmi") is not None else None,
        "title": title.strip() if title else None,
        "description": desc.strip() if desc else None,
        "subsystem": subsystem.strip() if subsystem else None,
        "severity": None,
        "driveability": None,
        "driver_checks": None,
        "shop_checks": None,
        "source_document_title": source_doc or None,
        "brand_override_notes": brand_override_notes,
        "procedure_codes": None,
        "_provenance": _provenance(c),
    }
    return record


def dedupe_records(records: list[dict]) -> list[dict]:
    """Keep first occurrence per canonical_fault_code. Deterministic after sort."""
    seen: set[str] = set()
    out = []
    for r in records:
        key = r.get("canonical_fault_code") or ""
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    return out


def build_pack_for_brand(
    brand_slug: str,
    data_root: Path,
    include_needs_review: bool,
    dry_run: bool,
) -> int:
    """
    Load review queue for brand, take likely_valid (and optionally needs_review),
    map to import records, dedupe, sort, write pack. Returns record count.
    """
    queue_path = data_root / REVIEW_QUEUE_ROOT / brand_slug / QUEUE_FILENAME
    if not queue_path.exists():
        LOG.warning("No review queue for %s at %s", brand_slug, queue_path)
        return 0

    with open(queue_path, encoding="utf-8") as f:
        payload = json.load(f)

    approved: list[dict] = list(payload.get("likely_valid") or [])
    if include_needs_review:
        approved.extend(payload.get("needs_review") or [])

    if not approved:
        LOG.info("No approved candidates for %s", brand_slug)
        return 0

    records = [candidate_to_import_record(c) for c in approved]
    records = dedupe_records(records)
    # Build doc -> diagnostic weight from index so high-value diagnostic docs rank first
    entries = load_existing_index(data_root, brand_slug)
    doc_weight: dict[str, int] = {}
    for e in entries:
        w = get_diagnostic_doc_weight(brand_slug, e)
        for key in ("local_file_path", "discovered_url", "source_url", "extracted_text_path"):
            v = e.get(key)
            if v and isinstance(v, str):
                n = _normalize_source(v)
                if n and (n not in doc_weight or w > doc_weight[n]):
                    doc_weight[n] = w
                stem = Path(n).stem if n else ""
                if stem and (stem not in doc_weight or w > doc_weight[stem]):
                    doc_weight[stem] = w
    def _sort_key(r: dict) -> tuple:
        src = _normalize_source((r.get("_provenance") or {}).get("source_document") or r.get("source_document_title") or "")
        w = doc_weight.get(src, 0) or doc_weight.get(Path(src).stem if src else "", 0)
        return (-w, r.get("canonical_fault_code") or "")
    records.sort(key=_sort_key)

    if dry_run:
        LOG.info("  [dry-run] %s -> %d import records", brand_slug, len(records))
        return len(records)

    # Update document index with import_pack_status (which docs contributed to pack)
    source_docs_in_pack = set()
    for c in approved:
        src = _normalize_source(c.get("source_document"))
        if src:
            source_docs_in_pack.add(src)
            stem = Path(src).stem
            if stem:
                source_docs_in_pack.add(stem)
    entries = load_existing_index(data_root, brand_slug)
    entries = [normalize_index_entry(e) for e in entries]
    for e in entries:
        key = _normalize_source(e.get("local_file_path") or e.get("discovered_url") or e.get("source_url"))
        stem = Path(key).stem if key else ""
        if key and (key in source_docs_in_pack or stem in source_docs_in_pack):
            e["import_pack_status"] = IMPORT_PACK_STATUS_INCLUDED
        elif e.get("review_queue_status") == REVIEW_QUEUE_STATUS_CONTRIBUTED:
            e["import_pack_status"] = IMPORT_PACK_STATUS_NOT_INCLUDED
        elif e.get("review_queue_status") is not None or e.get("candidate_count") is not None:
            e["import_pack_status"] = IMPORT_PACK_STATUS_NOT_INCLUDED
        else:
            e["import_pack_status"] = IMPORT_PACK_STATUS_PENDING
    save_index(data_root, brand_slug, entries)

    out_dir = data_root / IMPORT_PACKS_ROOT / brand_slug
    ensure_dir(out_dir)
    out_path = out_dir / PACK_FILENAME

    pack = {
        "schema": "truck_diagnostic_import_pack_v1",
        "brand": brand_slug,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_queue": _relative_path(queue_path, data_root),
        "counts": {
            "likely_valid": len(payload.get("likely_valid") or []),
            "needs_review_included": include_needs_review,
            "records": len(records),
        },
        "records": records,
    }

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(pack, f, indent=2, ensure_ascii=False)
    LOG.info("Wrote %s (%d records)", out_path, len(records))
    return len(records)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Build import packs from reviewed candidates for the KB importer.",
    )
    p.add_argument(
        "--brand",
        type=str,
        metavar="SLUG",
        help="Build pack for a single brand.",
    )
    p.add_argument(
        "--all-brands",
        action="store_true",
        help="Build packs for all brands that have a review queue.",
    )
    p.add_argument(
        "--include-needs-review",
        action="store_true",
        help="Include needs_review bucket in the pack (default: likely_valid only).",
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
        help="Log only; do not write pack JSON.",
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

    total = 0
    for slug in brands:
        queue_path = data_root / REVIEW_QUEUE_ROOT / slug / QUEUE_FILENAME
        if not queue_path.exists():
            LOG.info("No queue for %s, skipping", slug)
            continue
        LOG.info("Build import pack for brand: %s", slug)
        n = build_pack_for_brand(
            slug,
            data_root,
            include_needs_review=args.include_needs_review,
            dry_run=args.dry_run,
        )
        total += n
    LOG.info("Total import records: %d", total)


if __name__ == "__main__":
    main()
