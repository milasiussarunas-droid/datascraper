# Volvo New Documents Pipeline – Analysis Report

**Date:** 2026-03-11  
**Scope:** 5 newly added Volvo seeds (section-2, section-3-electrical, all-new-vnl-section-3, vecu5-updates, RCRIT-23V511-4407).

---

## 1. Pipeline run summary

| Stage            | Result |
|-----------------|--------|
| Download        | 5/5 success |
| Extract text    | 5/5 success |
| Extract candidates | 10 docs total, 1234 candidates |
| Classify        | New types applied (recall, electrical_ecu_manual, body_builder_manual, wiring_diagram) |
| Review queue    | 186 likely_valid, 606 needs_review, 442 likely_junk |
| Build import pack | 129 records (diagnostic-weighted order) |

---

## 2. Per-document analysis (5 new docs)

### 2.1 section-2.pdf (Body Builder Manual – Section 2)

| Field | Value |
|-------|--------|
| **Download** | Success |
| **Extracted text length** | 32,170 chars |
| **Extraction page count** | 24 |
| **Candidate count** | 77 |
| **Doc type** | `body_builder_manual` |
| **SPN/FMI pattern counts** | From general extraction (SPN/FMI, table rows, procedures) |
| **High-value for diagnostics?** | **Medium.** Section 2 is typically oil/filters, specs; less DTC-dense than Section 3. Useful for context and part/spec lookups. |

---

### 2.2 section-3-electrical-electronic-control-unit.pdf

| Field | Value |
|-------|--------|
| **Download** | Success |
| **Extracted text length** | 146,759 chars |
| **Extraction page count** | 124 |
| **Candidate count** | 72 (includes 1 spn_fmi, 6 table_spn_fmi, 14 OBD, procedures, subsystem hints) |
| **Doc type** | `electrical_ecu_manual` |
| **SPN/FMI pattern counts** | SPN-FMI: 1+; table_spn_fmi: 6; OBD: 14 |
| **High-value for diagnostics?** | **Yes.** ECU/electrical focus, table-style code rows, OBD codes. Gets diagnostic weight boost (electrical, section 3, ECU). |

---

### 2.3 all-new-vnl-section-3.pdf (saved as 4eb11bafe0e7.pdf)

| Field | Value |
|-------|--------|
| **Download** | Success (filename from redirect) |
| **Extracted text length** | 134,719 chars |
| **Extraction page count** | 112 |
| **Candidate count** | 67 |
| **Doc type** | `body_builder_manual` |
| **SPN/FMI pattern counts** | Mixed (SPN/FMI, table, procedure, subsystem) |
| **High-value for diagnostics?** | **Yes.** All New VNL Section 3 = electrical/ECU content; strong for VNL-specific diagnostics. Could be classified `electrical_ecu_manual` if path contained “section-3” (current path stem is hash). |

---

### 2.4 maint-1567837-volvo-section-3-vecu5-updates.pdf

| Field | Value |
|-------|--------|
| **Download** | Success |
| **Extracted text length** | 267,314 chars |
| **Extraction page count** | 176 |
| **Candidate count** | 107 |
| **Doc type** | `electrical_ecu_manual` (trigger: “vecu”) |
| **SPN/FMI pattern counts** | High diagnostic code density (SPN/FMI, table rows, procedures) |
| **High-value for diagnostics?** | **Yes.** VECU5 updates, Section 3; largest text and page count. Gets diagnostic weight boost (VECU, section 3). |

---

### 2.5 RCRIT-23V511-4407.pdf (NHTSA Wiper Motor Recall)

| Field | Value |
|-------|--------|
| **Download** | Success |
| **Extracted text length** | 4,906 chars |
| **Extraction page count** | 8 |
| **Candidate count** | 31 (OBD, procedures, subsystem hints) |
| **Doc type** | `recall` |
| **SPN/FMI pattern counts** | 1 OBD; rest procedure/subsystem |
| **High-value for diagnostics?** | **Yes for recalls.** Campaign/service bulletin; TRUSTED_DOC_TYPES. Good for recall codes and procedures, not for generic DTC lists. |

---

## 3. Blockers / parser weaknesses

1. **Table row extraction**  
   - `TABLE_ROW_SPN_FMI` requires a strict line pattern (`^\s*(\d{1,5})\s+(\d{1,2})\s+(.+)$`). Tables with different spacing or multi-column layouts may be missed.  
   - **Suggestion:** Optional relaxed pattern or header-based detection (e.g. “SPN” / “FMI” / “Description” in a prior line).

2. **All-new-vnl-section-3 classification**  
   - Stored as `4eb11bafe0e7.pdf` so “section-3” is not in the path; classified as `body_builder_manual` instead of `electrical_ecu_manual`.  
   - **Suggestion:** Classify using `extracted_text_path` or a prior seed URL when `local_file_path` is a hash.

3. **OBD 5- vs 6-character codes**  
   - OBD pattern extended to 4–6 chars; long codes (e.g. P04D900) are now captured. No validation that 6-char codes are real OEM codes.

4. **Recall docs and DTC density**  
   - Recall PDFs yield mostly procedures; campaign/DTC codes are sparse. No dedicated “campaign code” pattern (e.g. RVXX2309) yet.

5. **PID FMI**  
   - New `pid_fmi` pattern added; Volvo body-builder docs may use it sparingly. Impact to be confirmed with more sources.

---

## 4. Files changed (summary)

| File | Why |
|------|-----|
| `scripts/gather/classify_docs.py` | New doc types: `recall`, `electrical_ecu_manual`, `wiring_diagram`, `body_builder_manual`. New heuristics (NHTSA/ODI, section-3, vecu, wiring diagram, body builder manual). |
| `scripts/gather/extract_candidates.py` | `PID FMI` pattern; `TABLE_ROW_SPN_FMI` and `_extract_table_rows()`; OBD 4–6 chars; `_extract_pid_fmi()`. |
| `scripts/gather/review_queue.py` | `recall` and `electrical_ecu_manual` in TRUSTED_DOC_TYPES; `wiring_diagram`, `body_builder_manual` in WEAK_DOC_TYPES; `pid_fmi` and `table_spn_fmi` in CODE_PATTERNS_HIGH. |
| `scripts/gather/brand_heuristics.py` | Volvo `preferred_doc_categories` extended (electrical_ecu_manual, recall, wiring_diagram, body_builder_manual). `DIAGNOSTIC_BOOST_TERMS` and `get_diagnostic_doc_weight()` for Volvo (electrical, ECU, VECU, section 3). |
| `scripts/gather/build_import_pack.py` | Import of `get_diagnostic_doc_weight`; build `doc_weight` from index; sort pack records by diagnostic weight then `canonical_fault_code`. Handling for `pid_fmi` and `table_spn_fmi` in `_canonical_fault_code` and `_display_code`. |

---

## 5. Conclusion

- All 5 new Volvo docs completed **download → extract text → extract candidates → classify** successfully.
- **Highest diagnostic value:** section-3-electrical-electronic-control-unit, vecu5-updates, and all-new-vnl-section-3 (ECU/electrical/Section 3 content).
- **Recall value:** RCRIT-23V511 and existing RCRIT-24V396 are correctly classified as `recall` and treated as trusted.
- **Diagnostic ranking:** Docs with “electrical”, “ECU”, “VECU”, or “section 3” in title/URL/path get higher weight and appear first in the import pack order.
- **Parser improvements:** PID FMI, table-style SPN–FMI rows, and 4–6 char OBD codes are extracted; table detection remains strict and could be relaxed later.
