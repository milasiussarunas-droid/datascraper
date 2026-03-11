"""
Shared configuration for the multi-brand document pipeline.

Defines brands, seed URLs, allowed domains, storage folders, and crawl rules.
Add new brands by extending BRANDS and ensuring storage paths exist.
"""

from pathlib import Path
from typing import Optional

from scripts.gather.models import BrandConfig, BrandId, CrawlRule

# ---------------------------------------------------------------------------
# Base paths (relative to project root or overridable via env)
# ---------------------------------------------------------------------------
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_ROOT = PROJECT_ROOT / "data"
GATHER_ROOT = DATA_ROOT / "gather"

# Default crawl constraints (can be overridden per brand)
DEFAULT_CRAWL_RULE = CrawlRule(
    max_depth=3,
    follow_redirects=True,
    respect_robots_txt=True,
    allowed_schemes=("https", "http"),
    path_include_pattern=None,
    path_exclude_pattern=None,
    request_delay_seconds=1.0,
    max_pages_per_run=None,
    user_agent=None,
)

# Shared blocked patterns/keywords for all brands (no login, cart, etc.)
DEFAULT_BLOCKED_PATH_PATTERNS = (
    "/login",
    "/signin",
    "/cart",
    "/checkout",
    "/newsletter",
    "/subscribe",
    "/account",
    "/api/",
)
DEFAULT_BLOCKED_KEYWORDS = (
    "login",
    "logout",
    "signup",
    "subscribe",
    "unsubscribe",
    "checkout",
    "cart",
)

