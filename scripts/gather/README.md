# Gather — Multi-brand truck document pipeline

Foundation for a **local document intelligence pipeline** that collects and processes public truck documentation from multiple brands.

## Supported brands (configuration ready)

- **Volvo**
- **Freightliner**
- **Kenworth**
- **Peterbilt**
- **International**

## Pipeline stages (future)

| Stage | Purpose |
|-------|--------|
| **1. Discover** | Find public documents from allowed domains (seed URLs + crawl rules). |
| **2. Download** | Fetch PDFs and useful HTML pages to local storage. |
| **3. Store metadata** | Persist source URL, brand, path, checksum, timestamps. |
| **4. Classify** | Assign document type (manual, manual section, bulletin, etc.). |
| **5. Extract** | Derive candidate diagnostic knowledge (DTCs, procedures, parts). |
| **6. Import packs** | Produce reviewed bundles for import into downstream systems. |

Only the **architecture and shared config/models** are implemented here; no crawling or scraping logic yet.

## Layout

```
scripts/gather/
├── __init__.py       # Package exports
├── config.py        # Brands, seed URLs, allowed domains, storage paths, crawl rules
├── models.py        # BrandId, BrandConfig, DocumentMetadata, CrawlRule (dataclasses)
├── utils.py         # Helpers: normalize_domain, url_to_safe_path, ensure_dir
├── discover_docs.py # Multi-brand document discovery crawler (CLI)
└── README.md        # This file
```

Config drives everything. Each brand in the registry has:

- **display_name**, **slug** — human name and URL-safe id
- **seed_urls** — official / high-trust entry URLs
- **allowed_domains** — only these domains are crawled
- **storage_folder** — `data/gather/<slug>/`
- **crawl_rule** — max_depth, delay, schemes, optional path include/exclude
- **preferred_document_patterns** — path/filename substrings to prefer (e.g. `manual`, `.pdf`)
- **blocked_path_patterns** — path substrings to skip (e.g. `/login`, `/cart`)
- **blocked_keywords** — URL/path keywords that cause skip (e.g. `login`, `subscribe`)

## Data directory (default)

```
data/
├── doc_index/           # Discovery output (do not edit by hand)
│   ├── volvo_discovered.json
│   ├── volvo_crawl_state.json
│   └── ... (per-brand)
└── gather/
    ├── volvo/
    ├── freightliner/
    ├── kenworth/
    ├── peterbilt/
    └── international/
```

Override via `load_config(data_root=Path("..."))` or `--data-root` for the discovery script.

---

## Running discovery

The **discover** stage is implemented in `discover_docs.py`. It crawls configured seed URLs for each brand, stays within allowed domains, avoids blocked paths/keywords, and writes discovered document metadata to `data/doc_index/`.

**From project root** (with `PYTHONPATH` including the project root):

```bash
# Discover for one brand (e.g. Volvo)
python -m scripts.gather.discover_docs --brand volvo

# Discover for all brands
python -m scripts.gather.discover_docs --all-brands

# Limit pages per brand (for testing)
python -m scripts.gather.discover_docs --all-brands --max-pages 50

# Custom data directory
python -m scripts.gather.discover_docs --brand freightliner --data-root ./my_data

# Dry run (no HTTP requests, no writes)
python -m scripts.gather.discover_docs --all-brands --dry-run

# Verbose (DEBUG) logging
python -m scripts.gather.discover_docs --brand volvo -v
```

Discovery is **resumable**: already-visited URLs and the document index are stored under `data/doc_index/`. Re-run the same brand to continue crawling and merge new discoveries into the index. Index fields: `brand`, `source_url`, `discovered_url`, `title`, `content_type_guess`, `discovered_from`, `status`.

## Usage (architecture only)

From project root (with `PYTHONPATH` including project root, e.g. `PYTHONPATH=.`):

```python
from scripts.gather import load_config, get_brand_config, get_brand_by_slug, list_brands, BrandId

config = load_config()
volvo = get_brand_config(BrandId.VOLVO)
# or by slug:
volvo = get_brand_by_slug("volvo")
# all brands:
for brand in list_brands():
    print(brand.display_name, brand.slug, brand.seed_urls)
```

Future stages will:

- **Discover**: Use `BrandConfig.seed_urls`, `allowed_domains`, and `crawl_rule` to enumerate candidate URLs.
- **Download**: Save files under `storage_folder` (e.g. using `utils.url_to_safe_path`, `ensure_dir`).
- **Metadata**: Build and persist `DocumentMetadata` (and optionally store in a small DB or JSON index).
- **Classify / Extract / Import**: Read from the same storage and metadata; no changes required to this config/model layer.

## Adding a new brand

1. **models.py** — Add a new value to the `BrandId` enum (e.g. `NEWBRAND = "newbrand"`).
2. **config.py** — Add a `BrandConfig` entry to the `BRANDS` dict with:
   - `brand_id`, `display_name`, `slug` (usually same as enum value)
   - `seed_urls` — official document/support URLs
   - `allowed_domains` — trusted domains only
   - `storage_folder=GATHER_ROOT / "newbrand"`
   - `crawl_rule=DEFAULT_CRAWL_RULE` (or a custom `CrawlRule`)
   - `preferred_document_patterns` — e.g. `("manual", "service", ".pdf")`
   - `blocked_path_patterns=DEFAULT_BLOCKED_PATH_PATTERNS` (or extend)
   - `blocked_keywords=DEFAULT_BLOCKED_KEYWORDS` (or extend)

No changes to app runtime code outside `scripts/gather/` are required; `list_brands()` and `get_brand_by_slug()` will include the new brand automatically.
