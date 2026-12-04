# kiara-arm MCP server and web UI (Phases 6–7)

One process (`bash scripts/run-mcp.sh`) serves both:

- **MCP** (Streamable HTTP): `http://127.0.0.1:8030/mcp`. Registered in `.mcp.json` as `kiara-arm`. Needs Station and the IK API running.
- **UI**: `http://127.0.0.1:8030/`. Live world + wrist feeds with detections and the table grid (once calibrated), arm pose/gripper/motor steps, click-to-table readout (debug only, no motion), and a live timeline of every MCP tool call (SSE).

## Tools

| Tool | Moves the arm? | What it does |
|---|---|---|
| `arm_state` | no | tool-point pose, gripper, torque, motor steps |
| `look(camera, color)` | no | annotated frame + JSON list of objects (pixel, table x/y when calibrated) |
| `find_objects(color)` | no | objects of a colour (`green`, or `dark`) in the world camera |
| `pixel_to_table(u, v)` | no | world pixel → table x/y (needs `calibration/world_table_homography.yaml`) |
| `move_to(x, y, z, yaw, execute=false)` | only with `execute=true` | vertical-gripper move; solve-only by default |
| `set_gripper(open)` | yes | 0 closed … 1 open |
| `pick(x, y, yaw)` / `place(x, y, yaw)` | yes | checked top-down sequences with straight vertical legs |
| `home()` / `park()` | yes | ready pose / swing aside so the world camera sees the table |

Resource `kiara://agents` serves AGENTS.md (safety rules). Every call is appended to `logs/toolcalls.jsonl`.

## Code

`kiara/mcp_server/` (tools), `kiara/ui/` (routes + static page), `kiara/toolcalls/` (call recorder), `kiara/mapping/` (pixel ↔ table homography), `kiara/app/` (composes MCP + UI, port 8030).

Note: FastAPI's built-in telemetry is switched off in `kiara/app/main.py`; with the installed opentelemetry-api it fails every request.
