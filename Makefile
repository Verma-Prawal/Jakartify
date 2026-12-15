.PHONY: install dev test coverage lint format migrate-sample bench docker-build docker-run graph up down logs ps metrics

install:
	python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt

dev:
	uvicorn jakartify.api.app:app --reload --port 8000

test:
	pytest

coverage:
	pytest --cov --cov-report=term --cov-report=html

lint:
	ruff check jakartify tests benchmarks && ruff format --check jakartify tests benchmarks

format:
	ruff format jakartify tests benchmarks

# Offline, deterministic migration of a sample (no API key, no Maven needed)
migrate-sample:
	python -m jakartify migrate samples/bank-ledger --provider rules --sandbox none

bench:
	python benchmarks/run_benchmark.py

graph:
	python -m jakartify graph

docker-build:
	docker build -t jakartify .

docker-run:
	docker run --rm -p 8000:8000 --env-file .env -v jakartify-data:/data jakartify

# Full stack: app + Prometheus + Grafana (see docs/MONITORING.md)
up:
	docker compose up --build -d
	@echo "App http://localhost:8000 | Grafana http://localhost:3000 | Prometheus http://localhost:9090"

down:
	docker compose down

logs:
	docker compose logs -f app

ps:
	docker compose ps

metrics:
	curl -s http://localhost:8000/metrics | grep '^jakartify_'
