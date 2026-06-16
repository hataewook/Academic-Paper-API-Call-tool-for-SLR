#!/usr/bin/env python3
"""Run CrossRef API searches for SLR keyword terms and save the merged CSV.

Default behaviour:
  * Find the most recently modified ``query/*.txt`` translation file.
  * Extract the ``[crossref]`` term list and ``[crossref_filter]`` block.
  * Issue one ``query.title=<term>`` request per term, paginate with
    cursor=*, deduplicate by DOI, and write a timestamped CSV under ``resource/``.
    (``query.title`` restricts matching to the title field, which keeps the SLR
    anchor terms out of full-text/all-metadata matches that flood the results.)

Usage examples:

  # Default: latest query/*.txt, polite-pool email already wired in.
  ./search_crossref.py

  # Limit to 50 records per term for a smoke test.
  ./search_crossref.py --max-per-term 50 --output-name crossref_test

  # Override terms manually.
  ./search_crossref.py --terms metaverse "spatial internet" --year-from 2020 --year-to 2026

CrossRef API basics:
  * No API key required.
  * Polite-pool User-Agent contains ``mailto:`` (better rate limits, fewer 429s).
  * Cursor-based deep paging via ``cursor=*`` -> ``message.next-cursor``.
  * ``rows`` capped at 1000 per request.
  * ``filter=from-pub-date:YYYY-MM-DD,until-pub-date:YYYY-MM-DD`` is natively
    supported (no premium tier).

Docs: https://api.crossref.org/swagger-ui/index.html
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

POLITE_EMAIL = "" # Set this to your email address to identify your requests to CrossRef and get better rate limits.
USER_AGENT = f"postmetaverse-slr/1.0 (mailto:{POLITE_EMAIL})"
CROSSREF_WORKS_URL = "https://api.crossref.org/works"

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


def project_root() -> Path:
    return Path(__file__).resolve().parents[1]


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Search CrossRef for SLR terms and save the merged CSV.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--query-file", help="Translation file to read terms from. Defaults to the latest query/*.txt.")
    parser.add_argument(
        "--terms",
        nargs="+",
        help="Override terms (one per CrossRef bibliographic query). Skips parsing of --query-file.",
    )
    parser.add_argument("--year-from", type=int, help="Override the from-pub-date year (e.g. 2018).")
    parser.add_argument("--year-to", type=int, help="Override the until-pub-date year (e.g. 2026).")
    parser.add_argument(
        "--no-exclusion-filter",
        action="store_true",
        help="Disable client-side filtering against [crossref_exclusion_terms] from the query file.",
    )
    parser.add_argument(
        "--no-type-filter",
        action="store_true",
        help="Disable filtering of non-article CrossRef records (journal-issue, journal, proceedings, etc.).",
    )
    parser.add_argument(
        "--no-relevance-filter",
        action="store_true",
        help="Disable the title/abstract relevance filter. By default, query.title's relevance-ranked "
             "long tail is pruned: only items whose title/abstract contains the term are kept, and paging "
             "stops once a page has zero matches (prevents multi-word terms pulling >1M off-topic rows).",
    )
    parser.add_argument("--rows", type=int, default=1000, help="Records per request (CrossRef max 1000).")
    parser.add_argument("--max-per-term", type=int, default=0, help="Stop a term after N records (0 = all).")
    parser.add_argument("--max-results", type=int, default=0, help="Stop overall after N merged records (0 = all).")
    parser.add_argument(
        "--outdir",
        default="resource",
        help="Directory where {db}.csv will be saved (created if missing).",
    )
    parser.add_argument(
        "--save-raw",
        action="store_true",
        help="Also write raw JSON pages (one folder per term) for debugging.",
    )
    parser.add_argument("--timeout", type=int, default=60, help="Per-request timeout in seconds.")
    parser.add_argument("--max-retries", type=int, default=5, help="Retries per request on 429/5xx errors.")
    parser.add_argument("--sleep", type=float, default=0.2, help="Seconds to sleep between successful pages.")
    return parser.parse_args(argv)


def latest_query_file(query_dir: Path) -> Path:
    if not query_dir.exists():
        raise SystemExit(f"Query directory does not exist: {query_dir}")
    candidates = sorted(query_dir.glob("*.txt"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not candidates:
        raise SystemExit(f"No *.txt files found in {query_dir}")
    return candidates[0]


SECTION_HEADER_RE = re.compile(r"^\[([^\]]+)\]\s*$")


def parse_translation_file(path: Path) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.rstrip()
        header = SECTION_HEADER_RE.match(line.strip())
        if header:
            current = header.group(1).strip().lower()
            sections.setdefault(current, [])
            continue
        if current is None:
            continue
        stripped = line.strip()
        if not stripped:
            continue
        sections[current].append(stripped)
    return sections


def parse_crossref_filter(filter_lines: list[str], year_from: int | None, year_to: int | None) -> str:
    if year_from or year_to:
        from_year = year_from or 1900
        to_year = year_to or datetime.now().year
        return f"from-pub-date:{from_year}-01-01,until-pub-date:{to_year}-12-31"
    for line in filter_lines:
        match = re.search(r"filter\s*=\s*([^\s]+)", line, re.IGNORECASE)
        if match:
            return match.group(1)
    return ""


def section_terms(sections: dict[str, list[str]], key: str) -> list[str]:
    """Return the term list of a section, dropping ``#`` comment lines and blanks."""
    return [t for t in sections.get(key, []) if t and not t.startswith("#")]


