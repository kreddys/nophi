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
