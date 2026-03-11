# Truck document collection tool — operator guide

Collects public truck documentation from brand websites, extracts diagnostic candidates (DTCs, SPN/FMI, procedures), and produces reviewable import packs for a diagnostic knowledge base. All stages are script-driven; no app runtime changes required to run or extend the pipeline.

---

## Purpose

- **Discover** PDFs and document-like HTML from configured brand domains.
- **Download** them locally and track status, checksum, and path in a per-brand document index.
- **Classify** documents by type (manual, service bulletin, DTC list, wiring, etc.) using heuristics.
- **Extract** plain text from PDFs/HTML, then run deterministic extractors for diagnostic candidates (SPN/FMI, OBD codes, procedures).
- **Review** candidates into buckets: `likely_valid`, `needs_review`, `likely_junk`.
- **Build import packs** from approved candidates for downstream KB import (no direct DB write; output is JSON for audit and manual or automated import).

---

## Supported brands

| Brand          | Slug          | Domains (examples)     |
|----------------|---------------|------------------------|
| Volvo Trucks   | `volvo`       | volvotrucks.com, volvogroup.com |
| Freightliner   | `freightliner`| freightliner.com, dtna.com |
| Kenworth       | `kenworth`    | kenworth.com, paccar.com |
| Peterbilt      | `peterbilt`   | peterbilt.com, paccar.com |
| International  | `international` | internationaltrucks.com, navistar.com |

