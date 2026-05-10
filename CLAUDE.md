# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

NOPHI (No PHI) is a secure **MCP (Model Context Protocol) gateway** that allows AI coding assistants (Cursor, GitHub Copilot) to safely query healthcare databases without exposing PHI. It acts as a three-layer redaction middleware between developer tools and target databases.

Built on the **full-stack-fastapi-template**: PostgreSQL (governance) + FastAPI + SQLModel + React + shadcn/ui + TanStack Query/Router + Vite + bun.

**Two deployment modes:**
- **Full-stack mode** (default): Docker compose — PostgreSQL governance DB + FastAPI backend + React frontend
- **Local mode**: No Docker, no UI — backend runs on the host, SQLite as governance DB, databases configured via `nophi.yaml`

## Commands

### Running the app (full-stack Docker mode)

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

### Running the app (local mode — no Docker, no UI)

```bash
# Copy and edit the config file
cp backend/nophi.yaml.example nophi.yaml
# Edit nophi.yaml to add your databases and redaction rules

# Start the MCP server
cd backend
LOCAL_MODE=true uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

On first start NOPHI auto-generates a Fernet encryption key and saves it to `.nophi-key` (chmod 600). The `nophi.yaml` is read and upserted into the SQLite governance DB (`nophi.db`). Point your MCP client at `http://localhost:8000/mcp` — no authentication required in local mode.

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

# DB migrations (run against Docker DB — not needed in local mode)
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

### Running the full test suite

**Docker mode** — tears down stale containers, rebuilds from scratch, seeds all 4 target DBs, runs pytest inside the backend container:

```bash
bash scripts/test-local.sh
```

**Local mode** — starts only the 4 target DB containers in Docker, seeds them via localhost ports, runs pytest on the host with `LOCAL_MODE=true` and SQLite governance DB:

```bash
bash scripts/test-local-mode.sh
```

Do NOT run `uv run pytest` directly from the host for integration tests against the Docker-mode stack — it skips the rebuild and may use stale seed data. The only exception is pure unit tests that don't touch any database:

```bash
# Unit tests only (no database required) — run from backend/ directory
cd backend && uv run pytest tests/core/ tests/redaction/test_select_enforcement.py tests/redaction/test_layer1.py tests/redaction/test_layer2.py tests/redaction/test_layer3.py tests/redaction/test_executor_internals.py -v
```

The integration tests (`test_executor.py`, `test_redaction_gaps.py`, `test_schema_tools.py`, `test_credential_check_integration.py`) require the seeded target databases.

Tests auto-skip for any database engine that is not reachable (probed via `SELECT 1` or `SELECT 1 FROM DUAL` for Oracle).

## Architecture

```
AI Client (Cursor/Copilot)
    ↓ MCP over HTTP
FastAPI MCP Gateway (/mcp)  ←→  Governance DB (PostgreSQL OR SQLite in local mode)
    ↓ redacted results
    ├── Layer 1: Rule-based   — exact (table, column) matching via sqlglot AST
    ├── Layer 2: Regex        — SSN, credit card, phone, email, DOB patterns
    └── Layer 3: ML model     — openai/privacy-filter (runs locally, Apache 2.0)
Target Databases (MySQL, PostgreSQL, MSSQL, Oracle, SQLite)
```

### Deployment modes

| | Full-stack mode | Local mode |
|---|---|---|
| Governance DB | PostgreSQL (Docker) | SQLite (`nophi.db`) |
| DB config | REST API + React UI | `nophi.yaml` |
| Encryption key | `DB_ENCRYPTION_KEY` env var | Auto-generated `.nophi-key` |
| MCP auth | JWT bearer token | None (open, loopback-only) |
| Alembic migrations | Required | Not used (`create_all`) |
| User accounts | Yes (`FIRST_SUPERUSER`) | Not required |

### Local-mode environment variables

| Variable | Default | Purpose |
|---|---|---|
| `LOCAL_MODE` | `false` | Enable local mode (SQLite governance, nophi.yaml config) |
| `LOCAL_CONFIG_FILE` | `nophi.yaml` | Path to the YAML config |
| `LOCAL_DB_PATH` | `nophi.db` | Path to the SQLite governance DB |
| `NOPHI_PREWARM_L3` | `false` | Load the L3 model at startup (~1.5GB download on first run, ~10s load on subsequent runs). Avoids first-query latency at the cost of slower startup |
| `NOPHI_DISABLE_L3` | `false` | Skip the L3 ML layer entirely (useful for offline / air-gapped environments). L1+L2 still run |
| `NOPHI_AUDIT` | `true` | Append an entry to `~/.nophi/audit-YYYY-MM-DD.log` for every query |
| `NOPHI_AUDIT_LOG` | `~/.nophi/` | Override the audit log directory or full file path |

