"""
Top-level orchestration CLI for the truck document collection tool.

Runs pipeline stages in order for one brand or all brands: discover →
download → classify → extract_text → extract_candidates → review_queue →
build_import_pack. Supports --brand, --stage, --all, --force. Fails cleanly.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from scripts.gather.config import DATA_ROOT, get_brand_by_slug, list_brands

# ---------------------------------------------------------------------------
# Stage order and names
# ---------------------------------------------------------------------------
STAGES = (
    "discover",
    "download",
    "classify",
    "extract_text",
    "extract_candidates",
    "review_queue",
    "build_import_pack",
)


def _progress(msg: str) -> None:
    print(msg, flush=True)


def _run_stage(
    stage: str,
    brand_slug: str,
    data_root: Path,
    force: bool,
    config: object,
) -> None:
    """Run a single stage for one brand. Raises on failure."""
    if stage == "discover":
        from scripts.gather.discover_docs import discover_brand
        discover_brand(config, data_root, max_pages=None, dry_run=False)
        return
    if stage == "download":
        from scripts.gather.download_docs import DEFAULT_USER_AGENT, download_brand
        download_brand(brand_slug, data_root, user_agent=DEFAULT_USER_AGENT, force=force, dry_run=False)
        return
    if stage == "classify":
        from scripts.gather.classify_docs import classify_brand
        classify_brand(brand_slug, data_root, include_content_sample=True, dry_run=False)
        return
    if stage == "extract_text":
        from scripts.gather.extract_text import extract_brand
        extract_brand(brand_slug, data_root, force=force, dry_run=False)
        return
    if stage == "extract_candidates":
        from scripts.gather.extract_candidates import extract_candidates_for_brand
        extract_candidates_for_brand(
            brand_slug, data_root,
            include_procedures=True,
            include_subsystem_hints=True,
            dry_run=False,
        )
        return
    if stage == "review_queue":
        from scripts.gather.review_queue import generate_queue_for_brand
        generate_queue_for_brand(brand_slug, data_root, dry_run=False)
        return
    if stage == "build_import_pack":
        from scripts.gather.build_import_pack import build_pack_for_brand
        build_pack_for_brand(brand_slug, data_root, include_needs_review=False, dry_run=False)
        return
    raise ValueError(f"Unknown stage: {stage}")


def run_pipeline(
    brands: list[str],
    stages: list[str],
    data_root: Path,
    force: bool,
) -> None:
    """
    Run the given stages in order for each brand. Exits on first failure.
    """
    for stage in stages:
        _progress(f"--- Stage: {stage} ---")
        for slug in brands:
            _progress(f"  [{stage}] {slug}")
            try:
                config = get_brand_by_slug(slug)
            except KeyError:
                _progress(f"  ERROR: Unknown brand {slug}")
                sys.exit(1)
            try:
                _run_stage(stage, slug, data_root, force, config)
            except Exception as e:
                _progress(f"  ERROR: {stage} failed for {slug}: {e}")
                raise
        _progress(f"--- Done: {stage} ---")
    _progress("Pipeline complete.")


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Run the truck document collection pipeline (discover → download → classify → extract_text → extract_candidates → review_queue → build_import_pack).",
    )
    p.add_argument(
        "--brand",
        type=str,
        metavar="SLUG",
        help="Run for a single brand (e.g. volvo, freightliner).",
    )
    p.add_argument(
        "--all",
        action="store_true",
        dest="all_brands",
        help="Run for all configured brands.",
    )
    p.add_argument(
        "--stage",
        type=str,
        choices=STAGES,
        metavar="STAGE",
        help="Run only this stage (default: run all stages in order).",
    )
    p.add_argument(
        "--force",
        action="store_true",
        help="Pass force to download and extract_text (re-download, re-extract).",
    )
    p.add_argument(
        "--data-root",
        type=Path,
        default=DATA_ROOT,
        metavar="DIR",
        help="Data root directory (default: project data/).",
    )
    args = p.parse_args()
    if not args.brand and not args.all_brands:
        p.error("Specify --brand SLUG or --all")
    if args.brand and args.all_brands:
        p.error("Specify either --brand or --all, not both.")
    return args


def main() -> None:
    args = _parse_args()
    data_root = args.data_root.resolve()

    if args.brand:
        try:
            get_brand_by_slug(args.brand)
        except KeyError:
            print(f"ERROR: Unknown brand: {args.brand}", file=sys.stderr, flush=True)
            sys.exit(1)
        brands = [args.brand]
    else:
        brands = [c.slug for c in list_brands()]

    stages = [args.stage] if args.stage else list(STAGES)
    _progress(f"Brands: {', '.join(brands)}")
    _progress(f"Stages: {' → '.join(stages)}")
    _progress("")

    try:
        run_pipeline(brands, stages, data_root, force=args.force)
    except Exception:
        sys.exit(1)


if __name__ == "__main__":
    main()
