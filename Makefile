PYTHON ?= python

.PHONY: setup lint typecheck test test-docker bench check

setup:
	$(PYTHON) -m pip install -e ".[dev]"

lint:
	$(PYTHON) -m ruff check .
	$(PYTHON) -m ruff format --check .

typecheck:
	$(PYTHON) -m mypy

test:
	$(PYTHON) -m pytest

# Needs a Docker daemon: builds the runner image and runs the sandbox tests.
test-docker:
	docker build -t patchbench-runner:local -f docker/runner.Dockerfile docker
	$(PYTHON) -m pytest -m docker --no-cov

bench:
	$(PYTHON) -m patchbench bench fixtures

check: lint typecheck test
