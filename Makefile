.PHONY: install run run-lan test lint format typecheck check docker clean

install:  ## Create a dev environment
	pip install -e ".[dev]"
	pre-commit install

run:  ## Start the app with auto-reload on http://localhost:8000
	uvicorn medtrace.main:create_app --factory --reload

run-lan:  ## Serve phones on the same Wi-Fi too (QRs point at this laptop)
	python -m medtrace --lan

test:  ## Run tests with coverage (fails under 85%)
	pytest

lint:  ## Lint without changing files
	ruff check .
	ruff format --check .

format:  ## Auto-fix lint issues and format
	ruff check --fix .
	ruff format .

typecheck:  ## Strict static type check
	mypy

check: lint typecheck test  ## Everything CI runs

docker:  ## Run app + PostgreSQL
	docker compose up --build

clean:
	rm -rf .pytest_cache .mypy_cache .ruff_cache .coverage htmlcov medtrace.db
