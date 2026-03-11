"""
Brand-specific heuristics layer for the truck document collection tool.

Centralizes per-brand rules: module aliases, code display patterns, preferred
document categories, likely junk patterns, and subsystem hints. Structured
and easy to extend; pipeline stages can import from here instead of
embedding brand logic elsewhere.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

# ---------------------------------------------------------------------------
# Per-brand heuristics (extend by adding keys or new brands)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class BrandHeuristics:
    """Per-brand rules. All sequences are immutable for safe reuse."""

    slug: str
    # Map shorthand module codes to preferred display or canonical form
    module_aliases: tuple[tuple[str, str], ...] = ()
    # Code display: pattern name -> format string (e.g. spn_fmi -> "SPN %s FMI %s")
    code_display_patterns: tuple[tuple[str, str], ...] = ()
    # Document categories to prefer when ranking or filtering (order = preference)
    preferred_doc_categories: tuple[str, ...] = ()
    # URL/path/text substrings that likely indicate junk for this brand
    likely_junk_patterns: tuple[str, ...] = ()
    # Subsystem keyword -> display or canonical subsystem name
    subsystem_hints: tuple[tuple[str, str], ...] = ()


def _alias_pairs(*pairs: tuple[str, str]) -> tuple[tuple[str, str], ...]:
    return pairs


def _display_pairs(*pairs: tuple[str, str]) -> tuple[tuple[str, str], ...]:
    return pairs


def _subsystem_pairs(*pairs: tuple[str, str]) -> tuple[tuple[str, str], ...]:
    return pairs


# Default display patterns (shared); brands can override
DEFAULT_SPN_FMI = ("spn_fmi", "SPN %s FMI %s")
DEFAULT_SPN_ONLY = ("spn_only", "SPN %s")
DEFAULT_MID_PID_FMI = ("mid_pid_fmi", "MID %s PID %s FMI %s")
DEFAULT_OBD = ("obd", "%s")

# Registry: slug -> BrandHeuristics
BRAND_HEURISTICS: dict[str, BrandHeuristics] = {
    "volvo": BrandHeuristics(
        slug="volvo",
        module_aliases=_alias_pairs(
            ("ECM", "Engine Control Module"),
            ("VECU", "Vehicle Electronic Control Unit"),
            ("TECU", "Transmission ECU"),
            ("ABS", "Anti-lock Braking System"),
        ),
        code_display_patterns=_display_pairs(
            DEFAULT_SPN_FMI,
            DEFAULT_SPN_ONLY,
            DEFAULT_OBD,
        ),
        preferred_doc_categories=(
            "dtc_fault_codes",
            "diagnostic_software",
            "electrical_ecu_manual",
            "service_bulletin",
            "recall",
            "manual",
            "wiring_diagram",
            "wiring",
            "body_builder_manual",
            "body_builder",
        ),
        likely_junk_patterns=(
            "/dealer",
            "/login",
            "newsletter",
            "promo",
            "configurator",
        ),
        subsystem_hints=_subsystem_pairs(
            ("aftertreatment", "Aftertreatment"),
            ("def", "DEF/SCR"),
            ("dpf", "DPF"),
            ("adblue", "AdBlue/DEF"),
        ),
    ),
    "freightliner": BrandHeuristics(
        slug="freightliner",
        module_aliases=_alias_pairs(
            ("ECM", "Engine Control Module"),
            ("TCM", "Transmission Control Module"),
            ("ABS", "Anti-lock Braking System"),
            ("BCM", "Body Control Module"),
            ("DDEC", "Detroit Diesel Electronic Control"),
        ),
        code_display_patterns=_display_pairs(
            DEFAULT_SPN_FMI,
            DEFAULT_SPN_ONLY,
            DEFAULT_MID_PID_FMI,
            DEFAULT_OBD,
        ),
        preferred_doc_categories=(
            "dtc_fault_codes",
            "diagnostic_software",
            "service_bulletin",
            "manual",
            "wiring",
        ),
        likely_junk_patterns=(
            "/dealer",
            "/login",
            "build-and-price",
            "configurator",
        ),
        subsystem_hints=_subsystem_pairs(
            ("detroit", "Engine/Detroit"),
            ("aftertreatment", "Aftertreatment"),
            ("safety", "Safety"),
        ),
    ),
    "kenworth": BrandHeuristics(
        slug="kenworth",
        module_aliases=_alias_pairs(
            ("ECM", "Engine Control Module"),
            ("TCM", "Transmission Control Module"),
            ("PCM", "Powertrain Control Module"),
            ("ABS", "Anti-lock Braking System"),
        ),
        code_display_patterns=_display_pairs(
            DEFAULT_SPN_FMI,
            DEFAULT_SPN_ONLY,
            DEFAULT_MID_PID_FMI,
            DEFAULT_OBD,
        ),
        preferred_doc_categories=(
            "dtc_fault_codes",
            "diagnostic_software",
            "service_bulletin",
            "manual",
            "body_builder",
        ),
        likely_junk_patterns=(
            "/dealer",
            "/login",
            "configurator",
            "build-your",
        ),
        subsystem_hints=_subsystem_pairs(
            ("paccar", "PACCAR"),
            ("mx", "PACCAR MX Engine"),
            ("aftertreatment", "Aftertreatment"),
        ),
    ),
    "peterbilt": BrandHeuristics(
        slug="peterbilt",
        module_aliases=_alias_pairs(
            ("ECM", "Engine Control Module"),
            ("TCM", "Transmission Control Module"),
            ("PCM", "Powertrain Control Module"),
            ("ABS", "Anti-lock Braking System"),
        ),
        code_display_patterns=_display_pairs(
            DEFAULT_SPN_FMI,
            DEFAULT_SPN_ONLY,
            DEFAULT_MID_PID_FMI,
            DEFAULT_OBD,
        ),
        preferred_doc_categories=(
            "dtc_fault_codes",
            "diagnostic_software",
            "service_bulletin",
            "manual",
            "body_builder",
        ),
        likely_junk_patterns=(
            "/dealer",
            "/login",
            "configurator",
            "build-your",
        ),
        subsystem_hints=_subsystem_pairs(
            ("paccar", "PACCAR"),
            ("mx", "PACCAR MX Engine"),
            ("aftertreatment", "Aftertreatment"),
        ),
    ),
    "international": BrandHeuristics(
        slug="international",
        module_aliases=_alias_pairs(
            ("ECM", "Engine Control Module"),
            ("TCM", "Transmission Control Module"),
            ("VECU", "Vehicle ECU"),
            ("ABS", "Anti-lock Braking System"),
            ("BCM", "Body Control Module"),
        ),
        code_display_patterns=_display_pairs(
            DEFAULT_SPN_FMI,
            DEFAULT_SPN_ONLY,
            DEFAULT_MID_PID_FMI,
            DEFAULT_OBD,
        ),
        preferred_doc_categories=(
            "dtc_fault_codes",
            "diagnostic_software",
            "service_bulletin",
            "manual",
            "wiring",
        ),
        likely_junk_patterns=(
            "/dealer",
            "/login",
            "configurator",
            "build",
        ),
        subsystem_hints=_subsystem_pairs(
            ("navistar", "Navistar"),
            ("aftertreatment", "Aftertreatment"),
            ("maxxforce", "MaxxForce Engine"),
        ),
    ),
}


def get_brand_heuristics(slug: str) -> BrandHeuristics:
    """Return heuristics for a brand. Falls back to empty heuristics for unknown slug."""
    s = (slug or "").lower().strip()
    return BRAND_HEURISTICS.get(s, BrandHeuristics(slug=s))


def get_module_display(brand_slug: str, module_code: str) -> Optional[str]:
    """Resolve module code to preferred display name for the brand, or None."""
    h = get_brand_heuristics(brand_slug)
    code_upper = (module_code or "").strip().upper()
    for alias, display in h.module_aliases:
        if alias.upper() == code_upper:
            return display
    return None


def get_code_display_format(brand_slug: str, pattern_name: str) -> Optional[str]:
    """Return format string for the code pattern (e.g. 'SPN %s FMI %s'), or None."""
    h = get_brand_heuristics(brand_slug)
    for name, fmt in h.code_display_patterns:
        if name == pattern_name:
            return fmt
    return None


def format_display_code(brand_slug: str, pattern_name: str, *parts: str) -> str:
    """Format a fault code for display using brand rules, or fallback to parts joined."""
    fmt = get_code_display_format(brand_slug, pattern_name)
    if fmt and parts:
        try:
            return fmt % parts
        except (TypeError, ValueError):
            pass
    return " ".join(str(p) for p in parts if p)


def is_likely_junk(brand_slug: str, text: str) -> bool:
    """True if text matches any of the brand's likely junk patterns (case-insensitive)."""
    if not text:
        return False
    h = get_brand_heuristics(brand_slug)
    t = text.lower()
    return any(p.lower() in t for p in h.likely_junk_patterns)


