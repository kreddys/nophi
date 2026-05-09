"""Unit tests for credential_check.py.

All tests use mocked SQLAlchemy connections — no real DB required.
"""

import uuid
from unittest.mock import MagicMock, patch

import pytest

from app.core import credential_check
from app.core.crypto import encrypt_password
from app.models import TargetDatabase


def _make_db(db_type: str) -> TargetDatabase:
    return TargetDatabase(
        id=uuid.uuid4(),
        name="Test",
        db_type=db_type,
        host="localhost",
        port=5432,
        database_name="testdb",
        username="user",
        password=encrypt_password("secret"),
    )


def _mock_conn(fetchall_results: list, first_result=None):
    """Build a mock Connection whose execute().fetchall() / .first() returns the given data."""
    result = MagicMock()
    result.fetchall.return_value = fetchall_results
    result.first.return_value = first_result
    conn = MagicMock()
    conn.execute.return_value = result
    return conn


# ── Windows Integrated Auth: always skip without connecting ───────────────────


def test_windows_integrated_skipped_without_connecting():
    db = TargetDatabase(
        id=uuid.uuid4(), name="x", host="sqlserver.corp", port=1433,
        database_name="intake_db", db_type="mssql",
        auth_type="windows_integrated", username=None, password=None,
        is_active=True,
    )
    with patch("app.redaction.executor._build_engine") as mock_build:
        result = credential_check.check_readonly(db)

    assert result == []
    mock_build.assert_not_called()


# ── SQLite: always skip ───────────────────────────────────────────────────────


def test_sqlite_skipped():
    db = _make_db("sqlite")
    assert credential_check.check_readonly(db) == []


# ── Unknown db_type: skip without raising ────────────────────────────────────


def test_unknown_db_type_skipped():
    db = _make_db("fakedb")
    assert credential_check.check_readonly(db) == []


# ── PostgreSQL ────────────────────────────────────────────────────────────────


def test_postgres_clean_credentials():
    conn = _mock_conn(fetchall_results=[], first_result=(False,))
    db = _make_db("postgresql")

    with patch("app.core.credential_check._check_postgres", return_value=[]):
        with patch("app.redaction.executor._build_engine") as mock_engine:
            mock_engine.return_value.__enter__ = MagicMock()
            engine = MagicMock()
            engine.connect.return_value.__enter__ = lambda s: conn
            engine.connect.return_value.__exit__ = MagicMock(return_value=False)
            mock_engine.return_value = engine
            result = credential_check.check_readonly(db)

    assert result == []


def test_check_postgres_superuser():
    conn = _mock_conn(fetchall_results=[], first_result=(True,))
    violations = credential_check._check_postgres(conn)
    assert "SUPERUSER" in violations


def test_check_postgres_no_superuser_no_dml():
    # first() returns non-super, fetchall returns no DML rows
    result_mock = MagicMock()
    result_mock.first.return_value = (False,)
    result_mock.fetchall.return_value = []
    conn = MagicMock()
    conn.execute.return_value = result_mock

    violations = credential_check._check_postgres(conn)
    assert violations == []


def test_check_postgres_dml_grants():
    call_count = 0

    def side_effect(_query):
        nonlocal call_count
        mock = MagicMock()
        if call_count == 0:
            # First call: pg_user (superuser check)
            mock.first.return_value = (False,)
        else:
            # Second call: role_table_grants
            mock.fetchall.return_value = [("INSERT",), ("DELETE",)]
        call_count += 1
        return mock

    conn = MagicMock()
    conn.execute.side_effect = side_effect

    violations = credential_check._check_postgres(conn)
    assert "INSERT" in violations
    assert "DELETE" in violations


# ── MySQL ─────────────────────────────────────────────────────────────────────


def test_check_mysql_readonly():
    conn = _mock_conn(fetchall_results=[
        ("GRANT SELECT ON `intake_db`.* TO 'reader'@'%'",),
    ])
    assert credential_check._check_mysql(conn) == []