### Redaction Pipeline

`execute_and_redact()` in `executor.py` is the single entry point. It:

1. Validates SELECT-only SQL (allowlist + blocks any `INTO` clause — covers OUTFILE/DUMPFILE and MSSQL `SELECT INTO #temp`)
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

- `backend/app/main.py` — FastAPI app entry; mounts MCP at `/mcp`; `_bootstrap_local()` runs on startup in local mode
- `backend/app/mcp_server.py` — FastMCP server with `list_databases` and `execute_query` tools
- `backend/app/redaction/executor.py` — `execute_and_redact()`: SQL validation, sqlglot origin resolution, SQLAlchemy execution, layer orchestration
- `backend/app/redaction/layer1.py` — rule-based redaction
- `backend/app/redaction/layer2.py` — regex-based PHI scan
- `backend/app/redaction/layer3.py` — ML-based PHI detection
- `backend/app/core/crypto.py` — Fernet encryption/decryption for database passwords at rest
- `backend/app/core/local_config.py` — `load_or_create_encryption_key()` + `seed_from_config()` for local mode bootstrap
- `backend/app/core/mcp_auth.py` — JWT middleware; bypassed entirely in local mode
- `backend/app/api/routes/databases.py` — CRUD for TargetDatabase
- `backend/app/api/routes/rules.py` — CRUD for RedactionRule
- `backend/app/api/routes/query.py` — POST `/query` endpoint
- `backend/nophi.yaml.example` — example local mode config (copy to `nophi.yaml`)
- `scripts/test-local-mode.sh` — test runner for local mode (Docker target DBs, SQLite governance)

### Models

SQLModel **tables**: `TargetDatabase`, `RedactionRule`

Plain SQLModel **classes** (not tables): `QueryRequest`, `QueryResult`, `RedactionBreakdown`

**`TargetDatabase` key fields:**
- `auth_type: str` — `"stored"` (default) or `"windows_integrated"` (MSSQL Trusted Connection / Kerberos)
- `username: str | None` — nullable; not used when `auth_type == "windows_integrated"`
- `password: str | None` — Fernet-encrypted at rest; nullable for windows_integrated

Database passwords are stored Fernet-encrypted in `TargetDatabase.password`. `encrypt_password` / `decrypt_password` in `app/core/crypto.py` are the only two functions that touch the key. Plaintext passwords exist only in memory at connection time.

### Database Authentication Types

`TargetDatabase.auth_type` controls how NOPHI connects to the target database:

- **`stored`** (default): Username + password stored Fernet-encrypted in the governance DB. All database types supported.
- **`windows_integrated`**: Trusted Connection using the OS process identity (Kerberos/NTLM). MSSQL only. No username or password stored. NOPHI must run on a domain-joined host.

The `_build_engine()` function in `executor.py` handles both paths. The readonly-check in `credential_check.py` is skipped for `windows_integrated` (cannot test with different credentials).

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

- **Full-stack**: `docker compose up -d` starts the full stack (db + backend + frontend)
- **Local mode**: `LOCAL_MODE=true uv run uvicorn app.main:app` — no Docker, no UI, config from `nophi.yaml`
- Local tools (`uv`, `bun`) are for dev tasks: linting, type-checking, test runs, client generation
- After editing backend or frontend source files in Docker mode, rebuild: `docker compose up -d --build backend`
- The `.env` file is gitignored — copy `.env.example` and fill in secrets
- Email addresses in `.env` must use valid TLDs (`.local` is invalid per RFC; use `.dev` or `.io`)
- Alembic migrations apply only to the PostgreSQL governance DB (full-stack mode). Local mode uses `SQLModel.metadata.create_all()` instead and does not run Alembic.

## MCP Server

The MCP gateway is mounted at `/mcp` using `mcp.streamable_http_app()`. Tools use lazy imports inside function bodies to avoid circular imports at module load time. The `execute_query` tool enforces SELECT-only SQL and passes results through all three redaction layers.

In **local mode**, `MCPAuthMiddleware` passes all requests through without JWT validation — the server is intended to run on localhost and is not exposed to the network.
