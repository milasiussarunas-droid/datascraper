"""
Shared utilities for the document intelligence pipeline.

Minimal helpers for paths, URLs, and I/O. No scraping logic.
"""

import hashlib
import re
from pathlib import Path
from urllib.parse import urlparse


def normalize_domain(url_or_domain: str) -> str:
    """
    Extract and normalize a domain from a URL or return the string lowercased.
    """
    s = url_or_domain.strip().lower()
    if "://" in s:
        parsed = urlparse(s)
        host = parsed.netloc or s
    else:
        host = s
    # Remove trailing port
    if ":" in host:
        host = host.split(":")[0]
    return host


def url_to_safe_path(url: str, base_dir: Path, max_segments: int = 8) -> Path:
    """
    Map a URL to a safe filesystem path under base_dir.
    Uses path components and a hash to avoid collisions and overly long paths.
    """
    parsed = urlparse(url)
    path = parsed.path or "/"
    # Build a safe relative path: strip leading slash, take segments
    segments = [p for p in path.split("/") if p and not p.startswith(".")][:max_segments]
    if not segments:
        segments = ["index"]
    name = "_".join(segments)
    # Sanitize
    name = re.sub(r"[^\w\-.]", "_", name)
    if len(name) > 200:
        name = name[:200]
    # Add short hash to reduce collision risk
    h = hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]
    return base_dir / f"{name}_{h}"


def ensure_dir(path: Path) -> Path:
    """Create directory (and parents) if it does not exist. Return path."""
    path.mkdir(parents=True, exist_ok=True)
    return path
