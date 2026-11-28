.PHONY: dev dev-engine dev-web test build

DATASET ?= practice
ENGINE_PORT ?= 8800

dev:
	@echo "Starting Audit Clue engine API (dataset=$(DATASET), port=$(ENGINE_PORT)) and web UI (port 5173)..."
	@bash -c 'trap "kill 0" EXIT; python3 -m engine.api $(DATASET) --port $(ENGINE_PORT) & npm --prefix web run dev -- --host 127.0.0.1 --port 5173 & wait'

dev-engine:
	python3 -m engine.api $(DATASET) --port $(ENGINE_PORT)

dev-web:
	npm --prefix web run dev -- --host 127.0.0.1 --port 5173

test:
	python3 -m unittest discover -s tests

build:
	npm --prefix web run build
