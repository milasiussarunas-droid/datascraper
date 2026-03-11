# Targeted Seeds for Rare-Code Coverage — Report

**Date:** 2026-03-10  
**Context:** After table parsing improvements; bottleneck = rare-code coverage limited by source availability. This run adds targeted OEM seeds and measures retrieval for weak exact-code queries.

---

## 1. New targeted seeds added

| Seed URL | Purpose | Result |
|----------|---------|--------|
| `https://www.volvotrucks.us/media/vtna/files/shared/body-builder/manuals/2024/all-new-vnl-body-builder-manual/all-new-vnl-section-2.pdf` | 2024 All New VNL Section 2 (electrical/parameters); complements existing section-3 and VECU5 for rare-code/parameter content | **Discovered, downloaded, extracted, classified** |
| `https://static.nhtsa.gov/odi/rcl/2023/RCRIT-23V403-4407.pdf` | NHTSA Volvo recall (campaign 23V403, side air bag) | **404** — removed from config |

**Config change:** One new seed in `config.py`: 2024 all-new-vnl section-2 PDF. One NHTSA URL was tried and removed after 404.

---

## 2. Pipeline results (new seed only)

| Stage | Before | After |
|-------|--------|--------|
| Index docs | 105 | 106 |
| Candidates (after dedupe) | 7,256 | 7,333 |
| likely_valid | 1,969 | 1,970 |
| Pack records | 1,277 | 1,277 |

- **New doc:** `media_vtna_files_shared_body-builder_manuals_2024_all-new-vnl-body-builder-manual_f520e3b32593.pdf` (2024 section-2).
- **Produced candidates:** 77 (procedures, SPN/FMI-style, subsystem hints).
- **Exact-code pack records from new doc:** 2 records in the pack reference this doc (rest deduped with existing codes).

---

## 3. Did rare-code retrieval improve?

| Query | Before (top result) | After (top result) | Change |
|-------|----------------------|--------------------|--------|
| **P1B72** | Rank 1: P1B72, score 11.0, VECU5 seed doc | Same | No change |
| **P04D900** | Rank 1: P04D900, ECM DTC (web) | Same | No change |
| **SPN 1234 FMI 2** | Mixed top-k, any_from_web true | Same | No change |
| **SPN 51 FMI 3** | SPN/FMI table rows (web) | Same | No change |
| **VECU electrical** | Rank 1: Section 3 electrical (seed) | Same | No change |
| **section 3 electrical** | Rank 1: Section 3 (seed), score 6.2 | Same | No change |

**Conclusion:** Retrieval for the weakest exact-code queries (P1B72, P04D900, SPN/FMI, VECU/section 3) is **unchanged**. The new 2024 section-2 doc added content and 2 pack records but did not introduce new rare codes that rank in top-k for these queries; existing seed (VECU5) and web (ECM DTC) docs still dominate.

---

## 4. What the new seed contributed

- **Source:** OEM (volvotrucks.us), body builder manual Section 2 (2024 All New VNL).
- **Content type:** Procedures, coolant/transmission text, some SPN/FMI-style and subsystem hints.
- **Exact-code records:** 2 pack records from this doc (after dedupe); no new P1B72 or D13 OBD sources.
- **Why no retrieval shift:** P1B72 and Premium Tech Tool parameters remain in the existing VECU5 (section-3) seed; D13 OBD tables remain in the web-discovered ECM DTC PDF. Section-2 2024 overlaps with existing section-2/3 content and did not add a second source for the weakest codes.

---

## 5. Next bottleneck

- **Answer synthesis** — Highest leverage next: retrieval already returns good snippets for many queries; turning those into a single, clear answer is the next step.
- **More targeted seeds** — Still useful for codes that have only one source (e.g. P1B72 only in VECU5): add OEM ECM DTC or D13 OBD PDFs if a URL is available; add more NHTSA recall PDFs with valid RCRIT IDs.
- **Candidate deduplication** — No change needed; current logic is sufficient.
- **Retrieval weighting tweaks** — No change needed for this run; ranking already favors exact-code and trusted doc types.

**Recommendation:** Treat **answer synthesis** as the next single bottleneck. Optionally add **one or two more targeted seeds** when a specific OEM D13/ECM or NHTSA PDF URL is confirmed (e.g. from NHTSA recall list or Volvo service portal).

---

## 6. Files changed and why

| File | Change |
|------|--------|
| **`scripts/gather/config.py`** | Extended Volvo `seed_urls` with one targeted seed: 2024 all-new-vnl section-2 PDF. Tried one NHTSA recall URL (RCRIT-23V403-4407); it 404’d and was removed so only the OEM section-2 seed remains. |

No changes to discovery logic, ranking, extraction, or other pipeline code.
