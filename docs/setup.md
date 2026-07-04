# Setup & operations

## Installing

```bash
./setup.sh
```

One command, idempotent, no sudo, no accounts. It:

1. Verifies macOS on Apple Silicon.
2. Installs missing system tools **into the project's `bin/` folder** —
   static ffmpeg/ffprobe builds, the Ollama CLI, Node.js if absent, and uv.
   (If you have Homebrew it is used for ffmpeg instead; never required.)
3. Starts Docker Desktop if needed, brings up Postgres + Redis, waits for health.
4. Creates `.env` from `.env.example` (kept if it already exists).
5. Installs Python deps (`uv sync`) and runs database migrations.
6. Installs frontend deps.
7. Downloads the AI models into `data/models/`:
   - `qwen3:8b` via Ollama (~5 GB) — clip analysis & metadata
   - `whisper-large-v3-turbo` (MLX, ~1.6 GB) — transcription
   - Silero VAD (~2 MB) — silence detection
   Later-phase models (translation, TTS) download automatically when their
   feature first runs, or via `--all`:
   `cd backend && uv run python -m app.cli.download_models --all`
8. Verifies everything with the doctor check.

Flags: `./setup.sh --skip-models` skips model downloads (useful in development).

## Running

```bash
./start.sh          # start everything + open the dashboard
./start.sh --no-open
./stop.sh           # stop app processes and DB containers
./stop.sh --keep-db # stop app processes, leave Postgres/Redis running
```

`start.sh` starts: Postgres/Redis (Docker), Ollama server, the FastAPI API
(also serving the built frontend at http://127.0.0.1:8000), and both Celery
workers. Every process gets a pidfile in `data/run/` and a log in `data/logs/`.

## Troubleshooting

- **Check health:** `curl http://127.0.0.1:8000/api/health | python3 -m json.tool`
  or `cd backend && uv run python -m app.cli.doctor`.
- **Logs:** `data/logs/{api,worker-ml,worker-media,ollama}.log`.
- **Docker not running:** `start.sh` opens Docker Desktop automatically and
  waits up to 2 minutes.
- **Port conflicts:** Postgres binds 127.0.0.1:5432, Redis 127.0.0.1:6379,
  API :8000. Change ports in `docker-compose.yml` + `.env` if needed.
- **Re-run safely:** both `setup.sh` and `start.sh` are idempotent.

## Where things live

| Path | Contents |
|---|---|
| `data/uploads/` | imported source videos |
| `data/work/<job>/` | per-job pipeline artifacts (resumable) |
| `data/exports/` | finished clips |
| `data/models/` | AI model weights (incl. Ollama models) |
| `data/logs/`, `data/run/` | service logs and pidfiles |
| `bin/` | self-contained ffmpeg/ffprobe/ollama binaries |
