---
name: nophi
description: Query healthcare databases through NOPHI's PHI redaction gateway. Use this skill whenever the developer needs to inspect data, explore schemas, or run SELECT queries against any database that may contain Protected Health Information (PHI) — patient records, claims, EHR data, billing systems. NOPHI automatically redacts SSNs, names, dates of birth, phone numbers, email addresses, and other PHI from every query result before it reaches the AI model. SELECT-only access is enforced; no writes or schema changes are possible.
---

# NOPHI — PHI-Safe Database Queries

NOPHI is a local redaction gateway running at `http://localhost:8000`. It sits
between you and the target databases, ensuring PHI never appears in query results.

`nophi.py` is a cross-platform CLI (Python stdlib only — no installs needed) in
the same directory as this file. It works on Windows, macOS, and Linux.

## Before You Begin

Verify the server is running:

```bash
python nophi.py check
```

If NOPHI is not running, ask the developer to start it:

```bash
# From the NOPHI repo root
bash scripts/start-local.sh
```

On Windows (PowerShell or CMD):
```powershell
# From the NOPHI repo root backend\ directory
$env:LOCAL_MODE="true"; uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

## Step 1 — List Available Databases

```bash
python nophi.py list                # aligned table (default)
python nophi.py list --json         # full JSON array
```

The default table view shows `name`, `db_type`, `is_active`, and `id`. Use
`--json` to see every field (description, host, port, username, …).

Each entry has:
- `id` — UUID used in all query calls
- `name` — human-readable name from nophi.yaml
- `db_type` — mysql | postgresql | mssql | oracle | sqlite
- `is_active` — `false` if the database was removed from nophi.yaml; queries against it will return 404
- `description` — optional description set in nophi.yaml (JSON view only)

Ask the developer which database to use if there is more than one, or infer from
context (e.g. "patients DB" maps to a database with "patient" in its name).

## Step 2 — Execute a Query

```bash
python nophi.py query "<database-id>" "<sql>"            # inline SQL
python nophi.py query "<database-id>" --file query.sql   # from a file
cat query.sql | python nophi.py query "<database-id>" -  # from stdin
```

Example:

```bash
python nophi.py query \
    "a1b2c3d4-e5f6-7890-abcd-ef1234567890" \
    "SELECT patient_id, diagnosis_code, admission_date FROM encounters LIMIT 20"
```

For long or multi-line SQL, prefer `--file`:

```bash
python nophi.py query "a1b2c3d4-..." --file analysis.sql
```

On Windows, use double quotes around inline SQL and escape inner quotes if needed:

```powershell
python nophi.py query "a1b2c3d4-..." "SELECT TOP 20 patient_id FROM encounters"
```

### Query rules

- **SELECT only** — INSERT, UPDATE, DELETE, DROP, CREATE are rejected outright.
  Do not attempt write operations; they will fail.
- **No `INTO` clauses** — `SELECT INTO`, `OUTFILE`, `DUMPFILE` are blocked.
- Use `LIMIT` or `TOP` (MSSQL) on large tables to avoid excessive row counts.
- Prefer explicit column lists over `SELECT *` to keep results readable.

### SQL dialect notes

| Database | Dialect notes |
|---|---|
| MySQL | Use `LIMIT n` |
| PostgreSQL | Use `LIMIT n` |
| MSSQL | Use `SELECT TOP n` or `FETCH FIRST n ROWS ONLY` |
| Oracle | Use `FETCH FIRST n ROWS ONLY` or `WHERE ROWNUM <= n` |
| SQLite | Use `LIMIT n` |

## Understanding Results

The CLI prints results as an aligned table followed by a summary line:

```
patient_id | diagnosis_code | admission_date
-----------+----------------+---------------
12345      | J18.9          | 2024-03-15
12346      | [REDACTED]     | 2024-03-16

Rows: 2  |  Redacted cells: 1 (L2=1)
```

- **`[REDACTED]`** values are PHI that NOPHI replaced. The original value is
  never sent to the AI model.
- **Redacted cells** — total cells redacted; breakdown by layer in parentheses:
  - `L1` — matched a `RedactionRule` in nophi.yaml (exact table+column)
  - `L2` — matched a PHI pattern (SSN, credit card, phone, email, date)
  - `L3` — caught by the ML privacy-filter model (names, addresses, etc.)

If the developer asks "why was X redacted?", explain the three-layer system and
which layer caught it.

If a value the developer needs is redacted, they should:
1. Work with the redacted representation (e.g., count rows, compute aggregates)
2. Ask their DBA to add a de-identified view or aggregation to the database
3. Do NOT ask NOPHI to bypass redaction — this is by design

## Explore the Schema

Before writing a query, inspect the schema if you are unfamiliar with the database.

**MySQL / PostgreSQL / SQLite — list tables:**
```sql
SELECT table_name FROM information_schema.tables
WHERE table_schema = DATABASE()
ORDER BY table_name
```

**MSSQL — list tables:**
```sql
SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES
WHERE TABLE_TYPE = 'BASE TABLE'
ORDER BY TABLE_NAME
```

**Oracle — list tables:**
```sql
SELECT table_name FROM user_tables ORDER BY table_name
```

**Describe a table (MySQL / PostgreSQL):**
```sql
SELECT column_name, data_type, is_nullable
FROM information_schema.columns
WHERE table_name = 'your_table'
ORDER BY ordinal_position
```

## Common Patterns

**Count rows without seeing PHI:**
```sql
SELECT COUNT(*) AS total FROM patients
```

**Aggregate by a non-PHI column:**
```sql
SELECT diagnosis_code, COUNT(*) AS cases
FROM encounters
GROUP BY diagnosis_code
ORDER BY cases DESC
LIMIT 20
```

**Date range filter:**
```sql
SELECT encounter_id, admission_date, diagnosis_code
FROM encounters
WHERE admission_date >= '2024-01-01'
  AND admission_date < '2025-01-01'
ORDER BY admission_date
LIMIT 50
```

**Join with aggregation (never returns raw PHI columns):**
```sql
SELECT d.department_name, COUNT(e.encounter_id) AS encounter_count
FROM encounters e
JOIN departments d ON e.department_id = d.id
GROUP BY d.department_name
ORDER BY encounter_count DESC
```

## Custom Server URL

If NOPHI runs on a non-default port or host, set the `NOPHI_URL` environment variable:

```bash
# macOS / Linux
NOPHI_URL=http://localhost:9000 python nophi.py list

# Windows PowerShell
$env:NOPHI_URL="http://localhost:9000"; python nophi.py list
```

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `Connection error` on check | NOPHI not running | Start it — see "Before You Begin" |
| `Database not found` error | Wrong database ID | Re-run `python nophi.py list` and use the correct UUID |
| `Only SELECT statements are allowed` | Query contains write SQL | Rewrite as SELECT |
| All rows have `[REDACTED]` | Redaction rules cover entire table | Use aggregation queries |
| Empty results | Table is empty or filter too narrow | Widen WHERE clause or check table name |
| `ORA-xxxxx` Oracle error | Oracle-specific syntax | Use Oracle dialect (FETCH FIRST, ROWNUM) |
| `python: command not found` (macOS/Linux) | Use `python3` | Replace `python` with `python3` in commands |
