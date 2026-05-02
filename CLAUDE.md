# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

NOPHI (No PHI) is a secure **MCP (Model Context Protocol) gateway** that allows AI coding assistants (Cursor, GitHub Copilot) to safely query healthcare databases without exposing PHI. It acts as a two-layer redaction middleware between developer tools and MySQL databases.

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

# Run tests
cd backend && uv run pytest

# Run a single test
cd backend && uv run pytest app/tests/path/to/test_file.py::test_name -v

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

## Architecture

```
AI Client (Cursor/Copilot)
    ↓ MCP over HTTP
FastAPI MCP Gateway (/mcp)  ←→  Governance DB (PostgreSQL)
    ↓ redacted results
    ├── Layer 1: Rule-based (column-level rules, PyMySQL metadata lineage)
    └── Layer 2: Regex catch-all (SSN, credit card, phone, email, DOB)
Target MySQL Databases
```

### Key Files

- `backend/app/main.py` — FastAPI app entry; mounts MCP at `/mcp`
- `backend/app/mcp_server.py` — FastMCP server with `list_databases` and `execute_query` tools
- `backend/app/redaction/layer1.py` — rule-based redaction via `cursor._result.fields` metadata lineage
- `backend/app/redaction/layer2.py` — regex-based PHI scan on all string values
- `backend/app/redaction/executor.py` — `execute_and_redact()` orchestrates both layers, enforces SELECT-only
- `backend/app/api/routes/databases.py` — CRUD for TargetDatabase (MySQL connections)
- `backend/app/api/routes/rules.py` — CRUD for RedactionRule (column → PHI type mappings)
- `backend/app/api/routes/query.py` — POST `/query` endpoint
- `frontend/src/routes/_layout/databases.tsx` — Databases management page
- `frontend/src/routes/_layout/rules.tsx` — Redaction Rules management page
- `frontend/src/routes/_layout/query.tsx` — SQL Query playground

### Models

`TargetDatabase` and `RedactionRule` are SQLModel tables in `backend/app/models.py`. `QueryRequest` and `QueryResult` are plain SQLModel classes (not tables).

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

The MCP gateway is mounted at `/mcp` using `mcp.streamable_http_app()`. Tools use lazy imports inside function bodies to avoid circular imports at module load time. The `execute_query` tool enforces SELECT-only SQL and passes results through both redaction layers.
