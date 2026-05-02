"""Unit tests for executor helper functions."""

import uuid
from unittest.mock import MagicMock, patch

from app.core.crypto import encrypt_password
from app.models import TargetDatabase
from app.redaction.executor import (
    _QUERY_TIMEOUT,
    _connect,
    _deduplicate_names,
    execute_and_redact,
)

# ---------------------------------------------------------------------------
# _deduplicate_names
# ---------------------------------------------------------------------------


def _fields(*names: str) -> list[MagicMock]:
    fields = []
    for n in names:
        m = MagicMock()
        m.name = n
        fields.append(m)
    return fields


def test_dedup_no_duplicates() -> None:
    assert _deduplicate_names(_fields("id", "name", "ssn")) == ["id", "name", "ssn"]


def test_dedup_simple_duplicate() -> None:
    assert _deduplicate_names(_fields("id", "id")) == ["id", "id_1"]


def test_dedup_triple_duplicate() -> None:
    assert _deduplicate_names(_fields("id", "id", "id")) == ["id", "id_1", "id_2"]


def test_dedup_suffix_collision_with_existing_column() -> None:
    """Column 'id_1' already exists; duplicate 'id' must not overwrite it."""
    result = _deduplicate_names(_fields("id", "id_1", "id"))
    assert result == ["id", "id_1", "id_2"]
    assert len(set(result)) == 3  # all unique


def test_dedup_suffix_collision_chain() -> None:
    """id, id_1, id_2 all exist; next duplicate id must become id_3."""
    result = _deduplicate_names(_fields("id", "id_1", "id_2", "id"))
    assert result == ["id", "id_1", "id_2", "id_3"]
    assert len(set(result)) == 4


def test_dedup_unrelated_columns_unchanged() -> None:
    result = _deduplicate_names(_fields("ssn", "dob", "name", "ssn"))
    assert result[0] == "ssn"
    assert result[3] == "ssn_1"
    assert result[1] == "dob"
    assert result[2] == "name"


# ---------------------------------------------------------------------------
# Connection timeouts
# ---------------------------------------------------------------------------


def test_connect_includes_read_and_write_timeouts() -> None:
    """_connect must pass read_timeout and write_timeout to pymysql.connect."""
    db = TargetDatabase(
        id=uuid.uuid4(), name="x", host="localhost", port=3306,
        username="user", password=encrypt_password("pass"), database_name="db",
        db_type="mysql", is_active=True,
    )
    with patch("app.redaction.executor.pymysql.connect") as mock_connect:
        mock_connect.side_effect = Exception("no real connection needed")
        try:
            _connect(db)
        except Exception:
            pass
        call_kwargs = mock_connect.call_args.kwargs
        assert call_kwargs["read_timeout"] == _QUERY_TIMEOUT
        assert call_kwargs["write_timeout"] == _QUERY_TIMEOUT
        assert call_kwargs["connect_timeout"] == 10


# ---------------------------------------------------------------------------
# cursor._result None guard
# ---------------------------------------------------------------------------


def test_none_result_returns_empty() -> None:
    """If cursor._result is None, execute_and_redact returns an empty result."""
    db = TargetDatabase(
        id=uuid.uuid4(), name="x", host="localhost", port=3306,
        username="user", password=encrypt_password("pass"), database_name="db",
        db_type="mysql", is_active=True,
    )

    mock_cursor = MagicMock()
    mock_cursor.__enter__ = lambda s: s
    mock_cursor.__exit__ = MagicMock(return_value=False)
    mock_cursor._result = None

    mock_conn = MagicMock()
    mock_conn.cursor.return_value = mock_cursor

    with patch("app.redaction.executor.pymysql.connect", return_value=mock_conn):
        result = execute_and_redact(db, "SELECT 1", [])

    assert result == {"columns": [], "rows": [], "row_count": 0, "redacted_count": 0}