def resolve_inputs(args: argparse.Namespace) -> tuple[list[str], str, list[str], Path | None]:
    if args.terms:
        terms = [t.strip() for t in args.terms if t and t.strip()]
        crossref_filter = parse_crossref_filter([], args.year_from, args.year_to)
        return terms, crossref_filter, [], None

    query_path = Path(args.query_file) if args.query_file else latest_query_file(project_root() / "query")
    if not query_path.exists():
        raise SystemExit(f"Query file does not exist: {query_path}")
    sections = parse_translation_file(query_path)
    terms = section_terms(sections, "crossref")
    if not terms:
        raise SystemExit(f"No [crossref] section found in {query_path}")
    exclusions = section_terms(sections, "crossref_exclusion_terms")
    crossref_filter = parse_crossref_filter(
        sections.get("crossref_filter", []), args.year_from, args.year_to
    )
    if not crossref_filter and (args.year_from or args.year_to):
        crossref_filter = parse_crossref_filter([], args.year_from, args.year_to)
    return terms, crossref_filter, exclusions, query_path


_NORM_RE = re.compile(r"[\s\-]+")


def _norm(text: str) -> str:
    return _NORM_RE.sub(" ", (text or "").lower()).strip()


def term_in_item(item: dict[str, Any], term: str) -> bool:
    """True if the (hyphen/space-normalised) term appears in the item title or abstract.

    query.title is relevance-ranked, so the low-relevance tail lacks the term entirely.
    Keeping only genuine matches — and letting the caller stop once a page has none —
    prevents multi-word terms ("immersive internet") from pulling in >1M off-topic rows.
    """
    title = first_string(item.get("title"))
    abstract = clean_abstract(item.get("abstract", "") or "")
    return _norm(term) in _norm(f"{title} {abstract}")


def matches_exclusion(row: dict[str, str], exclusions: list[str]) -> bool:
    if not exclusions:
        return False
    haystack = " ".join((row.get("title") or "", row.get("abstract") or "")).lower()
    return any(term.lower() in haystack for term in exclusions)


# CrossRef item types that are not article-level publications. These are
# indexed at the journal-issue, journal, proceedings, book-series, or report-series
# level rather than as individual papers and pollute SLR results.
NON_ARTICLE_CROSSREF_TYPES = frozenset({
    "journal",
    "journal-issue",
    "journal-volume",
    "book-series",
    "book-set",
    "proceedings",
    "proceedings-series",
    "report-series",
    "standard-series",
})


