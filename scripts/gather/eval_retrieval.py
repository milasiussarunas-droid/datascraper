"""
Volvo retrieval evaluation for TruckHelpNow.

Runs keyword-based retrieval over the import pack and doc index to evaluate
whether discovery + pipeline improved retrieval quality. Outputs structured
results for VOLVO_RETRIEVAL_EVALUATION.md.

Ranking: query-type-aware weighting with exact-code boost and high-trust
source boost for diagnostic relevance.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

# Query types for ranking
QT_EXACT_CODE = "exact_code"
QT_SPN_FMI = "spn_fmi"
QT_RECALL = "recall"
QT_WIRING_ELECTRICAL = "wiring_electrical"
QT_GENERAL = "general"

# High-trust source types (match index doc_type from classification)
TRUSTED_DOC_TYPES_EXACT = frozenset({
    "oem_doc", "government_recall", "service_bulletin", "electrical_ecu_manual",
    "dtc_fault_codes", "recall", "wiring_manual", "wiring_diagram", "diagnostic_software",
})
TRUSTED_DOC_TYPES_RECALL = frozenset({"government_recall", "service_bulletin", "recall", "oem_doc"})
# Boost for wiring/electrical
TRUSTED_DOC_TYPES_WIRING = frozenset({"electrical_ecu_manual", "wiring_manual", "wiring_diagram", "oem_doc", "body_builder_manual"})
# Forum penalty when no exact match (exact-code queries)
FORUM_DOC_TYPES = frozenset({"forum_thread"})

EXACT_MATCH_BONUS = 6.0
SOURCE_BOOST_TRUSTED = 2.0
SOURCE_PENALTY_FORUM_NO_MATCH = 1.5


def _normalize_path(s: str) -> str:
    return (s or "").replace("\\", "/").strip().lower()


def detect_query_type(query: str) -> str:
    """Classify query for ranking: exact_code, spn_fmi, recall, wiring_electrical, general."""
    q = (query or "").strip().upper()
    if not q:
        return QT_GENERAL
    # OBD/P-code: P followed by digits and optional letters (e.g. P1B72, P04D900)
    if re.match(r"^P[A-Z0-9]{4,6}$", q.replace(" ", "")):
        return QT_EXACT_CODE
    # SPN/FMI pattern
    if re.search(r"SPN\s*\d+", q) and re.search(r"FMI\s*\d+", q):
        return QT_SPN_FMI
    if re.search(r"SPN\s*\d+", q) or re.search(r"FMI\s*\d+", q):
        return QT_SPN_FMI
    # MID/PID/FMI
    if re.search(r"MID\s*\d+", q) or re.search(r"PID\s*\d+", q):
        return QT_SPN_FMI
    # Recall
    if "RECALL" in q or "NHTSA" in q or "CAMPAIGN" in q:
        return QT_RECALL
    # Wiring/electrical
    if any(x in q.lower() for x in ("wiring", "electrical", "vecu", "section 3", "ecu")):
        return QT_WIRING_ELECTRICAL
    return QT_GENERAL


def expand_query_terms(query: str) -> list[str]:
    """Expand terms for rare exact codes (e.g. P1B72) and keep SPN/FMI terms."""
    q = (query or "").strip()
    terms = re.findall(r"[A-Za-z0-9]+", q)
    terms = [t for t in terms if len(t) > 1 or t.isdigit()]
    if not terms:
        return [q.lower()]
    # P-code: single canonical form so exact match wins
    norm = q.replace(" ", "").upper()
    if re.match(r"^P[A-Z0-9]{4,6}$", norm):
        return [norm.lower()]
    return [t.lower() for t in terms]


def _normalize_code(s: str) -> str:
    return (s or "").upper().replace(" ", "").replace("-", "").replace(":", "")


def has_exact_code_match(record: dict, query: str, query_type: str) -> bool:
    """True if record's display_code or canonical_fault_code matches the query code."""
    q = _normalize_code(query or "")
    if not q:
        return False
    display = _normalize_code(record.get("display_code") or "")
    canonical = _normalize_code(record.get("canonical_fault_code") or "")
    raw = _normalize_code(record.get("raw_code") or "")
    for code in (display, canonical, raw):
        if not code:
            continue
        if query_type == QT_EXACT_CODE and (q in code or code in q):
            return True
        if query_type == QT_SPN_FMI and (q in code or code in q):
            return True
    return False


