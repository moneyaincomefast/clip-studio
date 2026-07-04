#!/usr/bin/env bash
# Clip Studio — one-command self-installer.
#
# Installs every dependency, downloads all open-source AI models, creates the
# database, and configures the app. Idempotent: safe to re-run any time; it
# skips anything already installed. No accounts, no API keys, no sudo.
#
# Usage: ./setup.sh [--skip-models]

source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/scripts/common.sh"

SKIP_MODELS=false
[[ "${1:-}" == "--skip-models" ]] && SKIP_MODELS=true

FFMPEG_DOWNLOAD_BASE="https://ffmpeg.martin-riedl.de/redirect/latest/macos/arm64/release"
NODE_VERSION="22.14.0"

step "Clip Studio setup"
[[ "$(uname -s)" == "Darwin" ]] || fail "This setup targets macOS."
[[ "$(uname -m)" == "arm64" ]] || fail "This setup targets Apple Silicon (arm64)."
ok "macOS on Apple Silicon"
ensure_dirs

# ---------------------------------------------------------------- system deps
step "System dependencies (installed into ./bin — no sudo needed)"

if ! command -v uv >/dev/null 2>&1; then
  warn "Installing uv (Python package manager)…"
  curl -LsSf https://astral.sh/uv/install.sh | sh >>"$LOG_DIR/setup.log" 2>&1
fi
ok "uv $(uv --version | awk '{print $2}')"

install_ffmpeg_tool() {
  local tool="$1"
  if command -v "$tool" >/dev/null 2>&1; then
    ok "$tool ($(command -v "$tool"))"
    return
  fi
  if command -v brew >/dev/null 2>&1; then
    warn "Installing ffmpeg via Homebrew…"
    brew install ffmpeg >>"$LOG_DIR/setup.log" 2>&1
    ok "$tool (Homebrew)"
    return
  fi
  warn "Downloading static $tool build…"
  local zip="$BIN_DIR/$tool.zip"
  curl -fL --progress-bar "$FFMPEG_DOWNLOAD_BASE/$tool.zip" -o "$zip"
  unzip -oq "$zip" -d "$BIN_DIR"
  rm -f "$zip"
  chmod +x "$BIN_DIR/$tool"
  # Downloaded binaries are quarantined by Gatekeeper; clear it (user-local, no sudo).
  xattr -d com.apple.quarantine "$BIN_DIR/$tool" 2>/dev/null || true
  "$BIN_DIR/$tool" -version >/dev/null 2>&1 || fail "$tool download appears broken"
  ok "$tool (static build in ./bin)"
}
install_ffmpeg_tool ffmpeg
install_ffmpeg_tool ffprobe

if ! command -v ollama >/dev/null 2>&1; then
  warn "Downloading Ollama (local LLM runtime)…"
  tgz="$BIN_DIR/ollama-darwin.tgz"
  curl -fL --progress-bar "https://github.com/ollama/ollama/releases/latest/download/ollama-darwin.tgz" -o "$tgz"
  tar -xzf "$tgz" -C "$BIN_DIR"
  rm -f "$tgz"
  chmod +x "$BIN_DIR/ollama"
  xattr -dr com.apple.quarantine "$BIN_DIR/ollama" 2>/dev/null || true
fi
ok "ollama $(ollama --version 2>/dev/null | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | head -1 || echo '(installed)')"

if ! command -v node >/dev/null 2>&1; then
  warn "Downloading Node.js…"
  tarball="$BIN_DIR/node.tar.gz"
  curl -fL --progress-bar "https://nodejs.org/dist/v${NODE_VERSION}/node-v${NODE_VERSION}-darwin-arm64.tar.gz" -o "$tarball"
  tar -xzf "$tarball" -C "$BIN_DIR"
  rm -f "$tarball"
  ln -sf "$BIN_DIR/node-v${NODE_VERSION}-darwin-arm64/bin/node" "$BIN_DIR/node"
  ln -sf "$BIN_DIR/node-v${NODE_VERSION}-darwin-arm64/bin/npm" "$BIN_DIR/npm"
fi
ok "node $(node --version)"

# ------------------------------------------------------------------- database
step "Database & queue (Postgres + Redis via Docker)"
ensure_docker_running
docker compose -f "$PROJECT_ROOT/docker-compose.yml" up -d --wait
ok "Postgres and Redis are up and healthy"

# -------------------------------------------------------------- configuration
step "Configuration"
if [[ ! -f "$PROJECT_ROOT/.env" ]]; then
  cp "$PROJECT_ROOT/.env.example" "$PROJECT_ROOT/.env"
  ok ".env created from defaults"
else
  ok ".env already exists (kept)"
fi
load_env

# --------------------------------------------------------------- backend deps
step "Backend (Python) dependencies"
(cd "$PROJECT_ROOT/backend" && uv sync --quiet)
ok "Python environment ready"

step "Database migrations"
(cd "$PROJECT_ROOT/backend" && uv run alembic upgrade head >>"$LOG_DIR/setup.log" 2>&1)
ok "Database schema is up to date"

# -------------------------------------------------------------- frontend deps
step "Frontend (Node) dependencies"
(cd "$PROJECT_ROOT/frontend" && npm install --no-fund --no-audit --loglevel=error >>"$LOG_DIR/setup.log" 2>&1)
ok "Frontend dependencies installed"

# ------------------------------------------------------------------ AI models
if [[ "$SKIP_MODELS" == "false" ]]; then
  step "AI models (free & open-source — downloaded once into ./data/models)"
  ensure_ollama_running

  LLM_MODEL="$(cd "$PROJECT_ROOT/backend" && uv run python -c "from app.config import get_settings; print(get_settings().models.llm.model)")"
  if ollama list 2>/dev/null | grep -q "^${LLM_MODEL}"; then
    ok "LLM $LLM_MODEL already downloaded"
  else
    warn "Downloading LLM $LLM_MODEL (~5 GB, one time)…"
    ollama pull "$LLM_MODEL"
    ok "LLM $LLM_MODEL ready"
  fi

  (cd "$PROJECT_ROOT/backend" && uv run python -m app.cli.download_models)
else
  warn "Skipping model downloads (--skip-models)"
fi

# --------------------------------------------------------------- verification
step "Verifying installation"
(cd "$PROJECT_ROOT/backend" && uv run python -m app.cli.doctor) || fail "Verification failed — see messages above"

step "Setup complete 🎉"
printf '  Run %s./start.sh%s to launch Clip Studio.\n' "${BOLD}" "${RESET}"
