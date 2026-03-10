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
            "https://www.volvotrucks.com/en-truck/",
            "https://www.volvotrucks.com/en-truck/services-and-support/",
        ),
        allowed_domains=(
            "volvotrucks.com",
            "volvogroup.com",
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
