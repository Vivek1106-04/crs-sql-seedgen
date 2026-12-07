#!/bin/bash
# Coverage of every seed each run submitted (all CRSs in the run), measured with
# one fixed harness binary by merging into an empty corpus.
set -eu

ROOT="${ROOT:?set ROOT to the directory holding oss-crs and oss-fuzz}"
HARNESS_DIR=$(dirname "$(find "$ROOT/workdir" -type f -name ossfuzz -path '*/BUILD_OUT_DIR/build/*' | head -1)")
OUT="$(cd "$(dirname "$0")" && pwd)/results.csv"
mkdir -p "$ROOT/scratch"
echo "run_id,seed_files,files_kept,features,edges" > "$OUT"

for run_dir in $(find "$ROOT/workdir" -type d -path "*/runs/${RUN_PREFIX:-exp}-*" -prune | sort); do
  run_id=$(basename "$run_dir")
  scratch=$(mktemp -d "$ROOT/scratch/measure.XXXX")
  mkdir -p "$scratch/empty" "$scratch/all"
  find "$run_dir" -type d -path '*/SUBMIT_DIR/*/seeds' -exec sh -c 'cp -n "$1"/* "$2"/ 2>/dev/null || true' _ {} "$scratch/all" \;
  seeds=$(find "$scratch/all" -type f | wc -l | tr -d ' ')
  line=$(docker run --rm --platform linux/amd64 -v "$HARNESS_DIR":/out:ro -v "$scratch":/m \
    gcr.io/oss-fuzz-base/base-runner:latest /out/ossfuzz -merge=1 -timeout=10 -rss_limit_mb=2048 \
    -close_fd_mask=3 /m/empty /m/all 2>&1 | grep 'new features added' || true)
  kept=$(echo "$line" | sed -E 's/.*: ([0-9]+) new files.*/\1/')
  features=$(echo "$line" | sed -E 's/.* with ([0-9]+) new features.*/\1/')
  edges=$(echo "$line" | sed -E 's/.*; ([0-9]+) new coverage edges.*/\1/')
  echo "$run_id,$seeds,$kept,$features,$edges" >> "$OUT"
  rm -rf "$scratch"
done
cat "$OUT"
