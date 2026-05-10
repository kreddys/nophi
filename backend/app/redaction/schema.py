"""Per-dialect database schema introspection.

These functions query the target database's metadata catalogs to give AI agents
structural context (table names, column types, view definitions, procedure source,
Agent jobs). Results are returned verbatim — schema DDL is structural information,
not PHI data, so it is not run through the redaction pipeline.
"""

from __future__ import annotations

import re

from sqlalchemy import text

from app.models import TargetDatabase
from app.redaction.executor import _build_engine

# Simple allowlist for identifiers used in non-parameterisable contexts (SQLite PRAGMA)
_SAFE_IDENT_RE = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')


def _safe_ident(name: str) -> str:
    if not _SAFE_IDENT_RE.match(name):
        raise ValueError(f"Unsafe identifier: {name!r}")
    return name


def _exec(db: TargetDatabase, sql: str, params: dict | None = None) -> list[dict]:  # type: ignore[type-arg]
    """Execute a metadata query and return rows as a list of dicts."""
    engine = _build_engine(db)
    try:
        with engine.connect() as conn:
            result = conn.execute(text(sql), params or {})
            keys = list(result.keys())
            return [dict(zip(keys, row, strict=False)) for row in result.fetchall()]
    finally:
        engine.dispose()


# ── list_tables ───────────────────────────────────────────────────────────────

_LIST_TABLES: dict[str, str] = {
    "mysql": (
        "SELECT TABLE_NAME AS name, TABLE_TYPE AS type,"
        "       COALESCE(TABLE_COMMENT, '') AS description"
        " FROM information_schema.TABLES"
        " WHERE TABLE_SCHEMA = DATABASE()"
        " ORDER BY TABLE_TYPE, TABLE_NAME"
    ),
    "postgres": (
        "SELECT table_name AS name, table_type AS type, '' AS description"
        " FROM information_schema.tables"
        " WHERE table_schema = 'public'"
        " ORDER BY table_type, table_name"
    ),
    "mssql": (
        "SELECT TABLE_NAME AS name, TABLE_TYPE AS type, '' AS description"
        " FROM INFORMATION_SCHEMA.TABLES"
        " ORDER BY TABLE_TYPE, TABLE_NAME"
    ),
    "oracle": (
        "SELECT TABLE_NAME AS name, 'BASE TABLE' AS type, '' AS description"
        " FROM ALL_TABLES"
        " UNION ALL"
        " SELECT VIEW_NAME AS name, 'VIEW' AS type, '' AS description"
        " FROM ALL_VIEWS"
        " ORDER BY 2, 1"
    ),
    "sqlite": (
        "SELECT name,"
        "       CASE type WHEN 'table' THEN 'BASE TABLE' ELSE 'VIEW' END AS type,"
        "       '' AS description"
        " FROM sqlite_master"
        " WHERE type IN ('table', 'view')"
        " ORDER BY type, name"
    ),
}


def list_tables(db: TargetDatabase) -> list[dict]:  # type: ignore[type-arg]
    sql = _LIST_TABLES.get(db.db_type)
    if sql is None:
        return [{"error": f"list_tables not supported for db_type={db.db_type!r}"}]
    return _exec(db, sql)


# ── describe_table ────────────────────────────────────────────────────────────

_DESCRIBE_TABLE: dict[str, str] = {
    "mysql": (
        "SELECT COLUMN_NAME AS column_name, COLUMN_TYPE AS data_type,"
        "       IS_NULLABLE AS nullable, COLUMN_DEFAULT AS default_value,"
        "       COLUMN_KEY AS key_type, COLUMN_COMMENT AS description"
        " FROM information_schema.COLUMNS"
        " WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = :table_name"
        " ORDER BY ORDINAL_POSITION"
    ),
    "postgres": (
        "SELECT column_name, data_type, is_nullable AS nullable,"
        "       column_default AS default_value"
        " FROM information_schema.columns"
        " WHERE table_schema = 'public' AND table_name = :table_name"
        " ORDER BY ordinal_position"
    ),
    "mssql": (
        "SELECT COLUMN_NAME AS column_name, DATA_TYPE AS data_type,"
        "       IS_NULLABLE AS nullable, COLUMN_DEFAULT AS default_value,"
        "       CHARACTER_MAXIMUM_LENGTH AS max_length"
        " FROM INFORMATION_SCHEMA.COLUMNS"
        " WHERE TABLE_NAME = :table_name"
        " ORDER BY ORDINAL_POSITION"
    ),
    "oracle": (
        "SELECT COLUMN_NAME, DATA_TYPE,"
        "       CASE NULLABLE WHEN 'Y' THEN 'YES' ELSE 'NO' END AS nullable,"
        "       DATA_DEFAULT AS default_value,"
        "       DATA_LENGTH, DATA_PRECISION, DATA_SCALE"
        " FROM ALL_TAB_COLUMNS"
        " WHERE TABLE_NAME = UPPER(:table_name)"
        " ORDER BY COLUMN_ID"
    ),
}


