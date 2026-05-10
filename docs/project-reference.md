# NOPHI Project Reference

Complete technical reference for the NOPHI codebase. Intended for onboarding, hand-off, and AI agent context.

---

## What is NOPHI?

NOPHI (No PHI) is a **secure MCP (Model Context Protocol) gateway** for healthcare databases. It sits between AI coding assistants (Cursor, GitHub Copilot) and target databases, intercepting every SQL query and redacting PHI from results before they reach the AI model.

**Core guarantee**: An AI assistant using NOPHI can query a patient database and receive results with names, SSNs, dates of birth, and other PHI replaced with `[REDACTED]` — the raw data never leaves the server.

---

## Architecture Overview

```
AI Client (Cursor / GitHub Copilot / Claude)
    │
    │  MCP over HTTP  (Streamable HTTP transport)
    ▼
┌─────────────────────────────────────────────┐
│  FastAPI MCP Gateway  —  /mcp               │
│                                             │
│  Tools:                                     │
│    list_databases()  →  returns DB names    │
│    execute_query()   →  runs SQL, redacts   │
│                                             │
│  Governance DB  (PostgreSQL or SQLite)      │
│    TargetDatabase rows  (encrypted creds)   │
│    RedactionRule rows   (PHI column map)    │
└──────────────┬──────────────────────────────┘
               │  SQLAlchemy (dialect-aware)
               ▼
   ┌───────────────────────┐
   │   Target Databases    │
   │  MySQL / PostgreSQL   │
   │  MSSQL / Oracle       │
   │  SQLite               │
   └───────────────────────┘
```

### Three-Layer Redaction Pipeline

Every query result passes through three sequential layers. Each layer receives the output of the previous.

| Layer | File | Mechanism | Catches |
|---|---|---|---|
| L1 | `layer1.py` | sqlglot AST column-origin matching against `RedactionRule` rows | Known PHI columns by exact `(table, column)` |
| L2 | `layer2.py` | Regex patterns | SSN, credit card, US phone, email, MM/DD/YYYY, YYYY-MM-DD |
| L3 | `layer3.py` | `openai/privacy-filter` ML model (1.5B param sparse MoE, Apache 2.0) | Names, addresses, non-patterned PHI |

The response includes `redacted_count` (total) and `redacted_by: {l1_rules, l2_regex, l3_model}` per layer.

**Known gaps** (by design — add RedactionRules to cover):
- `UPPER(first_name)` — L1 loses column origin through SQL functions
- `SUBSTR(ssn, 1, 5)` — L2 pattern requires complete SSN; L3 doesn't recognise truncated numbers
- Bare 9-digit SSN without separators

---

## Deployment Modes

### Full-Stack Mode (Docker)

The default mode. All services run in Docker Compose.

| Service | Image | Port |
|---|---|---|
| `db` | postgres:18 | 5432 |
| `backend` | custom Dockerfile | 8000 |
| `frontend` | custom Dockerfile | 5173 |
| `adminer` | adminer | 8080 |
| `mysql` | mysql:8.4 | 3306 |
| `sqlserver` | mssql/server:2022 | 1433 |
| `oracle` | gvenzl/oracle-free:slim | 1521 |

Governance DB: **PostgreSQL** (`db` service). Managed by **Alembic** migrations. User accounts required (`FIRST_SUPERUSER`). JWT auth on the MCP endpoint.

### Local Mode (No Docker, No UI)

Designed for individual developers who want to run NOPHI on their laptop without Docker or a React UI. Configuration is entirely file-based.

| Component | Local mode |
|---|---|
| Governance DB | **SQLite** (`nophi.db` by default) |
| Schema creation | `SQLModel.metadata.create_all()` — no Alembic |
| Config | `nophi.yaml` (databases + redaction rules) |
| Encryption key | Auto-generated, saved to `.nophi-key` (chmod 600) |
| MCP auth | **None** — `MCPAuthMiddleware` passes all requests |
| User accounts | Optional (`FIRST_SUPERUSER` env var) |

