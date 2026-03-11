# Google-First Volvo Discovery — Full Pipeline Run Report

**Run date:** 2026-03-10 (merge, download, extract, classify, review, build pack, eval)  
**Source:** Existing Google-first discovery results (`data/discovery/volvo_search_results.json`), then merge-from-file and full downstream pipeline.

---

## 1. Commands run

```bash
# Merge strict-merge candidates from existing discovery results (no re-search)
python -m scripts.gather.search_discovery --merge-from-file --strict-merge --data-root data

# Downstream pipeline
python -m scripts.gather.download_docs --brand volvo --data-root data
python -m scripts.gather.extract_text --brand volvo --data-root data
python -m scripts.gather.extract_candidates --brand volvo --data-root data
python -m scripts.gather.classify_docs --brand volvo --data-root data
python -m scripts.gather.review_queue --brand volvo --data-root data
python -m scripts.gather.build_import_pack --brand volvo --data-root data
python -m scripts.gather.eval_retrieval --data-root data --out data/volvo_retrieval_eval.json --top-k 10
```

---

## 2. Pipeline summary

| Metric | Value |
|--------|--------|
| **URLs actually merged** | 90 (from 100 strict-merge candidates; 10 already in index) |
| **Successfully downloaded** | 90 (15 skipped, already present) |
| **With usable extracted text** | 102 extracted, 3 failed (index total 105 docs; extract ran over all pending + existing) |
| **Producing diagnostic candidates** | 102 docs in extract_candidates run; 7,295 candidates total |
| **Contributing pack records** | 1,208 pack records total (up from 130 pre-run); many from newly merged docs |
| **Source type breakdown (merged / web-discovered)** | oem_doc 43, government_recall 17, forum_thread 15, service_bulletin 9, wiring_manual 8, electrical_ecu_manual 3 |
| **Top domains among merged** | www.volvotrucks.us 23, static.nhtsa.gov 17, class8truckparts.com 13, www.thetruckersreport.com 10, www.volvotrucks.com 4, www.truckinginfo.com 3, others |

---

## 3. Top 10 most valuable newly merged URLs

(Based on index `candidate_count` and `import_pack_status` / eval appearance in top-k. Ordered by impact: high candidate_count and/or appearance in eval top-k.)

| # | URL | Domain | Source type | Title | PDF/HTML | Produced candidates | Contributed pack records | In eval top-k? |
|---|-----|--------|-------------|--------|----------|---------------------|--------------------------|----------------|
| 1 | https://class8truckparts.com/media/file/ecm-diagnostic-trouble-codes.pdf | class8truckparts.com | oem_doc | ECM Diagnostic Trouble Codes | PDF | Yes (many) | Yes | Yes (P04D900, D13, VECU) |
| 2 | https://static.nhtsa.gov/odi/tsbs/2021/MC-10204023-0001.pdf | static.nhtsa.gov | government_recall | NHTSA TSB | PDF | Yes | Yes | Yes (SPN/FMI, D13) |
| 3 | https://www.thetruckersreport.com/truckingindustryforum/threads/2013-d13-engine-fault-code.html | www.thetruckersreport.com | forum_thread | 2013 D13 engine fault code | HTML | Yes | Yes | Yes (SPN, D13) |
| 4 | https://www.thetruckersreport.com/truckingindustryforum/threads/volvo-d13-code.html | www.thetruckersreport.com | forum_thread | Volvo D13 code | HTML | Yes | Yes | Yes (SPN) |
| 5 | https://class8truckparts.com/media/file/PV776-89047073.pdf | class8truckparts.com | oem_doc | PV776 service | PDF | Yes | Yes | Yes (SPN) |
| 6 | https://www.volvotrucks.us/media/vtna/files/shared/body-builder/manuals/2023/volvo-sec-9-vecu5.pdf | www.volvotrucks.us | oem_doc / electrical_ecu_manual | Section 9 VECU5 | PDF | Yes (107) | Yes | Yes (SPN, VECU) |
| 7 | https://www.volvotrucks.us/media/vtna/files/shared/body-builder/manuals/2023/23986311-03-1.pdf | www.volvotrucks.us | wiring_manual | Wiring manual | PDF | Yes | Yes | Yes (SPN 51 FMI 3) |
| 8 | https://dot.report/bulletins/MC-10206109-0001.pdf | dot.report | government_recall | VECU fault code bulletin | PDF | Yes | Yes | Yes (D13, VECU) |
| 9 | https://www.empiretruck.com/fckimages/pdf/DDC-SVC-BRO-0115%20fault%20codes.pdf | www.empiretruck.com | oem_doc | DDC fault codes | PDF | Yes (many SPN/FMI) | Yes | Yes (SPN 51 FMI 3) |
| 10 | https://www.volvotrucks.us/media/vtna/files/shared/body-builder/wiring-diagrams/april-2017-2013-obd-bridgeplan-21849527-09-1.pdf | www.volvotrucks.us | wiring_manual | OBD bridge plan wiring | PDF | Yes | Yes | Yes (D13, VECU electrical) |

---

## 4. Retrieval evaluation — newly discovered docs in top-k

- **Eval queries that now include newly discovered docs in top-k:** 14 of 15 (all except **P1B72**).
- **Queries with `any_from_web: true`:** P04D900, SPN 1234 FMI 2, SPN 51 FMI 3, D13 fault code, D13 engine fault, VECU electrical, VECU fault, section 3 electrical, recall NHTSA Volvo, Volvo recall campaign, intermittent electrical, wiring diagram, body builder manual, cruise control.
- **Query with no web-discovered in top-k:** **P1B72** (`any_from_web: false`).

