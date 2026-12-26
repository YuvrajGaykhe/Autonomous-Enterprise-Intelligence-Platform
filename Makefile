# =============================================================================
# AI CEO — Layer 1 Makefile
# All commands are documented in README.md.
# =============================================================================

.PHONY: help install migrate migration-status seed ingest-demo test lint format \
        secret-scan verify-layer1 verify-vs01 verify-vs02 verify-vs03 verify-vs04 \
        docker-up docker-down docker-build clean \
        frontend-install frontend-backend frontend-dev frontend-test frontend-build \
        frontend-e2e demo-reset

# Default target: show available commands.
help:
	@echo ""
	@echo "AI CEO — Layer 1 Commands"
	@echo "========================================"
	@echo "  make install         Install Python dependencies into virtualenv"
	@echo "  make migrate         Run Alembic migrations (upgrade to head)"
	@echo "  make migration-status Show current Alembic revision and history"
	@echo "  make seed            Generate the deterministic demo dataset (data/demo)"
	@echo "  make ingest-demo     Run full ingestion of demo CSV data"
	@echo "  make test            Run the full test suite"
	@echo "  make lint            Run ruff + mypy linting"
	@echo "  make format          Run black + ruff --fix formatting"
	@echo "  make secret-scan     Scan tracked files for committed secrets"
	@echo "  make verify-layer1   Run the complete Layer 1 acceptance scenario"
	@echo "  make verify-vs01     Run the VS-01 acceptance scenario on its own database"
	@echo "  make verify-vs02     Run the VS-02 acceptance scenario on its own database"
	@echo "  make verify-vs03     Run the VS-03 acceptance scenario on its own database"
	@echo "  make verify-vs04     Run the VS-04 acceptance scenario on its own database"
	@echo "  make frontend-install Install the frontend's locked dependencies (Node 24)"
	@echo "  make frontend-backend Serve the working-tree API on 127.0.0.1:8010 over a fresh <db>_frontend"
	@echo "  make frontend-dev    Run the frontend dev server, proxying /api to 127.0.0.1:8010"
	@echo "  make frontend-test   Typecheck, lint and run the frontend's tests with coverage"
	@echo "  make frontend-build  Build the frontend and report bundle sizes against the budget"
	@echo "  make frontend-e2e    Run the frontend's end-to-end tests over a fresh <db>_frontend_e2e"
	@echo "  make demo-reset      Reset the hosted demo database to the clean dataset (asks first)"
	@echo "  make docker-up       Start all services with Docker Compose"
	@echo "  make docker-down     Stop and remove Docker Compose services"
	@echo "  make docker-build    Rebuild Docker images"
	@echo "  make clean           Remove build artifacts and caches"
	@echo ""

# Install dependencies.
install:
	@echo "[install] Creating virtualenv and installing dependencies..."
	python3 -m venv .venv
	.venv/bin/pip install --upgrade pip
	.venv/bin/pip install -e ".[dev]"
	@echo "[install] Done. Activate with: source .venv/bin/activate"

# Run database migrations.
migrate:
	@echo "[migrate] Running Alembic migrations..."
	.venv/bin/alembic upgrade head
	@echo "[migrate] Done."

# Show current migration revision and history.
migration-status:
	@echo "[migration-status] Current revision:"
	@.venv/bin/alembic current
	@echo ""
	@echo "[migration-status] Migration history:"
	@.venv/bin/alembic history --verbose

# Regenerate the deterministic demo CSV dataset (byte-identical on every run).
# It writes files only; load them with make ingest-demo. ARGS="--check" verifies.
seed:
	@echo "[seed] Generating demo dataset..."
	.venv/bin/python scripts/seed_demo.py $(ARGS)

# Run a full csv_demo ingestion (idempotent: repeating it is a NOOP).
# Pass options through ARGS, e.g. make ingest-demo ARGS="--entities customers deals".
ingest-demo:
	@echo "[ingest-demo] Running ingestion..."
	.venv/bin/python scripts/ingest_demo.py $(ARGS)

# Run the full test suite.
test:
	@echo "[test] Running test suite..."
	.venv/bin/pytest

# Run linting.
lint:
	@echo "[lint] Running ruff and mypy..."
	.venv/bin/ruff check app/ tests/
	.venv/bin/mypy app/

# Run formatting.
format:
	@echo "[format] Running black and ruff --fix..."
	.venv/bin/black app/ tests/
	.venv/bin/ruff check --fix app/ tests/

# Scan every tracked file for committed secrets (G2). Declared and documented
# since G2, but never given a recipe, so it silently did nothing.
secret-scan:
	@echo "[secret-scan] Scanning tracked files..."
	.venv/bin/python scripts/secret_scan.py

# Run the full Layer 1 acceptance scenario (spec Section 20) against a running
# stack. Needs make docker-up first. Pass options through ARGS, e.g.
# make verify-layer1 ARGS="--with-tests".
verify-layer1:
	@echo "[verify-layer1] Running Layer 1 acceptance scenario..."
	.venv/bin/python scripts/verify_layer1.py $(ARGS)

# Run the VS-01 acceptance scenario (plan section 0.8). It recreates its own
# <database>_vs01 database and serves the application itself on a loopback
# port; it never uses the development database or stack. Needs a reachable
# PostgreSQL. Pass options through ARGS, e.g. make verify-vs01 ARGS="--with-tests".
verify-vs01:
	@echo "[verify-vs01] Running the VS-01 acceptance scenario..."
	.venv/bin/python scripts/vs01_acceptance.py $(ARGS)

