# NOPHI — No PHI

NOPHI is a local **redaction gateway** that lets AI coding assistants
(Cursor, GitHub Copilot, Claude Code, …) safely query healthcare databases
without exposing Protected Health Information.

It sits between your AI client and your real database. Every result row passes
through a three-layer redaction pipeline before it leaves your machine:

```
AI client ──► NOPHI ──► database
              │
              └─► L1 rule-based  (configured per-column in nophi.yaml)
                  L2 regex       (SSN, credit card, phone, email, DOB)
                  L3 ML model    (openai/privacy-filter — names, addresses, …)
```

Patient names, SSNs, dates of birth, and addresses are replaced with
`[REDACTED]` before the AI ever sees them. **SELECT-only** access is enforced —
no writes, no schema changes, no `INTO` clauses.

> NOPHI is open source and runs entirely on your machine. No data leaves your
> host. The L3 model runs locally (PyTorch, no external API).

---

## Two ways to use it

| Mode | When to use | What you get |
|---|---|---|
| **Local mode** *(recommended for dev work)* | Single developer, querying their own DBs | One-line start, SQLite governance DB, config from `nophi.yaml`, MCP at `http://localhost:8000/mcp` |
| **Full-stack mode** | Team deployment, shared governance, audit | Docker compose stack with PostgreSQL governance DB, React UI for managing target DBs and rules, JWT-authenticated MCP |

Most users want **local mode**. The rest of this README focuses on it.

---

## Quick start (local mode)

**Prerequisites:** [uv](https://docs.astral.sh/uv/) and Python 3.10+.

```bash
git clone https://github.com/kreddys/nophi.git
cd nophi

# 1. Configure databases and redaction rules
cp backend/nophi.yaml.example backend/nophi.yaml
$EDITOR backend/nophi.yaml

# 2. Start NOPHI (auto-creates .nophi-key + nophi.db on first run)
bash scripts/start-local.sh
```

NOPHI is now serving at `http://localhost:8000`:

- `http://localhost:8000/mcp` — MCP endpoint for AI clients
- `http://localhost:8000/api/v1` — REST API (used by the Agent Skill)
- `http://localhost:8000/docs` — interactive API docs

### Connect an AI client

**MCP-capable clients (Cursor, Claude Desktop, etc.):**

```json
{
  "mcpServers": {
    "nophi": { "url": "http://localhost:8000/mcp" }
  }
}
```

**Clients that block MCP — use the Agent Skill instead:**

Copy `.agents/skills/nophi/` into your project. The skill ships with a
cross-platform Python CLI (`nophi.py`) and a `SKILL.md` that the AI client
follows. Works on Windows, macOS, and Linux with stdlib only — no installs.

```bash
python .agents/skills/nophi/nophi.py check
python .agents/skills/nophi/nophi.py list
python .agents/skills/nophi/nophi.py query <db-id> "SELECT COUNT(*) FROM patients"
```

---

## Configuration

`backend/nophi.yaml` defines target databases and redaction rules. Passwords
support `${ENV_VAR}` interpolation so secrets stay out of the file.

```yaml
databases:
  - name: Claims DB
    db_type: mssql
    host: sqlserver.corp.example.com
    port: 1433
    database: ClaimsDatabase
    username: nophi_ro
    password: "${CLAIMS_DB_PASSWORD}"

redaction_rules:
  - database: Claims DB
    table: Patients
    column: SSN
    phi_type: SSN
```

Supported engines: **MySQL, PostgreSQL, MSSQL, Oracle, SQLite**.
See [`backend/nophi.yaml.example`](backend/nophi.yaml.example) for a complete
example including Windows Integrated Auth for SQL Server.

### Local-mode security defaults

- The server binds to **127.0.0.1 only** — never exposed to the network.
- Database passwords are encrypted with Fernet using a key auto-generated at
  `backend/.nophi-key` (chmod 600).
- `nophi.yaml`, `nophi.db`, and `.nophi-key` are gitignored. **Never commit them.**
- No authentication is enforced in local mode — the server trusts every request.
  This is safe only because it's loopback-only.
- Every query is recorded to `~/.nophi/audit-YYYY-MM-DD.log` (one JSON line per
  query). Cell values are never logged — only the SQL preview, row count, and
  redaction count.

### Useful environment variables

| Variable | Default | Purpose |
|---|---|---|
| `NOPHI_PREWARM_L3` | `false` | Load the L3 ML model at startup. Without this, the first query that needs L3 blocks while the model downloads (~1.5GB on first run only) |
| `NOPHI_DISABLE_L3` | `false` | Skip the L3 ML layer entirely. Use this in offline / air-gapped environments where the model can't be downloaded — L1 and L2 still run |
| `NOPHI_AUDIT` | `true` | Set to `false` to disable the per-query audit log |
| `NOPHI_AUDIT_LOG` | `~/.nophi/` | Override the audit log directory or full file path |
| `NOPHI_PORT` | `8000` | Port to bind. Used by `scripts/start-local.sh` |

---

## Documentation

- [Project reference](docs/project-reference.md) — full architecture, deployment modes, file layout
- [Architecture](docs/architecture.md) — diagrams, redaction pipeline
- [Redaction layers](docs/redaction-layers.md) — how L1/L2/L3 work, known gaps
- [Database support](docs/database-support.md) — per-engine notes
- [Read-only users](docs/read-only-users.md) — recommended DB grants
- [MCP integration](docs/mcp-integration.md) — wiring up Cursor, Claude, etc.
- [Operations](docs/operations.md) — backups, key rotation, audit-log inspection
- [Development](docs/development.md) — testing, contributing
- [Changelog](CHANGELOG.md) — release history

---

## Tests

```bash
# Run the local-mode test suite (target DBs in Docker, backend on host)
bash scripts/test-local-mode.sh

# Run unit tests only (no databases required)
cd backend && uv run pytest tests/core/ tests/redaction/test_layer1.py tests/redaction/test_layer2.py tests/redaction/test_layer3.py -v
```

See [`CLAUDE.md`](CLAUDE.md) for the full set of dev commands.

---

## License

[MIT](LICENSE). NOPHI bundles the `openai/privacy-filter` model (Apache 2.0).

## Security

To report a vulnerability, see [SECURITY.md](SECURITY.md).
