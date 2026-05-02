# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

NOPHI (No PHI) is a secure **MCP (Model Context Protocol) gateway** that allows AI coding assistants (Cursor, GitHub Copilot) to safely query healthcare/claims databases without exposing Protected Health Information. It acts as a redaction middleware between developer tools and production MySQL databases.

## Planned Commands

Once initialized, the project will use:

```bash
# Python environment
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# Run the FastAPI server
uvicorn app.main:app --reload

# Run tests
pytest

# Local databases
docker compose up -d

# Synthetic data generation
python scripts/seed_data.py
```

## Architecture

The system is a **three-tier pipeline**:

```
AI Client (Cursor/Copilot)
    ↓ HTTPS + API key
FastAPI MCP Gateway  ←→  Governance DB (PostgreSQL)
    ↓ redacted results
    ↓─── Layer 1: Deterministic redaction (column-level rules from Governance DB)
    ↓─── Layer 2: ML redaction (HuggingFace Privacy Filter, runs locally/GPU)
Target MySQL Databases (3 schemas below)
```

### Target Databases (MySQL)

Three mock healthcare databases used for development and testing:

- **Intake_Gateway_DB** — raw EDI staging, claim intake; PHI targets: names, DOB, address, SSN
- **Core_Adjudication_DB** — claims logic, adjudication state, stored procedures; PHI targets: member IDs, claim IDs, NPIs
- **Finance_Ledger_DB** — AR mapping, payments, adjustments; PHI targets: tax IDs, account numbers

### Governance Database (PostgreSQL)

Stores redaction configuration and schema metadata:

- `Target_Databases` — connection strings and secrets
- `Data_Dictionary` — cached schema metadata (populated by nightly discovery job)
- `Redaction_Rules` — column-level PHI markers (managed via Admin UI)

### MCP Tools Exposed

- `execute_query(sql, database)` — executes arbitrary SQL and returns redacted results (primary tool)
- `search_sproc_logic()` — returns sanitized stored procedure definitions
- `get_masked_data_sample()` — returns schema + mock rows with PHI redacted

Raw SQL execution is intentionally allowed to support dynamic data analysis that predefined tools cannot cover. The redaction pipeline (not query restriction) is the security boundary.

### Redaction Pipeline

Every query result — regardless of source tool — passes through both layers before being returned to the client. The pipeline is synchronous and fail-closed: if either layer errors, the request is rejected rather than returning potentially unredacted data.

**Layer 1 — Deterministic (rule-based)**:
- Uses PyMySQL's `cursor._result.fields` for metadata lineage — identifies the true source table/column for every result column, even through aliases, JOINs, and CTEs
- Looks up matching rows in `Redaction_Rules` and replaces PHI column values with `[REDACTED]`
- Supports multiple databases; currently targets MySQL, designed to be DB-agnostic via driver abstraction
- Redis caches `Redaction_Rules` lookups to avoid Governance DB round-trips on every query

**Layer 2 — ML catch-all (Privacy Filter)**:
- OpenAI Privacy Filter token classifier (~50M active params from 1.5B total)
- Runs locally/on-GPU — data never leaves the environment before this step
- Scans all string values in the Layer 1 output for residual PHI (free-text fields, unexpected data in unclassified columns)
- Any token classified as PII is replaced with `[REDACTED]`

### Authentication

Pass-through auth: the gateway forwards the developer's own database credentials so their existing DB permissions are enforced. Supports OAuth2/Entra ID, HashiCorp Vault (optional), or infrastructure proxy (Teleport).

## Key Design Constraints

- The Privacy Filter **must run locally** — data never reaches cloud inference endpoints before redaction
- **Redaction is the security boundary**, not query restriction — raw SQL is allowed but results always pass both layers
- The pipeline is **fail-closed**: if Layer 1 or Layer 2 errors, the request is rejected (no partial/unredacted results returned)
- Metadata lineage tracking (`cursor._result.fields`) is critical for Layer 1 correctness on queries with aliases or JOINs
- The Admin React UI manages `Redaction_Rules`; a nightly cron job refreshes `Data_Dictionary`
- Query safety: raw SQL should be enforced as SELECT-only at the gateway; timeouts and row caps prevent runaway queries

## Tech Stack

- **Backend**: Python, FastAPI, PyMySQL, SQLAlchemy, Pandas
- **ML**: HuggingFace Transformers (Privacy Filter model)
- **Databases**: MySQL (target DBs), PostgreSQL (governance)
- **Caching**: Redis
- **Frontend**: React (Admin UI for governance config)
- **Auth**: Authlib, MSAL
- **Dev data**: Faker (synthetic PHI generation)
- **Infra**: Docker Compose, Coolify

## Design Reference

Full architectural design and rationale is in `docs/conversation.txt`.
