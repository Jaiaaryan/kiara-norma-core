#!/usr/bin/env bash
# Start NormaCore Station (local only) and serve the web UI at http://localhost:8889
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
STATION_VERSION="${STATION_VERSION:-v0.1.0-beta.12}"
BIN="$ROOT/vendor/station-$STATION_VERSION/station"
if [[ ! -x "$BIN" ]]; then
  mkdir -p "$(dirname "$BIN")"
  curl -sSL -o "$ROOT/vendor/station.zip" \
    "https://github.com/norma-core/norma-core/releases/download/$STATION_VERSION/station-macos-arm64.zip"
  unzip -o -q "$ROOT/vendor/station.zip" -d "$(dirname "$BIN")" && rm "$ROOT/vendor/station.zip"
fi
cd "$ROOT"
exec "$BIN" --web 127.0.0.1:8889 --tcp 127.0.0.1:8888 --normfs-base-folder "$ROOT/station_data" "$@"
