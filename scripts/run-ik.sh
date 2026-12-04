#!/usr/bin/env bash
# Start the upstream ElRobot IK/motion API (HTTP + MCP) against the local Station.
# Needs Station running (scripts/run-station.sh). Swagger: http://127.0.0.1:8020/docs
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TAG="v0.1.0-beta.12"   # keep in step with STATION_VERSION in run-station.sh
NC="$ROOT/vendor/norma-core"
if [[ ! -d "$NC" ]]; then
  git clone -q --depth 1 --branch "$TAG" https://github.com/norma-core/norma-core.git "$NC"
fi
cd "$NC/software/station/examples/elrobot-ik-api"
export STATION_URL="${STATION_URL:-ws://localhost:8889/api}"
export IK_HOST="${IK_HOST:-127.0.0.1}"
export IK_PORT="${IK_PORT:-8020}"
export MOTION_SPEED="${MOTION_SPEED:-200}"
export MOTION_ACCEL="${MOTION_ACCEL:-10}"
exec uv run elrobot-ik
