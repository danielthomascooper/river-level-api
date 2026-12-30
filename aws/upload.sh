#!/usr/bin/env bash
# Send new and changed lake files to S3:  aws/upload.sh LAKE BUCKET
set -euo pipefail
LAKE=${1:?} BUCKET=${2:?}
for d in "$LAKE"/*/; do
  t=$(basename "$d")
  aws s3 sync "$d" "s3://$BUCKET/lake/$t/" --exclude "*" --include "date=*/*.parquet" --only-show-errors
done
# Athena reads folders, so each single-file table gets its own.
for f in "$LAKE"/*.parquet; do
  t=$(basename "$f" .parquet)
  aws s3 sync "$LAKE" "s3://$BUCKET/lake/$t/" --exclude "*" --include "$t.parquet" --only-show-errors
done
