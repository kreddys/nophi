# NOPHI Operations Guide

Operational tasks for running NOPHI in **local mode**: backups, key rotation,
recovery, and audit-log inspection.

## State files at a glance

| File | Purpose | Sensitivity |
|---|---|---|
| `backend/.nophi-key` | Fernet master key — encrypts target-DB passwords in `nophi.db` | **Critical** — losing it bricks all stored passwords |
| `backend/nophi.db` | SQLite governance DB — target databases + redaction rules | Encrypted creds inside, but useless without `.nophi-key` |
| `backend/nophi.yaml` | Source-of-truth config — re-applied at every startup | May contain plaintext passwords (or `${ENV_VAR}` placeholders) |
| `~/.nophi/audit-YYYY-MM-DD.log` | One JSONL line per query: SQL preview, row/redaction counts | No cell values; safe to share for debugging |

All four are gitignored. None should ever leave the developer's machine.

## Backups

The only thing worth backing up is **`backend/.nophi-key`**. Everything else
is reproducible:

- `nophi.db` is regenerated from `nophi.yaml` on next startup.
- `nophi.yaml` is whatever the developer wrote.
- Audit logs are append-only history — back them up if you need a record, but
  losing them just means losing query history.

A simple per-developer backup:

```bash
cp backend/.nophi-key ~/.nophi-key.backup     # one-time
chmod 400 ~/.nophi-key.backup
```

## Recovering from a lost `.nophi-key`

If `.nophi-key` is missing or corrupted, NOPHI cannot decrypt the passwords in
`nophi.db`. Recovery procedure:

1. Stop NOPHI if it's running.
2. Delete `backend/nophi.db` (the encrypted state — useless without the key).
3. Make sure `backend/nophi.yaml` is up to date, including any `${ENV_VAR}`
   secrets that need to be re-exported.
4. Restart with `bash scripts/start-local.sh`. NOPHI will:
   - Generate a new `.nophi-key` (chmod 600).
   - Recreate `nophi.db` from scratch.
   - Re-encrypt every password in `nophi.yaml` with the new key.

There's no "rotate in place" path because the key is the only secret — once
it's gone, the encrypted blobs are unrecoverable.

## Rotating `.nophi-key`

Same procedure as recovery — the key is just regenerated from `nophi.yaml`:

```bash
# stop nophi, then:
rm backend/.nophi-key backend/nophi.db
bash scripts/start-local.sh
```

If you want to keep historical `nophi.db` rows (audit-log queries reference
them by id), the right path is to copy out what you need first via SQL:

```bash
sqlite3 backend/nophi.db "SELECT id, name, db_type, host FROM targetdatabase"
```

Then proceed with the rotation. The new run will produce new UUIDs.

## Inspecting the audit log

The audit log is JSONL — one entry per line. Each entry:

```json
{
  "ts": "2026-05-10T04:24:33Z",
  "source": "rest",
  "database_id": "b9aaf163-...",
  "database_name": "Test SQLite",
  "sql_preview": "SELECT id, name, ssn, age FROM patients",
  "sql_truncated": false,
  "row_count": 2,
  "redacted_count": 4,
  "error": null,
  "error_id": null
}
```

Useful queries with `jq`:

```bash
# Show today's queries
jq -c '.' ~/.nophi/audit-$(date +%Y-%m-%d).log

# All errors
jq -c 'select(.error != null)' ~/.nophi/audit-*.log

# Redaction-heavy queries (>10 cells redacted)
jq -c 'select(.redacted_count > 10)' ~/.nophi/audit-*.log

# Look up a specific error_id from an HTTP response
grep '"error_id": "7c259658"' ~/.nophi/audit-*.log
```

The audit log records SQL **previews only** (first 120 chars). Long queries
are flagged with `"sql_truncated": true` — the full text is not retained.

## Disabling components

Each redaction layer can be turned off, mostly for debugging:

| Variable | Effect |
|---|---|
| `NOPHI_DISABLE_L3=true` | Skip the ML layer (e.g. air-gapped environment) |
| `NOPHI_AUDIT=false` | Stop writing the audit log |
| `NOPHI_AUDIT_LOG=/path/to/log/dir` | Override audit log destination |

L1 (rule-based) and L2 (regex-based) cannot be disabled — they're always on.

## Health checks

```bash
# Server reachable + version
python .agents/skills/nophi/nophi.py check

# Or directly
curl http://127.0.0.1:8000/api/v1/utils/health-check/    # → true
curl http://127.0.0.1:8000/api/v1/utils/version/         # → {"version": "...", "mode": "local"}
```

Watch the server log on startup for the L1/L2/L3 status lines:

```
INFO:nophi.startup:NOPHI L1 (rule-based redaction): enabled
INFO:nophi.startup:NOPHI L2 (regex-based redaction): enabled
INFO:nophi.startup:NOPHI L3 (ML privacy filter): available (lazy-loaded on first query — first run downloads ~1.5GB; set NOPHI_PREWARM_L3=true to load at startup instead)
```

If L3 reports `UNAVAILABLE` or `DISABLED`, queries will pass through with
only L1+L2 redaction. Names and addresses without rule coverage will leak.

## Upgrading

Local mode has no migrations — `SQLModel.metadata.create_all()` runs on every
start, and `nophi.yaml` is re-applied. Upgrade procedure:

1. `git pull` in the NOPHI repo.
2. Stop the running server.
3. `bash scripts/start-local.sh`.

If a release ever introduces a schema change that's incompatible with an
existing `nophi.db`, the CHANGELOG will call it out and the recovery path is
the same as a lost-key scenario: delete `nophi.db` and let it rebuild from
`nophi.yaml`.
