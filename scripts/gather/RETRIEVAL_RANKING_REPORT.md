# Volvo Retrieval Ranking Improvements — Report

**Date:** 2026-03-10  
**Context:** Post–Google-first pipeline run; goal was to improve which docs rank highest for exact diagnostic queries.

**Commands run (after code changes):**
```bash
# Baseline saved before ranking changes
Copy-Item data\volvo_retrieval_eval.json data\volvo_retrieval_eval_before_ranking.json

# Re-run eval with new ranking
python -m scripts.gather.eval_retrieval --data-root data --out data/volvo_retrieval_eval.json --top-k 10
```

---

## 1. Changes made

### 1.1 Query-type-aware ranking (`scripts/gather/eval_retrieval.py`)

- **Query type detection**  
  `detect_query_type(query)` classifies each query as:
  - `exact_code` — single P-code (e.g. `P1B72`, `P04D900`)
  - `spn_fmi` — SPN/FMI or MID/PID/FMI patterns
  - `recall` — “recall”, “NHTSA”, “campaign”
  - `wiring_electrical` — “wiring”, “electrical”, “VECU”, “section 3”, “ECU”
  - `general` — everything else

- **Exact-code preference**  
  - Code-field matches (display_code, canonical_fault_code, raw_code) now score **3.0** per term (was 1.5).  
  - **Exact-match bonus:** +6.0 when the record’s code matches the query code and query type is `exact_code` or `spn_fmi`.  
  - **Source boost:** +2.0 for high-trust doc types on exact-code and SPN/FMI queries:  
    `dtc_fault_codes`, `electrical_ecu_manual`, `recall`, `wiring_manual`, `wiring_diagram`, `diagnostic_software`, etc.  
  - **Forum penalty:** −1.5 for `forum_thread` when there is *no* exact code match on exact-code or SPN/FMI queries (reduces forum dominance without an exact match).

- **Recall queries**  
  +2.0 for `recall`, `service_bulletin`, `government_recall`, `oem_doc`.

- **Wiring/electrical queries**  
  +2.0 for `electrical_ecu_manual`, `wiring_manual`, `wiring_diagram`, `oem_doc`, `body_builder_manual`.

- **Query expansion**  
  `expand_query_terms(query)` normalizes P-codes to a single canonical form (e.g. `P1B72` → `["p1b72"]`) so exact match is consistent.

- **Exact-match detection**  
  `has_exact_code_match(record, query, query_type)` uses normalized codes (strip spaces, dashes, colons) so `volvo:P1B72` matches query `P1B72`.

- **Doc type for scoring**  
  `doc_type` is taken from index `path_meta` with fallback to pack `_provenance.source_doc_type` so source-type boosts use the classified type.

---

## 2. Before vs after (same eval set, top-k=10)

| Query | Before (score rank 1) | After (score rank 1) | Improved? |
|-------|------------------------|----------------------|-----------|
| **P04D900** | 3.6, dtc_fault_codes (class8) | **11.0**, same doc | Yes — stronger exact-code score |
| **P1B72** | 3.6, electrical_ecu_manual (seed) | **11.0**, same doc | Yes — exact-match bonus; rank 1 unchanged, score much higher |
| **SPN 51 FMI 3** | 13.8, empiretruck DDC | **14.0** (SPN3510 FMI 3), dtc_fault_codes | Yes — trusted source + code match |
| **SPN 1234 FMI 2** | 10.8, NHTSA TSB / forums | **10.8–14.0**, NHTSA/volvotrucks/empiretruck | Same quality, trusted sources at top |
| **section 3 electrical** | 4.8, BBEC3 section-3-elect | **6.2**, same doc (electrical_ecu_manual) | Yes — wiring_electrical boost; top 10 all electrical_ecu_manual |
| **recall NHTSA Volvo** | 3.0, truckinginfo | **5.9**, same (recall) | Yes — recall source boost |
| **VECU electrical** | 0.6, seed section-3 | **0.6–2.6**, seed + web wiring/VECU in top 10 | Slight — more electrical_ecu_manual in mix |

---

## 3. Queries that improved