def test_check_mysql_write_privs():
    conn = _mock_conn(fetchall_results=[
        ("GRANT SELECT, INSERT, UPDATE ON *.* TO 'user'@'%'",),
    ])
    violations = credential_check._check_mysql(conn)
    assert "INSERT" in violations
    assert "UPDATE" in violations


def test_check_mysql_all_privileges():
    conn = _mock_conn(fetchall_results=[
        ("GRANT ALL PRIVILEGES ON *.* TO 'root'@'%' WITH GRANT OPTION",),
    ])
    violations = credential_check._check_mysql(conn)
    assert "ALL PRIVILEGES" in violations


def test_check_mysql_multiple_grant_rows():
    conn = _mock_conn(fetchall_results=[
        ("GRANT USAGE ON *.* TO 'user'@'%'",),
        ("GRANT SELECT ON `mydb`.* TO 'user'@'%'",),
        ("GRANT DELETE ON `mydb`.`patients` TO 'user'@'%'",),
    ])
    violations = credential_check._check_mysql(conn)
    assert "DELETE" in violations
    assert "INSERT" not in violations


# ── MSSQL ─────────────────────────────────────────────────────────────────────


def test_check_mssql_readonly():
    conn = _mock_conn(fetchall_results=[])
    assert credential_check._check_mssql(conn) == []


def test_check_mssql_write_privs():
    conn = _mock_conn(fetchall_results=[("INSERT",), ("UPDATE",)])
    violations = credential_check._check_mssql(conn)
    assert "INSERT" in violations
    assert "UPDATE" in violations


# ── Oracle ────────────────────────────────────────────────────────────────────


def _oracle_side_effect(fetchall_results: list, user_tables_count: int = 0):
    """Build a side-effect function for the four Oracle execute() calls:
    1. SESSION_PRIVS  (fetchall)
    2. SESSION_ROLES  (fetchall)
    3. ALL_TAB_PRIVS_RECD (fetchall)
    4. USER_TABLES count (first)
    """
    idx = [0]
    four_results = fetchall_results + [(user_tables_count,)]  # 4th is first(), not fetchall()

    def side_effect(_query):
        mock = MagicMock()
        result = four_results[idx[0]]
        idx[0] += 1
        if isinstance(result, list):
            mock.fetchall.return_value = result
        else:
            # scalar row for USER_TABLES
            mock.first.return_value = result
        return mock

    return side_effect


def test_check_oracle_readonly():
    conn = MagicMock()
    conn.execute.side_effect = _oracle_side_effect([[], [], []], user_tables_count=0)
    assert credential_check._check_oracle(conn) == []


def test_check_oracle_dba_role():
    conn = MagicMock()
    conn.execute.side_effect = _oracle_side_effect(
        [[], [("DBA",)], []],  # SESSION_PRIVS, SESSION_ROLES, ALL_TAB_PRIVS_RECD
        user_tables_count=0,
    )
    violations = credential_check._check_oracle(conn)
    assert "DBA" in violations


def test_check_oracle_table_dml():
    conn = MagicMock()
    conn.execute.side_effect = _oracle_side_effect(
        [[], [], [("INSERT",)]],
        user_tables_count=0,
    )
    violations = credential_check._check_oracle(conn)
    assert "INSERT" in violations


def test_check_oracle_table_owner():
    """User who owns tables must be flagged even with no explicit privilege grants."""
    conn = MagicMock()
    conn.execute.side_effect = _oracle_side_effect(
        [[], [], []],
        user_tables_count=3,  # owns 3 tables → TABLE_OWNER
    )
    violations = credential_check._check_oracle(conn)
    assert "TABLE_OWNER" in violations


# ── Connection failure ────────────────────────────────────────────────────────


def test_connection_failure_propagates():
    db = _make_db("postgresql")
    with patch("app.redaction.executor._build_engine") as mock_build:
        engine = MagicMock()
        engine.connect.side_effect = Exception("connection refused")
        mock_build.return_value = engine

        with pytest.raises(Exception, match="connection refused"):
            credential_check.check_readonly(db)
