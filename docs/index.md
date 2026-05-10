# NOPHI Documentation

Welcome to the NOPHI (No PHI) documentation. NOPHI is a secure MCP gateway for healthcare database context.

## Navigation

- **[Introduction](introduction.md)**: Project vision and key features.
- **[Architecture](architecture.md)**: High-level design and Mermaid diagrams.
- **[Redaction Pipeline](redaction-pipeline.md)**: How data is processed and sanitized.
- **[Redaction Layers](redaction-layers.md)**: Deep dive into Rule-based, Regex-based, and ML-based redaction.
- **[MCP Integration](mcp-integration.md)**: Using NOPHI with Cursor, Claude, and other AI agents.
- **[Database Support & Security](database-support.md)**: Details on MySQL, Postgres, MSSQL, Oracle, and credential safety.
- **[Setting Up Read-Only Users](read-only-users.md)**: Per-dialect SQL for creating minimal read-only credentials and enabling the built-in privilege check.
- **[Operations](operations.md)**: Backups, key rotation, audit-log inspection, and recovery procedures.
- **[Development & Testing](development.md)**: Setup, testing, and contribution guides.

## Quick Start

To run the full NOPHI stack locally for testing:

```bash
docker compose up -d
bash scripts/test-local.sh
```

Then visit the dashboard at `http://localhost:5173`.
