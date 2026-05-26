#!/usr/bin/env python3
"""Import Web of Science (WoS) Excel export files into the SLR pipeline.

Reads .xlsx files from --indir (defaults to ``resource/wos/``), maps WoS field
codes (UT, TI, AU, DI, ...) to the pipeline's 22-column schema, dedupes by WoS
UT (accession number), and writes ``<outdir>/wos.csv``. The output is directly
consumable by ``merge_csvs.py``.

Usage:

  ./import_wos.py --indir resource/wos --outdir results2

Requires: openpyxl  (``pip install openpyxl`` — usually preinstalled in Anaconda)

See WOS_MANUAL_GUIDE.md for the manual export procedure that produces the
input files.
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path
from typing import Any, Iterator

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
        description="Convert WoS Excel exports to <outdir>/wos.csv in the SLR schema.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--indir",
        default="resource/wos",
        help="Directory containing WoS Excel exports (*.xlsx). Relative paths resolved from project root.",
    )
    parser.add_argument(
        "--outdir",
        required=True,
        help="Output directory for wos.csv. Relative paths resolved from project root.",
    )
    parser.add_argument(
        "--output-name",
        default="wos",
        help="Output filename without extension.",
    )
    return parser.parse_args(argv)


def resolve_path(raw: str, must_exist: bool = False) -> Path:
    path = Path(raw)
    if not path.is_absolute():
        path = project_root() / path
    if must_exist and not path.exists():
        raise SystemExit(f"Path does not exist: {path}")
    return path


def find_xlsx_files(indir: Path) -> list[Path]:
    if not indir.is_dir():
        raise SystemExit(f"--indir is not a directory: {indir}")
    xlsx_files = sorted(p for p in indir.glob("*.xlsx") if not p.name.startswith("~$"))
    xls_files = sorted(indir.glob("*.xls"))
    if xls_files and not xlsx_files:
        raise SystemExit(
            f"Found only legacy .xls files in {indir}. Re-export from WoS as .xlsx, "
            f"or open each file in Excel and 'Save As' .xlsx. Legacy .xls is not supported."
        )
    if xls_files:
        print(f"  warn: ignoring {len(xls_files)} .xls file(s); only .xlsx is supported")
    return xlsx_files


def load_openpyxl() -> Any:
    try:
        from openpyxl import load_workbook  # type: ignore
        return load_workbook
    except ImportError:
        raise SystemExit(
            "openpyxl is required to read WoS .xlsx exports.\n"
            "Install it with:  pip install openpyxl"
        )


def clean(value: Any) -> str:
    if value is None:
        return ""
    s = str(value).strip()
    s = s.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    return " ".join(s.split())


def split_semicolon(value: str) -> list[str]:
    return [p.strip() for p in value.split(";") if p.strip()]


def first_author(au: str) -> str:
    parts = split_semicolon(au)
    return parts[0] if parts else ""


def combine_pages(bp: str, ep: str) -> str:
    bp, ep = bp.strip(), ep.strip()
    if bp and ep:
        return f"{bp}-{ep}"
    return bp or ep


def combine_keywords(de: str, kid: str) -> str:
    seen: set[str] = set()
    out: list[str] = []
    for raw in (de, kid):
        for term in split_semicolon(raw):
            key = term.lower()
            if key in seen:
                continue
            seen.add(key)
            out.append(term)
    return "; ".join(out)


def combine_pub_date(pd: str, py: str) -> str:
    pd, py = pd.strip(), py.strip()
    if pd and py:
        if py in pd:
            return pd
        return f"{pd} {py}"
    return pd or py


def url_from_doi(doi: str) -> str:
    doi = doi.strip()
    if not doi:
        return ""
    if doi.lower().startswith("http"):
        return doi
    return f"https://doi.org/{doi}"


def map_row(headers: list[str], values: list[Any]) -> dict[str, str]:
    h = {code.strip(): i for i, code in enumerate(headers) if code}

    def g(code: str) -> str:
        idx = h.get(code)
        if idx is None or idx >= len(values):
            return ""
        return clean(values[idx])

    ut = g("UT")
    di = g("DI")
    au = g("AU")
    af = g("AF")
    py = g("PY")
    pd = g("PD")
    bp = g("BP")
    ep = g("EP")
    de = g("DE")
    kid = g("ID")
    tc = g("TC") or g("Z9")

    return {
        "source_db": "WoS",
        "db_id": ut,
        "doi": di,
        "title": g("TI"),
        "first_author": first_author(au),
        "authors": af or au,
        "venue": g("SO"),
        "document_type": g("DT"),
        "publication_date": combine_pub_date(pd, py),
        "year": py,
        "volume": g("VL"),
        "issue": g("IS"),
        "pages": combine_pages(bp, ep),
        "issn": g("SN") or g("EI"),
        "publisher": g("PU"),
        "language": g("LA"),
        "cited_by_count": tc,
        "is_open_access": g("OA"),
        "keywords": combine_keywords(de, kid),
        "abstract": g("AB"),
        "url": url_from_doi(di),
        "matched_terms": "",
    }


def iter_sheets(load_workbook: Any, path: Path) -> Iterator[tuple[list[str], list[list[Any]]]]:
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        for ws in wb.worksheets:
            rows_iter = ws.iter_rows(values_only=True)
            try:
                header_row = next(rows_iter)
            except StopIteration:
                continue
            headers = [clean(c) for c in header_row]
            # Only treat as WoS data if at least one of the core codes is present.
            if not any(h in {"UT", "TI", "AU", "DI"} for h in headers):
                continue
            data_rows: list[list[Any]] = []
            for row in rows_iter:
                if any(c not in (None, "") for c in row):
                    data_rows.append(list(row))
            yield headers, data_rows
    finally:
        wb.close()


def dedup_key(row: dict[str, str], fallback_id: str) -> tuple[str, bool]:
    """Return (key, is_fallback). UT preferred, then DOI, then synthetic."""
    ut = row.get("db_id", "").strip()
    if ut:
        return f"ut:{ut.lower()}", False
    doi = row.get("doi", "").strip()
    if doi:
        return f"doi:{doi.lower()}", False
    return f"fallback:{fallback_id}", True


def write_csv(rows: list[dict[str, str]], output_path: Path) -> int:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_FIELDS, quoting=csv.QUOTE_ALL)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, "") for k in CSV_FIELDS})
    return len(rows)


def run(args: argparse.Namespace) -> int:
    indir = resolve_path(args.indir, must_exist=True)
    outdir = resolve_path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    output_path = outdir / f"{args.output_name}.csv"

    print(f"Indir : {indir}")
    print(f"Outdir: {outdir}")

    xlsx_files = find_xlsx_files(indir)
    if not xlsx_files:
        raise SystemExit(f"No .xlsx files found in {indir}")
    print(f"Inputs ({len(xlsx_files)}): {[p.name for p in xlsx_files]}")

    load_workbook = load_openpyxl()

    all_rows: list[dict[str, str]] = []
    seen: set[str] = set()
    total_read = 0
    duplicates = 0
    missing_id = 0
    files_no_data = 0

    for path in xlsx_files:
        file_rows = 0
        file_new = 0
        file_dup = 0
        sheets_with_data = 0
        for headers, data_rows in iter_sheets(load_workbook, path):
            sheets_with_data += 1
            for idx, values in enumerate(data_rows):
                row = map_row(headers, values)
                total_read += 1
                file_rows += 1
                key, is_fallback = dedup_key(row, f"{path.name}:{idx}")
                if is_fallback:
                    missing_id += 1
                if key in seen:
                    duplicates += 1
                    file_dup += 1
                    continue
                seen.add(key)
                all_rows.append(row)
                file_new += 1
        if sheets_with_data == 0:
            files_no_data += 1
            print(f"  {path.name:<40} (no WoS-shaped sheet found)")
            continue
        print(
            f"  {path.name:<40} rows={file_rows:>6}  new={file_new:>6}  duplicates={file_dup:>5}"
        )

    all_rows.sort(
        key=lambda r: (
            -(int(r["year"]) if (r.get("year") or "").isdigit() else 0),
            (r.get("title") or "").lower(),
        )
    )

    written = write_csv(all_rows, output_path)

    print()
    print(f"Total rows read       : {total_read}")
    print(f"Duplicates removed    : {duplicates}")
    if missing_id:
        print(f"  warn: rows without UT or DOI: {missing_id} (kept with fallback ID)")
    if files_no_data:
        print(f"  warn: {files_no_data} file(s) had no WoS-shaped sheet")
    print(f"Unique rows written   : {written}  -> {output_path}")
    return 0


def main(argv: list[str]) -> int:
    return run(parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
