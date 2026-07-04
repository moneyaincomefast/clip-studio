#!/usr/bin/env bash
# Clip Studio — stop all services.
# Usage: ./stop.sh [--keep-db]   (--keep-db leaves Postgres/Redis containers running)

source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/scripts/common.sh"

step "Stopping Clip Studio"

stop_daemon "api"
stop_daemon "worker-ml"
stop_daemon "worker-media"
stop_daemon "ollama"

if [[ "${1:-}" != "--keep-db" ]] && docker_ready; then
  docker compose -f "$PROJECT_ROOT/docker-compose.yml" stop
  ok "Postgres and Redis stopped"
fi

step "All services stopped"
