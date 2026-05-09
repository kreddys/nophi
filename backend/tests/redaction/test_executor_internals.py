"""Unit tests for executor helper functions."""

import uuid
from unittest.mock import MagicMock, patch

from app.core.crypto import encrypt_password
from app.models import TargetDatabase
from app.redaction.executor import (
    _QUERY_TIMEOUT,
    _build_engine,
    _deduplicate_names,
    _resolve_column_origins,
    execute_and_redact,
)

# ---------------------------------------------------------------------------
# _deduplicate_names
# ---------------------------------------------------------------------------


def test_dedup_no_duplicates() -> None:
    assert _deduplicate_names(["id", "name", "ssn"]) == ["id", "name", "ssn"]


def test_dedup_simple_duplicate() -> None:
    assert _deduplicate_names(["id", "id"]) == ["id", "id_1"]


def test_dedup_triple_duplicate() -> None:
    assert _deduplicate_names(["id", "id", "id"]) == ["id", "id_1", "id_2"]


def test_dedup_suffix_collision_with_existing_column() -> None:
    result = _deduplicate_names(["id", "id_1", "id"])
    assert result == ["id", "id_1", "id_2"]
    assert len(set(result)) == 3


def test_dedup_suffix_collision_chain() -> None:
    result = _deduplicate_names(["id", "id_1", "id_2", "id"])
    assert result == ["id", "id_1", "id_2", "id_3"]
    assert len(set(result)) == 4


def test_dedup_unrelated_columns_unchanged() -> None:
    result = _deduplicate_names(["ssn", "dob", "name", "ssn"])
    assert result == ["ssn", "dob", "name", "ssn_1"]


# ---------------------------------------------------------------------------
# _resolve_column_origins
# ---------------------------------------------------------------------------


def test_origins_simple_column() -> None:
    result = dict(_resolve_column_origins("SELECT ssn FROM patients"))
    assert result["ssn"] == {"table": "patients", "column": "ssn"}


def test_origins_alias() -> None:
    result = dict(_resolve_column_origins("SELECT ssn AS social FROM patients"))
    assert result["social"] == {"table": "patients", "column": "ssn"}


def test_origins_table_alias() -> None:
    result = dict(_resolve_column_origins("SELECT p.ssn FROM patients p"))
    assert result["ssn"] == {"table": "patients", "column": "ssn"}


def test_origins_aliased_column_with_table_alias() -> None:
    result = dict(_resolve_column_origins("SELECT p.ssn AS social FROM patients p"))
    assert result["social"] == {"table": "patients", "column": "ssn"}


def test_origins_join() -> None:
    sql = "SELECT p.ssn, c.note FROM patients p JOIN clinical_notes c ON p.id = c.patient_id"
    result = dict(_resolve_column_origins(sql))
    assert result["ssn"] == {"table": "patients", "column": "ssn"}
    assert result["note"] == {"table": "clinical_notes", "column": "note"}


def test_origins_cte() -> None:
    sql = "WITH recent AS (SELECT ssn FROM patients) SELECT recent.ssn FROM recent"
    result = dict(_resolve_column_origins(sql))
    assert result["ssn"] == {"table": "patients", "column": "ssn"}


def test_origins_subquery() -> None:
    sql = "SELECT x.ssn FROM (SELECT ssn FROM patients) AS x"
    result = dict(_resolve_column_origins(sql))
    assert result["ssn"] == {"table": "patients", "column": "ssn"}


def test_origins_star_returns_none() -> None:
    result = _resolve_column_origins("SELECT * FROM patients")
    assert result == [("*", None)]


def test_origins_invalid_sql_returns_empty() -> None:
    assert _resolve_column_origins("NOT VALID SQL !!!") == []


# ---------------------------------------------------------------------------
# _build_engine — connection timeouts
# ---------------------------------------------------------------------------


def test_build_engine_mysql_includes_read_write_timeouts() -> None:
    db = TargetDatabase(
        id=uuid.uuid4(), name="x", host="localhost", port=3306,
        username="user", password=encrypt_password("pass"), database_name="db",
        db_type="mysql", is_active=True,
    )
    with patch("app.redaction.executor.create_engine") as mock_create:
        mock_create.return_value = MagicMock()
        _build_engine(db)
        _, kwargs = mock_create.call_args
        connect_args = kwargs.get("connect_args", {})
        assert connect_args.get("read_timeout") == _QUERY_TIMEOUT
        assert connect_args.get("write_timeout") == _QUERY_TIMEOUT
        assert connect_args.get("connect_timeout") == 10


