# Repository-owned implementation of the make-v2 execution phases.
#
# CI parity:
#   setup     -> the install steps of the phase workflows
#   validate  -> byte-compile and import the package
#   check     -> ruff check, ruff format --check, strict mypy (unmasked and
#                offline: every stub it needs is a pinned dev dependency)
#   test-fast -> the bounded pull-request selection
#   test      -> the full pytest suite
#
# Core runs each phase as its own make process, so every recipe resolves the
# environment it needs rather than relying on state a previous phase exported.

PYTHON ?= python3
VENV := $(CURDIR)/.venv
BIN := $(VENV)/bin
export PATH := $(BIN):$(PATH)

.PHONY: repo-setup repo-validate repo-check repo-test-fast repo-test

repo-setup: ## Create .venv and install the project with dev extras
	@test -x "$(BIN)/python" || $(PYTHON) -m venv "$(VENV)"
	@"$(BIN)/pip" install --quiet --upgrade pip
	@"$(BIN)/pip" install --quiet -e ".[dev]"

repo-validate: ## Byte-compile and import; LSP schemas; capabilities; compatibility smoke; telemetry health
	@python -m compileall -q src
	@python -c "import l9_debt_lsp"
	@python scripts/validate_lsp_schemas.py
	@l9-debt-lsp-contracts capabilities
	@l9-debt-lsp-contracts evaluate-compatibility \
		--defense-pack tests/fixtures/packs/compatible-defense-pack.json \
		--compatibility tests/fixtures/packs/compatible-defense-pack.json \
		--platform linux-x86_64
	@L9_DEBT_LSP_STATE_ROOT="$$(mktemp -d)" l9-debt-lsp-contracts telemetry-health

repo-check: ## Ruff lint, format check, strict mypy
	@ruff check .
	@ruff format --check .
	@mypy src --show-error-codes --pretty

repo-test-fast: ## Bounded pull-request selection
	pytest tests/contracts tests/architecture tests/runtime -q

repo-test: ## Full pytest suite with the 75% coverage floor (Core's nightly full suite; L6)
	pytest -q --cov=l9_debt_lsp --cov-report=term-missing --cov-fail-under=75
