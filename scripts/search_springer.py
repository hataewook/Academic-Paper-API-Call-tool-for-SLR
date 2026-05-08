#!/usr/bin/env python3
"""Run a Springer Nature Meta API v2 query and save the results to a CSV file.

Usage examples:

  # Default project query, key from $SPRINGER_API_KEY.
  ./search_springer.py

  # Custom query and explicit key.
  ./search_springer.py --query '(metaverse* OR "post-metaverse") AND year:2018-2026' \
                       --api-key YOUR_KEY

  # Quick smoke test (only fetch first 20 records).
  ./search_springer.py --max-results 20 --output-name springer_test

The script paginates with `s`/`p`, retries on 429/5xx, and writes a
timestamped CSV under <project>/resource/.

API docs:
  https://dev.springernature.com/
  https://docs-dev.springernature.com/docs/

Authentication: Springer Nature API key, sent as `api_key=` query parameter.
Free Meta tier ≈ 5,000 requests/day, max 100 records per page.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

SPRINGER_ENDPOINTS = {
    "meta_v1": "https://api.springernature.com/meta/v1/json",
    "meta_v2": "https://api.springernature.com/meta/v2/json",
    "openaccess": "https://api.springernature.com/openaccess/json",
}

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

SECTION_HEADER_RE = re.compile(r"^\[([^\]]+)\]\s*$")


def project_root() -> Path:
    return Path(__file__).resolve().parents[1]


def load_env_file(path: Path) -> None:
    """Populate os.environ with KEY=VALUE pairs from a .env file (existing env wins)."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip("'\"")
        if key and key not in os.environ:
            os.environ[key] = value


