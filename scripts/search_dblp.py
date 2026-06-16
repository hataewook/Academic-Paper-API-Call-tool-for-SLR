#!/usr/bin/env python3
"""Run DBLP publication searches for SLR keyword terms and save the merged CSV.

Default behaviour:
  * Find the most recently modified ``query/*.txt`` translation file.
  * Read the ``[dblp]`` term list and the year range from ``[dblp_filter]``.
  * Issue one ``q=<term>`` request per term, paginate via offset (``f``/``h``),
    apply the year range client-side, dedupe by DOI/key, write a timestamped
    CSV under ``resource/``.

Usage examples:

  # Default: latest query/*.txt, no extra config.
  ./search_dblp.py

  # Smoke test: 50 records per term.
  ./search_dblp.py --max-per-term 50 --output-name dblp_test

  # Override terms/years.
  ./search_dblp.py --terms metaverse "spatial internet" --year-from 2020 --year-to 2026

DBLP API notes:
  * No API key required.
  * Endpoint:  https://dblp.org/search/publ/api  (format=json)
  * Boolean operators and year filtering are NOT supported inside ``q`` — run
    one term per request and filter client-side.
  * Pagination via ``f`` (first hit, 0-based) and ``h`` (hits per page, max 1000).
  * Deep paging is limited to roughly the first 10,000 hits per query; for very
    common terms the API returns ``status.code=414`` once that limit is hit.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
import http.client
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

DBLP_PUBL_URL = "https://dblp.org/search/publ/api"
USER_AGENT = "postmetaverse-slr/1.0"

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
        description="Search DBLP and save the merged results as CSV.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--query-file",
        help="Translation file to read terms from. Defaults to the latest query/*.txt.",
    )
    parser.add_argument(
        "--terms",
        nargs="+",
        help="Override terms (one per DBLP query). Skips parsing of --query-file.",
    )
    parser.add_argument("--year-from", type=int, help="Override the lower year bound.")
    parser.add_argument("--year-to", type=int, help="Override the upper year bound.")
    parser.add_argument(
        "--no-exclusion-filter",
        action="store_true",
        help="Disable client-side filtering against [dblp_exclusion_terms] from the query file.",
    )
    parser.add_argument("--rows", type=int, default=1000, help="Hits per request (DBLP max 1000).")
    parser.add_argument("--max-per-term", type=int, default=0, help="Stop a term after N hits (0 = all).")
    parser.add_argument("--max-results", type=int, default=0, help="Stop overall after N merged results (0 = all).")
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
    parser.add_argument("--sleep", type=float, default=0.5, help="Seconds to sleep between successful pages.")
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


def parse_year_range(filter_lines: list[str]) -> tuple[int | None, int | None]:
    for line in filter_lines:
        match = re.search(r"year\s*[:=]\s*(\d{4})\s*-\s*(\d{4})", line, re.IGNORECASE)
        if match:
            return int(match.group(1)), int(match.group(2))
        match = re.search(r"year\s*[:=]\s*(\d{4})", line, re.IGNORECASE)
        if match:
            year = int(match.group(1))
            return year, year
    return None, None


def section_terms(sections: dict[str, list[str]], key: str) -> list[str]:
    """Return the term list of a section, dropping ``#`` comment lines and blanks."""
    return [t for t in sections.get(key, []) if t and not t.startswith("#")]


def resolve_inputs(
    args: argparse.Namespace,
) -> tuple[list[str], int | None, int | None, list[str], Path | None]:
    if args.terms:
        terms = [t.strip() for t in args.terms if t and t.strip()]
        return terms, args.year_from, args.year_to, [], None

    query_path = Path(args.query_file) if args.query_file else latest_query_file(project_root() / "query")
    sections = parse_translation_file(query_path)
    terms = section_terms(sections, "dblp")
    if not terms:
        raise SystemExit(f"No [dblp] section found in {query_path}")
    exclusions = section_terms(sections, "dblp_exclusion_terms")

    if args.year_from is not None or args.year_to is not None:
        return terms, args.year_from, args.year_to, exclusions, query_path
    yf, yt = parse_year_range(sections.get("dblp_filter", []))
    return terms, yf, yt, exclusions, query_path


