# Volvo Discovery Run — Summary from Generated Outputs

**Report generated from:** `data/discovery/volvo_discovery_report.md`, `data/discovery/volvo_search_results.json`, `data/doc_index/volvo_discovered.json`, `data/volvo_retrieval_eval.json`  
**Discovery report timestamp:** 2026-03-11T02:00:51

---

## 1. Was Google actually used?

**No.** The discovery report shows **provider_used = ddgs** for every query in the "Provider used per query" table. The "Results per provider" section shows only **ddgs | 55** (no `google` row). So this run was **DDGS-only**; Google was not used.

---

## 2. Counts from the run

| Metric | Value (from discovery report and run outputs) |
|--------|-----------------------------------------------|
| **Discovered URLs** | 13 (after dedupe; 55 raw results from ddgs, 42 duplicates removed) |
| **Kept URLs** | 0 |
| **Blocked (truck denylist)** | 13 |
| **Passenger-car irrelevant (skipped)** | 0 |
| **Strict-merge qualified** | 0 |
| **Merged URLs** | 0 |
| **Newly downloaded docs** | 0 |
| **Docs producing diagnostic candidates** (from this run’s merged set) | 0 |
| **Pack records from newly discovered docs** | 0 |
| **Evaluation queries improved by newly discovered docs** | 0 (eval shows `any_from_web: false` for all 15 queries) |

---

## 3. Top 10 newly merged URLs

**None.** This run merged 0 URLs. There are no newly merged URLs to list. Domain, source type, truck relevance score, query family, or top-k contribution do not apply.

---

## 4. Comparison to last DDGS-only tightened run

From the previous DDGS-only tightened run (reported in `VOLVO_GOOGLE_FIRST_RUN_REPORT.md`):

| Metric | Last DDGS-only tightened run | This run (from current outputs) |
|--------|------------------------------|----------------------------------|
| Discovered URLs | 13 | 13 |
| Kept URLs | 0 | 0 |
| Blocked truck-denylist | 13 | 13 |
| Passenger-car irrelevant | 0 | 0 |
| Strict-merge qualified | 0 | 0 |
| Merged URLs | 0 | 0 |
| Provider | ddgs | ddgs |

The current outputs match a DDGS-only tightened run: same provider, same counts, no Google.

---

## 5. Next bottleneck (from this run only)

This run did **not** use Google. The only evidence is from a **DDGS-only** run: 13 discovered (all Reddit), 13 blocked by denylist, 0 kept, 0 merged.

So from **this run** we cannot say whether Google would improve discovery or retrieval. The next bottleneck remains **discovery / search provider**: until a run executes with **SERPAPI_API_KEY** set and the discovery report shows `provider_used: google` for queries that return results, we have no evidence from a Google-first run. The DDGS-only evidence is unchanged: tightened rules block junk; DDGS returns no OEM/NHTSA results for site-limited and filetype queries.

---

## 6. Files updated by this run

From the discovery report timestamp (2026-03-11T02:00:51) and the structure of the pipeline:

| File | Updated by run |
|------|-----------------|
| `data/discovery/volvo_search_results.json` | Yes (discovery output: 13 records, run_metadata, provider_per_query all ddgs) |
| `data/discovery/volvo_discovery_report.md` | Yes (report generated from that run) |
| `data/doc_index/volvo_discovered.json` | No new entries (0 merged) |
| `data/volvo_retrieval_eval.json` | Only if eval was re-run after this discovery (content shows 15 index docs, 5 web_discovered_doc_paths; no new docs from this run) |
| `data/import_packs/volvo/pack.json` | No change from this discovery run (0 merged, no new candidates) |
| `data/raw_docs/volvo/*` | No new files (0 downloaded) |
| `data/extracted_candidates/volvo/*` | No new extractions from this run |

No code files were changed by the run itself.
