# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

NOPHI (No PHI) is a secure **MCP (Model Context Protocol) gateway** that allows AI coding assistants (Cursor, GitHub Copilot) to safely query healthcare databases without exposing PHI. It acts as a three-layer redaction middleware between developer tools and target databases.

Built on the **full-stack-fastapi-template**: PostgreSQL (governance) + FastAPI + SQLModel + React + shadcn/ui + TanStack Query/Router + Vite + bun.

## Commands

### Running the app

```bash
# Start everything (db, backend, frontend) — the normal way to run the app
docker compose up -d

# Rebuild after code changes (frontend/backend Dockerfiles, pyproject.toml deps)
docker compose up -d --build

# View logs
docker compose logs -f backend
docker compose logs -f frontend
```

- Frontend: http://localhost:5173
- Backend API: http://localhost:8000
- API docs: http://localhost:8000/docs
- Adminer (DB): http://localhost:8080

### Backend dev tasks (local, no Docker needed)

```bash
# Linting and formatting
uv run ruff check backend/app        # check
uv run ruff check backend/app --fix  # auto-fix
uv run ruff format backend/app       # format

# Type checking
uv run mypy backend/app
uv run ty check backend/app

# Run all tests (must be run from backend/ directory)
cd backend && uv run pytest

# Run a single test
cd backend && uv run pytest tests/redaction/test_executor.py::test_name -v

# DB migrations (run against Docker DB)
cd backend && uv run alembic upgrade head
cd backend && uv run alembic revision --autogenerate -m "description"
```

### Frontend dev tasks (local, no Docker needed)

```bash
# Lint and format (biome with --write --unsafe — run after creating/editing components)
cd frontend && bun run lint

# Type check
cd frontend && bun run check-types    # or: bun run tsc --noEmit
```

### Client Generation

After changing backend API routes, regenerate the frontend client:

```bash
# Canonical method (requires running backend)
bash ./scripts/generate-client.sh

# Manual method
curl http://localhost:8000/api/v1/openapi.json -o frontend/openapi.json
cd frontend && bun run generate-client
```

### After editing `backend/pyproject.toml`

Must update `uv.lock` before Docker build:

```bash
docker run --rm -v $(pwd):/workspace -w /workspace python:3.10-slim bash -c "pip install uv -q && uv lock"
```

### Integration tests (redaction)

The redaction integration tests are parameterized to run against **MySQL, PostgreSQL, SQL Server (MSSQL), and Oracle Database** to ensure dialect compatibility.

The canonical way to run the full test suite (including all integration tests) is using the wrapper script from the project root:

```bash
# Tears down containers, rebuilds, seeds dummy data across all 4 databases, and runs pytest inside the backend container
bash scripts/test-local.sh
```

To run them manually on your host machine without the full rebuild process:

```bash
# 1. Ensure all database containers are running
docker compose up -d mysql db sqlserver oracle

# 2. Seed the dummy databases (run from backend/ directory)
cd backend
uv run python scripts/seed_dummy_db.py --uri "mysql+pymysql://root:nophi_test@localhost:3306/intake_db"
uv run python scripts/seed_dummy_db.py --uri "postgresql+psycopg://postgres:VwOGtqaanB48QQ5z1N_xgfT9GTqvsKq9mTiNn5q17L0@localhost:5432/intake_db"
uv run python scripts/seed_dummy_db.py --uri "mssql+pymssql://sa:Nophi_test_123!@localhost:1433/intake_db"
uv run python scripts/seed_dummy_db.py --uri "oracle+oracledb://nophi:nophi_test@localhost:1521/?service_name=FREEPDB1"

# 3. Run the tests
uv run pytest tests/redaction/ -v
```

Tests auto-skip for any database engine that is not reachable (probed via `SELECT 1` or `SELECT 1 FROM DUAL` for Oracle).

## Architecture

```
AI Client (Cursor/Copilot)
    ↓ MCP over HTTP
FastAPI MCP Gateway (/mcp)  ←→  Governance DB (PostgreSQL)
    ↓ redacted results
    ├── Layer 1: Rule-based   — exact (table, column) matching via sqlglot AST
    ├── Layer 2: Regex        — SSN, credit card, phone, email, DOB patterns
    └── Layer 3: ML model     — openai/privacy-filter (runs locally, Apache 2.0)
Target Databases (MySQL, PostgreSQL, MSSQL, Oracle, SQLite)
```

### Redaction Pipeline

`execute_and_redact()` in `executor.py` is the single entry point. It:

1. Validates SELECT-only SQL (allowlist + `INTO OUTFILE` check)
2. Uses **sqlglot** to statically parse the SQL AST and resolve each output column's origin to `{"table": "patients", "column": "ssn"}`, following aliases, CTEs, and subqueries
3. Executes via **SQLAlchemy Core** (`create_engine` + `text()`) — supports MySQL, PostgreSQL, MSSQL, Oracle, SQLite
4. Runs the three layers in sequence — each layer receives the output of the previous

