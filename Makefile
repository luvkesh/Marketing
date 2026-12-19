.PHONY: up down install migrate api web worker api-client lint typecheck test test-integration test-temporal e2e sast images check

up:            ## start local dependencies
	docker compose -f infra/docker-compose.yml up -d --wait postgres redis minio clamav temporal mailpit
down:
	docker compose -f infra/docker-compose.yml down
migrate:       ## apply migrations, create the local app, relay, purge and platform DB roles and MinIO bucket
	cd apps/api && uv run alembic upgrade head && uv run python -m mos.cli observation-partitions && uv run python -m mos.cli db-bootstrap && uv run python -m mos.cli db-bootstrap --role relay && uv run python -m mos.cli db-bootstrap --role purge && uv run python -m mos.cli db-bootstrap --role platform && uv run python -m mos.cli db-bootstrap --role auditor && uv run python -m mos.cli storage-bootstrap
install:
	uv sync --all-packages
	pnpm install
api:
	cd apps/api && uv run uvicorn mos.main:app --reload --port 8000
web:
	pnpm dev:web
worker:        ## run Temporal workers for every pool and the outbox relay (needs `make up`)
	cd apps/api && (uv run python -m mos.cli worker --pool orchestration & uv run python -m mos.cli worker --pool connectors & uv run python -m mos.cli worker --pool agents & uv run python -m mos.cli outbox-relay & wait)
api-client:    ## regenerate the typed web API client after API changes (CI checks it)
	cd apps/api && uv run python -m mos.cli openapi > ../../packages/api-client/openapi.json
	pnpm --filter @mos/api-client generate
lint:
	cd apps/api && uv run ruff check . && uv run ruff format --check . && uv run lint-imports
	pnpm -r lint
typecheck:
	cd apps/api && uv run mypy
	pnpm -r typecheck
test:
	cd apps/api && uv run pytest -m "not integration and not clamd and not temporal"
	pnpm -r test
test-integration:
	cd apps/api && uv run pytest -m integration
test-temporal: ## workflow tests against the local Temporal dev server
	cd apps/api && uv run pytest -m temporal
e2e:           ## browser tests against the real API (needs `make up migrate` and a web build)
	pnpm --filter @mos/web build && pnpm --filter @mos/web e2e
check: lint typecheck test
sast:          ## Semgrep: project rules (with their examples) and security packs
	uvx semgrep@1.189.0 --metrics off --disable-version-check --test tools/semgrep
	uvx semgrep@1.189.0 scan --metrics off --disable-version-check --error --config p/python --config p/typescript --config p/react --config p/dockerfile --config p/terraform --config tools/semgrep/mos.yaml
images:        ## build the API and web container images
	docker build -f apps/api/Dockerfile -t mos-api:dev .
	docker build -f apps/web/Dockerfile -t mos-web:dev .