def matches_exclusion(row: dict[str, str], exclusions: list[str]) -> bool:
    if not exclusions:
        return False
    haystack = (row.get("title", "") or "").lower()
    return any(term.lower() in haystack for term in exclusions)


def build_request(term: str, first: int, hits: int) -> urllib.request.Request:
    params = {
        "q": term,
        "format": "json",
        "h": str(hits),
        "f": str(first),
        "c": "0",
    }
    url = f"{DBLP_PUBL_URL}?{urllib.parse.urlencode(params)}"
    headers = {
        "Accept": "application/json",
        "User-Agent": USER_AGENT,
    }
    return urllib.request.Request(url, headers=headers, method="GET")


def fetch_page(
    term: str,
    first: int,
    hits: int,
    timeout: int,
    max_retries: int,
) -> dict[str, Any]:
    last_error: Exception | None = None
    for attempt in range(1, max_retries + 1):
        request = build_request(term, first, hits)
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
            raise SystemExit(f"DBLP HTTP {exc.code}: {body[:500]}") from exc
        except (urllib.error.URLError, http.client.HTTPException, OSError) as exc:
            # DBLP throttles by resetting the connection mid-read (ConnectionResetError /
            # RemoteDisconnected), which is an OSError, not a URLError -- catch it and back off.
            wait = min(2**attempt, 60)
            print(f"  Connection/network error on attempt {attempt}/{max_retries}: {exc}; sleeping {wait}s", file=sys.stderr)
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
    # DBLP rate-limits aggressively; back off longer (up to 120s) before giving up.
    return min(2**attempt, 120)


def hits_block(payload: dict[str, Any]) -> dict[str, Any]:
    result = payload.get("result")
    if not isinstance(result, dict):
        return {}
    hits = result.get("hits")
    return hits if isinstance(hits, dict) else {}


def total_results(payload: dict[str, Any]) -> int:
    block = hits_block(payload)
    try:
        return int(block.get("@total", 0))
    except (TypeError, ValueError):
        return 0


def page_hits(payload: dict[str, Any]) -> list[dict[str, Any]]:
    block = hits_block(payload)
    hits = block.get("hit")
    if isinstance(hits, dict):
        return [hits]
    if isinstance(hits, list):
        return hits
    return []


def join_authors(authors_field: Any) -> tuple[str, str]:
    """DBLP returns either {'author': dict|list} or a string."""
    if not authors_field:
        return "", ""
    if isinstance(authors_field, str):
        return authors_field, authors_field
    if isinstance(authors_field, dict):
        author = authors_field.get("author")
        if isinstance(author, list):
            names = [author_name(a) for a in author]
        else:
            names = [author_name(author)] if author else []
    elif isinstance(authors_field, list):
        names = [author_name(a) for a in authors_field]
    else:
        names = []
    names = [n for n in names if n]
    return (names[0] if names else ""), "; ".join(names)


def author_name(value: Any) -> str:
    if isinstance(value, dict):
        for key in ("text", "#text", "name"):
            if value.get(key):
                return str(value[key])
        return ""
    if isinstance(value, str):
        return value
    return ""


def venue_text(value: Any) -> str:
    if isinstance(value, list):
        return "; ".join(str(v) for v in value if v)
    if isinstance(value, dict):
        for key in ("text", "#text", "title"):
            if value.get(key):
                return str(value[key])
        return ""
    return str(value or "")


def to_row(hit: dict[str, Any], matched_term: str) -> dict[str, str]:
    info = hit.get("info") if isinstance(hit, dict) else {}
    if not isinstance(info, dict):
        info = {}
    first_author, all_authors = join_authors(info.get("authors"))
    access = info.get("access", "")
    is_oa = "true" if access == "open" else ("false" if access else "")
    return {
        "source_db": "dblp",
        "db_id": info.get("key", ""),
        "doi": info.get("doi", ""),
        "title": str(info.get("title", "") or "").rstrip(". "),
        "first_author": first_author,
        "authors": all_authors,
        "venue": venue_text(info.get("venue")),
        "document_type": info.get("type", ""),
        "publication_date": "",
        "year": str(info.get("year", "") or ""),
        "volume": info.get("volume", ""),
        "issue": info.get("number", ""),
        "pages": info.get("pages", ""),
        "issn": "",
        "publisher": "",
        "language": "",
        "cited_by_count": "",
        "is_open_access": is_oa,
        "keywords": "",
        "abstract": "",
        "url": info.get("ee", "") or info.get("url", ""),
        "matched_terms": matched_term,
    }


