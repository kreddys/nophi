import uuid

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.core.config import settings
from app.core.crypto import decrypt_password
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


# ── auth_type: stored credentials ─────────────────────────────────────────────


def test_create_stored_auth_requires_password(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    """Omitting password for auth_type='stored' must return 422."""
    data = {
        "name": random_lower_string(),
        "auth_type": "stored",
        "db_type": "postgresql",
        "host": "localhost",
        "port": 5432,
        "database_name": "mydb",
        "username": "nophi_ro",
        # password intentionally omitted
    }
    response = client.post(
        f"{settings.API_V1_STR}/databases/",
        headers=superuser_token_headers,
        json=data,
    )
    assert response.status_code == 422, response.json()


def test_create_stored_auth_response_has_auth_type(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    """Response for a stored-credentials database must include auth_type='stored'."""
    data = {
        "name": random_lower_string(),
        "auth_type": "stored",
        "db_type": "mysql",
        "host": "localhost",
        "port": 3306,
        "database_name": "mydb",
        "username": "nophi_ro",
        "password": "s3cret!",
    }
    response = client.post(
        f"{settings.API_V1_STR}/databases/",
        headers=superuser_token_headers,
        json=data,
    )
    assert response.status_code == 200, response.json()
    content = response.json()
    assert content["auth_type"] == "stored"
    assert content["username"] == "nophi_ro"
    assert "password" not in content


def test_create_stored_auth_defaults_to_stored_when_omitted(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    """When auth_type is not sent, the server must default to 'stored'."""
    data = {
        "name": random_lower_string(),
        "db_type": "mysql",
        "host": "localhost",
        "port": 3306,
        "database_name": "mydb",
        "username": "nophi_ro",
        "password": "s3cret!",
    }
    response = client.post(
        f"{settings.API_V1_STR}/databases/",
        headers=superuser_token_headers,
        json=data,
    )
    assert response.status_code == 200, response.json()
    assert response.json()["auth_type"] == "stored"


def test_create_stored_auth_password_is_encrypted_at_rest(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    """The password stored in the DB must be Fernet-encrypted, never plaintext."""
    from app.models import TargetDatabase
    from sqlmodel import select

    plaintext = "my-super-secret-password"
    data = {
        "name": random_lower_string(),
        "auth_type": "stored",
        "db_type": "mysql",
        "host": "localhost",
        "port": 3306,
        "database_name": "mydb",
        "username": "nophi_ro",
        "password": plaintext,
    }
    response = client.post(
        f"{settings.API_V1_STR}/databases/",
        headers=superuser_token_headers,
        json=data,
    )
    assert response.status_code == 200
    db_id = response.json()["id"]

    db_obj = db.get(TargetDatabase, uuid.UUID(db_id))
    assert db_obj is not None
    assert db_obj.password != plaintext, "Password must not be stored as plaintext"
    assert decrypt_password(db_obj.password) == plaintext  # type: ignore[arg-type]


def test_update_stored_auth_password_re_encrypts(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    """Updating the password must store the new value encrypted."""
    from app.models import TargetDatabase

    db_obj = create_random_database(db, auth_type="stored")
    new_password = "new-password-value"

    response = client.put(
        f"{settings.API_V1_STR}/databases/{db_obj.id}",
        headers=superuser_token_headers,
        json={"password": new_password},
    )
    assert response.status_code == 200

    db.refresh(db_obj)
    assert db_obj.password != new_password
    assert decrypt_password(db_obj.password) == new_password  # type: ignore[arg-type]


def test_update_stored_auth_blank_password_is_ignored(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    """Sending an empty string password on PUT must leave the existing password unchanged."""
    from app.models import TargetDatabase

    db_obj = create_random_database(db, auth_type="stored")
    original_encrypted = db_obj.password

    response = client.put(
        f"{settings.API_V1_STR}/databases/{db_obj.id}",
        headers=superuser_token_headers,
        json={"password": ""},
    )
    assert response.status_code == 200

    db.refresh(db_obj)
    assert db_obj.password == original_encrypted


# ── auth_type: windows_integrated ────────────────────────────────────────────


def test_create_windows_integrated_no_password_required(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    """windows_integrated with no username/password must be accepted (201-like 200)."""
    data = {
        "name": random_lower_string(),
        "auth_type": "windows_integrated",
        "db_type": "mssql",
        "host": "sqlserver.corp",
        "port": 1433,
        "database_name": "intake_db",
    }
    response = client.post(
        f"{settings.API_V1_STR}/databases/",
        headers=superuser_token_headers,
        json=data,
    )
    assert response.status_code == 200, response.json()
    content = response.json()
    assert content["auth_type"] == "windows_integrated"
    assert content["username"] is None
    assert "password" not in content


def test_create_windows_integrated_username_is_null_in_db(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    """username and password columns must be NULL for windows_integrated rows."""
    from app.models import TargetDatabase

    data = {
        "name": random_lower_string(),
        "auth_type": "windows_integrated",
        "db_type": "mssql",
        "host": "sqlserver.corp",
        "port": 1433,
        "database_name": "intake_db",
    }
    response = client.post(
        f"{settings.API_V1_STR}/databases/",
        headers=superuser_token_headers,
        json=data,
    )
    assert response.status_code == 200
    db_id = response.json()["id"]

    db_obj = db.get(TargetDatabase, uuid.UUID(db_id))
    assert db_obj is not None
    assert db_obj.username is None
    assert db_obj.password is None


def test_update_stored_to_windows_integrated(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    """A stored-credentials MSSQL database can be switched to windows_integrated."""
    from app.models import TargetDatabase

    db_obj = create_random_database(db, auth_type="stored")
    # Patch it to be MSSQL so the switch makes sense
    db_obj.db_type = "mssql"
    db.add(db_obj)
    db.commit()

    response = client.put(
        f"{settings.API_V1_STR}/databases/{db_obj.id}",
        headers=superuser_token_headers,
        json={"auth_type": "windows_integrated"},
    )
    assert response.status_code == 200, response.json()
    assert response.json()["auth_type"] == "windows_integrated"
