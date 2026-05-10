import uuid
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.core.config import settings
from tests.utils.database import create_random_database


def test_execute_query(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    db_obj = create_random_database(db)
    
    data = {
        "database_id": str(db_obj.id),
        "sql": "SELECT * FROM users",
        "max_rows": 10
    }
    
    mock_result = {
        "columns": ["id", "email"],
        "rows": [{"id": 1, "email": "[REDACTED EMAIL]"}],
        "row_count": 1,
        "redacted_count": 1,
        "redacted_by": {
            "l1_rules": 1,
            "l2_regex": 0,
            "l3_model": 0
        }
    }
    
    with patch("app.api.routes.query.executor.execute_and_redact", return_value=mock_result):
        response = client.post(
            f"{settings.API_V1_STR}/query/",
            headers=superuser_token_headers,
            json=data,
        )
        
    assert response.status_code == 200
    content = response.json()
    assert content["columns"] == mock_result["columns"]
    assert content["rows"] == mock_result["rows"]
    assert content["row_count"] == mock_result["row_count"]


def test_execute_query_db_not_found(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    data = {
        "database_id": str(uuid.uuid4()),
        "sql": "SELECT * FROM users",
        "max_rows": 10
    }
    
    response = client.post(
        f"{settings.API_V1_STR}/query/",
        headers=superuser_token_headers,
        json=data,
    )
    
    assert response.status_code == 404
    content = response.json()
    assert content["detail"] == "Target database not found"


def test_execute_query_executor_error(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    db_obj = create_random_database(db)
    
    data = {
        "database_id": str(db_obj.id),
        "sql": "SELECT * FROM users",
        "max_rows": 10
    }
    
    with patch("app.api.routes.query.executor.execute_and_redact", side_effect=Exception("DB Error")):
        response = client.post(
            f"{settings.API_V1_STR}/query/",
            headers=superuser_token_headers,
            json=data,
        )

    assert response.status_code == 400
    content = response.json()
    # Unsafe errors are sanitized — raw message must NOT appear in the
    # response, but an error_id should be returned to look up the audit log.
    assert "DB Error" not in content["detail"]
    assert "Query execution failed" in content["detail"]
    assert "error_id=" in content["detail"]