### Weak-area summary (from eval JSON)

| Area | Improved? | Evidence |
|------|-----------|----------|
| **P04D900** | Yes | Top hit from class8truckparts.com ecm-diagnostic-trouble-codes.pdf (web-discovered). |
| **SPN/FMI** | Yes | Multiple top-k from NHTSA TSB, class8truckparts PV776/ecm-dtc, thetruckersreport threads, empiretruck DDC fault codes, volvotrucks wiring/body-builder. |
| **VECU/electrical** | Partially | VECU electrical: top-k include dot.report bulletin, class8truckparts ecm-dtc, volvotrucks wiring; section 3 electrical: top ranks still from seed (section-3-electrical, maint-1567837); some web docs in ranks 4–10. |
| **Recall-related** | Yes | recall NHTSA Volvo, Volvo recall campaign: top-k include static.nhtsa.gov, truckinginfo, landline, thetrucker, etc. (web-discovered). |
| **Intermittent accessory/electrical** | Yes | Top-k include web-discovered docs (wiring, forum, OEM). |
| **P1B72** | No | No web-discovered doc in top-k for this OBD code. |

### Source types that helped most

- **government_recall / NHTSA TSBs:** SPN/FMI, D13, recall queries.
- **oem_doc (class8truckparts, volvotrucks):** P04D900, D13, SPN/FMI, VECU.
- **forum_thread (thetruckersreport):** D13 fault code, SPN/FMI narrative.
- **wiring_manual / body-builder (volvotrucks.us):** SPN/FMI, VECU electrical, wiring diagram.

---

## 5. Discovery → merge → pipeline conversion

| Stage | Input | Output |
|-------|--------|--------|
| Discovery (existing) | 154 discovered, 127 kept, 100 strict-merge candidates | volvo_search_results.json |
| Merge-from-file | 100 candidates, 15 already in index | 90 new URLs merged into volvo_discovered.json |
| Download | 90 pending (105 total in index) | 90 downloaded, 15 skipped |
| Extract text | 105 docs | 102 extracted, 3 failed |
| Extract candidates | 102 with text | 7,295 candidates |
| Classify | 105 docs | body_builder_manual 9, dtc_fault_codes 23, recall 21, electrical_ecu_manual 6, wiring_diagram 9, etc. |
| Review queue | 7,295 candidates | likely_valid 1,734, needs_review 1,844, likely_junk 2,079 |
| Build import pack | queue | 1,208 records (pack.json) |
| Eval retrieval | pack + index | 14/15 queries with web-discovered in top-k; 88 web-discovered doc paths in index |

---

## 6. Weak areas still not improved

- **P1B72:** No web-discovered document in top-k; this OBD code may need a specific manual or TSB that was not in the merged set.
- **Section 3 electrical / VECU manual:** Top ranks still dominated by seed docs (section-3-electrical, VECU section 3); web-discovered wiring/OEM docs appear in mid top-k.

---

## 7. Next bottleneck (evidence-based)

**Evidence from this run:**

1. **Merge and pipeline executed successfully:** 90 URLs merged, 90 downloaded, 102 docs with text, 7,295 candidates, 1,208 pack records, 14/15 eval queries with web-discovered in top-k.
2. **Retrieval improved** for P04D900, SPN/FMI, D13, recall, intermittent electrical, wiring/body-builder; **unchanged** for P1B72 and only partially for “section 3 electrical” (seed still ranks first).
3. **Remaining gaps:** (a) P1B72 has no web doc in top-k; (b) VECU/section-3 electrical still rely on seed at rank 1.

**Single next bottleneck:** **Retrieval ranking / targeting.** Newly discovered docs are in the pack and index but for some queries (e.g. P1B72, section 3 electrical) they do not outrank existing seed docs or are missing. The bottleneck is no longer discovery or pipeline volume; it is ensuring the right documents surface for specific codes and symptoms—either by **retrieval weighting** (e.g. boosting OEM/TSB for exact code queries), **query expansion** for rare codes, or **adding targeted seeds** for codes like P1B72 and for VECU section-3 content.

---

## 8. Files changed or updated by this run

| File | Updated |
|------|---------|
| `scripts/gather/search_discovery.py` | Yes — added `--merge-from-file` and `_load_records_from_file()` to merge from existing discovery JSON without re-running search. |
| `data/doc_index/volvo_discovered.json` | Yes — 90 new entries merged (105 total). |
| `data/raw_docs/volvo/*` | Yes — 90 new PDFs/HTML files. |
| `data/extracted_candidates/volvo/raw_text/*` | Yes — new .txt for newly extracted docs. |
| `data/extracted_candidates/volvo/candidates/*` | Yes — new candidate JSONs. |
| `data/review_queue/volvo/queue.json` | Yes — updated with new candidates. |
| `data/import_packs/volvo/pack.json` | Yes — 1,208 records (was 130). |
| `data/volvo_retrieval_eval.json` | Yes — re-run with new pack/index; 88 web_discovered_doc_paths, 14/15 any_from_web. |
| `data/discovery/volvo_search_results.json` | No (unchanged; used as input). |
| `data/discovery/volvo_discovery_report.md` | No (unchanged). |
