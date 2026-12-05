#!/usr/bin/env bash
# One command to run the whole bench app in docker.
#   ./bench.sh start     build if needed + start web (:3000) and sim (:8765)
#   ./bench.sh stop      stop everything
#   ./bench.sh restart   restart both (e.g. after editing sim/config/bench.yaml or .env)
#   ./bench.sh rebuild   rebuild the images after code changes, then start
#   ./bench.sh logs      follow the logs (Ctrl+C to leave)
#   ./bench.sh status    show container state + health
# BENCH=hackathon ./bench.sh start   starts on the hackathon rig profile (default: lab; switchable in the app)
set -euo pipefail
cd "$(dirname "$0")"
dc() { docker compose "$@"; }

case "${1:-start}" in
  start)
    [ -f .env ] || { cp .env.example .env; echo "created .env from .env.example - add OPENAI_API_KEY for the AI features"; }
    dc up -d --build
    echo "web  http://localhost:3000"
    echo "sim  http://localhost:8765/api/health"
    ;;
  stop) dc down ;;
  restart) dc up -d --force-recreate ;;   # recreate: re-reads .env and the mounted config
  rebuild) dc up -d --build --force-recreate ;;
  logs) dc logs -f --tail=100 ;;
  status) dc ps ;;
  *) echo "usage: $0 {start|stop|restart|rebuild|logs|status}"; exit 1 ;;
esac
