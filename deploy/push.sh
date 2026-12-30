#!/usr/bin/env bash
# Deploy the committed code:  deploy/push.sh user@host
set -euo pipefail
cd "$(dirname "$0")/.."
[ -z "$(git status --porcelain -- rla)" ] || { echo "uncommitted changes under rla/" >&2; exit 1; }
git archive HEAD rla | ssh "$1" 'set -e; cd /srv/river-api/app; rm -rf .new; mkdir .new; tar -x -C .new; rm -rf .old; [ ! -d rla ] || mv rla .old; mv .new/rla rla; rmdir .new'
# Last, because the server restarts the API when this file changes.
git rev-parse --short HEAD | ssh "$1" 'cat > /srv/river-api/app/VERSION'