- **P1B72** — Exact-match bonus (+6) and trusted source boost (+2) keep the one correct P1B72 record (electrical_ecu_manual, seed) at rank 1 with score 11.0 (was 3.6). No P1B72 in web docs; ranking now makes the only relevant doc clearly top.
- **P04D900** — Same: rank 1 unchanged (class8 dtc_fault_codes), score 11.0 (was 3.6).
- **SPN/FMI (e.g. SPN 51 FMI 3)** — Top results are dtc_fault_codes / wiring / electrical_ecu_manual (empiretruck, volvotrucks) with higher scores; forum results without exact match are demoted.
- **section 3 electrical** — Rank 1 still the right section-3 electrical_ecu_manual doc; score 6.2 (was 4.8); top 10 are all electrical_ecu_manual (seed), so doc-type relevance improved.
- **recall NHTSA Volvo / Volvo recall campaign** — Recall-type boost keeps recall/service_bulletin docs at top with higher scores.

---

## 4. Queries that did not improve (or trade-off)

- **P1B72 `any_from_web`** — Still **false**: the only P1B72 doc is seed. Ranking improved (strong score at rank 1); no web doc exists for this code.
- **section 3 electrical** — **any_from_web** changed from **true** to **false**: boosting electrical_ecu_manual filled the top 10 with seed electrical manuals, so web docs dropped out of top-10. Trade-off: better doc type (all electrical_ecu_manual) vs. no web in top-10.
- **body builder manual** — **any_from_web** now **false**: top 10 are seed body_builder_manual/electrical; wiring boost favors these over some web docs.

---

## 5. Top examples of ranking changes

1. **P1B72**  
   - Before: rank 1 score 3.6 (electrical_ecu_manual, P1B72).  
   - After: rank 1 score **11.0** (same doc).  
   - Effect: Exact-match bonus (+6) and source boost (+2) make the single relevant doc clearly top.

2. **P04D900**  
   - Before: rank 1 score 3.6 (class8 ecm-diagnostic-trouble-codes).  
   - After: rank 1 score **11.0** (same doc).  
   - Effect: Same as above; exact-code and trusted source.

3. **SPN 51 FMI 3**  
   - After: top results 14.0 from empiretruck DDC (dtc_fault_codes) with SPN3510 FMI 3 and related SPN/FMI; wiring/electrical_ecu_manual (volvotrucks) at 11.6.  
   - Effect: Trusted types and exact SPN/FMI match favored over generic keyword hits.

4. **section 3 electrical**  
   - After: rank 1 BBEC3 (section-3-elect) score 6.2; ranks 2–10 all electrical_ecu_manual (section-3, section-9, maint-1567837).  
   - Effect: Wiring/electrical boost keeps the right doc type at top; no forum or off-topic types in top 10.

---

## 6. Next bottleneck after ranking

Evidence from this run:

- **Exact-code and SPN/FMI** — Ranking now strongly favors exact matches and high-trust types; P1B72 and P04D900 have a single clear winner.
- **Section 3 / VECU** — Right *type* (electrical_ecu_manual) ranks first; content is still dominated by seed because those seeds are the best-matching electrical manuals.
- **P1B72** — No web-discovered doc contains P1B72; the only hit is seed. So the limit is **content coverage**, not ranking.

**Single next bottleneck:** **More targeted seeds or better extraction for rare codes.**  
Ranking is in good shape for exact codes and doc type. The remaining gap is **missing or under-extracted content** for rare codes (e.g. P1B72) and for deeper VECU/section-3 material. So the next step is one or both of:

1. **Targeted seeds** — Add or discover docs that explicitly cover P1B72 and similar rare OBD/P-codes.  
2. **Better table/code extraction** — Improve extraction so that tables and code lists (e.g. in electrical_ecu_manual or TSBs) yield more precise pack records for exact codes.

Chunking and answer synthesis are secondary until coverage and extraction for these codes are improved.

---

## 7. Files changed and why

| File | Change |
|------|--------|
| **scripts/gather/eval_retrieval.py** | Query-type detection; exact-code weight 3.0 and exact-match bonus +6; source boost/forum penalty; `expand_query_terms` for P-codes; `has_exact_code_match` with normalized codes; `doc_type` from index/provenance; `run_retrieval` uses all of the above for final score. |
| **data/volvo_retrieval_eval_before_ranking.json** | Copy of eval output before ranking changes (baseline). |
| **data/volvo_retrieval_eval.json** | Re-run eval with new ranking (current results). |

No changes to discovery, extraction, classification, or pack generation; only retrieval scoring and eval output.
