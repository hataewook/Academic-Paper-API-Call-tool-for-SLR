#!/usr/bin/env python3
"""Export translated database search queries without making API calls.

Reads a single Boolean keyword query (from --query or --query-file) and renders
it in each target database's native syntax, then writes the result as a
timestamped text file under query/.
"""

from __future__ import annotations

import argparse
import re
import sys
import urllib.parse
from datetime import datetime
from pathlib import Path
from typing import Any

DEFAULT_SOURCES: tuple[str, ...] = (
    "scopus",
    "wos",
    "ieee",
    "springer",
    "sciencedirect",
    "dblp",
    "crossref",
    "semanticscholar",
    "acm",
    "mdpi",
    "iso",
)

DEFAULT_QUERY_FILE = "resource/search_query.txt"
DEFAULT_START_YEAR = 2018
DEFAULT_END_YEAR = 2026


def project_root() -> Path:
    return Path(__file__).resolve().parents[1]


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Translate an SLR Boolean query for each DB and save it as text.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--query", help="Boolean keyword query without the year filter.")
    parser.add_argument(
        "--query-file",
        default=DEFAULT_QUERY_FILE,
        help="Path to a text file containing the Boolean keyword query (relative paths resolved from project root).",
    )
    parser.add_argument(
        "--start-year",
        type=int,
        default=DEFAULT_START_YEAR,
        help="Inclusive publication start year.",
    )
    parser.add_argument(
        "--end-year",
        type=int,
        default=DEFAULT_END_YEAR,
        help="Inclusive publication end year.",
    )
    parser.add_argument("--sources", default="all", help="Comma-separated sources or 'all'.")
    parser.add_argument("--output-dir", default="query", help="Directory where timestamped text will be saved.")
    return parser.parse_args(argv)


def parse_sources(raw: str) -> list[str]:
    if raw.strip().lower() == "all":
        return list(DEFAULT_SOURCES)
    sources = [part.strip().lower() for part in raw.split(",") if part.strip()]
    unknown = sorted(set(sources) - set(DEFAULT_SOURCES))
    if unknown:
        raise SystemExit(f"Unknown source(s): {', '.join(unknown)}")
    return sources


def read_query_file(path: Path) -> str:
    if not path.exists():
        raise SystemExit(f"Query file does not exist: {path}")
    lines = []
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            lines.append(stripped)
    query = " ".join(lines)
    if not query:
        raise SystemExit(f"Query file is empty after removing comments: {path}")
    return query


_TERM_RE = re.compile(r'"([^"]+)"|([A-Za-z0-9][A-Za-z0-9*_-]*(?:\s+[A-Za-z0-9][A-Za-z0-9*_-]*)*)')
_BOOL_RE = re.compile(r"\b(AND|OR|NOT)\b", re.IGNORECASE)
_OPERATORS = {"AND", "OR", "NOT"}


