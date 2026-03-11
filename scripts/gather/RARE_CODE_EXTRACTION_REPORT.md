# Rare-Code Coverage and Code-Table Extraction Report

**Date:** 2026-03-10  
**Context:** After retrieval ranking improvements; focus on extraction and chunking for exact diagnostic codes and table rows.

---

## 1. Extraction and chunking changes

### 1.1 New patterns and extractors (`scripts/gather/extract_candidates.py`)

- **TABLE_ROW_OBD**  
  Lines that start with an OBD code (P/C/B/U + 4–6 hex digits) followed by spaces and description text. Produces `obd_table_row` candidates with the full line as `page_or_context_snippet` (code + description in one chunk).

- **OBD code mid-line**  
  For lines that contain an OBD code but not at the start (e.g. `Second Throttle P1B72 0 0/1`), the rest of the line after the code is used as description and the full line is kept as snippet. Same `obd_table_row` pattern; improves coverage for parameter tables (e.g. Premium Tech Tool).

- **TABLE_ROW_MID_PID_FMI**  
  Lines that start with `MID \d+ PID \d+ [FMI \d+ ]` and then description. Produces `mid_pid_fmi_table_row` candidates with full-line snippet.

- **_extract_obd_table_rows()**  
  Runs TABLE_ROW_OBD (line-start), then a line-by-line pass for OBD codes with meaningful text after them. Dedupes by `raw_code` per document.

- **_extract_mid_pid_fmi_table_rows()**  
  Extracts MID/PID/FMI table rows with full-line description.

### 1.2 Chunking (code + description kept together)

- **OBD**  
  When the OBD match is at or near the start of the line (≤40 chars), snippet is set to the full line plus the next line (`_line_at_plus_next`, max 500 chars) so code and description stay together.

- **SPN/FMI**  
  When the SPN/FMI match is near the start of the line (≤35 chars), snippet uses `_line_at_plus_next` (max 450 chars).

- **MID/PID/FMI**  
  Same idea: when the match is near the start of the line (≤45 chars), snippet uses `_line_at_plus_next`.

- **_line_at_plus_next()**  
  Returns the line containing the match plus the following line (within a max length) to keep table rows and code+description blocks intact.

### 1.3 Deduplication

- **Prefer table-row candidates**  
  For the same `(source_document, raw_code)`, candidates with pattern in `obd_table_row`, `table_spn_fmi`, or `mid_pid_fmi_table_row` are kept over regex-only matches (e.g. `obd`, `spn_fmi`). When both are table-row, the longer snippet is kept.

### 1.4 Pipeline support

- **build_import_pack.py**  
  `_canonical_fault_code` and `_display_code` treat `obd_table_row` like `obd` and `mid_pid_fmi_table_row` like `mid_pid_fmi`.

- **review_queue.py**  
  `CODE_PATTERNS_HIGH` includes `obd_table_row` and `mid_pid_fmi_table_row` so they get the same high-confidence handling.

### 1.5 Targeted seeds (`scripts/gather/config.py`)

- Comment added that section-3 and maint-1567837 (VECU5) seeds are used for rare-code coverage (P1B72, D13 OBD, Premium Tech Tool parameters). No new URLs; existing seeds already include the P1B72 source doc.

---

## 2. New exact-code pack records

- **Pack size:** 1,208 → **1,212** (+4).
- **likely_valid:** 1,734 → **1,783** (+49).
- **Candidates from extraction:** 7,295 → 7,179 (fewer after dedupe; table-row preferred over duplicate regex-only).
- **Pack records with `obd_table_row` or `mid_pid_fmi_table_row`:** Multiple; at least one P1B72 pack record now has a richer description (full parameter line: "ACC_SECOND_PEDAL_ENABLE P1B72 0 (OFF) 0/1 Enables the second pedal...").
- **P04D900:** The top pack hit for P04D900 now has a cleaner, code-led description: **"P04D900 Closed Loop EGR Control At"** (from table-row / line chunking) instead of a fragment like "ion: Check: – Engine coolant temperature sensor...".

---

## 3. Rare-code retrieval comparison