**Start command:**
```bash
cd backend
LOCAL_MODE=true uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

**MCP client config** (e.g. Cursor `mcp.json`):
```json
{
  "mcpServers": {
    "nophi": {
      "url": "http://localhost:8000/mcp"
    }
  }
}
```

---

## Local Mode — Technical Details

### Startup Bootstrap (`_bootstrap_local` in `main.py`)

On startup with `LOCAL_MODE=true`, the FastAPI lifespan calls `_bootstrap_local()`:

1. **Encryption key**: If `DB_ENCRYPTION_KEY` env var is empty, load from `.nophi-key` or generate a new Fernet key and write it (chmod 600). If `DB_ENCRYPTION_KEY` is already set (e.g. in tests), the file is skipped entirely.
2. **Database schema**: `SQLModel.metadata.create_all(engine)` runs at import time in `db.py` — all tables created automatically.
3. **Config seeding**: If `nophi.yaml` exists, `seed_from_config()` upserts `TargetDatabase` and `RedactionRule` rows. Idempotent — safe to restart.

### `nophi.yaml` Format

```yaml
databases:
  - name: My SQL Server        # display name (used in redaction rules)
    db_type: mssql             # mysql | postgresql | mssql | oracle | sqlite
    host: sqlserver.corp.com
    port: 1433
    database: MyDatabase
    auth_type: stored          # stored (default) | windows_integrated
    username: nophi_ro
    password: "${MY_DB_PASSWORD}"   # ${ENV_VAR} interpolation supported

redaction_rules:
  - database: My SQL Server    # must match a database name above
    table: Patients
    column: SSN
    phi_type: SSN              # SSN | NAME | DOB | EMAIL | PHONE | PHI (generic)
