"""
Shared data models for the document intelligence pipeline.

Typed dataclasses for brands, documents, crawl rules, and future stages.
Document index entries are stored as JSON-friendly dicts; see DOC_INDEX_ENTRY_KEYS
and DocumentMetadata for the canonical schema.
"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Optional

# ---------------------------------------------------------------------------
# Canonical document index entry keys (JSON-friendly, consistent across pipeline)
# ---------------------------------------------------------------------------
DOC_INDEX_ENTRY_KEYS = (
    "brand",
    "source_domain",
    "seed_url",
    "source_url",
    "discovered_url",
    "download_status",
    "local_file_path",
    "checksum",
    "doc_type",
    "classification_reason",
    "extraction_status",
    "extracted_text_path",
    "candidate_count",
    "review_queue_status",
    "import_pack_status",
    "discovered_at",
    "downloaded_at",
    "classified_at",
    "extracted_at",
    "title",
    "content_type",
    "content_type_guess",
    "file_size",
    "discovered_from",
    "status",
    "notes",
    "download_error",
    "extraction_error",
    "extraction_page_count",
)

# Download / extraction / queue status values (for consistency)
DOWNLOAD_STATUS_PENDING = "pending"
DOWNLOAD_STATUS_DOWNLOADED = "downloaded"
DOWNLOAD_STATUS_FAILED = "failed"
EXTRACTION_STATUS_PENDING = "pending"
EXTRACTION_STATUS_EXTRACTED = "extracted"
EXTRACTION_STATUS_FAILED = "failed"
EXTRACTION_STATUS_SKIPPED = "skipped"
REVIEW_QUEUE_STATUS_PENDING = "pending"
REVIEW_QUEUE_STATUS_CONTRIBUTED = "contributed"
REVIEW_QUEUE_STATUS_NOT_CONTRIBUTED = "not_contributed"
IMPORT_PACK_STATUS_PENDING = "pending"
IMPORT_PACK_STATUS_INCLUDED = "included"
IMPORT_PACK_STATUS_NOT_INCLUDED = "not_included"


def doc_index_entry_defaults() -> dict[str, Any]:
    """Return a dict of canonical keys with None values (JSON-friendly empty entry)."""
    return {k: None for k in DOC_INDEX_ENTRY_KEYS}


def normalize_index_entry(entry: dict) -> dict:
    """Ensure entry has all canonical keys (missing keys set to None). Preserves existing values and extra keys (e.g. source_query, discovery_trust_score)."""
    defaults = doc_index_entry_defaults()
    out = {**defaults, **entry}
    # Backward compat: discovered_url may be missing in old index (use source_url)
    if not out.get("discovered_url") and out.get("source_url"):
        out["discovered_url"] = entry.get("source_url")
    return out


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
    """
    Metadata for a discovered or downloaded document.
    Aligns with the canonical document index JSON schema (DOC_INDEX_ENTRY_KEYS).
    """

    source_url: str
    brand_id: BrandId
    local_path: Optional[Path] = None
    content_type: Optional[str] = None
    discovered_at: Optional[datetime] = None
    downloaded_at: Optional[datetime] = None
    file_size_bytes: Optional[int] = None
    doc_type: Optional[str] = None
    title: Optional[str] = None
    checksum: Optional[str] = None
    extra: dict = field(default_factory=dict)
    # Canonical index fields (brand/slug, domain, seed, discovered URL, statuses)
    brand: Optional[str] = None
    source_domain: Optional[str] = None
    seed_url: Optional[str] = None
    discovered_url: Optional[str] = None
    download_status: Optional[str] = None
    classification_reason: Optional[str] = None
    extraction_status: Optional[str] = None
    extracted_text_path: Optional[str] = None
    candidate_count: Optional[int] = None
    review_queue_status: Optional[str] = None
    import_pack_status: Optional[str] = None
    classified_at: Optional[datetime] = None
    extracted_at: Optional[datetime] = None
    content_type_guess: Optional[str] = None
    file_size: Optional[int] = None
    discovered_from: Optional[str] = None
    status: Optional[str] = None
    notes: Optional[str] = None
    download_error: Optional[str] = None
    extraction_error: Optional[str] = None
    extraction_page_count: Optional[int] = None

    def to_storage_dict(self) -> dict:
        """Serialize for storage (JSON-friendly, canonical keys)."""
        def _iso(d: Optional[datetime]) -> Optional[str]:
            return d.isoformat() if d else None

        return {
            "brand": self.brand,
            "source_domain": self.source_domain,
            "seed_url": self.seed_url,
            "source_url": self.source_url,
            "discovered_url": self.discovered_url or self.source_url,
            "download_status": self.download_status,
            "local_file_path": str(self.local_path).replace("\\", "/") if self.local_path else None,
            "checksum": self.checksum,
            "doc_type": self.doc_type,
            "classification_reason": self.classification_reason,
            "extraction_status": self.extraction_status,
            "extracted_text_path": self.extracted_text_path,
            "candidate_count": self.candidate_count,
            "review_queue_status": self.review_queue_status,
            "import_pack_status": self.import_pack_status,
            "discovered_at": _iso(self.discovered_at),
            "downloaded_at": _iso(self.downloaded_at),
            "classified_at": _iso(self.classified_at),
            "extracted_at": _iso(self.extracted_at),
            "title": self.title,
            "content_type": self.content_type,
            "content_type_guess": self.content_type_guess,
            "file_size": self.file_size or self.file_size_bytes,
            "discovered_from": self.discovered_from,
            "status": self.status,
            "notes": self.notes,
            "download_error": self.download_error,
            "extraction_error": self.extraction_error,
            "extraction_page_count": self.extraction_page_count,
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
