#!/usr/bin/env bash
# Clip Studio — launch everything and open the app.
# Usage: ./start.sh [--no-open]

source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/scripts/common.sh"

ensure_dirs
load_env

APP_URL="http://${API_HOST:-127.0.0.1}:${API_PORT:-8000}"

step "Starting Clip Studio"

[[ -f "$PROJECT_ROOT/.env" ]] || fail "No .env found — run ./setup.sh first"
command -v ffmpeg >/dev/null 2>&1 || fail "ffmpeg not found — run ./setup.sh first"

ensure_docker_running
docker compose -f "$PROJECT_ROOT/docker-compose.yml" up -d --wait
ok "Postgres and Redis are up"

ensure_ollama_running

step "Building frontend"
if [[ ! -d "$PROJECT_ROOT/frontend/dist" || -n "$(find "$PROJECT_ROOT/frontend/src" "$PROJECT_ROOT/frontend/index.html" -newer "$PROJECT_ROOT/frontend/dist" -print -quit 2>/dev/null)" ]]; then
  (cd "$PROJECT_ROOT/frontend" && npm run build >>"$LOG_DIR/frontend-build.log" 2>&1)
  ok "Frontend built"
else
  ok "Frontend build is current"
fi

step "Starting services"
cd "$PROJECT_ROOT/backend"

start_daemon "api" "$LOG_DIR/api.log" \
  uv run uvicorn app.main:app --host "${API_HOST:-127.0.0.1}" --port "${API_PORT:-8000}"

# --pool=solo / threads: macOS Metal (MLX) and MediaPipe abort in forked
# children, so neither worker may use the default prefork pool.
start_daemon "worker-ml" "$LOG_DIR/worker-ml.log" \
  uv run celery -A app.workers.celery_app worker -Q ml -n ml@%h --pool=solo --loglevel=INFO

start_daemon "worker-media" "$LOG_DIR/worker-media.log" \
  uv run celery -A app.workers.celery_app worker -Q media -n media@%h --pool=threads --concurrency=2 --loglevel=INFO

wait_for "API" 60 curl -sf "$APP_URL/api/health"

step "Clip Studio is running"
printf '  Dashboard: %s%s%s\n' "${BOLD}" "$APP_URL" "${RESET}"
printf '  Stop with: ./stop.sh\n'

[[ "${1:-}" == "--no-open" ]] || open "$APP_URL"