# ---------------------------------------------------------------------------
# Brand config registry (public official / high-trust sources only)
# ---------------------------------------------------------------------------
BRANDS: dict[BrandId, BrandConfig] = {
    BrandId.VOLVO: BrandConfig(
        brand_id=BrandId.VOLVO,
        display_name="Volvo Trucks",
        slug="volvo",
        seed_urls=(
            # Document hubs (Volvo Trucks USA – body builder / wiring)
            "https://www.volvotrucks.us/parts-and-services/services/body-builder-support/",
            "https://www.volvotrucks.us/parts-and-services/services/body-builder-support/wiring-diagrams/",
            # Direct PDFs (body builder, wiring)
            "https://www.volvotrucks.us/media/vtna/files/shared/body-builder/wiring-diagrams/volvo-23986311041w.pdf",
            "https://www.volvotrucks.us/media/vtna/files/shared/body-builder/manuals/2025/new-vnl-wiring-schematics.pdf",
            "https://www.volvotrucks.us/media/vtna/files/shared/body-builder/manuals/2025/vnr-electric-final.pdf",
            "https://www.volvotrucks.us/media/vtna/files/shared/body-builder/wiring-diagrams/dec-2020-p6605-22622040061w.pdf",
            # Diagnostic/ECU-focused body builder sections (electrical, control units).
            # section-3 and maint-1567837 (VECU5) improve rare-code coverage: P1B72, D13 OBD, Premium Tech Tool parameters.
            "https://www.volvotrucks.us/media/vtna/files/shared/body-builder/manuals/2025/section-2.pdf",
            "https://www.volvotrucks.us/media/vtna/files/shared/body-builder/manuals/2025/section-3-electrical-electronic-control-unit.pdf",
            "https://www.volvotrucks.us/media/vtna/files/shared/body-builder/manuals/2024/all-new-vnl-body-builder-manual/all-new-vnl-section-3.pdf",
            "https://www.volvotrucks.us/media/vtna/files/shared/body-builder/manuals/2023/maint-1567837-volvo-section-3-vecu5-updates.pdf",
            # NHTSA Volvo recall / service bulletin PDFs
            "https://static.nhtsa.gov/odi/rcl/2024/RCRIT-24V396-7191.pdf",
            "https://static.nhtsa.gov/odi/rcl/2023/RCRIT-23V511-4407.pdf",
            # Targeted rare-code: 2024 section-2 (electrical/parameters), complements section-3
            "https://www.volvotrucks.us/media/vtna/files/shared/body-builder/manuals/2024/all-new-vnl-body-builder-manual/all-new-vnl-section-2.pdf",
            # Targeted weak-query coverage: Section 9 PTO (electrical/connectors; helps intermittent electrical), NHTSA TSB (codes/troubleshooting), recall
            "https://www.volvotrucks.us/media/vtna/files/shared/body-builder/manuals/2025/section-9-power-take-off-pto.pdf",
            "https://static.nhtsa.gov/odi/tsbs/2024/MC-11002824-0001.pdf",
            "https://static.nhtsa.gov/odi/rcl/2025/RCRIT-25V214-6481.pdf",
            # Genuinely new seeds (verified not in index): 2026 OEM electrical/PTO, NHTSA recall
            "https://www.volvotrucks.us/media/vtna/files/shared/body-builder/manuals/2026/volvo-section-3-electrical-wiring-and-connections-approved.pdf",
            "https://www.volvotrucks.us/media/vtna/files/shared/body-builder/manuals/2026/volvo-section-9-pto-approved.pdf",
            "https://static.nhtsa.gov/odi/rcl/2025/RCRIT-25V520-9341.pdf",
            # Surgical exact-code/D13/SPN-FMI pass: 2026 Engine (D13, OBD), Transmission (MID/PID), Brake (SPN)
            "https://www.volvotrucks.us/media/vtna/files/shared/body-builder/manuals/2026/volvo-section-2-engine-approved.pdf",
            "https://www.volvotrucks.us/media/vtna/files/shared/body-builder/manuals/2026/volvo-section-4-transmission-approved.pdf",
            "https://www.volvotrucks.us/media/vtna/files/shared/body-builder/manuals/2026/volvo-section-5-brake-approved.pdf",
        ),
        allowed_domains=(
            "volvotrucks.com",
            "volvogroup.com",
            "volvotrucks.us",
            "nhtsa.gov",
        ),
        storage_folder=GATHER_ROOT / "volvo",
        crawl_rule=DEFAULT_CRAWL_RULE,
        preferred_document_patterns=(
            "manual",
            "service",
            "workshop",
            "technical",
            "bulletins",
            "wiring",
            "body",
            ".pdf",
        ),
        blocked_path_patterns=DEFAULT_BLOCKED_PATH_PATTERNS,
        blocked_keywords=DEFAULT_BLOCKED_KEYWORDS,
    ),
    BrandId.FREIGHTLINER: BrandConfig(
        brand_id=BrandId.FREIGHTLINER,
        display_name="Freightliner",
        slug="freightliner",
        seed_urls=(
            "https://www.freightliner.com/",
            "https://www.freightliner.com/trucks/",
            "https://www.freightliner.com/support/",
            "https://www.freightliner.com/support/owner-resources/",
        ),
        allowed_domains=(
            "freightliner.com",
            "dtna.com",
        ),
        storage_folder=GATHER_ROOT / "freightliner",
        crawl_rule=DEFAULT_CRAWL_RULE,
        preferred_document_patterns=(
            "manual",
            "service",
            "technical",
            "bulletins",
            "wiring",
            ".pdf",
        ),
        blocked_path_patterns=DEFAULT_BLOCKED_PATH_PATTERNS,
        blocked_keywords=DEFAULT_BLOCKED_KEYWORDS,
    ),
    BrandId.KENWORTH: BrandConfig(
        brand_id=BrandId.KENWORTH,
        display_name="Kenworth",
        slug="kenworth",
        seed_urls=(
            "https://www.kenworth.com/",
            "https://www.kenworth.com/trucks/",
            "https://www.kenworth.com/support/",
            "https://www.kenworth.com/support/owner-resources/",
        ),
        allowed_domains=(
            "kenworth.com",
            "paccar.com",
        ),
        storage_folder=GATHER_ROOT / "kenworth",
        crawl_rule=DEFAULT_CRAWL_RULE,
        preferred_document_patterns=(
            "manual",
            "service",
            "technical",
            "bulletins",
            "wiring",
            ".pdf",
        ),
        blocked_path_patterns=DEFAULT_BLOCKED_PATH_PATTERNS,
        blocked_keywords=DEFAULT_BLOCKED_KEYWORDS,
    ),
    BrandId.PETERBILT: BrandConfig(
        brand_id=BrandId.PETERBILT,
        display_name="Peterbilt",
        slug="peterbilt",
        seed_urls=(
            "https://www.peterbilt.com/",
            "https://www.peterbilt.com/trucks/",
            "https://www.peterbilt.com/support/",
            "https://www.peterbilt.com/support/owner-resources/",
        ),
        allowed_domains=(
            "peterbilt.com",
            "paccar.com",
        ),
        storage_folder=GATHER_ROOT / "peterbilt",
        crawl_rule=DEFAULT_CRAWL_RULE,
        preferred_document_patterns=(
            "manual",
            "service",
            "technical",
            "bulletins",
            "wiring",
            ".pdf",
        ),
        blocked_path_patterns=DEFAULT_BLOCKED_PATH_PATTERNS,
        blocked_keywords=DEFAULT_BLOCKED_KEYWORDS,
    ),
    BrandId.INTERNATIONAL: BrandConfig(
        brand_id=BrandId.INTERNATIONAL,
        display_name="International Trucks",
        slug="international",
        seed_urls=(
            "https://www.internationaltrucks.com/",
            "https://www.internationaltrucks.com/trucks",
            "https://www.internationaltrucks.com/support",
            "https://www.internationaltrucks.com/owner-resources",
        ),
        allowed_domains=(
            "internationaltrucks.com",
            "navistar.com",
        ),
        storage_folder=GATHER_ROOT / "international",
        crawl_rule=DEFAULT_CRAWL_RULE,
        preferred_document_patterns=(
            "manual",
            "service",
            "technical",
            "bulletins",
            "wiring",
            ".pdf",
        ),
        blocked_path_patterns=DEFAULT_BLOCKED_PATH_PATTERNS,
        blocked_keywords=DEFAULT_BLOCKED_KEYWORDS,
    ),
}