def describe_table(db: TargetDatabase, table_name: str) -> list[dict]:  # type: ignore[type-arg]
    if db.db_type == "sqlite":
        # SQLite PRAGMA does not accept bound parameters — validate then interpolate
        safe = _safe_ident(table_name)
        return _exec(
            db,
            f"SELECT name AS column_name, type AS data_type,"
            f"       CASE notnull WHEN 0 THEN 'YES' ELSE 'NO' END AS nullable,"
            f"       dflt_value AS default_value"
            f" FROM pragma_table_info('{safe}')"
            f" ORDER BY cid",
        )
    sql = _DESCRIBE_TABLE.get(db.db_type)
    if sql is None:
        return [{"error": f"describe_table not supported for db_type={db.db_type!r}"}]
    return _exec(db, sql, {"table_name": table_name})


# ── list_views ────────────────────────────────────────────────────────────────

def list_views(db: TargetDatabase) -> list[dict]:  # type: ignore[type-arg]
    """Return view names and their full definition SQL.

    For SQL Server, requires VIEW DEFINITION permission to retrieve the full body.
    Falls back to INFORMATION_SCHEMA (limited to 4000 chars) if sys.sql_modules
    is not accessible.
    """
    if db.db_type == "mysql":
        return _exec(
            db,
            "SELECT TABLE_NAME AS name, VIEW_DEFINITION AS definition"
            " FROM information_schema.VIEWS"
            " WHERE TABLE_SCHEMA = DATABASE()"
            " ORDER BY TABLE_NAME",
        )
    if db.db_type in ("postgres", "postgresql"):
        # pg_views uses pg_get_viewdef() which is available to all users regardless
        # of ownership. information_schema.views.view_definition returns NULL for
        # non-owners, making it unusable for read-only users.
        return _exec(
            db,
            "SELECT viewname AS name, definition"
            " FROM pg_views"
            " WHERE schemaname = 'public'"
            " ORDER BY viewname",
        )
    if db.db_type == "mssql":
        # sys.sql_modules has no length cap; requires VIEW DEFINITION.
        # Falls back to INFORMATION_SCHEMA.VIEWS (4 000-char cap) on error.
        try:
            return _exec(
                db,
                "SELECT v.name, m.definition"
                " FROM sys.views v"
                " JOIN sys.sql_modules m ON v.object_id = m.object_id"
                " ORDER BY v.name",
            )
        except Exception:
            return _exec(
                db,
                "SELECT TABLE_NAME AS name, VIEW_DEFINITION AS definition"
                " FROM INFORMATION_SCHEMA.VIEWS"
                " ORDER BY TABLE_NAME",
            )
    if db.db_type == "oracle":
        return _exec(
            db,
            "SELECT VIEW_NAME AS name, TEXT AS definition"
            " FROM ALL_VIEWS"
            " ORDER BY VIEW_NAME",
        )
    if db.db_type == "sqlite":
        return _exec(
            db,
            "SELECT name, sql AS definition"
            " FROM sqlite_master"
            " WHERE type = 'view'"
            " ORDER BY name",
        )
    return [{"error": f"list_views not supported for db_type={db.db_type!r}"}]


# ── list_routines ─────────────────────────────────────────────────────────────

