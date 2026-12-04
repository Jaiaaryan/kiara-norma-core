#!/usr/bin/env bash
# Log a timestamped progress line, then commit and push everything.
# Usage: bash scripts/checkpoint.sh "<what changed>" [phase]
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
MSG="${1:?usage: checkpoint.sh \"message\" [phase]}"
PHASE="${2:-—}"
TS="$(date -u +%Y-%m-%dT%H:%MZ)"
echo "| $TS | $PHASE | $MSG | | | (this commit) |" >> docs/progress-log.md
git add -A
git commit -q -m "$MSG" -m "Checkpoint $TS (phase $PHASE)."
git push -q
echo "Committed and pushed: $(git log -1 --format='%h %s')"