def normalize_space(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def find_top_level_not(query: str) -> int:
    """Return the index of a top-level (paren-depth 0) ``NOT`` token, or -1."""
    depth = 0
    n = len(query)
    pos = 0
    while pos < n:
        c = query[pos]
        if c == "(":
            depth += 1
            pos += 1
        elif c == ")":
            depth -= 1
            pos += 1
        elif depth == 0 and query[pos : pos + 3].upper() == "NOT":
            before_ok = pos == 0 or query[pos - 1].isspace() or query[pos - 1] == ")"
            after_ok = pos + 3 >= n or query[pos + 3].isspace() or query[pos + 3] == "("
            if before_ok and after_ok:
                return pos
            pos += 1
        else:
            pos += 1
    return -1


def split_positive_negative(query: str) -> tuple[str, str]:
    """Split the query at the first top-level ``NOT``. Returns (positive, negative).

    The positive part keeps its remaining AND/OR structure intact; the negative
    part is whatever followed the top-level NOT (typically a parenthesised group
    of OR-terms).
    """
    idx = find_top_level_not(query)
    if idx < 0:
        return query.strip(), ""
    return query[:idx].strip(), query[idx + 3 :].strip()


def extract_or_terms(query: str, keep_wildcards: bool = False) -> list[str]:
    cleaned = query.strip()
    if cleaned.startswith("(") and cleaned.endswith(")"):
        cleaned = cleaned[1:-1]
    terms: list[str] = []
    for match in _TERM_RE.finditer(cleaned):
        term = match.group(1) or match.group(2) or ""
        term = normalize_space(_BOOL_RE.sub(" ", term)).strip("() ")
        if not term:
            continue
        if not keep_wildcards:
            term = term.replace("*", "")
        if term.lower() not in {"and", "or", "not"} and term not in terms:
            terms.append(term)
    return terms


_IEEE_TOKEN_RE = re.compile(r'"[^"]+"|[A-Za-z][A-Za-z0-9*_-]*')


def build_ieee_query(query: str) -> str:
    """Add ``"All Metadata":`` prefix to every term while keeping AND/OR/NOT/parens intact."""

    def add_prefix(match: re.Match[str]) -> str:
        text = match.group(0)
        if text.upper() in _OPERATORS:
            return text
        return f'"All Metadata":{text}'

    return _IEEE_TOKEN_RE.sub(add_prefix, query)


def build_term_list(query: str) -> list[str]:
    """Flatten the positive part of the query into a deduped list of bare terms.

    The negative (NOT) part is intentionally dropped: DBs without native NOT
    support (DBLP, CrossRef) would otherwise pull exclusion terms in as positive
    matches. Use ``extract_negative_terms`` to surface the exclusions separately.
    """
    positive, _ = split_positive_negative(query)
    if not positive:
        positive = query
    terms = extract_or_terms(positive)
    if not terms:
        return [positive]
    out: list[str] = []
    for term in terms:
        cleaned = normalize_space(term.replace("-", " "))
        if cleaned and cleaned not in out:
            out.append(cleaned)
    return out


def extract_negative_terms(query: str) -> list[str]:
    """Return the OR-terms from the top-level NOT(...) clause, deduped."""
    _, negative = split_positive_negative(query)
    if not negative:
        return []
    out: list[str] = []
    for term in extract_or_terms(negative):
        cleaned = normalize_space(term.replace("-", " "))
        if cleaned and cleaned not in out:
            out.append(cleaned)
    return out


def build_semanticscholar_query(query: str) -> str:
    """Translate a Boolean query to Semantic Scholar bulk-search syntax.

    S2 bulk supports Lucene-like operators: `|` for OR, juxtaposition for AND,
    `-` for NOT, `*` for wildcard, `""` for phrase. Year filtering is applied
    via a separate `year=` query parameter, not inside the query string.
    """
    s2 = re.sub(r"\s+OR\s+", " | ", query, flags=re.IGNORECASE)
    s2 = re.sub(r"\s+AND\s+", " ", s2, flags=re.IGNORECASE)
    s2 = re.sub(r"\s+NOT\s+", " -", s2, flags=re.IGNORECASE)
    return normalize_space(s2)


def fix_scopus_not(query: str) -> str:
    """Scopus rejects bare ``NOT``; rewrite top-level ``NOT`` clauses as ``AND NOT``."""
    idx = find_top_level_not(query)
    if idx < 0:
        return query
    return f"{query[:idx].rstrip()} AND NOT {query[idx + 3:].lstrip()}"


def build_queries(query: str, start_year: int, end_year: int) -> dict[str, Any]:
    year_or = " OR ".join(str(year) for year in range(start_year, end_year + 1))
    scopus_query = fix_scopus_not(query)
    return {
        "scopus": f"TITLE-ABS-KEY({scopus_query}) AND PUBYEAR > {start_year - 1} AND PUBYEAR < {end_year + 1}",
        "wos": f"TS=({query}) AND PY=({start_year}-{end_year})",
        "ieee": build_ieee_query(query),
        "springer": f"({query}) AND year:{start_year}-{end_year}",
        "sciencedirect": f"({query}) AND PUB-DATE > {start_year - 1} AND PUB-DATE < {end_year + 1}",
        "dblp": build_term_list(query),
        "crossref": build_term_list(query),
        "semanticscholar": build_semanticscholar_query(query),
        "acm": f"AllField:({query})",
        "mdpi": f"({query}) AND ({year_or})",
        "iso": f"({query}) AND ({year_or})",
    }


def timestamped_output_path(output_dir: Path) -> Path:
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return output_dir / f"{timestamp}.txt"


def build_output_text(query: str, start_year: int, end_year: int, sources: list[str]) -> str:
    translated_queries = build_queries(query, start_year, end_year)
    lines = [
        f"generated_at: {datetime.now().astimezone().isoformat(timespec='seconds')}",
        f"year_range: {start_year}-{end_year}",
        "",
        "[original_query]",
        query,
        "",
    ]
    for source in sources:
        query_value = translated_queries[source]
        lines.append(f"[{source}]")
        if isinstance(query_value, list):
            lines.extend(str(item) for item in query_value)
            lines.append("")
        else:
            lines.extend((str(query_value), ""))
        lines.extend(filter_block(source, start_year, end_year, query_value, query))
    return "\n".join(lines).rstrip() + "\n"


def filter_block(
    source: str,
    start_year: int,
    end_year: int,
    query_value: Any,
    original_query: str,
) -> list[str]:
    if source == "ieee":
        return ["[ieee_filter]", f"Publication Year: {start_year}-{end_year}", ""]
    if source == "dblp":
        block = [
            "[dblp_filter]",
            f"Run each DBLP query separately, then filter exported results by year: {start_year}-{end_year}",
            "",
        ]
        negatives = extract_negative_terms(original_query)
        if negatives:
            block.extend(
                [
                    "[dblp_exclusion_terms]",
                    "# DBLP has no native NOT support: drop hits whose title/venue contains any of these terms client-side.",
                    *negatives,
                    "",
                ]
            )
        return block
    if source == "crossref":
        example_term = str(query_value[0]) if isinstance(query_value, list) and query_value else ""
        crossref_filter = f"from-pub-date:{start_year}-01-01,until-pub-date:{end_year}-12-31"
        block = [
            "[crossref_filter]",
            f"filter={crossref_filter}",
            "Run each CrossRef query separately as `query.title=<term>` "
            "with the filter above, then merge the JSON responses. "
            "(query.title restricts matching to the title field, avoiding the "
            "full-text/all-metadata noise that query.bibliographic pulls in.)",
            "",
        ]
        if example_term:
            example_url = (
                "https://api.crossref.org/works"
                f"?query.title={urllib.parse.quote(example_term)}"
                f"&filter={urllib.parse.quote(crossref_filter, safe=':,')}"
                "&rows=20"
            )
            block.extend(["[crossref_example]", example_url, ""])
        negatives = extract_negative_terms(original_query)
        if negatives:
            block.extend(
                [
                    "[crossref_exclusion_terms]",
                    "# CrossRef query.title ignores NOT: drop hits whose title/abstract contains any of these terms client-side.",
                    *negatives,
                    "",
                ]
            )
        return block
    if source == "semanticscholar":
        s2_query = str(query_value) if not isinstance(query_value, list) else " | ".join(query_value)
        block = [
            "[semanticscholar_filter]",
            f"endpoint=https://api.semanticscholar.org/graph/v1/paper/search/bulk",
            f"year={start_year}-{end_year}",
            "fields=paperId,externalIds,title,abstract,authors,venue,journal,year,"
            "publicationDate,publicationTypes,fieldsOfStudy,citationCount,"
            "influentialCitationCount,referenceCount,isOpenAccess,openAccessPdf,url",
            "Send the bulk Boolean query above as the `query` param; paginate via the "
            "`token` field in the response (cursor-style).",
            "",
        ]
        example_url = (
            "https://api.semanticscholar.org/graph/v1/paper/search/bulk"
            f"?query={urllib.parse.quote(s2_query)}"
            f"&year={start_year}-{end_year}"
            "&fields=title,authors,year,venue,citationCount"
        )
        block.extend(["[semanticscholar_example]", example_url, ""])
        return block
    return []


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    if args.query:
        query = args.query.strip()
    else:
        query_path = Path(args.query_file)
        if not query_path.is_absolute():
            query_path = project_root() / query_path
        query = read_query_file(query_path)
    if not query:
        raise SystemExit("Empty query (check --query or --query-file).")
    if args.start_year > args.end_year:
        raise SystemExit("--start-year must be less than or equal to --end-year")

    sources = parse_sources(args.sources)
    output_text = build_output_text(query, args.start_year, args.end_year, sources)

    output_dir = Path(args.output_dir)
    if not output_dir.is_absolute():
        output_dir = project_root() / output_dir
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = timestamped_output_path(output_dir)
    output_path.write_text(output_text, encoding="utf-8")

    print(output_text, end="")
    print(f"\nSaved to: {output_path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
