"""
Candidate diagnostic knowledge extractor for the truck document collection tool.

From extracted document text, identifies likely diagnostic candidates using
deterministic regex and nearby-context heuristics. Writes reviewable JSON
under data/extracted_candidates/<brand>/candidates/. No KB import.
"""

from __future__ import annotations

import argparse
import json
import re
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
RAW_TEXT_DIR = "raw_text"

# Context window (chars) before/after a match for snippet
SNIPPET_RADIUS = 120

# ---------------------------------------------------------------------------
# Confidence levels (explainable)
# ---------------------------------------------------------------------------
CONF_HIGH = "high"    # Strong pattern (e.g. SPN/FMI, OBD code) with context
CONF_MEDIUM = "medium"  # Code-like or module + context
CONF_LOW = "low"      # Heuristic only (procedure line, subsystem hint)

# ---------------------------------------------------------------------------
# Deterministic patterns (compiled once)
# ---------------------------------------------------------------------------

# J1939 / HD-OBD: SPN (Suspect Parameter Number) 1-5 digits, FMI (Failure Mode Identifier) 1-2 digits
# Forms: "SPN 1234", "SPN 1234 FMI 5", "1234/5", "SPN1234 FMI5", "1234 FMI 12"
SPN_FMI_PATTERN = re.compile(
    r"\b(?:SPN\s*)?(\d{1,5})\s*(?:/\s*|\s+FMI\s*)(\d{1,2})\b",
    re.IGNORECASE,
)
SPN_ONLY_PATTERN = re.compile(
    r"\bSPN\s*(\d{1,5})\b",
    re.IGNORECASE,
)

# MID (Module ID) / PID / FMI (e.g. some OEMs): MID 128 PID 27 FMI 3
MID_PID_FMI_PATTERN = re.compile(
    r"\bMID\s*(\d{1,4})\s+(?:PID\s+)?(\d{1,4})\s*(?:FMI\s*(\d{1,2}))?\b",
    re.IGNORECASE,
)

# OBD-II / SAE fault codes: P0xxx, P1xxx, C0xxx, B0xxx, U0xxx (x = hex or digit)
OBD_CODE_PATTERN = re.compile(
    r"\b([PBCU][0-9A-F]{4})\b",
    re.IGNORECASE,
)

# Generic numeric DTC: "DTC 123", "Fault code 4567", "Code 12", "Flash code 34"
DTC_NUMERIC_PATTERN = re.compile(
    r"\b(?:DTC|fault\s*code|trouble\s*code|code|flash\s*code)\s*[:\s#]*(\d{2,6})\b",
    re.IGNORECASE,
)

# Standalone short numeric code (risky; require nearby keyword)
CODE_NUMERIC_STANDALONE = re.compile(
    r"\b(\d{4,5})\b",
)

# Known module abbreviations (word boundaries)
MODULE_KEYWORDS = (
    "ECM", "ECU", "TCM", "ABS", "BCM", "PCM", "VECU", "FICM", "IDM",
    "ACM", "ICM", "EECM", "DDEC", "DDEC IV", "DDEC V", "DDEC VI",
    "MID", "engine", "transmission", "brake", "chassis", "cab",
)
MODULE_PATTERN = re.compile(
    r"\b(" + "|".join(re.escape(m) for m in MODULE_KEYWORDS) + r")\b",
    re.IGNORECASE,
)

# Subsystem hints (for context)
SUBSYSTEM_KEYWORDS = (
    "engine", "transmission", "brake", "electrical", "fuel", "cooling",
    "exhaust", "aftertreatment", "def", "scr", "dpf", "egr", "turbo",
    "steering", "suspension", "axle", "wheel", "lighting", "body",
)
SUBSYSTEM_PATTERN = re.compile(
    r"\b(" + "|".join(re.escape(s) for s in SUBSYSTEM_KEYWORDS) + r")\b",
    re.IGNORECASE,
)

# Procedure-like line: starts with number, "Step", or action verb
PROCEDURE_START = re.compile(
    r"^(?:\d+[.)]\s*|Step\s+\d+\s*[:.]?\s*|WARNING\s*[:.]?\s*|CAUTION\s*[:.]?\s*)",
    re.IGNORECASE,
)
PROCEDURE_VERBS = re.compile(
    r"\b(Remove|Install|Connect|Disconnect|Check|Inspect|Replace|Torque|Tighten|Loosen|Drain|Fill)\s",
    re.IGNORECASE,
)