def env_key_for_endpoint(endpoint: str) -> str:
    """Return the .env variable name that holds the API key for this endpoint."""
    if endpoint == "openaccess":
        return "SPRINGER_OA_API_KEY"
    return "SPRINGER_META_API_KEY"


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Search Springer Nature Meta API v2 and save the results as CSV.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--query", help="Springer query string (overrides parsing of --query-file).")
    parser.add_argument(
        "--query-file",
        help="Translation file to read [springer] from. Defaults to the latest query/*.txt.",
    )
    parser.add_argument(
        "--api-key",
        default=None,
        help=(
            "Springer Nature API key. If omitted, the script picks an env var based on "
            "--endpoint: meta_v1/meta_v2 -> $SPRINGER_META_API_KEY, "
            "openaccess -> $SPRINGER_OA_API_KEY."
        ),
    )
    parser.add_argument(
        "--endpoint",
        default="meta_v1",
        choices=sorted(SPRINGER_ENDPOINTS.keys()),
        help=(
            "Which Springer API to use. 'meta_v1' (legacy) accepts free dev keys and covers the full catalog; "
            "'meta_v2' is premium-only; 'openaccess' needs an OA-tier key and is restricted to OA records."
        ),
    )
    parser.add_argument(
        "--page-size",
        type=int,
        default=25,
        help="Records per page. Free dev keys cap out at 25 for complex queries; premium can go up to 100.",
    )
    parser.add_argument("--max-results", type=int, default=0, help="Stop after N results (0 = all).")
    parser.add_argument(
        "--year-from",
        type=int,
        help="Inclusive lower year bound, applied client-side on publicationDate (avoids the premium-only year: filter).",
    )
    parser.add_argument(
        "--year-to",
        type=int,
        help="Inclusive upper year bound, applied client-side on publicationDate.",
    )
    parser.add_argument(
        "--strip-year-filter",
        action="store_true",
        default=True,
        help="Strip 'year:...' clauses from the query before sending (free dev keys reject them).",
    )
    parser.add_argument(
        "--no-strip-year-filter",
        action="store_false",
        dest="strip_year_filter",
        help="Keep 'year:...' clauses in the query (only works with premium keys).",
    )
    parser.add_argument(
        "--outdir",
        default="resource",
        help="Directory where {db}.csv will be saved (created if missing).",
    )
    parser.add_argument(
        "--save-raw",
        action="store_true",
        help="Also write the raw JSON pages alongside the CSV (for debugging).",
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


def resolve_query(args: argparse.Namespace) -> tuple[str, Path | None]:
    if args.query:
        return args.query.strip(), None
    query_path = Path(args.query_file) if args.query_file else latest_query_file(project_root() / "query")
    sections = parse_translation_file(query_path)
    lines = sections.get("springer") or []
    if not lines:
        raise SystemExit(f"No [springer] section found in {query_path}")
    return " ".join(lines).strip(), query_path


YEAR_CLAUSE_RE = re.compile(
    r"""
    (?:                                  # leading combiner (optional)
        \s*\bAND\b\s*                    #   AND yearclause
      | \s*\bOR\b\s*                     #   OR yearclause
    )?
    \byear\s*:\s*                        # year:
    (?:\d{4}\s*-\s*\d{4}|\d{4})          # YYYY or YYYY-YYYY
    """,
    re.IGNORECASE | re.VERBOSE,
)


def strip_year_clause(query: str) -> tuple[str, list[str]]:
    """Remove `year:YYYY[-YYYY]` clauses (with optional leading AND/OR) from a query."""
    removed: list[str] = []

    def _capture(match: re.Match[str]) -> str:
        removed.append(match.group(0).strip())
        return " "

    cleaned = YEAR_CLAUSE_RE.sub(_capture, query)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    cleaned = re.sub(r"\(\s*\)", "", cleaned).strip()
    cleaned = re.sub(r"^\s*(AND|OR)\b", "", cleaned, flags=re.IGNORECASE).strip()
    cleaned = re.sub(r"\b(AND|OR)\s*$", "", cleaned, flags=re.IGNORECASE).strip()
    return cleaned, removed


def in_year_range(date_str: str, year_from: int | None, year_to: int | None) -> bool:
    if not (year_from or year_to):
        return True
    year_str = year_from_date(date_str)
    if not year_str:
        return False
    try:
        year = int(year_str)
    except ValueError:
        return False
    if year_from is not None and year < year_from:
        return False
    if year_to is not None and year > year_to:
        return False
    return True


def parse_years_from_clause(clause: str) -> tuple[int | None, int | None]:
    """Parse a removed `year:YYYY-YYYY` clause into (from_year, to_year)."""
    match = re.search(r"year\s*:\s*(\d{4})\s*-\s*(\d{4})", clause, re.IGNORECASE)
    if match:
        return int(match.group(1)), int(match.group(2))
    match = re.search(r"year\s*:\s*(\d{4})", clause, re.IGNORECASE)
    if match:
        year = int(match.group(1))
        return year, year
    return None, None


def build_request(query: str, start: int, page_size: int, api_key: str, endpoint: str) -> urllib.request.Request:
    params = {
        "q": query,
        "s": str(start),
        "p": str(page_size),
        "api_key": api_key,
    }
    base_url = SPRINGER_ENDPOINTS[endpoint]
    url = f"{base_url}?{urllib.parse.urlencode(params)}"
    headers = {
        "Accept": "application/json",
        "User-Agent": "postmetaverse-slr/1.0 (+https://github.com)",
    }
    return urllib.request.Request(url, headers=headers, method="GET")


def fetch_page(
    query: str,
    start: int,
    page_size: int,
    api_key: str,
    endpoint: str,
    timeout: int,
    max_retries: int,
) -> dict[str, Any]:
    last_error: Exception | None = None
    for attempt in range(1, max_retries + 1):
        request = build_request(query, start, page_size, api_key, endpoint)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                payload = response.read().decode("utf-8")
                return json.loads(payload)
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
            if exc.code == 401:
                raise SystemExit(f"Springer auth failed (401). Check your API key. Body: {body[:300]}") from exc
            if exc.code == 403:
                raise SystemExit(
                    "Springer returned 403. Likely the key is not authorised for this endpoint, "
                    f"or daily quota exhausted. Body: {body[:300]}"
                ) from exc
            if exc.code in (429, 500, 502, 503, 504):
                wait = retry_delay(exc, attempt)
                print(
                    f"  HTTP {exc.code} on attempt {attempt}/{max_retries}; sleeping {wait:.1f}s",
                    file=sys.stderr,
                )
                time.sleep(wait)
                last_error = exc
                continue
            raise SystemExit(f"Springer HTTP {exc.code}: {body[:500]}") from exc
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


def total_results(payload: dict[str, Any]) -> int:
    result = payload.get("result")
    if isinstance(result, list) and result:
        try:
            return int(result[0].get("total", 0))
        except (TypeError, ValueError):
            return 0
    if isinstance(result, dict):
        try:
            return int(result.get("total", 0))
        except (TypeError, ValueError):
            return 0
    return 0


def join_creators(record: dict[str, Any]) -> tuple[str, str]:
    creators = record.get("creators")
    if not isinstance(creators, list):
        return "", ""
    names = [c.get("creator", "") for c in creators if isinstance(c, dict)]
    names = [n for n in names if n]
    first = names[0] if names else ""
    return first, "; ".join(names)


def join_list(value: Any) -> str:
    if isinstance(value, list):
        return "; ".join(str(v) for v in value if v)
    if isinstance(value, str):
        return value
    return ""


def first_url(record: dict[str, Any]) -> str:
    urls = record.get("url")
    if isinstance(urls, list) and urls:
        first = urls[0]
        if isinstance(first, dict):
            return first.get("value", "")
        if isinstance(first, str):
            return first
    if isinstance(urls, str):
        return urls
    return ""


def year_from_date(date_str: str) -> str:
    return date_str[:4] if isinstance(date_str, str) and len(date_str) >= 4 else ""


def to_row(record: dict[str, Any]) -> dict[str, str]:
    first_author, all_authors = join_creators(record)
    publication_date = record.get("publicationDate", "")
    starting = record.get("startingPage", "") or ""
    ending = record.get("endingPage", "") or ""
    if starting and ending:
        pages = f"{starting}-{ending}"
    else:
        pages = starting or ending
    keywords_combined = "; ".join(
        part for part in (join_list(record.get("keyword")), join_list(record.get("subjects"))) if part
    )
    return {
        "source_db": "springer",
        "db_id": record.get("identifier", ""),
        "doi": record.get("doi", ""),
        "title": record.get("title", ""),
        "first_author": first_author,
        "authors": all_authors,
        "venue": record.get("publicationName", ""),
        "document_type": record.get("publicationType", "") or record.get("contentType", ""),
        "publication_date": publication_date,
        "year": year_from_date(publication_date),
        "volume": record.get("volume", ""),
        "issue": record.get("number", ""),
        "pages": pages,
        "issn": record.get("issn", "") or record.get("eIssn", ""),
        "publisher": record.get("publisher", ""),
        "language": record.get("language", ""),
        "cited_by_count": "",
        "is_open_access": record.get("openaccess", ""),
        "keywords": keywords_combined,
        "abstract": record.get("abstract", ""),
        "url": first_url(record),
        "matched_terms": "",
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


def run(args: argparse.Namespace) -> int:
    env_var = env_key_for_endpoint(args.endpoint)
    if not args.api_key:
        args.api_key = os.environ.get(env_var)
    if not args.api_key:
        raise SystemExit(
            f"Missing API key. Pass --api-key or set ${env_var} "
            f"(picked because --endpoint={args.endpoint}). "
            "Get a key at https://dev.springernature.com/."
        )
    print(f"Using API key from: ${env_var}", file=sys.stderr)

    query, source_path = resolve_query(args)
    year_from = args.year_from
    year_to = args.year_to
    if args.strip_year_filter:
        cleaned, removed = strip_year_clause(query)
        if removed:
            print(
                f"Stripped premium-only year filter from query: {removed} "
                "(applying year range client-side instead)",
                file=sys.stderr,
            )
            if year_from is None and year_to is None:
                yf, yt = parse_years_from_clause(removed[0])
                year_from, year_to = yf, yt
            query = cleaned

    output_dir = Path(args.outdir)
    if not output_dir.is_absolute():
        output_dir = project_root() / output_dir
    output_dir.mkdir(parents=True, exist_ok=True)

    csv_path = output_dir / "springer.csv"
    raw_dir = output_dir / "springer_raw" if args.save_raw else None

    if source_path:
        print(f"Query source: {source_path}", file=sys.stderr)
    print(f"Query: {query}", file=sys.stderr)
    print(
        f"Endpoint: {args.endpoint} ({SPRINGER_ENDPOINTS[args.endpoint]})",
        file=sys.stderr,
    )
    if year_from or year_to:
        print(f"Client-side year filter: {year_from or '..'}-{year_to or '..'}", file=sys.stderr)
    print(f"Page size: {args.page_size}   Output: {csv_path}", file=sys.stderr)

    rows: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    start = 1
    total: int | None = None

    while True:
        if args.max_results and len(rows) >= args.max_results:
            break

        page_size = args.page_size
        if args.max_results:
            page_size = min(page_size, args.max_results - len(rows))
        if page_size <= 0:
            break

        payload = fetch_page(
            query=query,
            start=start,
            page_size=page_size,
            api_key=args.api_key,
            endpoint=args.endpoint,
            timeout=args.timeout,
            max_retries=args.max_retries,
        )

        if total is None:
            total = total_results(payload)
            print(f"Total results reported by Springer: {total}", file=sys.stderr)
            if total == 0:
                break

        if raw_dir is not None:
            raw_dir.mkdir(parents=True, exist_ok=True)
            (raw_dir / f"page_s{start:06d}.json").write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )

        records = payload.get("records") or []
        if not records:
            break

        new_in_page = 0
        skipped_year = 0
        for record in records:
            row = to_row(record)
            if not in_year_range(row["publication_date"], year_from, year_to):
                skipped_year += 1
                continue
            key = row["doi"] or row["db_id"] or row["title"]
            if key and key in seen_ids:
                continue
            if key:
                seen_ids.add(key)
            rows.append(row)
            new_in_page += 1

        print(
            f"  page s={start} got={len(records)} kept={new_in_page} "
            f"skipped_year={skipped_year} total_collected={len(rows)}",
            file=sys.stderr,
        )

        start += len(records)
        if total is not None and start > total:
            break
        if args.sleep > 0:
            time.sleep(args.sleep)

    written = write_csv(rows, csv_path)
    print(f"\nWrote {written} rows to {csv_path}", file=sys.stderr)
    return 0


def main(argv: list[str]) -> int:
    load_env_file(project_root() / ".env")
    args = parse_args(argv)
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
