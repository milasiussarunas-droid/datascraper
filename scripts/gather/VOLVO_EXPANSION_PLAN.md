# Volvo diagnostic knowledge expansion plan

**Goal:** Increase Volvo diagnostic value beyond the current 7 rows by targeting higher‑value document types and improving extraction where it matters most.

**Current state:** 6 documents in index (4 wiring/body_builder from volvotrucks.us, 1 NHTSA recall). Pack has 7 records: 2 recall/campaign codes (C0376, C0383), 5 SPN‑only from body_builder (168, 3557, 80, 969, 972). No dedicated DTC/fault‑code or troubleshooting docs yet.

---

## 1. Highest‑value Volvo document types to target next

| Priority | Document type | Why | Example sources |
|----------|----------------|-----|------------------|
| **1** | **DTC / fault‑code lists & SPN‑FMI tables** | Dense, authoritative code→description; feeds KB directly. | Official code lists, J1939 parameter tables, “SPN FMI description” PDFs. |
| **2** | **Service bulletins & recalls (with code meaning)** | Real campaign/TSB codes + procedures; already proved (C0376, C0383). | NHTSA ODI recall PDFs, VTNA bulletins if public. |
| **3** | **Troubleshooting / diagnostic procedures** | Code + context + driver/shop checks; best for answers. | “Diagnostic procedures,” “troubleshooting guide,” workshop quick refs. |
| **4** | **Diagnostic manuals (workshop)** | Full procedures, code references, FMI meanings. | Workshop/diagnostic manuals (public or linked from body‑builder hubs). |
| **5** | **Wiring / body‑builder (current)** | Already in use; good for SPN/parameter context, noisy for codes. | Keep; don’t prioritize more unless richer DTC content appears there. |

**Practical order:** Add seeds for **(1) DTC/SPN‑FMI docs**, **(2) more NHTSA/recall PDFs**, **(3) troubleshooting/diagnostic manuals**. Wiring/body‑builder remain secondary for “code meaning” but useful for J1939/SPN context.

---

## 2. Best next seed strategy

- **Add direct PDF/page seeds** for content that explicitly names “fault code,” “DTC,” “SPN,” “FMI,” “troubleshooting,” “diagnostic” in URL or title. Prefer:
  - Volvo/VTNA public pages that list or link to:
    - Fault code lists, DTC lists, J1939 parameter (SPN) tables
    - Technical/service bulletins, recall/campaign docs
    - Diagnostic or troubleshooting guides (PDF or HTML)
  - **NHTSA ODI:** Add more recall PDF URLs (by manufacturer “Volvo”) when you have them; optionally add a small discovery step that fetches NHTSA’s recall list (by make) and seeds PDF URLs from it.
- **Keep existing seeds** (body‑builder hubs, current PDFs, current NHTSA recall); they already feed the pipeline.
- **Crawl depth:** Existing depth (e.g. 3) is enough; discovery already follows same‑domain links from HTML and indexes PDFs. New seeds should be either:
  - Direct PDF URLs, or
  - HTML hub URLs that link to PDFs (e.g. “body‑builder support,” “technical bulletins,” “wiring diagrams”) so the crawler can discover more PDFs.
- **Domains:** Stay with `volvotrucks.us`, `volvotrucks.com`, `volvogroup.com`, `nhtsa.gov`; add only if you find official Volvo diagnostic content on another allowed domain.

**Concrete next step:** Research and add 5–10 new Volvo seed URLs to `config.py` that point to:
- DTC/fault‑code or SPN‑FMI tables (PDF or HTML),
- Additional NHTSA recall PDFs (Volvo),
- Troubleshooting/diagnostic manual pages or PDFs.

---

## 3. Pipeline stages already good enough

