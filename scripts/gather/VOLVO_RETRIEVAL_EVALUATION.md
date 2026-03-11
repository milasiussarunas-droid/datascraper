# Volvo Retrieval Evaluation — TruckHelpNow

**Generated:** 2026-03-11 (after full discovery + pipeline run)

## 1. Pipeline summary: what was newly added

| Stage | Count |
|-------|--------|
| **Discovered URLs** (expanded queries, top 5/query) | 5 |
| **Kept after filtering** (not skipped) | 5 |
| **Qualified for strict merge** (OEM/gov/wiring/electrical_ecu/forum) | 5 |
| **Actually merged into index** | 5 |
| **Successfully downloaded** | 5 |
| **Produced usable extracted text** | 5 |
| **Produced diagnostic candidates** (any) | 4 (1 doc had 0 candidates) |
| **Candidates in import pack** (likely_valid from web docs) | 1 record (from 1 Reddit doc) |

**Notes:** Discovery used DDGS fallback (no SerpAPI key). All 5 discovered URLs were from the query *"volvo truck recall NHTSA"* and were Reddit threads (classified as `forum_thread`). Strict merge allows `forum_thread`, so all 5 were merged. Four Reddit docs yielded candidates; only one contributed a single record to the import pack. Seed-sourced docs (volvotrucks.us, static.nhtsa.gov) already in the index were not re-downloaded; 10 seed docs + 5 web = 15 index docs total.

---

## 2. Retrieval evaluation setup

- **Evaluation set:** 15 queries (OBD, SPN/FMI, D13, VECU/electrical, recall, intermittent electrical, wiring, body builder, cruise control).
- **Retrieval method:** Keyword scoring over import pack (130 records): query terms matched against description, title, display_code, canonical_fault_code, source path.
- **Top-K per query:** 8.
- **Web-discovered docs:** 5 (all Reddit). One pack record is from a web-discovered doc.

---

## 3. Per-query results (summary)

| Query | Category | Top doc types | Domain(s) | New web doc in top 8? | Assessment |
|-------|----------|----------------|-----------|------------------------|------------|
| P04D900 | OBD code | — | — | No | **Weak:** No hits; code not in pack. |
| SPN 1234 FMI 2 | SPN/FMI | wiring_diagram, body_builder, electrical_ecu | volvotrucks.us | No | **OK:** Many SPN/FMI rows; not exact 1234/2. |
| SPN 51 FMI 3 | SPN/FMI | wiring, electrical_ecu | volvotrucks.us | No | **OK:** SPN/FMI tables; no exact 51/3. |
| D13 fault code | D13 | electrical_ecu, wiring | volvotrucks.us | No | **OK:** Section 3 / wiring; no D13-specific list. |
| D13 engine fault | D13 | electrical_ecu, wiring | volvotrucks.us | No | Same as above. |
| VECU electrical | VECU/electrical | electrical_ecu_manual | volvotrucks.us | No | **Good:** Section 3 electrical/ECU. |
| VECU fault | VECU/electrical | electrical_ecu_manual | volvotrucks.us | No | **Good.** |
| section 3 electrical | VECU/electrical | electrical_ecu_manual | volvotrucks.us | No | **Good.** |
| recall NHTSA Volvo | recall | recall | static.nhtsa.gov | No | **Good:** ODI recall docs top. |
| Volvo recall campaign | recall | recall | static.nhtsa.gov | No | **Good.** |
| intermittent electrical | symptom | electrical_ecu_manual | volvotrucks.us | No | **Weak:** Only generic "electrical" matches. |
| wiring diagram | wiring | wiring_diagram | volvotrucks.us | No | **Good.** |
| body builder manual | wiring/body | body_builder_manual, electrical_ecu | volvotrucks.us | No | **Good.** |
| P1B72 | OBD from pack | electrical_ecu_manual | volvotrucks.us | No | **Good:** Exact code hit. |
| cruise control | symptom | electrical_ecu_manual | volvotrucks.us | No | **Good:** F_ENABLE_CRUISE_CONTROL, P1BEW. |