def get_subsystem_display(brand_slug: str, keyword: str) -> Optional[str]:
    """Resolve subsystem keyword to preferred display name for the brand, or None."""
    h = get_brand_heuristics(brand_slug)
    k = (keyword or "").strip().lower()
    for kw, display in h.subsystem_hints:
        if kw.lower() == k:
            return display
    return None


def preferred_doc_categories(brand_slug: str) -> tuple[str, ...]:
    """Return preferred document categories for the brand (order = preference)."""
    return get_brand_heuristics(brand_slug).preferred_doc_categories


# Terms that boost diagnostic relevance when present in doc title/URL/filename (per brand)
DIAGNOSTIC_BOOST_TERMS: dict[str, tuple[str, ...]] = {
    "volvo": (
        "electrical",
        "electronic control unit",
        "ecu",
        "vecu",
        "section 3",
        "section-3",
    ),
}


def get_diagnostic_doc_weight(brand_slug: str, entry: dict) -> int:
    """
    Return a non-negative weight for ranking docs by diagnostic value.
    Higher = better for diagnostic queries. Use in retrieval/sort so that
    electrical/ECU/section-3 docs rank above generic wiring/body-builder.
    """
    terms = DIAGNOSTIC_BOOST_TERMS.get((brand_slug or "").lower())
    if not terms:
        return 0
    parts: list[str] = []
    for key in ("title", "discovered_url", "source_url", "local_file_path"):
        val = entry.get(key)
        if val and isinstance(val, str):
            parts.append(val.lower())
    text = " ".join(parts)
    if not text:
        return 0
    weight = 0
    for term in terms:
        if term in text:
            weight += 10
    return min(weight, 50)