def load_config(
    data_root: Optional[Path] = None,
) -> dict[BrandId, BrandConfig]:
    """
    Load pipeline config. Optionally override data root for storage paths.
    Returns the BRANDS map with storage_folder paths resolved.
    """
    root = data_root or DATA_ROOT
    gather_root = root / "gather"
    result: dict[BrandId, BrandConfig] = {}
    for bid, cfg in BRANDS.items():
        # Rebase storage_folder if custom data root provided
        if data_root is not None:
            rel = cfg.storage_folder.relative_to(GATHER_ROOT)
            storage_folder = gather_root / rel
        else:
            storage_folder = cfg.storage_folder
        result[bid] = BrandConfig(
            brand_id=cfg.brand_id,
            display_name=cfg.display_name,
            slug=cfg.slug,
            seed_urls=cfg.seed_urls,
            allowed_domains=cfg.allowed_domains,
            storage_folder=storage_folder,
            crawl_rule=cfg.crawl_rule,
            preferred_document_patterns=cfg.preferred_document_patterns,
            blocked_path_patterns=cfg.blocked_path_patterns,
            blocked_keywords=cfg.blocked_keywords,
        )
    return result


def get_brand_config(brand_id: BrandId) -> BrandConfig:
    """Return config for a single brand by BrandId."""
    cfg = BRANDS.get(brand_id)
    if cfg is None:
        raise KeyError(f"Unknown brand: {brand_id}")
    return cfg


def get_brand_by_slug(slug: str) -> BrandConfig:
    """Return config for a single brand by slug (registry lookup)."""
    s = slug.lower().strip()
    for cfg in BRANDS.values():
        if cfg.slug == s:
            return cfg
    raise KeyError(f"No brand with slug: {slug!r}")


def list_brands() -> tuple[BrandConfig, ...]:
    """Return all registered brand configs (stable order)."""
    return tuple(BRANDS[bid] for bid in BrandId)