# Title/description: line containing "description", "fault", "symptom", "condition"
TITLE_DESC_PATTERN = re.compile(
    r"\b(description|fault|symptom|condition|definition|meaning)\s*[:\-]",
    re.IGNORECASE,
)


def _snippet(text: str, start: int, end: int, radius: int = SNIPPET_RADIUS) -> str:
    """Extract a short context snippet around [start, end)."""
    lo = max(0, start - radius)
    hi = min(len(text), end + radius)
    s = text[lo:hi]
    s = " ".join(s.split())
    return s.strip()[: 2 * radius + (end - start)]


def _line_at(text: str, pos: int) -> str:
    """Return the line containing character position pos."""
    before = text[:pos]
    after = text[pos:]
    line_start = before.rfind("\n") + 1
    line_end = after.find("\n")
    if line_end == -1:
        line_end = len(after)
    return (before[line_start:] + after[:line_end]).strip()


def _nearby_has_keyword(text: str, pos: int, pattern: re.Pattern, window: int = 300) -> bool:
    """True if pattern appears within window chars of pos."""
    lo = max(0, pos - window)
    hi = min(len(text), pos + window)
    return pattern.search(text[lo:hi]) is not None


def _extract_spn_fmi(text: str, source_doc: str, brand: str) -> list[dict]:
    """Extract SPN/FMI and SPN-only candidates."""
    candidates: list[dict] = []
    seen: set[tuple[str, str]] = set()

    for m in SPN_FMI_PATTERN.finditer(text):
        spn, fmi = m.group(1), m.group(2)
        if (spn, fmi) in seen:
            continue
        seen.add((spn, fmi))
        raw = f"SPN {spn} FMI {fmi}"
        snippet = _snippet(text, m.start(), m.end())
        line = _line_at(text, m.start())
        candidates.append({
            "brand": brand,
            "source_document": source_doc,
            "page_or_context_snippet": snippet,
            "raw_code": raw,
            "spn": spn,
            "fmi": fmi,
            "title_guess": _title_from_line(line) or None,
            "module_guess": _first_match(line, MODULE_PATTERN),
            "subsystem_guess": _first_match(snippet, SUBSYSTEM_PATTERN),
            "confidence": CONF_HIGH,
            "extraction_warnings": [],
            "pattern": "spn_fmi",
        })

    for m in SPN_ONLY_PATTERN.finditer(text):
        spn = m.group(1)
        if (spn, "") in seen:
            continue
        # Avoid duplicating if we already have SPN+FMI for this SPN
        if any(c.get("spn") == spn and c.get("fmi") for c in candidates):
            continue
        raw = f"SPN {spn}"
        snippet = _snippet(text, m.start(), m.end())
        line = _line_at(text, m.start())
        candidates.append({
            "brand": brand,
            "source_document": source_doc,
            "page_or_context_snippet": snippet,
            "raw_code": raw,
            "spn": spn,
            "fmi": None,
            "title_guess": _title_from_line(line) or None,
            "module_guess": _first_match(line, MODULE_PATTERN),
            "subsystem_guess": _first_match(snippet, SUBSYSTEM_PATTERN),
            "confidence": CONF_MEDIUM,
            "extraction_warnings": ["fmi_missing"],
            "pattern": "spn_only",
        })

    return candidates


def _extract_mid_pid_fmi(text: str, source_doc: str, brand: str) -> list[dict]:
    """Extract MID/PID/FMI style candidates."""
    candidates = []
    seen = set()
    for m in MID_PID_FMI_PATTERN.finditer(text):
        mid, pid, fmi = m.group(1), m.group(2), m.group(3)
        key = (mid, pid, fmi or "")
        if key in seen:
            continue
        seen.add(key)
        raw = f"MID {mid} PID {pid}" + (f" FMI {fmi}" if fmi else "")
        snippet = _snippet(text, m.start(), m.end())
        line = _line_at(text, m.start())
        candidates.append({
            "brand": brand,
            "source_document": source_doc,
            "page_or_context_snippet": snippet,
            "raw_code": raw,
            "mid": mid,
            "pid": pid,
            "fmi": fmi,
            "title_guess": _title_from_line(line) or None,
            "module_guess": _first_match(line, MODULE_PATTERN),
            "subsystem_guess": _first_match(snippet, SUBSYSTEM_PATTERN),
            "confidence": CONF_HIGH if fmi else CONF_MEDIUM,
            "extraction_warnings": [] if fmi else ["fmi_missing"],
            "pattern": "mid_pid_fmi",
        })
    return candidates