# ---------------------------------------------------------------------------
# _build_engine — windows_integrated auth
# ---------------------------------------------------------------------------


def test_build_engine_windows_integrated_uses_trusted_connection() -> None:
    """URL must use trusted_connection=yes with no username/password."""
    db = TargetDatabase(
        id=uuid.uuid4(), name="x", host="sqlserver.corp", port=1433,
        database_name="intake_db", db_type="mssql",
        auth_type="windows_integrated", username=None, password=None,
        is_active=True,
    )
    with patch("app.redaction.executor.create_engine") as mock_create:
        mock_create.return_value = MagicMock()
        _build_engine(db)

    url = mock_create.call_args.args[0]
    assert url.drivername == "mssql+pymssql"
    assert url.host == "sqlserver.corp"
    assert url.database == "intake_db"
    assert url.username is None
    assert url.password is None
    assert dict(url.query).get("trusted_connection") == "yes"


def test_build_engine_windows_integrated_connect_args() -> None:
    """connect_args must include timeout and login_timeout, no extra keys."""
    db = TargetDatabase(
        id=uuid.uuid4(), name="x", host="sqlserver.corp", port=1433,
        database_name="intake_db", db_type="mssql",
        auth_type="windows_integrated", username=None, password=None,
        is_active=True,
    )
    with patch("app.redaction.executor.create_engine") as mock_create:
        mock_create.return_value = MagicMock()
        _build_engine(db)

    connect_args = mock_create.call_args.kwargs["connect_args"]
    assert connect_args["timeout"] == 10
    assert connect_args["login_timeout"] == 10
    # No credentials in connect_args — trusted_connection is in the URL query string
    assert "user" not in connect_args
    assert "password" not in connect_args


def test_build_engine_windows_integrated_rejects_non_mssql() -> None:
    """Windows Integrated Auth on a non-MSSQL engine must raise ValueError."""
    for bad_db_type in ("postgresql", "mysql", "oracle", "sqlite"):
        db = TargetDatabase(
            id=uuid.uuid4(), name="x", host="host", port=5432,
            database_name="db", db_type=bad_db_type,
            auth_type="windows_integrated", username=None, password=None,
            is_active=True,
        )
        try:
            _build_engine(db)
        except ValueError as exc:
            assert "mssql" in str(exc).lower(), f"Expected mssql mention in error, got: {exc}"
        else:
            raise AssertionError(f"Expected ValueError for db_type={bad_db_type!r}")


def test_build_engine_stored_auth_still_uses_credentials() -> None:
    """auth_type='stored' must still pass username and decrypted password to URL."""
    db = TargetDatabase(
        id=uuid.uuid4(), name="x", host="sqlserver.corp", port=1433,
        database_name="intake_db", db_type="mssql",
        auth_type="stored",
        username="nophi_ro", password=encrypt_password("s3cr3t"),
        is_active=True,
    )
    with patch("app.redaction.executor.create_engine") as mock_create:
        mock_create.return_value = MagicMock()
        _build_engine(db)

    url = mock_create.call_args.args[0]
    assert url.username == "nophi_ro"
    assert url.password is not None
    assert "trusted_connection" not in dict(url.query)


# ---------------------------------------------------------------------------
# cursor._result None guard — empty result set
# ---------------------------------------------------------------------------


def test_empty_result_returns_empty() -> None:
    db = TargetDatabase(
        id=uuid.uuid4(), name="x", host="localhost", port=3306,
        username="user", password=encrypt_password("pass"), database_name="db",
        db_type="mysql", is_active=True,
    )

    mock_result = MagicMock()
    mock_result.keys.return_value = []
    mock_result.fetchmany.return_value = []

    mock_conn = MagicMock()
    mock_conn.__enter__ = lambda s: s
    mock_conn.__exit__ = MagicMock(return_value=False)
    mock_conn.execute.return_value = mock_result

    mock_engine = MagicMock()
    mock_engine.connect.return_value = mock_conn

    with patch("app.redaction.executor._build_engine", return_value=mock_engine):
        result = execute_and_redact(db, "SELECT 1", [])

    assert result == {
        "columns": [], "rows": [], "row_count": 0, "redacted_count": 0,
        "redacted_by": {"l1_rules": 0, "l2_regex": 0, "l3_model": 0},
    }
