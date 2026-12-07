#!/bin/sh
set -eu

CORPUS=/artifacts/corpus
mkdir -p "$CORPUS"

libCRS download-build-output build /out
libCRS register-submit-dir seed "$CORPUS"

exec python3 /opt/seedgen/seedgen.py \
    --harness "/out/${OSS_CRS_TARGET_HARNESS}" \
    --corpus "$CORPUS" \
    --log-dir "${OSS_CRS_LOG_DIR:-/work}"
