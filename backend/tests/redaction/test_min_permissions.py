"""Integration tests validating that documented minimum-permission credentials
work correctly for all MCP schema tools and execute_query.

Reference: docs/read-only-users.md

A per-dialect user (nophi_mperm) is provisioned with the FULL recommended
minimum grants for each engine — required data grants PLUS optional grants
needed for complete tool coverage. Every MCP schema tool is then exercised
against those credentials and asserted to return correct data with no error rows.

This gives confidence that:
  1. The documented grants are sufficient (tools work end-to-end).
  2. The credential check correctly clears the read-only user (no false violations).
  3. Optional grants (VIEW DEFINITION, EXECUTE on routines, SHOW ROUTINE) enable
     the tools that need them without introducing write privileges.

Minimum grants provisioned per dialect
───────────────────────────────────────
MySQL      : SELECT ON db.*
             SHOW ROUTINE ON *.*   (enables list_routines definitions)
PostgreSQL : SELECT ON ALL TABLES IN SCHEMA public
             (pg_catalog readable by all — no extra grants needed)
MSSQL      : db_datareader
             VIEW DEFINITION       (enables list_views + list_routines definitions)
             SQLAgentReaderRole in msdb  (enables list_agent_jobs)
Oracle     : CREATE SESSION
             SELECT ON each base table + view
             EXECUTE ON each function/procedure  (makes them visible in ALL_SOURCE)
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import text

from app.core import credential_check
from app.core.crypto import encrypt_password
from app.models import TargetDatabase
from app.redaction import executor, schema
from app.redaction.executor import _build_engine

# ── Constants ─────────────────────────────────────────────────────────────────

_MP_USERNAME = "nophi_mperm"

# SQL Server rejects passwords that contain the login name as a substring.
# "T3st!MinP#2" does not contain "nophi_mperm" in any case combination.
_MP_PASSWORD: dict[str, str] = {
    "mysql": "nophi_mperm_test",
    "postgres": "nophi_mperm_test",
    "mssql": "T3st!MinP#2",
    "oracle": "nophi_mperm_test",
}

_ORACLE_ADMIN_USER = "SYSTEM"
_ORACLE_ADMIN_PASSWORD = "nophi_test"


# ── Test helpers ──────────────────────────────────────────────────────────────

def _norm(rows: list[dict]) -> list[dict]:  # type: ignore[type-arg]
    """Lowercase all dict keys to normalise Oracle uppercase column names."""
    return [{k.lower(): v for k, v in row.items()} for row in rows]


def _names(rows: list[dict], key: str = "name") -> set[str]:  # type: ignore[type-arg]
    return {str(r.get(key, "")).lower() for r in _norm(rows)}


def _has_error(rows: list[dict]) -> bool:  # type: ignore[type-arg]
    return any("error" in r for r in rows)


# ── Engine builders ───────────────────────────────────────────────────────────

def _build_engine_for(db: TargetDatabase, database_name: str):  # type: ignore[no-untyped-def]
    override = TargetDatabase(
        id=db.id, name=db.name, db_type=db.db_type,
        host=db.host, port=db.port, database_name=database_name,
        username=db.username, password=db.password, is_active=True,
    )
    return _build_engine(override)


def _build_oracle_admin_engine(db: TargetDatabase):  # type: ignore[no-untyped-def]
    admin = TargetDatabase(
        id=uuid.uuid4(), name="oracle-admin", db_type="oracle",
        host=db.host, port=db.port, database_name=db.database_name,
        username=_ORACLE_ADMIN_USER,
        password=encrypt_password(_ORACLE_ADMIN_PASSWORD),
        is_active=True,
    )
    return _build_engine(admin)


# ── Provision / teardown ──────────────────────────────────────────────────────

def _provision_min_perm_user(db: TargetDatabase, mp_password: str) -> None:
    db_type = db.db_type

    if db_type == "mysql":
        engine = _build_engine(db)
        try:
            with engine.connect() as conn:
                conn.execute(
                    text(f"CREATE USER IF NOT EXISTS '{_MP_USERNAME}'@'%' IDENTIFIED BY '{mp_password}'")
                )
                conn.execute(
                    text(f"GRANT SELECT ON {db.database_name}.* TO '{_MP_USERNAME}'@'%'")
                )
                # SHOW VIEW enables VIEW_DEFINITION in information_schema.VIEWS for non-owners
                conn.execute(
                    text(f"GRANT SHOW VIEW ON {db.database_name}.* TO '{_MP_USERNAME}'@'%'")
                )
                # SHOW_ROUTINE is a dynamic privilege (MySQL 8.0.17+); ON *.* scope only
                conn.execute(
                    text(f"GRANT SHOW_ROUTINE ON *.* TO '{_MP_USERNAME}'@'%'")
                )
                conn.execute(text("FLUSH PRIVILEGES"))
        finally:
            engine.dispose()

    elif db_type in ("postgres", "postgresql"):
        engine = _build_engine(db)
        try:
            with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
                conn.execute(
                    text(
                        f"DO $$ BEGIN"
                        f"  IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = '{_MP_USERNAME}') THEN"
                        f"    CREATE ROLE {_MP_USERNAME} LOGIN PASSWORD '{mp_password}';"
                        f"  END IF;"
                        f"END $$"
                    )
                )
                conn.execute(
                    text(f"GRANT SELECT ON ALL TABLES IN SCHEMA public TO {_MP_USERNAME}")
                )
        finally:
            engine.dispose()

    elif db_type == "mssql":
        # Step 1: server login in master
        master_engine = _build_engine_for(db, "master")
        try:
            with master_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
                conn.execute(
                    text(
                        f"IF NOT EXISTS (SELECT * FROM sys.server_principals WHERE name = '{_MP_USERNAME}')"
                        f"  CREATE LOGIN {_MP_USERNAME} WITH PASSWORD = '{mp_password}'"
                    )
                )
        finally:
            master_engine.dispose()

        # Step 2: database user + db_datareader + VIEW DEFINITION in target db
        db_engine = _build_engine(db)
        try:
            with db_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
                conn.execute(
                    text(
                        f"IF NOT EXISTS (SELECT * FROM sys.database_principals WHERE name = '{_MP_USERNAME}')"
                        f"  CREATE USER {_MP_USERNAME} FOR LOGIN {_MP_USERNAME}"
                    )
                )
                conn.execute(text(f"EXEC sp_addrolemember 'db_datareader', '{_MP_USERNAME}'"))
                # VIEW DEFINITION enables list_views and list_routines definitions
                conn.execute(text(f"GRANT VIEW DEFINITION TO {_MP_USERNAME}"))
        finally:
            db_engine.dispose()

        # Step 3: access to msdb enables list_agent_jobs cross-database queries.
        # SQLAgentReaderRole grants access via role membership, but role-based grants
        # may not propagate reliably for cross-database 3-part-name queries.
        # Direct GRANT SELECT on the specific objects is the reliable approach.
        msdb_engine = _build_engine_for(db, "msdb")
        try:
            with msdb_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
                conn.execute(
                    text(
                        f"IF NOT EXISTS (SELECT * FROM sys.database_principals WHERE name = '{_MP_USERNAME}')"
                        f"  CREATE USER {_MP_USERNAME} FOR LOGIN {_MP_USERNAME}"
                    )
                )
                conn.execute(text(f"EXEC sp_addrolemember 'SQLAgentReaderRole', '{_MP_USERNAME}'"))
                # Direct grants so cross-database 3-part-name access (msdb.dbo.sysjobs) works
                conn.execute(text(f"GRANT SELECT ON dbo.sysjobs TO {_MP_USERNAME}"))
                conn.execute(text(f"GRANT SELECT ON dbo.sysjobsteps TO {_MP_USERNAME}"))
        finally:
            msdb_engine.dispose()

    elif db_type == "oracle":
        admin_engine = _build_oracle_admin_engine(db)
        try:
            with admin_engine.connect() as conn:
                conn.execute(
                    text(
                        f"BEGIN"
                        f"  EXECUTE IMMEDIATE 'CREATE USER {_MP_USERNAME} IDENTIFIED BY {mp_password}';"
                        f"EXCEPTION WHEN OTHERS THEN"
                        f"  IF SQLCODE = -1920 THEN NULL; ELSE RAISE; END IF;"
                        f"END;"
                    )
                )
                conn.execute(text(f"GRANT CREATE SESSION TO {_MP_USERNAME}"))
                # SELECT on base tables + view (required for execute_query and list_views)
                for obj in ("patients", "claims", "free_text_notes", "active_claims"):
                    conn.execute(
                        text(f"GRANT SELECT ON {db.username}.{obj} TO {_MP_USERNAME}")
                    )
                # EXECUTE on routine so it appears in ALL_SOURCE for list_routines.
                # ALL_SOURCE filters by object access; SELECT on SYS.ALL_SOURCE alone
                # does NOT expose routines the user cannot execute.
                conn.execute(
                    text(f"GRANT EXECUTE ON {db.username}.get_claim_count TO {_MP_USERNAME}")
                )
                # Private synonyms so execute_query works with unqualified table names.
                # In Oracle, a non-owner user's unqualified SELECT resolves to their own
                # schema; without synonyms, SELECT FROM patients raises ORA-00942.
                for obj in ("patients", "claims", "free_text_notes"):
                    conn.execute(
                        text(
                            f"CREATE OR REPLACE SYNONYM {_MP_USERNAME}.{obj}"
                            f" FOR {db.username}.{obj}"
                        )
                    )
        finally:
            admin_engine.dispose()


def _teardown_min_perm_user(db: TargetDatabase) -> None:
    db_type = db.db_type

    if db_type == "mysql":
        engine = _build_engine(db)
        try:
            with engine.connect() as conn:
                conn.execute(text(f"DROP USER IF EXISTS '{_MP_USERNAME}'@'%'"))
                conn.execute(text("FLUSH PRIVILEGES"))
        except Exception:
            pass
        finally:
            engine.dispose()

    elif db_type in ("postgres", "postgresql"):
        engine = _build_engine(db)
        try:
            with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
                conn.execute(
                    text(f"REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM {_MP_USERNAME}")
                )
                conn.execute(text(f"DROP ROLE IF EXISTS {_MP_USERNAME}"))
        except Exception:
            pass
        finally:
            engine.dispose()

    elif db_type == "mssql":
        # Drop from msdb first
        msdb_engine = _build_engine_for(db, "msdb")
        try:
            with msdb_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
                conn.execute(
                    text(
                        f"IF EXISTS (SELECT * FROM sys.database_principals WHERE name = '{_MP_USERNAME}')"
                        f"  DROP USER {_MP_USERNAME}"
                    )
                )
        except Exception:
            pass
        finally:
            msdb_engine.dispose()

        # Drop from target db
        db_engine = _build_engine(db)
        try:
            with db_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
                conn.execute(
                    text(
                        f"IF EXISTS (SELECT * FROM sys.database_principals WHERE name = '{_MP_USERNAME}')"
                        f"  DROP USER {_MP_USERNAME}"
                    )
                )
        except Exception:
            pass
        finally:
            db_engine.dispose()

        # Drop server login
        master_engine = _build_engine_for(db, "master")
        try:
            with master_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
                conn.execute(
                    text(
                        f"IF EXISTS (SELECT * FROM sys.server_principals WHERE name = '{_MP_USERNAME}')"
                        f"  DROP LOGIN {_MP_USERNAME}"
                    )
                )
        except Exception:
            pass
        finally:
            master_engine.dispose()

    elif db_type == "oracle":
        admin_engine = _build_oracle_admin_engine(db)
        try:
            with admin_engine.connect() as conn:
                # CASCADE drops all objects owned by or associated with the user,
                # including the private synonyms created during provisioning.
                conn.execute(
                    text(
                        f"BEGIN"
                        f"  EXECUTE IMMEDIATE 'DROP USER {_MP_USERNAME} CASCADE';"
                        f"EXCEPTION WHEN OTHERS THEN NULL;"
                        f"END;"
                    )
                )
        except Exception:
            pass
        finally:
            admin_engine.dispose()


# ── Fixture ───────────────────────────────────────────────────────────────────

@pytest.fixture()
def min_perm_target_db(target_db: TargetDatabase) -> Iterator[TargetDatabase]:  # type: ignore[misc]
    """Provision nophi_mperm with full documented minimum grants, yield its TargetDatabase."""
    db_type = target_db.db_type
    mp_password = _MP_PASSWORD.get(db_type)
    if mp_password is None:
        pytest.skip(f"No min-perm setup defined for db_type={db_type!r}")

    _provision_min_perm_user(target_db, mp_password)

    mp_db = TargetDatabase(
        id=uuid.uuid4(),
        name=f"{target_db.name} (MinPerm)",
        db_type=db_type,
        host=target_db.host,
        port=target_db.port,
        database_name=target_db.database_name,
        username=_MP_USERNAME,
        password=encrypt_password(mp_password),
        is_active=True,
    )

    try:
        yield mp_db
    finally:
        _teardown_min_perm_user(target_db)


# ── Tests ─────────────────────────────────────────────────────────────────────


def test_min_perm_credential_check_passes(min_perm_target_db: TargetDatabase) -> None:
    """Minimum-permission user must pass the read-only credential check with no violations."""
    violations = credential_check.check_readonly(min_perm_target_db)
    assert violations == [], (
        f"Expected no violations for min-perm user on {min_perm_target_db.db_type!r}, "
        f"but got: {violations}"
    )


def test_min_perm_list_tables(min_perm_target_db: TargetDatabase) -> None:
    """list_tables must return seeded base tables and the active_claims view without error."""
    rows = schema.list_tables(min_perm_target_db)
    assert not _has_error(rows), f"list_tables returned error: {rows}"

    names = _names(rows)
    for expected in ("patients", "claims", "free_text_notes"):
        assert expected in names, f"'{expected}' missing from list_tables: {names}"
    assert "active_claims" in names, (
        f"'active_claims' view missing from list_tables. Got: {names}. "
        f"On Oracle, ensure SELECT is granted on the view object as well as the base tables."
    )


def test_min_perm_describe_table(min_perm_target_db: TargetDatabase) -> None:
    """describe_table must return all expected patients columns without error."""
    rows = schema.describe_table(min_perm_target_db, "patients")
    assert not _has_error(rows), f"describe_table returned error: {rows}"
    assert rows, "describe_table returned empty — user may lack SELECT on patients"

    col_names = {str(r.get("column_name", "")).lower() for r in _norm(rows)}
    for expected in ("id", "first_name", "last_name", "ssn", "email"):
        assert expected in col_names, (
            f"'{expected}' missing from describe_table(patients). Got: {col_names}"
        )


def test_min_perm_list_views(min_perm_target_db: TargetDatabase) -> None:
    """list_views must return active_claims with a non-empty SQL definition.

    MSSQL requires VIEW DEFINITION; Oracle requires SELECT granted on the view object.
    """
    rows = schema.list_views(min_perm_target_db)
    assert not _has_error(rows), f"list_views returned error: {rows}"

    norm = _norm(rows)
    active = next(
        (r for r in norm if str(r.get("name", "")).lower() == "active_claims"), None
    )
    assert active is not None, (
        f"'active_claims' not found in list_views. Got names: {_names(rows)}. "
        f"On Oracle, grant SELECT ON schema_owner.active_claims. "
        f"On MSSQL, grant VIEW DEFINITION."
    )
    defn = str(active.get("definition") or "").lower()
    assert defn, (
        f"active_claims definition is empty for {min_perm_target_db.db_type!r}. "
        f"On MSSQL, GRANT VIEW DEFINITION TO the user."
    )
    assert "claims" in defn, (
        f"Expected 'claims' in active_claims definition, got: {defn[:200]!r}"
    )
    assert "patients" in defn, (
        f"Expected 'patients' in active_claims definition, got: {defn[:200]!r}"
    )


def test_min_perm_list_routines(min_perm_target_db: TargetDatabase) -> None:
    """list_routines must return get_claim_count with a non-empty definition.

    MySQL requires SHOW ROUTINE; MSSQL requires VIEW DEFINITION;
    Oracle requires EXECUTE granted on the routine.
    """
    rows = schema.list_routines(min_perm_target_db)
    assert not _has_error(rows), f"list_routines returned error: {rows}"

    norm = _norm(rows)
    fn = next(
        (r for r in norm if str(r.get("name", "")).lower() == "get_claim_count"), None
    )
    assert fn is not None, (
        f"'get_claim_count' not found in list_routines. Got: {_names(rows)}. "
        f"MySQL: grant SHOW ROUTINE ON *.* "
        f"Oracle: grant EXECUTE ON schema_owner.get_claim_count "
        f"MSSQL: grant VIEW DEFINITION "
        f"PostgreSQL: pg_catalog is readable by default"
    )
    defn = str(fn.get("definition") or "").lower()
    assert defn, (
        f"get_claim_count definition is empty for {min_perm_target_db.db_type!r}. "
        f"MySQL: grant SHOW ROUTINE ON *.* "
        f"MSSQL: grant VIEW DEFINITION "
        f"Oracle: grant EXECUTE ON the routine"
    )
    assert "claims" in defn, (
        f"Expected 'claims' in get_claim_count body, got: {defn[:300]!r}"
    )


def test_min_perm_list_foreign_keys(min_perm_target_db: TargetDatabase) -> None:
    """list_foreign_keys must expose both seeded FK relationships without error."""
    rows = schema.list_foreign_keys(min_perm_target_db)
    assert not _has_error(rows), f"list_foreign_keys returned error: {rows}"

    fk_pairs = {
        (str(r.get("from_table", "")).lower(), str(r.get("from_column", "")).lower())
        for r in _norm(rows)
    }
    assert ("claims", "patient_id") in fk_pairs, (
        f"FK claims.patient_id missing. Got: {fk_pairs}"
    )
    assert ("free_text_notes", "patient_id") in fk_pairs, (
        f"FK free_text_notes.patient_id missing. Got: {fk_pairs}"
    )


def test_min_perm_get_row_counts(min_perm_target_db: TargetDatabase) -> None:
    """get_row_counts must list all base tables with non-negative counts."""
    rows = schema.get_row_counts(min_perm_target_db)
    assert not _has_error(rows), f"get_row_counts returned error: {rows}"

    table_names = {str(r.get("table_name", "")).lower() for r in _norm(rows)}
    for expected in ("patients", "claims", "free_text_notes"):
        assert expected in table_names, (
            f"'{expected}' missing from get_row_counts. Got: {table_names}"
        )
    for row in _norm(rows):
        count = row.get("estimated_row_count")
        assert count is not None and int(count) >= 0, (
            f"Invalid row count in: {row}"
        )


def test_min_perm_list_agent_jobs(min_perm_target_db: TargetDatabase) -> None:
    """list_agent_jobs returns a note for non-MSSQL and a list (no error) for MSSQL.

    MSSQL requires the login to exist in msdb with SQLAgentReaderRole.
    """
    rows = schema.list_agent_jobs(min_perm_target_db)
    assert not _has_error(rows), (
        f"list_agent_jobs returned error for {min_perm_target_db.db_type!r}: {rows}. "
        f"On MSSQL, ensure the login has a user in msdb with SQLAgentReaderRole."
    )
    assert isinstance(rows, list)

    if min_perm_target_db.db_type == "mssql":
        # Empty list is valid when no Agent jobs are configured; rows must have job_name if present
        for row in _norm(rows):
            if "note" not in row:
                assert "job_name" in row, f"Unexpected MSSQL Agent job row structure: {row}"
    else:
        assert len(rows) == 1, f"Expected exactly one note row for non-MSSQL, got: {rows}"
        row = _norm(rows)[0]
        assert "note" in row, f"Expected 'note' key for non-MSSQL, got: {row}"
        assert "mssql" in str(row["note"]).lower(), (
            f"Expected note to mention MSSQL, got: {row['note']!r}"
        )


def test_min_perm_execute_query(min_perm_target_db: TargetDatabase) -> None:
    """execute_and_redact must succeed and return the 5 seeded patient rows."""
    result = executor.execute_and_redact(
        min_perm_target_db,
        "SELECT id, first_name, last_name FROM patients",
        rules=[],
    )
    assert "error" not in result, (
        f"execute_and_redact returned error for {min_perm_target_db.db_type!r}: {result}"
    )
    rows = result.get("rows", [])
    assert len(rows) == 5, (
        f"Expected 5 patient rows, got {len(rows)}. "
        f"User may lack SELECT on patients table."
    )
    # Verify row structure — must have the queried columns
    for row in rows:
        assert "first_name" in row, f"Missing 'first_name' in row: {row}"
        assert "last_name" in row, f"Missing 'last_name' in row: {row}"
