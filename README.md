# Clip Studio

A fully self-hosted, single-user AI video clipping studio. Converts long-form
videos (up to 3 hours) into professionally edited short-form vertical clips —
transcription, AI clip selection, face-tracked 9:16 reframing, silence removal,
animated captions, audio enhancement, thumbnails, and metadata.

**Everything runs locally on your Mac.** No paid APIs, no subscriptions, no
accounts, no recurring costs. All AI models are free and open-source.

## Quick start

```bash
./setup.sh    # one time: installs dependencies, AI models, database (~7 GB of models)
./start.sh    # launches everything and opens the dashboard
./stop.sh     # shuts everything down
```

After setup, the workflow is: **open the app → upload a video or paste a
YouTube link → press Process → download finished clips.**

## Requirements

- Apple Silicon Mac (built for a MacBook Air M3, 16 GB RAM)
- Docker Desktop (only for the Postgres + Redis containers)
- Internet connection for the one-time model download

Everything else — ffmpeg, Ollama, Node, Python packages, AI models — is
installed automatically by `setup.sh` into the project's own `bin/` and
`data/` folders. No sudo, no Homebrew required.

## Architecture

```
React SPA  ⇄  FastAPI (native)  ⇄  Celery workers (native, Metal GPU)
                    │                       │
              PostgreSQL (Docker)     Pipeline stages
              Redis (Docker)          whisper / ollama / ffmpeg / mediapipe …
```

- **Hybrid deployment:** only Postgres and Redis run in Docker. The API and ML
  workers run natively so Whisper and the LLM use the Mac's GPU (Metal) —
  Docker on Apple Silicon has no GPU access.
- **Resumable pipeline:** each stage (transcribe, analyze, reframe, …) persists
  its output under `data/work/<job>/`, so failed jobs resume without redoing
  completed work.
- **Swappable models:** every AI model is behind an adapter selected in
  [config/models.yaml](config/models.yaml).

See [docs/architecture.md](docs/architecture.md) for the full design.

## Development

```bash
make dev          # hot-reloading API (:8000) + Vite dev server (:5173)
make worker-ml    # ML queue worker (concurrency 1)
make worker-media # media queue worker (concurrency 2)
make test         # backend pytest + frontend checks
make lint         # ruff + tsc
```

Logs land in `data/logs/`. The API serves docs at `http://127.0.0.1:8000/api/docs`.

## Project layout

```
backend/    FastAPI app, Celery workers, pipeline stages, tests
frontend/   React + TypeScript + Tailwind + shadcn/ui dashboard
config/     models.yaml (AI model registry), caption themes
scripts/    shared shell helpers for setup/start/stop
data/       uploads, work artifacts, exports, model weights (gitignored)
bin/        self-contained binaries downloaded by setup.sh (gitignored)
```
