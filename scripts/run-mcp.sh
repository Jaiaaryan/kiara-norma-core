#!/usr/bin/env bash
# kiara-arm MCP server + web UI. Needs Station and the IK API running (run-station.sh, run-ik.sh).
# UI: http://127.0.0.1:8030   MCP: http://127.0.0.1:8030/mcp
set -euo pipefail
cd "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
exec uv run python -m kiara.app.main
