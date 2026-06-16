#!/usr/bin/env python3
"""Run a Scopus Search API query and save the results to a CSV file.

Usage examples:

  # Use the default project query (the one in CLAUDE.md / query/) and the
  # SCOPUS_API_KEY environment variable.
  ./search_scopus.py

  # Custom query and explicit API key.
  ./search_scopus.py --query 'TITLE-ABS-KEY(metaverse) AND PUBYEAR > 2017' \
                     --api-key YOUR_KEY

  # Read query from a file (one line, the full Scopus query string).
  ./search_scopus.py --query-file ../query/scopus_query.txt

The script paginates through all hits, retries on 429/5xx, and writes a
timestamped CSV under <project>/resource/.

API docs:
  https://dev.elsevier.com/documentation/SCOPUSSearchAPI.wadl
  https://dev.elsevier.com/sc_search_tips.html

Authentication: requires an Elsevier API key (free dev key works for the
STANDARD view; COMPLETE view typically needs an institutional subscription
or InstToken). Get one at https://dev.elsevier.com/.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

SCOPUS_SEARCH_URL = "https://api.elsevier.com/content/search/scopus"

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


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Search Scopus and save the results as CSV.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--query", help="Full Scopus query string (overrides parsing of --query-file).")
    parser.add_argument(
        "--query-file",
        help="Translation file to read [scopus] from. Defaults to the latest query/*.txt.",
    )
    parser.add_argument(
        "--api-key",
        default=os.environ.get("SCOPUS_API_KEY"),
        help="Elsevier API key. Defaults to $SCOPUS_API_KEY.",
    )
    parser.add_argument(
        "--inst-token",
        default=os.environ.get("SCOPUS_INST_TOKEN"),
        help="Optional Elsevier Institutional Token (X-ELS-Insttoken). Defaults to $SCOPUS_INST_TOKEN.",
    )
    parser.add_argument(
        "--view",
        default="COMPLETE",
        choices=["STANDARD", "COMPLETE"],
        help="Scopus result view. COMPLETE includes abstracts but requires institutional access "
             "(e.g. KAIST IP or SCOPUS_INST_TOKEN). Use STANDARD off-network without InstToken.",
    )
    parser.add_argument("--count", type=int, default=25, help="Results per page (max 25 STANDARD, 25 COMPLETE).")
    parser.add_argument("--max-results", type=int, default=0, help="Stop after N results (0 = all).")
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
    lines = sections.get("scopus") or []
    if not lines:
        raise SystemExit(f"No [scopus] section found in {query_path}")
    return " ".join(lines).strip(), query_path


def build_request(query: str, cursor: str, count: int, view: str, api_key: str, inst_token: str | None) -> urllib.request.Request:
    # Cursor pagination (cursor=*, follow @next) instead of start/count offsets:
    # offset paging is capped at 5,000 results, but metaverse 2018-2026 exceeds
    # 12,000. Cursor requires a stable sort key, so sort by a unique field.
    params = {
        "query": query,
        "cursor": cursor,
        "count": str(count),
        "view": view,
        "sort": "-coverDate,eid",
    }
    url = f"{SCOPUS_SEARCH_URL}?{urllib.parse.urlencode(params)}"
    headers = {
        "Accept": "application/json",
        "X-ELS-APIKey": api_key,
        "User-Agent": "postmetaverse-slr/1.0 (+https://github.com)",
    }
    if inst_token:
        headers["X-ELS-Insttoken"] = inst_token
    return urllib.request.Request(url, headers=headers, method="GET")


def fetch_page(
    query: str,
    cursor: str,
    count: int,
    view: str,
    api_key: str,
    inst_token: str | None,
    timeout: int,
    max_retries: int,
) -> dict[str, Any]:
    last_error: Exception | None = None
    for attempt in range(1, max_retries + 1):
        request = build_request(query, cursor, count, view, api_key, inst_token)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                payload = response.read().decode("utf-8")
                return json.loads(payload)
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
            if exc.code == 401:
                raise SystemExit(f"Scopus auth failed (401). Check your API key. Body: {body[:300]}") from exc
            if exc.code == 403:
                raise SystemExit(
                    "Scopus returned 403. Common causes: API key not approved for this endpoint, "
                    "view=COMPLETE without institutional access, or off-network use without an "
                    f"InstToken. Body: {body[:300]}"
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
            # Scopus standard pagination tops out (~5000 results / start+count limit):
            # it answers a page past the boundary with 400 INVALID_INPUT "Exceeds the
            # number of search results". Treat that as end-of-results so the rows we
            # already collected are written instead of lost to a crash.
            if exc.code == 400 and (
                "exceeds the number of search results" in body.lower()
                or "INVALID_INPUT" in body
            ):
                print(
                    "  Reached Scopus deep-paging limit (HTTP 400 'Exceeds the number of "
                    "search results'); stopping pagination and saving collected rows.",
                    file=sys.stderr,
                )
                return {"_scopus_stop": True}
            raise SystemExit(f"Scopus HTTP {exc.code}: {body[:500]}") from exc
        except urllib.error.URLError as exc:
            wait = min(2**attempt, 30)
            print(f"  Network error on attempt {attempt}/{max_retries}: {exc}; sleeping {wait}s", file=sys.stderr)
            time.sleep(wait)
            last_error = exc
    raise SystemExit(f"Giving up after {max_retries} retries. Last error: {last_error}")


def retry_delay(exc: urllib.error.HTTPError, attempt: int) -> float:
    reset = exc.headers.get("X-RateLimit-Reset") if exc.headers else None
    if reset:
        try:
            return max(1.0, float(reset) - time.time())
        except ValueError:
            pass
    retry_after = exc.headers.get("Retry-After") if exc.headers else None
    if retry_after:
        try:
            return max(1.0, float(retry_after))
        except ValueError:
            pass
    return min(2**attempt, 60)


def total_results(payload: dict[str, Any]) -> int:
    try:
        return int(payload["search-results"]["opensearch:totalResults"])
    except (KeyError, TypeError, ValueError):
        return 0


def next_cursor(payload: dict[str, Any]) -> str:
    """Return the @next cursor token from a Scopus response, or '' if absent."""
    try:
        return payload["search-results"]["cursor"]["@next"] or ""
    except (KeyError, TypeError):
        return ""


def entries(payload: dict[str, Any]) -> list[dict[str, Any]]:
    results = payload.get("search-results", {})
    items = results.get("entry", []) or []
    if len(items) == 1 and items[0].get("error"):
        return []
    return items


def join_authors(entry: dict[str, Any]) -> str:
    authors_field = entry.get("author")
    if isinstance(authors_field, list):
        names = [a.get("authname") or a.get("ce:indexed-name") or "" for a in authors_field]
        return "; ".join(n for n in names if n)
    return ""


def join_keywords(entry: dict[str, Any]) -> str:
    kws = entry.get("authkeywords")
    if isinstance(kws, str):
        return kws
    if isinstance(kws, list):
        return "; ".join(str(k) for k in kws)
    return ""


def find_link(entry: dict[str, Any], rel: str) -> str:
    for link in entry.get("link", []) or []:
        if link.get("@rel") == rel:
            return link.get("@href", "")
    return ""


def cover_year(entry: dict[str, Any]) -> str:
    date = entry.get("prism:coverDate") or ""
    return date[:4] if len(date) >= 4 else ""


def to_row(entry: dict[str, Any]) -> dict[str, str]:
    return {
        "source_db": "scopus",
        "db_id": entry.get("eid", ""),
        "doi": entry.get("prism:doi", ""),
        "title": entry.get("dc:title", ""),
        "first_author": entry.get("dc:creator", ""),
        "authors": join_authors(entry),
        "venue": entry.get("prism:publicationName", ""),
        "document_type": entry.get("subtypeDescription", "") or entry.get("subtype", ""),
        "publication_date": entry.get("prism:coverDate", ""),
        "year": cover_year(entry),
        "volume": entry.get("prism:volume", ""),
        "issue": entry.get("prism:issueIdentifier", ""),
        "pages": entry.get("prism:pageRange", ""),
        "issn": entry.get("prism:issn", "") or entry.get("prism:eIssn", ""),
        "publisher": "",
        "language": "",
        "cited_by_count": entry.get("citedby-count", ""),
        "is_open_access": entry.get("openaccess", ""),
        "keywords": join_keywords(entry),
        "abstract": entry.get("dc:description", ""),
        "url": find_link(entry, "scopus"),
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
    if not args.api_key:
        raise SystemExit(
            "Missing API key. Pass --api-key or set $SCOPUS_API_KEY. "
            "Get a free dev key at https://dev.elsevier.com/."
        )

    query, source_path = resolve_query(args)
    output_dir = Path(args.outdir)
    if not output_dir.is_absolute():
        output_dir = project_root() / output_dir
    output_dir.mkdir(parents=True, exist_ok=True)

    csv_path = output_dir / "scopus.csv"
    raw_dir = output_dir / "scopus_raw" if args.save_raw else None

    if source_path:
        print(f"Query source: {source_path}", file=sys.stderr)
    print(f"Query: {query}", file=sys.stderr)
    print(f"View:  {args.view}   Count/page: {args.count}   Output: {csv_path}", file=sys.stderr)

    rows: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    cursor = "*"
    total = None
    page_index = 0

    while True:
        if args.max_results and len(rows) >= args.max_results:
            break

        page_count = args.count
        if args.max_results:
            page_count = min(page_count, args.max_results - len(rows))
        if page_count <= 0:
            break

        payload = fetch_page(
            query=query,
            cursor=cursor,
            count=page_count,
            view=args.view,
            api_key=args.api_key,
            inst_token=args.inst_token,
            timeout=args.timeout,
            max_retries=args.max_retries,
        )

        if payload.get("_scopus_stop"):
            break

        if total is None:
            total = total_results(payload)
            print(f"Total results reported by Scopus: {total}", file=sys.stderr)
            if total == 0:
                break

        if raw_dir is not None:
            raw_dir.mkdir(parents=True, exist_ok=True)
            (raw_dir / f"page_{page_index:06d}.json").write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        page_index += 1

        page_entries = entries(payload)
        if not page_entries:
            break

        new_in_page = 0
        for entry in page_entries:
            row = to_row(entry)
            key = row["db_id"] or row["doi"] or row["title"]
            if key and key in seen_ids:
                continue
            if key:
                seen_ids.add(key)
            rows.append(row)
            new_in_page += 1

        print(
            f"  page {page_index} got={len(page_entries)} kept={new_in_page} total_collected={len(rows)}",
            file=sys.stderr,
        )

        nxt = next_cursor(payload)
        if not nxt or nxt == cursor:
            break
        cursor = nxt
        if args.sleep > 0:
            time.sleep(args.sleep)

    written = write_csv(rows, csv_path)
    print(f"\nWrote {written} rows to {csv_path}", file=sys.stderr)
    return 0


def main(argv: list[str]) -> int:
    load_env_file(project_root() / ".env")
    args = parse_args(argv)
    # Belt-and-suspenders: bound every socket operation so a stalled read can never
    # hang the run indefinitely (the per-request urlopen timeout occasionally fails
    # to fire on a half-open connection). Slightly above the per-request timeout.
    socket.setdefaulttimeout(args.timeout + 15)
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
