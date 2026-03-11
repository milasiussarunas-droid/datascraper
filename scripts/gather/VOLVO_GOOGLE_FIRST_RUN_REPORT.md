# Volvo Google-First Discovery Run — Before/After and Retrieval Evaluation

**Run date:** 2026-03-11  
**Search provider used:** DDGS fallback (SERPAPI_API_KEY not set; Google-first not exercised this run)  
**Truck-specific discovery rules:** Tightened (denylist, truck relevance, strict-merge forum threshold)

---

## 1. Before/After Comparison

| Metric | Previous run (DDGS, pre-tightening) | This run (DDGS, tightened truck rules) |
|--------|-------------------------------------|----------------------------------------|
| **Discovered URLs** | 5 | 13 (40 raw, 27 deduped) |
| **Kept URLs** | 5 | **0** |
| **Blocked (truck denylist)** | 0 | **13** |
| **Passenger-car irrelevant (skipped)** | 0 | 0 |
| **Strict-merge qualified** | 5 | **0** |
| **Merged URLs** | 5 | **0** |
| **Newly downloaded docs** | 5 | 0 |
| **Newly candidate-producing docs** | 4 | 0 |
| **Pack records from newly discovered docs** | 1 (Reddit) | 0 |
| **Retrieval queries improved by newly discovered docs** | 0 | 0 |

**Summary:** Tightened rules eliminated junk from the pipeline. All 13 discovered URLs were Reddit; all 13 were blocked by the truck denylist. No car/social results were kept or merged. Discovery *quality* (no false positives merged) improved; discovery *yield* (new high-value URLs) was zero because DDGS returned no OEM/NHTSA/truck-forum results for site-limited or filetype queries.

---

## 2. Top 10 Newly Merged URLs (This Run)

**None.** This run merged 0 URLs. The 13 Reddit URLs that DDGS returned were blocked by `denylist_truck:social_car_forum` before keep/merge.

If Google (SerpAPI) had been used, expected would be:
- OEM: e.g. `volvotrucks.us` PDFs (body builder, wiring, section-3)
- Government: e.g. `nhtsa.gov` / `static.nhtsa.gov` recall PDFs
- Their source types (oem_doc, government_recall), domains (www.volvotrucks.us, static.nhtsa.gov), truck relevance scores (positive), and query families (oem_docs, recalls_bulletins) would be reported here after a SerpAPI run.

---

## 3. Discovery Report Highlights (This Run)

- **Top blocked domain:** www.reddit.com (13 blocked).
- **Passenger-car false positives:** 0 (none reached relevance scoring; all blocked by denylist).
- **Query families producing results (before filter):** recalls_bulletins 10, fault_code_pdfs 10, electrical_vecu 20 (all from DDGS; all 13 kept-after-dedup were Reddit and blocked).
- **Query families producing truck-relevant kept results:** 0 (no kept URLs).

---

## 4. Retrieval Evaluation (Current KB)

- **Pack records:** 130  
- **Index docs:** 15 (10 seed + 5 from previous pre-tightening merge)  
- **Web-discovered doc paths in index:** 5 (the 5 Reddit from the previous run)

### 4.1 Evaluation queries that have newly discovered docs in top-k

**None.** For all 15 evaluation queries, `any_from_web` is false. The single pack record from a web-discovered (Reddit) doc never appears in the top-8 for any query.

### 4.2 Source types that contributed most to top results

From the eval run, top results are dominated by:
- **electrical_ecu_manual** (Section 3, VECU) — VECU/electrical, cruise control, P1B72, intermittent electrical, body builder
- **wiring_diagram** — SPN/FMI, wiring diagram
- **body_builder_manual** — SPN/FMI, body builder manual
- **recall** — recall NHTSA, Volvo recall campaign

All top retrieved docs are from **seed-sourced** OEM (volvotrucks.us) and NHTSA (static.nhtsa.gov); none from web discovery in this run (and the only web-sourced pack record from the previous run does not surface in top-k).

### 4.3 Weak areas (unchanged by this run)