def stringify_row(row: dict[str, Any]) -> dict[str, str]:
    return {k: ("" if v is None else str(v)).replace("\r\n", " ").replace("\n", " ").strip() for k, v in row.items()}


def in_year_range(year_str: str, year_from: int | None, year_to: int | None) -> bool:
    if year_from is None and year_to is None:
        return True
    try:
        year = int(year_str)
    except (TypeError, ValueError):
        return False
    if year_from is not None and year < year_from:
        return False
    if year_to is not None and year > year_to:
        return False
    return True


def merge_term_into(merged: dict[str, dict[str, str]], row: dict[str, str]) -> bool:
    key = (row["doi"].lower() if row["doi"] else "") or row["db_id"] or f"{row['title'].lower()}|{row['year']}"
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


def run(args: argparse.Namespace) -> int:
    terms, year_from, year_to, exclusions, source_path = resolve_inputs(args)
    if args.no_exclusion_filter:
        exclusions = []

    output_dir = Path(args.outdir)
    if not output_dir.is_absolute():
        output_dir = project_root() / output_dir
    output_dir.mkdir(parents=True, exist_ok=True)
    csv_path = output_dir / "dblp.csv"
    raw_dir = output_dir / "dblp_raw" if args.save_raw else None

    if source_path:
        print(f"Query source: {source_path}", file=sys.stderr)
    print(f"Terms ({len(terms)}): {terms}", file=sys.stderr)
    if exclusions:
        print(f"Exclusion terms ({len(exclusions)}): {exclusions}", file=sys.stderr)
    print(
        f"Year filter: {year_from or '..'}-{year_to or '..'}" if (year_from or year_to) else "Year filter: (none)",
        file=sys.stderr,
    )
    print(f"Output: {csv_path}", file=sys.stderr)

    merged: dict[str, dict[str, str]] = {}
    rows = max(1, min(1000, args.rows))
    skipped_exclusion_total = 0

    for term in terms:
        if args.max_results and len(merged) >= args.max_results:
            break
        first = 0
        collected_for_term = 0
        page_index = 0
        total_for_term: int | None = None
        skipped_year = 0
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
                first=first,
                hits=request_rows,
                timeout=args.timeout,
                max_retries=args.max_retries,
            )

            if total_for_term is None:
                total_for_term = total_results(payload)
                print(f"  total: {total_for_term}", file=sys.stderr)

            if raw_dir is not None:
                raw_dir.mkdir(parents=True, exist_ok=True)
                safe_term = re.sub(r"[^A-Za-z0-9]+", "_", term).strip("_") or "term"
                page_index += 1
                (raw_dir / f"{safe_term}_p{page_index:04d}.json").write_text(
                    json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
                )

            hits = page_hits(payload)
            if not hits:
                break

            new_in_page = 0
            for hit in hits:
                row = to_row(hit, term)
                if not in_year_range(row["year"], year_from, year_to):
                    skipped_year += 1
                    collected_for_term += 1
                    continue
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
                f"  page f={first} got={len(hits)} new_unique={new_in_page} "
                f"skipped_year={skipped_year} skipped_exclusion={skipped_exclusion} "
                f"term_collected={collected_for_term} merged_total={len(merged)}",
                file=sys.stderr,
            )

            if len(hits) < request_rows:
                break
            first += len(hits)
            if total_for_term is not None and first >= total_for_term:
                break
            if args.sleep > 0:
                time.sleep(args.sleep)

    written = write_csv(merged.values(), csv_path)
    print(
        f"\nWrote {written} unique rows to {csv_path} "
        f"(total skipped by exclusion filter: {skipped_exclusion_total})",
        file=sys.stderr,
    )
    return 0


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
