# Development conveniences. End users only need ./setup.sh and ./start.sh.

.PHONY: setup start stop dev api worker-ml worker-media web test lint db

setup:
	./setup.sh

start:
	./start.sh

stop:
	./stop.sh

db:
	docker compose up -d --wait

# Dev mode: hot-reloading API + Vite dev server (run workers separately).
dev: db
	@trap 'kill 0' EXIT; \
	( cd backend && uv run uvicorn app.main:app --reload --port 8000 ) & \
	( cd frontend && npm run dev ) & \
	wait

api: db
	cd backend && uv run uvicorn app.main:app --reload --port 8000

worker-ml:
	cd backend && uv run celery -A app.workers.celery_app worker -Q ml -n ml@%h --pool=solo --loglevel=INFO

worker-media:
	cd backend && uv run celery -A app.workers.celery_app worker -Q media -n media@%h --pool=threads --concurrency=2 --loglevel=INFO

web:
	cd frontend && npm run dev

test:
	cd backend && uv run pytest -q
	cd frontend && npm test --if-present

lint:
	cd backend && uv run ruff check app tests && uv run ruff format --check app tests
	cd frontend && npm run lint
