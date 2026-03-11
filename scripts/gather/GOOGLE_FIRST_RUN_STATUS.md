# Google-First Volvo Discovery Run — Status

## Google was NOT used

**SERPAPI_API_KEY is not set** in the environment. Discovery did **not** run with Google as the primary provider.

- **Check:** `SERPAPI_API_KEY present: False` (length 0).
- **Consequence:** The script would have used DDGS only. A full workflow was **not** run as “Google-first” because that would be misleading.
- **Guard:** Use `--require-google` when you intend a Google-first run. If the key is missing, the script exits with a clear error instead of silently using DDGS.

---

## How to run a real Google-first workflow

1. **Set the API key** (PowerShell):
   ```powershell
   $env:SERPAPI_API_KEY = "your-serpapi-key-here"
   ```
   Or set it in your system/user environment so it persists.

2. **Run the full workflow with Google required:**
   ```powershell
   # Discovery (dry-run merge) — fails if SERPAPI_API_KEY not set
   python -m scripts.gather.search_discovery --require-google --top-n 10 --dry-run-merge

   # Discovery + strict merge
   python -m scripts.gather.search_discovery --require-google --top-n 10 --merge --strict-merge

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

3. **Confirm Google was used:** In `data/discovery/volvo_discovery_report.md`, check “Provider used per query”. For Google-first, the provider should be `google` (not `ddgs`) for queries that return results.

---

## Comparison (not run — no Google results)

Because the key was missing, no Google-first run was performed. There are no new numbers to compare.

After you run with `SERPAPI_API_KEY` set and `--require-google`, you can compare:

- **DDGS-only tightened run (last run):** 13 discovered, 0 kept (13 blocked denylist), 0 merged.
- **Google-first run (to be done):** discovered URLs, kept URLs, blocked denylist, passenger-car skips, strict-merge qualified, merged, newly downloaded, docs producing candidates, pack records from new discovery, evaluation queries improved.

---

## Exact commands that would be run (when key is set)

```powershell
python -m scripts.gather.search_discovery --require-google --top-n 10 --dry-run-merge
python -m scripts.gather.search_discovery --require-google --top-n 10 --merge --strict-merge
python -m scripts.gather.download_docs --brand volvo
python -m scripts.gather.extract_text --brand volvo
python -m scripts.gather.extract_candidates --brand volvo
python -m scripts.gather.classify_docs --brand volvo
python -m scripts.gather.review_queue --brand volvo
python -m scripts.gather.build_import_pack --brand volvo
python -m scripts.gather.eval_retrieval --data-root data --top-k 8 --out data/volvo_retrieval_eval.json
```

---

## Files changed

| File | Change |
|------|--------|
| `scripts/gather/search_discovery.py` | Added `--require-google` CLI flag. When set and not `--report-only`, the script checks `SERPAPI_API_KEY` and exits with code 1 and a clear error message if the key is missing. |
| `scripts/gather/GOOGLE_FIRST_RUN_STATUS.md` | **New** — states that Google was not used (key missing), how to set the key and run the workflow, and the exact commands. |

---

## Next bottleneck (unchanged)

**Discovery quality / search provider.** Until a run is done with **SERPAPI_API_KEY** set (and `--require-google` so the run is actually Google-first), we do not have evidence that Google improves discovery yield or retrieval. DDGS-only runs with tightened rules correctly block junk but return 0 OEM/NHTSA results for site-limited and filetype queries. The next step is to set the key, run the commands above, then compare discovery and retrieval to the DDGS-only tightened run.
