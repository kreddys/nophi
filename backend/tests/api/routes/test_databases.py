import uuid

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.core.config import settings
from tests.utils.database import create_random_database
from tests.utils.utils import random_lower_string


def test_create_database(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    data = {
        "name": "Test DB",
        "db_type": "mysql",
        "host": "localhost",
        "port": 3306,
        "database_name": "test_db",
        "username": "user123",
        "password": "secretpassword",
        "description": "My test description",
        "is_active": True,
    }
    response = client.post(
        f"{settings.API_V1_STR}/databases/",
        headers=superuser_token_headers,
        json=data,
    )
    assert response.status_code == 200
    content = response.json()
    assert content["name"] == data["name"]
    assert content["db_type"] == data["db_type"]
    assert content["host"] == data["host"]
    assert content["database_name"] == data["database_name"]
    assert content["username"] == data["username"]
    assert "password" not in content  # Password should not be returned in Public model
    assert "id" in content


def test_read_database(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    db_obj = create_random_database(db)
    response = client.get(
        f"{settings.API_V1_STR}/databases/{db_obj.id}",
        headers=superuser_token_headers,
    )
    assert response.status_code == 200
    content = response.json()
    assert content["name"] == db_obj.name
    assert content["db_type"] == db_obj.db_type
    assert content["id"] == str(db_obj.id)


def test_read_database_not_found(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    response = client.get(
        f"{settings.API_V1_STR}/databases/{uuid.uuid4()}",
        headers=superuser_token_headers,
    )
    assert response.status_code == 404
    content = response.json()
    assert content["detail"] == "Database not found"


def test_read_databases(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    create_random_database(db)
    create_random_database(db)
    response = client.get(
        f"{settings.API_V1_STR}/databases/",
        headers=superuser_token_headers,
    )
    assert response.status_code == 200
    content = response.json()
    assert len(content["data"]) >= 2
    assert "count" in content


def test_update_database(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    db_obj = create_random_database(db)
    data = {"name": "Updated DB Name", "host": "127.0.0.1"}
    response = client.put(
        f"{settings.API_V1_STR}/databases/{db_obj.id}",
        headers=superuser_token_headers,
        json=data,
    )
    assert response.status_code == 200
    content = response.json()
    assert content["name"] == data["name"]
    assert content["host"] == data["host"]
    assert content["id"] == str(db_obj.id)


def test_update_database_not_found(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    data = {"name": "Updated DB Name"}
    response = client.put(
        f"{settings.API_V1_STR}/databases/{uuid.uuid4()}",
        headers=superuser_token_headers,
        json=data,
    )
    assert response.status_code == 404
    content = response.json()
    assert content["detail"] == "Database not found"


def test_delete_database(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    db_obj = create_random_database(db)
    response = client.delete(
        f"{settings.API_V1_STR}/databases/{db_obj.id}",
        headers=superuser_token_headers,
    )
    assert response.status_code == 200
    content = response.json()
    assert content["message"] == "Database deleted successfully"


def test_delete_database_not_found(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    response = client.delete(
        f"{settings.API_V1_STR}/databases/{uuid.uuid4()}",
        headers=superuser_token_headers,
    )
    assert response.status_code == 404
    content = response.json()
    assert content["detail"] == "Database not found"
