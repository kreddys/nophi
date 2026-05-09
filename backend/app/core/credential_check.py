"""Validate that target database credentials are read-only.

Called during TargetDatabase create/update when ENFORCE_DB_READONLY_CHECK=true.
Returns a list of discovered write-level privilege strings; empty means clean.

Connection errors are re-raised so the caller can surface them to the admin
as a 400 — if we cannot connect, we cannot certify the credentials are safe.
"""

from __future__ import annotations

import re

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.models import TargetDatabase

# Write-level privilege keywords to look for across dialects
_WRITE_PRIVS = frozenset({
    "INSERT", "UPDATE", "DELETE", "TRUNCATE",
    "CREATE", "DROP", "ALTER",
    "ALL PRIVILEGES", "ALL",
    "SUPER", "DBA",
})

# db_type values where user-level permissions don't exist — skip silently
_SKIP_DB_TYPES = frozenset({"sqlite"})

# db_type values this check supports
_SUPPORTED_DB_TYPES = frozenset({"mysql", "postgresql", "postgres", "mssql", "oracle"})


def check_readonly(db: TargetDatabase) -> list[str]:
    """Return a list of write-level privileges found for the credentials.

    Raises on connection failure so the caller can surface it as an error.
    Returns [] for unsupported/skip db_types without raising.
    """
    if (db.auth_type or "stored") == "windows_integrated":
        return []
    if db.db_type in _SKIP_DB_TYPES:
        return []
    if db.db_type not in _SUPPORTED_DB_TYPES:
        return []

    # Lazy import to avoid circular dependency (executor imports from core)
    from app.redaction.executor import _build_engine  # noqa: PLC0415

    engine = _build_engine(db)
    try:
        with engine.connect() as conn:
            if db.db_type == "mysql":
                return _check_mysql(conn)
            elif db.db_type in ("postgresql", "postgres"):
                return _check_postgres(conn)
            elif db.db_type == "mssql":
                return _check_mssql(conn)
            elif db.db_type == "oracle":
                return _check_oracle(conn)
    finally:
        engine.dispose()

    return []


# ── Per-dialect checks ────────────────────────────────────────────────────────


def _check_postgres(conn: Connection) -> list[str]:
    violations: list[str] = []

    row = conn.execute(
        text("SELECT usesuper FROM pg_catalog.pg_user WHERE usename = CURRENT_USER")
    ).first()
    if row and row[0]:
        violations.append("SUPERUSER")

    rows = conn.execute(
        text(
            "SELECT DISTINCT privilege_type"
            " FROM information_schema.role_table_grants"
            " WHERE grantee = CURRENT_USER"
            " AND privilege_type IN ('INSERT', 'UPDATE', 'DELETE', 'TRUNCATE')"
        )
    ).fetchall()
    violations.extend(r[0] for r in rows)

    return violations


def _check_mysql(conn: Connection) -> list[str]:
    rows = conn.execute(text("SHOW GRANTS FOR CURRENT_USER()")).fetchall()
    found: set[str] = set()

    for (grant,) in rows:
        # Format: GRANT <privs> ON <scope> TO '<user>'@'<host>' [WITH ...]
        match = re.match(r"GRANT\s+(.+?)\s+ON\s+", grant, re.IGNORECASE)
        if not match:
            continue
        privs_str = match.group(1).upper()
        for priv in _WRITE_PRIVS:
            if re.search(rf"\b{re.escape(priv)}\b", privs_str):
                found.add(priv)

    return sorted(found)


def _check_mssql(conn: Connection) -> list[str]:
    rows = conn.execute(
        text(
            "SELECT permission_name FROM fn_my_permissions(NULL, 'DATABASE')"
            " WHERE permission_name IN"
            " ('INSERT', 'UPDATE', 'DELETE', 'EXECUTE', 'CREATE TABLE', 'DROP TABLE', 'ALTER')"
        )
    ).fetchall()
    return [r[0] for r in rows]


def _check_oracle(conn: Connection) -> list[str]:
    violations: list[str] = []

    # System-level write privileges active in this session
    rows = conn.execute(
        text(
            "SELECT PRIVILEGE FROM SESSION_PRIVS"
            " WHERE PRIVILEGE IN ("
            "  'INSERT ANY TABLE', 'UPDATE ANY TABLE', 'DELETE ANY TABLE',"
            "  'DROP ANY TABLE', 'CREATE ANY TABLE', 'CREATE TABLE'"
            ")"
        )
    ).fetchall()
    violations.extend(r[0] for r in rows)

    # DBA and equivalent admin roles
    rows = conn.execute(
        text(
            "SELECT ROLE FROM SESSION_ROLES"
            " WHERE ROLE IN ('DBA', 'IMP_FULL_DATABASE', 'EXP_FULL_DATABASE')"
        )
    ).fetchall()
    violations.extend(r[0] for r in rows)

    # Table-specific DML grants received directly by this user.
    # ALL_TAB_PRIVS_RECD includes grants where GRANTEE is PUBLIC, which would
    # flag every Oracle user even for read-only accounts.  GRANTEE = USER
    # restricts to direct object grants to this account only.
    rows = conn.execute(
        text(
            "SELECT DISTINCT PRIVILEGE FROM ALL_TAB_PRIVS_RECD"
            " WHERE PRIVILEGE IN ('INSERT', 'UPDATE', 'DELETE')"
            " AND GRANTEE = USER"
            " AND ROWNUM <= 1"
        )
    ).fetchall()
    violations.extend(r[0] for r in rows)

    # Schema ownership implies implicit ALL privileges on owned tables regardless
    # of what SESSION_PRIVS shows (e.g. after RESOURCE role is revoked but tables
    # already exist). Any user who owns at least one table can write to it.
    row = conn.execute(
        text("SELECT COUNT(*) FROM USER_TABLES WHERE ROWNUM = 1")
    ).first()
    if row and row[0] > 0:
        violations.append("TABLE_OWNER")

    return violations
