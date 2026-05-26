#!/usr/bin/env python3
"""Combine multiple ``<run>/merge.csv`` outputs into a single deduplicated CSV.

Use this after running ``run_all.py`` several times with different keyword sets
or on different days. The script reads each input ``merge.csv``, translates its
display headers (``DB Source``, ``Title``, ``Author(s)``, ``Year``, ``DOI``,
``Abstract``) back to internal snake_case, applies the same DOI / title+author
union-find dedup as ``merge_csvs.py``, and writes a combined ``merge.csv`` with
display headers restored.

Usage:

  # Explicit list of run directories (each must contain merge.csv).
  ./combine_runs.py --inputs result_meta_0 result_meta_1 result_xr_0 \\
                    --output result_combined

  # Glob pattern (relative to project root) — useful when there are many runs.
  ./combine_runs.py --pattern "result_*_*" --output result_combined

The output is written as ``<output>/merge.csv`` (filename overridable via
``--output-name``).
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path
from typing import Iterable

# Reuse helpers and constants from merge_csvs.py (same directory).
sys.path.insert(0, str(Path(__file__).resolve().parent))
from merge_csvs import (  # noqa: E402
    MERGE_DISPLAY_NAMES,
    MERGE_OUTPUT_ORDER,
    _find,
    _union,
    keys_for_row,
    merge_into,
    normalize_first_author,
    normalize_title,
    project_root,
)

# Inverse mapping for reading merge.csv (display header -> internal snake_case).
MERGE_DISPLAY_TO_INTERNAL = {v: k for k, v in MERGE_DISPLAY_NAMES.items()}


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Combine multiple run merge.csv files into one deduplicated merge.csv.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--inputs",
        nargs="+",
        help="One or more outdir paths (each must contain merge.csv). "
             "Relative paths are resolved from the project root.",
    )
    parser.add_argument(
        "--pattern",
        help="Glob pattern (relative to project root) selecting outdir directories. "
             "Alternative or addition to --inputs.",
    )
    parser.add_argument(
        "--output",
        required=True,
        help="Output outdir path. ``<output>/merge.csv`` will be written.",
    )
    parser.add_argument(
        "--output-name",
        default="merge",
        help="Output filename without extension.",
    )
    parser.add_argument(
        "--merge-name",
        default="merge.csv",
        help="Filename to look for inside each input directory.",
    )
    return parser.parse_args(argv)


def resolve(path: str) -> Path:
    p = Path(path)
    if not p.is_absolute():
        p = project_root() / p
    return p


def resolve_inputs(args: argparse.Namespace) -> list[Path]:
    """Resolve --inputs and --pattern into a list of merge.csv file paths."""
    dirs: list[Path] = []
    if args.inputs:
        for raw in args.inputs:
            dirs.append(resolve(raw))
    if args.pattern:
        for match in sorted(project_root().glob(args.pattern)):
            if match.is_dir() and match not in dirs:
                dirs.append(match)
    if not dirs:
        raise SystemExit("No inputs. Pass --inputs and/or --pattern.")

    csv_paths: list[Path] = []
    missing: list[Path] = []
    for d in dirs:
        merge_csv = d / args.merge_name
        if not merge_csv.exists():
            missing.append(d)
            continue
        csv_paths.append(merge_csv)

    if missing:
        print(f"warn: skipping {len(missing)} dir(s) without {args.merge_name}:", file=sys.stderr)
        for d in missing:
            print(f"  - {d}", file=sys.stderr)
    if not csv_paths:
        raise SystemExit(f"None of the input directories contained {args.merge_name}.")
    return csv_paths


def normalize_row(row: dict[str, str]) -> dict[str, str]:
    """Translate display headers back to internal snake_case keys."""
    return {MERGE_DISPLAY_TO_INTERNAL.get(k, k): v for k, v in row.items()}


def read_rows(path: Path) -> Iterable[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames is None:
            raise SystemExit(f"{path} has no header row.")
        for row in reader:
            yield normalize_row(row)


def write_csv(rows: list[dict[str, str]], output_path: Path) -> int:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    headers = [MERGE_DISPLAY_NAMES.get(k, k) for k in MERGE_OUTPUT_ORDER]
    count = 0
    with output_path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh, quoting=csv.QUOTE_ALL)
        writer.writerow(headers)
        for row in rows:
            writer.writerow([
                (row.get(k) or "").replace("\r\n", " ").replace("\n", " ").strip()
                for k in MERGE_OUTPUT_ORDER
            ])
            count += 1
    return count


def dedup_rows(all_rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """Apply the same union-find dedup as merge_csvs.py: DOI match OR
    (normalized title + first-author last name). Then run the empty-author
    fallback pass to collapse rows that share a title where at least one side
    has no first_author."""
    parent: dict[str, str] = {}
    seen_keys: set[str] = set()

    for idx, row in enumerate(all_rows):
        row_token = f"row:{idx}"
        parent[row_token] = row_token
        for k in keys_for_row(row):
            if k not in parent:
                parent[k] = k
            _union(parent, row_token, k)
            seen_keys.add(k)

    # Empty-first_author title fallback pass (mirrors merge_csvs.py).
    title_groups: dict[str, set[str]] = {}
    title_has_empty: dict[str, bool] = {}
    for idx, row in enumerate(all_rows):
        t = normalize_title(row.get("title", ""))
        if not t:
            continue
        root = _find(parent, f"row:{idx}")
        title_groups.setdefault(t, set()).add(root)
        if not normalize_first_author(row.get("first_author", "")):
            title_has_empty[t] = True
    for t, roots in title_groups.items():
        if not title_has_empty.get(t) or len(roots) <= 1:
            continue
        roots_iter = iter(roots)
        base = next(roots_iter)
        for other in roots_iter:
            _union(parent, base, other)

    groups: dict[str, list[dict[str, str]]] = {}
    for idx, row in enumerate(all_rows):
        root = _find(parent, f"row:{idx}")
        groups.setdefault(root, []).append(row)

    merged: list[dict[str, str]] = []
    for group in groups.values():
        canonical = dict(group[0])
        for other in group[1:]:
            merge_into(canonical, other)
        merged.append(canonical)
    return merged


def run(args: argparse.Namespace) -> int:
    csv_paths = resolve_inputs(args)
    output_dir = resolve(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{args.output_name}.csv"

    print(f"Inputs ({len(csv_paths)}):")
    for p in csv_paths:
        print(f"  - {p}")
    print(f"Output: {output_path}")
    print()

    all_rows: list[dict[str, str]] = []
    per_file_total = 0

    for path in csv_paths:
        rows_in_file = list(read_rows(path))
        per_file_total += len(rows_in_file)
        all_rows.extend(rows_in_file)
        label = f"{path.parent.name}/{path.name}"
        print(f"  {label:<40} rows={len(rows_in_file):>6}")

    merged_rows = dedup_rows(all_rows)
    merged_rows.sort(
        key=lambda r: (
            -(int(r["year"]) if (r.get("year") or "").isdigit() else 0),
            (r.get("title") or "").lower(),
        )
    )
    written = write_csv(merged_rows, output_path)

    deduped = per_file_total - written
    print()
    print(f"Total rows read       : {per_file_total}")
    print(f"Duplicates removed    : {deduped}")
    print(f"Unique rows written   : {written}  -> {output_path}")
    return 0


def main(argv: list[str]) -> int:
    return run(parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
