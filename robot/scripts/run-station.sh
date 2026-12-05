#!/usr/bin/env bash
# Start NormaCore Station (local only) and serve the web UI at http://localhost:8889
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
STATION_VERSION="${STATION_VERSION:-v0.1.0-beta.12}"
BIN="$ROOT/vendor/station-$STATION_VERSION/station"
if [[ ! -x "$BIN" ]]; then
  mkdir -p "$(dirname "$BIN")"
  # release assets: station-macos-arm64.zip, station-macos-x64.zip, station-linux-amd64.tar.gz, station-linux-arm64.tar.gz
  case "$(uname -s)-$(uname -m)" in
    Darwin-arm64) ASSET=station-macos-arm64.zip ;;
    Darwin-x86_64) ASSET=station-macos-x64.zip ;;
    Linux-x86_64) ASSET=station-linux-amd64.tar.gz ;;
    Linux-aarch64|Linux-arm64) ASSET=station-linux-arm64.tar.gz ;;
    *) echo "no Station build for $(uname -s)-$(uname -m)" >&2; exit 1 ;;
  esac
  curl -sSL -o "$ROOT/vendor/$ASSET" "https://github.com/norma-core/norma-core/releases/download/$STATION_VERSION/$ASSET"
  if [[ "$ASSET" == *.zip ]]; then unzip -o -q "$ROOT/vendor/$ASSET" -d "$(dirname "$BIN")"
  else tar -xzf "$ROOT/vendor/$ASSET" -C "$(dirname "$BIN")"; fi
  rm "$ROOT/vendor/$ASSET"
  chmod +x "$BIN"
fi
cd "$ROOT"
# STATION_WEB=0.0.0.0:8889 lets the twin's sim container (docker) reach it; the default stays local only.
exec "$BIN" --web "${STATION_WEB:-127.0.0.1:8889}" --tcp 127.0.0.1:8888 --normfs-base-folder "$ROOT/station_data" "$@"
