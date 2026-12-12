.PHONY: help setup setup-backend setup-frontend \
	dev-backend dev-frontend dev-mobile \
	lint lint-backend lint-shared lint-frontend lint-mobile format \
	test test-backend test-shared test-frontend test-mobile test-e2e test-mobile-e2e \
	migrate migrate-new seed \
	openapi-gen openapi-check \
	docker-dev-up docker-dev-down docker-up docker-down

help: ## Show available targets
	@grep -E '^[a-zA-Z0-9_-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-20s\033[0m %s\n", $$1, $$2}'

setup: setup-backend setup-frontend ## Install all backend and JS workspace dependencies

setup-backend: ## Sync Python 3.12 environment via uv
	cd backend && uv sync

setup-frontend: ## Install npm workspace dependencies (@joddi/shared + frontend + mobile) and generate OpenAPI TS types
	npm install && npm run openapi:gen

dev-backend: ## Run FastAPI backend with hot reload
	cd backend && uv run uvicorn joddi.main:app --reload --host 0.0.0.0 --port 8000

dev-frontend: ## Run Vite React frontend with hot reload
	npm run dev:frontend

dev-mobile: ## Run Expo Metro dev server for mobile app
	npm run dev:mobile

lint: lint-backend lint-shared lint-frontend lint-mobile ## Run all backend, shared, frontend, and mobile lint + type checks

lint-backend: ## Run ruff check, ruff format check, and mypy strict
	cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy src

lint-shared: ## Run @joddi/shared TypeScript typecheck
	npm run typecheck:shared

lint-frontend: ## Run frontend TypeScript typecheck and ESLint
	npm run typecheck:frontend && npm run lint:frontend

lint-mobile: ## Run mobile TypeScript typecheck and ESLint
	npm run typecheck:mobile && npm run lint:mobile

format: ## Auto-format backend code with ruff
	cd backend && uv run ruff check --fix . && uv run ruff format .

test: test-backend test-shared test-frontend test-mobile ## Run backend pytest, @joddi/shared, frontend Vitest, and mobile Jest tests

test-backend: ## Run pytest in backend/
	cd backend && uv run pytest

test-shared: ## Run @joddi/shared unit tests
	npm run test:shared

test-frontend: ## Run frontend Vitest unit tests
	npm run test:frontend

test-mobile: ## Run mobile Jest + React Native Testing Library tests
	npm run test:mobile

test-e2e: ## Run Playwright E2E tests in frontend/
	npm run test:e2e

test-mobile-e2e: ## Run Maestro Android E2E flows in mobile/.maestro/
	maestro test mobile/.maestro

migrate: ## Apply Alembic database migrations using DATABASE_MIGRATION_URL
	cd backend && uv run alembic upgrade head

migrate-new: ## Create a new Alembic revision (usage: make migrate-new MSG="init schema")
	cd backend && uv run alembic revision --autogenerate -m "$(MSG)"

seed: ## Seed deterministic demo users, accounts, and 4 months of ledger transactions
	cd backend && uv run python scripts/seed_demo.py

openapi-gen: ## Generate TypeScript schema from contracts/openapi.yaml into @joddi/shared
	npm run openapi:gen

openapi-check: ## Verify generated TypeScript API schema in @joddi/shared has zero drift
	npm run openapi:check

docker-dev-up: ## Start PostgreSQL 16 and Redis 7 via Docker Compose
	docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d postgres redis

docker-dev-down: ## Stop Docker dev services
	docker compose -f docker-compose.yml -f docker-compose.dev.yml down

docker-up: ## Build and start full Joddi stack via Docker Compose
	docker compose up --build -d

docker-down: ## Stop full Joddi Docker Compose stack
	docker compose down