**Layer 1** (`layer1.py`): Matches output columns against `RedactionRule` records using the sqlglot-resolved origin. When the table is known, uses exact `(table, column)` matching. When the table is unknown (UNION, `SELECT *`, functions like `UPPER()`), falls back to column-name-only matching.

**Layer 2** (`layer2.py`): Regex scan over all remaining string values. Catches SSN (dashed/dotted), Visa/MC/Amex, US phone, email, MM/DD/YYYY, YYYY-MM-DD dates.

**Layer 3** (`layer3.py`): `openai/privacy-filter` token classifier (128K context, 1.5B params sparse MoE, Apache 2.0). Catches names, addresses, and non-patterned PHI that escaped L1/L2. Loaded lazily on first use with a thread-safe singleton; falls back silently if `transformers` is not installed.

The result includes `redacted_count` (total across all layers) and `redacted_by: {l1_rules, l2_regex, l3_model}` for per-layer visibility.

### Known Redaction Gaps

Documented in `backend/tests/redaction/test_redaction_gaps.py`:

- `UPPER(first_name) AS fname` — L1 misses (no column origin for functions), L2 misses (no name regex), L3 misses for single all-caps names without context
- `SUBSTR(ssn, 1, 5)` — partial PHI; L2 regex requires a complete pattern, L3 does not recognise truncated numbers (Note: `SUBSTR` is used for MySQL/Postgres/Oracle, `SUBSTRING` for MSSQL)
- Bare 9-digit SSN without separators (`123456789`) — not matched by L2 regex
- The correct fix for any structural gap is to add a `RedactionRule` for the column in question

### Key Files

- `backend/app/main.py` — FastAPI app entry; mounts MCP at `/mcp`
- `backend/app/mcp_server.py` — FastMCP server with `list_databases` and `execute_query` tools
- `backend/app/redaction/executor.py` — `execute_and_redact()`: SQL validation, sqlglot origin resolution, SQLAlchemy execution, layer orchestration
- `backend/app/redaction/layer1.py` — rule-based redaction
- `backend/app/redaction/layer2.py` — regex-based PHI scan
- `backend/app/redaction/layer3.py` — ML-based PHI detection
- `backend/app/core/crypto.py` — Fernet encryption/decryption for database passwords at rest
- `backend/app/api/routes/databases.py` — CRUD for TargetDatabase
- `backend/app/api/routes/rules.py` — CRUD for RedactionRule
- `backend/app/api/routes/query.py` — POST `/query` endpoint

### Models

SQLModel **tables**: `TargetDatabase`, `RedactionRule`

Plain SQLModel **classes** (not tables): `QueryRequest`, `QueryResult`, `RedactionBreakdown`

Database passwords are stored Fernet-encrypted in `TargetDatabase.password`. `encrypt_password` / `decrypt_password` in `app/core/crypto.py` are the only two functions that touch the key. Plaintext passwords exist only in memory at connection time.

## Coding Standards

### Backend (ruff + mypy)

- **Unused FastAPI dependency params**: prefix with `_` to satisfy `ARG001`.
  ```python
  # Wrong — ruff ARG001 error
  def route(current_user: CurrentUser):
  # Correct
  def route(_current_user: CurrentUser):
  ```
- Ruff config is in `backend/pyproject.toml`. Always run `uv run ruff check backend/app` before committing.
- Pre-commit hooks enforce ruff, mypy, ty, and client generation automatically.

### Frontend (biome)

- Run `cd frontend && bun run lint` after creating or editing any component — biome auto-fixes formatting in-place.
- **Zod v4 number fields**: `z.coerce.number()` infers `unknown` input in Zod v4, breaking `zodResolver` type inference. Use `z.number()` instead and wire up the input manually:
  ```tsx
  // Wrong in Zod v4
  port: z.coerce.number().int().min(1).max(65535)

  // Correct
  port: z.number().int().min(1).max(65535)
  // ... then in the FormField render:
  <Input
    type="number"
    {...field}
    onChange={(e) => field.onChange(e.target.valueAsNumber)}
  />
  ```
- Frontend client (`src/client/`) is auto-generated — never edit it directly.

## Development Workflow

- **Everything runs in Docker**: `docker compose up -d` starts the full stack (db + backend + frontend)
- Local tools (`uv`, `bun`) are only for dev tasks: linting, type-checking, test runs, client generation — not for running the app
- After editing backend or frontend source files, rebuild the affected service: `docker compose up -d --build backend` or `docker compose up -d --build frontend`
- The `.env` file is gitignored — copy `.env.example` and fill in secrets
- Email addresses in `.env` must use valid TLDs (`.local` is invalid per RFC; use `.dev` or `.io`)

## MCP Server

The MCP gateway is mounted at `/mcp` using `mcp.streamable_http_app()`. Tools use lazy imports inside function bodies to avoid circular imports at module load time. The `execute_query` tool enforces SELECT-only SQL and passes results through all three redaction layers.
