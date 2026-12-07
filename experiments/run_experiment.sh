#!/bin/bash
# Baseline (libFuzzer alone) vs ensemble (libFuzzer + crs-sql-seedgen) on SQLite.
# Arms alternate within each trial so slow drift on the machine hits both equally.
set -u

TRIALS="${TRIALS:-2}"
SECONDS_PER_RUN="${SECONDS_PER_RUN:-1800}"
# ROOT holds oss-crs, oss-fuzz and the oss-crs work dir.
ROOT="${ROOT:?set ROOT to the directory holding oss-crs and oss-fuzz}"
EXP="$(cd "$(dirname "$0")" && pwd)"
LOGS="$ROOT/logs/experiment"
mkdir -p "$LOGS"
cd "$ROOT/oss-crs"
export DOCKER_DEFAULT_PLATFORM=linux/amd64

run_arm() {
  local arm="$1" trial="$2"
  local run_id="${RUN_PREFIX:-exp}-${arm}-t${trial}"
  export VERTEX_TOKEN
  VERTEX_TOKEN=$(gcloud auth application-default print-access-token)
  echo "$(date '+%F %T') start $run_id"
  uv run oss-crs run --compose-file "$EXP/compose-${arm}.yaml" --work-dir "$ROOT/workdir" \
    --fuzz-proj-path "$ROOT/oss-fuzz/projects/sqlite3" --target-harness ossfuzz \
    --timeout "$SECONDS_PER_RUN" --run-id "$run_id" > "$LOGS/$run_id.log" 2>&1
  echo "$(date '+%F %T') end $run_id exit=$?"
}

uv run oss-crs build-target --compose-file "$EXP/compose-baseline.yaml" --work-dir "$ROOT/workdir" \
  --fuzz-proj-path "$ROOT/oss-fuzz/projects/sqlite3" > "$LOGS/build-baseline.log" 2>&1 \
  || { echo "baseline build failed"; exit 1; }

for trial in $(seq 1 "$TRIALS"); do
  if [ $((trial % 2)) -eq 1 ]; then
    run_arm baseline "$trial"; run_arm ensemble "$trial"
  else
    run_arm ensemble "$trial"; run_arm baseline "$trial"
  fi
done
echo "$(date '+%F %T') all done"
