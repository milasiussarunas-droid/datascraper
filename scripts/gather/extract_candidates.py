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
from scripts.gather.discover_docs import load_existing_index, save_index
from scripts.gather.models import EXTRACTION_STATUS_EXTRACTED, normalize_index_entry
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

# OBD-II / SAE fault codes: P0xxx, P04D900, C0xxx, B0xxx, U0xxx (4–6 hex/digit)
OBD_CODE_PATTERN = re.compile(
    r"\b([PBCU][0-9A-F]{4,6})\b",
    re.IGNORECASE,
)

# PID FMI (without MID): e.g. "PID 27 FMI 3", "PID 128 FMI 5"
PID_FMI_PATTERN = re.compile(
    r"\bPID\s*(\d{1,4})\s*(?:/\s*|\s+FMI\s*)(\d{1,2})\b",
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

# Table-like row: SPN (1-5 digits), FMI (1-2 digits), optional description (e.g. "1234  3  Voltage low")
TABLE_ROW_SPN_FMI = re.compile(
    r"^\s*(\d{1,5})\s+(\d{1,2})\s+(.+?)\s*$",
    re.MULTILINE,
)

# OBD code at start of line + description (e.g. "P1B72  0 (OFF)  0/1  Enables the second pedal")
TABLE_ROW_OBD = re.compile(
    r"^\s*([PBCU][0-9A-F]{4,6})\s+(.+?)\s*$",
    re.MULTILINE | re.IGNORECASE,
)

# MID/PID/FMI at start of line + description (e.g. "MID 144 PID 383 FMI 14  Special Instructions")
TABLE_ROW_MID_PID_FMI = re.compile(
    r"^\s*MID\s*(\d{1,4})\s+(?:PID\s+)?(\d{1,4})\s*(?:FMI\s*(\d{1,2}))?\s+(.+?)\s*$",
    re.MULTILINE | re.IGNORECASE,
)

# Page-index / fraction false-positive SPN-FMI: context that suggests "3/4", "1/2" are section numbers not J1939
# Include section-style "DIAGNOSTICS 1/3", "2/3 (DL" so (1,3) and (2,3) from index lines are demoted
PAGE_INDEX_INDICATORS = re.compile(
    r"\b(PAGE|DESCRIPTION\s+PAGE|INDEX\s+NAME|CIRCUIT\s+PROTECTION\s+\d+/\d+|"
    r"VEHICLE\s+ECU\s+\d+/\d+|INSTRUMENT\s+CLUSTER\s+\d+/\d+|"
    r"DIAGNOSTICS\s+\d+/\d+|\d+/\d+\s*\(\s*DL|\d+/\d+\s*\(\s*EF\s*|\d+/\d+\s*-\s*OBD|\d+°\s*±\s*|\d+/\d+°|\d+/\d+\")",
    re.IGNORECASE,
)
# Fraction-like SPN/FMI pairs commonly from "1/2", "3/4", "1/4", "2/4", "7/16" etc.
FRACTION_LIKE_SPN_FMI = frozenset({("1", "2"), ("2", "2"), ("1", "4"), ("2", "4"), ("3", "4"), ("4", "4"), ("1", "3"), ("2", "3"), ("7", "16"), ("1", "16"), ("1", "32")})

# Diagram/sheet reference: snippet suggests wiring diagram ref rather than fault code
DIAGRAM_SHEET_INDICATORS = re.compile(
    r"\b(TO\s+SHEET|SEE\s+SHEET|SHEET\s+[A-Z0-9]|REF\s*[:\-]|diagram\s+ref)",
    re.IGNORECASE,
)

# Multi-column: split on 2+ spaces or tab
TABLE_CELL_SPLIT = re.compile(r"[ \t]{2,}")


def _split_table_cells(line: str) -> list[str]:
    """Split line into cells by 2+ spaces or tab. Returns non-empty stripped cells."""
    return [c.strip() for c in TABLE_CELL_SPLIT.split(line.strip()) if c.strip()]


def _looks_like_table_row_start(line: str) -> bool:
    """True if line looks like the start of a new table row (code at start). Conservative."""
    s = line.strip()
    if not s or len(s) < 4:
        return False
    # Starts with digits (SPN row) or OBD code or MID
    if s[0].isdigit():
        return True
    if OBD_CODE_PATTERN.match(s):
        return True
    if s.upper().startswith("MID"):
        return True
    return False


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


def _line_at_plus_next(text: str, pos: int, max_line_chars: int = 600) -> str:
    """Return the line containing pos plus the next line (for table rows with code + description)."""
    before = text[:pos]
    after = text[pos:]
    line_start = before.rfind("\n") + 1
    first_line_end = after.find("\n")
    if first_line_end == -1:
        first_line_end = len(after)
    first_line = (before[line_start:] + after[:first_line_end]).strip()
    rest = after[first_line_end:].lstrip("\n")
    second_line_end = rest.find("\n")
    if second_line_end == -1:
        second_line_end = len(rest)
    second_line = rest[:second_line_end].strip()
    combined = first_line
    if second_line and len(combined) + 1 + len(second_line) <= max_line_chars:
        combined = combined + " " + second_line
    return combined


def _nearby_has_keyword(text: str, pos: int, pattern: re.Pattern, window: int = 300) -> bool:
    """True if pattern appears within window chars of pos."""
    lo = max(0, pos - window)
    hi = min(len(text), pos + window)
    return pattern.search(text[lo:hi]) is not None


def _snippet_looks_like_page_index_or_fraction(snippet: str, spn: str, fmi: str) -> bool:
    """
    True if snippet suggests TOC/page index or measurement fraction rather than diagnostic SPN/FMI.
    Reduces false positives from "3/4 (EF 4", "VEHICLE ECU 1/4", "1/2", "7/16°" etc.
    """
    if not snippet or (spn, fmi) not in FRACTION_LIKE_SPN_FMI:
        return False
    return PAGE_INDEX_INDICATORS.search(snippet) is not None


def _snippet_suggests_diagram_or_sheet(snippet: str) -> bool:
    """True if snippet suggests a wiring diagram/sheet reference rather than a fault code."""
    if not snippet:
        return False
    return DIAGRAM_SHEET_INDICATORS.search(snippet) is not None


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
        line = _line_at(text, m.start())
        line_start = text[: m.start()].rfind("\n") + 1
        pos_in_line = m.start() - line_start
        if pos_in_line <= 35 and len(line) > 15:
            snippet = _line_at_plus_next(text, m.start(), 450)
        else:
            snippet = _snippet(text, m.start(), m.end())
        warnings: list[str] = []
        if _snippet_looks_like_page_index_or_fraction(snippet, spn, fmi):
            warnings.append("possible_page_index_spn_fmi")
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
            "extraction_warnings": warnings,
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


def _extract_pid_fmi(text: str, source_doc: str, brand: str) -> list[dict]:
    """Extract PID FMI (no MID) style candidates."""
    candidates = []
    seen = set()
    for m in PID_FMI_PATTERN.finditer(text):
        pid, fmi = m.group(1), m.group(2)
        key = (pid, fmi)
        if key in seen:
            continue
        seen.add(key)
        raw = f"PID {pid} FMI {fmi}"
        snippet = _snippet(text, m.start(), m.end())
        line = _line_at(text, m.start())
        candidates.append({
            "brand": brand,
            "source_document": source_doc,
            "page_or_context_snippet": snippet,
            "raw_code": raw,
            "pid": pid,
            "fmi": fmi,
            "title_guess": _title_from_line(line) or None,
            "module_guess": _first_match(line, MODULE_PATTERN),
            "subsystem_guess": _first_match(snippet, SUBSYSTEM_PATTERN),
            "confidence": CONF_HIGH,
            "extraction_warnings": [],
            "pattern": "pid_fmi",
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
        line = _line_at(text, m.start())
        line_start = text[: m.start()].rfind("\n") + 1
        pos_in_line = m.start() - line_start
        if pos_in_line <= 45 and len(line) > 20:
            snippet = _line_at_plus_next(text, m.start(), 450)
        else:
            snippet = _snippet(text, m.start(), m.end())
        candidates.append({
            "brand": brand,
            "source_document": source_doc,
            "page_or_context_snippet": snippet[:500],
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
    """Extract OBD-II P/C/B/U codes. Use full line (chunk) when code is at start of line."""
    candidates = []
    seen = set()
    for m in OBD_CODE_PATTERN.finditer(text):
        raw = m.group(1).upper()
        if raw in seen:
            continue
        seen.add(raw)
        line = _line_at(text, m.start())
        # If code is at or near start of line, keep code + rest of line together (table-like row)
        line_start = text[: m.start()].rfind("\n") + 1
        pos_in_line = m.start() - line_start
        if pos_in_line <= 40 and len(line) > len(raw) + 2:
            snippet = _line_at_plus_next(text, m.start(), 500)
        else:
            snippet = _snippet(text, m.start(), m.end())
        warnings: list[str] = []
        if _snippet_suggests_diagram_or_sheet(snippet):
            warnings.append("possible_diagram_reference")
        candidates.append({
            "brand": brand,
            "source_document": source_doc,
            "page_or_context_snippet": snippet[:500],
            "raw_code": raw,
            "title_guess": _title_from_line(line) or None,
            "module_guess": _first_match(line, MODULE_PATTERN),
            "subsystem_guess": _first_match(snippet, SUBSYSTEM_PATTERN),
            "confidence": CONF_HIGH,
            "extraction_warnings": warnings,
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


def _extract_obd_table_rows(text: str, source_doc: str, brand: str, seen_obd: set[str], max_rows: int = 300) -> list[dict]:
    """Extract OBD code at start of line + description, and code mid-line + rest of line (code tables)."""
    candidates = []
    for m in TABLE_ROW_OBD.finditer(text):
        if len(candidates) >= max_rows:
            break
        raw = m.group(1).upper()
        desc = m.group(2).strip()
        if raw in seen_obd:
            continue
        if len(desc) < 2 or desc.replace(".", "").replace("-", "").isdigit():
            continue
        seen_obd.add(raw)
        line = m.group(0).strip()
        candidates.append({
            "brand": brand,
            "source_document": source_doc,
            "page_or_context_snippet": line[:500],
            "raw_code": raw,
            "title_guess": desc[:300] if len(desc) > 5 else None,
            "module_guess": _first_match(line, MODULE_PATTERN),
            "subsystem_guess": _first_match(line, SUBSYSTEM_PATTERN),
            "confidence": CONF_HIGH,
            "extraction_warnings": ["obd_table_row"],
            "pattern": "obd_table_row",
        })
    # Pass: OBD code anywhere in line with meaningful text after it (e.g. "Second Throttle P1B72 0 0/1")
    for line in text.splitlines():
        if len(candidates) >= max_rows:
            break
        line_stripped = line.strip()
        if len(line_stripped) < 10:
            continue
        for m in OBD_CODE_PATTERN.finditer(line_stripped):
            raw = m.group(1).upper()
            rest = line_stripped[m.end() :].strip()
            if raw in seen_obd:
                continue
            if len(rest) < 4 or rest.replace(".", "").replace("-", "").replace("/", "").replace("(", "").replace(")", "").isdigit():
                continue
            seen_obd.add(raw)
            candidates.append({
                "brand": brand,
                "source_document": source_doc,
                "page_or_context_snippet": line_stripped[:500],
                "raw_code": raw,
                "title_guess": rest[:300] if len(rest) > 5 else None,
                "module_guess": _first_match(line_stripped, MODULE_PATTERN),
                "subsystem_guess": _first_match(line_stripped, SUBSYSTEM_PATTERN),
                "confidence": CONF_HIGH,
                "extraction_warnings": ["obd_table_row"],
                "pattern": "obd_table_row",
            })
            break
    return candidates


def _extract_mid_pid_fmi_table_rows(
    text: str, source_doc: str, brand: str, seen_mid_pid: set[tuple[str, str, str]], max_rows: int = 150
) -> list[dict]:
    """Extract MID/PID/FMI at start of line + description (fault code tables)."""
    candidates = []
    for m in TABLE_ROW_MID_PID_FMI.finditer(text):
        if len(candidates) >= max_rows:
            break
        mid, pid, fmi, desc = m.group(1), m.group(2), m.group(3), (m.group(4) or "").strip()
        key = (mid, pid, fmi or "")
        if key in seen_mid_pid:
            continue
        if len(desc) < 2:
            continue
        seen_mid_pid.add(key)
        raw = f"MID {mid} PID {pid}" + (f" FMI {fmi}" if fmi else "")
        line = m.group(0).strip()
        candidates.append({
            "brand": brand,
            "source_document": source_doc,
            "page_or_context_snippet": line[:500],
            "raw_code": raw,
            "mid": mid,
            "pid": pid,
            "fmi": fmi,
            "title_guess": desc[:300] if len(desc) > 5 else None,
            "module_guess": _first_match(line, MODULE_PATTERN),
            "subsystem_guess": _first_match(line, SUBSYSTEM_PATTERN),
            "confidence": CONF_HIGH,
            "extraction_warnings": ["mid_pid_fmi_table_row"],
            "pattern": "mid_pid_fmi_table_row",
        })
    return candidates


def _extract_multicolumn_and_wrapped(
    text: str,
    source_doc: str,
    brand: str,
    seen_spn_fmi: set[tuple[str, str]],
    seen_obd: set[str],
    seen_mid_pid: set[tuple[str, str, str]],
    max_rows: int = 250,
    max_continuation_lines: int = 2,
    max_continuation_chars: int = 220,
) -> list[dict]:
    """
    Parse multi-column table rows (code | FMI | description, etc.) and merge wrapped
    continuation lines into one snippet. Conservative: only merge 1-2 lines that don't
    look like a new row start.
    """
    candidates: list[dict] = []
    lines = text.splitlines()
    i = 0
    while i < len(lines) and len(candidates) < max_rows:
        line = lines[i]
        line_stripped = line.strip()
        cells = _split_table_cells(line)
        row_candidate: dict | None = None

        # Single-cell line: code + description with single spaces (e.g. "P04D900 Closed Loop EGR")
        if len(cells) < 2:
            mobd = OBD_CODE_PATTERN.match(line_stripped)
            if mobd:
                raw = mobd.group(1).upper()
                desc_parts = line_stripped[mobd.end() :].strip()
                if len(desc_parts) >= 2:
                    if not desc_parts.replace(".", "").replace("-", "").replace("/", "").replace("(", "").replace(")", "").isdigit():
                        row_candidate = {
                            "brand": brand,
                            "source_document": source_doc,
                            "page_or_context_snippet": line_stripped[:500],
                            "raw_code": raw,
                            "title_guess": desc_parts[:300] if len(desc_parts) > 5 else None,
                            "module_guess": None,
                            "subsystem_guess": None,
                            "confidence": CONF_HIGH,
                            "extraction_warnings": ["table_multicolumn"],
                            "pattern": "obd_table_row",
                        }
            if not row_candidate:
                mspn = TABLE_ROW_SPN_FMI.match(line_stripped)
                if mspn:
                    spn, fmi, desc_parts = mspn.group(1), mspn.group(2), (mspn.group(3) or "").strip()
                    if (spn, fmi) not in FRACTION_LIKE_SPN_FMI and len(desc_parts) >= 3:
                        if not desc_parts.replace(".", "").isdigit():
                            raw = f"SPN {spn} FMI {fmi}"
                            row_candidate = {
                                "brand": brand,
                                "source_document": source_doc,
                                "page_or_context_snippet": line_stripped[:500],
                                "raw_code": raw,
                                "spn": spn,
                                "fmi": fmi,
                                "title_guess": desc_parts[:300] if len(desc_parts) > 5 else None,
                                "module_guess": None,
                                "subsystem_guess": None,
                                "confidence": CONF_HIGH,
                                "extraction_warnings": ["table_multicolumn"],
                                "pattern": "table_spn_fmi",
                            }
            if not row_candidate:
                mmid = TABLE_ROW_MID_PID_FMI.match(line_stripped)
                if mmid:
                    mid, pid, fmi, desc_parts = mmid.group(1), mmid.group(2), mmid.group(3), (mmid.group(4) or "").strip()
                    if len(desc_parts) >= 2:
                        raw = f"MID {mid} PID {pid}" + (f" FMI {fmi}" if fmi else "")
                        row_candidate = {
                            "brand": brand,
                            "source_document": source_doc,
                            "page_or_context_snippet": line_stripped[:500],
                            "raw_code": raw,
                            "mid": mid,
                            "pid": pid,
                            "fmi": fmi or None,
                            "title_guess": desc_parts[:300] if len(desc_parts) > 5 else None,
                            "module_guess": None,
                            "subsystem_guess": None,
                            "confidence": CONF_HIGH,
                            "extraction_warnings": ["table_multicolumn"],
                            "pattern": "mid_pid_fmi_table_row",
                        }
            if row_candidate:
                snippet = row_candidate["page_or_context_snippet"]
                for j in range(1, max_continuation_lines + 1):
                    if i + j >= len(lines):
                        break
                    next_line = lines[i + j].strip()
                    if not next_line or len(next_line) > max_continuation_chars:
                        break
                    if _looks_like_table_row_start(next_line):
                        break
                    snippet = (snippet + " " + next_line).strip()[:700]
                row_candidate["page_or_context_snippet"] = snippet
                row_candidate["module_guess"] = _first_match(snippet, MODULE_PATTERN)
                row_candidate["subsystem_guess"] = _first_match(snippet, SUBSYSTEM_PATTERN)
                candidates.append(row_candidate)
            i += 1
            continue

        c0 = cells[0].strip()
        desc_parts = " ".join(cells[1:]).strip()
        # OBD: first cell is P/C/B/U + 4-6 hex
        if OBD_CODE_PATTERN.match(c0):
            raw = c0.upper()
            if len(desc_parts) >= 2:
                if not desc_parts.replace(".", "").replace("-", "").replace("/", "").replace("(", "").replace(")", "").isdigit():
                    row_candidate = {
                        "brand": brand,
                        "source_document": source_doc,
                        "page_or_context_snippet": line.strip()[:500],
                        "raw_code": raw,
                        "title_guess": desc_parts[:300] if len(desc_parts) > 5 else None,
                        "module_guess": None,
                        "subsystem_guess": None,
                        "confidence": CONF_HIGH,
                        "extraction_warnings": ["table_multicolumn"],
                        "pattern": "obd_table_row",
                    }
        # SPN FMI: first two cells are digits
        elif c0.isdigit() and len(cells) >= 3 and cells[1].strip().isdigit():
            spn, fmi = c0, cells[1].strip()
            if (spn, fmi) in FRACTION_LIKE_SPN_FMI:
                i += 1
                continue
            if 1 <= len(spn) <= 5 and 1 <= len(fmi) <= 2:
                desc_parts = " ".join(cells[2:]).strip()
                if len(desc_parts) >= 3 and not desc_parts.replace(".", "").isdigit():
                    raw = f"SPN {spn} FMI {fmi}"
                row_candidate = {
                    "brand": brand,
                    "source_document": source_doc,
                    "page_or_context_snippet": line.strip()[:500],
                    "raw_code": raw,
                    "spn": spn,
                    "fmi": fmi,
                    "title_guess": desc_parts[:300] if len(desc_parts) > 5 else None,
                    "module_guess": None,
                    "subsystem_guess": None,
                    "confidence": CONF_HIGH,
                    "extraction_warnings": ["table_multicolumn"],
                    "pattern": "table_spn_fmi",
                }
        # MID PID FMI: first cell "MID", then mid, pid, optional fmi, rest = description
        elif c0.upper() == "MID" and len(cells) >= 3:
            mid = cells[1].strip()
            pid = cells[2].strip()
            fmi = ""
            desc_start = 3
            if len(cells) > 3 and cells[3].strip().isdigit() and len(cells[3].strip()) <= 2:
                fmi = cells[3].strip()
                desc_start = 4
            desc_parts = " ".join(cells[desc_start:]).strip()
            if mid.isdigit() and pid.isdigit() and len(desc_parts) >= 2:
                raw = f"MID {mid} PID {pid}" + (f" FMI {fmi}" if fmi else "")
                row_candidate = {
                    "brand": brand,
                    "source_document": source_doc,
                    "page_or_context_snippet": line.strip()[:500],
                    "raw_code": raw,
                    "mid": mid,
                    "pid": pid,
                    "fmi": fmi or None,
                    "title_guess": desc_parts[:300] if len(desc_parts) > 5 else None,
                    "module_guess": None,
                    "subsystem_guess": None,
                    "confidence": CONF_HIGH,
                    "extraction_warnings": ["table_multicolumn"],
                    "pattern": "mid_pid_fmi_table_row",
                }

        if row_candidate:
            snippet = row_candidate["page_or_context_snippet"]
            for j in range(1, max_continuation_lines + 1):
                if i + j >= len(lines):
                    break
                next_line = lines[i + j].strip()
                if not next_line or len(next_line) > max_continuation_chars:
                    break
                if _looks_like_table_row_start(next_line):
                    break
                snippet = (snippet + " " + next_line).strip()[:700]
            row_candidate["page_or_context_snippet"] = snippet
            row_candidate["module_guess"] = _first_match(snippet, MODULE_PATTERN)
            row_candidate["subsystem_guess"] = _first_match(snippet, SUBSYSTEM_PATTERN)
            candidates.append(row_candidate)
        i += 1
    return candidates


def _extract_table_rows(
    text: str,
    source_doc: str,
    brand: str,
    seen_spn_fmi: set[tuple[str, str]],
    max_rows: int = 200,
) -> list[dict]:
    """
    Extract table-like rows: SPN (1-5 digits), FMI (1-2 digits), description.
    Skips rows that duplicate already-seen (spn, fmi) from regex extraction.
    """
    candidates = []
    for m in TABLE_ROW_SPN_FMI.finditer(text):
        if len(candidates) >= max_rows:
            break
        spn, fmi, desc = m.group(1), m.group(2), m.group(3).strip()
        if (spn, fmi) in seen_spn_fmi:
            continue
        # Skip fraction-like or page-index pairs
        if (spn, fmi) in FRACTION_LIKE_SPN_FMI:
            continue
        # Require non-empty description (at least a few chars, not just digits)
        if len(desc) < 3 or desc.replace(".", "").isdigit():
            continue
        seen_spn_fmi.add((spn, fmi))
        raw = f"SPN {spn} FMI {fmi}"
        line = _line_at(text, m.start())
        candidates.append({
            "brand": brand,
            "source_document": source_doc,
            "page_or_context_snippet": line[:500],
            "raw_code": raw,
            "spn": spn,
            "fmi": fmi,
            "title_guess": desc[:300] if len(desc) > 5 else None,
            "module_guess": _first_match(line, MODULE_PATTERN),
            "subsystem_guess": _first_match(line, SUBSYSTEM_PATTERN),
            "confidence": CONF_HIGH,
            "extraction_warnings": ["table_row"],
            "pattern": "table_spn_fmi",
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


# Patterns that provide code+description in one chunk; prefer over regex-only when same code
TABLE_ROW_PATTERNS = frozenset({"obd_table_row", "table_spn_fmi", "mid_pid_fmi_table_row"})


def _dedupe_candidates(candidates: list[dict]) -> list[dict]:
    """Remove duplicates; prefer table-row extractions (code+description) when same (source_doc, raw_code)."""
    # Candidates with a raw_code: merge by (source_doc, raw_code), prefer table-row pattern
    with_code: list[dict] = []
    without_code: list[dict] = []
    for c in candidates:
        if c.get("raw_code") is not None:
            with_code.append(c)
        else:
            without_code.append(c)

    by_key: dict[tuple[str, str], list[dict]] = {}
    for c in with_code:
        key = (c.get("source_document", ""), str(c.get("raw_code", "")))
        if key not in by_key:
            by_key[key] = []
        by_key[key].append(c)
    out = []
    for key, group in by_key.items():
        if len(group) == 1:
            out.append(group[0])
            continue
        best = group[0]
        for c in group[1:]:
            if c.get("pattern") in TABLE_ROW_PATTERNS and best.get("pattern") not in TABLE_ROW_PATTERNS:
                best = c
            elif c.get("pattern") in TABLE_ROW_PATTERNS and best.get("pattern") in TABLE_ROW_PATTERNS:
                if len(c.get("page_or_context_snippet") or "") > len(best.get("page_or_context_snippet") or ""):
                    best = c
            elif len(c.get("page_or_context_snippet") or "") > len(best.get("page_or_context_snippet") or ""):
                best = c
        out.append(best)

    # Without raw_code: original dedupe by (source_doc, pattern, snippet start)
    seen_nocode: set[tuple[str, str, str]] = set()
    for c in without_code:
        snip = (c.get("page_or_context_snippet") or "")[:80]
        key = (c.get("source_document", ""), c.get("pattern", ""), snip)
        if key in seen_nocode:
            continue
        seen_nocode.add(key)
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
    seen_spn_fmi = {(c.get("spn"), c.get("fmi")) for c in candidates if c.get("spn") and c.get("fmi")}
    candidates.extend(_extract_table_rows(text, source_document, brand, seen_spn_fmi))
    candidates.extend(_extract_pid_fmi(text, source_document, brand))
    candidates.extend(_extract_mid_pid_fmi(text, source_document, brand))
    seen_mid_pid = {(c.get("mid"), c.get("pid"), c.get("fmi") or "") for c in candidates if c.get("mid") and c.get("pid")}
    candidates.extend(_extract_mid_pid_fmi_table_rows(text, source_document, brand, seen_mid_pid))
    candidates.extend(_extract_obd_table_rows(text, source_document, brand, set()))
    # Multi-column and wrapped rows (code | FMI | description; merge 1-2 continuation lines)
    seen_obd_so_far = {c.get("raw_code") for c in candidates if c.get("raw_code") and OBD_CODE_PATTERN.match(str(c.get("raw_code")))}
    candidates.extend(
        _extract_multicolumn_and_wrapped(
            text,
            source_document,
            brand,
            seen_spn_fmi,
            seen_obd_so_far,
            seen_mid_pid,
        )
    )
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
    entries = [normalize_index_entry(e) for e in entries]
    extracted_paths = [
        e for e in entries
        if e.get("extraction_status") == EXTRACTION_STATUS_EXTRACTED and e.get("extracted_text_path")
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
        entry["candidate_count"] = len(candidates)

        if dry_run:
            LOG.info("  [dry-run] %s -> %d candidates", stem, len(candidates))
            continue

        out_path = out_dir / f"{stem}_candidates.json"
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(candidates, f, indent=2, ensure_ascii=False)
        LOG.debug("Wrote %s (%d candidates)", out_path.name, len(candidates))

    if not dry_run and entries:
        save_index(data_root, brand_slug, entries)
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