def source_boost(doc_type: str, query_type: str, has_exact_match: bool) -> float:
    """Apply source-type boost/penalty for query-type-aware ranking."""
    dt = (doc_type or "unknown").strip().lower()
    if query_type == QT_EXACT_CODE:
        if dt in TRUSTED_DOC_TYPES_EXACT:
            return SOURCE_BOOST_TRUSTED
        if dt in FORUM_DOC_TYPES and not has_exact_match:
            return -SOURCE_PENALTY_FORUM_NO_MATCH
    if query_type == QT_SPN_FMI:
        if dt in TRUSTED_DOC_TYPES_EXACT:
            return SOURCE_BOOST_TRUSTED
        if dt in FORUM_DOC_TYPES and not has_exact_match:
            return -SOURCE_PENALTY_FORUM_NO_MATCH
    if query_type == QT_RECALL and dt in TRUSTED_DOC_TYPES_RECALL:
        return SOURCE_BOOST_TRUSTED
    if query_type == QT_WIRING_ELECTRICAL and dt in TRUSTED_DOC_TYPES_WIRING:
        return SOURCE_BOOST_TRUSTED
    return 0.0


def load_pack(data_root: Path) -> list[dict]:
    path = data_root / "import_packs" / "volvo" / "pack.json"
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return data.get("records", [])


def load_index(data_root: Path) -> list[dict]:
    path = data_root / "doc_index" / "volvo_discovered.json"
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def web_discovered_doc_paths(index: list[dict]) -> set[str]:
    """Paths (normalized) for docs that came from web-search discovery (have source_query)."""
    out = set()
    for e in index:
        if not e.get("source_query"):
            continue
        p = e.get("local_file_path") or e.get("discovered_url") or ""
        if p:
            out.add(_normalize_path(p))
    return out


def doc_path_to_meta(index: list[dict]) -> dict[str, dict]:
    """Map normalized path -> { doc_type, domain, title }."""
    meta = {}
    for e in index:
        p = e.get("local_file_path") or e.get("discovered_url") or ""
        if not p:
            continue
        key = _normalize_path(p)
        domain = (e.get("source_domain") or e.get("discovered_url") or "")
        if "://" in domain:
            from urllib.parse import urlparse
            domain = urlparse(domain).netloc or domain
        meta[key] = {
            "doc_type": e.get("doc_type") or "unknown",
            "domain": domain,
            "title": (e.get("title") or "")[:80],
        }
    return meta


def score_record(record: dict, query_terms: list[str]) -> float:
    """
    Score a pack record for a query.
    Prefer exact code matches: 3.0 for code field match, then 0.6 description, 0.5 title, 0.3 elsewhere.
    """
    text_parts = []
    for k in ("description", "title", "display_code", "canonical_fault_code", "raw_code", "subsystem"):
        v = record.get(k)
        if v is not None and isinstance(v, str):
            text_parts.append(v.lower())
    src = _normalize_path(
        record.get("source_document_title")
        or (record.get("_provenance") or {}).get("source_document")
        or ""
    )
    text_parts.append(src)
    combined = " ".join(text_parts)
    score = 0.0
    for term in query_terms:
        t = term.lower()
        if not t:
            continue
        # Exact code match in display/canonical/raw gets highest weight
        if record.get("display_code") and t in (record.get("display_code") or "").lower():
            score += 3.0
        elif record.get("canonical_fault_code") and t in (record.get("canonical_fault_code") or "").lower():
            score += 3.0
        elif record.get("raw_code") and t in (record.get("raw_code") or "").lower():
            score += 3.0
        elif t in combined:
            if t in (record.get("description") or "").lower():
                score += 0.6
            elif t in (record.get("title") or "").lower():
                score += 0.5
            else:
                score += 0.3
    return score


