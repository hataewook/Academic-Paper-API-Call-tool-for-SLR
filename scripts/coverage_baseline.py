#!/usr/bin/env python3
"""Report what percentage of baseline.csv papers appear in <outdir>/merge.csv.

Matches each baseline row against merge.csv using:
  1. Normalised DOI when both sides have one.
  2. Normalised title (lowercase, alphanumeric only) as fallback.

Usage:
  ./coverage_baseline.py --outdir results1
  ./coverage_baseline.py --outdir results1 --baseline baseline.csv
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from pathlib import Path


def project_root() -> Path:
    return Path(__file__).resolve().parents[1]


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Compute baseline coverage in <outdir>/merge.csv.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--outdir", required=True, help="Directory containing merge.csv (relative paths from project root).")
    parser.add_argument("--baseline", default="baseline.csv", help="Baseline CSV path (relative paths from project root).")
    parser.add_argument("--merge-name", default="merge.csv", help="Merge CSV filename inside --outdir.")
    parser.add_argument("--max-show", type=int, default=20, help="Max unmatched/matched titles to print (0 = all).")
    return parser.parse_args(argv)


def resolve(path: str) -> Path:
    p = Path(path)
    if not p.is_absolute():
        p = project_root() / p
    return p


def normalize_doi(value: str) -> str:
    doi = (value or "").strip().lower()
    doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", doi)
    doi = re.sub(r"^doi:\s*", "", doi)
    return doi.rstrip(".")


def normalize_title(value: str) -> str:
    title = (value or "").strip().lower()
    title = re.sub(r"<[^>]+>", "", title)
    title = re.sub(r"[^a-z0-9]+", " ", title)
    return re.sub(r"\s+", " ", title).strip()


# merge.csv uses display names for its headline columns; map them back to the
# snake_case keys used internally. baseline.csv (already snake_case) passes
# through unchanged because none of its headers appear as a key here.
MERGE_DISPLAY_TO_INTERNAL = {
    "DB Source": "source_db",
    "Title": "title",
    "Author(s)": "authors",
    "Year": "year",
    "DOI": "doi",
    "Abstract": "abstract",
}


def normalize_columns(row: dict[str, str]) -> dict[str, str]:
    return {MERGE_DISPLAY_TO_INTERNAL.get(k, k): v for k, v in row.items()}


def read_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        raise SystemExit(f"File not found: {path}")
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return [normalize_columns(r) for r in csv.DictReader(fh)]


def build_merge_indices(rows: list[dict[str, str]]) -> tuple[set[str], set[str]]:
    doi_set: set[str] = set()
    title_set: set[str] = set()
    for row in rows:
        doi = normalize_doi(row.get("doi", ""))
        if doi:
            doi_set.add(doi)
        title = normalize_title(row.get("title", ""))
        if title:
            title_set.add(title)
    return doi_set, title_set


def match_baseline_row(row: dict[str, str], doi_set: set[str], title_set: set[str]) -> str:
    doi = normalize_doi(row.get("doi", ""))
    if doi and doi in doi_set:
        return "doi"
    title = normalize_title(row.get("title", ""))
    if title and title in title_set:
        return "title"
    return ""


def run(args: argparse.Namespace) -> int:
    outdir = resolve(args.outdir)
    merge_path = outdir / args.merge_name
    baseline_path = resolve(args.baseline)

    print(f"Baseline: {baseline_path}", file=sys.stderr)
    print(f"Merge   : {merge_path}", file=sys.stderr)

    baseline_rows = read_rows(baseline_path)
    merge_rows = read_rows(merge_path)

    doi_set, title_set = build_merge_indices(merge_rows)

    matched: list[tuple[dict[str, str], str]] = []
    unmatched: list[dict[str, str]] = []
    for row in baseline_rows:
        how = match_baseline_row(row, doi_set, title_set)
        if how:
            matched.append((row, how))
        else:
            unmatched.append(row)

    total = len(baseline_rows)
    n_matched = len(matched)
    pct = (n_matched / total * 100.0) if total else 0.0

    print()
    print("=" * 70)
    print(f"Baseline rows   : {total}")
    print(f"Merge rows      : {len(merge_rows)}")
    print(f"Matched         : {n_matched} ({pct:.2f}%)")
    print(f"  by DOI        : {sum(1 for _, h in matched if h == 'doi')}")
    print(f"  by title      : {sum(1 for _, h in matched if h == 'title')}")
    print(f"Unmatched       : {len(unmatched)}")
    print("=" * 70)

    limit = args.max_show or len(unmatched)
    if matched:
        print(f"\nMatched (showing up to {limit}):")
        for row, how in matched[:limit]:
            print(f"  [{row.get('year', ''):>4}] [{how:>5}] {row.get('title', '')[:90]}")
    if unmatched:
        print(f"\nUnmatched (showing up to {limit}):")
        for row in unmatched[:limit]:
            print(f"  [{row.get('year', ''):>4}] {row.get('title', '')[:90]}")
    return 0


def main(argv: list[str]) -> int:
    return run(parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
