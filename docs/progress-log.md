# Progress log

Timestamps are UTC. Newest at the bottom. One entry per step: phase, what was done, arm pose / camera placement involved, result, commit.

| Time (UTC) | Phase | What was done | Pose / placement | Result | Commit |
|---|---|---|---|---|---|
| 2026-12-04T20:03Z | Setup | Detected servo bus adapter (WCH CH343) | Follower arm on USB, 12 V | `/dev/cu.usbmodem5B3E0901391`, bus serial `5B3E090139` | — |
| 2026-12-04T20:13Z | Setup | Calibrated follower in Station web UI (manual sweep + Auto Calibrate + Save/Done) | Arm clamped to table | All 8 motors frozen. Midpoints 39 / 3678 / 374 / 265 / 489 / 3819 / 1748 / 4009. Motors 2, 4 and 6 rejected an acceleration write (kept 50), so calibration is unaffected | — |
| 2026-12-04T20:15Z | Setup | Created repo, pushed to private GitHub `Jaiaaryan/kiara-norma-core` | — | OK | 64b335b |
| 2026-12-04T20:42Z | P0 | Phased plan approved (docs/PLAN.md); started conventions + plumbing | World camera mounted, wrist camera on gripper | — | — |
| 2026-12-04T20:44Z | P0/P1 | AGENTS.md (10-min commit rule, safety, conventions), CLAUDE.md, docs/, checkpoint.sh; cloned norma-core v0.1.0-beta.12 and built elrobot-ik (133 upstream tests pass); root uv project (py3.12, OpenCV 5.1, MuJoCo 4.1); generated chessboard + ArUco PDFs | — | Detection verified on rendered PDFs (54/54 corners, IDs 0,1) | (this commit) |
| 2026-12-04T20:45Z | P0 | Started elrobot-ik (tab 'ik api'); smoke test: /health OK, follower 5B3E090139 calibrated:true, torque off; identified world cam efd69… and wrist cam 8a254…; raised station.yaml resize_target 224→480 (needs Station restart) | Arm limp (torque off), tool point read x 0.357, y -0.023, z -0.078 | OK | (this commit) |
| 2026-12-04T21:16Z | P6 (early) | Registered upstream elrobot-ik MCP for chat (.mcp.json → http://127.0.0.1:8020/mcp); solve-only reach map with vertical gripper | No motion | z 0.01 reachable over x 0.10–0.25, \|y\| ≤ 0.15; ready pose (0.16, 0, 0.10) reachable; (0.15, 0, 0.12) and (0.18, 0, 0.10) unreachable | (this commit) |
| 2026-12-04T21:17Z | P6 (early) | First executed move: torque on, slumped pose → ready pose, speed 200 / accel 10 | From (0.406, -0.024, 0.121) to target (0.16, 0, 0.10) vertical gripper | reached in 6.3 s; actual (0.163, 0.001, 0.096): ~6 mm low. /arms still reports torque_enabled:false while holding | (this commit) |
| 2026-12-04T21:25Z | P3-bridge | Restructured kiara into one-folder-per-function packages (config, arm, camera, detection, manipulation, arm_camcal, printables); dark-object detector; pick/place; arm→camera self-calibration collector + homography fitter; 3 unit tests pass; solve-only check of all 38 run waypoints | Hand-guided pick of black block, then lift: block dropped when grip eased by +0.05 (gripper ended 0.57), so EASE set to +0.02. Block now on table under READY, world px ≈ (166,122) at 298×224 | 38/38 reachable | (this commit) |
