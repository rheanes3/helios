.PHONY: dev lint format test run-agent run-ui run-indexer clean reset-dev

PYTHON := python3
VENV := .venv
BIN := $(VENV)/bin

dev:
	$(PYTHON) -m venv $(VENV)
	$(BIN)/python -m pip install --upgrade pip wheel
	$(BIN)/pip install -r requirements.txt -r requirements-dev.txt

lint:
	$(BIN)/ruff check . --fix

format:
	$(BIN)/ruff format .

test:
	$(BIN)/pytest

run-agent:
	$(BIN)/uvicorn app:app --host 127.0.0.1 --port 8712 --reload

run-ui:
	$(PYTHON) main.py
	
run-cli:
	$(PYTHON) heliosctl.py	

run-indexer:
	$(BIN)/uvicorn indexer:app --host 127.0.0.1 --port 8713 --reload

clean:
	rm -rf .pytest_cache .ruff_cache .mypy_cache htmlcov .coverage
	find . -name "__pycache__" -type d -exec rm -rf {} +
	
reset-dev:
	@echo "Resetting development environment..."
	rm -rf .venv
	rm -rf .pytest_cache .ruff_cache .mypy_cache
	find . -name "__pycache__" -type d -exec rm -rf {} +
	python3 -m venv .venv --system-site-packages
	.venv/bin/python -m pip install --upgrade pip wheel
	.venv/bin/pip install -r requirements.txt -r requirements-dev.txt
	@echo "Dev environment rebuilt."	
