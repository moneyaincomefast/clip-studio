#!/usr/bin/env bash
# Shared helpers sourced by setup.sh / start.sh / stop.sh.

set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BIN_DIR="$PROJECT_ROOT/bin"
DATA_DIR="$PROJECT_ROOT/data"
RUN_DIR="$DATA_DIR/run"
LOG_DIR="$DATA_DIR/logs"

# Project-local binaries (ffmpeg, ollama, …) take precedence, then uv's
# default install location, then the system.
export PATH="$BIN_DIR:$HOME/.local/bin:$PATH"

BOLD=$(tput bold 2>/dev/null || true)
GREEN=$(tput setaf 2 2>/dev/null || true)
YELLOW=$(tput setaf 3 2>/dev/null || true)
RED=$(tput setaf 1 2>/dev/null || true)
RESET=$(tput sgr0 2>/dev/null || true)

step()  { printf '\n%s==> %s%s\n' "${BOLD}" "$1" "${RESET}"; }
ok()    { printf '%s  ✓ %s%s\n' "${GREEN}" "$1" "${RESET}"; }
warn()  { printf '%s  ! %s%s\n' "${YELLOW}" "$1" "${RESET}"; }
fail()  { printf '%s  ✗ %s%s\n' "${RED}" "$1" "${RESET}"; exit 1; }

ensure_dirs() {
  mkdir -p "$BIN_DIR" "$RUN_DIR" "$LOG_DIR" \
    "$DATA_DIR/uploads" "$DATA_DIR/work" "$DATA_DIR/exports" \
    "$DATA_DIR/models" "$DATA_DIR/broll-library"
}

load_env() {
  if [[ -f "$PROJECT_ROOT/.env" ]]; then
    set -a
    # shellcheck disable=SC1091
    source "$PROJECT_ROOT/.env"
    set +a
  fi
}

# wait_for <name> <timeout_seconds> <command…>
wait_for() {
  local name="$1" timeout="$2"; shift 2
  local waited=0
  until "$@" >/dev/null 2>&1; do
    if (( waited >= timeout )); then
      fail "$name did not become ready within ${timeout}s"
    fi
    sleep 2; waited=$((waited + 2))
  done
  ok "$name is ready"
}

docker_ready() { docker info >/dev/null 2>&1; }

ensure_docker_running() {
  if docker_ready; then
    ok "Docker daemon is running"
    return
  fi
  if [[ -d "/Applications/Docker.app" ]]; then
    warn "Docker is not running — starting Docker Desktop…"
    open -a Docker
    wait_for "Docker daemon" 120 docker info
  else
    fail "Docker Desktop is not installed. Install it from https://docker.com/products/docker-desktop and re-run."
  fi
}

# start_daemon <name> <logfile> <command…> — background process with pidfile.
start_daemon() {
  local name="$1" logfile="$2"; shift 2
  local pidfile="$RUN_DIR/$name.pid"
  if [[ -f "$pidfile" ]] && kill -0 "$(cat "$pidfile")" 2>/dev/null; then
    ok "$name already running (pid $(cat "$pidfile"))"
    return
  fi
  "$@" >>"$logfile" 2>&1 &
  echo $! > "$pidfile"
  ok "$name started (pid $!, log: ${logfile#"$PROJECT_ROOT"/})"
}

# stop_daemon <name>
stop_daemon() {
  local name="$1"
  local pidfile="$RUN_DIR/$name.pid"
  if [[ -f "$pidfile" ]]; then
    local pid; pid="$(cat "$pidfile")"
    if kill -0 "$pid" 2>/dev/null; then
      kill "$pid" 2>/dev/null || true
      for _ in $(seq 1 10); do kill -0 "$pid" 2>/dev/null || break; sleep 1; done
      kill -9 "$pid" 2>/dev/null || true
      ok "$name stopped"
    fi
    rm -f "$pidfile"
  fi
}

ensure_ollama_running() {
  if curl -sf "${OLLAMA_BASE_URL:-http://127.0.0.1:11434}/api/version" >/dev/null 2>&1; then
    ok "Ollama server is running"
    return
  fi
  command -v ollama >/dev/null 2>&1 || fail "ollama binary not found — run ./setup.sh first"
  start_daemon "ollama" "$LOG_DIR/ollama.log" env OLLAMA_MODELS="$DATA_DIR/models/ollama" ollama serve
  wait_for "Ollama server" 60 curl -sf "${OLLAMA_BASE_URL:-http://127.0.0.1:11434}/api/version"
}
