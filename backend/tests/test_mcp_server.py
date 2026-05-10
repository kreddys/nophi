import uuid
from unittest.mock import patch

from sqlmodel import Session

from app.mcp_server import execute_query, list_databases
from tests.utils.database import create_random_database
from tests.utils.rule import create_random_rule


def test_list_databases(db: Session) -> None:
    # First, let's create a database
    db_obj = create_random_database(db)
    
    # Call the tool function
    result = list_databases()
    
    # Ensure it's in the results
    assert isinstance(result, list)
    found = next((d for d in result if d["id"] == str(db_obj.id)), None)
    
    assert found is not None
    assert found["name"] == db_obj.name
    assert "password" not in found


def test_execute_query_tool_invalid_db() -> None:
    result = execute_query("SELECT * FROM users", str(uuid.uuid4()))
    assert "error" in result
    assert "not found" in result["error"]


def test_execute_query_tool_invalid_format() -> None:
    result = execute_query("SELECT * FROM users", "not-a-uuid")
    assert "error" in result
    assert "Invalid database_id format" in result["error"]


def test_execute_query_tool_non_select() -> None:
    result = execute_query("UPDATE users SET name='x'", str(uuid.uuid4()))
    assert "error" in result
    assert "Only SELECT queries are allowed" in result["error"]


@patch("app.redaction.executor.execute_and_redact")
def test_execute_query_tool_success(mock_executor, db: Session) -> None:
    db_obj = create_random_database(db)
    create_random_rule(db, db_obj.id)
    
    mock_result = {
        "columns": ["id"],
        "rows": [{"id": 1}],
        "row_count": 1,
        "redacted_count": 0,
        "redacted_by": {"l1_rules": 0, "l2_regex": 0, "l3_model": 0}
    }
    mock_executor.return_value = mock_result
    
    result = execute_query("SELECT id FROM users", str(db_obj.id))
    
    assert "error" not in result
    assert result == mock_result
    mock_executor.assert_called_once()


@patch("app.redaction.executor.execute_and_redact", side_effect=Exception("DB connection failed"))
def test_execute_query_tool_executor_error(mock_executor, db: Session) -> None:
    db_obj = create_random_database(db)

    result = execute_query("SELECT * FROM users", str(db_obj.id))

    assert "error" in result
    # Unsafe errors are sanitized — the raw message must NOT appear in the
    # response. The audit log holds the full error text, keyed by error_id.
    assert "DB connection failed" not in result["error"]
    assert "Query execution failed" in result["error"]
    assert "error_id=" in result["error"]