**Newly discovered web docs in top results:** None. The single pack record from a web-discovered (Reddit) doc did not appear in the top-8 for any of the 15 evaluation queries.

---

## 4. Query families that produced the highest-value docs

- **recalls_bulletins** (query *"volvo truck recall NHTSA"*): Only family that returned results in this run. All 5 results were Reddit; **none** are high-value for diagnostic KB (car/XC90, not truck DTC).
- **oem_docs, fault_code_pdfs, electrical_vecu:** 0 results from DDGS (site-limited or filetype queries returned no results). Highest-value docs in the pack are from **seed-sourced** OEM and NHTSA docs, not from this discovery run.

So in this run, **no query family produced high-value diagnostic docs**. Existing seed-based docs (volvotrucks.us, static.nhtsa.gov) remain the main contributors to retrieval quality.

---

## 5. Domains that contributed the most useful results

| Domain | Doc types | Role in retrieval |
|--------|-----------|-------------------|
| **www.volvotrucks.us** | wiring_diagram, body_builder_manual, electrical_ecu_manual | Dominant: Section 3, wiring, body builder. |
| **static.nhtsa.gov** | recall | Strong for recall/NHTSA queries. |
| **www.reddit.com** | unknown (forum) | 5 merged, 1 pack record; did not surface in top results for any eval query. |

---

## 6. Which newly merged docs actually helped retrieval?

**None.** The five newly merged URLs (all Reddit) contributed one pack record total; that record did not appear in the top-8 for any of the 15 evaluation queries. So **newly merged web docs from this run did not improve retrieval** for the evaluation set.

---

## 7. Queries that are still weak

- **P04D900:** No pack record; KB has no such OBD code. Need either more OEM/fault-code PDFs or explicit “no match” handling.
- **Intermittent electrical:** Only weak, generic “electrical” matches; no symptom-focused or troubleshooting content.
- **Exact SPN/FMI (e.g. 1234/2, 51/3):** Many SPN/FMI rows, but exact-code retrieval depends on table extraction quality and deduplication; some numbers match as substrings.

---

## 8. Next bottleneck (single highest-value improvement)

**Discovery quality (Google/SerpAPI + OEM/recall focus).**

- With **DDGS only**, site-limited and filetype queries returned **0 results**; the only results were 5 Reddit links from a generic “volvo truck recall NHTSA” query.
- **Enabling SerpAPI** (Google) would likely yield:
  - `site:volvotrucks.us` / `site:nhtsa.gov` PDFs
  - More recall and service bulletin PDFs
  - Fewer car/Reddit off-topic results
- **Refining strict merge** (e.g. exclude `forum_thread` or require `government_recall` / `oem_doc` / `wiring_manual` / `electrical_ecu_manual` only) would prevent low-value forum URLs from entering the index when SerpAPI is not used.

**Secondary bottlenecks** (after discovery is fixed):

- **Table extraction:** Richer SPN/FMI and code tables would improve exact-code and D13-style queries.
- **Chunking:** Finer-grained chunks could improve ranking for long Section 3 / wiring docs.
- **Retrieval weighting:** Boosting by doc_type (e.g. electrical_ecu_manual, recall) and domain (volvotrucks.us, nhtsa.gov) would favor high-value sources.
- **Answer synthesis:** Not evaluated here; would matter for end-user answers once retrieval is stable.

---

## 9. Exact commands run