def list_routines(db: TargetDatabase) -> list[dict]:  # type: ignore[type-arg]
    """Return stored procedures and functions with their source.

    SQL Server: OBJECT_DEFINITION requires VIEW DEFINITION permission.
    Oracle: ALL_SOURCE requires SELECT ANY DICTIONARY or explicit grant.
    MySQL: ROUTINE_DEFINITION is populated only for the definer or with SHOW ROUTINE.
    PostgreSQL: pg_catalog readable by all users by default.
    SQLite: returns empty list (no server-side routines).
    """
    if db.db_type == "mysql":
        return _exec(
            db,
            "SELECT ROUTINE_NAME AS name, ROUTINE_TYPE AS type,"
            "       DTD_IDENTIFIER AS return_type, ROUTINE_DEFINITION AS definition"
            " FROM information_schema.ROUTINES"
            " WHERE ROUTINE_SCHEMA = DATABASE()"
            " ORDER BY ROUTINE_TYPE, ROUTINE_NAME",
        )
    if db.db_type in ("postgres", "postgresql"):
        return _exec(
            db,
            "SELECT p.proname AS name,"
            "       CASE p.prokind"
            "         WHEN 'f' THEN 'FUNCTION'"
            "         WHEN 'p' THEN 'PROCEDURE'"
            "         ELSE 'OTHER' END AS type,"
            "       pg_get_function_result(p.oid) AS return_type,"
            "       pg_get_functiondef(p.oid) AS definition"
            " FROM pg_catalog.pg_proc p"
            " JOIN pg_catalog.pg_namespace n ON n.oid = p.pronamespace"
            " WHERE n.nspname = 'public'"
            " ORDER BY 2, 1",
        )
    if db.db_type == "mssql":
        # OBJECT_DEFINITION returns NULL when VIEW DEFINITION is absent.
        return _exec(
            db,
            "SELECT r.ROUTINE_NAME AS name, r.ROUTINE_TYPE AS type,"
            "       r.DATA_TYPE AS return_type,"
            "       OBJECT_DEFINITION(OBJECT_ID("
            "         r.ROUTINE_SCHEMA + '.' + r.ROUTINE_NAME)) AS definition"
            " FROM INFORMATION_SCHEMA.ROUTINES r"
            " ORDER BY r.ROUTINE_TYPE, r.ROUTINE_NAME",
        )
    if db.db_type == "oracle":
        # ALL_SOURCE rows are one line each — aggregate into a single definition.
        rows = _exec(
            db,
            "SELECT NAME, TYPE, LINE, TEXT"
            " FROM ALL_SOURCE"
            " WHERE TYPE IN ('PROCEDURE', 'FUNCTION', 'PACKAGE', 'PACKAGE BODY')"
            " ORDER BY NAME, TYPE, LINE",
        )
        # Group lines by (name, type) preserving order.
        # SQLAlchemy 2.x normalises Oracle column names to lowercase in result.keys(),
        # so the dict keys are lowercase even though Oracle stores them in uppercase.
        seen: dict[tuple[str, str], dict] = {}  # type: ignore[type-arg]
        for row in rows:
            key = (str(row["name"]), str(row["type"]))
            if key not in seen:
                seen[key] = {"name": row["name"], "type": row["type"], "definition": ""}
            seen[key]["definition"] += str(row["text"] or "")
        return list(seen.values())
    if db.db_type == "sqlite":
        return []  # SQLite has no server-side routines
    return [{"error": f"list_routines not supported for db_type={db.db_type!r}"}]


# ── list_agent_jobs ───────────────────────────────────────────────────────────

def list_agent_jobs(db: TargetDatabase) -> list[dict]:  # type: ignore[type-arg]
    """Return SQL Server Agent jobs with their steps.

    Only meaningful for SQL Server. Requires the login to exist in msdb and
    have SQLAgentReaderRole. Returns a descriptive note for other database types.
    """
    if db.db_type != "mssql":
        return [
            {
                "note": (
                    "SQL Agent jobs are only available on SQL Server (MSSQL). "
                    f"This database is {db.db_type!r}."
                )
            }
        ]
    try:
        return _exec(
            db,
            "SELECT j.name AS job_name, j.description,"
            "       CASE j.enabled WHEN 1 THEN 'Enabled' ELSE 'Disabled' END AS status,"
            "       CONVERT(VARCHAR, j.date_created, 120) AS created_at,"
            "       s.step_id, s.step_name, s.subsystem, s.command"
            " FROM msdb.dbo.sysjobs j"
            " LEFT JOIN msdb.dbo.sysjobsteps s ON j.job_id = s.job_id"
            " ORDER BY j.name, s.step_id",
        )
    except Exception as exc:
        return [
            {
                "error": (
                    "Could not query SQL Agent jobs. "
                    "The login may not exist in msdb or may lack SQLAgentReaderRole. "
                    f"Details: {exc}"
                )
            }
        ]