def should_skip_crossref_item(item: dict[str, Any]) -> tuple[bool, str]:
    """Return (skip, reason) for non-article CrossRef records.

    Drops:
      * items with no usable title (covers issue-level DOIs like ``10.x/m.v5i2``)
      * items whose ``type`` is not an article-level publication
    """
    titles = item.get("title")
    has_title = isinstance(titles, list) and any(
        isinstance(t, str) and t.strip() for t in titles
    )
    if not has_title:
        return True, "no_title"
    item_type = str(item.get("type", "")).strip().lower()
    if item_type in NON_ARTICLE_CROSSREF_TYPES:
        return True, f"type={item_type}"
    return False, ""


def build_request(term: str, crossref_filter: str, rows: int, cursor: str) -> urllib.request.Request:
    params: list[tuple[str, str]] = [
        ("query.title", term),
        ("rows", str(rows)),
        ("cursor", cursor),
        ("mailto", POLITE_EMAIL),
    ]
    if crossref_filter:
        params.append(("filter", crossref_filter))
    url = f"{CROSSREF_WORKS_URL}?{urllib.parse.urlencode(params)}"
    headers = {
        "Accept": "application/json",
        "User-Agent": USER_AGENT,
    }
    return urllib.request.Request(url, headers=headers, method="GET")


def fetch_page(
    term: str,
    crossref_filter: str,
    rows: int,
    cursor: str,
    timeout: int,
    max_retries: int,
) -> dict[str, Any]:
    last_error: Exception | None = None
    for attempt in range(1, max_retries + 1):
        request = build_request(term, crossref_filter, rows, cursor)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                payload = response.read().decode("utf-8")
                return json.loads(payload)
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
            if exc.code in (429, 500, 502, 503, 504):
                wait = retry_delay(exc, attempt)
                print(
                    f"  HTTP {exc.code} on attempt {attempt}/{max_retries}; sleeping {wait:.1f}s",
                    file=sys.stderr,
                )
                time.sleep(wait)
                last_error = exc
                continue
            raise SystemExit(f"CrossRef HTTP {exc.code}: {body[:500]}") from exc
        except urllib.error.URLError as exc:
            wait = min(2**attempt, 30)
            print(f"  Network error on attempt {attempt}/{max_retries}: {exc}; sleeping {wait}s", file=sys.stderr)
            time.sleep(wait)
            last_error = exc
    raise SystemExit(f"Giving up after {max_retries} retries. Last error: {last_error}")


def retry_delay(exc: urllib.error.HTTPError, attempt: int) -> float:
    retry_after = exc.headers.get("Retry-After") if exc.headers else None
    if retry_after:
        try:
            return max(1.0, float(retry_after))
        except ValueError:
            pass
    return min(2**attempt, 60)


def first_string(value: Any) -> str:
    if isinstance(value, list) and value:
        return str(value[0])
    if isinstance(value, str):
        return value
    return ""


def join_strings(value: Any) -> str:
    if isinstance(value, list):
        return "; ".join(str(v) for v in value if v)
    if isinstance(value, str):
        return value
    return ""


def join_authors(authors: Any) -> tuple[str, str]:
    if not isinstance(authors, list):
        return "", ""
    formatted: list[str] = []
    for author in authors:
        if not isinstance(author, dict):
            continue
        family = author.get("family") or ""
        given = author.get("given") or ""
        if family and given:
            formatted.append(f"{family}, {given}")
        elif family:
            formatted.append(family)
        elif given:
            formatted.append(given)
        elif author.get("name"):
            formatted.append(str(author["name"]))
    return (formatted[0] if formatted else ""), "; ".join(formatted)


def parts_to_date(parts: Any) -> str:
    if not isinstance(parts, dict):
        return ""
    date_parts = parts.get("date-parts")
    if not isinstance(date_parts, list) or not date_parts:
        return ""
    inner = date_parts[0]
    if not isinstance(inner, list) or not inner:
        return ""
    pieces = [f"{int(p):02d}" if isinstance(p, int) and p > 0 else str(p) for p in inner]
    if not pieces:
        return ""
    if len(pieces) >= 1 and len(pieces[0]) <= 4:
        pieces[0] = str(inner[0])
    return "-".join(pieces)


