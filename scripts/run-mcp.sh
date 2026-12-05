#!/usr/bin/env bash
# kiara-arm MCP server + web UI. Needs Station and the IK API running (run-station.sh, run-ik.sh).
# UI: http://127.0.0.1:8030   MCP: http://127.0.0.1:8030/mcp
# A previous copy of this server still holding the port is stopped first; anything else on the port is left alone.
set -euo pipefail
cd "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PORT="${KIARA_PORT:-8030}"
for pid in $(lsof -ti "tcp:$PORT" -sTCP:LISTEN 2>/dev/null || true); do
  if ps -o command= -p "$pid" | grep -q "kiara.app.main"; then
    echo "stopping the previous kiara server (pid $pid) on port $PORT"
    kill "$pid"
    # open browser tabs keep its event streams alive, so it may never finish shutting down: give it 3 s, then force
    for _ in $(seq 15); do kill -0 "$pid" 2>/dev/null || break; sleep 0.2; done
    kill -9 "$pid" 2>/dev/null || true
  else
    echo "port $PORT is used by another program (pid $pid): $(ps -o command= -p "$pid")" >&2
    exit 1
  fi
done
exec uv run python -m kiara.app.main