def run_retrieval(
    pack: list[dict],
    index: list[dict],
    web_paths: set[str],
    path_meta: dict[str, dict],
    query: str,
    top_k: int = 10,
) -> list[dict]:
    """Return top_k pack records for query with query-type-aware ranking."""
    query_type = detect_query_type(query)
    terms = expand_query_terms(query)
    scored = []
    for r in pack:
        base = score_record(r, terms)
        src = _normalize_path(
            r.get("source_document_title")
            or (r.get("_provenance") or {}).get("source_document")
            or ""
        )
        meta = path_meta.get(src) or {}
        doc_type = meta.get("doc_type") or (r.get("_provenance") or {}).get("source_doc_type") or "unknown"
        has_exact = has_exact_code_match(r, query, query_type)
        exact_bonus = EXACT_MATCH_BONUS if (has_exact and query_type in (QT_EXACT_CODE, QT_SPN_FMI)) else 0.0
        src_adj = source_boost(doc_type, query_type, has_exact)
        final = base + exact_bonus + src_adj
        if final <= 0:
            continue
        from_web = src in web_paths
        scored.append({
            "record": r,
            "score": final,
            "doc_type": doc_type,
            "domain": meta.get("domain", ""),
            "source_document": src[:80] if src else "",
            "from_web_discovery": from_web,
        })
    scored.sort(key=lambda x: (-x["score"], x["record"].get("canonical_fault_code") or ""))
    out = []
    for i, item in enumerate(scored[:top_k]):
        r = item["record"]
        out.append({
            "rank": i + 1,
            "score": round(item["score"], 2),
            "canonical_fault_code": r.get("canonical_fault_code"),
            "display_code": r.get("display_code"),
            "description_snippet": (r.get("description") or "")[:120],
            "source_document": item["source_document"],
            "doc_type": item["doc_type"],
            "domain": item["domain"],
            "from_web_discovery": item["from_web_discovery"],
        })
    return out


# 10–15 realistic Volvo diagnostic evaluation queries
EVAL_QUERIES = [
    ("P04D900", "OBD code example"),
    ("SPN 1234 FMI 2", "SPN/FMI example"),
    ("SPN 51 FMI 3", "SPN/FMI example"),
    ("D13 fault code", "Volvo D13 fault-code style"),
    ("D13 engine fault", "Volvo D13 fault-code style"),
    ("VECU electrical", "VECU/electrical symptom"),
    ("VECU fault", "VECU/electrical symptom"),
    ("section 3 electrical", "VECU/electrical manual"),
    ("recall NHTSA Volvo", "recall-related"),
    ("Volvo recall campaign", "recall-related"),
    ("intermittent electrical", "intermittent accessory/electrical failure"),
    ("wiring diagram", "wiring/body-builder"),
    ("body builder manual", "wiring/body-builder"),
    ("P1B72", "OBD code from pack"),
    ("cruise control", "symptom/parameter"),
]


def main() -> None:
    ap = argparse.ArgumentParser(description="Volvo retrieval evaluation")
    ap.add_argument("--data-root", type=Path, default=Path("data"), help="Data root")
    ap.add_argument("--top-k", type=int, default=8, help="Top K results per query")
    ap.add_argument("--out", type=Path, help="Write JSON results here")
    args = ap.parse_args()
    data_root = args.data_root.resolve()

    pack = load_pack(data_root)
    index = load_index(data_root)
    web_paths = web_discovered_doc_paths(index)
    path_meta = doc_path_to_meta(index)

    results = {
        "summary": {
            "pack_records": len(pack),
            "index_docs": len(index),
            "web_discovered_doc_paths": len(web_paths),
        },
        "queries": [],
    }
    for query, category in EVAL_QUERIES:
        hits = run_retrieval(pack, index, web_paths, path_meta, query, top_k=args.top_k)
        results["queries"].append({
            "query": query,
            "category": category,
            "top_k": hits,
            "any_from_web": any(h.get("from_web_discovery") for h in hits),
        })

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(results, f, indent=2, ensure_ascii=False)
        print(f"Wrote {args.out}")
    else:
        print(json.dumps(results, indent=2, ensure_ascii=False)[:4000])


if __name__ == "__main__":
    main()
