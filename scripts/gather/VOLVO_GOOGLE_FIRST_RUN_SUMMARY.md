# Volvo Google-First Discovery Run — Summary (from generated outputs only)

**Source:** `data/discovery/volvo_discovery_report.md` (Generated: 2026-03-11T02:19:28), `data/discovery/volvo_search_results.json`, `data/doc_index/volvo_discovered.json`, `data/volvo_retrieval_eval.json`

---

## 1. Was Google actually used per query?

**Yes.** In the discovery report, the "Provider used per query" table shows **google** for every query except one:

- **google:** 18 queries (all with result_count ≥ 1 and fallback_used False).
- **ddgs:** 1 query — `site:heavyequipmentforums.com volvo d13 spn` (fallback_used True, result_count 0, kept_count 0).

"Results per provider" shows **google | 197** (no ddgs results in the table). So Google was the primary provider and was used for all queries that returned results.

---

## 2. Counts from the run

| Metric | Value (from discovery report and outputs) |
|--------|------------------------------------------|
| **Discovered URLs** | 154 (after dedupe; 43 duplicates removed) |
| **Kept URLs** | 127 |
| **Blocked (truck denylist)** | 3 (2 volvocars.com, 1 volvoforums.com) |
| **Passenger-car irrelevant (skipped)** | 0 |
| **Strict-merge qualified** | 100 (from "Merge candidates" section: 34 listed + 66 more) |
| **Merged URLs** | 0 (doc index has 15 entries, 5 with source_query; unchanged from before this run) |
| **Newly downloaded docs** | 0 |
| **Docs producing diagnostic candidates** (from this run’s merged set) | 0 |
| **Pack records from newly discovered docs** | 0 |
| **Evaluation queries improved by newly discovered docs** | 0 (eval: all 15 queries have any_from_web false; index has 5 web-discovered paths from a previous run) |

---

## 3. Top 10 newly merged URLs

**None.** No URLs from this run were merged. The doc index was not updated (still 15 docs, 5 with source_query from an earlier run). There are no newly merged URLs to list with domain, source type, truck relevance, query family, or top-k contribution.

The report lists **100 merge candidates** (URLs that would be merged in strict mode). The first 10 in that list are:

1. https://www.volvotrucks.us/media/vtna/files/shared/trucks/brochures/5395-volvo-vnl-brochure-2021-digital-5.pdf  
2. https://www.volvotrucks.us/media/vtna/files/shared/trucks/brochures/5434-volvo-vnr-brochure-2021-digital.pdf  
3. https://www.volvotrucks.us/media/vtna/files/shared/trucks/brochures/5841-volvo-vah-brochure-04-18-2023-reduced.pdf  
4. https://www.volvotrucks.us/media/vtna/files/shared/body-builder/manuals/volvo-section-8-update-1-15-18.pdf  
5. https://www.volvotrucks.us/trucks/all-new-vnl/Files/volvo-vnl-product-guide-brochure.pdf  
6. https://www.volvotrucks.us/trucks/all-new-vnl/files/updated-files/volvo-connected-services-brochure.pdf  
7. https://www.volvotrucks.us/trucks/all-new-vnl/Files/volvo-vnl-trim-level-guide-brochure.pdf  
8. https://www.volvotrucks.us/media/vtna/files/shared/body-builder/manuals/2023/23833333-07-1-2020-current.pdf  
9. https://www.volvotrucks.us/media/vtna/files/shared/trucks/brochures/5519-volvo-vhd-brochure-english-2021.pdf  
10. https://www.volvotrucks.us/media/vtna/files/shared/body-builder/manuals/volvo-section-0-body-builder-general-information.pdf  

These are **candidates** (would be merged), not merged URLs. The report does not give truck_relevance_score or query_family per URL in the merge-candidates list.

---

## 4. Comparison to last DDGS-only tightened run

| Metric | Last DDGS-only tightened run | This run (Google-first) |
|--------|-----------------------------|--------------------------|
| Discovered URLs | 13 | 154 |
| Kept URLs | 0 | 127 |
| Blocked truck-denylist | 13 | 3 |
| Passenger-car irrelevant | 0 | 0 |
| Strict-merge qualified | 0 | 100 |
| Merged URLs | 0 | 0 |
| Provider | ddgs (all queries) | google (18), ddgs fallback (1, 0 results) |
| Top kept domains | — | volvotrucks.us 30, static.nhtsa.gov 21, class8truckparts.com 14, thetruckersreport.com 10, irv2.com 10 |

Google returned many more results; truck denylist blocked only 3 (volvocars, volvoforums). Kept URLs are 127 (OEM, government recall, forums, etc.). No merge was applied for this run, so merged count stayed 0.

---

## 5. Next bottleneck (from this run only)

**Evidence from this run:** Google produced 154 discovered URLs, 127 kept, 100 strict-merge candidates (OEM, government recall, wiring, forums). The doc index was not updated with them (0 merged), so downstream steps (download, extract, candidates, pack, retrieval) were not run for these URLs.

So from this run alone, the next bottleneck is **running the merge and pipeline** for the 100 merge candidates: run actual merge (not just dry-run), then download → extract text → extract candidates → classify → review_queue → build_import_pack → eval_retrieval. After that, the next bottleneck can be re-assessed from retrieval and pack results (e.g. table extraction, chunking, retrieval weighting).

---

## 6. Files updated by this run

| File | Updated by run |
|------|-----------------|
| `data/discovery/volvo_search_results.json` | Yes (154 records, provider_per_query mostly google, 127 kept) |
| `data/discovery/volvo_discovery_report.md` | Yes (02:19:28 report; summary, domains, merge candidates, provider table, etc.) |
| `data/doc_index/volvo_discovered.json` | No (still 15 docs; merge was not executed) |
| `data/volvo_retrieval_eval.json` | No (unchanged by this discovery run) |
| `data/import_packs/volvo/pack.json` | No |
| `data/raw_docs/volvo/*` | No |
| `data/extracted_candidates/volvo/*` | No |

Only the discovery results and discovery report were updated by this run.
