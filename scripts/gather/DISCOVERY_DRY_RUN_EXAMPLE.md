# Example dry-run merge summary

Run:

```bash
export SERPAPI_API_KEY=your_key
python -m scripts.gather.search_discovery --queries "site:volvotrucks.us volvo vnl pdf" --top-n 5 --dry-run-merge
```

Example console output:

```
2026-03-11 12:00:00 [INFO] __main__: Search: site:volvotrucks.us volvo vnl pdf (top 5)
2026-03-11 12:00:01 [INFO] __main__:   google: 5 results
2026-03-11 12:00:02 [INFO] __main__:   [dry-run] would merge: https://www.volvotrucks.us/media/vtna/files/shared/body-builder/manuals/2025/vnr-electric-final.pdf
2026-03-11 12:00:02 [INFO] __main__:     reasons: trust_score=4, source_type=oem_doc, accessible, pdf_or_html
2026-03-11 12:00:03 [INFO] __main__:   [dry-run] would merge: https://www.volvotrucks.us/parts-and-services/services/body-builder-support/
2026-03-11 12:00:03 [INFO] __main__:     reasons: trust_score=4, source_type=oem_doc, accessible, pdf_or_html
2026-03-11 12:00:04 [INFO] __main__: Dry-run: 2 URLs would be merged
2026-03-11 12:00:04 [INFO] __main__: Wrote data/discovery/volvo_search_results.json (5 records)
2026-03-11 12:00:04 [INFO] __main__: Wrote data/discovery/volvo_discovery_report.md
```

Report section **Merge candidates**:

```markdown
## Merge candidates

URLs that would be merged (dry-run). Reasons: trust_score, source_type, accessible, pdf_or_html.

- https://www.volvotrucks.us/media/vtna/files/shared/body-builder/manuals/2025/vnr-electric-final.pdf
  - trust_score=4, source_type=oem_doc, accessible, pdf_or_html | oem_doc trust=4
- https://www.volvotrucks.us/parts-and-services/services/body-builder-support/
  - trust_score=4, source_type=oem_doc, accessible, pdf_or_html | oem_doc trust=4
```

With **--strict-merge** the same run only merges records that have `trust_score >= 3` and `source_type` in `{oem_doc, government_recall, service_bulletin, wiring_manual, electrical_ecu_manual, forum_thread}`.
