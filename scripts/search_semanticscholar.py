#!/usr/bin/env python3
"""Run a Semantic Scholar bulk search and save the results to a CSV file.

Default behaviour:
  * Find the latest ``query/*.txt`` translation file.
  * Use the ``[semanticscholar]`` line as the bulk query.
  * Use the ``year=YYYY-YYYY`` line from ``[semanticscholar_filter]`` for the
    year filter (or override via --year-from / --year-to).
  * Paginate via the cursor-style ``token`` parameter, dedupe by paperId/DOI,
    write a timestamped CSV under ``resource/``.

Usage:

  # Default: read the latest query/*.txt and run.
  ./search_semanticscholar.py

  # Smoke test: cap at 50 results.
  ./search_semanticscholar.py --max-results 50 --output-name s2_test

  # Override the bulk query.
  ./search_semanticscholar.py --query 'metaverse | "spatial internet"' \
                              --year-from 2020 --year-to 2026

API reference:
  https://api.semanticscholar.org/api-docs/graph#tag/Paper-Data/operation/get_graph_paper_bulk_search

Authentication:
  No key is required for the public quota; pass --api-key (or set
  $SEMANTIC_SCHOLAR_API_KEY) to use a higher rate-limit key. Keys are sent in
  the ``x-api-key`` header.

Bulk-search query syntax:
  *  ``|``  -> OR
  *  juxtaposition (space) -> AND
  *  ``-term`` -> NOT
  *  ``term*`` -> wildcard suffix
  *  ``"phrase"`` -> phrase match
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

S2_BULK_URL = "https://api.semanticscholar.org/graph/v1/paper/search/bulk"

DEFAULT_FIELDS = [
    "paperId",
    "externalIds",
    "title",
    "abstract",
    "venue",
    "journal",
    "year",
    "publicationDate",
    "publicationTypes",
    "publicationVenue",
    "fieldsOfStudy",
    "s2FieldsOfStudy",
    "authors",
    "citationCount",
    "influentialCitationCount",
    "referenceCount",
    "isOpenAccess",
    "openAccessPdf",
    "url",
]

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


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Search Semantic Scholar (bulk endpoint) and save the results as CSV.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--query", help="Bulk-search query string. Overrides parsing of --query-file.")
    parser.add_argument(
        "--query-file",
        help="Translation file to read [semanticscholar] from. Defaults to the latest query/*.txt.",
    )
    parser.add_argument("--year-from", type=int, help="Override the lower year bound.")
    parser.add_argument("--year-to", type=int, help="Override the upper year bound.")
    parser.add_argument(
        "--api-key",
        default=os.environ.get("SEMANTIC_SCHOLAR_API_KEY"),
        help="Optional Semantic Scholar API key (header x-api-key). Defaults to $SEMANTIC_SCHOLAR_API_KEY.",
    )
    parser.add_argument("--fields", default=",".join(DEFAULT_FIELDS), help="Comma-separated field list to request.")
    parser.add_argument("--max-results", type=int, default=0, help="Stop after N collected results (0 = all).")
    parser.add_argument(
        "--outdir",
        default="resource",
        help="Directory where {db}.csv will be saved (created if missing).",
    )
    parser.add_argument(
        "--save-raw",
        action="store_true",
        help="Also write raw JSON pages alongside the CSV (for debugging).",
    )
    parser.add_argument("--timeout", type=int, default=60, help="Per-request timeout in seconds.")
    parser.add_argument("--max-retries", type=int, default=5, help="Retries per request on 429/5xx errors.")
    parser.add_argument("--sleep", type=float, default=1.0, help="Seconds to sleep between successful pages.")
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
        match = re.search(r"year\s*=\s*(\d{4})\s*-\s*(\d{4})", line, re.IGNORECASE)
        if match:
            return int(match.group(1)), int(match.group(2))
        match = re.search(r"year\s*=\s*(\d{4})", line, re.IGNORECASE)
        if match:
            year = int(match.group(1))
            return year, year
    return None, None


def resolve_inputs(args: argparse.Namespace) -> tuple[str, str | None, Path | None]:
    if args.query:
        query = args.query.strip()
        year_filter = format_year_filter(args.year_from, args.year_to)
        return query, year_filter, None

    query_path = Path(args.query_file) if args.query_file else latest_query_file(project_root() / "query")
    sections = parse_translation_file(query_path)
    s2_lines = sections.get("semanticscholar") or []
    if not s2_lines:
        raise SystemExit(f"No [semanticscholar] section found in {query_path}")
    query = " ".join(s2_lines).strip()

    if args.year_from is not None or args.year_to is not None:
        year_filter = format_year_filter(args.year_from, args.year_to)
    else:
        yf, yt = parse_year_range(sections.get("semanticscholar_filter", []))
        year_filter = format_year_filter(yf, yt)
    return query, year_filter, query_path


def format_year_filter(year_from: int | None, year_to: int | None) -> str | None:
    if year_from is not None and year_to is not None:
        return f"{year_from}-{year_to}"
    if year_from is not None:
        return f"{year_from}-"
    if year_to is not None:
        return f"-{year_to}"
    return None


def build_request(query: str, year: str | None, fields: str, token: str | None, api_key: str | None) -> urllib.request.Request:
    params: list[tuple[str, str]] = [
        ("query", query),
        ("fields", fields),
    ]
    if year:
        params.append(("year", year))
    if token:
        params.append(("token", token))
    url = f"{S2_BULK_URL}?{urllib.parse.urlencode(params)}"
    headers = {
        "Accept": "application/json",
        "User-Agent": "postmetaverse-slr/1.0",
    }
    if api_key:
        headers["x-api-key"] = api_key
    return urllib.request.Request(url, headers=headers, method="GET")


def fetch_page(
    query: str,
    year: str | None,
    fields: str,
    token: str | None,
    api_key: str | None,
    timeout: int,
    max_retries: int,
) -> dict[str, Any]:
    last_error: Exception | None = None
    for attempt in range(1, max_retries + 1):
        request = build_request(query, year, fields, token, api_key)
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
            raise SystemExit(f"Semantic Scholar HTTP {exc.code}: {body[:500]}") from exc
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


def join_authors(authors: Any) -> tuple[str, str]:
    if not isinstance(authors, list):
        return "", ""
    names: list[str] = []
    for author in authors:
        if isinstance(author, dict):
            name = author.get("name") or ""
            if name:
                names.append(name)
        elif isinstance(author, str):
            names.append(author)
    return (names[0] if names else ""), "; ".join(names)


def join_list(value: Any) -> str:
    if isinstance(value, list):
        parts: list[str] = []
        for v in value:
            if isinstance(v, dict):
                parts.append(v.get("category") or v.get("name") or json.dumps(v, ensure_ascii=False))
            elif v:
                parts.append(str(v))
        return "; ".join(parts)
    if isinstance(value, str):
        return value
    return ""


def journal_field(journal: Any, key: str) -> str:
    if isinstance(journal, dict):
        return str(journal.get(key, "") or "")
    return ""


def open_access_url(value: Any) -> str:
    if isinstance(value, dict):
        return str(value.get("url", "") or "")
    return ""


def to_row(item: dict[str, Any]) -> dict[str, str]:
    first_author, all_authors = join_authors(item.get("authors"))
    external_ids = item.get("externalIds") or {}
    journal = item.get("journal") or {}
    pub_venue = item.get("publicationVenue") or {}
    pub_venue_name = pub_venue.get("name") if isinstance(pub_venue, dict) else ""
    keywords = join_list(item.get("s2FieldsOfStudy")) or join_list(item.get("fieldsOfStudy"))
    return {
        "source_db": "semanticscholar",
        "db_id": item.get("paperId", ""),
        "doi": str(external_ids.get("DOI", "")) if isinstance(external_ids, dict) else "",
        "title": item.get("title", ""),
        "first_author": first_author,
        "authors": all_authors,
        "venue": item.get("venue", "") or pub_venue_name or journal_field(journal, "name"),
        "document_type": join_list(item.get("publicationTypes")),
        "publication_date": item.get("publicationDate", "") or "",
        "year": str(item.get("year", "") or ""),
        "volume": journal_field(journal, "volume"),
        "issue": "",
        "pages": journal_field(journal, "pages"),
        "issn": "",
        "publisher": "",
        "language": "",
        "cited_by_count": str(item.get("citationCount", "") if item.get("citationCount") is not None else ""),
        "is_open_access": str(item.get("isOpenAccess", "")) if item.get("isOpenAccess") is not None else "",
        "keywords": keywords,
        "abstract": item.get("abstract", "") or "",
        "url": item.get("url", "") or "",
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
    query, year, source_path = resolve_inputs(args)
    output_dir = Path(args.outdir)
    if not output_dir.is_absolute():
        output_dir = project_root() / output_dir
    output_dir.mkdir(parents=True, exist_ok=True)
    csv_path = output_dir / "semanticscholar.csv"
    raw_dir = output_dir / "semanticscholar_raw" if args.save_raw else None

    print(f"Endpoint: {S2_BULK_URL}", file=sys.stderr)
    if source_path:
        print(f"Query source: {source_path}", file=sys.stderr)
    print(f"Query: {query}", file=sys.stderr)
    print(f"Year filter: {year or '(none)'}", file=sys.stderr)
    print(f"API key: {'(provided)' if args.api_key else '(none, public rate limit)'}", file=sys.stderr)
    print(f"Output: {csv_path}", file=sys.stderr)

    seen: set[str] = set()
    rows: list[dict[str, str]] = []
    token: str | None = None
    page_index = 0
    total_reported: int | None = None

    while True:
        if args.max_results and len(rows) >= args.max_results:
            break

        payload = fetch_page(
            query=query,
            year=year,
            fields=args.fields,
            token=token,
            api_key=args.api_key,
            timeout=args.timeout,
            max_retries=args.max_retries,
        )

        if total_reported is None:
            total_reported = payload.get("total")
            print(f"total reported by Semantic Scholar: {total_reported}", file=sys.stderr)

        if raw_dir is not None:
            raw_dir.mkdir(parents=True, exist_ok=True)
            page_index += 1
            (raw_dir / f"page_{page_index:04d}.json").write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )

        items = payload.get("data") or []
        if not items:
            break

        new_in_page = 0
        for item in items:
            row = to_row(item)
            key = row["db_id"] or row["doi"] or row["title"]
            if key and key in seen:
                continue
            if key:
                seen.add(key)
            rows.append(row)
            new_in_page += 1
            if args.max_results and len(rows) >= args.max_results:
                break

        print(
            f"  page got={len(items)} new_unique={new_in_page} collected_total={len(rows)}",
            file=sys.stderr,
        )

        token = payload.get("token")
        if not token:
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
