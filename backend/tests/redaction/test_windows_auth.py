"""Integration tests for Windows Integrated Authentication (Trusted Connection).

These tests connect to a real SQL Server using the OS-level process identity
(Kerberos/NTLM) — no username or password is supplied.  They are skipped
automatically unless the environment variable
``NOPHI_TEST_MSSQL_WINDOWS_AUTH_HOST`` is set to the target SQL Server host.

Environment variables:
    NOPHI_TEST_MSSQL_WINDOWS_AUTH_HOST  — SQL Server hostname/IP (required to run)
    NOPHI_TEST_MSSQL_WINDOWS_AUTH_PORT  — port (default: 1433)
    NOPHI_TEST_MSSQL_WINDOWS_AUTH_DB    — database name (default: master)

To run these tests locally on a domain-joined host:

    NOPHI_TEST_MSSQL_WINDOWS_AUTH_HOST=sqlserver.corp \\
    NOPHI_TEST_MSSQL_WINDOWS_AUTH_DB=intake_db \\
    uv run pytest tests/redaction/test_windows_auth.py -v
"""

from __future__ import annotations

import os
import uuid

import pytest

from app.models import TargetDatabase
from app.redaction import schema
from app.redaction.executor import _build_engine, execute_and_redact

# ── Fixtures / helpers ────────────────────────────────────────────────────────

_HOST = os.environ.get("NOPHI_TEST_MSSQL_WINDOWS_AUTH_HOST", "")
_PORT = int(os.environ.get("NOPHI_TEST_MSSQL_WINDOWS_AUTH_PORT", "1433"))
_DB = os.environ.get("NOPHI_TEST_MSSQL_WINDOWS_AUTH_DB", "master")

_skip_unless_configured = pytest.mark.skipif(
    not _HOST,
    reason=(
        "NOPHI_TEST_MSSQL_WINDOWS_AUTH_HOST is not set — "
        "skipping Windows Auth integration tests"
    ),
)


def _win_auth_db() -> TargetDatabase:
    return TargetDatabase(
        id=uuid.uuid4(),
        name="windows_auth_test",
        auth_type="windows_integrated",
        db_type="mssql",
        host=_HOST,
        port=_PORT,
        database_name=_DB,
        username=None,
        password=None,
        is_active=True,
    )


def _probe_connection(db: TargetDatabase) -> bool:
    """Return True if the engine can connect; used to skip on unreachable hosts."""
    from sqlalchemy import text

    try:
        engine = _build_engine(db)
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        engine.dispose()
        return True
    except Exception:
        return False


# ── Tests ─────────────────────────────────────────────────────────────────────


@_skip_unless_configured
def test_windows_auth_connection_succeeds() -> None:
    """The engine must connect and return a result for SELECT 1."""
    from sqlalchemy import text

    db = _win_auth_db()
    if not _probe_connection(db):
        pytest.skip(f"SQL Server at {_HOST}:{_PORT} is not reachable from this host")

    engine = _build_engine(db)
    try:
        with engine.connect() as conn:
            row = conn.execute(text("SELECT 1 AS val")).first()
        assert row is not None
        assert row[0] == 1
    finally:
        engine.dispose()


@_skip_unless_configured
def test_windows_auth_server_version_readable() -> None:
    """@@VERSION must be readable, proving real identity-based auth succeeded."""
    from sqlalchemy import text

    db = _win_auth_db()
    if not _probe_connection(db):
        pytest.skip(f"SQL Server at {_HOST}:{_PORT} is not reachable from this host")

    engine = _build_engine(db)
    try:
        with engine.connect() as conn:
            row = conn.execute(text("SELECT @@VERSION AS version")).first()
        assert row is not None
        version_str = str(row[0]).lower()
        assert "microsoft" in version_str or "sql server" in version_str, (
            f"Unexpected @@VERSION value: {row[0]!r}"
        )
    finally:
        engine.dispose()


@_skip_unless_configured
def test_windows_auth_execute_and_redact_simple_query() -> None:
    """execute_and_redact must run end-to-end using Windows Auth credentials."""
    db = _win_auth_db()
    if not _probe_connection(db):
        pytest.skip(f"SQL Server at {_HOST}:{_PORT} is not reachable from this host")

    result = execute_and_redact(db, "SELECT @@VERSION AS version", rules=[], max_rows=1)

    assert isinstance(result, dict)
    assert "columns" in result
    assert "rows" in result
    assert result["row_count"] >= 1
    assert "version" in result["columns"]


@_skip_unless_configured
def test_windows_auth_list_tables_returns_results() -> None:
    """schema.list_tables must succeed over a Windows Auth connection."""
    db = _win_auth_db()
    if not _probe_connection(db):
        pytest.skip(f"SQL Server at {_HOST}:{_PORT} is not reachable from this host")

    rows = schema.list_tables(db)

    assert isinstance(rows, list)
    assert not any("error" in r for r in rows), f"list_tables returned error rows: {rows}"


@_skip_unless_configured
def test_windows_auth_no_username_no_password_in_url() -> None:
    """The SQLAlchemy URL must carry no username or password for windows_integrated."""
    from unittest.mock import MagicMock, patch

    db = _win_auth_db()

    with patch("app.redaction.executor.create_engine") as mock_create:
        mock_create.return_value = MagicMock()
        _build_engine(db)

    url = mock_create.call_args.args[0]
    assert url.username is None, f"Expected no username in URL, got: {url.username!r}"
    assert url.password is None, f"Expected no password in URL, got: {url.password!r}"
    assert dict(url.query).get("trusted_connection") == "yes"


@_skip_unless_configured
def test_windows_auth_credential_check_is_skipped() -> None:
    """check_readonly must return [] for windows_integrated without touching the DB."""
    from unittest.mock import patch

    from app.core import credential_check

    db = _win_auth_db()

    with patch("app.redaction.executor._build_engine") as mock_build:
        result = credential_check.check_readonly(db)

    assert result == []
    mock_build.assert_not_called()