| Stage | Status | Note |
|-------|--------|------|
| **discover** | Good | Crawl + seed, link extraction, PDF indexing. Add better seeds; no code change required for “more of the same” content. |
| **download** | Good | Gzip handling in place; no change needed. |
| **classify** | Good | Has `dtc_fault_codes`, `service_bulletin`, `wiring`, `body_builder`, `manual`. One tweak: tag NHTSA/ODI recall URLs as `service_bulletin` (e.g. URL contains `odi`, `rcl`, `recall`) so they get TRUSTED_DOC_TYPES. |
| **extract_text** | Good | PDF + gzip fallback; keep as is. |
| **extract_candidates** | Improve | Regex SPN/FMI/OBD/DTC already work. Highest impact: **structured table extraction** for “SPN + FMI + description” tables (e.g. header row + data rows) to get full code meaning in one pass. |
| **review_queue** | Good | TRUSTED_DOC_TYPES (`dtc_fault_codes`, `diagnostic_software`, `service_bulletin`) already favor real codes; demote rules for page/diagram junk in place. |
| **build_import_pack** | Good | No change. |
| **ingest_volvo_pack** | Good | REST fallback works; no change. |

So: **discover** (better seeds), **classify** (small recall heuristic), **extract_candidates** (table extraction) are the only areas to touch for “next step” expansion.

---

## 4. Extraction / review improvements that matter most for real Volvo diagnostics

1. **Classify NHTSA/recall PDFs as `service_bulletin`**  
   - Use URL/title: e.g. `odi`, `rcl`, `recall`, `nhtsa`.  
   - Effect: Recall PDFs get TRUSTED_DOC_TYPES → more campaign codes (like C0376, C0383) accepted as `likely_valid` with less friction.

2. **Structured SPN‑FMI table extraction**  
   - Detect tables with columns like “SPN,” “FMI,” “Description” (or “Fault,” “Code,” “Meaning”).  
   - Extract rows as one candidate per SPN+FMI with description/title from the same row.  
   - Effect: Full code meaning from official tables; fewer “SPN‑only” rows and richer `description` / `title`.

3. **FMI / severity hints when present**  
   - In prose or tables: “FMI 3 = voltage below normal,” “FMI 4 = voltage above normal.”  
   - Optional: parse and attach to candidates or store in provenance for later use.  
   - Effect: Better explanations in chat without changing schema.

4. **Troubleshooting blocks (driver/shop checks)**  
   - Detect sections like “Driver checks,” “Shop checks,” “Procedure.”  
   - Associate with nearest code (SPN/FMI or OBD) in the same section.  
   - Effect: Populate `driver_checks` / `shop_checks` in the pack and KB for better answers.

5. **Keep current review rules**  
   - No need to loosen; TRUSTED_DOC_TYPES + demote warnings already balance quality. Revisit only if you add a new doc type (e.g. “troubleshooting”) and want it trusted conditionally.

**Suggested implementation order:** (1) recall→service_bulletin classification, (2) SPN‑FMI table extraction, (3) driver/shop checks association.

---

## 5. Next three Cursor prompts for Volvo expansion

Use these in order for maximal impact with minimal risk.

---

### Prompt 1: Add Volvo seeds for DTC/SPN‑FMI and recalls

**Goal:** Add seed URLs so discovery can pull in DTC/fault‑code docs, SPN‑FMI tables, and more recall/bulletin PDFs.

**Instructions:**