def _extract_obd_codes(text: str, source_doc: str, brand: str) -> list[dict]:
    """Extract OBD-II P/C/B/U codes."""
    candidates = []
    seen = set()
    for m in OBD_CODE_PATTERN.finditer(text):
        raw = m.group(1).upper()
        if raw in seen:
            continue
        seen.add(raw)
        snippet = _snippet(text, m.start(), m.end())
        line = _line_at(text, m.start())
        candidates.append({
            "brand": brand,
            "source_document": source_doc,
            "page_or_context_snippet": snippet,
            "raw_code": raw,
            "title_guess": _title_from_line(line) or None,
            "module_guess": _first_match(line, MODULE_PATTERN),
            "subsystem_guess": _first_match(snippet, SUBSYSTEM_PATTERN),
            "confidence": CONF_HIGH,
            "extraction_warnings": [],
            "pattern": "obd",
        })
    return candidates


def _extract_dtc_numeric(text: str, source_doc: str, brand: str) -> list[dict]:
    """Extract DTC/fault code with explicit label (DTC 123, fault code 456)."""
    candidates = []
    seen = set()
    for m in DTC_NUMERIC_PATTERN.finditer(text):
        code = m.group(1)
        if code in seen:
            continue
        seen.add(code)
        raw = m.group(0).strip()
        snippet = _snippet(text, m.start(), m.end())
        line = _line_at(text, m.start())
        candidates.append({
            "brand": brand,
            "source_document": source_doc,
            "page_or_context_snippet": snippet,
            "raw_code": code,
            "title_guess": _title_from_line(line) or None,
            "module_guess": _first_match(line, MODULE_PATTERN),
            "subsystem_guess": _first_match(snippet, SUBSYSTEM_PATTERN),
            "confidence": CONF_MEDIUM,
            "extraction_warnings": [],
            "pattern": "dtc_labeled",
        })
    return candidates


def _title_from_line(line: str) -> str | None:
    """Very conservative title: line that looks like a description (short, no only digits)."""
    line = line.strip()
    if not line or len(line) > 200:
        return None
    if TITLE_DESC_PATTERN.search(line):
        return line[:200]
    return None


def _first_match(text: str, pattern: re.Pattern) -> str | None:
    """First match of pattern in text, normalized."""
    m = pattern.search(text)
    return m.group(1).strip() if m else None


def _extract_procedure_lines(text: str, source_doc: str, brand: str, max_lines: int = 50) -> list[dict]:
    """Extract procedure-like lines (numbered steps, action verbs). Conservative cap."""
    candidates = []
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if len(candidates) >= max_lines:
            break
        line_stripped = line.strip()
        if len(line_stripped) < 15 or len(line_stripped) > 500:
            continue
        if PROCEDURE_START.match(line_stripped) or PROCEDURE_VERBS.match(line_stripped):
            snippet = line_stripped
            if i > 0:
                snippet = lines[i - 1].strip() + " | " + snippet
            if i + 1 < len(lines):
                snippet = snippet + " | " + lines[i + 1].strip()
            candidates.append({
                "brand": brand,
                "source_document": source_doc,
                "page_or_context_snippet": snippet[:400],
                "raw_code": None,
                "title_guess": line_stripped[:200],
                "module_guess": _first_match(snippet, MODULE_PATTERN),
                "subsystem_guess": _first_match(snippet, SUBSYSTEM_PATTERN),
                "confidence": CONF_LOW,
                "extraction_warnings": ["procedure_heuristic"],
                "pattern": "procedure",
            })
    return candidates


def _extract_subsystem_hints(text: str, source_doc: str, brand: str, max_hints: int = 30) -> list[dict]:
    """Extract lines that mention subsystem keywords (for context only). Low confidence."""
    candidates = []
    seen_lines: set[str] = set()
    for m in SUBSYSTEM_PATTERN.finditer(text):
        line = _line_at(text, m.start())
        if not line or line in seen_lines or len(line) < 20:
            continue
        seen_lines.add(line)
        if len(candidates) >= max_hints:
            break
        candidates.append({
            "brand": brand,
            "source_document": source_doc,
            "page_or_context_snippet": line[:400],
            "raw_code": None,
            "title_guess": None,
            "module_guess": _first_match(line, MODULE_PATTERN),
            "subsystem_guess": m.group(1),
            "confidence": CONF_LOW,
            "extraction_warnings": ["subsystem_hint_only"],
            "pattern": "subsystem_hint",
        })
    return candidates


