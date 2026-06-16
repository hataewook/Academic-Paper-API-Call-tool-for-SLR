#!/usr/bin/env python3
"""Merge unified per-DB result CSVs into a single deduplicated ``merge.csv``.

Reads every ``<db>.csv`` under --outdir (skipping ``merge.csv`` itself), dedupes
by union-find over two equivalence relations — DOI match, OR same normalised
title plus same first-author last name (year is ignored) — and writes the merged
table back to ``<outdir>/merge.csv``.

When the same paper appears in multiple DBs, the ``source_db``, ``db_id``, and
``matched_terms`` columns accumulate the values from each match (semicolon-
separated, deduped). All other columns take the first non-empty value seen.

Usage:

  ./merge_csvs.py --outdir results1
  ./merge_csvs.py --outdir results1 --output-name merged_2026
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from pathlib import Path
from typing import Iterable

CSV_FIELDS = [
    "source_db",
    "db_id",
    "doi",
    "title",
    "first_author",
    "authors",
    "venue",
    "document_type",
    "publication_date",
    "year",
    "volume",
    "issue",
    "pages",
    "issn",
    "publisher",
    "language",
    "cited_by_count",
    "is_open_access",
    "keywords",
    "abstract",
    "url",
    "matched_terms",
]

# Final merge.csv presentation: the six headline columns up front in display
# names, with the remaining snake_case fields preserved in schema order behind.
MERGE_OUTPUT_ORDER = [
    "source_db",
    "title",
    "authors",
    "year",
    "doi",
    "abstract",
    "db_id",
    "first_author",
    "venue",
    "document_type",
    "publication_date",
    "volume",
    "issue",
    "pages",
    "issn",
    "publisher",
    "language",
    "cited_by_count",
    "is_open_access",
    "keywords",
    "url",
    "matched_terms",
]

MERGE_DISPLAY_NAMES = {
    "source_db": "DB Source",
    "title": "Title",
    "authors": "Author(s)",
    "year": "Year",
    "doi": "DOI",
    "abstract": "Abstract",
}

ACCUMULATING_FIELDS = {"source_db", "db_id", "matched_terms"}

# Citation coverage differs across DBs (CrossRef tends to undercount vs Scopus/
# Semantic Scholar). Take the maximum reported count across the merged sources
# rather than the first one seen.
MAX_FIELDS = {"cited_by_count"}

# --- Topic-anchor field filter (Stage-1 noise reduction) -------------------
# Some DBs (Springer all-fields, CrossRef bibliographic) match the SLR anchor
# terms in full text or peripheral metadata, pulling in papers that only mention
# "metaverse" in passing or not at all (proceedings front-matter, generic 3D/5G
# work). We keep a row only if a core anchor term appears in the title, author
# keywords, or abstract -- which operationalises the exclusion criterion
# "mentions metaverse as a term only". Core terms mirror resource/search_query.txt
# ("metaverse*", "post-metaverse", "post metaverse", "next-generation metaverse"
# all contain the substring "metaverse"); update both together if the query changes.
CORE_ANCHOR_TERMS = ("metaverse", "immersive internet", "spatial internet", "virtual universe")
CORE_ANCHOR_RE = re.compile("|".join(re.escape(t) for t in CORE_ANCHOR_TERMS), re.IGNORECASE)

# --- Non-article junk filter (Stage-1 cleanup) -----------------------------
# Drop entries that are not substantive papers: proceedings/book front-matter,
# indexes, prefaces, editorial board pages, errata/corrigenda/retractions, and
# whole-conference container records. Kept deliberately conservative (matched on
# unambiguous title prefixes / container patterns) so in-scope reviews, editorials
# with real content, and law/finance papers (e.g. "Copyright in the Metaverse")
# are NOT removed.
JUNK_TITLE_RE = re.compile(
    r"^\s*\d*\s*(index|about the (editor|author)|front\s*matter|back\s*matter|"
    r"table of contents|editorial board|list of (contributor|reviewer|figure|table)|"
    r"preface|foreword|author index|subject index|keyword index|title page|"
    r"guest editorial|erratum|corrigendum|retraction|withdrawn)\b",
    re.IGNORECASE,
)
JUNK_TITLE_PREFIX_RE = re.compile(
    r"^\s*(correction to|corrigendum to|retraction notice|retraction:|erratum to|withdrawal notice)",
    re.IGNORECASE,
)
CONF_CONTAINER_RE = re.compile(
    r"^\s*\d+(st|nd|rd|th)\s+(international|annual|ieee|acm|world|european|asian|national)\b"
    r".{0,80}?\b(conference|congress|workshop|symposium|proceedings|colloquium)\b",
    re.IGNORECASE,
)
JUNK_DOCTYPE_RE = re.compile(
    r"\b(front[- ]?matter|back[- ]?matter|book[- ]?review|table of contents|"
    r"erratum|corrigendum|retraction)\b",
    re.IGNORECASE,
)


def has_topic_anchor(row: dict[str, str]) -> bool:
    """True if a core anchor term appears in the title, keywords, or abstract."""
    for field in ("title", "keywords", "abstract"):
        if CORE_ANCHOR_RE.search(row.get(field, "") or ""):
            return True
    return False


def is_non_article(row: dict[str, str]) -> bool:
    """True for front-matter, indexes, errata, and whole-conference container records."""
    title = (row.get("title") or "").strip()
    if not title:
        return True
    if JUNK_TITLE_RE.search(title) or JUNK_TITLE_PREFIX_RE.search(title):
        return True
    if CONF_CONTAINER_RE.search(title):
        return True
    if JUNK_DOCTYPE_RE.search(row.get("document_type") or ""):
        return True
    return False


def project_root() -> Path:
    return Path(__file__).resolve().parents[1]


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Merge per-DB CSVs in --outdir and write a deduplicated merge.csv.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--outdir",
        required=True,
        help="Directory containing per-DB CSVs (relative paths resolved from project root).",
    )
    parser.add_argument(
        "--output-name",
        default="merge",
        help="Output filename (without extension).",
    )
    parser.add_argument(
        "--include",
        nargs="+",
        help="Restrict input to these specific filenames (e.g. scopus.csv springer.csv).",
    )
    parser.add_argument(
        "--no-field-filter",
        action="store_true",
        help="Disable the topic-anchor filter (keep rows even if no core term is in title/keywords/abstract).",
    )
    parser.add_argument(
        "--no-junk-filter",
        action="store_true",
        help="Disable the non-article filter (keep front-matter, indexes, errata, conference containers).",
    )
    return parser.parse_args(argv)


def resolve_outdir(raw: str) -> Path:
    path = Path(raw)
    if not path.is_absolute():
        path = project_root() / path
    if not path.exists():
        raise SystemExit(f"--outdir does not exist: {path}")
    if not path.is_dir():
        raise SystemExit(f"--outdir is not a directory: {path}")
    return path


def discover_inputs(outdir: Path, include: list[str] | None, output_name: str) -> list[Path]:
    if include:
        files = [outdir / name for name in include]
        missing = [f for f in files if not f.exists()]
        if missing:
            raise SystemExit(f"Missing input file(s): {', '.join(str(m) for m in missing)}")
        return files
    # Skip derived outputs, not just merge.csv: classify_axes.py writes
    # merge_classified.csv with display-name columns (DB Source/Title/...), which
    # would fail the internal-schema check if re-ingested as an input.
    skip = {f"{output_name}.csv", "merge.csv", "merge_classified.csv"}
    return sorted(p for p in outdir.glob("*.csv") if p.name not in skip)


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


def normalize_first_author(value: str) -> str:
    """Reduce a first-author string to its (likely) last-name token, lowercased.

    Handles formats: ``Last, F.``, ``F. Last``, ``First Last``, plain ``Last``.
    """
    s = (value or "").strip().lower()
    if not s:
        return ""
    if "," in s:
        head = s.split(",", 1)[0]
        head = re.sub(r"[^a-zà-ÿ\-' ]+", "", head)
        head = re.sub(r"\s+", " ", head).strip()
        if head:
            return head
    tokens = re.findall(r"[a-zà-ÿ\-']{2,}", s)
    return tokens[-1] if tokens else ""


def keys_for_row(row: dict[str, str]) -> list[str]:
    """Return all equivalence keys for a row.

    Two equivalence relations:
      * DOI match — both rows share a normalised DOI.
      * Title + first-author match — same normalised title AND same first-author
        last-name (year is intentionally ignored).
    Any matching key triggers a merge. Rows with neither key fall into their own
    singleton group.
    """
    keys: list[str] = []
    doi = normalize_doi(row.get("doi", ""))
    if doi:
        keys.append(f"doi:{doi}")
    title = normalize_title(row.get("title", ""))
    author = normalize_first_author(row.get("first_author", ""))
    if title and author:
        keys.append(f"ta:{title}|{author}")
    return keys


def _find(parent: dict[str, str], x: str) -> str:
    while parent[x] != x:
        parent[x] = parent[parent[x]]
        x = parent[x]
    return x


def _union(parent: dict[str, str], a: str, b: str) -> None:
    ra, rb = _find(parent, a), _find(parent, b)
    if ra != rb:
        parent[ra] = rb


def merge_into(existing: dict[str, str], incoming: dict[str, str]) -> None:
    for field in CSV_FIELDS:
        new_val = (incoming.get(field) or "").strip()
        if not new_val:
            continue
        if field in ACCUMULATING_FIELDS:
            seen = {part.strip() for part in (existing.get(field) or "").split(";") if part.strip()}
            for part in new_val.split(";"):
                part = part.strip()
                if part and part not in seen:
                    seen.add(part)
            existing[field] = "; ".join(sorted(seen))
        elif field in MAX_FIELDS:
            try:
                existing[field] = str(max(int(existing.get(field) or 0), int(new_val)))
            except ValueError:
                if not (existing.get(field) or "").strip():
                    existing[field] = new_val
        else:
            if not (existing.get(field) or "").strip():
                existing[field] = new_val


def read_rows(path: Path) -> Iterable[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        missing = [f for f in CSV_FIELDS if f not in (reader.fieldnames or [])]
        if missing:
            raise SystemExit(
                f"{path.name} is missing required columns {missing}. "
                f"Re-run the corresponding search_*.py to regenerate it."
            )
        for row in reader:
            yield {field: (row.get(field) or "") for field in CSV_FIELDS}


def write_csv(rows: Iterable[dict[str, str]], output_path: Path) -> int:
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


def run(args: argparse.Namespace) -> int:
    outdir = resolve_outdir(args.outdir)
    output_path = outdir / f"{args.output_name}.csv"

    inputs = discover_inputs(outdir, args.include, args.output_name)
    if not inputs:
        raise SystemExit(f"No input CSVs found in {outdir}")

    print(f"Outdir: {outdir}", file=sys.stderr)
    print(f"Inputs: {[p.name for p in inputs]}", file=sys.stderr)

    parent: dict[str, str] = {}
    all_rows: list[dict[str, str]] = []
    seen_keys: set[str] = set()
    per_file_total = 0
    dropped_no_anchor = 0
    dropped_non_article = 0

    for path in inputs:
        rows_in_file = 0
        new_in_file = 0
        merged_in_file = 0
        dropped_in_file = 0
        for row in read_rows(path):
            rows_in_file += 1
            per_file_total += 1
            if not args.no_field_filter and not has_topic_anchor(row):
                dropped_no_anchor += 1
                dropped_in_file += 1
                continue
            if not args.no_junk_filter and is_non_article(row):
                dropped_non_article += 1
                dropped_in_file += 1
                continue
            idx = len(all_rows)
            row_token = f"row:{idx}"
            parent[row_token] = row_token
            keys = keys_for_row(row)
            was_dup = any(k in seen_keys for k in keys)
            for k in keys:
                if k not in parent:
                    parent[k] = k
                _union(parent, row_token, k)
                seen_keys.add(k)
            all_rows.append(row)
            if was_dup:
                merged_in_file += 1
            else:
                new_in_file += 1
        print(
            f"  {path.name:<30} rows={rows_in_file:>6}  new={new_in_file:>6}  "
            f"merged_into_existing={merged_in_file:>5}  filtered={dropped_in_file:>5}",
            file=sys.stderr,
        )

    # Second pass: for any normalized title with at least one empty-first_author row,
    # merge every group that contains a row with that title. Implements the rule
    # "if either side has empty first_author, same title (regardless of DOI) -> dup".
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

    merged_rows: list[dict[str, str]] = []
    for group in groups.values():
        canonical = dict(group[0])
        for other in group[1:]:
            merge_into(canonical, other)
        merged_rows.append(canonical)

    merged_rows.sort(
        key=lambda r: (
            -(int(r["year"]) if (r.get("year") or "").isdigit() else 0),
            (r.get("title") or "").lower(),
        )
    )
    written = write_csv(merged_rows, output_path)

    filtered_total = dropped_no_anchor + dropped_non_article
    kept_for_dedup = per_file_total - filtered_total
    deduped = kept_for_dedup - written
    print(file=sys.stderr)
    print(f"Total rows read       : {per_file_total}", file=sys.stderr)
    print(
        f"Filtered out          : {filtered_total} "
        f"(no topic anchor: {dropped_no_anchor}, non-article: {dropped_non_article})",
        file=sys.stderr,
    )
    print(f"Duplicates removed    : {deduped}", file=sys.stderr)
    print(f"Unique rows written   : {written}  -> {output_path}", file=sys.stderr)
    return 0


def main(argv: list[str]) -> int:
    return run(parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
