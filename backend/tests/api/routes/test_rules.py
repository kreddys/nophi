import uuid

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.core.config import settings
from tests.utils.database import create_random_database
from tests.utils.rule import create_random_rule
from tests.utils.utils import random_lower_string


def test_create_rule(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    db_obj = create_random_database(db)
    data = {
        "database_id": str(db_obj.id),
        "table_name": "users",
        "column_name": "email",
        "phi_type": "EMAIL",
        "is_active": True,
    }
    response = client.post(
        f"{settings.API_V1_STR}/rules/",
        headers=superuser_token_headers,
        json=data,
    )
    assert response.status_code == 200
    content = response.json()
    assert content["table_name"] == data["table_name"]
    assert content["column_name"] == data["column_name"]
    assert content["phi_type"] == data["phi_type"]
    assert content["database_id"] == data["database_id"]
    assert "id" in content


def test_create_rule_db_not_found(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    data = {
        "database_id": str(uuid.uuid4()),
        "table_name": "users",
        "column_name": "email",
        "phi_type": "EMAIL",
        "is_active": True,
    }
    response = client.post(
        f"{settings.API_V1_STR}/rules/",
        headers=superuser_token_headers,
        json=data,
    )
    assert response.status_code == 404
    content = response.json()
    assert content["detail"] == "Target database not found"


def test_read_rule(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    db_obj = create_random_database(db)
    rule_obj = create_random_rule(db, db_obj.id)
    response = client.get(
        f"{settings.API_V1_STR}/rules/{rule_obj.id}",
        headers=superuser_token_headers,
    )
    assert response.status_code == 200
    content = response.json()
    assert content["table_name"] == rule_obj.table_name
    assert content["id"] == str(rule_obj.id)


def test_read_rule_not_found(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    response = client.get(
        f"{settings.API_V1_STR}/rules/{uuid.uuid4()}",
        headers=superuser_token_headers,
    )
    assert response.status_code == 404
    content = response.json()
    assert content["detail"] == "Rule not found"


def test_read_rules(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    db_obj = create_random_database(db)
    create_random_rule(db, db_obj.id)
    create_random_rule(db, db_obj.id)
    response = client.get(
        f"{settings.API_V1_STR}/rules/",
        headers=superuser_token_headers,
    )
    assert response.status_code == 200
    content = response.json()
    assert len(content["data"]) >= 2


def test_read_rules_by_database(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    db_obj = create_random_database(db)
    db_obj2 = create_random_database(db)
    create_random_rule(db, db_obj.id)
    create_random_rule(db, db_obj.id)
    create_random_rule(db, db_obj2.id)

    response = client.get(
        f"{settings.API_V1_STR}/rules/?database_id={db_obj.id}",
        headers=superuser_token_headers,
    )
    assert response.status_code == 200
    content = response.json()
    assert len(content["data"]) == 2
    assert content["count"] == 2


def test_update_rule(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    db_obj = create_random_database(db)
    rule_obj = create_random_rule(db, db_obj.id)
    data = {"table_name": "new_table", "is_active": False}
    response = client.put(
        f"{settings.API_V1_STR}/rules/{rule_obj.id}",
        headers=superuser_token_headers,
        json=data,
    )
    assert response.status_code == 200
    content = response.json()
    assert content["table_name"] == data["table_name"]
    assert content["is_active"] == data["is_active"]
    assert content["id"] == str(rule_obj.id)


def test_update_rule_not_found(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    data = {"table_name": "new_table"}
    response = client.put(
        f"{settings.API_V1_STR}/rules/{uuid.uuid4()}",
        headers=superuser_token_headers,
        json=data,
    )
    assert response.status_code == 404
    content = response.json()
    assert content["detail"] == "Rule not found"


def test_delete_rule(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    db_obj = create_random_database(db)
    rule_obj = create_random_rule(db, db_obj.id)
    response = client.delete(
        f"{settings.API_V1_STR}/rules/{rule_obj.id}",
        headers=superuser_token_headers,
    )
    assert response.status_code == 200
    content = response.json()
    assert content["message"] == "Rule deleted successfully"


def test_delete_rule_not_found(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    response = client.delete(
        f"{settings.API_V1_STR}/rules/{uuid.uuid4()}",
        headers=superuser_token_headers,
    )
    assert response.status_code == 404
    content = response.json()
    assert content["detail"] == "Rule not found"