def _dedupe_candidates(candidates: list[dict]) -> list[dict]:
    """Remove duplicates by (source_document, raw_code, pattern, snippet start)."""
    seen: set[tuple[str, str | None, str, str]] = set()
    out = []
    for c in candidates:
        raw = c.get("raw_code")
        snippet = (c.get("page_or_context_snippet") or "")[:80]
        key = (c.get("source_document", ""), raw, c.get("pattern", ""), snippet)
        if key in seen:
            continue
        seen.add(key)
        out.append(c)
    return out


def extract_candidates_from_text(
    text: str,
    source_document: str,
    brand: str,
    include_procedures: bool = True,
    include_subsystem_hints: bool = True,
) -> list[dict]:
    """
    Run all deterministic extractors on one document's text. Returns list of
    candidate dicts (reviewable, no KB import). Reusable by other modules.
    """
    if not text or not text.strip():
        return []

    candidates: list[dict] = []
    candidates.extend(_extract_spn_fmi(text, source_document, brand))
    candidates.extend(_extract_mid_pid_fmi(text, source_document, brand))
    candidates.extend(_extract_obd_codes(text, source_document, brand))
    candidates.extend(_extract_dtc_numeric(text, source_document, brand))
    if include_procedures:
        candidates.extend(_extract_procedure_lines(text, source_document, brand))
    if include_subsystem_hints:
        candidates.extend(_extract_subsystem_hints(text, source_document, brand))

    return _dedupe_candidates(candidates)


def extract_candidates_for_brand(
    brand_slug: str,
    data_root: Path,
    include_procedures: bool,
    include_subsystem_hints: bool,
    dry_run: bool,
) -> tuple[int, int]:
    """
    Load index, find extracted text paths, run extract_candidates_from_text per doc,
    write JSON under extracted_candidates/<brand>/candidates/<stem>_candidates.json.
    Returns (docs_processed, total_candidates).
    """
    entries = load_existing_index(data_root, brand_slug)
    extracted_paths = [
        e for e in entries
        if e.get("extraction_status") == "extracted" and e.get("extracted_text_path")
    ]
    if not extracted_paths:
        return 0, 0

    out_dir = data_root / EXTRACTED_ROOT / brand_slug / CANDIDATES_DIR
    ensure_dir(out_dir)
    total_candidates = 0

    for entry in extracted_paths:
        rel_path = entry.get("extracted_text_path")
        if not rel_path:
            continue
        txt_path = data_root / rel_path
        if not txt_path.exists():
            LOG.warning("Missing extracted text: %s", rel_path)
            continue
        source_doc = entry.get("local_file_path") or entry.get("discovered_url") or rel_path
        try:
            text = txt_path.read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            LOG.warning("Could not read %s: %s", txt_path, e)
            continue

        stem = Path(rel_path).stem
        candidates = extract_candidates_from_text(
            text,
            source_document=source_doc,
            brand=brand_slug,
            include_procedures=include_procedures,
            include_subsystem_hints=include_subsystem_hints,
        )
        total_candidates += len(candidates)

        if dry_run:
            LOG.info("  [dry-run] %s -> %d candidates", stem, len(candidates))
            continue

        out_path = out_dir / f"{stem}_candidates.json"
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(candidates, f, indent=2, ensure_ascii=False)
        LOG.debug("Wrote %s (%d candidates)", out_path.name, len(candidates))

    return len(extracted_paths), total_candidates


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Extract candidate diagnostic knowledge from document text into candidates/ JSON.",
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
        help="Extract for all brands that have extracted text.",
    )
    p.add_argument(
        "--no-procedures",
        action="store_true",
        help="Do not extract procedure-like lines.",
    )
    p.add_argument(
        "--no-subsystem-hints",
        action="store_true",
        help="Do not extract subsystem hint candidates.",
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
        help="Log only; do not write candidate JSON.",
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

    total_docs = 0
    total_candidates = 0
    for slug in brands:
        index_path = data_root / "doc_index" / f"{slug}_discovered.json"
        if not index_path.exists():
            LOG.info("No index for %s, skipping", slug)
            continue
        LOG.info("Extract candidates for brand: %s", slug)
        n_docs, n_cand = extract_candidates_for_brand(
            slug,
            data_root,
            include_procedures=not args.no_procedures,
            include_subsystem_hints=not args.no_subsystem_hints,
            dry_run=args.dry_run,
        )
        total_docs += n_docs
        total_candidates += n_cand
        LOG.info("Brand %s: %d docs, %d candidates", slug, n_docs, n_cand)

    LOG.info("Total: %d docs, %d candidates", total_docs, total_candidates)


if __name__ == "__main__":
    main()
