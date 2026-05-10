# NOPHI Changelog

All notable changes to NOPHI will be listed here. Format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added
- **Local mode** — single-developer deployment with SQLite governance DB,
  `nophi.yaml` config, auto-generated encryption key, and no UI/auth
  requirements. See `docs/project-reference.md`.
- **Agent Skill** at `.agents/skills/nophi/` for AI clients that can't use
  MCP. Cross-platform Python CLI (`nophi.py`, stdlib only).
- **Audit log** — every query is recorded as JSONL to
  `~/.nophi/audit-YYYY-MM-DD.log`. SQL preview + row/redaction counts only;
  cell values are never logged. Disable with `NOPHI_AUDIT=false`.
- **`/api/v1/utils/version/`** endpoint — open, returns `{version, mode}`.
- **`NOPHI_PREWARM_L3`** env var to load the L3 ML model at startup.
- **`NOPHI_DISABLE_L3`** env var for offline / air-gapped environments.
- **YAML config validation** — `nophi.yaml` is now validated against a Pydantic
  schema at startup; bad entries surface as actionable errors.
- **MSSQL, Oracle support** in addition to MySQL/PostgreSQL/SQLite.
- **Windows Integrated Authentication** (`auth_type: windows_integrated`) for
  SQL Server.
- Test scripts: `scripts/test-local.sh` (Docker integration) and
  `scripts/test-local-mode.sh` (host backend + Docker target DBs).

### Changed
- Executor errors are now **sanitized** in HTTP responses — only an
  `error_id` is returned. Full traceback is recorded in the audit log.
- `seed_from_config` now **deactivates** databases/rules removed from
  `nophi.yaml` instead of leaving stale rows.
- MSSQL query timeout normalized to 30s (was 10s) to match other engines.
- Local-mode server **binds to 127.0.0.1 only** (loopback). Documentation
  updated accordingly.

### Security
- `nophi.yaml`, `nophi.db`, `.nophi-key`, and audit logs are now in
  `.gitignore`. **Never commit them.**
- L3 redaction status is logged at startup so operators can immediately tell
  whether the ML layer is operational.