# Run the VS-02 acceptance scenario (VS-02 plan section A27). It recreates its own
# <database>_vs02 database and serves the application itself on a loopback
# port; it never uses the development database or stack. Needs a reachable
# PostgreSQL. Pass options through ARGS, e.g. make verify-vs02 ARGS="--with-tests".
verify-vs02:
	@echo "[verify-vs02] Running the VS-02 acceptance scenario..."
	.venv/bin/python scripts/vs02_acceptance.py $(ARGS)

# Run the VS-03 acceptance scenario (VS-03 plan section 9). It recreates its own
# <database>_vs03 database and serves the application itself on a loopback
# port; it never uses the development database or stack. It also runs verify-vs01
# and verify-vs02, which recreate theirs. Needs a reachable PostgreSQL. Pass
# options through ARGS, e.g. make verify-vs03 ARGS="--with-tests".
verify-vs03:
	@echo "[verify-vs03] Running the VS-03 acceptance scenario..."
	.venv/bin/python scripts/vs03_acceptance.py $(ARGS)

# Run the VS-04 acceptance scenario (VS-04 plan section 9). It recreates its own
# <database>_vs04 database and serves the application itself on a loopback
# port; it never uses the development database or stack. It also runs verify-vs03,
# which runs verify-vs01 and verify-vs02; each recreates its own. Needs a reachable
# PostgreSQL. Pass options through ARGS, e.g. make verify-vs04 ARGS="--with-tests".
verify-vs04:
	@echo "[verify-vs04] Running the VS-04 acceptance scenario..."
	.venv/bin/python scripts/vs04_acceptance.py $(ARGS)

# Install the frontend's dependencies exactly as locked (frontend/package-lock.json).
frontend-install:
	npm --prefix frontend ci

# Recreate <configured database>_frontend from clean (migrate, ingest data/demo, assess at
# 2026-09-18) and serve the working-tree API on 127.0.0.1:8010 until interrupted. It never
# opens the development database or touches Docker, and exits 2 when PostgreSQL is unreachable.
frontend-backend:
	npm --prefix frontend run backend

# Run the frontend dev server; it proxies /api to make frontend-backend's API.
frontend-dev:
	npm --prefix frontend run dev

# Typecheck, lint and run the unit, component, contract, guard and tooling tests with coverage.
frontend-test:
	npm --prefix frontend run check

# Build the frontend for production and report bundle sizes against the budget.
frontend-build:
	npm --prefix frontend run build

# Build the frontend, then run its Playwright tests against the working-tree API over a fresh
# <configured database>_frontend_e2e (never the development database; exit 2 without PostgreSQL).
frontend-e2e:
	npm --prefix frontend run e2e

# Reset the hosted demo database (D-F-8): migrate it down and up from this machine, ingest the
# demo dataset through the hosted API, then assess at 2026-09-18. It asks first and prints no
# credential. DEMO_DATABASE_URL is the demo database's direct connection string, and DEMO_URL
# the hosted site (https://<name>.vercel.app). It ignores DATABASE_URL and the POSTGRES_* settings.
demo-reset:
	@test -n "$$DEMO_DATABASE_URL" || { echo "[demo-reset] Set DEMO_DATABASE_URL to the demo database's direct connection string."; exit 2; }
	@test -n "$$DEMO_URL" || { echo "[demo-reset] Set DEMO_URL to the hosted site, for example https://<name>.vercel.app."; exit 2; }
	@printf '[demo-reset] This erases every row in the demo database behind %s.\nType reset to continue: ' "$$DEMO_URL"; read -r answer; test "$$answer" = reset || { echo "[demo-reset] Not confirmed; nothing changed."; exit 1; }
	@echo "[demo-reset] Migrating the demo database down and up..."
	@DATABASE_URL="$$DEMO_DATABASE_URL" .venv/bin/alembic downgrade base
	@DATABASE_URL="$$DEMO_DATABASE_URL" .venv/bin/alembic upgrade head
	@echo "[demo-reset] Ingesting the demo dataset through the hosted API..."
	@curl -fsS --max-time 300 -X POST "$$DEMO_URL/api/v1/ingestion/runs" -H 'Content-Type: application/json' -d '{"source": "csv_demo"}' -o /dev/null -w '[demo-reset] POST /api/v1/ingestion/runs: HTTP %{http_code}\n'
	@echo "[demo-reset] Assessing at 2026-09-18..."
	@curl -fsS --max-time 300 -X POST "$$DEMO_URL/api/v1/risk/assessments" -H 'Content-Type: application/json' -d '{"as_of": "2026-09-18", "source_system": "csv_demo"}' -o /dev/null -w '[demo-reset] POST /api/v1/risk/assessments: HTTP %{http_code}\n'
	@echo "[demo-reset] Done: the demo database holds the clean dataset, assessed at 2026-09-18."

# Start all Docker Compose services.
docker-up:
	@echo "[docker-up] Starting services..."
	docker compose up --build -d
	@echo "[docker-up] Services started. Run 'docker compose ps' to check status."

# Stop Docker Compose services.
docker-down:
	@echo "[docker-down] Stopping services..."
	docker compose down
	@echo "[docker-down] Services stopped."

# Rebuild Docker images.
docker-build:
	@echo "[docker-build] Rebuilding images..."
	docker compose build
	@echo "[docker-build] Images rebuilt."

# Remove build artifacts.
clean:
	@echo "[clean] Removing build artifacts and caches..."
	find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name ".pytest_cache" -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name ".ruff_cache" -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name ".mypy_cache" -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name "*.egg-info" -exec rm -rf {} + 2>/dev/null || true
	find . -name "*.pyc" -delete 2>/dev/null || true
	@echo "[clean] Done."