Configuration lives in `config.py`; add or change brands there (see [Adding new brands or seed sources](#adding-new-brands-or-seed-sources)).

---

## Pipeline stages

Run in this order. Each stage reads/writes the shared document index and stage-specific outputs.

| Stage               | Script                | What it does |
|---------------------|-----------------------|--------------|
| **discover**        | `discover_docs.py`     | Crawl seed URLs and allowed domains; add discovered document URLs to the index. |
| **download**        | `download_docs.py`    | Download each indexed document to `data/raw_docs/<brand>/`; update index with path, checksum, status. |
| **classify**        | `classify_docs.py`    | Assign `doc_type` (and reason) from title, URL, filename, optional content sample. |
| **extract_text**    | `extract_text.py`     | Extract plain text from PDFs/HTML into `data/extracted_candidates/<brand>/raw_text/`; set extraction status. |
| **extract_candidates** | `extract_candidates.py` | Run regex/heuristic extractors on text; write per-doc candidate JSON; set `candidate_count` on index. |
| **review_queue**    | `review_queue.py`     | Bucket candidates into likely_valid / needs_review / likely_junk; write queue JSON; set `review_queue_status` on index. |
| **build_import_pack** | `build_import_pack.py` | Map approved candidates to canonical import records; dedupe; write pack JSON; set `import_pack_status` on index. |

**Run full pipeline (all stages, one or all brands):**

```bash
# From project root (PYTHONPATH includes project root, e.g. PYTHONPATH=. or run from repo root)
python -m scripts.gather.run_pipeline --brand volvo
python -m scripts.gather.run_pipeline --all
```

**Run a single stage:**

```bash
python -m scripts.gather.run_pipeline --brand volvo --stage download
python -m scripts.gather.run_pipeline --all --stage extract_candidates
```

**Force re-download / re-extract:**

```bash
python -m scripts.gather.run_pipeline --brand volvo --force
```

Or run each script directly (see below and each script’s `--help`).

---

## Folder layout

```
data/
├── discovery/                    # Web-search discovery (Volvo)
│   ├── volvo_search_results.json
│   └── volvo_discovery_report.md
├── doc_index/                    # Document index (JSON per brand; do not edit by hand)
│   ├── volvo_discovered.json
│   ├── volvo_crawl_state.json
│   └── <slug>_discovered.json, <slug>_crawl_state.json
├── raw_docs/                     # Downloaded PDFs and HTML
│   └── <brand>/
├── extracted_candidates/         # Extracted text and candidate JSON
│   └── <brand>/
│       ├── raw_text/             # Plain text per document
│       └── candidates/           # <stem>_candidates.json per doc
├── review_queue/                 # Review buckets per brand
│   └── <brand>/
│       └── queue.json            # likely_valid, needs_review, likely_junk
└── import_packs/                 # Final packs for KB import
    └── <brand>/
        └── pack.json
```

Override data root with `--data-root` (e.g. `--data-root ./my_data`) on any script.

---

## How discovery works

- **Script:** `discover_docs.py`
- **Input:** Brand config (seed URLs, allowed domains, crawl rules) from `config.py`.
- **Process:** Starts from seed URLs, crawls same-domain links up to a max depth, respects `robots.txt` and a per-request delay. Any URL that is a PDF (or looks like a document) or an HTML page matching preferred path patterns is added to the index. Already-visited URLs and the index are stored under `data/doc_index/` so runs are resumable.
- **Output:** `data/doc_index/<slug>_discovered.json` (list of document entries with brand, source_domain, seed_url, discovered_url, discovered_at, download_status, etc.). Crawl state in `<slug>_crawl_state.json`.

**Commands:**

```bash
python -m scripts.gather.discover_docs --brand volvo
python -m scripts.gather.discover_docs --all-brands --max-pages 100
python -m scripts.gather.discover_docs --brand volvo --dry-run   # No HTTP, no writes
```

---

## Web-search discovery (Volvo)

- **Script:** `search_discovery.py`
- **Purpose:** Use search results as a discovery mechanism for public Volvo diagnostic URLs (PDFs, recalls, OEM pages, forum threads). Discovery only; ingestion uses the existing download → extract → candidate pipeline.
- **Providers:** Google (SerpAPI) is the **preferred** provider; DuckDuckGo/DDGS is used automatically as **fallback** when SerpAPI is unavailable, misconfigured, rate-limited, or returns 0 results.
- **Setup:**
  - **Google (preferred):** Set `SERPAPI_API_KEY` to your [SerpAPI](https://serpapi.com/) key. No extra package required (uses `urllib`).
  - **Fallback:** Install `duckduckgo-search` or `ddgs` so fallback works: `pip install duckduckgo-search` or `pip install ddgs`.
- **Process:** For each query, runs the first available provider (Google if key set, else DDGS), paginating as needed to reach top N (default 50). For each URL: HEAD request for content-type and accessibility, classify source type, assign trust score, skip login/blocked/inaccessible. Dedupes by URL across queries. Writes `data/discovery/volvo_search_results.json` (including `run_metadata`: provider per query, fallback usage, results per provider, duplicates removed, kept vs skipped) and `data/discovery/volvo_discovery_report.md`.
- **Merge:** With `--merge`, adds kept URLs (accessible, PDF/HTML, min trust) into the Volvo doc index as pending; then run `download_docs`, `extract_text`, `extract_candidates` as usual. Use `--report-only --enrich` after the pipeline to update discovery results with extracted text length and candidate counts.

**Commands:**

```bash
# Optional: Google-quality results (recommended)
export SERPAPI_API_KEY=your_serpapi_key   # Windows: set SERPAPI_API_KEY=your_serpapi_key

# Fallback (required if not using SerpAPI, or for fallback when Google returns 0)
pip install duckduckgo-search   # or: pip install ddgs

python -m scripts.gather.search_discovery                    # run search, write results + report
python -m scripts.gather.search_discovery --top-n 20         # 20 results per query
python -m scripts.gather.search_discovery --merge --min-trust 2   # merge into Volvo index
python -m scripts.gather.search_discovery --report-only      # regenerate report from existing JSON
python -m scripts.gather.search_discovery --report-only --enrich   # update stats from index, then report
```

**Provider priority:** 1) Google (SerpAPI) if `SERPAPI_API_KEY` is set; 2) DDGS (DuckDuckGo). The report shows which provider was used per query, whether fallback was used, and result counts per provider.

**Query expansion:** By default, discovery uses expanded query families (OEM, recalls, forums, fault-code PDFs, electrical/VECU). Use `--no-expanded-queries` to use the legacy flat list. Domain allowlist/blocklist and path filters (tag pages, search pages, aggregators) are applied before merge.

**Merge safety:** Use `--dry-run-merge` to see which URLs would be merged and why (trust score, source type, accessible, pdf_or_html) without writing the index; the report will include a "Merge candidates" section. Use `--strict-merge` for a stricter threshold (min trust 3, only OEM/gov/forum/bulletin/wiring/ECU source types).

---

## How download works

- **Script:** `download_docs.py`
- **Input:** Document index for the brand (`doc_index/<slug>_discovered.json`).
- **Process:** For each entry, if not already downloaded (or `--force`), GETs the URL, saves under `data/raw_docs/<brand>/` with a safe filename (path + hash), computes SHA256 checksum. Updates the index with `local_file_path`, `download_status` (downloaded/failed), `downloaded_at`, `checksum`, `file_size`, and on failure `download_error`.
- **Output:** Files in `data/raw_docs/<brand>/`; index updated in place.

**Commands:**

```bash
python -m scripts.gather.download_docs --brand volvo
python -m scripts.gather.download_docs --all-brands --force   # Re-download all
python -m scripts.gather.download_docs --brand volvo --dry-run
```

---

## How candidate extraction works

Two steps: **extract text**, then **extract candidates**.

**Extract text** (`extract_text.py`): Reads each downloaded document from the index (where `download_status` is downloaded), runs PDF or HTML text extraction, writes one `.txt` per doc under `data/extracted_candidates/<brand>/raw_text/`. Sets `extraction_status`, `extracted_text_path`, `extracted_at` (and on failure `extraction_error`) on the index.

**Extract candidates** (`extract_candidates.py`): For each index entry with `extraction_status` = extracted, loads the corresponding `.txt`, runs deterministic patterns (SPN/FMI, MID/PID/FMI, OBD codes, DTC labels, procedure-like lines, subsystem hints), dedupes, and writes `data/extracted_candidates/<brand>/candidates/<stem>_candidates.json`. Updates the index with `candidate_count` and saves the index.

**Commands:**

```bash
python -m scripts.gather.extract_text --brand volvo
python -m scripts.gather.extract_text --all-brands --force

python -m scripts.gather.extract_candidates --brand volvo
python -m scripts.gather.extract_candidates --all-brands --no-procedures   # Skip procedure heuristics
```

---

## How review queue works

- **Script:** `review_queue.py`
- **Input:** All `*_candidates.json` under `data/extracted_candidates/<brand>/candidates/` and the document index (for `doc_type`).
- **Process:** Loads all candidates, runs rules (code plausibility, module/title, confidence, source doc type) and assigns each to `likely_valid`, `needs_review`, or `likely_junk`. Writes `data/review_queue/<brand>/queue.json` with those three arrays and counts. Updates the index with `review_queue_status` (contributed / not_contributed / pending) per document.
- **Output:** `queue.json`; index updated.

**Commands:**

```bash
python -m scripts.gather.review_queue --brand volvo
python -m scripts.gather.review_queue --all-brands --dry-run
```

---

## How import packs are built

- **Script:** `build_import_pack.py`
- **Input:** `data/review_queue/<brand>/queue.json`. By default only `likely_valid` is used; `--include-needs-review` adds `needs_review` to the approved set.
- **Process:** Maps each approved candidate to a canonical import record (brand, module, canonical_fault_code, raw_code, display_code, spn, fmi, title, description, subsystem, provenance, etc.), dedupes by `canonical_fault_code`, sorts, and writes `data/import_packs/<brand>/pack.json`. Updates the index with `import_pack_status` (included / not_included / pending).
- **Output:** `pack.json` (schema `truck_diagnostic_import_pack_v1`). No direct database insert; the pack is for review and for a separate importer or manual load.

**Commands:**

```bash
python -m scripts.gather.build_import_pack --brand volvo
python -m scripts.gather.build_import_pack --all-brands --include-needs-review
python -m scripts.gather.build_import_pack --brand volvo --dry-run
```

---

## What is manual vs automated

| Aspect | Automated | Manual |
|--------|-----------|--------|
| Discovery, download, classify, extract text, extract candidates | Yes (scripts) | — |
| Review bucketing (likely_valid / needs_review / likely_junk) | Yes (rules) | Optional human review of queue.json |
| Deciding which bucket goes into the pack | Config (likely_valid only, or + needs_review via flag) | Optional manual edit of queue or pack |
| Import into KB / DB | No (tool only produces pack JSON) | Run your importer or load pack manually |
| Adding a new brand or new seed URLs | — | Edit `config.py` (and `BrandId` in `models.py` for new brand) |
| Changing crawl rules, blocked paths, or doc patterns | — | Edit `config.py` |
| Tuning classification heuristics or candidate patterns | — | Edit `classify_docs.py` / `extract_candidates.py` / `review_queue.py` |

---

## Adding new brands or new seed sources

### New brand

1. **models.py** — Add a new enum value to `BrandId`, e.g. `NEWMAKE = "newmake"`.
2. **config.py** — Add a `BrandConfig` entry to `BRANDS`:
   - `brand_id`, `display_name`, `slug` (e.g. `"newmake"`)
   - `seed_urls` — list of starting URLs
   - `allowed_domains` — domains the crawler may visit
   - `storage_folder=GATHER_ROOT / "newmake"`
   - `crawl_rule=DEFAULT_CRAWL_RULE` (or a custom `CrawlRule`)
   - `preferred_document_patterns` — e.g. `("manual", "service", ".pdf")`
   - `blocked_path_patterns` and `blocked_keywords` — e.g. `DEFAULT_BLOCKED_PATH_PATTERNS`, `DEFAULT_BLOCKED_KEYWORDS`

No app runtime code changes; `list_brands()` and `get_brand_by_slug("newmake")` will include the new brand.

### New seed sources (existing brand)

Edit `config.py`: extend the brand’s `seed_urls` tuple with the new URLs. Re-run **discover** for that brand to merge new documents into the index; then run **download** (and later stages) as usual.

---

## Quick reference — run from project root

```bash
# Full pipeline
python -m scripts.gather.run_pipeline --brand volvo
python -m scripts.gather.run_pipeline --all --force

# Single stages
python -m scripts.gather.discover_docs --brand volvo
python -m scripts.gather.download_docs --brand volvo
python -m scripts.gather.classify_docs --brand volvo
python -m scripts.gather.extract_text --brand volvo
python -m scripts.gather.extract_candidates --brand volvo
python -m scripts.gather.review_queue --brand volvo
python -m scripts.gather.build_import_pack --brand volvo

# All brands
python -m scripts.gather.discover_docs --all-brands
# ... same pattern for other scripts with --all-brands (or --all for run_pipeline)
```

Use `--data-root` to point at a different data directory; use `-v` for verbose (DEBUG) logging where supported.