def year_from_parts(parts: Any) -> str:
    if not isinstance(parts, dict):
        return ""
    date_parts = parts.get("date-parts")
    if isinstance(date_parts, list) and date_parts:
        first = date_parts[0]
        if isinstance(first, list) and first:
            try:
                return str(int(first[0]))
            except (TypeError, ValueError):
                return ""
    return ""


def clean_abstract(text: str) -> str:
    if not text:
        return ""
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def to_row(item: dict[str, Any], matched_term: str) -> dict[str, str]:
    first_author, all_authors = join_authors(item.get("author"))
    issued = item.get("issued") or {}
    return {
        "source_db": "crossref",
        "db_id": item.get("DOI", ""),
        "doi": item.get("DOI", ""),
        "title": first_string(item.get("title")),
        "first_author": first_author,
        "authors": all_authors,
        "venue": first_string(item.get("container-title")),
        "document_type": item.get("type", ""),
        "publication_date": parts_to_date(issued)
        or parts_to_date(item.get("published-online"))
        or parts_to_date(item.get("published-print")),
        "year": year_from_parts(issued),
        "volume": item.get("volume", ""),
        "issue": item.get("issue", ""),
        "pages": item.get("page", ""),
        "issn": join_strings(item.get("ISSN")),
        "publisher": item.get("publisher", ""),
        "language": item.get("language", ""),
        "cited_by_count": item.get("is-referenced-by-count", ""),
        "is_open_access": "",
        "keywords": join_strings(item.get("subject")),
        "abstract": clean_abstract(item.get("abstract", "") or ""),
        "url": item.get("URL", ""),
        "matched_terms": matched_term,
    }


def stringify_row(row: dict[str, Any]) -> dict[str, str]:
    return {k: ("" if v is None else str(v)).replace("\r\n", " ").replace("\n", " ").strip() for k, v in row.items()}


def write_csv(rows: Iterable[dict[str, str]], output_path: Path) -> int:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with output_path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_FIELDS, quoting=csv.QUOTE_ALL)
        writer.writeheader()
        for row in rows:
            writer.writerow(stringify_row(row))
            count += 1
    return count


def merge_term_into(merged: dict[str, dict[str, str]], row: dict[str, str]) -> bool:
    key = row["doi"] or f"_no_doi_{row['title'].lower()}_{row['year']}"
    if not key:
        return False
    if key in merged:
        existing = merged[key]
        seen = {t for t in existing["matched_terms"].split("; ") if t}
        for t in row["matched_terms"].split("; "):
            if t and t not in seen:
                seen.add(t)
        existing["matched_terms"] = "; ".join(sorted(seen))
        return False
    merged[key] = row
    return True


