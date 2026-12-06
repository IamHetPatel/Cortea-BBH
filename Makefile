# Common tasks. Python runs through uv (https://docs.astral.sh/uv/); the frontend needs Node 20+.

.PHONY: install dev api web build run test lint eval demo check

install:            ## Python and frontend dependencies
	uv sync
	cd frontend && npm ci

build:              ## Production frontend build (served by the API on :8000)
	cd frontend && npm run build

run: build          ## API + built UI on http://127.0.0.1:8000
	uv run uvicorn backend.main:app --host 127.0.0.1 --port 8000

api:                ## API only, reloading on change
	uv run uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload

web:                ## Vite dev server on :5173, proxying /api to :8000
	cd frontend && npm run dev

dev:                ## API and Vite dev server together
	$(MAKE) -j2 api web

test:               ## Unit and integration tests (tests needing private practice data skip)
	uv run pytest

lint:               ## Static checks
	uv run ruff check .
	cd frontend && npx tsc --noEmit

eval:               ## Overfitting and false-accusation checks
	uv run python eval/run_all.py

demo:               ## Offline demo: the proof engine on planted fraud cases and innocent look-alikes
	uv run python eval/planted_innocents.py -v

check: lint test eval build
