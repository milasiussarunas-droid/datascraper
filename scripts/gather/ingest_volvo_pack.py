"""
Volvo-only selective KB ingestion for the truck document collection tool.

Reads the current Volvo import pack (likely_valid only), maps records to the
truck diagnostic KB schema, and upserts into Supabase with full provenance.
SPN-only rows are stored as partial diagnostic knowledge (is_partial=True).

Expected Supabase table (create manually if missing):

  create table if not exists truck_diagnostic_kb (
    id uuid primary key default gen_random_uuid(),
    brand text not null,
    canonical_fault_code text not null unique,
    display_code text,
    raw_code text,
    spn text,
    fmi text,
    title text,
    description text,
    subsystem text,
    severity text,
    driveability text,
    driver_checks text,
    shop_checks text,
    source_document_title text,
    brand_override_notes text,
    is_partial boolean not null default false,
    provenance jsonb,
    created_at timestamptz default now(),
    updated_at timestamptz default now()
  );

  create index if not exists idx_truck_diagnostic_kb_brand on truck_diagnostic_kb(brand);
  create index if not exists idx_truck_diagnostic_kb_canonical on truck_diagnostic_kb(canonical_fault_code);
  create index if not exists idx_truck_diagnostic_kb_is_partial on truck_diagnostic_kb(is_partial);

Requires: SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY (or SUPABASE_ANON_KEY).
Uses Supabase REST API (no pip install required). Optional: pip install supabase for SDK path.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

# Load .env if present (SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY)
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from scripts.gather.config import DATA_ROOT

LOG = logging.getLogger(__name__)

IMPORT_PACKS_ROOT = "import_packs"
PACK_FILENAME = "pack.json"
VOLVO_SLUG = "volvo"
TABLE_NAME = "truck_diagnostic_kb"


def load_volvo_pack(data_root: Path) -> dict:
    """Load Volvo import pack JSON. Raises FileNotFoundError if missing."""
    pack_path = data_root / IMPORT_PACKS_ROOT / VOLVO_SLUG / PACK_FILENAME
    if not pack_path.exists():
        raise FileNotFoundError(f"Volvo pack not found: {pack_path}")
    with open(pack_path, encoding="utf-8") as f:
        data = json.load(f)
    if (data.get("brand") or "").lower() != VOLVO_SLUG:
        raise ValueError(f"Pack brand is not volvo: {data.get('brand')}")
    return data


def record_to_row(record: dict, pack_schema: str, pack_generated_at: str) -> dict:
    """
    Map one pack record to a KB row. Preserves provenance; sets is_partial for SPN-only.
    """
    prov = record.get("_provenance") or {}
    pattern = prov.get("pattern") or ""
    spn = record.get("spn")
    fmi = record.get("fmi")

    # SPN-only (no FMI) = partial diagnostic knowledge, not full fault certainty
    is_partial = bool(
        pattern == "spn_only"
        or (spn is not None and fmi is None and record.get("raw_code"))
    )

    # Full provenance for audit: pack schema + record provenance
    provenance = {
        "pack_schema": pack_schema,
        "pack_generated_at": pack_generated_at,
        "source_document": prov.get("source_document"),
        "pattern": pattern,
        "review_bucket": prov.get("review_bucket"),
        "review_reasons": prov.get("review_reasons") or [],
        "source_doc_type": prov.get("source_doc_type"),
    }

    row = {
        "brand": (record.get("brand") or VOLVO_SLUG).lower(),
        "canonical_fault_code": record.get("canonical_fault_code") or "",
        "display_code": record.get("display_code"),
        "raw_code": record.get("raw_code"),
        "spn": str(record["spn"]) if record.get("spn") is not None else None,
        "fmi": str(record["fmi"]) if record.get("fmi") is not None else None,
        "title": record.get("title"),
        "description": record.get("description"),
        "subsystem": record.get("subsystem"),
        "severity": record.get("severity"),
        "driveability": record.get("driveability"),
        "driver_checks": record.get("driver_checks"),
        "shop_checks": record.get("shop_checks"),
        "source_document_title": record.get("source_document_title"),
        "brand_override_notes": record.get("brand_override_notes"),
        "is_partial": is_partial,
        "provenance": provenance,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    return row


def _upsert_via_rest(base_url: str, key: str, rows: list[dict]) -> int:
    """Upsert rows into truck_diagnostic_kb via Supabase REST API (no supabase package)."""
    rest_url = f"{base_url}/rest/v1/{TABLE_NAME}?on_conflict=canonical_fault_code"
    body = json.dumps(rows).encode("utf-8")
    req = urllib.request.Request(
        rest_url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "apikey": key,
            "Authorization": f"Bearer {key}",
            "Prefer": "return=representation,resolution=merge-duplicates",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return len(data) if isinstance(data, list) else len(rows)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Supabase REST upsert failed: {e.code} {e.reason} — {body}") from e


def ingest_volvo_pack(data_root: Path, dry_run: bool) -> int:
    """
    Load Volvo pack, map to KB rows, upsert into Supabase. Returns count upserted.
    Does not import needs_review; only pack records (already likely_valid only).
    """
    pack = load_volvo_pack(data_root)
    records = pack.get("records") or []
    if not records:
        LOG.warning("Volvo pack has no records")
        return 0

    schema = pack.get("schema") or "truck_diagnostic_import_pack_v1"
    generated_at = pack.get("generated_at") or datetime.now(timezone.utc).isoformat()

    rows = [
        record_to_row(r, schema, generated_at)
        for r in records
        if r.get("canonical_fault_code")
    ]
    if not rows:
        LOG.warning("No rows with canonical_fault_code")
        return 0

    if dry_run:
        for i, row in enumerate(rows):
            LOG.info(
                "  [dry-run] %s -> is_partial=%s",
                row["canonical_fault_code"],
                row["is_partial"],
            )
        LOG.info("Dry-run: would upsert %d Volvo records", len(rows))
        return len(rows)

    base_url = (os.environ.get("SUPABASE_URL") or "").rstrip("/")
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or os.environ.get("SUPABASE_ANON_KEY")
    if not base_url or not key:
        raise RuntimeError(
            "Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY (or SUPABASE_ANON_KEY) to run ingestion"
        )

    try:
        from supabase import create_client
    except ImportError:
        # Fallback: use Supabase REST API with stdlib (no C++ build tools required)
        count = _upsert_via_rest(base_url, key, rows)
        LOG.info("Upserted %d Volvo records into %s (REST fallback)", count, TABLE_NAME)
        return count

    client = create_client(base_url, key)
    response = (
        client.table(TABLE_NAME)
        .upsert(rows, on_conflict="canonical_fault_code", ignore_duplicates=False)
        .execute()
    )
    if getattr(response, "error", None):
        raise RuntimeError(f"Supabase upsert failed: {response.error}")
    count = len(response.data) if response.data is not None else len(rows)
    LOG.info("Upserted %d Volvo records into %s", count, TABLE_NAME)
    return count


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Ingest current Volvo import pack into truck diagnostic KB (Supabase).",
    )
    parser.add_argument(
        "--data-root",
        type=Path,
        default=DATA_ROOT,
        help="Data root (default: project data/).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Only log what would be upserted; do not call Supabase.",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Verbose (DEBUG) logging.",
    )
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    data_root = args.data_root.resolve()
    ingest_volvo_pack(data_root, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
