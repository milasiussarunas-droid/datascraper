# Volvo Diagnostic Table Parsing Improvement Report

**Date:** 2026-03-10  
**Context:** After rare-code extraction (obd_table_row, mid_pid_fmi_table_row, line+next chunking). Focus: multi-column and wrapped-row table parsing for richer exact-code records.

---

## 1. Table patterns added

### 1.1 Multi-column detection (`extract_candidates.py`)

- **Cell split**  
  `_split_table_cells(line)` splits on 2+ spaces or tab (`TABLE_CELL_SPLIT`), so columns like `code | description` or `code | FMI | description` are detected when PDF text uses multiple spaces between columns.

- **Row-start detection**  
  `_looks_like_table_row_start(line)` treats a line as a new table row if it starts with: digits (SPN-style), OBD code (P/C/B/U + hex), or `MID`. Used to avoid merging unrelated lines when appending continuation lines.

### 1.2 New extractor: `_extract_multicolumn_and_wrapped()`

- **Structures handled**
  - **code | description** — first cell is OBD (P/C/B/U + 4–6 hex) or SPN/FMI (two numeric cells) or MID/PID/FMI; rest of cells form the description.
  - **code | FMI | description** — first two cells numeric (SPN, FMI), then description.
  - **MID | PID | FMI | description** — first cell `MID`, then mid, pid, optional FMI, then description.

- **Single-cell lines**  
  When splitting on 2+ spaces yields one cell, the line is still parsed if it matches:
  - OBD at start (e.g. `P04D900 Closed Loop EGR Control`),
  - SPN FMI + description (`TABLE_ROW_SPN_FMI`),
  - MID PID [FMI] + description (`TABLE_ROW_MID_PID_FMI`).

- **Wrapped rows**  
  After a table row is parsed, up to 2 following lines are merged into the snippet when:
  - The next line does not look like a row start (no leading code),
  - Length of the next line is ≤ 220 characters (avoids merging large blocks).
  Snippet is capped at 700 characters.

- **Output**  
  Same candidate shape as existing table extractors: `obd_table_row`, `table_spn_fmi`, or `mid_pid_fmi_table_row`, with `extraction_warnings: ["table_multicolumn"]`. No new pattern names, so `build_import_pack` and `review_queue` need no changes.

### 1.3 Deduplication

- Multicolumn extractor is allowed to emit candidates for codes already seen by regex/table extractors. Dedupe then keeps one candidate per `(source_document, raw_code)` and prefers table-row patterns and, within them, the **longer** `page_or_context_snippet`. So wrapped snippets replace shorter single-line snippets when they describe the same code.

---

## 2. Examples of improved extracted rows

| Code / query | Before (snippet) | After (snippet) |
|--------------|------------------|-----------------|
| **P04D900**  | `P04D900 Closed Loop EGR Control At` | `P04D900 Closed Loop EGR Control At Limit - Flow` (next line merged) |
| **P1B72**    | Already had parameter text | Unchanged; pack still has rich parameter description. |

Pack record for **P04D900** now has `description`:  
`P04D900 Closed Loop EGR Control At Limit - Flow` (wrapped continuation included).

---

## 3. Before vs after metrics

| Metric | Before | After | Change |
|--------|--------|--------|--------|
| Candidates (after dedupe) | 7,179 | 7,256 | +77 |
| likely_valid | 1,783 | 1,969 | +186 |
| Pack records | 1,212 | 1,277 | +65 |

- **Exact-code / table-derived records:** Pack size increased by 65; many of these are table-row (or multicolumn/wrapped) records that either replaced shorter snippets for the same code or added new codes previously missed.
- **P04D900:** Rank-1 result unchanged (same doc, same code); description_snippet improved from “P04D900 Closed Loop EGR Control At” to “P04D900 Closed Loop EGR Control At Limit - Flow”.
- **P1B72:** Still in pack with full parameter text; no regression.
- **SPN/FMI and VECU / section 3:** Same eval queries; ranking unchanged. More records in the pack improve coverage for other exact-code and table-style queries.

---

## 4. Retrieval

- **P04D900:** Top hit unchanged; snippet text is richer (includes “Limit - Flow” from the wrapped line).
- **Representative SPN/FMI and VECU / section 3 electrical:** No change in which queries return web-discovered docs or in top-k ordering; pack has more table-derived records available for retrieval.

---

## 5. Next bottleneck

- **Targeted seeds for rare codes** — Remains the main lever for codes that still have no or weak coverage (e.g. some P1xxx, D13-specific tables).
- **Answer synthesis** — Once retrieval returns good snippets, summarizing them into a single answer is the next step.
- **Candidate deduplication** — Current logic (prefer table-row, then longer snippet) is sufficient; no change needed unless cross-doc or cross-source merging is required.
- **Further table parsing** — Optional: detect “code | symptom | cause | action” columns and split into structured fields; current snippet merge already captures multi-line description/action text in one block.

**Recommendation:** Treat **targeted seeds for rare codes** (and, in parallel, **answer synthesis**) as the next single bottleneck. Table parsing is in a good state for code + description and wrapped rows; further gains are more likely from content coverage and answer presentation than from more table heuristics.

---

## 6. Files changed and why

| File | Change |
|------|--------|
| **`scripts/gather/extract_candidates.py`** | Added `TABLE_CELL_SPLIT`, `_split_table_cells()`, `_looks_like_table_row_start()`. Added `_extract_multicolumn_and_wrapped()` (multi-column + single-cell code-at-start + up to 2 continuation lines). Wired into `extract_candidates_from_text()` after existing table extractors; multicolumn candidates participate in existing dedupe (longer snippet wins for same code). No changes to `build_import_pack.py` or `review_queue.py` (same pattern names and record shape). |

No changes to discovery, ranking, or config.