def run(args: argparse.Namespace) -> int:
    terms, crossref_filter, exclusions, source_path = resolve_inputs(args)
    if args.no_exclusion_filter:
        exclusions = []

    output_dir = Path(args.outdir)
    if not output_dir.is_absolute():
        output_dir = project_root() / output_dir
    output_dir.mkdir(parents=True, exist_ok=True)
    csv_path = output_dir / "crossref.csv"
    raw_dir = output_dir / "crossref_raw" if args.save_raw else None

    print(f"Polite pool: {USER_AGENT}", file=sys.stderr)
    if source_path:
        print(f"Query source: {source_path}", file=sys.stderr)
    print(f"Terms ({len(terms)}): {terms}", file=sys.stderr)
    if exclusions:
        print(f"Exclusion terms ({len(exclusions)}): {exclusions}", file=sys.stderr)
    print(f"Filter: {crossref_filter or '(none)'}", file=sys.stderr)
    print(f"Output: {csv_path}", file=sys.stderr)

    merged: dict[str, dict[str, str]] = {}
    rows = max(1, min(1000, args.rows))
    skipped_exclusion_total = 0
    skipped_type_total = 0
    skipped_irrelevant_total = 0
    skipped_type_reasons: dict[str, int] = {}

    for term in terms:
        if args.max_results and len(merged) >= args.max_results:
            break
        cursor = "*"
        collected_for_term = 0
        page_index = 0
        total_for_term: int | None = None
        skipped_exclusion = 0
        print(f"\n[{term}] starting", file=sys.stderr)
        while True:
            if args.max_per_term and collected_for_term >= args.max_per_term:
                break
            if args.max_results and len(merged) >= args.max_results:
                break

            request_rows = rows
            if args.max_per_term:
                request_rows = min(request_rows, args.max_per_term - collected_for_term)
            if request_rows <= 0:
                break

            payload = fetch_page(
                term=term,
                crossref_filter=crossref_filter,
                rows=request_rows,
                cursor=cursor,
                timeout=args.timeout,
                max_retries=args.max_retries,
            )
            message = payload.get("message", {})
            if total_for_term is None:
                total_for_term = int(message.get("total-results", 0) or 0)
                print(f"  total-results: {total_for_term}", file=sys.stderr)

            if raw_dir is not None:
                raw_dir.mkdir(parents=True, exist_ok=True)
                safe_term = re.sub(r"[^A-Za-z0-9]+", "_", term).strip("_") or "term"
                page_index += 1
                (raw_dir / f"{safe_term}_p{page_index:04d}.json").write_text(
                    json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
                )

            items = message.get("items", []) or []
            if not items:
                break

            new_in_page = 0
            skipped_type_in_page = 0
            relevant_in_page = 0
            for item in items:
                if not args.no_type_filter:
                    skip, reason = should_skip_crossref_item(item)
                    if skip:
                        skipped_type_in_page += 1
                        skipped_type_total += 1
                        skipped_type_reasons[reason] = skipped_type_reasons.get(reason, 0) + 1
                        collected_for_term += 1
                        continue
                if not args.no_relevance_filter and not term_in_item(item, term):
                    skipped_irrelevant_total += 1
                    collected_for_term += 1
                    continue
                relevant_in_page += 1
                row = to_row(item, term)
                if matches_exclusion(row, exclusions):
                    skipped_exclusion += 1
                    skipped_exclusion_total += 1
                    collected_for_term += 1
                    continue
                if merge_term_into(merged, row):
                    new_in_page += 1
                collected_for_term += 1
                if args.max_per_term and collected_for_term >= args.max_per_term:
                    break
                if args.max_results and len(merged) >= args.max_results:
                    break

            print(
                f"  page got={len(items)} relevant={relevant_in_page} new_unique={new_in_page} "
                f"skipped_type={skipped_type_in_page} "
                f"skipped_exclusion={skipped_exclusion} "
                f"term_collected={collected_for_term} merged_total={len(merged)}",
                file=sys.stderr,
            )

            # query.title is relevance-ranked: once a full page has no title/abstract
            # match, the rest is off-topic tail -> stop paging this term.
            if not args.no_relevance_filter and relevant_in_page == 0:
                print(f"  [{term}] relevance exhausted (0 matches in page); stopping term", file=sys.stderr)
                break

            next_cursor = message.get("next-cursor")
            if not next_cursor or len(items) < request_rows:
                break
            cursor = next_cursor
            if args.sleep > 0:
                time.sleep(args.sleep)

    written = write_csv(merged.values(), csv_path)
    print(
        f"\nWrote {written} unique rows to {csv_path} "
        f"(skipped by exclusion filter: {skipped_exclusion_total}, "
        f"skipped by type/title filter: {skipped_type_total}, "
        f"skipped by relevance filter: {skipped_irrelevant_total})",
        file=sys.stderr,
    )
    if skipped_type_reasons:
        reason_summary = ", ".join(f"{r}={n}" for r, n in sorted(skipped_type_reasons.items()))
        print(f"  type/title filter breakdown: {reason_summary}", file=sys.stderr)
    return 0


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
