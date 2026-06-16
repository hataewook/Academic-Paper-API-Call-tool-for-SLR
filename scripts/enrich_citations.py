#!/usr/bin/env python3
"""Enrich merge.csv citation counts from Semantic Scholar (by DOI).

Citation coverage differs by DB and merge.csv already takes the max across the
crawled sources, but a paper present only via CrossRef can still be undercounted.
This queries Semantic Scholar's batch endpoint by DOI and raises each row's
``cited_by_count`` to ``max(existing, S2)`` — the most accurate count available.

By default it enriches only the screening candidates (screen_priority 1/2 in
merge_classified.csv) to keep the S2 request count low; pass --all to enrich every
row with a DOI. Run AFTER merge_csvs.py; re-run classify_axes.py afterwards so the
updated citations feed any citation-based rules.

Usage:
  ./enrich_citations.py --outdir results_2018_2026
  ./enrich_citations.py --outdir results_2018_2026 --all
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

S2_BATCH_URL = "https://api.semanticscholar.org/graph/v1/paper/batch"
BATCH_SIZE = 500


def project_root() -> Path:
    return Path(__file__).resolve().parents[1]


def load_env(path: Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        if k and k not in os.environ:
            os.environ[k] = v.strip().strip("'\"")


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--outdir", required=True)
    p.add_argument("--all", action="store_true", help="Enrich every row with a DOI (default: candidates only).")
    p.add_argument("--max-retries", type=int, default=6)
    p.add_argument("--sleep", type=float, default=1.5, help="Seconds between batches.")
    return p.parse_args(argv)


def resolve_outdir(raw: str) -> Path:
    path = Path(raw)
    if not path.is_absolute():
        path = project_root() / path
    if not path.is_dir():
        raise SystemExit(f"--outdir is not a directory: {path}")
    return path


def candidate_dois(outdir: Path) -> set[str] | None:
    """DOIs of screening candidates (screen_priority 1/2), or None if no classified file."""
    path = outdir / "merge_classified.csv"
    if not path.exists():
        return None
    dois: set[str] = set()
    with path.open(encoding="utf-8-sig", newline="") as fh:
        for r in csv.DictReader(fh):
            if (r.get("screen_priority") or "") in ("1", "2"):
                d = (r.get("DOI") or "").strip().lower()
                if d:
                    dois.add(d)
    return dois


def fetch_batch(dois: list[str], api_key: str, max_retries: int) -> dict[str, int]:
    body = json.dumps({"ids": [f"DOI:{d}" for d in dois]}).encode()
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["x-api-key"] = api_key
    for attempt in range(1, max_retries + 1):
        req = urllib.request.Request(
            f"{S2_BATCH_URL}?fields=citationCount", data=body, headers=headers, method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            out: dict[str, int] = {}
            for d, item in zip(dois, data):
                if item and isinstance(item.get("citationCount"), int):
                    out[d] = item["citationCount"]
            return out
        except urllib.error.HTTPError as exc:
            if exc.code in (429, 500, 502, 503, 504):
                wait = min(2 ** attempt, 60)
                print(f"  HTTP {exc.code} attempt {attempt}/{max_retries}; sleeping {wait}s", file=sys.stderr)
                time.sleep(wait)
                continue
            raise SystemExit(f"Semantic Scholar HTTP {exc.code}: {exc.read()[:300]!r}") from exc
        except urllib.error.URLError as exc:
            wait = min(2 ** attempt, 30)
            print(f"  Network error attempt {attempt}/{max_retries}: {exc}; sleeping {wait}s", file=sys.stderr)
            time.sleep(wait)
    print(f"  Giving up on a batch of {len(dois)} after {max_retries} retries", file=sys.stderr)
    return {}


def run(args: argparse.Namespace) -> int:
    outdir = resolve_outdir(args.outdir)
    merge_path = outdir / "merge.csv"
    if not merge_path.exists():
        raise SystemExit(f"Not found: {merge_path}")

    with merge_path.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        fields = reader.fieldnames or []
        rows = list(reader)

    target = None if args.all else candidate_dois(outdir)
    if target is not None:
        print(f"Enriching candidates only: {len(target)} DOIs", file=sys.stderr)
    else:
        print("Enriching all rows with a DOI", file=sys.stderr)

    dois: list[str] = []
    seen: set[str] = set()
    for r in rows:
        d = (r.get("DOI") or "").strip().lower()
        if not d or d in seen:
            continue
        if target is not None and d not in target:
            continue
        seen.add(d)
        dois.append(d)
    print(f"Querying Semantic Scholar for {len(dois)} DOIs ...", file=sys.stderr)

    api_key = os.environ.get("SEMANTIC_SCHOLAR_API_KEY", "")
    s2: dict[str, int] = {}
    for i in range(0, len(dois), BATCH_SIZE):
        chunk = dois[i:i + BATCH_SIZE]
        s2.update(fetch_batch(chunk, api_key, args.max_retries))
        print(f"  batch {i // BATCH_SIZE + 1}: cumulative {len(s2)} resolved", file=sys.stderr)
        if args.sleep > 0 and i + BATCH_SIZE < len(dois):
            time.sleep(args.sleep)

    raised = 0
    for r in rows:
        d = (r.get("DOI") or "").strip().lower()
        if d in s2:
            cur = r.get("cited_by_count") or ""
            cur_n = int(cur) if cur.isdigit() else 0
            if s2[d] > cur_n:
                r["cited_by_count"] = str(s2[d])
                raised += 1

    with merge_path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, quoting=csv.QUOTE_ALL)
        writer.writeheader()
        writer.writerows(rows)

    print(f"Resolved {len(s2)} DOIs in S2; raised cited_by_count on {raised} rows -> {merge_path}", file=sys.stderr)
    return 0


def main(argv: list[str]) -> int:
    load_env(project_root() / ".env")
    return run(parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