```powershell
# Discovery (expanded queries, top 5 per query, dry-run merge)
python -m scripts.gather.search_discovery --top-n 5 --dry-run-merge

# Discovery + strict merge (actual merge)
python -m scripts.gather.search_discovery --top-n 5 --merge --strict-merge

# Download Volvo docs (including newly merged)
python -m scripts.gather.download_docs --brand volvo

# Extract text and candidates
python -m scripts.gather.extract_text --brand volvo
python -m scripts.gather.extract_candidates --brand volvo

# Classify, review queue, build import pack
python -m scripts.gather.classify_docs --brand volvo
python -m scripts.gather.review_queue --brand volvo
python -m scripts.gather.build_import_pack --brand volvo

# Retrieval evaluation (write JSON)
python -m scripts.gather.eval_retrieval --data-root data --top-k 8 --out data/volvo_retrieval_eval.json
```

---

## 10. Files changed/created

| File | Change |
|------|--------|
| `scripts/gather/eval_retrieval.py` | **New:** Loads pack + index, runs 15 eval queries, keyword scoring, writes JSON. |
| `data/volvo_retrieval_eval.json` | **New:** Eval output (summary + per-query top_k). |
| `scripts/gather/VOLVO_RETRIEVAL_EVALUATION.md` | **New:** This report. |
| `data/doc_index/volvo_discovered.json` | **Updated:** +5 Reddit URLs from merge. |
| `data/discovery/volvo_search_results.json` | **Updated:** Discovery run results. |
| `data/discovery/volvo_discovery_report.md` | **Updated:** Discovery report. |
| `data/raw_docs/volvo/` | **Updated:** +5 Reddit HTML files. |
| `data/extracted_candidates/volvo/` | **Updated:** Raw text + candidates for new docs. |
| `data/review_queue/volvo/queue.json` | **Updated:** After review_queue. |
| `data/import_packs/volvo/pack.json` | **Updated:** 130 records (1 from Reddit). |

---

## 11. Top 10 most valuable newly merged URLs (this run)

All 5 newly merged URLs from this run are Reddit threads; none are high-value for truck diagnostics.

| # | URL | Source query | Assessment |
|---|-----|--------------|------------|
| 1 | https://www.reddit.com/r/Volvo/comments/1376kne/volvo_on_call_battery_replacement/ | volvo truck recall NHTSA | Car/On Call; 0 candidates; not in pack. |
| 2 | https://www.reddit.com/r/Volvo/comments/13jnm04/are_new_volvos_really_unreliable/ | volvo truck recall NHTSA | Car reliability; 5 candidates; **1 in pack**. |
| 3 | https://www.reddit.com/r/Volvo/comments/17yat2k/newer_4_cyl_engines_vs_older_5_cyl_t5_reliability/ | volvo truck recall NHTSA | Car engines; 4 candidates; not in pack. |
| 4 | https://www.reddit.com/r/Volvo/comments/17c833a/polestar_tuning_worth_it/ | volvo truck recall NHTSA | Polestar tuning; 1 candidate; not in pack. |
| 5 | https://www.reddit.com/r/Volvo/comments/15kmqs1/is_the_xc90_worth_buy/ | volvo truck recall NHTSA | XC90; 1 candidate; not in pack. |

**Recommendation:** Exclude `forum_thread` from strict merge (or add Reddit to blocklist) until SerpAPI is used and OEM/recall-heavy queries are run; then re-run discovery and merge to get a true “top 10 newly merged” from high-value domains.

---

## 12. Recommendation for the next single highest-value improvement

**Enable and use Google search via SerpAPI for Volvo discovery**, then re-run discovery with expanded queries (OEM, NHTSA, fault-code PDF, VECU/electrical). This should:

1. Return PDFs from `volvotrucks.us` and `nhtsa.gov` that DDGS did not return.
2. Improve the mix of doc types (OEM, government recall, wiring/electrical) vs. forum/social.
3. Make “query families that produced highest-value docs” and “domains that contributed most” reflect real OEM/recall content.

Optionally, **exclude `forum_thread` from strict merge** so that when fallback (DDGS) is used, only OEM/gov/wiring/electrical_ecu docs are merged, avoiding Reddit and similar forums until a separate forum-specific strategy is defined.
