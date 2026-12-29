.PHONY: setup dev test e2e lint types bench bench-sgd goals sgd

setup:
	uv sync
	pnpm --dir web install
	pnpm --dir desk install
	cp -n .env.example .env || true
	chmod 600 .env # it gets keys
	uv run pre-commit install

# SGD (CC BY-SA 4.0) stays out of git: fetched once from the pinned commit.
data/sgd/booking.json:
	uv run python -m agent.sgd

sgd: data/sgd/booking.json

dev: data/sgd/booking.json
	uv run honcho start

test:
	INFERENCE_BACKEND=fake uv run pytest -q
	pnpm --dir web test --run
	pnpm --dir desk test --run

# Each starts its own stack with no network; needs ports 8000-8002, 5173 and 5175 free.
e2e:
	pnpm --dir web e2e
	pnpm --dir desk build
	pnpm --dir desk e2e

lint:
	uv run ruff check . && uv run ruff format --check .
	uv run mypy gateway agent deploy/backup.py --exclude tests
	pnpm --dir web exec tsc --noEmit
	pnpm --dir web format:check
	pnpm --dir desk exec tsc --noEmit
	pnpm --dir desk format:check

# The OpenAPI document comes from the app object, so no server has to run.
types:
	uv run python -c "import json; from gateway.api.main import create_app; from gateway.config import Settings; print(json.dumps(create_app(Settings(_env_file=None)).openapi(), indent=2))" > web/openapi.json
	pnpm --dir web types

bench:
	uv run --group baseline python bench/scripts/run_grammar.py
	uv run python bench/scripts/run_cache.py
	uv run python bench/scripts/run_failover.py
	uv run python bench/scripts/plots.py

# BookingDesk: full conversations, SGD values, cache and planner, and JSONSchemaBench coverage.
goals: data/sgd/booking.json
	uv run python bench/scripts/run_goals.py

bench-sgd: data/sgd/booking.json
	uv run python bench/scripts/run_conversations.py
	uv run python bench/scripts/run_sgd_extract.py --seed 8
	uv run python bench/scripts/run_sgd_intent.py
	uv run python bench/scripts/run_sgd_cache.py
	uv run python bench/scripts/run_sgd_planner.py
	uv run python bench/scripts/run_jsonschemabench.py
