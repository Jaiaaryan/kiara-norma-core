#!/usr/bin/env bash
# One command to run the whole bench app in docker.
#   ./bench.sh start     build if needed + start web (:3000) and sim (:8765)
#   ./bench.sh stop      stop everything
#   ./bench.sh restart   restart both (e.g. after editing sim/config/bench.yaml or .env)
#   ./bench.sh rebuild   rebuild the images after code changes, then start
#   ./bench.sh logs      follow the logs (Ctrl+C to leave)
#   ./bench.sh status    show container state + health
#   ./bench.sh station   start | stop | logs  NormaCore Station alone (servo driver for the real ElRobots)
#   ./bench.sh usbcam    top camera over the USB cable: Android phone (USB debugging on) running IP Webcam
# BENCH=lab ./bench.sh start   starts on the lab bench profile (default: hackathon = the real rig; switchable in the app)
# start/restart/rebuild also start NormaCore Station on this host when an ElRobot servo adapter (CH343) is plugged in,
# so the sim container can switch to real mode. Station: robot/scripts/run-station.sh + sim/config/station.yaml
# (servo buses only, cameras stay with the browser); calibration persists in robot/station_data.
set -euo pipefail
cd "$(dirname "$0")"
dc() { docker compose "$@"; }

STATION_PID=robot/logs/station.pid
station_running() { [ -f "$STATION_PID" ] && kill -0 "$(cat "$STATION_PID")" 2>/dev/null; }
station_start() {
  # real.driver: pinpipe (sim/pinpipe) opens the servo buses itself: Station must not hold them
  if [ "${1:-}" != force ] && grep -qE '^\s*driver:\s*pinpipe' "sim/config/${BENCH:-hackathon}.yaml" 2>/dev/null; then
    echo "station: not started (real.driver is pinpipe: the sim drives the servo buses itself)"; station_stop >/dev/null; return
  fi
  if station_running; then echo "station already running (pid $(cat "$STATION_PID"))"; return; fi
  if ! ls /dev/serial/by-id/*1a86_USB_Single_Serial* >/dev/null 2>&1; then
    [ "${1:-}" = force ] && echo "no ElRobot servo adapter plugged in - starting Station anyway" || { echo "station: no ElRobot servo adapter plugged in (skipped)"; return; }
  fi
  [ -r /dev/ttyACM0 ] || echo "station: no access to the servo port - install tools/99-elrobot-servo.rules (see AGENTS.md)"
  mkdir -p robot/logs
  # Reachable from the sim container (host.docker.internal = docker0) but not from the LAN: whoever reaches
  # Station can move the arm. Falls back to localhost when docker0 has no address.
  local web; web="$(ip -4 -o addr show docker0 2>/dev/null | awk '{print $4}' | cut -d/ -f1)"
  STATION_WEB="${STATION_WEB:-${web:-127.0.0.1}:8889}" RUST_LOG="${RUST_LOG:-info,inferences=warn}" \
    nohup robot/scripts/run-station.sh -c ../sim/config/station.yaml > robot/logs/station.log 2>&1 &
  echo $! > "$STATION_PID"
  sleep 2
  station_running && echo "station http://${web:-127.0.0.1}:8889 (calibrate the arms there once, log robot/logs/station.log)" \
    || { echo "station failed to start:"; tail -5 robot/logs/station.log; }
}
station_stop() {
  station_running && kill "$(cat "$STATION_PID")" && echo "station stopped" || true
  rm -f "$STATION_PID"
}

# Top camera over USB: adb forwards the phone's IP Webcam port (8080) to this host, so no WiFi is needed. The adb
# server keeps its control port on localhost (-L) but opens forwards on all interfaces (-a), so the sim container
# reaches the stream at host.docker.internal:8080. Needs adb (platform-tools) and USB debugging allowed on the phone.
USBCAM_PORT=8080
usbcam() {
  local adb; adb=$(command -v adb || echo "$HOME/.local/opt/platform-tools/adb")
  [ -x "$adb" ] || { echo "usbcam: adb not installed (skipped)"; return 0; }
  lsusb 2>/dev/null | grep -qiE "android|xiaomi|samsung|google|pixel|oneplus|motorola" || { [ "${1:-}" = force ] || return 0; }
  if ! ss -ltn | grep -q "127.0.0.1:5037 "; then "$adb" kill-server >/dev/null 2>&1 || true; fi
  ss -ltnp 2>/dev/null | grep -q "0.0.0.0:$USBCAM_PORT .*adb" || "$adb" kill-server >/dev/null 2>&1 || true
  "$adb" -a -L tcp:localhost:5037 start-server >/dev/null 2>&1 || true
  if [ "$("$adb" get-state 2>/dev/null)" != device ]; then
    echo "usbcam: phone not ready - turn on USB debugging and allow this PC on the phone (adb devices: $("$adb" devices | tail -n +2 | tr '\n' ' '))"
    return 0
  fi
  "$adb" forward tcp:$USBCAM_PORT tcp:8080 >/dev/null
  if ! curl -sf -m 5 -o /dev/null "http://127.0.0.1:$USBCAM_PORT/shot.jpg"; then
    echo "usbcam: phone connected, but no picture - start the server in the IP Webcam app"; return 0
  fi
  local url="http://host.docker.internal:$USBCAM_PORT/shot.jpg"
  if curl -sf -m 10 -H 'content-type: application/json' -d "{\"url\":\"$url\"}" http://127.0.0.1:8765/api/topcam/url >/dev/null; then
    echo "usbcam: top camera streams over USB ($url, set in the running sim)"
  else   # sim not up yet: it reads the file on start
    echo "$url" > "sim/config/topcam_url_${BENCH:-hackathon}.txt"; echo "usbcam: top camera over USB ($url, applied on sim start)"
  fi
}

case "${1:-start}" in
  start)
    [ -f .env ] || { cp .env.example .env; echo "created .env from .env.example - add OPENAI_API_KEY for the AI features"; }
    station_start
    usbcam
    dc up -d --build
    echo "web  http://localhost:3000"
    echo "sim  http://localhost:8765/api/health"
    ;;
  stop) dc down; station_stop ;;
  restart) station_start; usbcam; dc up -d --force-recreate ;;   # recreate: re-reads .env and the mounted config
  rebuild) station_start; usbcam; dc up -d --build --force-recreate ;;
  station)
    case "${2:-start}" in
      start) station_start force ;;
      stop) station_stop ;;
      logs) tail -f robot/logs/station.log ;;
      *) echo "usage: $0 station {start|stop|logs}"; exit 1 ;;
    esac ;;
  usbcam) usbcam force ;;
  logs) dc logs -f --tail=100 ;;
  status) dc ps; station_running && echo "station running (pid $(cat "$STATION_PID"))" || echo "station not running" ;;
  *) echo "usage: $0 {start|stop|restart|rebuild|logs|status|station|usbcam}"; exit 1 ;;
esac
