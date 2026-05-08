#!/usr/bin/env bash
# Full SLR pipeline:
#   1. export_db_queries.py        -> writes a fresh query/<timestamp>.txt
#   2. search_scopus.py            \
#   3. search_springer.py           \
#   4. search_crossref.py            > all read the latest query/*.txt
#   5. search_semanticscholar.py    /  and write {db}.csv into <outdir>/
#   6. search_dblp.py              /
#   7. merge_csvs.py               -> <outdir>/merge.csv (deduped)
#   8. coverage_baseline.py        -> baseline coverage stats vs merge.csv
#
# Usage:
#   ./run_all.sh <outdir> [extra-args-for-search-scripts...]
# Example:
#   ./run_all.sh results2
#   ./run_all.sh results_pilot --max-results 200    # cap each search to 200

set -euo pipefail

if [[ $# -lt 1 ]]; then
  echo "Usage: $0 <outdir> [extra-args-for-search-scripts...]" >&2
  echo "Example: $0 results2" >&2
  echo "         $0 results_pilot --max-results 200" >&2
  exit 1
fi

OUTDIR="$1"
shift
EXTRA_ARGS=("$@")

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

PIPELINE_START=$(date +%s)
STEP=0
FAILED_STEPS=()

banner() {
  STEP=$((STEP + 1))
  echo
  echo "================================================================================"
  printf "▶ [%s] step %d/8: %s\n" "$(date +%H:%M:%S)" "$STEP" "$*"
  echo "================================================================================"
}

run_step() {
  local label="$1"; shift
  banner "$label"
  local start; start=$(date +%s)
  echo "  command: $*"
  echo "--------------------------------------------------------------------------------"
  "$@"
  local end; end=$(date +%s)
  echo "--------------------------------------------------------------------------------"
  echo "  step $STEP done in $((end - start))s"
}

# Like run_step, but does not abort the pipeline on failure.
# Records the failed step in FAILED_STEPS and continues.
run_step_optional() {
  local label="$1"; shift
  banner "$label"
  local start; start=$(date +%s)
  echo "  command: $*"
  echo "--------------------------------------------------------------------------------"
  local rc=0
  set +e
  "$@"
  rc=$?
  set -e
  local end; end=$(date +%s)
  echo "--------------------------------------------------------------------------------"
  if [[ $rc -ne 0 ]]; then
    echo "  ✖ step $STEP ($label) FAILED with exit code $rc after $((end - start))s — continuing"
    FAILED_STEPS+=("$label (exit $rc)")
  else
    echo "  step $STEP done in $((end - start))s"
  fi
}

echo "▶ outdir = $OUTDIR"
if [[ ${#EXTRA_ARGS[@]} -gt 0 ]]; then
  echo "▶ extra args (passed to search_*.py only): ${EXTRA_ARGS[*]}"
fi

run_step "export_db_queries.py" \
  python3 scripts/export_db_queries.py

run_step_optional "search_scopus.py" \
  python3 scripts/search_scopus.py --outdir "$OUTDIR" ${EXTRA_ARGS[@]+"${EXTRA_ARGS[@]}"}

run_step_optional "search_springer.py" \
  python3 scripts/search_springer.py --outdir "$OUTDIR" ${EXTRA_ARGS[@]+"${EXTRA_ARGS[@]}"}

run_step_optional "search_crossref.py" \
  python3 scripts/search_crossref.py --outdir "$OUTDIR" ${EXTRA_ARGS[@]+"${EXTRA_ARGS[@]}"}

run_step_optional "search_semanticscholar.py" \
  python3 scripts/search_semanticscholar.py --outdir "$OUTDIR" ${EXTRA_ARGS[@]+"${EXTRA_ARGS[@]}"}

run_step_optional "search_dblp.py" \
  python3 scripts/search_dblp.py --outdir "$OUTDIR" ${EXTRA_ARGS[@]+"${EXTRA_ARGS[@]}"}

run_step "merge_csvs.py" \
  python3 scripts/merge_csvs.py --outdir "$OUTDIR"

run_step "coverage_baseline.py" \
  python3 scripts/coverage_baseline.py --outdir "$OUTDIR"

PIPELINE_END=$(date +%s)
echo
echo "================================================================================"
echo "✔ Pipeline finished in $((PIPELINE_END - PIPELINE_START))s"
echo "  outdir: $ROOT/$OUTDIR"
echo "  files:"
ls -la "$ROOT/$OUTDIR" | sed 's/^/    /'
if [[ ${#FAILED_STEPS[@]} -gt 0 ]]; then
  echo
  echo "  ⚠ ${#FAILED_STEPS[@]} optional step(s) failed (continued past):"
  for s in "${FAILED_STEPS[@]}"; do
    echo "    - $s"
  done
fi
echo "================================================================================"
