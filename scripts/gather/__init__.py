"""
Multi-brand public truck document collection pipeline.

Supports: Volvo, Freightliner, Kenworth, Peterbilt, International.
Stages: discover → download → store metadata → classify → extract → import packs.
"""

from scripts.gather.config import (
    get_brand_by_slug,
    get_brand_config,
    list_brands,
    load_config,
)
from scripts.gather.models import BrandConfig, BrandId, CrawlRule, DocumentMetadata

__all__ = [
    "get_brand_by_slug",
    "get_brand_config",
    "list_brands",
    "load_config",
    "BrandConfig",
    "BrandId",
    "CrawlRule",
    "DocumentMetadata",
]