| Query / code   | Before (extraction)     | After (extraction)      | Change |
|----------------|--------------------------|--------------------------|--------|
| **P1B72**      | Rank 1, score 11.0, same doc (electrical_ecu_manual), snippet "Parameters/Setup... ACC_SECOND_PEDAL_ENABLE" | Same rank/score/doc; pack description for P1B72 is now the full parameter line (code + 0/1 + Enables second pedal) | Description quality improved in pack; retrieval unchanged (same doc, ranking already good). |
| **P04D900**    | Rank 1, snippet "ion: Check: – Engine coolant..." | Rank 1, snippet **"P04D900 Closed Loop EGR Control At"** | Clear improvement: code and description in one chunk. |
| **SPN/FMI**    | Trusted sources at top    | Same; SPN/FMI chunking keeps line+next for table-like lines | Better snippet quality where table rows are detected. |
| **VECU / section 3** | electrical_ecu_manual at top | Same; no change in ranking | Extraction/chunking improvements apply to candidates; section-3 still dominated by same seed docs. |

---

## 4. What improved

- **Exact-code + description in one chunk:** OBD and SPN/FMI/MID-PID-FMI table-like lines now produce single candidates with code and description together (full line or line+next).
- **P04D900:** Top result description is now the actual code line ("P04D900 Closed Loop EGR Control At") instead of a generic fragment.
- **P1B72:** Still only one source doc (seed); pack record for P1B72 now uses the full parameter row (obd_table_row from "Second Throttle P1B72 0 0/1" or similar).
- **New table-row patterns:** `obd_table_row` and `mid_pid_fmi_table_row` add pack records from code tables; dedupe keeps these over regex-only when the same code appears twice.

---

## 5. What did not improve (or unchanged)

- **P1B72 source coverage:** Still only one document (maint-1567837 VECU5); no new docs discovered. Ranking and description are better; coverage for this code is unchanged.
- **Section 3 / VECU depth:** Top results still the same seed electrical_ecu_manual docs; table-row extraction adds candidates from existing text but does not add new sources.
- **any_from_web for P1B72:** Still false (no web-discovered doc for P1B72).

---

## 6. Next bottleneck

Evidence from this run:

- **Extraction and chunking** are improved: table-row and line+next logic produce cleaner, code+description pack records; P04D900 and P1B72 descriptions are better.
- **Rare-code coverage** (e.g. P1B72) is still limited by **source coverage** (one seed doc), not by extraction or ranking.
- **Section 3 / VECU** is still limited by **which docs we have** and **how much** of them is in the pack (table parsing could still be improved for complex tables).

**Single next bottleneck:** **Better table parsing** for complex code tables.  
Current logic handles “code at start of line + description” and “code mid-line + rest of line” well. Tables with multiple columns (code, FMI, symptom, cause, action) or split across lines are not fully parsed; improving table detection and column alignment would create more precise exact-code records. After that, **targeted seeds** (or discovery) for rare codes and **answer synthesis** (turning pack records into final answers) are the next levers.

Candidate deduplication is in good shape (table-row preferred); no need to prioritize it as the next step.

---

## 7. Files changed and why

| File | Change |
|------|--------|
| **scripts/gather/extract_candidates.py** | TABLE_ROW_OBD, TABLE_ROW_MID_PID_FMI; _line_at_plus_next(); _extract_obd_table_rows() (line-start + mid-line OBD); _extract_mid_pid_fmi_table_rows(); OBD/SPN-FMI/MID-PID-FMI chunking (full line or line+next when match near line start); _dedupe_candidates() updated to prefer table-row patterns and longer snippet for same (source_doc, raw_code). |
| **scripts/gather/build_import_pack.py** | _canonical_fault_code and _display_code support `obd_table_row` and `mid_pid_fmi_table_row`. |
| **scripts/gather/review_queue.py** | CODE_PATTERNS_HIGH includes `obd_table_row` and `mid_pid_fmi_table_row`. |
| **scripts/gather/config.py** | Comment that section-3 and VECU5 seeds support rare-code coverage (P1B72, D13, Premium Tech Tool). |
| **data/import_packs/volvo/pack.json** | Rebuilt: 1,212 records (was 1,208); new/improved obd_table_row and chunked descriptions. |
| **data/volvo_retrieval_eval.json** | Re-run eval; P04D900 top snippet improved. |
| **data/import_packs/volvo/pack_before_extraction_improvements.json** | Copy of pack before extraction changes. |
| **data/volvo_retrieval_eval_before_extraction.json** | Copy of eval before extraction changes. |