| Area | Status | Note |
|------|--------|------|
| **SPN/FMI** | Partial | Many SPN/FMI rows; exact-code match (e.g. SPN 1234 FMI 2) still weak; table extraction / dedup limits precision. |
| **P-codes** | Mixed | P1B72 and cruise control good; P04D900 has no pack record (code not in KB). |
| **VECU/electrical** | Good | Section 3 / electrical_ecu_manual dominates for VECU, section 3 electrical, intermittent electrical. |
| **Recall-related** | Good | Recall and NHTSA queries return recall docs from static.nhtsa.gov. |
| **Intermittent accessory/electrical symptoms** | Weak | Only generic “electrical” matches; no symptom-focused or troubleshooting content. |

No new docs were added this run, so weak areas were not improved.

---

## 5. Conclusion and Next Bottleneck

**Conclusion:**  
Tightened truck-specific discovery rules behaved as intended: all 13 Reddit URLs were blocked by the denylist, 0 junk URLs were kept or merged, and discovery quality (precision) improved. Because the run used DDGS only (no SerpAPI), no OEM or NHTSA URLs were returned for site/filetype queries, so discovery *yield* was zero and retrieval could not improve from new docs. To validate *Google-first* discovery quality and retrieval improvement, set `SERPAPI_API_KEY` and re-run the same pipeline.

**Next single bottleneck (recommended):**  
**Discovery quality / search provider (enable Google via SerpAPI).**

**Evidence from this run:**
- DDGS returned 0 results for all site-limited queries (`site:volvotrucks.us`, `site:nhtsa.gov`, `site:static.nhtsa.gov`, etc.) and for most filetype/pdf and truck-specific queries.
- The only DDGS results (40 raw, 13 after dedupe) were Reddit; all were correctly blocked.
- High-value content in the current KB is from **seed** URLs (OEM + NHTSA), not from web search. Until Google (SerpAPI) is used, we cannot observe whether discovery *yield* and retrieval actually improve with the current truck-specific rules.

**Other bottlenecks (after discovery is addressed):**  
Table extraction (SPN/FMI exact match), chunking (long Section 3 docs), retrieval weighting (boost by doc_type/domain), and answer synthesis remain relevant but are secondary until new high-value docs are discovered and merged.

---

## 6. Exact Commands Run

```powershell
# Discovery (truck rules, dry-run merge)
python -m scripts.gather.search_discovery --top-n 10 --dry-run-merge

# Discovery + strict merge (actual merge, 0 candidates)
python -m scripts.gather.search_discovery --top-n 10 --merge --strict-merge

# Downstream pipeline
python -m scripts.gather.download_docs --brand volvo
python -m scripts.gather.extract_text --brand volvo
python -m scripts.gather.extract_candidates --brand volvo
python -m scripts.gather.classify_docs --brand volvo
python -m scripts.gather.review_queue --brand volvo
python -m scripts.gather.build_import_pack --brand volvo

# Retrieval evaluation
python -m scripts.gather.eval_retrieval --data-root data --top-k 8 --out data/volvo_retrieval_eval.json
```

---

## 7. Files Changed This Run

| File | Change |
|------|--------|
| `data/discovery/volvo_search_results.json` | Updated (13 records, 0 kept) |
| `data/discovery/volvo_discovery_report.md` | Updated (blocked domains, passenger-car, query families) |
| `data/volvo_retrieval_eval.json` | Updated (eval re-run; no new docs in top-k) |
| `scripts/gather/VOLVO_GOOGLE_FIRST_RUN_REPORT.md` | **New** (this report) |

No code changes; index, pack, and pipeline outputs unchanged (0 new merged URLs).

---

## 8. Single Recommended Next Improvement

**Enable Google search via SerpAPI and re-run the same discovery + merge + pipeline + eval.**

1. Set `SERPAPI_API_KEY` in the environment.
2. Run:  
   `python -m scripts.gather.search_discovery --top-n 10 --dry-run-merge`  
   then  
   `python -m scripts.gather.search_discovery --top-n 10 --merge --strict-merge`
3. Run download → extract_text → extract_candidates → classify_docs → review_queue → build_import_pack → eval_retrieval.
4. Compare: discovered/kept/blocked/merged, top 10 newly merged URLs (with source type, domain, truck relevance, query family), and retrieval: which queries have newly discovered docs in top-k and whether SPN/FMI, P-codes, VECU, recall, and symptom queries improve.

This will show whether discovery quality *and* retrieval quality actually improve with Google-first + tightened truck rules.
