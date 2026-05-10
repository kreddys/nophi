"""Integration tests for credential_check.py against live databases.

Each test is parameterized over MySQL, PostgreSQL, MSSQL, and Oracle via the
`target_db` fixture from conftest.py. Tests auto-skip for any engine that is
not reachable.

Two scenarios are covered for every dialect:
1. Admin / write-enabled credentials  → check must report violations.
2. Provisioned read-only credentials  → check must return an empty list.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import text

from app.core import credential_check
from app.core.crypto import encrypt_password
from app.models import TargetDatabase
from app.redaction.executor import _build_engine

# ── Per-dialect read-only user definition ────────────────────────────────────

# For Oracle we must connect as SYSTEM (password = ORACLE_PASSWORD in compose)
# because the nophi app-user does not have CREATE USER privilege.
_ORACLE_ADMIN_USER = "SYSTEM"
_ORACLE_ADMIN_PASSWORD = "nophi_test"

_RO_USERNAME = "nophi_ro"

# Per db_type: password to set for the read-only user
_RO_PASSWORD: dict[str, str] = {
    "mysql": "nophi_ro_test",
    "postgres": "nophi_ro_test",
    # Must not contain the login name "nophi_ro" — SQL Server rejects passwords
    # that are a substring of the account name (case-insensitive check).
    "mssql": "T3st!Read0nly#2",
    "oracle": "nophi_ro_test",
}


def _build_admin_engine_for(db: TargetDatabase, database_name: str):  # type: ignore[no-untyped-def]
    """Build an engine for *database_name* using the same host/port/creds as db."""
    override = TargetDatabase(
        id=db.id,
        name=db.name,
        db_type=db.db_type,
        host=db.host,
        port=db.port,
        database_name=database_name,
        username=db.username,
        password=db.password,
        is_active=True,
    )
    return _build_engine(override)


def _build_oracle_admin_engine(db: TargetDatabase):  # type: ignore[no-untyped-def]
    """Build an engine for the Oracle SYSTEM account (needed to CREATE USER)."""
    admin = TargetDatabase(
        id=uuid.uuid4(),
        name="oracle-admin",
        db_type="oracle",
        host=db.host,
        port=db.port,
        database_name=db.database_name,  # service_name = FREEPDB1
        username=_ORACLE_ADMIN_USER,
        password=encrypt_password(_ORACLE_ADMIN_PASSWORD),
        is_active=True,
    )
    return _build_engine(admin)


# ── Fixture: provision a read-only user, yield its TargetDatabase, clean up ──

@pytest.fixture()
def readonly_target_db(target_db: TargetDatabase) -> Iterator[TargetDatabase]:  # type: ignore[misc]
    """Provision a read-only user on target_db, yield its TargetDatabase, then clean up."""
    db_type = target_db.db_type
    ro_password = _RO_PASSWORD.get(db_type)
    if ro_password is None:
        pytest.skip(f"No read-only user setup defined for db_type={db_type!r}")

    _provision_ro_user(target_db, ro_password)

    ro_db = TargetDatabase(
        id=uuid.uuid4(),
        name=f"{target_db.name} (RO)",
        db_type=db_type,
        host=target_db.host,
        port=target_db.port,
        database_name=target_db.database_name,
        username=_RO_USERNAME,
        password=encrypt_password(ro_password),
        is_active=True,
    )

    try:
        yield ro_db
    finally:
        _teardown_ro_user(target_db)


def _provision_ro_user(db: TargetDatabase, ro_password: str) -> None:
    db_type = db.db_type

    if db_type == "mysql":
        engine = _build_engine(db)
        try:
            with engine.connect() as conn:
                conn.execute(
                    text(f"CREATE USER IF NOT EXISTS '{_RO_USERNAME}'@'%' IDENTIFIED BY '{ro_password}'")
                )
                conn.execute(
                    text(f"GRANT SELECT ON {db.database_name}.* TO '{_RO_USERNAME}'@'%'")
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
                        f"  IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = '{_RO_USERNAME}') THEN"
                        f"    CREATE ROLE {_RO_USERNAME} LOGIN PASSWORD '{ro_password}';"
                        f"  END IF;"
                        f"END $$"
                    )
                )
                conn.execute(
                    text(f"GRANT SELECT ON ALL TABLES IN SCHEMA public TO {_RO_USERNAME}")
                )
        finally:
            engine.dispose()

    elif db_type == "mssql":
        # CREATE LOGIN must run against master; CREATE USER runs in the target DB.
        master_engine = _build_admin_engine_for(db, "master")
        try:
            with master_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
                conn.execute(
                    text(
                        f"IF NOT EXISTS (SELECT * FROM sys.server_principals WHERE name = '{_RO_USERNAME}')"
                        f"  CREATE LOGIN {_RO_USERNAME} WITH PASSWORD = '{ro_password}'"
                    )
                )
        finally:
            master_engine.dispose()

        db_engine = _build_engine(db)
        try:
            with db_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
                conn.execute(
                    text(
                        f"IF NOT EXISTS (SELECT * FROM sys.database_principals WHERE name = '{_RO_USERNAME}')"
                        f"  CREATE USER {_RO_USERNAME} FOR LOGIN {_RO_USERNAME}"
                    )
                )
                conn.execute(text(f"EXEC sp_addrolemember 'db_datareader', '{_RO_USERNAME}'"))
        finally:
            db_engine.dispose()

    elif db_type == "oracle":
        admin_engine = _build_oracle_admin_engine(db)
        try:
            with admin_engine.connect() as conn:
                # CREATE USER / DROP USER in Oracle auto-commit as DDL.
                # Anonymous PL/SQL blocks require a trailing semicolon after END
                # when executed programmatically (unlike SQL*Plus which uses /).
                conn.execute(
                    text(
                        f"BEGIN"
                        f"  EXECUTE IMMEDIATE 'CREATE USER {_RO_USERNAME} IDENTIFIED BY {ro_password}';"
                        f"EXCEPTION WHEN OTHERS THEN"
                        f"  IF SQLCODE = -1920 THEN NULL; ELSE RAISE; END IF;"  # ORA-01920: user already exists
                        f"END;"
                    )
                )
                conn.execute(text(f"GRANT CREATE SESSION TO {_RO_USERNAME}"))
                for table in ("patients", "claims", "free_text_notes"):
                    conn.execute(
                        text(f"GRANT SELECT ON {db.username}.{table} TO {_RO_USERNAME}")
                    )
        finally:
            admin_engine.dispose()


def _teardown_ro_user(db: TargetDatabase) -> None:
    db_type = db.db_type

    if db_type == "mysql":
        engine = _build_engine(db)
        try:
            with engine.connect() as conn:
                conn.execute(text(f"DROP USER IF EXISTS '{_RO_USERNAME}'@'%'"))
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
                    text(f"REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM {_RO_USERNAME}")
                )
                conn.execute(text(f"DROP ROLE IF EXISTS {_RO_USERNAME}"))
        except Exception:
            pass
        finally:
            engine.dispose()

    elif db_type == "mssql":
        db_engine = _build_engine(db)
        try:
            with db_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
                conn.execute(
                    text(
                        f"IF EXISTS (SELECT * FROM sys.database_principals WHERE name = '{_RO_USERNAME}')"
                        f"  DROP USER {_RO_USERNAME}"
                    )
                )
        except Exception:
            pass
        finally:
            db_engine.dispose()

        master_engine = _build_admin_engine_for(db, "master")
        try:
            with master_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
                conn.execute(
                    text(
                        f"IF EXISTS (SELECT * FROM sys.server_principals WHERE name = '{_RO_USERNAME}')"
                        f"  DROP LOGIN {_RO_USERNAME}"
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
                conn.execute(
                    text(
                        f"BEGIN"
                        f"  EXECUTE IMMEDIATE 'DROP USER {_RO_USERNAME} CASCADE';"
                        f"EXCEPTION WHEN OTHERS THEN NULL;"
                        f"END;"
                    )
                )
        except Exception:
            pass
        finally:
            admin_engine.dispose()


# ── Tests ─────────────────────────────────────────────────────────────────────


def test_write_credentials_flagged(target_db: TargetDatabase) -> None:
    """Admin/root/sa/nophi credentials must be flagged as having write access."""
    violations = credential_check.check_readonly(target_db)
    assert violations, (
        f"Expected write privileges to be detected for {target_db.db_type!r} "
        f"admin user {target_db.username!r}, but got no violations. "
        f"The admin account may not have write-level grants — review the DB setup."
    )


def test_readonly_credentials_clean(readonly_target_db: TargetDatabase) -> None:
    """Provisioned read-only user must pass the check with no violations."""
    violations = credential_check.check_readonly(readonly_target_db)
    assert violations == [], (
        f"Expected no violations for read-only user on {readonly_target_db.db_type!r}, "
        f"but got: {violations}"
    )
