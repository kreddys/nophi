# Setting Up Read-Only Database Users

NOPHI acts as a **read-only gateway**. Its application layer enforces SELECT-only SQL, but defense-in-depth requires that the database credentials stored in NOPHI also carry only `SELECT` permission at the database level. If credentials were ever leaked or if a bug bypassed the SELECT enforcer, a read-only DB user is the last line of defense against data mutation or exfiltration.

This page gives copy-paste SQL for creating a minimal read-only user on each supported database, plus instructions for enabling the built-in credential check.

---

## Enabling the Credential Check

NOPHI can verify that newly registered credentials are read-only before saving them. Enable it by setting the following variable in your `.env` file:

```env
ENFORCE_DB_READONLY_CHECK=true
```

When enabled, the `POST /api/v1/databases/` and `PUT /api/v1/databases/{id}` endpoints will:
1. Connect to the target database using the supplied credentials.
2. Query the database's privilege catalog to detect any INSERT, UPDATE, DELETE, DROP, CREATE, or admin-level grants.
3. Return HTTP `400` with a list of the offending privileges if any are found.

Set it to `false` (the default) in environments where the target database is not reachable from the NOPHI host at registration time (e.g. CI pipelines that don't spin up the target DB).

---

## PostgreSQL

Connect as a superuser (e.g. `psql -U postgres -d your_database`) and run:

```sql
-- 1. Create the read-only role
CREATE ROLE nophi_ro LOGIN PASSWORD 'your_secure_password';

-- 2. Grant SELECT on all existing tables in the public schema
GRANT SELECT ON ALL TABLES IN SCHEMA public TO nophi_ro;

-- 3. Ensure the role can SELECT tables created in the future
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT ON TABLES TO nophi_ro;
```

If your schema is not `public`, replace `public` with the correct schema name in both statements.

**Register in NOPHI:**

| Field | Value |
| :--- | :--- |
| Type | `PostgreSQL` |
| Host | your DB host |
| Port | `5432` |
| Database | your database name |
| Username | `nophi_ro` |
| Password | the password set above |

---

## MySQL / MariaDB

Connect as root (`mysql -u root -p`) and run:

```sql
-- 1. Create the user (accessible from any host)
CREATE USER 'nophi_ro'@'%' IDENTIFIED BY 'your_secure_password';

-- 2. Grant SELECT on the target database only
GRANT SELECT ON your_database.* TO 'nophi_ro'@'%';

-- 3. Apply the changes
FLUSH PRIVILEGES;
```

Replace `your_database` with the database name NOPHI will query. To restrict to a specific host instead of `%`, replace `%` with the NOPHI server's IP or hostname.

**Optional — enable view definitions and stored procedure/function source (MySQL 8.0+):**

Without these grants, `VIEW_DEFINITION` in `information_schema.VIEWS` and `ROUTINE_DEFINITION`
in `information_schema.ROUTINES` are empty strings/NULL for objects the user does not own.
`list_views` will show view names but empty definitions; `list_routines` will show routine names
but empty bodies.

```sql
-- Run as root after the steps above:

-- SHOW VIEW enables VIEW_DEFINITION for views owned by other users
GRANT SHOW VIEW ON your_database.* TO 'nophi_ro'@'%';

-- SHOW_ROUTINE enables ROUTINE_DEFINITION for routines owned by other users (MySQL 8.0.17+)
GRANT SHOW_ROUTINE ON *.* TO 'nophi_ro'@'%';

FLUSH PRIVILEGES;
```

**Verify the grants:**

```sql
SHOW GRANTS FOR 'nophi_ro'@'%';
-- Expected: GRANT SELECT ON `your_database`.* TO `nophi_ro`@`%`
-- Must NOT contain: INSERT, UPDATE, DELETE, DROP, ALL PRIVILEGES
```

**Register in NOPHI:**

| Field | Value |
| :--- | :--- |
| Type | `MySQL` |
| Host | your DB host |
| Port | `3306` |
| Database | `your_database` |
| Username | `nophi_ro` |
| Password | the password set above |

---

## SQL Server (MSSQL)

`CREATE LOGIN` must be run against the `master` database. `CREATE USER` and role assignment run against your target database. Use SSMS or `sqlcmd` as `sa` (or another sysadmin).

**Step 1 — Create the server login (run against `master`):**

```sql
USE master;
CREATE LOGIN nophi_ro WITH PASSWORD = 'your_Secure_password_123!';
```

SQL Server requires passwords to satisfy the server's complexity policy. Use at least one uppercase letter, one digit, and one special character.

**Step 2 — Create the database user and grant read access (run against your target database):**

```sql
USE your_database;
CREATE USER nophi_ro FOR LOGIN nophi_ro;

-- db_datareader grants SELECT on all user tables and views
EXEC sp_addrolemember 'db_datareader', 'nophi_ro';

-- VIEW DEFINITION allows NOPHI to retrieve stored procedure and view source code
-- via the list_views and list_routines MCP tools. Omit if you do not need that.
GRANT VIEW DEFINITION TO nophi_ro;
```

**Step 3 — Grant access to SQL Agent jobs (optional, run against `msdb`):**

The `list_agent_jobs` MCP tool reads from `msdb.dbo.sysjobs`. The login must exist
in `msdb` and belong to `SQLAgentReaderRole`. Additionally, grant direct `SELECT` on
the specific tables — role-based grants alone may not propagate for cross-database
3-part-name queries (e.g. `msdb.dbo.sysjobs` accessed from `your_database`).

```sql
USE msdb;
CREATE USER nophi_ro FOR LOGIN nophi_ro;
EXEC sp_addrolemember 'SQLAgentReaderRole', 'nophi_ro';

-- Direct grants ensure cross-database access works reliably
GRANT SELECT ON dbo.sysjobs     TO nophi_ro;
GRANT SELECT ON dbo.sysjobsteps TO nophi_ro;
```

**Verify:**

```sql
USE your_database;
SELECT permission_name
FROM fn_my_permissions(NULL, 'DATABASE')
-- When connected as nophi_ro, this must NOT include INSERT, UPDATE, DELETE, ALTER, etc.
-- VIEW DEFINITION should appear if you granted it above.
```

**Register in NOPHI:**

| Field | Value |
| :--- | :--- |
| Type | `MSSQL` |
| Host | your DB host |
| Port | `1433` |
| Database | `your_database` |
| Username | `nophi_ro` |
| Password | the password set above |

---

## Oracle Database

Oracle does not have a "grant on all tables in a schema" shortcut for non-owners. You must either grant SELECT on each table individually, or use the PL/SQL loop below to bulk-grant. Run the following as `SYSTEM` or another DBA.

**Step 1 — Create the read-only user:**

```sql
CREATE USER nophi_ro IDENTIFIED BY your_secure_password;
GRANT CREATE SESSION TO nophi_ro;
```

**Step 2a — Grant SELECT on specific tables (recommended):**

```sql
GRANT SELECT ON schema_owner.patients         TO nophi_ro;
GRANT SELECT ON schema_owner.claims           TO nophi_ro;
GRANT SELECT ON schema_owner.free_text_notes  TO nophi_ro;
-- Add one line per table that NOPHI will query
```

Replace `schema_owner` with the username that owns the tables (often the same as the schema name in Oracle).

**Step 2b — Bulk-grant SELECT on all tables in a schema (alternative):**

```sql
BEGIN
  FOR t IN (
    SELECT table_name FROM all_tables WHERE owner = UPPER('schema_owner')
  ) LOOP
    EXECUTE IMMEDIATE
      'GRANT SELECT ON schema_owner.' || t.table_name || ' TO nophi_ro';
  END LOOP;
END;
/
```

**Step 2c — Grant SELECT on views (required for `list_views` to return view definitions):**

In Oracle, `ALL_VIEWS` only shows views the user has been explicitly granted access to.
SELECT on the underlying base tables does **not** automatically expose views built on them.
Grant SELECT on each view individually:

```sql
GRANT SELECT ON schema_owner.your_view_name TO nophi_ro;
-- Add one line per view that NOPHI should see in list_views
```

**Step 2d — Create private synonyms (recommended for use with NOPHI execute_query):**

In Oracle, an unqualified table reference (e.g. `SELECT * FROM patients`) resolves to the
current user's own schema. A read-only user who does not own the tables would get
`ORA-00942: table or view does not exist` unless synonyms are created.

Run the following as `SYSTEM` or a DBA with `CREATE ANY SYNONYM` privilege:

```sql
CREATE OR REPLACE SYNONYM nophi_ro.patients        FOR schema_owner.patients;
CREATE OR REPLACE SYNONYM nophi_ro.claims          FOR schema_owner.claims;
CREATE OR REPLACE SYNONYM nophi_ro.free_text_notes FOR schema_owner.free_text_notes;
-- Add one line per table that NOPHI will query
```

With synonyms in place, AI agents can write standard unqualified SQL
(`SELECT * FROM patients`) and it will resolve correctly for `nophi_ro`.

**Step 3 — Grant access to procedure/function source (optional):**

The `list_routines` MCP tool reads source code from `ALL_SOURCE`. Oracle's `ALL_SOURCE`
filters rows by object access — a user sees a routine's source only if they have the
`EXECUTE` privilege on that routine. Granting `SELECT ON SYS.ALL_SOURCE` alone is not
sufficient. Grant `EXECUTE` on each procedure or function whose source should appear:

```sql
-- Run as schema_owner or a DBA:
GRANT EXECUTE ON schema_owner.your_procedure TO nophi_ro;
GRANT EXECUTE ON schema_owner.your_function  TO nophi_ro;
-- Add one line per routine that NOPHI should inspect
```

> **Security note**: `EXECUTE` privilege allows the grantee to call the routine but does
> not grant any write access to the underlying tables. The NOPHI credential check does
> not flag `EXECUTE` grants as violations.

**Verify:**

```sql
-- Connect as nophi_ro, then:
SELECT * FROM SESSION_PRIVS;
-- Must contain: CREATE SESSION
-- Must NOT contain: INSERT ANY TABLE, CREATE TABLE, etc.

SELECT PRIVILEGE FROM ALL_TAB_PRIVS_RECD WHERE GRANTEE = 'NOPHI_RO';
-- Must only contain SELECT rows
```

**Register in NOPHI:**

| Field | Value |
| :--- | :--- |
| Type | `Oracle` |
| Host | your DB host |
| Port | `1521` |
| Database | your service name (e.g. `FREEPDB1`) |
| Username | `nophi_ro` |
| Password | the password set above |

---

## SQLite

SQLite has no user-level permission model. The file itself is protected by the host OS filesystem permissions. NOPHI skips the credential check for SQLite entirely.

To enforce read-only access at the OS level, ensure the SQLite file has read-only permissions for the user running the NOPHI process:

```bash
chmod 444 /path/to/your.db
```

---

## Summary

### Data access (required)

| Database | Grant | Notes |
| :--- | :--- | :--- |
| PostgreSQL | `GRANT SELECT ON ALL TABLES IN SCHEMA` | Use `ALTER DEFAULT PRIVILEGES` for future tables |
| MySQL | `GRANT SELECT ON database.*` | Scope to a specific host for extra security |
| SQL Server | `db_datareader` role | Created per-database; login lives in `master` |
| Oracle | `GRANT SELECT ON owner.table` (per table) | Repeat for each table; user must not own any tables |
| SQLite | OS file permissions | No DB-level user model |

### Schema exploration (optional, enables MCP schema tools)

| Database | Additional grant | Enables |
| :--- | :--- | :--- |
| SQL Server | `GRANT VIEW DEFINITION TO nophi_ro` | `list_views`, `list_routines` with full source |
| SQL Server | `SQLAgentReaderRole` in `msdb` + `GRANT SELECT ON dbo.sysjobs/sysjobsteps` | `list_agent_jobs` |
| Oracle | `GRANT SELECT ON owner.view_name TO nophi_ro` (per view) | `list_views` returns view definitions |
| Oracle | `GRANT EXECUTE ON owner.routine TO nophi_ro` (per routine) | `list_routines` returns source code via `ALL_SOURCE` |
| MySQL | `GRANT SHOW VIEW ON database.* TO nophi_ro` | `list_views` returns view definitions |
| MySQL | `GRANT SHOW_ROUTINE ON *.* TO nophi_ro` | `list_routines` definitions (MySQL 8.0.17+) |
| PostgreSQL | *(no extra grants needed)* | `pg_catalog` is readable by default |