```

`${ENV_VAR}` placeholders are resolved against environment variables at startup. If the variable is not set, the placeholder is left as-is.

Default ports used when `port` is omitted: mysql=3306, postgresql=5432, mssql=1433, oracle=1521, sqlite=0.

### Config Settings (`app/core/config.py`)

| Setting | Default | Description |
|---|---|---|
| `LOCAL_MODE` | `false` | Enables local mode |
| `LOCAL_DB_PATH` | `nophi.db` | SQLite file path |
| `LOCAL_CONFIG_FILE` | `nophi.yaml` | Config file path |
| `DB_ENCRYPTION_KEY` | `""` | Empty = auto-generated in local mode |
| `FIRST_SUPERUSER` | `None` | Optional; creates admin user if set |
| `FIRST_SUPERUSER_PASSWORD` | `None` | Required if `FIRST_SUPERUSER` is set |

In local mode, `_enforce_non_default_secrets` validation is skipped — PostgreSQL credentials and secret keys are not required.

---

## Database Authentication Types

`TargetDatabase.auth_type` (added in Alembic revision `b3c7e9f12a45`):

### `stored` (default)
Username and password stored in the governance DB. Password is Fernet-encrypted at rest using `DB_ENCRYPTION_KEY`. Decrypted in memory at query time only.

Applies to: MySQL, PostgreSQL, MSSQL, Oracle, SQLite.

### `windows_integrated`
Trusted Connection — NOPHI uses the OS process identity (Kerberos/NTLM). No username or password is stored. Requires NOPHI to run on a Windows domain-joined host.

Applies to: MSSQL only.

SQLAlchemy URL built as:
```python
URL.create(
    drivername="mssql+pymssql",
    host=db.host, port=db.port, database=db.database_name,
    query={"trusted_connection": "yes"},
)
```

The readonly credential check (`credential_check.py`) is skipped for `windows_integrated` — it cannot test with alternate credentials.

---

## Data Models

### `TargetDatabase` (governance DB table)

| Field | Type | Notes |
|---|---|---|
| `id` | UUID | Primary key |
| `name` | str | Display name; unique |
| `db_type` | str | `mysql` \| `postgresql` \| `mssql` \| `oracle` \| `sqlite` |
| `auth_type` | str | `stored` \| `windows_integrated` |
| `host` | str | Hostname or IP |
| `port` | int | TCP port |
| `database_name` | str | Database / schema name |
| `username` | str \| None | Nullable for windows_integrated |
| `password` | str \| None | Fernet-encrypted; nullable for windows_integrated |
| `description` | str \| None | Free-text |
| `is_active` | bool | Soft-disable flag |

### `RedactionRule` (governance DB table)

| Field | Type | Notes |
|---|---|---|
| `id` | UUID | Primary key |
| `database_id` | UUID | FK → TargetDatabase |
| `table_name` | str | Exact table name (case-sensitive for some DBs) |
| `column_name` | str | Exact column name |
| `phi_type` | str | `SSN`, `NAME`, `DOB`, `EMAIL`, `PHONE`, `PHI` |
| `is_active` | bool | Soft-disable flag |

---

## Key Files Reference

```
backend/
├── app/
│   ├── main.py                    # FastAPI app; _bootstrap_local() lifespan
│   ├── mcp_server.py              # FastMCP: list_databases, execute_query
│   ├── models.py                  # SQLModel table + schema classes
│   ├── api/
│   │   └── routes/
│   │       ├── databases.py       # CRUD for TargetDatabase
│   │       ├── rules.py           # CRUD for RedactionRule
│   │       └── query.py           # POST /query endpoint
│   ├── core/
│   │   ├── config.py              # Pydantic Settings; LOCAL_MODE handling
│   │   ├── db.py                  # SQLAlchemy engine; init_db superuser creation
│   │   ├── crypto.py              # Fernet encrypt_password / decrypt_password
│   │   ├── local_config.py        # load_or_create_encryption_key; seed_from_config
│   │   └── mcp_auth.py            # JWT middleware; bypassed in local mode
│   └── redaction/
│       ├── executor.py            # execute_and_redact(); _build_engine()
│       ├── layer1.py              # Rule-based (RedactionRule lookup)
│       ├── layer2.py              # Regex PHI patterns
│       └── layer3.py              # ML privacy-filter model
├── alembic/versions/
│   └── b3c7e9f12a45_*.py         # Adds auth_type; makes username/password nullable
├── scripts/
│   ├── seed_dummy_db.py           # Seeds intake_db with patients/claims tables + view + function
│   ├── tests-start.sh             # Docker: seed all 4 DBs → run pytest
│   └── test.sh                    # coverage run -m pytest tests/
├── tests/
│   ├── conftest.py                # db fixture (init_db); client; superuser headers
│   ├── api/routes/
│   │   ├── test_databases.py      # TargetDatabase CRUD + auth_type tests
│   │   └── test_rules.py          # RedactionRule CRUD tests
│   ├── redaction/
│   │   ├── conftest.py            # target_db fixture; DATABASES dict; auto-skip unreachable
│   │   ├── test_executor.py       # Integration: execute_and_redact against real DBs
│   │   ├── test_executor_internals.py  # Unit: _build_engine, windows_integrated
│   │   ├── test_layer1.py         # Unit: rule-based redaction logic
│   │   ├── test_layer2.py         # Unit: regex patterns
│   │   ├── test_layer3.py         # Unit: ML model
│   │   ├── test_redaction_gaps.py # Documents known gaps (integration)
│   │   ├── test_schema_tools.py   # list_databases / execute_query MCP tools (integration)
│   │   ├── test_select_enforcement.py  # Unit: SELECT-only validation
│   │   └── test_windows_auth.py   # Conditional integration: windows_integrated MSSQL
│   └── core/
│       ├── test_credential_check.py     # Unit + integration: readonly check
│       └── test_credential_check_integration.py
└── nophi.yaml.example             # Copy to nophi.yaml for local mode

