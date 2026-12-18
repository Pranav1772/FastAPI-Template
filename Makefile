.DEFAULT_GOAL := help
COMPOSE      := docker compose
COMPOSE_TEST := docker compose -f docker-compose.test.yml
RUN          := $(COMPOSE) run --rm api

.PHONY: help env up down logs build ps shell psql migrate makemigration downgrade \
        worker-ping worker-queues test-email test test-unit migration-check lint format \
        typecheck check hooks pre-commit ci clean

help: ## Show available commands
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-15s\033[0m %s\n", $$1, $$2}'

env: ## Create .env from .env.example (if missing)
	@test -f .env || cp .env.example .env

# ── Stack ───────────────────────────────────────────────────────────────
up: env ## Start the dev stack (api, worker, scheduler, db, redis) in the background
	$(COMPOSE) up -d --build

down: ## Stop the dev stack
	$(COMPOSE) down

logs: ## Follow logs (make logs s=api)
	$(COMPOSE) logs -f $(s)

build: ## Rebuild images
	$(COMPOSE) build

ps: ## Show container status
	$(COMPOSE) ps

shell: ## Open a shell in the api container
	$(COMPOSE) exec api bash

worker-ping: ## Ping every Celery worker
	$(COMPOSE) exec worker celery -A app.worker.celery_app inspect ping

worker-queues: ## Show the queues each worker consumes
	$(COMPOSE) exec worker celery -A app.worker.celery_app inspect active_queues

test-email: ## Send a test email now (make test-email to=you@example.com)
	$(COMPOSE) exec api python -m app.cli send-test-email --to $(to)

psql: ## Open psql in the db container
	$(COMPOSE) exec db sh -c 'psql -U $$POSTGRES_USER -d $$POSTGRES_DB'

# ── Migrations ──────────────────────────────────────────────────────────
migrate: ## Apply all migrations
	$(RUN) alembic upgrade head

makemigration: ## Autogenerate a migration (make makemigration msg="add orders table")
	$(RUN) alembic revision --autogenerate -m "$(msg)"

downgrade: ## Roll back one migration
	$(RUN) alembic downgrade -1

# ── Quality ─────────────────────────────────────────────────────────────
test: ## Run the full test suite in an isolated Docker stack
	$(COMPOSE_TEST) run --rm --build test; status=$$?; $(COMPOSE_TEST) down -v; exit $$status

test-unit: ## Run unit tests locally (no Docker needed)
	uv run pytest tests/unit

migration-check: ## Migrations: upgrade, drift check, downgrade, upgrade (fresh test DB)
	$(COMPOSE_TEST) run --rm --build test sh -c "alembic upgrade head && alembic check && alembic downgrade base && alembic upgrade head"; status=$$?; $(COMPOSE_TEST) down -v; exit $$status

lint: ## Lint with ruff
	uv run ruff check .

format: ## Format with ruff
	uv run ruff format . && uv run ruff check --fix .

typecheck: ## Type-check with mypy
	uv run mypy

check: lint typecheck test-unit ## Lint + typecheck + unit tests

hooks: ## Install the git pre-commit hooks
	uv run pre-commit install

pre-commit: ## Run every pre-commit hook on all files
	uv run pre-commit run --all-files

ci: pre-commit test-unit migration-check test ## Everything CI runs (except the prod image build)

clean: ## Stop everything and delete volumes (DESTROYS local DB data)
	$(COMPOSE) down -v
	$(COMPOSE_TEST) down -v
