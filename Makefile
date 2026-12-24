SHELL := /bin/bash
.DEFAULT_GOAL := help

COMPOSE := docker compose
DEV     := docker compose -f docker-compose.yml -f docker-compose.dev.yml
# One-off container from the dev image, which has the test and lint tools.
RUN_API := $(DEV) run --rm --build
# Tests use the worker service because it also has the outbox_relay login.
TEST    := $(DEV) run --rm --build -e APP_ENV=test worker pytest
RUN_WEB := $(DEV) run --rm --build --no-deps web

# Extra arguments, e.g.  make test ARGS="-k tenant -x"
ARGS ?=

.PHONY: help up down dev migrate migration test safety scenarios lint backup seed-demo check-contributors not-production

help: ## List the available targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  %-20s %s\n", $$1, $$2}'

up: ## Validate, build and start the production stack
	./deploy.sh

down: ## Stop the stack (data volumes are kept)
	$(DEV) down --remove-orphans

dev: not-production ## Start with hot reload, attached to the logs
	./deploy.sh --init-env
	./deploy.sh --check
	$(DEV) up --build

migrate: ## Apply pending Alembic migrations
	$(COMPOSE) run --rm --build migrate

migration: not-production ## Generate a migration from model changes: make migration MSG="add x"
	@test -n "$(MSG)" || { echo "Usage: make migration MSG=\"what changed\"" >&2; exit 1; }
	$(DEV) run --rm --build --user "$$(id -u):$$(id -g)" migrate alembic revision --autogenerate -m "$(MSG)"

test: not-production ## Run the whole backend test suite
	$(TEST) $(ARGS)

safety: not-production ## Run tests marked "safety"
	$(TEST) -m safety $(ARGS)

scenarios: not-production ## Run tests marked "scenario"
	$(TEST) -m scenario $(ARGS)

lint: ## Lint and type-check backend and frontend
	$(RUN_API) --no-deps api sh -c "ruff check . && ruff format --check . && mypy app"
	$(RUN_WEB) sh -c "npm run lint && npx tsc --noEmit"

backup: ## Take a database backup now
	$(COMPOSE) exec -T backup gosu postgres /bin/sh /opt/backup.sh

seed-demo: not-production ## Load the fictional demo data
	$(COMPOSE) run --rm --build api python -m app.seed --demo $(ARGS)

check-contributors: ## List contributors; fail on AI attribution in Git history
	./deploy.sh --check-contributors

not-production:
	@env_value="$${APP_ENV:-$$(sed -n 's/^APP_ENV=//p' .env 2>/dev/null | tail -n 1 | tr -d "\"' \r")}"; \
	if [ "$$env_value" = production ]; then \
	  echo "Refusing to run: APP_ENV=production" >&2; exit 1; \
	fi
