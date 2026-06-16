#!/usr/bin/env python3
"""Stage-2 three-axis classifier for the Post-Metaverse SLR.

Two distinct jobs, deliberately kept separate to avoid circular reasoning:

  1. SELECTION (core_relevant) -- flags screening candidates using signals that
     are INDEPENDENT of the three axes (conceptual/structural framing, review,
     post-metaverse). The SLR validates the axes, so axes must not gate selection.
  2. CODING (*_YN, axis_count) -- pre-fills the codebook by keyword-matching each
     axis. These are evidence for the model-validation ANALYSIS, applied to the
     human-included set; they are not a selection criterion.

It does NOT delete rows -- it only appends columns and sorts candidates first.
Appended columns:

  core_relevant, core_reason                    -- axis-independent screening flag
  Physicality_YN, Virtuality_YN, Sociality_YN   -- 0/1 per axis (coding)
  axis_count                                    -- 0..3 axes matched (coding)
  Physicality_terms, Virtuality_terms, Sociality_terms  -- matched keywords

Usage:
  ./classify_axes.py --outdir results1
  ./classify_axes.py --outdir results1 --output-name merge_classified
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from pathlib import Path

# Axis keyword sets, grounded in the 3-axis model (3장 초안):
#   Physicality -> Reality axis  : real-world digitisation, sensory/spatial grounding
#   Virtuality  -> Creation axis : virtual content, simulation, generative creation
#   Sociality   -> Connection axis: social interaction, community, economy, interoperability
# Phrases are matched case-insensitively as substrings; keep them specific enough
# that a bare hit signals genuine engagement with the property (avoid "presence"
# or "spatial" alone). Tune here, then re-run -- no re-crawl needed.
AXIS_TERMS: dict[str, list[str]] = {
    "Physicality": [
        "physicality", "real world", "real-world", "physical space", "physical environment",
        "spatial computing", "digital twin", "embodi", "spatial mapping", "location-based",
        "location aware", "location-aware", "motion capture", "motion tracking", "haptic",
        "mixed reality", "augmented reality", "physical presence", "sensor", "propriocept",
        "tangible", "real-time tracking",
    ],
    "Virtuality": [
        "virtuality", "virtual world", "virtual environment", "avatar", "immersi", "simulat",
        "3d content", "user-generated", "user generated", "ugc", "generative", "procedural",
        "content creation", "virtual object", "world-building", "world building", "game engine",
        "digital twin", "3d reconstruction", "virtual reality",
    ],
    "Sociality": [
        "sociality", "social presence", "social interaction", "co-presence", "copresence",
        "community", "collaborat", "interoperab", "virtual economy", "governance",
        "social network", "multiplayer", "shared space", "social vr", "nft", "token economy",
        "digital identity", "social computing", "user interaction", "virtual currency",
    ],
}

AXIS_PATTERNS = {
    axis: re.compile("|".join(re.escape(t) for t in terms), re.IGNORECASE)
    for axis, terms in AXIS_TERMS.items()
}

# Columns scanned for axis evidence (display names as written by merge_csvs.py).
SCAN_COLUMNS = ["Title", "keywords", "Abstract"]

# --- Core pre-screen (candidate set for human screening) -------------------
# IMPORTANT — this selection is deliberately INDEPENDENT of the three axes.
# The SLR's purpose is to *validate* the Physicality/Virtuality/Sociality frame,
# so selecting papers BY that frame would be circular (you would only "find"
# what you filtered for, and could never disconfirm the model or surface
# dimensions it misses). The three axes are therefore applied only as CODING
# (the *_YN / axis_count columns below), on the human-included set -- never as a
# selection gate. core_relevant flags candidates using theory-neutral signals of
# conceptual/structural engagement with the metaverse. A row qualifies if any of:
#   postmetaverse  -- explicitly about post / next-generation metaverse
#   conceptual     -- a STRONG definitional/theoretical marker in a metaverse title
#                     (about the construct itself -- "defining/taxonomy/what is" --
#                     not weak words like "framework/model" that applied papers use)
#   mv-review      -- a STRUCTURED review of the metaverse in the title (systematic/
#                     scoping/literature review, survey, bibliometric, meta-analysis)
# Tuned to land a few hundred candidates. NOTE: selecting on conceptual/review
# framing narrows scope toward conceptual & synthesis work and under-weights purely
# empirical application studies; disclose this as an explicit *scoping* choice, not
# a neutral filter. PRE-SCREEN to a manageable pool, NOT a final inclusion verdict.
# Tune the patterns here and re-run; no re-crawl needed.
CONCEPT_TITLE_RE = re.compile(
    r"\b(conceptual|conceptualiz|concept of|defining|definition|redefin|taxonom|"
    r"ontolog|typology|what is|nature of|essence of|characteristics of|"
    r"dimensions of|properties of|a theory|theoriz|paradigm|continuum)\b",
    re.IGNORECASE,
)
POSTMETAVERSE_RE = re.compile(
    r"post.?metaverse|next.?generation metaverse|future of the metaverse|beyond the metaverse",
    re.IGNORECASE,
)
REVIEW_TITLE_RE = re.compile(
    r"\b(systematic review|systematic literature|scoping review|literature review|"
    r"bibliometric|meta-analysis|a survey|: a survey|state[- ]of[- ]the[- ]art)\b",
    re.IGNORECASE,
)

# Domain-scope exclusion (chosen 2026-06-11): the review targets RQ1/RQ2 — the
# general Physicality/Virtuality/Sociality framework and how the properties are
# defined/measured — NOT domain applications (RQ3 is handled later by matching real
# services). So a core candidate whose TITLE names a narrow application vertical
# (tourism/agri/industry-SCM/applied-finance/art-sport) or healthcare is demoted to
# core_relevant=0 and tagged in `excluded_domain` (kept in the file, fully auditable).
# education and marketing are deliberately KEPT (they carry RQ2 property-measurement
# studies). NOTE: still axis-independent; "economy/economic" is NOT excluded (virtual
# economy is in-scope for Sociality). Tune here and re-run; no re-crawl.
DOMAIN_EXCLUDE_RE = re.compile(
    r"\b(touris|hospitality|hotel|travel|heritage|museum|destination|"
    r"agricultur|farming|food\b|energy|smart grid|"
    r"industr|manufactur|factory|supply chain|construction|logistics|mining|maritime|"
    r"bank|insurance|accounting|fintech|"
    r"fashion|music|film|sport|athlet|"
    r"health|medic|clinical|patient|surger|surgical|nurs|dental|therap|rehabilit|"
    r"psychiatr|dementia|alzheim|mental health|disease)",
    re.IGNORECASE,
)

# Stale zero-citation demotion (chosen 2026-06-11, option A): candidates published
# STALE_YEAR_MIN..STALE_YEAR_MAX with exactly 0 citations are demoted to priority 3.
# Papers newer than STALE_YEAR_MAX are exempt (0 citations just means recent).
STALE_YEAR_MIN = 2018
STALE_YEAR_MAX = 2024

APPENDED_COLUMNS = [
    "screen_priority", "core_relevant", "core_reason", "excluded_domain", "stale_zero_cite",
    "Physicality_YN", "Virtuality_YN", "Sociality_YN",
    "axis_count",
    "Physicality_terms", "Virtuality_terms", "Sociality_terms",
]


def project_root() -> Path:
    return Path(__file__).resolve().parents[1]


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Tag merged SLR results against the three model axes (Physicality/Virtuality/Sociality).",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--outdir", required=True, help="Directory containing merge.csv (resolved from project root).")
    parser.add_argument("--input-name", default="merge", help="Input filename (without extension).")
    parser.add_argument("--output-name", default="merge_classified", help="Output filename (without extension).")
    parser.add_argument(
        "--min-axes",
        type=int,
        default=2,
        help="Threshold used ONLY for a reported coding statistic (how many papers "
             "address >= N axes). Not a selection gate -- axes are coding, not screening.",
    )
    return parser.parse_args(argv)


def resolve_outdir(raw: str) -> Path:
    path = Path(raw)
    if not path.is_absolute():
        path = project_root() / path
    if not path.is_dir():
        raise SystemExit(f"--outdir is not a directory: {path}")
    return path


def matched_terms(text: str, axis: str) -> list[str]:
    found = [t for t in AXIS_TERMS[axis] if t in text]
    return found


def core_reason(row: dict[str, str]) -> str:
    """Why this row is a screening candidate, or '' if not. Axis-independent by design."""
    title = (row.get("Title") or "")
    title_l = title.lower()
    haystack = title + " " + (row.get("Abstract") or "")
    mv_in_title = "metaverse" in title_l  # also true for "post-metaverse"
    if POSTMETAVERSE_RE.search(haystack):
        return "postmetaverse"
    if mv_in_title and CONCEPT_TITLE_RE.search(title):
        return "conceptual"
    if mv_in_title and REVIEW_TITLE_RE.search(title):
        return "mv-review"
    return ""


def classify_row(row: dict[str, str]) -> dict[str, str]:
    # Axis tags are CODING evidence (applied to the human-included set for the
    # model-validation analysis), NOT a selection gate -- see the note above.
    haystack = " ".join((row.get(col) or "") for col in SCAN_COLUMNS).lower()
    result: dict[str, str] = {}
    count = 0
    for axis in AXIS_TERMS:
        hits = matched_terms(haystack, axis)
        result[f"{axis}_YN"] = "1" if hits else "0"
        result[f"{axis}_terms"] = "; ".join(hits)
        if hits:
            count += 1
    result["axis_count"] = str(count)
    reason = core_reason(row)
    domain = DOMAIN_EXCLUDE_RE.search(row.get("Title") or "")
    domain_term = domain.group(0) if domain else ""
    result["core_reason"] = reason
    result["excluded_domain"] = domain_term
    # A candidate (reason set) is demoted to non-core if its title names an
    # out-of-scope domain (see DOMAIN_EXCLUDE_RE). excluded_domain keeps the audit trail.
    result["core_relevant"] = "1" if (reason and not domain_term) else "0"
    result["stale_zero_cite"] = "0"
    # Screening priority for the spreadsheet: 1 = core (review first), 2 = domain-
    # excluded candidate (review second), 3 = everything else.
    if reason and not domain_term:
        result["screen_priority"] = "1"
    elif reason and domain_term:
        result["screen_priority"] = "2"
    else:
        result["screen_priority"] = "3"
    # Stale zero-citation demotion (chosen 2026-06-11): a candidate from
    # STALE_YEAR_MIN..STALE_YEAR_MAX with exactly 0 citations is low-impact -> drop to
    # priority 3 / non-core. Recent papers (> STALE_YEAR_MAX) are kept (0 cites = just new).
    # Auditable: a priority-3 row with core_reason set but excluded_domain empty was demoted here.
    if result["screen_priority"] in ("1", "2"):
        year = (row.get("Year") or "").strip()
        cites = (row.get("cited_by_count") or "").strip()
        if year.isdigit() and STALE_YEAR_MIN <= int(year) <= STALE_YEAR_MAX and cites == "0":
            result["screen_priority"] = "3"
            result["core_relevant"] = "0"
            result["stale_zero_cite"] = "1"
    return result


def run(args: argparse.Namespace) -> int:
    outdir = resolve_outdir(args.outdir)
    input_path = outdir / f"{args.input_name}.csv"
    output_path = outdir / f"{args.output_name}.csv"
    if not input_path.exists():
        raise SystemExit(f"Input not found: {input_path} (run merge_csvs.py first)")

    with input_path.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        in_fields = reader.fieldnames or []
        rows = list(reader)

    out_fields = in_fields + [c for c in APPENDED_COLUMNS if c not in in_fields]

    per_axis = {axis: 0 for axis in AXIS_TERMS}
    count_dist = {0: 0, 1: 0, 2: 0, 3: 0}
    multi_axis = 0  # coding stat: papers addressing >= --min-axes axes
    core = 0
    domain_excluded = 0  # candidates demoted by the out-of-scope domain filter
    stale_demoted = 0    # candidates demoted by the stale zero-citation rule
    core_reasons: dict[str, int] = {}
    for row in rows:
        tags = classify_row(row)
        row.update(tags)
        for axis in AXIS_TERMS:
            if tags[f"{axis}_YN"] == "1":
                per_axis[axis] += 1
        count_dist[int(tags["axis_count"])] += 1
        if int(tags["axis_count"]) >= args.min_axes:
            multi_axis += 1
        if tags["core_relevant"] == "1":
            core += 1
            core_reasons[tags["core_reason"]] = core_reasons.get(tags["core_reason"], 0) + 1
        elif tags.get("stale_zero_cite") == "1":
            stale_demoted += 1
        elif tags["core_reason"] and tags["excluded_domain"]:
            domain_excluded += 1

    # Sort by screening priority (1 core -> 2 domain-excluded -> 3 rest), then by
    # coding richness and year, so the spreadsheet opens with the core set on top.
    def sort_key(r: dict[str, str]):
        year = r.get("Year") or ""
        return (
            int(r.get("screen_priority") or 3),
            -int(r.get("axis_count") or 0),
            -(int(year) if year.isdigit() else 0),
        )

    rows.sort(key=sort_key)

    with output_path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=out_fields, quoting=csv.QUOTE_ALL)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: (row.get(k) or "") for k in out_fields})

    total = len(rows)
    reason_str = ", ".join(f"{k}={v}" for k, v in sorted(core_reasons.items()))
    print(f"Input                 : {input_path.name} ({total} rows)", file=sys.stderr)
    print(f"core_relevant = 1     : {core} ({100*core/max(1,total):.1f}%)  <- screening candidate set", file=sys.stderr)
    if reason_str:
        print(f"  by reason           : {reason_str}", file=sys.stderr)
    print(f"  domain-excluded       : {domain_excluded} candidates demoted (out-of-scope domain in title)", file=sys.stderr)
    print(f"  stale 0-cite demoted  : {stale_demoted} candidates demoted ({STALE_YEAR_MIN}-{STALE_YEAR_MAX} & 0 citations)", file=sys.stderr)
    print("--- 3-axis coding (for analysis of the included set, NOT a selection gate) ---", file=sys.stderr)
    for axis in AXIS_TERMS:
        print(f"  {axis:<12} matched : {per_axis[axis]} ({100*per_axis[axis]/max(1,total):.1f}%)", file=sys.stderr)
    print(f"  axis_count distribution: 0={count_dist[0]}  1={count_dist[1]}  2={count_dist[2]}  3={count_dist[3]}", file=sys.stderr)
    print(f"  addressing >= {args.min_axes} axes : {multi_axis} ({100*multi_axis/max(1,total):.1f}%)", file=sys.stderr)
    print(f"Wrote                 : {output_path}", file=sys.stderr)
    return 0


def main(argv: list[str]) -> int:
    return run(parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
