"""
Shared data models for the document intelligence pipeline.

Typed dataclasses for brands, documents, crawl rules, and future stages.
"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Optional


class BrandId(str, Enum):
    """Supported truck brands."""

    VOLVO = "volvo"
    FREIGHTLINER = "freightliner"
    KENWORTH = "kenworth"
    PETERBILT = "peterbilt"
    INTERNATIONAL = "international"


@dataclass(frozen=True)
class CrawlRule:
    """Rules and constraints for discovering and crawling allowed resources."""

    max_depth: int = 3
    follow_redirects: bool = True
    respect_robots_txt: bool = True
    allowed_schemes: tuple[str, ...] = ("https", "http")
    # Optional: regex or glob patterns for URL path inclusion/exclusion
    path_include_pattern: Optional[str] = None
    path_exclude_pattern: Optional[str] = None
    # Basic crawler constraints
    request_delay_seconds: float = 1.0
    max_pages_per_run: Optional[int] = None  # None = no limit
    user_agent: Optional[str] = None  # None = use default


@dataclass
class DocumentMetadata:
    """Metadata for a discovered or downloaded document."""

    source_url: str
    brand_id: BrandId
    local_path: Optional[Path] = None
    content_type: Optional[str] = None
    discovered_at: Optional[datetime] = None
    downloaded_at: Optional[datetime] = None
    file_size_bytes: Optional[int] = None
    # For future classification and extraction stages
    doc_type: Optional[str] = None
    title: Optional[str] = None
    checksum: Optional[str] = None
    extra: dict = field(default_factory=dict)

    def to_storage_dict(self) -> dict:
        """Serialize for storage (e.g. JSON)."""
        return {
            "source_url": self.source_url,
            "brand_id": self.brand_id.value,
            "local_path": str(self.local_path) if self.local_path else None,
            "content_type": self.content_type,
            "discovered_at": self.discovered_at.isoformat() if self.discovered_at else None,
            "downloaded_at": self.downloaded_at.isoformat() if self.downloaded_at else None,
            "file_size_bytes": self.file_size_bytes,
            "doc_type": self.doc_type,
            "title": self.title,
            "checksum": self.checksum,
            "extra": self.extra,
        }


@dataclass
class BrandConfig:
    """
    Per-brand configuration: name, slug, domains, seeds, document patterns,
    blocked paths/keywords, storage, and crawl rules.
    """

    brand_id: BrandId
    display_name: str
    slug: str
    seed_urls: tuple[str, ...]
    allowed_domains: tuple[str, ...]
    storage_folder: Path
    crawl_rule: CrawlRule
    # Preferred URL path or filename patterns (e.g. /manuals/, .pdf, service-bulletin)
    preferred_document_patterns: tuple[str, ...] = ()
    # Path substrings or patterns to skip (e.g. /login, /cart, /newsletter)
    blocked_path_patterns: tuple[str, ...] = ()
    # Keywords in URL or path that cause skip (e.g. login, checkout, subscribe)
    blocked_keywords: tuple[str, ...] = ()

    def is_domain_allowed(self, domain: str) -> bool:
        """Check if a domain is in the allowed list (case-insensitive)."""
        d = domain.lower().strip()
        return any(d == a.lower() or d.endswith("." + a.lower()) for a in self.allowed_domains)