scripts/  (project root)
├── test-local.sh                  # Full Docker rebuild + test run
└── test-local-mode.sh             # Local mode: Docker target DBs + host pytest
```

---

## Test Scripts

### `scripts/test-local.sh` — Full Docker test run
1. `docker compose down -v` — tear down all containers and volumes
2. `docker compose build` — rebuild images from scratch
3. `docker compose up -d` — start all services
4. Inside the backend container: seed 4 target DBs → run `coverage run -m pytest tests/`

Use this to validate the full Docker stack after schema changes, Dockerfile edits, or dependency changes.

### `scripts/test-local-mode.sh` — Local mode test run
1. `docker compose up -d db mysql sqlserver oracle` — start only the 4 target DB containers
2. Wait for health checks to pass (120s timeout, non-fatal)
3. Seed all 4 DBs via `localhost` ports using `uv run python scripts/seed_dummy_db.py`
4. Run `uv run coverage run -m pytest tests/` with env vars:
   - `LOCAL_MODE=true`
   - `LOCAL_DB_PATH=nophi_test_local.db` (SQLite, deleted on exit)
   - `DB_ENCRYPTION_KEY=<generated Fernet key>`
   - `FIRST_SUPERUSER`, `FIRST_SUPERUSER_PASSWORD` (for API test auth)
   - `TEST_*_HOST=127.0.0.1` (so conftest.py finds Docker DBs on localhost)
5. On exit: stop containers, delete SQLite test DB

Use this to validate local mode behaviour — the governance DB is SQLite, the backend runs on the host, target DBs are Docker.

---

## Environment Variables

### Required in full-stack mode (set in `.env`)

| Variable | Example |
|---|---|
| `POSTGRES_SERVER` | `db` |
| `POSTGRES_PORT` | `5432` |
| `POSTGRES_USER` | `postgres` |
| `POSTGRES_PASSWORD` | *(secret)* |
| `POSTGRES_DB` | `app` |
| `SECRET_KEY` | *(32-byte random)* |
| `FIRST_SUPERUSER` | `admin@example.dev` |
| `FIRST_SUPERUSER_PASSWORD` | *(secret)* |
| `DB_ENCRYPTION_KEY` | *(Fernet key)* |

Generate a Fernet key:
```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

### Local mode only

| Variable | Default | Notes |
|---|---|---|
| `LOCAL_MODE` | `false` | Set to `true` |
| `LOCAL_DB_PATH` | `nophi.db` | SQLite file path |
| `LOCAL_CONFIG_FILE` | `nophi.yaml` | Config file path |
| `DB_ENCRYPTION_KEY` | `""` | Leave empty to auto-generate |

### Optional / feature flags

| Variable | Default | Notes |
|---|---|---|
| `ENFORCE_DB_READONLY_CHECK` | `false` | Verify credentials are read-only on DB create/update |
| `ENFORCE_RULE_SCHEMA_CHECK` | `false` | Verify table/column exist on rule create/update |
| `SENTRY_DSN` | `""` | Sentry error reporting (non-local environments) |

### Test environment variables

| Variable | Default | Notes |
|---|---|---|
| `TEST_MYSQL_HOST` | `mysql` | Override for local runs (`127.0.0.1`) |
| `TEST_POSTGRES_HOST` | `db` | Override for local runs (`127.0.0.1`) |
| `TEST_MSSQL_HOST` | `sqlserver` | Override for local runs (`127.0.0.1`) |
| `TEST_ORACLE_HOST` | `oracle` | Override for local runs (`127.0.0.1`) |
| `NOPHI_TEST_MSSQL_WINDOWS_AUTH_HOST` | *(unset)* | Enables windows_integrated integration tests |

---

## Adding a New Database Type

1. Add the dialect to `_DEFAULT_PORTS` in `local_config.py`
2. Add the `_build_engine` branch in `executor.py`
3. Extend `seed_dummy_db.py` with dialect-specific DDL
4. Add the new DB to `DATABASES` in `tests/redaction/conftest.py`
5. Add the container to `compose.override.yml` with a port mapping
6. Add the seed call to `backend/scripts/tests-start.sh` (Docker mode) and `scripts/test-local-mode.sh` (local mode)

---

## Security Notes

- **Plaintext passwords never persisted.** All target DB passwords are Fernet-encrypted before writing to the governance DB and decrypted in memory at query time only.
- **SELECT enforcement.** `executor.py` validates SQL using an allowlist (`SELECT`, `WITH`, `EXPLAIN`, `SHOW`, `DESCRIBE`) plus a hard block on any `INTO` clause. Validated before query execution.
- **Local mode is not network-safe.** MCP auth is disabled. Run on localhost only; do not expose port 8000 to a network.
- **`.nophi-key`** is written with `chmod 600` (owner read/write only). Add it to `.gitignore`.
- **Windows Integrated Auth** uses OS-level Kerberos/NTLM — no credentials stored in NOPHI at all for those connections.
