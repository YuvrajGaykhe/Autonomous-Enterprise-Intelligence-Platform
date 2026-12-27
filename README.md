# AI CEO — Layer 1: Connector and Ingestion Subsystem

> **Group 11 | Final Year Project | B.E. Computer Engineering, SPPU**
> Layer 1 of the AI CEO platform — the Connector Layer.

---

## Architecture

Layer 1 is the Connector Layer. It reads enterprise sources **read-only**, captures each raw
payload with its provenance, normalizes and validates it deterministically, upserts canonical
records into PostgreSQL, and serves them over a versioned HTTP API to later AI CEO layers. No
LLM is involved: every transformation is configuration-driven code.

```
       sources (read-only)              Layer 1 pipeline                        consumers
  ┌──────────────────────────┐   ┌──────────────────────────────────┐   ┌────────────────────┐
  │ csv_demo   data/demo/*.csv│──▶│ connector    GET / open() only   │   │                    │
  │ odoo_mock  mock-source    │──▶│      ▼                           │   │  FastAPI /api/v1   │
  │ rest_mock  mock-source    │──▶│ raw capture  source_records      │   │  health · sources  │
  └──────────────────────────┘   │      ▼                           │   │  ingestion · runs  │
                                  │ normalize    D1 mapping+coercion │   │  entities · metrics│
                                  │      ▼       UUID5 id, hash      │   │         ▲          │
                                  │ validate     D2 quality gate     │   └─────────┼──────────┘
                                  │      ▼       accept | quarantine │             │
                                  │ persist      upsert on source    │─────────────┘
                                  │              identity, run stats │   PostgreSQL
                                  └──────────────────────────────────┘   7 canonical + 5 operational
```

Every stage is a separate module, so a source, a mapping or a rule can change without touching
the others:

