.PHONY: up down install migrate api web lint typecheck test test-integration check

up:            ## start local dependencies
	docker compose -f infra/docker-compose.yml up -d --wait postgres redis minio temporal mailpit
down:
	docker compose -f infra/docker-compose.yml down
migrate:       ## apply migrations, create the local app DB role and MinIO bucket
	cd apps/api && uv run alembic upgrade head && uv run python -m mos.cli db-bootstrap && uv run python -m mos.cli storage-bootstrap
install:
	uv sync --all-packages
	pnpm install
api:
	cd apps/api && uv run uvicorn mos.main:app --reload --port 8000
web:
	pnpm dev:web
lint:
	cd apps/api && uv run ruff check . && uv run ruff format --check . && uv run lint-imports
	pnpm -r lint
typecheck:
	cd apps/api && uv run mypy
	pnpm -r typecheck
test:
	cd apps/api && uv run pytest -m "not integration"
test-integration:
	cd apps/api && uv run pytest -m integration
check: lint typecheck test
