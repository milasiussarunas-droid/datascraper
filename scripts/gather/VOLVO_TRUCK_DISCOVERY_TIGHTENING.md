# Volvo Truck Discovery Tightening

Summary of changes so DDGS-only runs stop merging irrelevant consumer/car/social results and focus on truck-diagnostic sources.

---

## Files changed

| File | Changes |
|------|---------|
| `scripts/gather/search_discovery.py` | Truck-specific queries, `DOMAIN_DENYLIST_TRUCK`, truck relevance scoring, `should_skip` + denylist + passenger-car skip, `DiscoveryRecord.truck_relevance_score`, strict-merge forum threshold, reporting (blocked domains, passenger-car FPs, rejected from strict, query families by relevance) |

---

## New truck-specific query patterns

**Legacy flat list (`QUERIES_VOLVO`):**
- `volvo truck vnl fault codes`
- `volvo d13 spn fmi`
- `volvo truck vecu pdf`
- `volvo truck wiring diagram pdf`
- `volvo truck recall NHTSA`

**Query families (expanded):**
- **oem_docs:** `site:volvotrucks.us volvo truck pdf`, `site:volvotrucks.us volvo vnl body builder`, `site:volvotrucks.com volvo truck manual pdf`, `site:volvotrucks.us body builder wiring`, `site:volvotrucks.us volvo vnl wiring`
- **recalls_bulletins:** `site:nhtsa.gov volvo truck recall`, `site:static.nhtsa.gov volvo truck recall`, `volvo truck recall NHTSA`, `volvo VNL recall campaign`, `volvo truck NHTSA recall pdf`
- **forums:** `site:thetruckersreport.com volvo d13 fault code`, `site:heavyequipmentforums.com volvo d13 spn`, `site:irv2.com volvo truck diagnostic` (justanswer removed)
- **fault_code_pdfs:** `volvo truck vnl fault codes`, `volvo d13 spn fmi filetype:pdf`, `volvo truck fault code list filetype:pdf`, `volvo VECU fault codes PDF`
- **electrical_vecu:** `volvo vnl vecu pdf`, `volvo truck vecu electrical pdf`, `volvo truck ECU wiring diagram filetype:pdf`, `volvo vnl electrical manual pdf`

Ambiguous queries like plain `volvo vn` or `volvo vnl` (without "truck", "fault", "recall", etc.) were removed or replaced with truck-specific phrasing.

---

## New denylist / relevance rules

**Domain denylist (truck relevance, domain-only):**
- `reddit.com`, `redd.it` → social_car_forum
- `volvocars.com` → passenger_car_oem
- `polestar.com` → passenger_car
- `swedespeed.com` → car_forum
- `volvoforums.org`, `volvoforums.com` → car_forum
- `volvoclub.org.uk` → car_club

**Truck boost terms (title/url/snippet):**  
truck, vnl, vnr, vhd, vh, d11, d13, d16, vecu, spn, fmi, fault code, body builder, body-builder, recall, nhtsa, wiring, schematic, diagnostic, ptt, premium tech tool

**Passenger-car penalty terms (title/url/snippet):**  
xc90, xc60, xc40, s60, s90, v60, v90, polestar, sedan, suv, t5, t6, battery replacement, on call, volvo on call

**Scoring:** Each boost term +1, each penalty term −2. Net &lt; 0 → skip with `passenger_car_irrelevant`.

**Strict merge:** `forum_thread` is only allowed if `truck_relevance_score >= 2` (`STRICT_MERGE_MIN_TRUCK_RELEVANCE_FOR_FORUM`). Reddit and similar forums typically score 0 or negative and are already skipped by denylist or passenger-car rule.

---

## Examples of URLs that would now be **blocked**

| URL / type | Reason |
|------------|--------|
| `https://www.reddit.com/r/Volvo/comments/13jnm04/are_new_volvos_really_unreliable/` | `denylist_truck:social_car_forum` (reddit.com) |
| `https://www.reddit.com/r/Volvo/comments/1376kne/volvo_on_call_battery_replacement/` | `denylist_truck:social_car_forum` |
| `https://www.volvocars.com/...` | `denylist_truck:passenger_car_oem` |
| `https://polestar.com/...` | `denylist_truck:passenger_car` |
| `https://swedespeed.com/...` | `denylist_truck:car_forum` |
| Any URL with title/snippet like "XC90 battery replacement" / "Polestar tuning" | `passenger_car_irrelevant` (negative truck relevance) |

---

## Examples of URLs that would still **qualify** (if returned by search)

| URL / type | Reason |
|------------|--------|
| `https://www.volvotrucks.us/media/.../body-builder/...pdf` | OEM domain, truck content, positive relevance |
| `https://static.nhtsa.gov/odi/rcl/.../RCRIT-24V396-7191.pdf` | Gov recall, truck recall queries |
| `https://www.thetruckersreport.com/.../volvo-d13-fault...` | Truck forum on allowlist, query is truck-specific; would need truck_relevance ≥ 2 for strict merge if classified as forum_thread |

---

## Reporting additions

- **Top blocked domains (truck denylist):** Counts per domain for records skipped due to `denylist_truck:*`.
- **Passenger-car false positives (skipped):** Count and sample of URLs skipped for negative truck relevance.
- **Kept URLs rejected from strict merge:** Kept records that would not be merged in strict mode (e.g. forum_thread with truck_relevance &lt; 2).
- **Query families by truck relevance (kept only):** Per-family sum of `truck_relevance_score` and kept count.
- Summary table: rows for "Blocked (truck denylist)" and "Passenger-car irrelevant (skipped)".

---

## Compatibility

- Existing output formats (e.g. `volvo_search_results.json`, `volvo_discovery_report.md`) unchanged; new fields: `truck_relevance_score` on records, `blocked_domains_truck`, `passenger_car_skipped_count`, `passenger_car_skipped_sample`, `query_to_family`, `rejected_from_strict_merge` in run_metadata.
- Merge flow and downstream pipeline (download, extract, classify, review, build_import_pack) unchanged.
- Strict merge: same `STRICT_MERGE_SOURCE_TYPES`; forum_thread now requires `truck_relevance_score >= 2` to be merged.