| Stage | Module | Contract |
|---|---|---|
| Connect | `app/connectors/` | One `SourceConnector` protocol; `capabilities()`, `list_entities()`, `get_entity()`, `health_check()`. No write method exists |
| Capture | `app/persistence/repositories/raw.py` | Append-only `source_records`: the unmodified payload plus run and source identity |
| Normalize | `app/normalization/` | `config/mappings/*.yaml` drive field mapping, type coercion, the UUID5 canonical id and the record hash |
| Validate | `app/validation/` | Pydantic canonical schemas plus `config/validation/quality_gate.yaml`: each record is accepted or quarantined with structured findings |
| Persist | `app/persistence/` | Upsert on `(source_system, source_entity, source_id)`; `ingestion_runs`, `ingestion_errors`, `ingestion_cursors` |
| Orchestrate | `app/ingestion/orchestrator.py` | One transaction per fetched page; run status, counts and checkpoints (see [Ingestion Orchestration](#ingestion-orchestration-e1)) |
| Serve | `app/api/v1/` | Read-only routes plus four writes: `POST /ingestion/runs`, `POST /risk/assessments`, `POST /risk/briefs/{brief_id}/decision` and `POST /situations/decisions` (see [API Usage Examples](#api-usage-examples)) |
| Observe | `app/core/logging.py`, `app/observability/` | Structured events keyed by run id, in-process counters, `GET /metrics/ingestion` |
| Guard | `app/core/security.py` | The read-only same-origin HTTP client and the import-file checks every connector goes through |

**Repository layout**

```
app/           main.py, api/v1, connectors, schemas (source + canonical),
               normalization, validation, ingestion, persistence (models +
               repositories), observability, core (config, logging, security)
config/        connectors/  one YAML per source
               mappings/    per-source field maps + the shared normalization vocabulary
               validation/  quality_gate.yaml
data/          demo/        the committed deterministic dataset
               fixtures/    csv_demo_bad, the deliberately malformed fixture
               raw/, quarantine/  reserved (empty)
docker/        mock_source.py and its Dockerfile — the C3 deterministic source server
migrations/    Alembic environment and the committed revisions
scripts/       seed_demo.py, ingest_demo.py, secret_scan.py, verify_layer1.py
tests/         unit/, contract/, integration/, e2e/ and the shared PostgreSQL harness
```

Three services run the system: `postgres`, `api` and `mock-source`
(see [Running with Docker Compose](#running-with-docker-compose)).

---

## Prerequisites

- **Docker** and **Docker Compose** (v2) installed
- **Python 3.11+** (for local development without Docker)
- **Git**

---

## Environment Setup

1. Copy the environment template:
   ```bash
   cp .env.example .env
   ```
2. Edit `.env` with your values (the defaults work for local Docker development).
3. **Never commit `.env`** — it is gitignored.

---

## Database Migration

Layer 1 uses [Alembic](https://alembic.sqlalchemy.org/) for database schema management.

**Directory structure:**
```
alembic.ini              # Alembic config (DB URL is overridden at runtime)
migrations/
  env.py                 # Migration environment (reads from app.core.config)
  script.py.mako         # Migration script template
  versions/              # Migration files (committed to git)
```

**Run migrations (upgrade to latest):**
```bash
# Locally (with venv active and PostgreSQL running):
alembic upgrade head

# Via Docker:
docker compose exec api alembic upgrade head

# Via Makefile:
make migrate
```

**Check current migration state:**
```bash
alembic current
alembic history --verbose

# Via Makefile:
make migration-status
```

**Downgrade one revision:**
```bash
alembic downgrade -1
```

**Generate a new migration after model changes (B1+):**
```bash
alembic revision --autogenerate -m "describe_the_change"
```

A new migration, a new write route or a new API error code is approved in one place, by adding its
lines to `scripts/product_facts.toml`. The tests refuse one that the file does not list, and a line
that the product does not have.

> **Warning:** Do not run `docker compose down -v` unless you intend to destroy
> the PostgreSQL data volume. Use `docker compose down` (without `-v`) for
> normal stops.

---

## ORM Model Layer

Layer 1 uses SQLAlchemy ORM models organized in `app/persistence/models/`.

### Canonical Entity Tables (7)

| Table | Purpose | `is_active` |
|---|---|---|
| `organizations` | Enterprise boundary / tenant | No |
| `employees` | HR and ownership relationships | Yes |
| `customers` | Customer/account intelligence | Yes |
| `deals` | Sales/revenue intelligence | Yes |
| `projects` | Delivery/resource context | Yes |
| `support_tickets` | Risk/support signals | No |
| `documents` | Future RAG/institutional memory | No |

### Operational Tables (5)

| Table | Purpose |
|---|---|
| `ingestion_runs` | One row per execution; status, timing, counts |
| `ingestion_errors` | Structured rejected-record and connector errors |
| `source_records` | Raw/source payload + provenance + content hash |
| `connector_configs` | Non-secret connector configuration |
| `ingestion_cursors` | `(source_system, source_entity)` cursor state |

### Provenance Fields

Every canonical entity includes: `id` (UUID PK), `source_system`, `source_entity`,
`source_id`, `source_updated_at`, `ingested_at`, `ingestion_run_id`, `record_hash`.

**`record_hash`** covers only canonical business fields (excludes provenance fields
like `ingested_at` and `ingestion_run_id`).

### Source Identity

Unique constraint on `(source_system, source_entity, source_id)` for all canonical
entities. Source foreign keys (e.g. `customer_source_id`, `owner_source_id`) are
preserved alongside canonical FKs for unresolved-reference tracking.

---

## Canonical Schema Layer

Layer 1 uses Pydantic v2 canonical schemas (`app/schemas/canonical/`) as the
source-neutral data contract between normalization, validation, ingestion, and the API.

### Seven Canonical Schemas

| Schema | Purpose | `is_active` |
|---|---|---|
| `OrganizationCanonical` | Enterprise boundary / tenant | No |
| `EmployeeCanonical` | HR and ownership relationships | Yes |
| `CustomerCanonical` | Customer/account intelligence | Yes |
| `DealCanonical` | Sales/revenue intelligence | Yes |
| `ProjectCanonical` | Delivery/resource context | Yes |
| `SupportTicketCanonical` | Risk/support signals | No |
| `DocumentCanonical` | Future RAG/institutional memory | No |

### Key Properties

- **Pydantic v2** with `from_attributes=True` for ORM compatibility
- **Universal provenance**: `id`, `source_system`, `source_entity`, `source_id`,
  `source_updated_at`, `ingested_at`, `ingestion_run_id`, `record_hash`
- **Decimal** for monetary fields (`amount`, `budget`, `probability`)
- **Nullable canonical FKs** for unresolved cross-entity references
- **Source keys preserved** alongside canonical FKs
- **No source-specific fields** (CRM/ERP/Odoo IDs do not appear)

### Validation Boundary

Canonical schemas provide **structural** validation (types, nullability, required fields).
They do NOT perform source-specific normalization or business-rule validation.

---

## Source Schema Layer

Source schemas (`app/schemas/source/`) represent raw payloads from each source system
BEFORE normalization. They preserve source-native field names, types, and values.

```
Source System → Source Schema (B3) → Normalization (D1) → Canonical Schema (B2)
```

### Three Source Systems

| Source | Module | ID Type | Field Naming | Notes |
|---|---|---|---|---|
| CSV | `csv.py` | `str` | `customer_name`, `email_address` | All fields are strings (CSV is untyped) |
| Odoo | `odoo.py` | `int` | `partner_id`, `x_studio_segment` | Odoo-native conventions |
| REST | `rest.py` | `str` | `customerId`, `ownerId` | camelCase JSON conventions |

### Key Properties

- **No normalization**: source values are preserved exactly (no whitespace stripping,
  no status mapping, no currency conversion)
- **No canonical fields**: no `ingestion_run_id`, `ingested_at`, `record_hash`, or
  canonical UUID `id`
- **Unknown fields ignored**: `extra="ignore"` drops unmapped source fields from the
  validated object; raw payloads are preserved in `source_records.raw_payload`
- **Independent from canonical**: source schemas do NOT inherit from `CanonicalBase`

---

## Connector Base Interface

The connector abstraction (`app/connectors/`) defines a source-independent contract
that all Layer 1 connectors must satisfy.

```
CSV Connector ─────┐
Odoo Connector ────┼──> SourceConnector Protocol ──> E1 Ingestion
REST Connector ────┘
```

### SourceConnector Protocol

| Method | Returns | Purpose |
|---|---|---|
| `health_check()` | `ConnectorHealth` | Verify source reachability |
| `list_entities()` | `list[SourceEntity]` | Discover available entity types |
| `fetch_entities(entity_type, cursor, page_size)` | `Page[dict]` | Paginated source record fetch |
| `get_entity(entity_type, source_id)` | `dict` | Single record by source-native ID |
| `capabilities()` | `ConnectorCapabilities` | Declare supported features |

### Key Properties

- **Read-only**: no create/update/delete methods exist in the contract
- **Source-native payloads**: connectors return raw dicts, no normalization
- **Cursor pagination**: `Page[T]` with `next_cursor` and `has_more`
- **No database dependency**: no SQLAlchemy, no ORM, no PostgreSQL
- **No HTTP implementation**: C1 defines the contract; C2-C5 implement it

### Exception Hierarchy

`ConnectorError` → `ConfigurationError` | `AuthenticationError` |
`UnavailableError` | `RequestError` | `EntityError`

---

## CSV Connector

The CSV connector (`app/connectors/csv.py`) is the first concrete implementation of
the `SourceConnector` protocol.

```
CSV files → CsvConnector → Page[dict] → B3 Source Schemas → D1 Normalization
```

### Configuration

Entity-to-file mappings are declared in `config/connectors/csv_demo.yaml`:

```yaml
entities:
  customers:
    file: customers.csv
    id_column: customer_id
```

Mappings can be changed without modifying connector code.

### Supported Entities

All 7 canonical-domain entities: organizations, employees, customers, deals,
projects, support_tickets, documents.

### Key Properties

- **Source-native values**: all CSV values remain strings, no type conversion
- **Whitespace preserved**: `"  Acme Corp  "` stays `"  Acme Corp  "`
- **Stable source IDs**: from configured ID columns (e.g. `customer_id`)
- **Read-only**: no write operations
- **Cursor pagination**: offset-based `Page[dict]` with `next_cursor`/`has_more`
- **Unknown columns accepted**: extra CSV columns appear in the raw dict
- **No database dependency**: purely file-based
- **No normalization**: D1 handles field mapping and type conversion

### Current Limitations

- No Excel (`.xlsx`) support yet (will be added if needed)
- No incremental sync (CSV files are static snapshots)
- Re-reads entire file per `fetch_entities` call (acceptable for demo-scale data)

---

## Odoo Mock Connector

`OdooMockConnector` (`app/connectors/odoo.py`) implements the `SourceConnector`
protocol for the C3 mock-source Odoo namespace.

### Configuration

```yaml
# config/connectors/odoo.yaml
source_name: odoo_mock
source_type: mock
base_url: http://mock-source:8080
timeout: 10
```

### Supported Entities

All 7 entities: organizations, employees, customers, deals, projects,
support_tickets, documents.

### Key Properties

- **HTTP GET only**: communicates with `GET /odoo/{entity}` endpoints
- **Source-native payloads**: returns Odoo-style fields (`partner_id`,
  `x_studio_segment`, `expected_revenue`, int IDs)
- **B3 schema validation**: validates responses against Odoo source schemas
- **Cursor pagination**: offset-based via `?limit=N&offset=M`
- **Retry on transient failures**: connection errors and timeouts only
- **No normalization**: no canonical field mapping, no UUID generation
- **No persistence**: no database access
- **Docker networking**: uses `http://mock-source:8080` from API container

---

## Generic REST Connector

`RestConnector` (`app/connectors/rest.py`) implements the `SourceConnector`
protocol for configurable REST API sources via the C3 mock-source REST namespace.

### Configuration

```yaml
# config/connectors/rest.yaml
source_name: rest_mock
source_type: rest
base_url: http://mock-source:8080
timeout: 10
health_endpoint: /health

auth:
  mechanism: none  # none | api_key | bearer

entities:
  customers:
    path: /rest/customers
    description: REST customer records
  # ... all 7 entities
```

Endpoints are fully configuration-driven. No Python code changes needed to
point at a different REST API.

### Authentication

Supports `none`, `api_key`, and `bearer` mechanisms. Credentials are resolved
from environment variables at runtime, never stored in config files.

### Key Properties

- **Configuration-driven**: endpoints, auth, and health path from YAML
- **HTTP GET only**: communicates with configured REST paths
- **Source-native payloads**: returns camelCase fields (`ownerId`, `customerId`,
  `createdAt`, string IDs)
- **B3 schema validation**: validates against REST source schemas
- **Cursor pagination**: offset-based via `?limit=N&offset=M`
- **Retry on transient failures**: connection errors and timeouts only
- **No normalization**: no canonical field mapping, no UUID generation
- **No persistence**: no database access

---

## Mock Source Server

The mock-source service (`docker/mock_source.py`) reads from the shared CSV demo
dataset and serves Odoo-style and REST-style source payloads for C4/C5 connectors.

```
data/demo/*.csv (shared source of truth)
      │
      ├──────────► C2 CsvConnector (raw CSV strings)
      │
      └──────────► C3 MockSource (transforms to Odoo/REST JSON)
                        │
             ┌──────────┴──────────┐
             ▼                     ▼
        /odoo/{entity}        /rest/{entity}
        (int IDs,              (str IDs,
         Odoo fields)           camelCase)
```

### Key Properties

- **CSV-based**: reads from configured `MOCK_SOURCE_DATA_DIR` (default: `data/demo/`)
- **GET-only**: POST/PUT/PATCH/DELETE return 405
- **Deterministic**: same CSV data always produces same JSON
- **Source-native payloads**: Odoo uses `partner_id`, `x_studio_segment`, int IDs;
  REST uses `customerId`, `ownerId`, string IDs
- **Pagination**: `?limit=N&offset=M` with `pagination.has_more` and `next_offset`
- **No database**: CSV files loaded into memory at startup
- **7 entities**: organizations, employees, customers, deals, projects,
  support_tickets, documents per source type (14 endpoints total)

### Relationship to Demo Data

Both C2 and C3 consume the same `data/demo/` CSV files. The mock-source transforms
CSV rows into source-specific representations (Odoo-style and REST-style JSON).
When E2 generates the full demo dataset, both connectors automatically pick it up.

---

## Normalization Engine (D1)

`app/normalization/` converts source-native connector payloads into validated
canonical Pydantic entities. It is pure: no database, HTTP, or connector access.

```
Connector Page[dict] → normalize() / normalize_batch() → canonical entity → D2 / E1
```

### Configuration (`config/mappings/`)

| File | Contents |
|---|---|
| `normalization.yaml` | Source-system vocabulary (`csv_demo`, `odoo_mock`, `rest_mock`), null and boolean tokens, ISO 4217 codes, canonical field kinds, enum values, decimal precision/scale |
| `<source>.yaml` | Identifier type, date/datetime formats, naive-datetime policy, decimal separators, `columns` (source field → canonical field) and explicit `derived` rules |

The loader validates the configuration against the canonical schemas and rejects
unmapped fields, duplicate targets, unknown enum values, and other inconsistencies.

### Key Rules

- **Identity**: `canonical_id` is UUID5 of `source_system:source_entity:source_id`; Odoo IDs must be positive integers.
- **Datetimes**: always timezone-aware UTC; naive values follow the source policy (CSV and Odoo: UTC, REST: rejected).
- **Decimals**: quantized to the canonical scale; values exceeding precision, scale, or range are rejected, never rounded.
- **Enums and currency**: configured canonical values; unknown labels are rejected; currencies are uppercase ISO 4217 codes.
- **`record_hash`**: SHA-256 of canonical business fields only, excluding provenance and the E1-resolved `customer_id` / `organization_id`.
- **`source_updated_at`**: extracted per record where the source provides it.
- **Errors**: every failure is a `NormalizationError` subclass with a stable `ErrorCode` and `source_system`, `entity_type`, `source_id`, `field_name`; `normalize_batch` never aborts on a malformed record.

---

## Validation and Quarantine (D2)

`app/validation/` is the quality gate that runs immediately after D1.

| Stage | Responsibility | Output |
|---|---|---|
| D1 normalization | Source-specific data → canonical form | Canonical records or `NormalizationError` |
| D2 validation | Canonical contract check → partition | Valid records **or** quarantine records, plus warnings |

```
source records → D1 normalize → D2 quality gate ─┬─→ valid canonical records → E1
                                                  └─→ quarantine records      → E1 persists
```

Entry points: `validate_source_batch` (D1 + D2 for source-native records) and
`validate_canonical_batch` (D2 for canonical records). Both return a
`QualityGateResult` in input order. Valid records are the unmodified D1 objects.

### Failure Model

| Category | Examples | Behaviour |
|---|---|---|
| **DATA failure** | Missing required field, unknown enum, invalid identifier or relationship key, invalid date/datetime/decimal/currency, wrong canonical type, non-mapping record | `QuarantineRecord`; the rest of the batch continues |
| **SYSTEM failure** | Unsupported source/entity, unexpected D1 error, configuration error, broken pipeline invariant (provenance mismatch, `record_hash`/`id` mismatch, E1 FK already set), programming bug | Exception (`QualityGateSystemError`, `CanonicalInvariantError`, or the original error); nothing is quarantined |
| **WARNING** | Duplicate source identity, missing recommended field (email) | Record stays valid; finding reported |

D2 never catches exceptions broadly: D1 error codes are classified explicitly,
and unclassified codes fail closed as system failures.

### Quarantine Record

Each `QuarantineRecord` carries `ingestion_run_id`, `source_system`, `entity_type`,
`record_index`, `stage` (`normalization` or `validation`), `source_id`, `canonical_id`,
ordered `findings` (stable `code`, `field_name`, message, safe `raw_value`), and a
safe copy of the raw record. Values under credential-like keys and bearer or
query-string credentials are redacted; long strings are truncated. Persisting
quarantine records (`ingestion_errors`, `data/quarantine/`) belongs to E1.

Policy (redaction, limits, warning rules) lives in `config/validation/quality_gate.yaml`.

---

## Demo Dataset

`scripts/seed_demo.py` generates the synthetic enterprise behind every connector. It is
deterministic: values derive from a fixed seed and the snapshot date 2026-09-01, never from
the clock, so each run writes byte-identical files and the committed CSVs are its output.

```bash
make seed                  # regenerate data/demo and the bad fixture
make seed ARGS="--check"   # exit 1 if a committed file differs; writes nothing
```

Options (pass through `ARGS="..."` with make):

| Option | Purpose |
|---|---|
| `--check` | Report stale files and exit `1` instead of writing |
| `--demo-dir DIR` | Where the demo dataset is written (default `data/demo`) |
| `--bad-fixture-dir DIR` | Where the malformed fixture is written (default `data/fixtures/csv_demo_bad`) |

Exit status: `0` files written or already up to date, `1` `--check` found stale files.

The script only writes files. Load them with `make ingest-demo`: ingestion is the only path
into PostgreSQL.

### data/demo

| Entity | Records | Contents |
|---|---|---|
| organizations | 1 | Acme Corp, the single internal company |
| employees | 24 | CEO-rooted reporting tree across seven departments; one inactive former account executive |
| customers | 50 | Enterprise / Mid-Market / SMB segments; 4 inactive; owned by active account executives |
| deals | 44 | qualification, negotiation and won; INR, USD and EUR; owned by the customer's account owner |
| projects | 22 | delivery for every won deal (in progress or planning) plus planned work for open negotiations |
| support_tickets | 80 | numbered in creation order; recent tickets are open, resolved tickets carry a resolved date |
| documents | 12 | policies, reports, contracts, a proposal, meeting notes and a runbook with full body text |

- Every reference (customer, owner, assignee, manager) resolves inside the dataset; deals,
  projects and tickets belong to active customers.
- Values use only the canonical vocabulary in `config/mappings/normalization.yaml`, so the
  dataset normalizes and validates with no quarantine and no warnings as `csv_demo`,
  `odoo_mock` and `rest_mock` payloads.
- **Churn-risk scenario** (spec Section 12): `CUST-007` raised five tickets within nine days
  (four open, four high priority) while deal `DEAL-001` is in negotiation. `CUST-004`,
  `CUST-015` and `CUST-028` have four tickets each spread over several months. Layer 1 stores
  these facts; it does not score churn.
- Figures quoted in the reports and meeting notes are checked against the records by tests.

The API and mock-source images both copy `data/demo` at build time: rebuild them
(`docker compose build`) after regenerating. The bad fixture is not copied into either image.

### Bad fixture: data/fixtures/csv_demo_bad

A separate `csv_demo` directory with the spec Section 12 quality issues beside valid records.
Its identifiers use the 9xx range, so ingesting it after the demo never modifies demo records.
Entities without issues are header-only files because the CSV health check requires every
configured file.

```bash
make ingest-demo ARGS="--data-directory data/fixtures/csv_demo_bad"
```

| Record | Issue | Outcome |
|---|---|---|
| CUST-901 | valid | inserted |
| CUST-902 | missing email | inserted; `MISSING_RECOMMENDED_FIELD` warning |
| CUST-903 | unknown status `suspended` | quarantined; `UNKNOWN_ENUM_VALUE` error |
| CUST-901 (repeat) | exact duplicate row | stored once; `DUPLICATE_SOURCE_RECORD` warning |
| DEAL-901 | valid | inserted and linked to CUST-901 |
| DEAL-902 | unknown customer `CUST-999` | inserted with `customer_id` NULL; `UNRESOLVED_REFERENCE` warning |
| DEAL-903 | malformed amount `12,50,000.00` | quarantined; `INVALID_DECIMAL` error |
| DEAL-904 | date `31/12/2026` (DD/MM/YYYY) | quarantined; `INVALID_DATE` error |

The run finishes `PARTIAL_SUCCESS` (8 fetched, 4 inserted, 1 unchanged, 3 rejected, 3 warnings);
repeating it inserts and updates nothing.

### Dataset limitations

- `employees.csv` carries `organization_id` (served as `organizationId` / `company_id` by the
  mock source), but the canonical Employee contract has no organization source key, so
  `employees.organization_id` stays NULL after ingestion (the open B1/B2 gap noted under E1).
- The canonical vocabulary is deliberately narrow (deal stages qualification, negotiation and
  won; project statuses planning and in_progress; ticket priorities medium and high; ticket
  statuses open and resolved). Richer states require a D1 configuration change.

---

## Running with Docker Compose

Start all three services (postgres, api, mock-source):

```bash
make docker-up
# or directly:
docker compose up --build -d
```

Apply migrations once the stack is healthy (the schema is never created at startup):

```bash
docker compose exec api alembic upgrade head
```

The API image contains the application, `config/` and the committed `data/demo` dataset, so every
source works inside the stack: `csv_demo` reads the files baked into the image, while `odoo_mock`
and `rest_mock` call the mock-source service. Tests, scripts, test fixtures and local caches are
not copied into the image, and nothing is mounted from the host except the PostgreSQL volume. To
load the bad fixture into the containerised database, run
`make ingest-demo ARGS="--data-directory data/fixtures/csv_demo_bad"` on the host (the default
`DATABASE_URL` points at the published PostgreSQL port).

Check service status:

```bash
docker compose ps
```

Verify the API is healthy:

```bash
curl http://localhost:8000/api/v1/health
```

Verify mock-source is healthy:

```bash
curl http://localhost:8080/health
```

Stop all services:

```bash
make docker-down
# or:
docker compose down
```

Remove all data (including PostgreSQL volume):

```bash
docker compose down -v
```

### Services and Ports

| Service | Internal Port | Host Port | Purpose |
|---|---|---|---|
| postgres | 5432 | 5432 | PostgreSQL canonical data store |
| api | 8000 | 8000 | FastAPI application |
| mock-source | 8080 | 8080 | Mock source data server |

### Startup Order

1. **postgres** starts and becomes healthy (`pg_isready`)
2. **mock-source** starts
3. **api** starts after both are available

---

## Running Locally (without Docker)

Everything except PostgreSQL runs directly from a virtualenv. Every `make` target that runs
Python runs it as `.venv/bin/...`, so `make install` comes first.

```bash
make install                         # python3 -m venv .venv + pip install -e ".[dev]"
docker compose up -d postgres        # or point .env at any reachable PostgreSQL 16
cp .env.example .env                 # defaults already match the compose postgres
make migrate                         # empty database -> current schema
make ingest-demo                     # load data/demo through the csv_demo connector
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
```

The API is then on `http://localhost:8000` with its docs at `/docs`. The demo dataset is
committed, so `make seed` is only needed after changing the generator.

The `odoo_mock` and `rest_mock` sources read the C3 mock source, whose committed `base_url` is
`http://mock-source:8080` — a name that only resolves inside the compose network. From the host,
start the container and override the URL:

```bash
docker compose up -d mock-source
make ingest-demo ARGS="--source rest_mock --base-url http://localhost:8080"
```

The API never accepts a base URL or a data directory from a request, so an API process outside
Docker needs the committed configuration to be reachable as written.

---

## Ingestion Orchestration (E1)

`app/ingestion/` runs connector → D1 → D2 → PostgreSQL; `app/persistence/repositories/`
is its data-access layer (repositories never commit or log).

```
create run → health check → for each entity in dependency order, for each page:
    fetch → D1 + D2 quality gate → one transaction:
        source_records → FK resolution → upsert → ingestion_errors → run counts → checkpoint
→ finalize run status
```

| Concern | Behaviour |
|---|---|
| Identity | Upsert on `(source_system, source_entity, source_id)`; the canonical `id` is D1's UUID5 and never changes |
| Reconciliation | Each record is `inserted`, `updated` or `unchanged`; unchanged means the same `record_hash`, `source_updated_at` and resolved FKs. Duplicates in a batch: the last occurrence wins. No deletes, no cross-source merging |
| Foreign keys | `customer_id` is resolved from `customer_source_id` against customers of the same source; unresolved → NULL + `UNRESOLVED_REFERENCE` warning. `employees.organization_id` stays NULL: the canonical contract carries no organization source key (open B1/B2 gap) |
| Transactions | One transaction per fetched page, advisory-locked per source entity; a failed batch rolls back completely |
| Quarantine | One `ingestion_errors` ERROR row per rejected record, with D2's redacted payload in `detail`; D2 warnings become WARNING rows |
| Raw capture | Append-only `source_records` rows per run for every record with a known source identity (unmodified payload; never logged) |
| Status | `FAILED` (health check failed, or failures with nothing committed) · `PARTIAL_SUCCESS` (entity or batch failure, or rejected records) · `NOOP` (nothing inserted or updated) · `SUCCESS` |
| Failures | Connector authentication/configuration errors stop the run; other connector errors fail one entity; `IntegrityError`/`DataError` fail one batch (`BATCH_FAILED`, SQLSTATE only); anything else marks the run `FAILED` and propagates |
| Checkpoint | `ingestion_cursors` advances only when an entity's final page commits. Only `full` mode exists: no connector supports incremental sync |
| Counts | `fetched = inserted + updated + unchanged + rejected + failed`; records of a failed batch are included in `records_fetched` and described by its `BATCH_FAILED` row |

Logs and summaries carry identifiers, counts and exception class names only.

---

## Observability (G1)

### Structured logs

The API (at startup) and `make ingest-demo` configure the `app` logger from two settings. Logs go
to stderr, so the ingest command's JSON summary on stdout stays machine-readable.

| Setting | Values | Default |
|---|---|---|
| `APP_LOG_LEVEL` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` (case-insensitive) | `INFO` |
| `LOG_FORMAT` | `json` (one JSON object per line) or `text` | `json` |

Invalid values stop API startup and make `ingest-demo` exit with status `2`.

```text
# LOG_FORMAT=json
{"timestamp":"2026-09-15T09:30:01.412Z","level":"INFO","logger":"app.ingestion.orchestrator","event":"run_finished","run_id":"5f0c...","status":"SUCCESS","fetched":94,"inserted":94,"updated":0,"unchanged":0,"rejected":0,"failed":0,"warnings":0,"duration_seconds":0.4123}
# LOG_FORMAT=text
2026-09-15T09:30:01.412Z INFO app.ingestion.orchestrator run_finished run_id=5f0c... status=SUCCESS ... duration_seconds=0.4123
```

Every JSON line has `timestamp` (UTC, milliseconds), `level`, `logger` and `event`, followed by
the event's fields as typed JSON values. Text lines escape carriage returns and newlines.

| Event | Level | Logger | Fields |
|---|---|---|---|
| `run_started` | INFO | `app.ingestion.orchestrator` | `run_id`, `source_system`, `entities` |
| `connector_health_check_failed` | WARNING | orchestrator | `run_id`, `source_system`, `failure` |
| `batch_fetched` | INFO | orchestrator | `run_id`, `entity`, `page`, `records`, `has_more` |
| `record_normalized` | DEBUG | orchestrator | `run_id`, `entity`, `page`, `record_index`, `source_id` |
| `record_rejected` | WARNING | orchestrator | `run_id`, `entity`, `page`, `record_index`, `source_id`, `stage`, `codes` |
| `batch_committed` | INFO | orchestrator | `run_id`, `entity`, `page`, `fetched`, `inserted`, `updated`, `unchanged`, `rejected`, `warnings` |
| `batch_failed` | WARNING | orchestrator | `run_id`, `entity`, `page`, `records`, `database_error`, `sqlstate` |
| `entity_failed` | WARNING | orchestrator | `run_id`, `entity`, `page`, `failure`, `run_stopped` |
| `run_finished` | INFO | orchestrator | `run_id`, `status`, run counts, `duration_seconds` |
| `run_failed` | ERROR | orchestrator | `run_id`, `failure` |
| `retry_scheduled` | WARNING | `app.connectors.rest`, `app.connectors.odoo` | `source`, `attempt`, `max_attempts`, `delay_seconds`, `reason` |
| `connector_health_check` | INFO | `app.api.v1.sources` | `source`, `status`, `error_type` |
| `ingestion_run_requested` / `ingestion_run_finished` | INFO | `app.api.v1.ingestion` | `request_id`, `source`, `entities` / `request_id`, `run_id`, `status` |
| `readiness_check_failed`, `source_misconfigured`, `request_failed` | WARNING / ERROR | API | dependency or source, exception class; `request_failed` adds `request_id`, `method`, `path` |

- `record_normalized` is per accepted record and only built at `DEBUG`. `record_rejected`'s
  `codes` lists the distinct finding codes in finding order; `stage` is `normalization` or
  `validation`.
- `retry_scheduled` is logged just before each backoff sleep; `reason` is `http_429`, `http_502`,
  `http_503`, `http_504` or the httpx exception class.
- **Never logged**: source values, raw records, rejected values, connector messages, URLs,
  headers, credentials, exception messages or tracebacks (only the exception class).

### In-process counters

`GET /api/v1/metrics/ingestion` also returns `process`: counters for the runs this API process
executed since it started (see [Ingestion metrics](#ingestion-metrics)).

---

## Security (G2)

Layer 1 enforces the spec Section 14 constraints in code, and its tests prove that secrets are
never returned or logged (spec Section 15).

### Source access

Every connector uses the checks in `app/core/security.py`:

| Check | Rule |
|---|---|
| `base_url` (Odoo mock, REST) | `http` or `https`; a host; a port from 1 to 65535 if one is given. No embedded credentials, query string, fragment, whitespace or control characters |
| REST `health_endpoint` and entity `path` | one leading `/`. No `//`, backslash, `..` segment, query or fragment, so a path can never name another host |
| `timeout` | finite seconds, greater than 0 and at most 300; booleans are rejected |
| HTTP client | GET only, only to `base_url`'s scheme, host and port, and redirects are never followed. Any other request is refused before it is sent |
| CSV entity `file` | a plain file name ending in `.csv` (any case), with no directory components or control characters |
| CSV reads | the file must resolve inside the data directory (symlinks included), be a regular file, and be no larger than `max_file_bytes`. The limit defaults to 52,428,800 bytes (50 MiB) and can be set in the connector YAML |

Invalid configuration raises `ConnectorConfigurationError`, with messages such as
`Invalid base_url: <rule>`, `Invalid timeout: <rule>`, `Entity '<type>' has an invalid path: <rule>`,
`Entity '<type>' has an invalid file: <rule>` and `Invalid max_file_bytes: <rule>`. Messages name
the broken rule, never the value, because a URL can embed credentials. `ingest_demo --base-url` is
validated the same way. A refused CSV read raises `ConnectorRequestError`
(`Source file for entity '<type>' was refused: <rule>`), and E1 records it as a connector failure.

### Secrets

- Credentials come only from environment variables: `.env` is gitignored, and `.env.example`
  holds placeholders only. REST authentication names the variable in `auth.env_var`, never its
  value.
- `Settings` hides `postgres_password` and `database_url` from `repr()`. No engine echoes SQL, and
  the API engine and `app.core.database.get_engine` also hide bound parameters from database errors.
- These are never returned by the API, logged, or printed by `ingest-demo`: credentials, connector
  exception messages, upstream response bodies, URLs, raw records, raw values and exception text.
  API errors use fixed messages, and logs carry only exception class names.

### Secret scan

```bash
make secret-scan
```

This runs `scripts/secret_scan.py` over every git-tracked text file. Each finding is printed as
`path:line: rule [fingerprint]`. The fingerprint is the first 12 hex characters of the value's
SHA-256; the value itself is never printed. Exit status is `0` when the scan is clean, `1` when it
has findings, and `2` when it could not run.

| Rules | What they find |
|---|---|
| Provider | private keys, AWS access key IDs, GitHub, Slack, `sk-` style and Google API keys, JWTs |
| Generic | credentials in URLs; bearer tokens; quoted assignments to password, secret, token or key names; unquoted assignments in `.env*`, `.ini`, `.cfg`, `.conf`, `.properties`, `.sh` and YAML files |
| Hygiene | no tracked `.env` file (only `.env.example`); `.gitignore` ignores `.env`; every secret-named `.env.example` value is a placeholder |

Generic rules skip visible placeholders and templates (such as `changeme`, `synthetic`, `example`,
`${...}` and `{...}`) and values shorter than 8 characters. Six synthetic D2/C5 test fixtures are
pinned in `ALLOWED_FINDINGS` by path, rule and fingerprint, each with a reason.

### Security tests

| Test file | Covers |
|---|---|
| `tests/unit/test_g2_outbound_safety.py` | URL, path and timeout rules; the GET-only, same-origin client; connector configuration; `--base-url` |
| `tests/unit/test_g2_import_safety.py` | CSV file names, directory containment, symlinks and size limits |
| `tests/unit/test_g2_secret_hygiene.py` | scanner rules and command; the clean repository; `Settings` repr; engine flags |
| `tests/unit/test_g2_security_boundary.py` | static checks: no eval, exec, pickle or unsafe YAML loading; HTTP clients built only in `app.core.security`; connectors only GET; logging only through `log_event`, with no credential-named fields or exception text; no textual SQL; no credential-shaped API fields |
| `tests/integration/test_g2_secret_canary.py` | canary secrets injected through the environment, upstream responses, CSV payloads, request bodies, an unreachable `DATABASE_URL` and exceptions never appear in any API response, the OpenAPI document, JSON or text logs, or `ingest-demo` output |

### Security limitations

- **No authentication**: see [API limitations](#api-limitations).
- **No host allowlist**: URL validation is structural, so any well-formed host in committed
  configuration or `--base-url` is accepted.
- **CSV files are checked when read**: health checks and entity discovery only check that the
  configured files exist.
- **The secret scan is heuristic**: it covers tracked text files only, not git history or binary
  documents (PDF, PPTX). Generic rules miss values shorter than 8 characters or marked as
  placeholders. They also report a long non-placeholder value assigned to a secret-named variable
  even when it is not a secret; rename such variables rather than widening the markers.
- **Canonical business data is returned as ingested**: if a source stores a credential inside a
  business field (for example document `body_text`), the entity API returns it.
- **`ingest-demo` system failures** still end with a Python traceback. The canary test verifies
  that the database error text does not contain the password.

---

## Ingestion Commands

```bash
make ingest-demo
```

Equivalent to `python scripts/ingest_demo.py`, which prints the run summary as JSON.
Running it again is a `NOOP`. Options (pass through `ARGS="..."` with make):

| Option | Purpose |
|---|---|
| `--source {csv_demo,odoo_mock,rest_mock}` | Connector from `config/connectors/` (default `csv_demo`) |
| `--entities customers deals ...` | Limit the run; parents are still processed first |
| `--page-size N` | Records per batch transaction (default 100) |
| `--base-url URL` | HTTP sources only, e.g. `http://localhost:8080` outside Docker |
| `--data-directory DIR` | `csv_demo` only |

Exit status: `0` SUCCESS / PARTIAL_SUCCESS / NOOP, `1` FAILED, `2` invalid request, connector
configuration or logging settings (no run created). The database comes from `DATABASE_URL`. Log
events go to stderr in the `LOG_FORMAT` format at `APP_LOG_LEVEL`.

---

## API Usage Examples

The API is versioned under `/api/v1` (synchronous FastAPI routes). Interactive documentation is
served at `/docs` and the schema at `/openapi.json`. The examples assume the API on
`localhost:8000`.

| Method | Path | Purpose | Success |
|---|---|---|---|
| GET | `/api/v1/health` | Liveness and readiness (PostgreSQL reachable) | `200` healthy · `503` unhealthy |
| GET | `/api/v1/sources` | Configured sources and their capabilities | `200` |
| GET | `/api/v1/sources/{source}/health` | Run one connector health check | `200` |
| POST | `/api/v1/ingestion/runs` | Run one ingestion to completion | `201` + `Location` |
| GET | `/api/v1/ingestion/runs` | List runs (`source_system`, `status`, `limit`, `offset`) | `200` |
| GET | `/api/v1/ingestion/runs/{run_id}` | Run detail and counts | `200` |
| GET | `/api/v1/ingestion/runs/{run_id}/errors` | Structured errors (`severity`, `limit`, `offset`) | `200` |
| GET | `/api/v1/entities/{entity_type}` | Canonical records (`source_system`, `limit`, `offset`) | `200` |
| GET | `/api/v1/entities/{entity_type}/{id}` | One canonical record by canonical id | `200` |
| GET | `/api/v1/metrics/ingestion` | Operational ingestion metrics, in total and per source | `200` |
| POST | `/api/v1/risk/assessments` | Run a risk assessment (`as_of`, `source_system`, `customer_source_id`) | `201` if any result was created · `200` if none was |
| GET | `/api/v1/risk/assessments` | List risk assessments (`as_of`, `band`, `executive_worthy`, `limit`, `offset`) | `200` |
| GET | `/api/v1/risk/assessments/{assessment_id}` | One assessment, its positions and every one of its briefs | `200` |
| GET | `/api/v1/risk/briefs/{brief_id}` | One stored brief: its payload, narrative, citations and decision status | `200` |
| POST | `/api/v1/risk/briefs/{brief_id}/decision` | Record an `APPROVED` or `REJECTED` decision on a brief | `201` |
| GET | `/api/v1/risk/briefs/{brief_id}/decisions` | A brief's decision history, from its first decision to its head | `200` |
| GET | `/api/v1/pipeline/view` | The open pipeline of one source system at one date (`as_of`, `source_system`) | `200` |
| GET | `/api/v1/accounts/{customer_id}` | One customer's account at one date, by its source id (`as_of`, `source_system`) | `200` |
| GET | `/api/v1/situations` | Every open deal on which two or more of Support, Sales and Finance want different things at one date, how it is settled or why it is not, and the decisions on it (`as_of`, `source_system`) | `200` |
| POST | `/api/v1/situations/decisions` | Record an `APPROVED` or `REJECTED` decision on a situation | `201` |

`entity_type` is one of `organizations`, `employees`, `customers`, `deals`, `projects`,
`support_tickets` or `documents`.

### Health and sources

```bash
curl http://localhost:8000/api/v1/health
# {"status": "healthy", "service": "ai-ceo-layer1", "version": "0.1.0", "checks": {"database": "ok"}}

curl http://localhost:8000/api/v1/sources
# {"sources": [{"source": "csv_demo", "source_type": "csv",
#   "capabilities": {"supported_entity_types": ["customers", ...], "supports_incremental": false,
#                    "supports_health_check": true, "read_only": true}}, ...]}

curl http://localhost:8000/api/v1/sources/odoo_mock/health
# {"source": "odoo_mock", "status": "healthy", "latency_ms": 3.1, "error_type": null,
#  "checked_at": "2026-09-14T12:00:00Z"}
```

Application health and connector health are separate: `/health` returns `503` only when
PostgreSQL is unreachable. A connector check always returns `200` with `status` `healthy`,
`unhealthy` or `unsupported`; `error_type` is the connector exception class when the check
raised. Connector messages, URLs and data paths are never returned.

### Starting a run

```bash
curl -i -X POST http://localhost:8000/api/v1/ingestion/runs \
  -H 'Content-Type: application/json' \
  -d '{"source": "csv_demo", "entities": ["customers", "deals"], "mode": "full", "dry_run": false}'
# HTTP/1.1 201 Created
# location: /api/v1/ingestion/runs/5f0c...
# x-request-id: 2b7e...
# {"run_id": "5f0c...", "source_system": "csv_demo", "status": "SUCCESS",
#  "records_fetched": 94, "records_raw_persisted": 94, "records_inserted": 94, ...,
#  "batches_committed": 2, "entities": [{"entity_type": "customers", "status": "completed", ...}]}
```

| Field | Rule |
|---|---|
| `source` | Required; one of the configured sources |
| `entities` | Optional; omitted means every entity the source provides; parents always run first |
| `mode` | `full` only |
| `dry_run` | Optional, default `false`; `true` is rejected with `422 UNSUPPORTED_OPTION` |
| `page_size` | Optional integer 1–10000 (default 100): records per batch transaction |

The run executes before the response is sent, and the response is the completed run whatever
its status: a run whose source health check fails is `201` with status `FAILED`. Repeating a
request is idempotent (`NOOP`). Unknown fields are rejected, so connection details such as base
URLs or data directories cannot be supplied through the API.

### Runs and errors

```bash
curl 'http://localhost:8000/api/v1/ingestion/runs?status=PARTIAL_SUCCESS&limit=10'
curl http://localhost:8000/api/v1/ingestion/runs/5f0c...
curl 'http://localhost:8000/api/v1/ingestion/runs/5f0c.../errors?severity=ERROR'
# {"items": [{"id": "...", "severity": "ERROR", "code": "UNKNOWN_ENUM_VALUE",
#   "message": "value is not in the canonical vocabulary for this field",
#   "source_system": "csv_demo", "source_entity": "customers", "source_id": "CUST-903",
#   "created_at": "...", "findings": [{"code": "UNKNOWN_ENUM_VALUE", "field_name": "status",
#   "severity": "ERROR", "message": "value is not in the canonical vocabulary for this field"}]}],
#  "total": 3, "limit": 50, "offset": 0}
```

- **Pagination**: `limit` 1–500 (default 50) and `offset` ≥ 0; every page reports `total`,
  `limit` and `offset`. Runs are ordered newest first (`started_at`, then `id`); errors by
  `created_at`, then `id`. Each request reads one read-only snapshot.
- **Counts**: `records_fetched = records_inserted + records_updated + records_unchanged +
  records_rejected + records_failed`. `records_raw_persisted` counts captured raw records and
  `batches_failed` counts rolled-back batches. `batches_committed` and per-entity results are
  only in the `POST` response.
- **Safe error messages**: stored D1/D2 diagnostics quote the rejected source value
  (e.g. `unknown value 'suspended'`) and keep a redacted copy of the raw record. The API never
  returns them. Errors raised by E1 itself (`UNRESOLVED_REFERENCE`, `CONNECTOR_UNHEALTHY`,
  `CONNECTOR_FAILED`, `BATCH_FAILED`) keep their stored message, which names entities, fields,
  counts and exception classes only. Every D1/D2 code maps to a fixed description, and any
  other code reads `record failed data quality checks`. `raw_record`, `raw_value`, source keys and
  stored D1/D2 messages stay in `ingestion_errors` for debugging.

### Canonical entities

These are the stable Layer 2 handoff contract: records come from the canonical tables, never
from a source system, and consumers do not need to know which connector produced them.

```bash
curl 'http://localhost:8000/api/v1/entities/customers?source_system=csv_demo&limit=2'
# {"items": [{"id": "0b3f...", "source_system": "csv_demo", "source_entity": "customers",
#   "source_id": "CUST-001", "source_updated_at": null, "ingested_at": "...",
#   "ingestion_run_id": "5f0c...", "record_hash": "9a1e...", "name": "Falconridge Foods",
#   "email": "contact@falconridge-foods.example", "segment": "...", "industry": "...",
#   "status": "...", "owner_source_id": "EMP-010", "created_at": "...", "is_active": true}, ...],
#  "total": 50, "limit": 2, "offset": 0}

curl http://localhost:8000/api/v1/entities/deals/0b3f...
# {"id": "...", "source_id": "DEAL-001", "amount": "5361.44", "currency": "USD",
#  "probability": "90.00", "customer_source_id": "CUST-007", "customer_id": "...", ...}
```

- **Records**: every canonical column is returned: the business fields and the provenance fields
  `id`, `source_system`, `source_entity`, `source_id`, `source_updated_at`, `ingested_at`,
  `ingestion_run_id` and `record_hash`. Documents include the full `body_text`. Unresolved
  references keep their source key with a `null` canonical id (e.g. `customer_id`).
- **Identity**: `{id}` is the canonical UUID. An id that belongs to another entity type is
  `404 ENTITY_NOT_FOUND`, and an unknown entity type is `404 NOT_FOUND`.
- **Pagination and order**: `limit` 1–500 (default 50) and `offset` ≥ 0, with `total`, `limit`
  and `offset` on every page. Records are ordered by source identity (`source_system`,
  `source_entity`, `source_id`), which is unique and unchanged by re-ingestion. Each request reads
  one read-only snapshot.
- **Decimals**: `amount`, `probability` and `budget` are JSON strings (e.g. `"5361.44"`), never
  floats.
- **No raw payloads**: rejected records never reach the canonical tables, and raw source payloads
  in `source_records` are not served.

### Ingestion metrics

```bash
curl http://localhost:8000/api/v1/metrics/ingestion
# {"totals": {"runs_total": 6, "runs_by_status": {"RUNNING": 0, "SUCCESS": 3, "PARTIAL_SUCCESS": 0,
#             "FAILED": 0, "NOOP": 3},
#             "records_fetched_total": 1398, "records_raw_persisted_total": 1398, ...,
#             "errors_by_severity": {"ERROR": 0, "WARNING": 0, "INFO": 0},
#             "connector_request_failures_total": 0, "validation_errors_total": 0,
#             "ingestion_duration_seconds_total": ...,
#             "canonical_records": {"organizations": 3, "employees": ..., ...}},
#  "sources": [{"source_system": "csv_demo", "runs_total": 2, ...,
#               "last_run": {"run_id": "...", "status": "NOOP", "started_at": "...",
#                            "finished_at": "..."},
#               "last_successful_run": {...}}, ...],
#  "process": {"started_at": "2026-09-15T09:00:00.184322Z", "runs_total": 2,
#              "runs_by_status": {"RUNNING": 0, "SUCCESS": 1, "PARTIAL_SUCCESS": 0, "FAILED": 0,
#                                 "NOOP": 1},
#              "records_fetched_total": 466, "records_inserted_total": 233, ...,
#              "connector_request_failures_total": 0, "validation_errors_total": 0,
#              "ingestion_duration_seconds": {"count": 2, "sum": 0.8231}}}
```

`totals` and `sources` are derived from the database (`ingestion_runs`, `ingestion_errors`,
`source_records` and the canonical tables) in one read-only snapshot, so they survive restarts and
agree across API processes. `process` is counted in memory by the API process that answers.

| Metric | Definition |
|---|---|
| `runs_total`, `runs_by_status` | Runs, and runs per status (all five statuses always listed) |
| `records_fetched_total` … `records_rejected_total`, `warnings_total` | Sums of the run report counts |
| `records_raw_persisted_total` | Raw `source_records` rows captured by the runs |
| `records_failed_total` | `fetched − (inserted + updated + unchanged + rejected)`: records of failed batches |
| `batches_failed_total` | `BATCH_FAILED` errors |
| `errors_by_severity` | `ingestion_errors` rows per severity (`ERROR`, `WARNING`, `INFO`) |
| `connector_request_failures_total` | `CONNECTOR_UNHEALTHY` and `CONNECTOR_FAILED` errors |
| `validation_errors_total` | `ERROR` findings other than `CONNECTOR_*` and `BATCH_FAILED`: the D1/D2 rejections |
| `ingestion_duration_seconds_total` | Sum of `finished_at − started_at` over finished runs |
| `canonical_records` | Canonical records per entity type |
| `last_run`, `last_successful_run` | Per source: the newest run, and the newest `SUCCESS`, `PARTIAL_SUCCESS` or `NOOP` run |

- **Sources**: `totals` covers everything; `sources` lists every configured source (zeros when it
  has no data) and any other source system with runs or canonical records, sorted by name.
- **Attribution**: runs, their errors and their raw records count toward the run's
  `source_system`. A `RUNNING` run contributes the counts it has committed so far but no duration.
- **Never exposed**: error messages, run error summaries, raw records and source values.

`process` holds in-process counters (spec Section 16 names) for runs started through
`POST /api/v1/ingestion/runs` in this API process:

| Counter | Definition |
|---|---|
| `started_at` | When this application process started; every counter begins at zero then |
| `runs_total`, `runs_by_status` | Runs started here; `RUNNING` counts runs still in progress |
| `records_fetched_total` … `records_rejected_total` | Counts of committed batches; records of a failed batch count as fetched |
| `connector_request_failures_total` | Failed connector health checks and failed page fetches |
| `validation_errors_total` | Records rejected by the D1/D2 quality gate |
| `ingestion_duration_seconds` | `count` of finished runs and `sum` of their `finished_at − started_at` |

The counters use the same definitions as the database-derived metrics and are updated when E1
commits, so for a process that performed every ingestion against an empty database they agree
with `totals`. They reset when the process restarts, are not shared between API workers, and do
not include runs of `make ingest-demo` or other processes; the database-derived metrics remain the
durable record.

### Pipeline view

```bash
curl 'http://localhost:8000/api/v1/pipeline/view?as_of=2026-09-18'
# {"view_hash": "614e0ff8...",
#  "view": {"view_version": 1,
#           "scope": {"source_system": "csv_demo", "as_of": "2026-09-18", ...}, ...,
#           "fx": {"base_currency": "INR", "rate_set_version": "1", ...,
#                  "standing": "STATED_ASSUMPTION", ...},
#           "deal_counts": {"total": 44, "open": 30, "open_valued": 30, "open_unvalued": 0,
#                           "closed": 14, ...},
#           "open_pipeline": {"key": "ALL", "deal_count": 30, "deal_ids": ["DEAL-001", ...],
#             "native": [{"currency": "EUR", "unweighted": "96633.33", "weighted": "38653.33"},
#                        {"currency": "INR", "unweighted": "47342500", "weighted": "20707975"},
#                        {"currency": "USD", "unweighted": "193373.46", "weighted": "91796.37"}],
#             "base": {"currency": "INR", "unweighted": "73442577.1", "weighted": "32375999.45"}},
#           "by_currency": [...], "by_stage": [...], "by_owner": [...], ...},
#  "limitation_texts": [...],
#  "citations": [{"kind": "record", "entity": "deals", "id": "DEAL-001", "field": "amount"}, ...]}
```

- **Request**: `as_of` is required, because the view never reads a clock, and is not before 1900.
  `source_system` is optional (default `csv_demo`), and one view covers one source system.
- **What it states**: the open deals as stored now, in total and by currency, stage, owner, expected
  close month, risk band and customer, with their concentration by customer and by owner.
  `weighted` applies the probability the source states for each deal; it is not a prediction.
- **Limitations**: `limitation_texts` words each code in `view.limitations`, such as
  `NO_LOST_STAGE`: the stage vocabulary records no lost deal, so no conversion figure is stated.
- **Rates**: the base figures use the authored rates in `config/intelligence/fx_rates.yaml`, which
  are a stated assumption and not market quotations. `native` figures are kept per currency and are
  never added together.
- **Risk bands**: deals are grouped by the stored assessments of the same scope and date. Without
  one, a customer's deals are under `UNASSESSED`; `POST /api/v1/risk/assessments` creates them.
- **Computed per request**: nothing is stored. `view_hash` is the SHA-256 of the view's canonical
  JSON, so the same records, assessments, rates and date give the same hash. The one above is of
  the demo dataset once 2026-09-18 has been assessed.
- **Decimals**: amounts, rates and shares are JSON strings, never floats.

### Customer account

```bash
curl 'http://localhost:8000/api/v1/accounts/{customer_id}?as_of=2026-09-18'
# With CUST-007 as the customer_id:
# {"account_hash": "9b563cf1...",
#  "view": {"view_version": 1,
#           "scope": {"source_system": "csv_demo", "as_of": "2026-09-18", ...}, ...,
#           "customer": {"id": "CUST-007", "name": "Meridian Textiles", "segment": "SMB", ...},
#           "glance": [{"section": "risk", "state": "ASSESSED", "count": 6}, ...],
#           "risk": {"state": "ASSESSED", "band": "CRITICAL", "executive_worthy": true, ...,
#                    "briefs": [{..., "decision_status": "PENDING"}]},
#           "support": {"state": "RECORDED", "counts": {"total": 5, "open": 4, ...}, ...},
#           "deals": {"state": "RECORDED", ...,
#             "native_totals": [{"currency": "USD", "unweighted": "5361.44", "weighted": "4825.3"}],
#             "base_total": {"currency": "INR", "unweighted": "455722.4", "weighted": "410150.5"}, ...},
#           "projects": {"state": "NONE_RECORDED", "projects": []},
#           "contract": {"state": "RECORDED", "contracts": [{"document_id": "DOC-006", ...,
#             "next_renewal": "2027-03-08", "notice_by": "2026-12-08", "notice_state": "OPEN", ...}]},
#           "people": {...}, "documents": {...}, "timeline": {...}, ...},
#  "references": {"assessment_id": "6040...", "briefs": [{"id": "c677...", ...}]},
#  "limitation_texts": [...],
#  "citations": {"customer": [...], "risk": [], "support": [...], ...}}
```

- **Request**: `customer_id` is the source system's own id, such as `CUST-007`. `as_of` is required
  and not before 1900, and `source_system` is optional (default `csv_demo`). A customer that the source system does not
  hold is `404 CUSTOMER_NOT_FOUND`.
- **What it states**: the customer's risk, support tickets, deals, projects, contract, people,
  documents and timeline. `as_of` decides which tickets and dated events are shown and whether a
  ticket was open; other records are as stored now.
- **Nothing recorded**: a section without records says `NONE_RECORDED`. Without a stored assessment
  of the same scope and date, `risk` says `UNASSESSED`, which does not mean that there is no risk.
- **Missing rate**: the request still succeeds. The deal keeps its own currency, its base amounts and
  `base_total` are null, and a `DEAL_RATE_MISSING` note in `data_quality` names the currency.
- **Contract dates**: `next_renewal` and `notice_by` are worked out from the effective date, term and
  notice period that `quotes` holds in the contract's words. A contract whose terms cannot be read
  says `NOT_READ` and has no dates.
- **References and hash**: `account_hash` is the SHA-256 of the view's canonical JSON. The one above
  is of the demo dataset once 2026-09-18 has been assessed and before its brief is decided; a decision
  changes it. `references` holds the generated ids of the stored assessment and briefs, outside the
  hash.
- **Ids with a slash**: a customer id that contains `/` cannot be addressed, because the path ends
  there. The answer is `404 NOT_FOUND`, also when the slash is sent as `%2F`.

### Situations between functions

```bash
curl 'http://localhost:8000/api/v1/situations?as_of=2026-09-18'
# {"scope": {"source_system": "csv_demo", "as_of": "2026-09-18", ...},
#  "looked_at": {"open_deals": 30, "positions": [{"function": "FINANCE", "open_deals": 1},
#    {"function": "SALES", "open_deals": 8}, {"function": "SUPPORT", "open_deals": 1}]},
#  "situations": [{"payload_hash": "1824f202...",
#    "payload": {..., "object_ref": "DEAL-001", "risk_band": "CRITICAL",
#      "positions": [{"function": "FINANCE", "proposed_action": "RENEW_CONTRACT_BEFORE_DEAL", ...},
#                    {"function": "SALES", "proposed_action": "ACCELERATE_DEAL_CLOSE", ...},
#                    {"function": "SUPPORT",
#                     "proposed_action": "PAUSE_DEAL_PUSH_UNTIL_TICKETS_RESOLVED", ...}],
#      "outcome": {"state": "DECIDED", "rule": "SIT-002",
#                  "recommended_action": "PAUSE_DEAL_PUSH_UNTIL_TICKETS_RESOLVED", ...}},
#    "decision_status": "PENDING", "decisions": [],
#    "churn": {"assessment_id": null, "briefs": []}}],
#  "limitation_texts": [...]}

curl -X POST http://localhost:8000/api/v1/situations/decisions \
  -H 'Content-Type: application/json' \
  -d '{"as_of": "2026-09-18", "object_ref": "DEAL-001", "payload_hash": "{payload_hash}", "actor": "The CEO", "decision": "APPROVED", "note": "Tickets first."}'
# 201 {"id": "e936...", "object_ref": "DEAL-001", "payload_hash": "1824f202...", ...,
#      "approved_action": "PAUSE_DEAL_PUSH_UNTIL_TICKETS_RESOLVED", "supersedes_id": null}
```

- **What it states**: every open deal on which two or more of Support, Sales and Finance want
  different things, with each function's position and citations, and the rule that settles it. When no
  rule does, `state` is `UNDECIDED`, nothing is recommended, and `why` names the condition that does
  not hold, or says that no rule covers these positions. `2026-05-06` has one.
- **An empty list** means that no two of the three disagree about the same deal. `looked_at` says how
  many deals are open, and on how many of them each function has a position.
- **Deciding**: `payload_hash` is the full hash of the situation as it was shown. The server works the
  situation out again, and if anything in it has changed the answer is `409 PAYLOAD_HASH_CONFLICT`
  and nothing is recorded. An approval of a settled situation approves its recommendation. An
  approval of an undecided one names one of the proposed actions in `action`. A rejection names none.
- **Changing a decision**: `supersedes_id` names the latest one. Decisions are never edited or deleted.
- **One date**: a decision belongs to the situation as shown for its `as_of`, and to those records.
- **Hash**: `payload_hash` is the SHA-256 of the payload's canonical JSON. The fingerprint in `scope`
  covers the whole source system, so a change to any of its records changes every situation's hash.
- **Nothing is carried out**: an approval is a record, and the name is as typed, not verified.

### Error responses

Every error has one shape, and the same `request_id` is sent in the `X-Request-ID` header (a
client-supplied `X-Request-ID` of 1–64 characters `[A-Za-z0-9._-]` is reused):

```json
{"error": {"code": "SOURCE_NOT_FOUND", "message": "source is not configured",
           "details": {"available_sources": ["csv_demo", "odoo_mock", "rest_mock"]},
           "request_id": "2b7e..."}}
```

| Code | Status | Meaning |
|---|---|---|
| `INVALID_REQUEST` | 422 | Parameter or body validation failed (`details` lists location, message and type), or a decision on a situation names an action that does not fit it (`details.reason`) |
| `NOT_FOUND` / `METHOD_NOT_ALLOWED` | 404 / 405 | Unknown route or method |
| `HTTP_ERROR` | any other | The fallback code for any other HTTP failure the framework raises |
| `SOURCE_NOT_FOUND` | 404 (path) · 422 (`POST` body) | The source is not configured |
| `SOURCE_MISCONFIGURED` | 500 | The source's connector configuration is invalid |
| `RUN_NOT_FOUND` | 404 | The ingestion run does not exist |
| `UNSUPPORTED_OPTION` | 422 | `dry_run: true` was requested |
| `INVALID_INGESTION_REQUEST` | 422 | E1 rejected the request for this source (e.g. entities it does not provide) |
| `ENTITY_NOT_FOUND` | 404 | No record of that entity type has the id (`details` names the `entity_type`) |
| `ASSESSMENT_NOT_FOUND` | 404 | The risk assessment does not exist |
| `BRIEF_NOT_FOUND` | 404 | The risk brief does not exist |
| `CUSTOMER_NOT_FOUND` | 404 (path) · 422 (`POST` body) | The source system holds no customer with the id in the `/accounts` path, or the customer `POST /risk/assessments` names is not in the assessment scope |
| `SITUATION_NOT_FOUND` | 404 (`POST` body) | No two functions want different things for the deal at that date, so there is nothing to decide |
| `SCOPE_UNRESOLVED` | 422 (`POST` body) | `as_of` is `null` and the scope has no support ticket to resolve it from |
| `PAYLOAD_HASH_CONFLICT` | 409 | `payload_hash` does not match the brief's decision payload (`details.reason` says which check failed), or the situation is no longer the one that was shown |
| `DECISION_CONFLICT` | 409 | The decision does not extend the history of the brief or the situation: `supersedes_id` must name its current head (`details.reason`) |
| `FX_RATE_MISSING` | 409 | The rate set holds no rate for a currency of an open deal (`details` lists every such currency and the `rate_set_version`) |
| `CONFLICT_UNRESOLVED` | 409 | `POST /risk/assessments` met a conflict between Support and Sales that no policy rule applies to. The whole run stops and stores nothing (`details` names the `customer_source_id`, the deal as `object_ref`, the `actions` in conflict and the `rule_id` that does not apply) |
| `INTERNAL_ERROR` | 500 | Unexpected failure; the message is generic and details are never exposed |

Rejected requests (`422`, `SOURCE_MISCONFIGURED`) create no run. A system failure during a run
returns `500 INTERNAL_ERROR` after E1 has marked the run `FAILED`.

### API limitations

- **No authentication or authorization**: Layer 1 is a prototype, and anyone who can reach the
  API can start runs. Deploy it only on a trusted network.
- **Approval is a governance record**: a decision on a brief or a situation records the actor
  exactly as the request asserts it, unauthenticated. The approval boundary is a governance
  record, not a security or authentication control, and anyone who can reach the API can run an
  assessment and record a decision. Authentication is a prerequisite for any future executor.
- **Synchronous runs**: `POST /ingestion/runs` holds the request open for the whole run. There is
  no server-side timeout, and a client disconnect does not cancel the run.
- **No dry run and full mode only**: E1 has neither dry-run semantics nor incremental sync.
- **Counts**: the run report has no `normalized` count, because E1 does not record one.
  Per-entity results are not persisted, so only the `POST` response includes them.
- **Error order within a batch**: errors written in one batch share `created_at` and are ordered
  by `id`, not by record order.
- **Correlation on system failure**: a `500` during a run carries the request ID but not the run
  ID (E1 does not expose it). The run is listed as `FAILED`, and the request ID is logged beside
  the run ID only for runs that finish. A run interrupted by a process crash stays `RUNNING`.
- **Source configuration**: sources come from `config/connectors/*.yaml`, and each connector is
  built once per process, so configuration changes need a restart. The `connector_configs` table
  is not used.
- **Docker images bake in the dataset**: the API and mock-source images copy `data/demo` at build
  time, so regenerated data needs `docker compose build`.
- **Logs and counters are per process**: structured logs go to the process's stderr (no log
  shipping), `process` counters reset on restart and cover one API worker only, and there is no
  Prometheus exposition. `retry_scheduled` carries the source but not the run ID (connectors do
  not know the run); it appears between the run's `batch_fetched` events in the same process.
- **Entity queries**: the only filter is `source_system`; there are no field filters, search or
  alternative sort orders. Pagination is by offset, and each page is its own snapshot, so an
  ingestion that inserts records between two page requests can shift later pages.

---

## Test Commands

Run everything:

```bash
make test
```

`make test` runs `pytest` over `tests/`, which is 12261 tests in four layers
(spec Section 15). The layers differ in what they need, so select them by path:

| Layer | Command | Tests | Needs |
|---|---|---|---|
| Unit | `pytest tests/unit` | 9850 | nothing |
| Connector contract | `pytest tests/contract` | 185 | nothing |
| Database integration | `pytest tests/integration` | 1972 | PostgreSQL |
| End-to-end | `pytest tests/e2e` | 254 | PostgreSQL |

The unit and contract layers run with no database at all: the contract suite
starts the mock-source in-process and reads the committed CSVs directly, so
`pytest tests/unit tests/contract` passes even with `DATABASE_URL` pointing
nowhere. The integration and end-to-end layers need a reachable PostgreSQL
(`make docker-up` is enough); they recreate `<database>_test` once per session,
migrate it from empty with the committed Alembic migrations, and truncate every
table between tests. Never run two such sessions concurrently — they share that
database.

The `contract`, `integration` and `e2e` pytest markers select the same sets as
the corresponding paths. The `unit` marker is applied only to a few modules, so
prefer the path for that layer.

### What each layer covers

| Layer | Coverage |
|---|---|
| Unit | Field mapping, type coercion, identifier generation, record hashing, validation rules, configuration loading, pagination helpers, and the fail-loud guards behind each |
| Connector contract | One suite run against all three real connectors over the same demo dataset: shared interface, agreement between `capabilities()` and `list_entities()`, deterministic pagination, `get_entity` round-trips, a shared failure vocabulary, and read-only behaviour proved by method names, static inspection and the live mock-source's request log |
| Database integration | Migrations (single head, empty database to head, model/schema parity, reversible and repeatable), constraints (source identity uniqueness, provenance NOT NULL, foreign keys and their delete rules), upsert by source identity, and run tracking |
| End-to-end | Demo source to ingestion to PostgreSQL to API query, entirely over HTTP; repeated ingestion without duplicate canonical identities; failure recovery for malformed rows, connector and network failures, database failures and partial batches; the acceptance scenario of [`make verify-layer1`](#layer-1-acceptance-checklist); the VS-01 scenario of [`make verify-vs01`](#vs-01-customer-risk-and-executive-escalation); the VS-02 scenario of [`make verify-vs02`](#vs-02-revenue-and-pipeline-intelligence); the VS-03 scenario of [`make verify-vs03`](#vs-03-executive-account-360); and the VS-04 scenario of [`make verify-vs04`](#vs-04-cross-functional-ceo-decision) |

### Related checks

```bash
make lint           # ruff over app/ tests/, mypy over app/
make secret-scan    # scan tracked files for committed secrets
make verify-layer1  # the acceptance scenario against a running stack
make verify-vs01    # the VS-01 acceptance scenario on its own database
make verify-vs02    # the VS-02 acceptance scenario on its own database
make verify-vs03    # the VS-03 acceptance scenario on its own database
make verify-vs04    # the VS-04 acceptance scenario on its own database
```

`make lint` exits non-zero: it reports the project's known lint and type debt rather than
suppressing it (see [Known Limitations](#known-limitations)). `make secret-scan`,
`make verify-layer1`, `make verify-vs01`, `make verify-vs02`, `make verify-vs03` and
`make verify-vs04` exit `0` when they pass.

Line coverage of `app/` is 100%:

```bash
pytest --cov=app --cov-report=term-missing
```

---

## Layer 1 Acceptance Checklist

The full acceptance scenario of the build prompt (Section 20, steps A–O) is a command:

```bash
make docker-up          # the scenario needs a running stack
make verify-layer1
```

`make verify-layer1` runs `python scripts/verify_layer1.py`, which drives the running stack over
HTTP the way a reviewer would: it reads readiness, source health, canonical records, runs and
errors through the published API, checks the committed CSVs against the deterministic generator,
and starts its ingestion runs with `POST /ingestion/runs`. Only the malformed fixture (steps K–L)
goes in through `run_ingestion()`, because the API deliberately refuses a data directory from a
request; it is then read back through the API, which also proves the command and the API are on
one database. Options (pass through `ARGS="..."` with make):

| Option | Purpose |
|---|---|
| `--base-url URL` | The running API (default `http://localhost:8000`) |
| `--timeout SECONDS` | Per-request timeout (default 180) |
| `--page-size N` | Ingestion page size (default 100) |
| `--with-tests` | Also run the whole test suite (step N) |

Exit status: `0` every executed check passed, `1` a check failed, `2` the scenario could not run
(unreachable API, invalid arguments or logging settings). The report goes to stdout; the log
events of the malformed-fixture run go to stderr in the usual `LOG_FORMAT`. Run it on the host,
not inside the API container: the container image deliberately excludes `data/fixtures/`.

The command writes only through ingestion, so repeating it is safe — a second run is a `NOOP`.
On a clean database it reports:

```
verify-layer1: A-C  stack_ready       PASS      ai-ceo-layer1 0.1.0 ready, database ok, all 7 canonical tables queryable, database empty
verify-layer1: D    demo_dataset      PASS      14 committed CSV files regenerate byte-identically; demo dataset holds customers 50, deals 44, documents 12, employees 24, organizations 1, projects 22, support_tickets 80
verify-layer1: E-F  ingestion         PASS      run f245b8f6 SUCCESS: fetched 220 = 220 inserted + 0 updated + 0 unchanged + 0 rejected + 0 failed, 220 raw records persisted over 5 entity types
verify-layer1: G-H  api_query         PASS      full provenance and consistent pagination for customers 50, deals 44, support_tickets 80
verify-layer1: I-J  idempotency       PASS      second run 415bf0bc NOOP inserted 0 and updated 0, canonical counts unchanged, 220 records across 7 entity types with 220 distinct source identities
verify-layer1: K-L  validation        PASS      run 38707968 PARTIAL_SUCCESS: 3 records quarantined with 6 structured errors over 3 source ids, 4 valid fixture records still queryable, no source values disclosed
verify-layer1: M    connector_health  PASS      3 configured sources healthy and read-only: csv_demo, odoo_mock, rest_mock
verify-layer1: A-M  read_only         PASS      14 source files byte-identical (sha256) after the scenario
verify-layer1: N    test_suite        SKIPPED   not run; pass --with-tests, or run make test separately
verify-layer1: O    clean_rebuild     OPERATOR  operator step: make docker-down && make docker-build && make docker-up, then run this script again; the dataset, canonical ids and record hashes are deterministic, so the report must be identical
verify-layer1: 8 passed, 0 failed, 1 skipped, 1 operator
```

Run ids differ per run; every count above is reproducible. On a database that already holds the
dataset, step A–C reports how many records it found and steps E–F report `NOOP` with the same
220 records as `unchanged`.

### What each acceptance threshold means and how it is checked

| Threshold | Pass condition | Checked by |
|---|---|---|
| Build | Clean install/build succeeds | `make install`; `make docker-build` |
| Startup | All required services become healthy | `stack_ready` (API + PostgreSQL) and `connector_health` (all three sources); `docker compose ps` shows three healthy containers |
| Migration | Empty PostgreSQL reaches the expected schema | `stack_ready` requires all seven canonical tables to answer; `tests/integration/test_h3_migrations.py` migrates a private empty database to head and compares it to the models column by column |
| Ingestion | The demo dataset reaches the canonical tables with no manual DB edits | `ingestion`: counts balance and every entity's fetched count equals its committed CSV row count |
| Idempotency | No duplicate source identities after repeated ingestion | `idempotency`: the identical run again inserts and updates nothing, the counts do not move, and all seven entity types are swept for duplicate `(source_system, source_entity, source_id)` |
| Traceability | Every accepted record has provenance | `api_query`: every returned record carries `source_system`, `source_entity`, `source_id`, `ingested_at`, `ingestion_run_id` and `record_hash` |
| Validation | The bad fixture produces structured errors and quarantine | `validation`: `PARTIAL_SUCCESS`, structured errors readable at `GET /ingestion/runs/{id}/errors`, and every non-rejected fixture row still queryable |
| API | Canonical records are queryable with pagination | `api_query`: `limit`/`offset` are echoed, `total` is stable across pages and pages do not overlap |
| Safety | No source write operations are executed | `read_only`: all 14 committed source files are byte-identical (SHA-256) after the scenario. Structurally: no connector exposes a write method, no connector module names a mutating HTTP verb, and the live mock source records only `GET` (`tests/contract/`) |
| Tests | All required automated tests pass | `make test` — 12261 tests in four layers; or `make verify-layer1 ARGS="--with-tests"` |
| Reproducibility | A clean rebuild reproduces the same demo behaviour | Step O: `make docker-down && make docker-build && make docker-up`, then run the command again. The dataset regenerates byte-identically, canonical ids are UUID5 of the source identity, and record hashes cover normalized business fields only |
| Documentation | The README enables a new developer to run Layer 1 | [Prerequisites](#prerequisites) → [Environment Setup](#environment-setup) → [Running with Docker Compose](#running-with-docker-compose) or [Running Locally](#running-locally-without-docker) → [Ingestion Commands](#ingestion-commands) → [API Usage Examples](#api-usage-examples) → [Test Commands](#test-commands) |

Steps N and O are the two the command does not perform for you: N needs its own database and runs
only with `--with-tests`, and a script cannot tear down and rebuild the stack it is talking to.

---

## VS-01 Customer Risk and Executive Escalation

VS-01 is the first Layer 2 vertical slice. It reads Layer 1's canonical records for one source
system and decides, deterministically and with a citation for every fact, which customer needs
executive attention and why. On the demo dataset that is CUST-007 (Meridian Textiles): a burst of
escalating support tickets on an account whose main deal is in late negotiation, where Sales and
Support propose opposite actions and a versioned conflict policy decides between them. The slice
ends at a human decision on a drafted brief; nothing is executed. The design, the decisions behind
it and its acceptance criteria are in `CONTEXT/VS01_IMPLEMENTATION_PLAN.md` (Part A, and section
0.8 for this acceptance command). Its six routes are listed in
[API Usage Examples](#api-usage-examples).

### What it needs

A reachable PostgreSQL: `make docker-up`, or only the database with
`docker compose up -d postgres`. The command reads the server's address and credentials from
`DATABASE_URL` or `POSTGRES_*`, as the application does, and **never uses the development
database** named there: it does not read, migrate, seed or write it, and it needs no running API
container.

### Running the acceptance command

```bash
make verify-vs01                        # every check except the regression gate
make verify-vs01 ARGS="--with-tests"    # also the full suite, ruff, mypy and the secret scan
```

`make verify-vs01` runs `python scripts/vs01_acceptance.py`. Each run drops and recreates its own
acceptance database, `<database>_vs01` (`ai_ceo_layer1_vs01` on the default settings), through
the server's `postgres` maintenance database, migrates it to the single head, and serves the real
application from the working tree on a loopback port the operating system assigns. Every check
then observes that application over HTTP. The database is left in place for inspection and is
replaced by the next run; after A27.8 its snapshot is no longer the clean one, so it is never the
starting point of another run. Two runs against one server at the same time are not supported.

Options (pass through `ARGS="..."` with make):

| Option | Purpose |
|---|---|
| `--with-tests` | Also run A27.10: the full test suite with coverage, ruff, mypy and the secret scan |
| `--timeout SECONDS` | Per-request and server-start timeout (default 180) |

Exit status: `0` no executed check failed (`SKIPPED` and `OPERATOR` do not fail), `1` a check
failed, `2` the scenario could not run: invalid arguments or logging settings, an installed
SQLAlchemy (or, with `--with-tests`, ruff or mypy) outside the version `pyproject.toml` declares,
an acceptance database name the guard refuses, an unreachable PostgreSQL, a failed recreation or
migration, or a server that did not start. The command never falls back to the development stack
or database. The report goes to stdout; the run's log events go to stderr in the usual
`LOG_FORMAT`.

The report is deterministic. It carries counts, source ids, hashes, versions and fixed names, and
no run id, timestamp, duration or port, so two runs print the same lines. On the default settings
it reports:

```
verify-vs01: A27.1         clean_dataset        PASS      sqlalchemy 2.0.54; head 070e4968a497; organizations 1, employees 24, customers 50, deals 44, projects 22, support_tickets 80, documents 12; 233 fetched, 0 rejected: SUCCESS then NOOP
verify-vs01: A27.1b        pinned_fingerprint   PASS      pinned 1d891b0b matched; deliberate mismatch refused, 0 rows written; 50 assessments, 3 briefs
verify-vs01: A27.2         single_escalation    PASS      50 assessments; CUST-007 alone is CRITICAL and executive-worthy
verify-vs01: A27.3         brief_facts          PASS      payload_hash e93c29cf; narrative equals the golden file (12474 bytes); the 10 facts of A27.3; 36 citations
verify-vs01: A27.4         no_active_project    PASS      no active project, in the payload and the narrative
verify-vs01: A27.5         conflict_and_dissent PASS      CONF-001 over DEAL-001: PAUSE_DEAL_PUSH_UNTIL_TICKETS_RESOLVED wins; ACCELERATE_DEAL_CLOSE dissents with 3 citations
verify-vs01: A27.6         citations_resolve    PASS      80 distinct citations across 50 assessments and 3 briefs resolve; 3 cited spans read back exactly
verify-vs01: A27.9         approval_boundary    PASS      REJECTED recorded; a second decision without supersedes_id refused (409 SUPERSEDES_REQUIRED); APPROVED supersedes it; history of 2 in chain order; status DRAFT; append-only held; 3 writes, 6 risk operations
verify-vs01: A27.8         determinism          PASS      re-run 200: identical hashes, 0 rows; one extra ticket: pinned run refused, unpinned run 201 with 50 new assessments
verify-vs01: A27.7         named_tests          PASS      44 passed: A25 tests 1-14 and 13b
verify-vs01: A27.10        regression           SKIPPED   not run; pass --with-tests
verify-vs01: A28.citations hand_citations       OPERATOR  operator step: in data/demo/documents.csv, confirm DOC-003 [238, 330) reads "Customers raising three or more tickets within 14 days are escalated to their account owner."; DOC-009 [238, 333) reads "The customer tied the Meridian Textiles - Seat Expansion decision (DEAL-001) to resolving them."; DOC-003 states the escalation rule, and DOC-009 ties DEAL-001 to the tickets
verify-vs01: 10 passed, 0 failed, 1 skipped, 1 operator
```

With `--with-tests`, A27.10 reports the passed count, `app/` coverage, the ruff and mypy finding
counts with their versions (69 and 9: baseline counts measured with the pinned tools, a
no-regression gate rather than a claim that those findings are acceptable), the secret scan's 0
findings and the head `070e4968a497`. The example is from the day VS-01 was finished: A27.1 and A27.10
now name the newest migration, which builds on that one.

### The checks

The checks run in this order. A27.9 decides on the brief before A27.8 changes the snapshot, and
A27.8 is the last check that writes. A check that needs an earlier one's result names it when it
fails, so one failure hides no other.

| Check | Name | Passes when |
|---|---|---|
| A27.1 | `clean_dataset` | The empty acceptance database is at the one head; `POST /api/v1/ingestion/runs` with no entity filter answers `SUCCESS` with 233 fetched and 0 rejected, then `NOOP`; the seven canonical counts are 1, 24, 50, 44, 22, 80 and 12; the five tables VS-01 added are as it built them, unless a migration approved in `scripts/product_facts.toml` changes them |
| A27.1b | `pinned_fingerprint` | A deliberately mismatched fingerprint is refused before anything is written; the run pinned to the fingerprint in `config/intelligence/risk_rules.yaml` then assesses all 50 customers and writes 3 briefs |
| A27.2 | `single_escalation` | 50 assessments; CUST-007 alone is `CRITICAL` and executive-worthy |
| A27.3 | `brief_facts` | CUST-007's brief has the measured payload hash, a narrative byte-identical to `tests/golden/vs01_cust007_brief.txt`, status `DRAFT`, decision status `PENDING`, 36 citations and the ten facts of §A27.3 |
| A27.4 | `no_active_project` | The payload and the narrative both state that CUST-007 has no active project |
| A27.5 | `conflict_and_dissent` | One conflict over DEAL-001, resolved by CONF-001 at policy version 1 for `PAUSE_DEAL_PUSH_UNTIL_TICKETS_RESOLVED`, with `ACCELERATE_DEAL_CLOSE` kept as dissent with its three citations |
| A27.6 | `citations_resolve` | Every citation of every assessment and brief resolves against the records the API serves, and the three cited spans read back their exact phrases |
| A27.9 | `approval_boundary` | `REJECTED` is recorded; a second decision without `supersedes_id` is refused with `409 DECISION_CONFLICT` and writes nothing; `APPROVED` superseding it is recorded; the history is the two in chain order; the brief stays `DRAFT`; the table refuses `UPDATE` and `DELETE`; the API publishes VS-01's three writes, no write that `scripts/product_facts.toml` does not approve, and exactly six risk routes |
| A27.8 | `determinism` | The identical re-run answers `200` with identical hashes and writes nothing; after one extra ticket (`tests/fixtures/vs01/unresolved_ticket/`) the pinned run is refused and the unpinned route answers `201` with 50 new assessments |
| A27.7 | `named_tests` | The §A25 proof corpus, the named tests 1–14 and 13b including `doc005_leave_out`, passes with nothing failed or skipped |
| A27.10 | `regression` | Only with `--with-tests`: the full suite passes with nothing skipped, `app/` coverage is 100%, ruff and mypy report their baseline counts, the secret scan reports 0 and there is one head |
| A28.citations | `hand_citations` | Always `OPERATOR`: the two citations a person reads, below |

### The hand check

A27.6 has already proved that the two spans resolve; what a script cannot judge is whether they
say what the brief claims. Open `data/demo/documents.csv`, find DOC-003 and DOC-009, and confirm
that the phrase the `A28.citations` line prints occurs in that document verbatim and means what the
brief uses it for: DOC-003 states the escalation rule (three or more tickets within 14 days), and
DOC-009 records the customer tying the DEAL-001 decision to resolving the open tickets.

### The demo against the development stack

The plan's five-minute demo (§A28) runs against the development stack instead. Its database must
come from the clean full-dataset path: an empty database, `make migrate`, then `make ingest-demo`
with no `--entities` filter, giving 233 rows over seven entity types. Do not prepare it with
`make verify-layer1`: that ingests five entity types and then the malformed fixture, which is not
the pinned snapshot, so the result is not the assessment VS-01 specifies. `make docker-up`
rebuilds the API image, so it serves the risk routes.

```bash
make docker-up
make migrate
make ingest-demo
curl -X POST http://localhost:8000/api/v1/risk/assessments -H 'Content-Type: application/json' -d '{"as_of": "2026-09-18"}'
curl 'http://localhost:8000/api/v1/risk/assessments?executive_worthy=true'
```

Then read the brief (`GET /api/v1/risk/briefs/{brief_id}`), verify the two citations by hand,
record a decision with `POST /api/v1/risk/briefs/{brief_id}/decision`, read the history with
`GET /api/v1/risk/briefs/{brief_id}/decisions`, re-run the assessment (identical hash, nothing
new), and run `pytest -k doc005_leave_out`. **A recorded decision is permanent** in whichever
database it is written to: the decision table is append-only, so a demo decision stays in the
development database. `make verify-vs01` records its decisions only in its own acceptance
database.

### Reproducibility

- `pyproject.toml` is the one source of the three versions acceptance depends on: SQLAlchemy's
  upper bound and the exact ruff and mypy versions. The command reads the declared specifiers
  from it and refuses (exit `2`) an environment outside them. A27.1 reports the resolved
  SQLAlchemy version, and A27.10 the ruff and mypy versions.
- The acceptance run of record is made in a freshly installed environment, not in an existing
  developer `.venv`:

```bash
python3 -m venv /path/to/fresh-venv
source /path/to/fresh-venv/bin/activate
pip install -e ".[dev]"
python scripts/vs01_acceptance.py --with-tests
```

- `make install` builds `.venv` from the same declared configuration, which `make verify-vs01`
  then uses.

### VS-01 limitations

- The command serves the application from the working tree, on a loopback socket, against its own
  database. It does not exercise the Docker image, which is checked separately.
- Whether the two hand citations mean what the brief claims is a human judgement; the command
  proves only that they resolve.
- One run at a time: every run replaces the acceptance database and leaves it behind, and the
  database a run leaves is disposable.
- Dependency determinism is partial: three dependency lines are pinned, and there is no lock file.
- The synthetic dataset has one source system and 233 rows. Document links are derived by name
  and id matching, not backed by provenance, so a document that concerns a customer without naming
  it is linked to no one. There is no FX and so no cross-currency total, and business days have no
  holiday calendar.
- A band is a policy artefact, not a probability. The approver's identity is asserted, not
  authenticated. A stored brief is not revalidated against a later snapshot, and append-only
  covers `UPDATE` and `DELETE` statements only: the decision record is a governance record, not a
  security control.
- The mutation audit covers four targets: the signal engine, the risk-band table, the conflict
  policy and the linker. Every other module relies on its milestone's tests.

The full list is in the plan's §A29.

---

## VS-02 Revenue and Pipeline Intelligence

VS-02 is the second Layer 2 vertical slice. It reads the open deals of one source system and states
what they are worth, in each currency they were recorded in and in one base currency (INR). It
breaks that total down by currency, stage, owner, expected close month, customer and VS-01 risk
band, and measures how much of it rests on a few customers or owners. Every recorded value it
states for a deal carries a citation to the stored record. The slice ends at a read-only view: it
stores nothing, recommends nothing, and changes nothing VS-01 computes. The design, the decisions
behind it and its acceptance criteria are in `CONTEXT/VS02_IMPLEMENTATION_PLAN.md` (Part A). The
view has one route, described in [Pipeline view](#pipeline-view).

**The exchange rates are illustrative.** The project's owner wrote them for this demo: 85 INR to
the US dollar and 100 INR to the euro, in `config/intelligence/fx_rates.yaml`. They come from no
market source, so every INR total below that includes a dollar or euro deal is worked out from an
assumption. The weighted figures multiply each deal by the probability the source system records
for it; they are arithmetic over recorded values and predict nothing.

### What VS-02 needs

A reachable PostgreSQL: `make docker-up`, or only the database with
`docker compose up -d postgres`. The command reads the server's address and credentials from
`DATABASE_URL` or `POSTGRES_*`, as the application does, and **never uses the development
database** named there: it does not read, migrate, seed or write it, and it needs no running API
container.

### Running the VS-02 acceptance command

```bash
make verify-vs02                        # every check except V2.14 and V2.15
make verify-vs02 ARGS="--with-tests"    # also VS-01's own command and the full regression gate
```

`make verify-vs02` runs `python scripts/vs02_acceptance.py`. Each run drops and recreates its own
acceptance database, `<database>_vs02` (`ai_ceo_layer1_vs02` on the default settings), through the
server's `postgres` maintenance database, migrates it to the single head, ingests `data/demo`, and
serves the real application from the working tree on a loopback port the operating system assigns.
It then reads the view over HTTP and compares it with the figures of the plan's appendices, which
are written out in the script rather than computed by the code under test. The only request it sends
that is not a read is one `POST /api/v1/risk/assessments`, which runs VS-01's assessment so that
the view has risk bands to show.

The database is left in place for inspection and is replaced by the next run. V2.13 runs pytest,
which recreates the test suite's own `<database>_test`, so do not run the command at the same time
as the test suite or as another acceptance run on the same server.

Options (pass through `ARGS="..."` with make):

| Option | Purpose |
|---|---|
| `--with-tests` | Also run V2.14, VS-01's own acceptance command, and V2.15, the full test suite with coverage, ruff, mypy and the secret scan |
| `--timeout SECONDS` | Per-request and server-start timeout (default 180) |

Exit status: `0` no executed check failed (`SKIPPED` does not fail), `1` a check failed, `2` the
scenario could not run: invalid arguments or logging settings, a malformed `DATABASE_URL` (the
message never repeats it), an installed SQLAlchemy (or, with `--with-tests`, ruff or mypy) outside the version `pyproject.toml` declares, an acceptance database
name the guard refuses, an unreachable PostgreSQL, a failed recreation or migration, or a server
that did not start. The command never falls back to the development stack or database. The report
goes to stdout; the run's log events go to stderr in the usual `LOG_FORMAT`.

The report is deterministic. It carries counts, amounts, source ids, hashes, versions and fixed
names, and no run id, timestamp, duration or port, so two runs print the same lines. On the default
settings it reports:

```
verify-vs02: V2.1  clean_dataset         PASS    sqlalchemy 2.0.59; head 5d39d5ba6828; organizations 1, employees 24, customers 50, deals 44, projects 22, support_tickets 80, documents 12; 233 fetched, 0 rejected: SUCCESS then NOOP
verify-vs02: V2.1b pinned_fingerprint    PASS    pinned 1d891b0b matched; scope csv_demo at 2026-09-18, EXPLICIT, 233 records; pipeline, rules and linker versions 1, 1, 1
verify-vs02: V2.1c rate_set              PASS    rate set 1, digest 61313648 matched; base INR; EUR 100, INR 1, USD 85
verify-vs02: V2.2  unassessed_view       PASS    0 assessments stored; 30 deals of 23 customers UNASSESSED; NO_ASSESSMENT_FOR_SCOPE noted; totals as pinned, INR 73,442,577.10 unweighted
verify-vs02: V2.3  native_totals         PASS    30 open deals, all valued, of 44; EUR 96,633.33 weighted 38,653.33; INR 47,342,500.00 weighted 20,707,975.00; USD 193,373.46 weighted 91,796.37
verify-vs02: V2.4  partitions            PASS    all 6 partitions sum exactly to 30 deals: 3 currencies, 3 stages, 6 owners, 15 periods, 6 bands, 23 customers and UNLINKED, each deal under its own key; 4 concentration blocks as the deals give, CUST-042 leads at 0.2556
verify-vs02: V2.5  doc004_reproduction   PASS    DOC-004 [170, 187) reads INR 47,342,500.00; the open INR deals sum to INR 47,342,500.00
verify-vs02: V2.6  base_labelling        PASS    58 base amounts and 4 concentration blocks name INR; rate set 1, digest 61313648, stated for 2026-10-01, STATED_ASSUMPTION
verify-vs02: V2.7  reconciliation        PASS    INR 73,442,577.10 and 32,375,999.45 weighted are exactly the sums of 3 currencies and of 30 deals worked again; hand check differs by EUR 0.00 and 0.00 (bound 0.005), INR 0.00 and 0.00 (bound 0.105), USD 0.00 and 0.00 (bound 0.04)
verify-vs02: V2.8  lost_stage_limitation PASS    NO_LOST_STAGE is the first of 9 limitations, each with its exact text; the stages are negotiation, qualification, won
verify-vs02: V2.9  risk_band_crosstab    PASS    CRITICAL deals 1, customers 1, INR 455,722.40; WATCH deals 1, customers 1, INR 499,000.00; NONE deals 28, customers 21, INR 72,487,854.70; the other 3 buckets are empty; coincidence CUST-007, CUST-036
verify-vs02: V2.10 determinism           PASS    2 requests, one view_hash and one body; since before the first view request the row counts of 19 tables changed only by the assessment run's document_customer_links 11, risk_assessments 50, risk_briefs 3, risk_positions 15
verify-vs02: V2.11 served_hash           PASS    sha256 of the served view's canonical JSON is its view_hash, 614e0ff8
verify-vs02: V2.12 citations             PASS    298 citations over 44 deals resolve to the served records; every stated deal value is cited
verify-vs02: V2.13 named_tests           PASS    131 passed: A25 named tests 1-22 and 24-27
verify-vs02: V2.14 vs01_unharmed         SKIPPED not run; pass --with-tests
verify-vs02: V2.15 regression            SKIPPED not run; pass --with-tests
verify-vs02: 15 passed, 0 failed, 2 skipped
```

With `--with-tests`, V2.14 reports the summary line of VS-01's command. V2.15 reports the passed
count, `app/` coverage, the ruff and mypy finding counts with their versions (69 and 9: baseline
counts measured with the pinned tools, a no-regression gate rather than a claim that those findings
are acceptable), the secret scan's 0 findings and the head `5d39d5ba6828`.

### The VS-02 checks

The checks run in this order. V2.1 to V2.2 run before any risk assessment exists; the assessment
run follows V2.2, and every later check reads the view with its risk bands in place. Each check
requests the view for itself, so one failure hides no other. The amounts each check expects are the
ones its line prints above, and the full tables are the plan's Appendix 1 (in each deal's own
currency) and Appendix 2 (in INR).

| Check | Name | Passes when |
|---|---|---|
| V2.1 | `clean_dataset` | The empty acceptance database is at the one head; ingesting `data/demo` with no entity filter finishes `SUCCESS` with 233 fetched and 0 rejected, then `NOOP`; the seven canonical counts are 1, 24, 50, 44, 22, 80 and 12 |
| V2.1b | `pinned_fingerprint` | The view says it describes exactly the data snapshot VS-01 is pinned to, by the fingerprint in `config/intelligence/risk_rules.yaml`, at the acceptance date 2026-09-18, and names the expected versions of the view, of its method and of the VS-01 rules whose assessments it joins |
| V2.1c | `rate_set` | `config/intelligence/fx_rates.yaml` loads as rate set 1 and its digest is the pinned one, so no rate has been edited without giving the set a new version |
| V2.2 | `unassessed_view` | Before any assessment, all 30 open deals sit under `UNASSESSED`, no customer carries a band, the view notes `NO_ASSESSMENT_FOR_SCOPE`, and the totals are already the final ones: risk bands never change an amount |
| V2.3 | `native_totals` | 30 of the 44 deals are open and all 30 can be valued; their unweighted and weighted totals in EUR, INR and USD equal the plan's |
| V2.4 | `partitions` | The breakdowns by currency, stage, owner, expected close month and customer, and the concentration figures, equal the plan's; in all six breakdowns, the risk bands' included, every open deal is in exactly one group, the one its own fields name, and the groups add up exactly to the total; every concentration figure the plan does not state is worked out again from the deals |
| V2.5 | `doc004_reproduction` | DOC-004, the sales pipeline report among the demo documents, states an open INR pipeline of INR 47,342,500.00; adding up the open INR deals gives the same figure |
| V2.6 | `base_labelling` | Every base-currency total names INR, and the view names the rate set's version, digest, date and source note and calls its rates a `STATED_ASSUMPTION` |
| V2.7 | `reconciliation` | Every total is exactly the sum of the deals it lists, the base total is exactly the sum of the three currencies' base figures, the hand check below holds for each currency within its bound, and each deal's weighted and INR values are the ones its amount, probability and rate give |
| V2.8 | `lost_stage_limitation` | The view states, in the plan's exact words, that no stage records a lost deal and that no win rate or stage-conversion figure can therefore be given; its other eight limitations are in the plan's exact words too |
| V2.9 | `risk_band_crosstab` | After the assessment, the open deals fall into VS-01's risk bands as the plan states: one under `CRITICAL` (CUST-007), one under `WATCH` (CUST-036), 28 under `NONE`; those two customers are the ones the view names as both at risk and holding open deals |
| V2.10 | `determinism` | Two requests return the same `view_hash` and the same body, and no view request of the whole run, from the first on, changes the row count of any table; only the assessment run adds rows |
| V2.11 | `served_hash` | Hashing the view that was served, as canonical JSON with SHA-256, gives the `view_hash` served beside it |
| V2.12 | `citations` | Every citation leads to a record the API serves whose value is the one the view states, and every recorded value stated for a deal is cited |
| V2.13 | `named_tests` | The plan's §A25 named tests, 1–22 and 24–27 (23 was withdrawn), pass with nothing failed or skipped. They prove what the command cannot show without changing its data, such as the `409 FX_RATE_MISSING` answer for a currency with no rate |
| V2.14 | `vs01_unharmed` | Only with `--with-tests`: `scripts/vs01_acceptance.py` exits 0, and VS-01's golden brief and the payload hashes of its three briefs are unchanged |
| V2.15 | `regression` | Only with `--with-tests`: the full suite passes with nothing skipped, `app/` coverage is 100%, ruff and mypy report their baseline counts, the secret scan reports 0 and there is one head |

### The reconciliation hand check

You can check the conversion yourself. Take a currency's total, unweighted or weighted, from the
view's `by_currency`, multiply it by the `rate_to_base` stated beside it, and compare the result
with the `base` figure of the same entry. The two may differ slightly, because the view converts
each deal and rounds it to two decimal places before adding, while you convert the total once. The
difference is never more than 0.005 INR for each deal in that currency: 0.005 for the one EUR deal,
0.04 for the eight USD deals and 0.105 for the 21 INR deals. On the demo dataset it is 0.00 for all
three, which V2.7 reports.

**Shares are different: rounded shares need not sum to 1.** Each concentration share is rounded to
four decimal places on its own. So even where the view lists every holder, as it does for the four
owners, the shares can add up to slightly more or less than 1. That is rounding, not a missing deal.
Among customers the view lists only the five largest. The cumulative shares are computed from the
amounts and not from the rounded shares.

### VS-02 limitations

- **No lost deals are recorded.** The stages are negotiation, qualification and won, so no win rate
  and no conversion figure can be stated, and none is.
- There is no actual close date: a closed deal carries only the date it was expected to close.
- There is no deal history. The view describes the deals as they are stored now, and an earlier
  `as_of` does not rewind the pipeline to that date.
- The rates are an assumption, not market rates, and they are not matched to `as_of`: the same rates
  apply whatever date is asked for.
- Concentration shares move with the rate set. Counting INR deals alone, CUST-015 holds the largest
  open amount; once dollars and euros are converted at the authored rates, CUST-042 does.
- The probabilities are the source system's stated values. VS-02 does not test or adjust them, and
  a weighted total is not a forecast.
- One view covers a single source system. Nothing is added up across source systems.
- Expected-close periods are calendar months over a twelve-month horizon that starts with the month
  of `as_of`. There is no fiscal calendar.
- The snapshot fingerprint covers all seven entity types, so any change to the Layer 1 data, even to
  a support ticket, gives the view a new scope and a new `view_hash` although no figure moves.
- The risk-band breakdown shows `UNASSESSED` until VS-01's assessment has been run for the same date
  and the same data snapshot.
- A risk band is taken as VS-01 stored it, for the current version of VS-01's rules. VS-02 does not
  recompute it or check it again.
- A deal with a negative amount is described by VS-01 but not valued by VS-02, which lists and notes
  it and leaves it out of every total. The two slices can therefore differ for that customer. The
  demo dataset has no such deal.
- The view is not stored, so there is no history of past views.
- The log event that records a view is not transactional: it is written once the view is built, and
  a later failure of the same request does not withdraw it.
- The mutation audit does not cover the service function that assembles the view or the HTTP route.
  Those rely on their own tests.
- `ALL` is a real ISO 4217 currency code (the Albanian lek), and the view also uses `ALL` as the key
  of the total. A deal in that currency is valid Layer 1 data, but while an open deal that can be
  valued is in it, the view for that source system answers `500` rather than show an ambiguous
  figure.
- The dataset is synthetic: 233 rows, sized to be readable.
- The route is unauthenticated, like the rest of the API. This is a prototype, not a production
  system.

---

## Frontend and demo

AI CEO HQ is the web frontend in `frontend/`: a pixel-art 3D office whose agents are the
components of VS-01, VS-02 (`PIPELINE_AGENT`) and VS-03 (`ACCOUNT_AGENT`), the CEO's inbox of
briefs, and a plain Classic view of the same data. It reads and writes only through the routes
under `/api/v1` and changes no backend code. Its specification is
`CONTEXT/FRONTEND_SPECIFICATION.md`, and `frontend/README.md` lists its npm commands.

### Running it locally

It needs Node 24 and a reachable PostgreSQL. It never uses the development database:
`make frontend-backend` recreates its own `<database>_frontend`, ingests `data/demo`, assesses at
2026-09-18 and serves the working-tree API on 127.0.0.1:8010. Run the dev server in a second
terminal and open http://127.0.0.1:5173.

```bash
make frontend-install
make frontend-backend
make frontend-dev
```

The checks: `make frontend-test` (typecheck, lint, and the unit, component, contract, guard and
tooling tests), `make frontend-build` (the production build against its bundle budget) and
`make frontend-e2e` (Playwright over a fresh `<database>_frontend_e2e`).

### The hosted demo

The demo runs at https://ai-ceo-hq-chi.vercel.app. `vercel.json` serves both halves from one
Vercel project with Vercel Services: `/api/*`, `/docs`, `/redoc` and `/openapi.json` go to the
FastAPI app (`app.main:app`, on Vercel's Python runtime, in Singapore), and every other path goes
to the built frontend. The browser sees one origin, so the API never enables CORS. The database
is a disposable Neon PostgreSQL, also in Singapore, that holds only the synthetic demo dataset.
Anyone with the link can record a decision, because identity is recorded, not authenticated.

On the hosted site the Odoo and REST mock servers do not exist. Their two agents show the real
failed health check, with the note "This mock source runs in local mode only."

To put the demo database back to the clean dataset, set `DEMO_DATABASE_URL` to the database's
direct connection string and `DEMO_URL` to the site (`https://<name>.vercel.app`) in your shell,
then run:

```bash
make demo-reset
```

It asks you to type `reset`. It then migrates the demo database down and up from your machine,
ingests the demo dataset through the hosted API (`POST /api/v1/ingestion/runs`) and assesses at
2026-09-18 (`POST /api/v1/risk/assessments`). It prints no credential.

### A five-minute demo

Reset the demo database before a review, and open the site once a minute or two before you
present: the API runs as a Vercel Function, and its first request after a quiet spell takes a few
seconds while the function starts.

1. **Arrive.** A browser's first visit opens a three-step tour of the agents, Run assessment and
   the CEO inbox; walk through it or close it, and the HUD's **Tour** brings it back. Agents not at
   work stroll round the Break Area. The HUD shows the API's health and `as_of 2026-09-18`.
2. **Click MEMORY.** It holds Layer 1's canonical records, by entity type.
3. **Press Run assessment.** The demo is already assessed, so the API answers 200 and the banner
   says "Already assessed: replaying recorded results". The agents walk to their desks. MEMORY
   hands its snapshot to LINKER_AGENT, SALES_AGENT and SUPPORT_AGENT meet at the debate table over
   DEAL-001, the RECONCILER rules `CONF-001 → SUPPORT PREVAILS`, and BRIEF_WRITER carries three
   briefs to the CEO's tray.
4. **Click the CEO's desk.** CUST-007 is pinned `CRITICAL · EXECUTIVE`. CUST-025 and CUST-036
   follow, both WATCH.
5. **Open CUST-007's brief.** It shows the rules, the signals, the cited evidence, the conflict
   and its dissent, the recommended actions and the limitations.
6. **Approve it with a note.** The stamp lands on the CEO's tray, and the decision chain shows ①.
7. **Switch to Classic view.** The same data appears as plain pages. **Show the API call** names
   the route and request id behind a panel, and `/docs` is the API's own reference.
8. **Point at the locked rooms.** Each opens with a later slice.

Rehearsed on the hosted site on 2026-10-01, with 20 seconds of narration per step, the eight
steps took 3 minutes 22 seconds. The replay in step 3 takes about 45 seconds, and no other step
waits more than 7.

The office needs a window at least 768 pixels wide. On a phone the site opens in Classic view,
where steps 2 and 4 to 7 work the same from its pages.

---

## VS-03 Executive Account 360

VS-03 is the third Layer 2 vertical slice. It answers one question for a CEO who is about to review
a customer: what do we need to know about them? Give it a customer and a date, and it puts on one
page what the platform holds about that customer: risk, support tickets, deals, projects, contract,
people, documents and a timeline. Each section leads back to the stored records behind it, or says
that nothing is recorded or assessed. The risk band is the one VS-01 stored, and the deal amounts
are worked out by VS-02's own functions, so the page agrees with both. It gives no advice, score or
prediction of its own. Asking for it changes no record. [Customer account](#customer-account)
describes its one route and the answer. The design, the decisions behind it and its acceptance
criteria are in `CONTEXT/VS03_IMPLEMENTATION_PLAN.md`.

### What VS-03 needs

The same as [VS-02](#what-vs-02-needs): a reachable PostgreSQL, whose address and credentials the
command reads from `DATABASE_URL` or `POSTGRES_*`. It **never uses the development database** named
there, and it needs no running API container.

### Running the VS-03 acceptance command

```bash
make verify-vs03                        # every check except V3.14
make verify-vs03 ARGS="--with-tests"    # also the full regression gate
```

`make verify-vs03` runs `python scripts/vs03_acceptance.py`. Each run drops and recreates its own
acceptance database, `<database>_vs03` (`ai_ceo_layer1_vs03` on the default settings), migrates it,
ingests `data/demo`, and serves the real application from the working tree on a loopback port. It
then asks for the account of each of the 50 customers over HTTP three times: before one run of
VS-01's assessment, after it, and once more to compare the bytes. That assessment is the only
request it sends to its application that is not a read.

V3.13 runs VS-01's and VS-02's own acceptance commands, which replace their databases,
`<database>_vs01` and `<database>_vs02`. They and V3.12 also run pytest, which recreates the test
suite's `<database>_test`. So do not run the command at the same time as the test suite or as
another acceptance run on the same server.

Options (pass through `ARGS="..."` with make):

| Option | Purpose |
|---|---|
| `--with-tests` | Also run V3.14: the full test suite with coverage, ruff, mypy and the secret scan |
| `--timeout SECONDS` | Per-request and server-start timeout (default 180) |

Exit status: `0` no executed check failed (`SKIPPED` does not fail), `1` a check failed, `2` the
scenario could not run, for the same reasons as
[VS-02's command](#running-the-vs-02-acceptance-command) or because the application could not be
loaded from the settings. The report goes to stdout and the run's log events go to stderr.

The report is deterministic: it carries no run id, timestamp, duration or port, so two runs print
the same lines. On the default settings it reports:

```
verify-vs03: V3.1  clean_dataset         PASS    sqlalchemy 2.0.59; head 5d39d5ba6828; organizations 1, employees 24, customers 50, deals 44, projects 22, support_tickets 80, documents 12; 233 fetched, 0 rejected: SUCCESS then NOOP
verify-vs03: V3.2  unassessed_accounts   PASS    50 accounts answered 200 before any assessment, each with risk UNASSESSED and a null count; the other 7 sections and their citations are what they are after it
verify-vs03: V3.3  all_accounts          PASS    50 accounts of 8 sections in order over snapshot 1d891b0b, each ASSESSED; with records: support 35, deals 28, projects 16, contract 2, people 50, documents 3, timeline 50; every row is cited, every other section states NONE_RECORDED, and the glance agrees
verify-vs03: V3.4  meridian_textiles     PASS    CUST-007 Meridian Textiles at 2026-09-18: CRITICAL by 6 rules, brief e93c29cf PENDING; 5 tickets in 9 days, 4 open, 3 of them high priority; DEAL-001 negotiation USD 5,361.44 (INR 455,722.40), 90%, expected 2027-03-05; projects NONE_RECORDED; DOC-006 effective 2023-03-08, 36 months, renews 2027-03-08, notice by 2026-12-08 (81 days, OPEN); 7 people; DOC-005, DOC-006, DOC-009; renewal 3 days after the expected close
verify-vs03: V3.5  empty_accounts        PASS    8 customers without a deal, project or ticket (CUST-002, CUST-013, CUST-016, CUST-017, CUST-022, CUST-027, CUST-030, CUST-034): support, deals, projects, contract, documents each state NONE_RECORDED with a count of 0; each page still names the account owner and dates the customer
verify-vs03: V3.6  determinism           PASS    2 requests for each of 50 customers returned the same bytes; sha256 of each served view's canonical JSON is its account_hash, 9b563cf1 for CUST-007
verify-vs03: V3.7  citations             PASS    2965 record citations and 19 document spans over 50 accounts resolve through 6 entity routes to the value or the exact words the page states; no stated value is uncited
verify-vs03: V3.8  same_numbers          PASS    50 customers: 5 support counts, the busiest window's count and the escalation state equal the signals VS-01 stored for each, and the ticket total equals the served tickets; bands (CRITICAL 1, NONE 47, WATCH 2), rules and 3 briefs equal the stored assessments; 30 open deals and 23 customers' totals equal VS-02's view
verify-vs03: V3.9  isolation             PASS    44 deals, 22 projects, 80 tickets and 7 document ids over 50 pages are each their own customer's by the entity routes (a document belongs to the customers its text names); EMP-007 owns DOC-006 and DOC-007, and DOC-007 is on CUST-021's page and not on CUST-007's
verify-vs03: V3.10 refusals              PASS    an unknown customer 404 CUSTOMER_NOT_FOUND; no date 422 INVALID_REQUEST; a date before 1900 422 INVALID_REQUEST; a blank source system 422 INVALID_REQUEST
verify-vs03: V3.11 read_only             PASS    since before the first account request the row counts of 19 tables changed only by the assessment run's document_customer_links 11, risk_assessments 50, risk_briefs 3, risk_positions 15
verify-vs03: V3.12 named_tests           PASS    6 passed: a missing rate removes the INR amounts only; a decision changes the hash; another process gives the same hash; another source system is never mixed in
verify-vs03: V3.13 earlier_slices        PASS    scripts/vs01_acceptance.py exited 0: 10 passed, 0 failed, 1 skipped, 1 operator; scripts/vs02_acceptance.py exited 0: 15 passed, 0 failed, 2 skipped
verify-vs03: V3.14 regression            SKIPPED not run; pass --with-tests
verify-vs03: 13 passed, 0 failed, 1 skipped
```

### The VS-03 checks

The checks are reported in this order. V3.2 compares the pages read before the assessment with those
read after it, and the later checks examine the pages read after it. The plan's §9 lists what must
be true before the slice is done, and the third column names the item each check proves. Item 9 is
[the screen](#the-vs-03-screen), which the frontend's browser tests prove.

| Check | Name | §9 item | Passes when |
|---|---|---|---|
| V3.1 | `clean_dataset` | – | The empty acceptance database is at the one head, and ingesting `data/demo` loads 233 rows with `SUCCESS`; ingesting it again changes nothing (`NOOP`) |
| V3.2 | `unassessed_accounts` | 1 | Before any assessment, all 50 accounts answer `200` with risk `UNASSESSED` and no count for it, and every other section is already what it is after the assessment |
| V3.3 | `all_accounts` | 1 | After the assessment, all 50 accounts have the eight sections in order; each section cites its records or states `NONE_RECORDED` with empty lists, and its line in `glance`, the summary at the top of the page, agrees with it. The risk section names the stored assessment and briefs instead |
| V3.4 | `meridian_textiles` | 2 | The page of CUST-007 (Meridian Textiles) at 2026-09-18 shows exactly the values in the plan's §2, and its projects section says that none is recorded |
| V3.5 | `empty_accounts` | 3 | Each of the 8 customers without a deal, project or ticket still gets a complete page: it says what is not recorded, and it names the account owner |
| V3.6 | `determinism` | 4 | Two requests for the same customer return the same bytes, and hashing the served view gives the `account_hash` beside it |
| V3.7 | `citations` | 5 | Every citation leads to a field of a record the API serves, or to the exact words in a document, and what is found there is what the page states; no stored value on a page is left without a citation |
| V3.8 | `same_numbers` | 6 | For all 50 customers, the support counts, risk bands, rules and briefs equal what VS-01 stored, and the deal amounts and totals equal VS-02's view. VS-01 stores no total of tickets, so that one is counted from the served tickets |
| V3.9 | `isolation` | 7 | No page holds another customer's record; DOC-007, another customer's contract, is never on Meridian's page, although the same person owns both customers' contracts |
| V3.10 | `refusals` | – | An unknown customer is `404 CUSTOMER_NOT_FOUND`; a request without a date, with a date before 1900 or with a blank source system is `422` |
| V3.11 | `read_only` | 8 | From before the first request for an account, only the assessment run changed the row count of any table |
| V3.12 | `named_tests` | – | A short fixed list of named tests passes. They prove what needs changed data: a missing exchange rate removes only the converted amounts, a decision changes the hash, another process gets the same hash, and two source systems are never mixed |
| V3.13 | `earlier_slices` | 8 | `scripts/vs01_acceptance.py` and `scripts/vs02_acceptance.py`, run one after the other, both exit 0 |
| V3.14 | `regression` | – | Only with `--with-tests`: the full suite passes with nothing skipped, `app/` coverage is 100%, ruff and mypy report their baseline counts, the secret scan reports 0 and there is one head |

### The VS-03 screen

[The frontend](#frontend-and-demo) shows the page as a screen. In the office it belongs to
ACCOUNT_AGENT, in the Account 360 room, and Classic view shows the same page without the office. Pick a
customer there, or click a customer's name in the CEO inbox or in the pipeline panel. The page
follows the date in the top bar.

| View | Address |
|---|---|
| Office | `/?agent=account&customer=CUST-007` |
| Classic | `/classic/agents/account?customer=CUST-007` |

### VS-03 limitations

- **The date does not rewind records.** It decides which tickets and dated events are shown, and
  whether a ticket was open on that day. Deals, projects, people and documents are shown as they are
  stored now, and so is the decision on a brief.
- **"None recorded" is not "none exists".** It means only that this source system holds no such
  record. In the same way, `UNASSESSED` means that no assessment is stored for this date and data,
  not that there is no risk.
- **Contract terms are read by two fixed patterns only**, one for the effective date and one for the
  term and notice period. A contract worded in any other way is marked `NOT_READ` and gets no dates.
- **Renewal and notice dates are arithmetic, not legal advice.** They follow from the words of the
  contract on file and take no account of a notice or an amendment that is not on file.
- **A document counts only if its text holds the customer's id or full name.** One that is about the
  customer without naming them is not listed. In the demo dataset, documents name 3 of the 50
  customers.
- **Budgets have no currency.** The source system records none, so a project's budget is shown as it
  is and is neither converted nor added to another.
- **The exchange rates are an assumption**, the same one
  [VS-02](#vs-02-revenue-and-pipeline-intelligence) uses. They are not market rates and are not
  matched to the date asked for.
- Weighted amounts use the probability the source system states for each deal. They are not a
  forecast.
- A closed deal carries only the date it was expected to close, so the timeline shows no closing.
- One page covers one source system. Records of the same customer in another source system are not
  added to it.
- A customer whose id contains `/` cannot be opened, because the address ends there. No customer in
  the demo dataset has such an id.
- The screen shows one customer at a time. While the top bar's date is **Auto**, it waits for an
  assessment run to give it a date.
- There is no export, no comparison of customers and no history of past pages. The page is worked
  out again on every request and is not stored.
- There is no login. Anyone who can reach the API can open any customer's page, which gives people's
  names, titles and departments but no email address.

---

## VS-04 Cross-Functional CEO Decision

VS-04 is the fourth Layer 2 vertical slice. It answers a CEO's question: where do the departments
want different things, who recommends what and why, and what do I decide? Finance now speaks beside
Support and Sales. A **situation** is one open deal on which two or more of them want different next
steps at one date. It shows every position with its citations, the overruled ones too, and names the
rule that settles it. Where no rule settles it, it says so, recommends nothing, and the CEO chooses.
The CEO approves or rejects, and the decision is recorded.

In the demo data at 2026-09-18, DEAL-001 of Meridian Textiles is one: Sales wants to close it
faster, Support wants to pause it until the tickets are resolved, and Finance wants the contract
renewed first. The rule recommends pausing it. VS-04 uses no language model, makes no prediction and
gives no score. Its screen is the War Room, `/?agent=finance` in the office and
`/classic/agents/finance` in Classic view (`frontend/README.md`).
[Situations between functions](#situations-between-functions) describes its two routes and their
answers. The design, the decisions behind it and its acceptance criteria are in
`CONTEXT/VS04_IMPLEMENTATION_PLAN.md`.

### What VS-04 needs

The same as [VS-02](#what-vs-02-needs): a reachable PostgreSQL, whose address and credentials the
command reads from `DATABASE_URL` or `POSTGRES_*`. It **never uses the development database** named
there, and it needs no running API container.

### Running the VS-04 acceptance command

```bash
make verify-vs04                        # every check except V4.15
make verify-vs04 ARGS="--with-tests"    # also the full regression gate
```

`make verify-vs04` runs `python scripts/vs04_acceptance.py`. Each run drops and recreates its own
acceptance database, `<database>_vs04` (`ai_ceo_layer1_vs04` on the default settings), migrates it,
ingests `data/demo`, and serves the real application from the working tree on a loopback port. Over
HTTP it asks for the situations on each side of every boundary in the plan's date table, and at
2026-09-18. It asks before one run of VS-01's assessment, after it, and once more to compare the
bytes. It then records three decisions on two situations and one on VS-01's churn brief, tries the
refusals, and ingests one more support ticket to show that a decision on the earlier data is
refused.

V4.14 runs VS-03's acceptance command, which runs VS-01's and VS-02's. They replace their databases,
`<database>_vs01`, `<database>_vs02` and `<database>_vs03`. V4.13 and V4.14 also run pytest, which
recreates the test suite's `<database>_test`. So do not run the command at the same time as the test
suite or as another acceptance run on the same server.

Options (pass through `ARGS="..."` with make):

| Option | Purpose |
|---|---|
| `--with-tests` | Also run V4.15: the full test suite with coverage, ruff, mypy and the secret scan |
| `--timeout SECONDS` | Per-request and server-start timeout (default 180, at most 3600) |

Exit status: `0` no executed check failed (`SKIPPED` does not fail), `1` a check failed, `2` the
scenario could not run, for the same reasons as
[VS-02's command](#running-the-vs-02-acceptance-command) or because the application could not be
loaded from the settings. The report goes to stdout and the run's log events go to stderr.

The report is deterministic: it carries no run id, timestamp, duration or port, so two runs print
the same lines. On the default settings it reports:

```
verify-vs04: V4.1  clean_dataset         PASS    sqlalchemy 2.0.59; head 5d39d5ba6828; organizations 1, employees 24, customers 50, deals 44, projects 22, support_tickets 80, documents 12; 233 fetched, 0 rejected: SUCCESS then NOOP
verify-vs04: V4.2  date_table            PASS    2025-12-08 DEAL-001 FINANCE+SALES SIT-001 RENEW_CONTRACT_BEFORE_DEAL; 2025-12-09 to 2026-03-08 nothing; 2026-03-09 to 2026-05-04 DEAL-001 FINANCE+SALES SIT-001 RENEW_CONTRACT_BEFORE_DEAL; 2026-05-05 to 2026-05-07 DEAL-002 SALES+SUPPORT CONF-001 UNDECIDED, DEAL-001 FINANCE+SALES SIT-001 RENEW_CONTRACT_BEFORE_DEAL; 2026-05-08 to 2026-08-23 DEAL-001 FINANCE+SALES SIT-001 RENEW_CONTRACT_BEFORE_DEAL; 2026-08-24 to 2026-12-08 DEAL-001 FINANCE+SALES+SUPPORT SIT-002 PAUSE_DEAL_PUSH_UNTIL_TICKETS_RESOLVED; 2026-12-09 to 2027-03-31 DEAL-001 SALES+SUPPORT CONF-001 PAUSE_DEAL_PUSH_UNTIL_TICKETS_RESOLVED; DEAL-002 names support_band_at_least: ELEVATED required, WATCH found
verify-vs04: V4.3  meridian_textiles     PASS    2026-09-18: DEAL-001 of Meridian Textiles, CRITICAL: FINANCE RENEW_CONTRACT_BEFORE_DEAL (2026-12-08, 2027-03-05; 3 citations); SALES ACCELERATE_DEAL_CLOSE (in negotiation, 90.00%; 3 citations); SUPPORT PAUSE_DEAL_PUSH_UNTIL_TICKETS_RESOLVED (in negotiation, 3 open high-priority; 10 citations); SIT-002 recommends PAUSE_DEAL_PUSH_UNTIL_TICKETS_RESOLVED; of 30 open deals FINANCE speaks on 1, SALES speaks on 8, SUPPORT speaks on 1
verify-vs04: V4.4  citations             PASS    24 different citations of 14 situations on 14 dates resolve through the entity routes to a record's field or a document's exact words; every position cites its own deal, customer or contract
verify-vs04: V4.5  reached_again         PASS    from the positions, the band and the cited tickets' own dates, a reader with 3 rules reaches every outcome: CONF-001 PAUSE_DEAL_PUSH_UNTIL_TICKETS_RESOLVED, CONF-001 undecided, SIT-001 RENEW_CONTRACT_BEFORE_DEAL, SIT-002 PAUSE_DEAL_PUSH_UNTIL_TICKETS_RESOLVED; DOC-003, DOC-006, DOC-009 hold the sentences the rules rest on
verify-vs04: V4.6  determinism           PASS    2 requests for each of 14 dates returned the same bytes; sha256 of the canonical JSON of 14 payloads is their payload_hash, 1824f202 for DEAL-001 at 2026-09-18; before the assessment run they were the same
verify-vs04: V4.7  decisions             PASS    DEAL-001 at 2026-09-18 approved for PAUSE_DEAL_PUSH_UNTIL_TICKETS_RESOLVED, then rejected in its place; both are shown in order and the payload is as it was; refused: the hash of 2026-08-23 409 REQUEST_HASH_MISMATCH; another position than the recommended one 422 NOT_THE_RECOMMENDATION; a rejection with an action 422 NOT_FOR_A_REJECTION; a second first decision 409 SUPERSEDES_REQUIRED; one that supersedes the older decision 409 PREDECESSOR_NOT_HEAD
verify-vs04: V4.8  undecided_case        PASS    DEAL-002 at 2026-05-07 decided by choosing SUPPORT's position, PAUSE_DEAL_PUSH_UNTIL_TICKETS_RESOLVED; its outcome stays UNDECIDED, and 2026-05-05 stays PENDING; refused: an approval that chooses nothing 422 CHOICE_REQUIRED; an action nobody proposed 422 NOT_PROPOSED; one that supersedes another deal's decision 409 PREDECESSOR_NOT_ON_BRIEF; 2026-05-08, when nobody disagrees on it 404 SITUATION_NOT_FOUND
verify-vs04: V4.9  churn_brief_beside    PASS    churn brief e93c29cf of the CRITICAL assessment APPROVED beside DEAL-001 REJECTED; the situation's hash and 2 decisions are as they were, and so is the brief
verify-vs04: V4.10 append_only           PASS    UPDATE and DELETE on the stored situations and situation_decisions are refused by the database: the table is append-only
verify-vs04: V4.11 rows_written          PASS    since before the first request the row counts of 19 tables changed only by the assessment run's document_customer_links 11, risk_assessments 50, risk_briefs 3, risk_positions 15 and the decisions' brief_decisions 1, situation_decisions 3, situations 2
verify-vs04: V4.12 changed_data          PASS    one more ticket ingested: a decision on what was shown before 409 REQUEST_HASH_MISMATCH, 0 rows written; DEAL-001 has another hash and is PENDING
verify-vs04: V4.13 named_tests           PASS    34 passed: rules in a circle settle nothing in any order; Finance sees no ticket, stage, probability or amount; Support and Sales see no contract dates; a second calculation gives the date table on 455 days, and the service agrees on 27; the answer is read in one read-only snapshot; of four first decisions at once one is stored
verify-vs04: V4.14 earlier_slices        PASS    payload hashes e93c29cf, 08c99ced, a6240ac1; scripts/vs03_acceptance.py exited 0: 13 passed, 0 failed, 1 skipped; in it scripts/vs01_acceptance.py exited 0: 10 passed, 0 failed, 1 skipped, 1 operator; scripts/vs02_acceptance.py exited 0: 15 passed, 0 failed, 2 skipped
verify-vs04: V4.15 regression            SKIPPED not run; pass --with-tests
verify-vs04: 14 passed, 0 failed, 1 skipped
```

### The VS-04 checks

The checks are reported in this order. No expected value comes from the code that works the
situations out: each is written in the script from the plan and the documents, or read from the
entity routes or VS-01's assessment. The plan's §9 lists what must be true before the slice is done,
and the third column names the items each check proves. Item 9 is the screen, the War Room, which the
frontend's browser tests prove.

| Check | Name | §9 item | Passes when |
|---|---|---|---|
| V4.1 | `clean_dataset` | – | The empty acceptance database is at the one head, and ingesting `data/demo` loads 233 rows with `SUCCESS`; ingesting it again changes nothing (`NOOP`) |
| V4.2 | `date_table` | 2 | On the first and last day of each period in the plan's §2, and on the day before the first, the situations are the ones the plan names, with their rules, and the undecided one names the condition that does not hold |
| V4.3 | `meridian_textiles` | 1 | At 2026-09-18, DEAL-001 shows the three positions of the plan's §2, each resting on the records and words it cites, and names the rule that settled it |
| V4.4 | `citations` | 1 | On every date asked for, every citation leads to a field of a record the API serves or to the exact words in a document, and every position cites its own deal, its customer's tickets or a sentence of the contract |
| V4.5 | `reached_again` | 3 | From the positions, the risk band and the cited tickets, a reader holding the three rules and their documents reaches the same outcome as the one stated |
| V4.6 | `determinism` | 4 | Two requests for the same date return the same bytes, hashing each served payload gives the `payload_hash` beside it, and the assessment run changes no situation |
| V4.7 | `decisions` | 7 | DEAL-001 is approved and then rejected in its place; both decisions are shown in order; a changed hash, an action that is not the recommendation, an action with a rejection and a decision that does not follow the latest one are refused |
| V4.8 | `undecided_case` | 2, 7 | The undecided DEAL-002 is decided by choosing one of its positions; an approval without a choice, an action nobody proposed, a decision that replaces another deal's, and a date without a disagreement are refused |
| V4.9 | `churn_brief_beside` | 8 | VS-01's churn brief is shown beside DEAL-001, and its assessment has the same risk band and number of overdue tickets; deciding the brief changes neither the situation nor its decisions |
| V4.10 | `append_only` | 7 | The database refuses to change any column of a stored situation or decision, or to delete one |
| V4.11 | `rows_written` | 7 | From before the first request, only the assessment run and the recorded decisions changed the row count of any table |
| V4.12 | `changed_data` | 7 | After one more ticket is ingested, a decision on the situation as it was shown before is refused and writes nothing |
| V4.13 | `named_tests` | 2, 5, 6, 7 | A short fixed list of named tests passes. They prove what one run on the demo data cannot: rules in a circle settle nothing by accident, Finance and the other two functions see only their own fields, a second calculation agrees with the date table, the answer is read in one snapshot, and of four first decisions at once one is stored |
| V4.14 | `earlier_slices` | 8 | VS-01's three payload hashes are the recorded ones, and `scripts/vs03_acceptance.py`, which runs VS-01's and VS-02's commands, exits 0 |
| V4.15 | `regression` | – | Only with `--with-tests`: the full suite passes with nothing skipped, `app/` coverage is 100%, ruff and mypy report their baseline counts, the secret scan reports 0 and there is one head |

### VS-04 limitations

- **The date does not rewind records.** It decides which tickets are counted, whether a ticket was
  open and past its target, and whether notice can still be given on a contract. Deals and documents
  are those stored now, and so are the decisions, those on a churn brief included.
- **Three functions are asked, by fixed rules, and only about open deals.** What Support wants for a
  customer or a ticket is not shown. An empty list means that no two of the three want different
  things for the same deal, not that nobody else disagrees.
- **Silence is not agreement.** Support and Sales speak only about a deal in negotiation whose stage,
  amount, currency and probability are recorded, and Support about one such deal per customer, the
  first by id. Finance speaks only when the deal has an expected close date and the terms of a
  contract on file can be read. Nobody speaks about a deal whose customer is not known.
- **The last day to give notice is arithmetic, not legal advice.** It follows from the contract's
  stated effective date, term and notice period, and takes no account of a notice or an amendment
  that is not on file.
- **A rule cites fixed documents.** It gives the same reason and cites the same documents for every
  deal it settles. Some of those documents are about one customer, so on another customer's deal the
  reason may not hold.
- **The system does not solve an undecided case.** It recommends nothing, and the CEO approves one of
  the positions or rejects.
- **An approval is a record.** Nothing is carried out. The name on a decision is as typed, not
  verified, and there is no login, so anyone who can reach the API can record one.
- **A decision belongs to one date and its data.** It is not carried over to another date, or past a
  change to any record of the source system, another customer's included.
- **The churn brief stands apart.** It is shown only when the customer's risk was assessed for
  exactly this date and these records, and the assessment called for one. While Sales and Support
  are undecided about a deal, VS-01's assessment run is refused (`409 CONFLICT_UNRESOLVED`), so there
  is none. The decision on a brief and the decision on a situation can differ.
- **One source system at a time.** Records of another source system are never mixed in.
- **The demo data holds few cases.** From 2026-01-01 to 2027-03-31 only DEAL-001 and DEAL-002 are
  ever situations, and DEAL-002 only from 2026-05-05 to 2026-05-07. Other cases are tested with
  invented data.
- There is no list of past decisions across dates. A decision is seen again with its own situation.
- The two new tables, `situations` and `situation_decisions`, need their migration,
  `5d39d5ba6828`. Run `alembic upgrade head` on an older database before using the two routes.
- The War Room shows one date at a time, and a decision made in another window appears when the page
  reads the situations again.

---

## Troubleshooting

### Commands

| Symptom | Cause | Fix |
|---|---|---|
| `make: .venv/bin/pytest: No such file or directory` (or `.venv/bin/python`) | Every target runs the project virtualenv, which is not committed | `make install` |
| `verify_layer1: the Layer 1 API at http://localhost:8000 could not be reached (ConnectError)` | The stack is not running, or the API is on another port | `make docker-up`; otherwise `make verify-layer1 ARGS="--base-url http://host:port"` |
| `seed_demo: stale files: data/demo/...` | The committed dataset no longer matches the generator | `make seed` to rewrite it, then `make docker-build` — both images bake in `data/demo` |
| `ingest_demo: ConnectorConfigurationError: ...` and exit `2` | A bad `--source`, `--data-directory` or `--base-url`; no run was created | Correct the option. `--base-url` applies to the HTTP sources only, `--data-directory` to `csv_demo` only |
| `verify_layer1: invalid logging settings: APP_LOG_LEVEL must be one of ...` | `APP_LOG_LEVEL` or `LOG_FORMAT` is not a supported value | `APP_LOG_LEVEL` is a standard level name; `LOG_FORMAT` is `json` or `text` |

### The stack

| Symptom | Cause | Fix |
|---|---|---|
| `{"detail":"Not Found"}` from a documented route, or a `/api/v1/health` body with no `checks` | The `api` container is running an image built before that route existed | `make docker-build && make docker-up` |
| `GET /api/v1/health` → `503` with `"database": "unavailable"` | PostgreSQL is not reachable from the API | `docker compose ps` — wait for `ai-ceo-postgres` to be healthy; check `DATABASE_URL`/`POSTGRES_*` |
| `relation "customers" does not exist` | The database was never migrated — the API container does not migrate on startup | `make migrate`, or `docker compose exec api alembic upgrade head` |
| Compose fails to start a service with a port error | `5432`, `8000` or `8080` is already bound on the host | Stop the other process, or set `POSTGRES_PORT`/`APP_PORT` in `.env` |
| The database is empty again after a restart | `docker compose down -v` removed the `pgdata` volume | Use `make docker-down` (no `-v`); restore with `make migrate && make ingest-demo` |

### Ingestion and sources

| Symptom | Cause | Fix |
|---|---|---|
| A run of `odoo_mock` or `rest_mock` is `FAILED` with `error_summary: "connector health check failed; N entities skipped"` when started from the host | The committed `base_url` is `http://mock-source:8080`, which only resolves inside the compose network | `make ingest-demo ARGS="--source rest_mock --base-url http://localhost:8080"`. Through the API this does not arise: the API resolves the name inside the network |
| `POST /ingestion/runs` → `422 SOURCE_NOT_FOUND` | The `source` is not in `config/connectors/` | Use one of the names in `details.available_sources` |
| `POST /ingestion/runs` → `422 UNSUPPORTED_OPTION` for `dry_run` | Every Layer 1 run persists its results | Drop the option |
| `422 INVALID_REQUEST` with a `loc` of `["query","limit"]` | `limit` is outside 1–500 (`offset` outside 0–2147483647) | Use a page inside the documented bounds |
| A run is `PARTIAL_SUCCESS` and you expected `SUCCESS` | Records were rejected, or an entity or batch failed | `GET /api/v1/ingestion/runs/{run_id}/errors` — each row names the code, field and source id |
| A second run reports `NOOP` and inserts nothing | Ingestion reconciles on source identity; nothing changed | This is the expected idempotent result, not a failure |
| `deals.customer_id` is `NULL` while `customer_source_id` is set | The referenced customer is not in this source, so the reference stayed unresolved (an `UNRESOLVED_REFERENCE` warning) | Ingest the parent entity first, or accept it — the source key is preserved |
| `employees.organization_id` is always `NULL` | Known gap: the canonical Employee contract carries no organization source key | See [Known Limitations](#known-limitations) |

### Tests

| Symptom | Cause | Fix |
|---|---|---|
| `IntegrityError: duplicate key value violates unique constraint "uq_customers_source_identity"` during a test run | Two pytest sessions are sharing `<database>_test` | Never run two sessions with integration or end-to-end tests at once |
| `tests/integration` or `tests/e2e` fail to connect at session start | No reachable PostgreSQL | `make docker-up`. `pytest tests/unit tests/contract` needs no database at all |
| A test run drops and recreates a database | Expected: the harness recreates `<database>_test` once per session, and the H3 migration tests use a private `<database>_migrations_test` | The harness refuses any database name that does not end in `_test` |

---

## Known Limitations

**Layer 1 is a prototype**, built to demonstrate the connector subsystem end to end on one
machine. It is not production software, and the list below is deliberate scope, not a backlog of
defects. The per-area sections carry the detail: [CSV connector](#current-limitations),
[dataset](#dataset-limitations), [security](#security-limitations) and [API](#api-limitations).

**Scope**

- Layer 1 stops at the canonical relational contract. No knowledge graph, RAG, forecasting,
  multi-agent or human-action layer exists, and none is designed for here.
- No LLM is used anywhere. Every transformation is deterministic, configuration-driven code.

**Sources**

- The three connectors read local sources: committed CSV files and the C3 mock source. No live
  Odoo or third-party REST system is contacted, and no credential is exercised end to end. The
  Odoo and REST adapters implement the real connector contract against a deterministic local
  server, and the boundary is explicit — `odoo_mock` and `rest_mock` are named as mocks in their
  configuration, their source system and the API.
- Full sync only. No connector supports incremental sync, so every run re-reads the whole source;
  `ingestion_cursors` records progress but no connector consumes a cursor across runs.
- No deletes and no cross-source merging. A record removed at the source stays in the canonical
  tables, and the same real-world entity ingested from two sources remains two canonical records.
- CSV only for files: no Excel, and each fetch re-reads the file.

**Data and schema**

- The demo dataset is synthetic and small: 233 rows in all, of which the acceptance scenario
  ingests the 220 belonging to its five entity types. It is sized to be readable, not to show
  scale.
- The canonical vocabulary is narrow by design; richer source values are rejected until the D1
  configuration is extended.
- `employees.organization_id` stays `NULL`: the canonical Employee contract carries no
  organization source key (an open B1/B2 gap recorded in [Dataset limitations](#dataset-limitations)).

**Operations**

- No authentication or authorization. Anyone who can reach the API can start a run, so deploy it
  only on a trusted network.
- Runs are synchronous: `POST /ingestion/runs` holds the connection open for the whole run, with
  no cancellation and no server-side timeout. A run interrupted by a process crash stays
  `RUNNING`.
- Single process, single machine. Counters are per API worker and reset on restart, logs go to
  stderr with no shipping, and there is no Prometheus exposition, no CI pipeline and no
  horizontal scaling.
- Both Docker images bake in `data/demo`, so a regenerated dataset needs `make docker-build`.
- `PyYAML` is imported directly but reaches the environment through `uvicorn[standard]` rather
  than being declared in `pyproject.toml`.
- Known lint and type debt, deliberately left visible rather than silenced: with ruff 0.16.7 and
  mypy 2.3.1, `ruff check app/ tests/ scripts/` reports 69 findings and `mypy app/` reports 9
  errors. All are pre-existing and none changes ingestion behaviour.

See the Layer 1 Master Build Prompt (`CONTEXT/Layer1_Prompt/`) for the full scope definition.

---

## Project Source Documents

- `CONTEXT/INTRODUCTION/AI_CEO_Project_Proposal.pdf`
- `CONTEXT/Layer1_Prompt/AI_CEO_Layer_1_Master_Build_Prompt.pdf`
- `CONTEXT/AI_CEO_PROJECT_CONTEXT.md` — confirmed design decisions and task map