- In `scripts/gather/config.py`, under the Volvo `BrandConfig`, add new entries to `seed_urls` for:
  1. **DTC / fault‑code or SPN‑FMI content:** At least 2–3 URLs that point to Volvo (or VTNA) pages or PDFs whose path/title suggest “fault code,” “DTC,” “SPN,” “FMI,” or “parameter” (e.g. technical resources, body‑builder, or service sections). Prefer direct PDFs if you find them; otherwise HTML hubs that link to such PDFs.
  2. **Recalls / bulletins:** At least 2–3 additional NHTSA recall PDF URLs for Volvo (from https://www.nhtsa.gov/recalls or ODI; use “Volvo” as manufacturer and pick recent recalls with PDF links). Use the same URL pattern as the existing seed: `https://static.nhtsa.gov/odi/rcl/...`.
- Keep all existing Volvo seed URLs unchanged.
- Do not add domains outside the current `allowed_domains` (volvotrucks.com, volvogroup.com, volvotrucks.us, nhtsa.gov) unless you add a new allowed domain and document it.
- After editing, run discovery for Volvo only and confirm new documents appear in `data/doc_index/volvo_discovered.json`. Do not run download or later stages yet.

**Deliverables:** Updated `config.py` snippet showing the new `seed_urls`; list of new URLs added; note if any new doc types are expected (e.g. `dtc_fault_codes`, `service_bulletin`).

---

### Prompt 2: Classify NHTSA/ODI recall PDFs as service_bulletin

**Goal:** So recall PDFs get TRUSTED_DOC_TYPES and their campaign codes are treated as high‑trust.

**Instructions:**

- In `scripts/gather/classify_docs.py`, extend the classification heuristics so that documents with URL or title (or source path) containing any of: `odi`, `rcl`, `recall`, `nhtsa` (case‑insensitive) are classified as `service_bulletin` with a clear `classification_reason` (e.g. `heuristic:'service bulletin' (nhtsa/recall)`).
- Apply this **before** or in a way consistent with the existing order of heuristics (more specific before generic). Ensure the NHTSA recall PDF already in the index (e.g. `odi_rcl_2024_RCRIT-24V396-7191.pdf`) would be classified as `service_bulletin` after the change.
- Run classify for Volvo and verify in `volvo_discovered.json` that the recall entry has `doc_type: "service_bulletin"`. Do not change other pipeline stages.

**Deliverables:** Exact code changes in `classify_docs.py`; before/after `doc_type` for the existing NHTSA recall document.

---

### Prompt 3: Extract SPN‑FMI tables into structured candidates

**Goal:** When a PDF (or text) contains a table with SPN, FMI, and description columns, extract one candidate per row with full code and description.

**Instructions:**

- In `scripts/gather/extract_candidates.py`, add a dedicated path for **table‑like** content: detect blocks of text that look like a table (e.g. repeated patterns of numbers + text on consecutive lines, or header line containing “SPN,” “FMI,” “Description” / “Fault” / “Code” / “Meaning”).
- For each such table, parse rows and emit candidates with:
  - `raw_code` / `canonical_fault_code` (e.g. `SPN 1234 FMI 3` or brand‑prefixed),
  - `spn`, `fmi` from the row,
  - `title` or `description` from the same row (e.g. “Voltage below normal”).
- Reuse existing deduplication/merge with prose‑extracted candidates (same SPN+FMI from table vs prose → one candidate; prefer table description when available).
- Prefer simple, deterministic rules (e.g. header keyword detection + line‑by‑line parsing); no ML. Prefer not to change existing SPN/FMI/OBD regex behavior.
- Run extract_candidates for Volvo and inspect `queue.json` / pack: confirm new table‑sourced candidates appear and have non‑empty `description`/`title` where the source table had them.

**Deliverables:** Code changes in `extract_candidates.py`; short description of detection rules (headers, row pattern); 1–2 example table snippets (from existing Volvo text) that the new logic targets; note on how table candidates are merged with existing candidates.

---

## Summary

| Focus | Action |
|-------|--------|
| **Document mix** | Prioritize DTC/SPN‑FMI tables → recalls/bulletins → troubleshooting/diagnostic manuals; keep wiring/body‑builder as secondary. |
| **Seeds** | Add 5–10 targeted Volvo seeds (DTC/SPN‑FMI + more NHTSA recall PDFs); optionally add NHTSA recall listing later. |
| **Stages** | Discover (seeds), classify (recall→service_bulletin), extract_candidates (table extraction); rest leave as is. |
| **Extraction** | Recall classification; SPN‑FMI table extraction; optional driver/shop‑checks association. |
| **Prompts** | 1) Seeds in config + run discover; 2) Classify recall as service_bulletin; 3) Table extraction in extract_candidates. |

After Prompt 1–3, run the full pipeline (download → … → ingest) and re‑run ingest to grow the Volvo rows in `truck_diagnostic_kb` with higher‑value codes and descriptions.
