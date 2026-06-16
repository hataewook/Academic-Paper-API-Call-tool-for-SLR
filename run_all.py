#!/usr/bin/env python3
import argparse
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path


def project_root() -> Path:
    return Path(__file__).resolve().parents[0]


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the full SLR pipeline with Python instead of Bash.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--start-year",
        type=int,
        help="Inclusive publication start year (forwarded to export_db_queries.py). "
             "Must precede the positional outdir argument.",
    )
    parser.add_argument(
        "--end-year",
        type=int,
        help="Inclusive publication end year (forwarded to export_db_queries.py). "
             "Must precede the positional outdir argument.",
    )
    parser.add_argument("outdir", help="Output directory for search CSVs and merge results.")
    parser.add_argument("extra_args", nargs=argparse.REMAINDER, help="Extra args passed to search_*.py scripts.")
    return parser.parse_args(argv)


def has_max_results_flag(args: list[str]) -> bool:
    return any(arg == "--max-results" or arg.startswith("--max-results=") for arg in args)


def fmt_int(s: str) -> str:
    try:
        return f"{int(s):,}"
    except (TypeError, ValueError):
        return s


def parse_summary(label: str, output: str) -> str:
    if label == "export_db_queries.py":
        m = re.search(r"Saved to:\s*(.+)", output)
        return f"-> {Path(m.group(1).strip()).name}" if m else ""

    if label in ("search_scopus.py", "search_springer.py"):
        provider = "Scopus" if "scopus" in label else "Springer"
        total = re.search(rf"Total results reported by {provider}:\s*(\d+)", output)
        wrote = re.search(r"Wrote (\d+) rows", output)
        parts = []
        if wrote:
            parts.append(f"{wrote.group(1)} rows")
        if total:
            parts.append(f"{fmt_int(total.group(1))} total")
        return " / ".join(parts) if parts else "(no rows)"

    if label in ("search_crossref.py", "search_dblp.py"):
        wrote = re.search(r"Wrote (\d+) unique rows", output)
        first = re.search(r"\[([^\]]+)\] starting\s*\n\s*total[-\s]*(?:results)?:\s*(\d+)", output, re.IGNORECASE)
        if wrote:
            if first:
                return f"{wrote.group(1)} rows ({first.group(1)}: {fmt_int(first.group(2))})"
            return f"{wrote.group(1)} rows"
        return "(no rows)"

    if label == "search_semanticscholar.py":
        m = re.search(r"HTTP (\d+):\s*(.+?)(?:\n|$)", output)
        if m:
            return f"HTTP {m.group(1)}: {m.group(2).strip()[:60]}"
        wrote = re.search(r"Wrote (\d+)", output)
        if wrote:
            return f"{wrote.group(1)} rows"
        for line in reversed(output.strip().splitlines()):
            if line.strip():
                return line.strip()[:80]
        return "(failed)"

    if label == "import_wos.py":
        unique = re.search(r"Unique rows written\s*:\s*(\d+)", output)
        dups = re.search(r"Duplicates removed\s*:\s*(\d+)", output)
        inputs = re.search(r"Inputs \((\d+)\)", output)
        parts = []
        if unique:
            parts.append(f"{unique.group(1)} rows")
        if inputs:
            parts.append(f"{inputs.group(1)} file(s)")
        if dups and int(dups.group(1)) > 0:
            parts.append(f"{dups.group(1)} dup")
        return " / ".join(parts) if parts else ""

    if label == "merge_csvs.py":
        unique = re.search(r"Unique rows written\s*:\s*(\d+)", output)
        dups = re.search(r"Duplicates removed\s*:\s*(\d+)", output)
        filtered = re.search(r"Filtered out\s*:\s*(\d+)", output)
        if unique and dups:
            base = f"{unique.group(1)} unique / {dups.group(1)} dup"
            return f"{base} / {filtered.group(1)} filtered" if filtered else base
        return ""

    if label == "classify_axes.py":
        inc = re.search(r"core_relevant = 1\s*:\s*(\d+)\s*\(([\d.]+)%\)", output)
        if inc:
            return f"{inc.group(1)} candidates ({inc.group(2)}%)"
        return ""

    if label == "coverage_baseline.py":
        baseline = re.search(r"Baseline rows\s*:\s*(\d+)", output)
        matched = re.search(r"Matched\s*:\s*(\d+)\s*\(([\d.]+)%\)", output)
        if baseline and matched:
            return f"{matched.group(1)}/{baseline.group(1)} matched ({matched.group(2)}%)"
        return ""

    return ""


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    root = project_root()
    outdir = args.outdir
    extra_args = args.extra_args or []

    py = sys.executable
    default_search_args = [] if has_max_results_flag(extra_args) else ["--max-results", "10"]

    export_cmd = [py, str(root / "scripts" / "export_db_queries.py")]
    if args.start_year is not None:
        export_cmd += ["--start-year", str(args.start_year)]
    if args.end_year is not None:
        export_cmd += ["--end-year", str(args.end_year)]

    steps: list[tuple[str, list[str], bool]] = [
        ("export_db_queries.py", export_cmd, False),
        ("search_scopus.py",
         [py, str(root / "scripts" / "search_scopus.py"), "--outdir", outdir] + default_search_args + extra_args, True),
        ("search_springer.py",
         [py, str(root / "scripts" / "search_springer.py"), "--outdir", outdir] + default_search_args + extra_args, True),
        ("search_crossref.py",
         [py, str(root / "scripts" / "search_crossref.py"), "--outdir", outdir] + default_search_args + extra_args, True),
        ("search_semanticscholar.py",
         [py, str(root / "scripts" / "search_semanticscholar.py"), "--outdir", outdir] + default_search_args + extra_args, True),
        ("search_dblp.py",
         [py, str(root / "scripts" / "search_dblp.py"), "--outdir", outdir] + default_search_args + extra_args, True),
    ]

    wos_indir = root / "resource" / "wos"
    wos_xlsx = (
        sorted(p for p in wos_indir.glob("*.xlsx") if not p.name.startswith("~$"))
        if wos_indir.is_dir() else []
    )
    if wos_xlsx:
        steps.append((
            "import_wos.py",
            [py, str(root / "scripts" / "import_wos.py"),
             "--indir", str(wos_indir), "--outdir", outdir],
            False,
        ))

    steps.extend([
        ("merge_csvs.py", [py, str(root / "scripts" / "merge_csvs.py"), "--outdir", outdir], False),
        ("classify_axes.py", [py, str(root / "scripts" / "classify_axes.py"), "--outdir", outdir], True),
        ("coverage_baseline.py", [py, str(root / "scripts" / "coverage_baseline.py"), "--outdir", outdir], False),
    ])

    logs_dir = root / "logs"
    logs_dir.mkdir(exist_ok=True)
    log_path = logs_dir / f"{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
    log_file = log_path.open("w", encoding="utf-8")

    total = len(steps)
    failed: list[str] = []
    start = time.time()

    print("=" * 70)
    print(f" SLR Pipeline -- outdir: {outdir}")
    if args.start_year is not None or args.end_year is not None:
        sy = args.start_year if args.start_year is not None else "(default)"
        ey = args.end_year if args.end_year is not None else "(default)"
        print(f" year range : {sy} - {ey}")
    if extra_args:
        print(f" extra args : {' '.join(extra_args)}")
    if wos_xlsx:
        print(f" WoS import : {len(wos_xlsx)} file(s) in resource/wos/")
    else:
        print(f" WoS import : skipped (no .xlsx in resource/wos/)")
    print(f" log file   : {log_path.relative_to(root).as_posix()}")
    print("=" * 70)

    halted = False
    for i, (label, cmd, optional) in enumerate(steps, 1):
        step_start = time.time()
        log_file.write(f"\n{'=' * 70}\n[{i}/{total}] {label}\ncommand: {' '.join(cmd)}\n{'-' * 70}\n")
        log_file.flush()

        try:
            proc = subprocess.run(cmd, cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace")
            output = (proc.stdout or "") + (proc.stderr or "")
            returncode = proc.returncode
        except FileNotFoundError as e:
            output = f"FileNotFoundError: {e}\n"
            returncode = -1

        log_file.write(output)
        if not output.endswith("\n"):
            log_file.write("\n")
        log_file.write(f"exit={returncode}\n")
        log_file.flush()

        elapsed = time.time() - step_start
        summary = parse_summary(label, output)
        status = "OK" if returncode == 0 else "FAIL"
        if returncode != 0 and not summary:
            summary = f"exit {returncode}"

        print(f"[{i}/{total}] {label:<28} {status:<4} {elapsed:>5.1f}s  {summary}")

        if returncode != 0:
            failed.append(label)
            if not optional:
                halted = True
                break

    log_file.close()

    elapsed_total = int(time.time() - start)
    print("=" * 70)
    suffix_parts = []
    if failed:
        suffix_parts.append(f"{len(failed)} failed")
    if halted:
        suffix_parts.append("halted")
    suffix = f"  ({', '.join(suffix_parts)})" if suffix_parts else ""
    print(f" Done in {elapsed_total}s{suffix}")
    if (root / outdir).is_dir():
        files = ", ".join(sorted(os.listdir(root / outdir)))
        print(f" Files: {files}")
    print("=" * 70)
    return 1 if halted else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