# ── column_exists ─────────────────────────────────────────────────────────────

def column_exists(db: TargetDatabase, table_name: str, column_name: str) -> bool:
    """Return True if the column exists in the given table on the target database.

    Used to validate RedactionRule entries before saving them. Returns True
    (skip validation) for unknown dialects to avoid false rejections.
    """
    if db.db_type == "sqlite":
        # PRAGMA doesn't accept bound parameters — validate then interpolate
        safe_t = _safe_ident(table_name)
        safe_c = _safe_ident(column_name)
        rows = _exec(
            db,
            f"SELECT name FROM pragma_table_info('{safe_t}') WHERE name = '{safe_c}'",
        )
        return bool(rows)

    queries: dict[str, str] = {
        "mysql": (
            "SELECT 1 FROM information_schema.COLUMNS"
            " WHERE TABLE_SCHEMA = DATABASE()"
            " AND TABLE_NAME = :table_name AND COLUMN_NAME = :column_name LIMIT 1"
        ),
        "postgres": (
            "SELECT 1 FROM information_schema.columns"
            " WHERE table_schema = 'public'"
            " AND table_name = :table_name AND column_name = :column_name LIMIT 1"
        ),
        "postgresql": (
            "SELECT 1 FROM information_schema.columns"
            " WHERE table_schema = 'public'"
            " AND table_name = :table_name AND column_name = :column_name LIMIT 1"
        ),
        "mssql": (
            "SELECT TOP 1 1 FROM INFORMATION_SCHEMA.COLUMNS"
            " WHERE TABLE_NAME = :table_name AND COLUMN_NAME = :column_name"
        ),
        "oracle": (
            "SELECT 1 FROM ALL_TAB_COLUMNS"
            " WHERE TABLE_NAME = UPPER(:table_name)"
            " AND COLUMN_NAME = UPPER(:column_name) AND ROWNUM = 1"
        ),
    }
    sql = queries.get(db.db_type)
    if sql is None:
        return True  # Unknown dialect — skip validation
    rows = _exec(db, sql, {"table_name": table_name, "column_name": column_name})
    return bool(rows)


# ── list_foreign_keys ─────────────────────────────────────────────────────────

def list_foreign_keys(db: TargetDatabase) -> list[dict]:  # type: ignore[type-arg]
    """Return all foreign key relationships across tables.

    Each row: from_table, from_column, to_table, to_column, constraint_name.
    Helps the AI agent discover valid join paths without guessing from column names.
    SQLite returns an empty list (no cross-table FK metadata catalog).
    """
    if db.db_type == "mysql":
        return _exec(
            db,
            "SELECT TABLE_NAME AS from_table, COLUMN_NAME AS from_column,"
            "       REFERENCED_TABLE_NAME AS to_table,"
            "       REFERENCED_COLUMN_NAME AS to_column,"
            "       CONSTRAINT_NAME AS constraint_name"
            " FROM information_schema.KEY_COLUMN_USAGE"
            " WHERE TABLE_SCHEMA = DATABASE()"
            "   AND REFERENCED_TABLE_NAME IS NOT NULL"
            " ORDER BY TABLE_NAME, COLUMN_NAME",
        )
    if db.db_type in ("postgres", "postgresql"):
        # information_schema.constraint_column_usage filters by table ownership, so it
        # returns no rows for non-owner read-only users. pg_constraint is accessible to
        # all users and does not have this ownership filter.
        return _exec(
            db,
            "SELECT tc.relname AS from_table, a.attname AS from_column,"
            "       fc.relname AS to_table, fa.attname AS to_column,"
            "       c.conname AS constraint_name"
            " FROM pg_constraint c"
            " JOIN pg_class tc ON c.conrelid = tc.oid"
            " JOIN pg_class fc ON c.confrelid = fc.oid"
            " JOIN pg_namespace ns ON tc.relnamespace = ns.oid"
            " JOIN pg_attribute a ON a.attrelid = tc.oid AND a.attnum = ANY(c.conkey)"
            " JOIN pg_attribute fa ON fa.attrelid = fc.oid AND fa.attnum = ANY(c.confkey)"
            " WHERE c.contype = 'f' AND ns.nspname = 'public'"
            " ORDER BY tc.relname, a.attname",
        )
    if db.db_type == "mssql":
        return _exec(
            db,
            "SELECT tp.name AS from_table, cp.name AS from_column,"
            "       tr.name AS to_table, cr.name AS to_column,"
            "       fk.name AS constraint_name"
            " FROM sys.foreign_keys fk"
            " JOIN sys.tables tp ON fk.parent_object_id = tp.object_id"
            " JOIN sys.tables tr ON fk.referenced_object_id = tr.object_id"
            " JOIN sys.foreign_key_columns fkc"
            "   ON fk.object_id = fkc.constraint_object_id"
            " JOIN sys.columns cp"
            "   ON fkc.parent_object_id = cp.object_id"
            "  AND fkc.parent_column_id = cp.column_id"
            " JOIN sys.columns cr"
            "   ON fkc.referenced_object_id = cr.object_id"
            "  AND fkc.referenced_column_id = cr.column_id"
            " ORDER BY tp.name, cp.name",
        )
    if db.db_type == "oracle":
        return _exec(
            db,
            "SELECT a.table_name AS from_table, a.column_name AS from_column,"
            "       c_pk.table_name AS to_table, b.column_name AS to_column,"
            "       a.constraint_name"
            " FROM all_cons_columns a"
            " JOIN all_constraints c"
            "   ON a.owner = c.owner AND a.constraint_name = c.constraint_name"
            " JOIN all_constraints c_pk"
            "   ON c.r_owner = c_pk.owner AND c.r_constraint_name = c_pk.constraint_name"
            " JOIN all_cons_columns b"
            "   ON c_pk.owner = b.owner AND c_pk.constraint_name = b.constraint_name"
            "  AND a.position = b.position"
            " WHERE c.constraint_type = 'R'"
            " ORDER BY a.table_name, a.column_name",
        )
    if db.db_type == "sqlite":
        return []
    return [{"error": f"list_foreign_keys not supported for db_type={db.db_type!r}"}]


# ── get_row_counts ────────────────────────────────────────────────────────────

def get_row_counts(db: TargetDatabase) -> list[dict]:  # type: ignore[type-arg]
    """Return approximate row counts for all user tables using statistics catalogs.

    Reads optimizer statistics — no full table scans — so this is fast even on
    large tables. Counts may be slightly stale between statistics refreshes.
    Helps the AI agent understand data volume before writing queries.
    SQLite returns an empty list (no statistics catalog).
    """
    if db.db_type == "mysql":
        return _exec(
            db,
            "SELECT TABLE_NAME AS table_name,"
            "       COALESCE(TABLE_ROWS, 0) AS estimated_row_count"
            " FROM information_schema.TABLES"
            " WHERE TABLE_SCHEMA = DATABASE() AND TABLE_TYPE = 'BASE TABLE'"
            " ORDER BY TABLE_NAME",
        )
    if db.db_type in ("postgres", "postgresql"):
        return _exec(
            db,
            "SELECT c.relname AS table_name,"
            "       GREATEST(c.reltuples::BIGINT, 0) AS estimated_row_count"
            " FROM pg_catalog.pg_class c"
            " JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace"
            " WHERE c.relkind = 'r' AND n.nspname = 'public'"
            " ORDER BY c.relname",
        )
    if db.db_type == "mssql":
        return _exec(
            db,
            "SELECT t.name AS table_name, SUM(p.rows) AS estimated_row_count"
            " FROM sys.tables t"
            " JOIN sys.partitions p ON t.object_id = p.object_id"
            " WHERE p.index_id IN (0, 1)"
            " GROUP BY t.name"
            " ORDER BY t.name",
        )
    if db.db_type == "oracle":
        return _exec(
            db,
            "SELECT TABLE_NAME AS table_name,"
            "       COALESCE(NUM_ROWS, 0) AS estimated_row_count"
            " FROM ALL_TABLES"
            " ORDER BY TABLE_NAME",
        )
    if db.db_type == "sqlite":
        return []
    return [{"error": f"get_row_counts not supported for db_type={db.db_type!r}"}]
