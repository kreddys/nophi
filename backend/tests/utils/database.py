from sqlmodel import Session

from app.core.crypto import encrypt_password
from app.models import TargetDatabase
from tests.utils.utils import random_lower_string


def create_random_database(session: Session, auth_type: str = "stored") -> TargetDatabase:
    data: dict = {
        "name": random_lower_string(),
        "auth_type": auth_type,
        "db_type": "postgresql",
        "host": "localhost",
        "port": 5432,
        "database_name": random_lower_string(),
        "description": "A test database",
        "is_active": True,
    }
    if auth_type == "stored":
        data["username"] = random_lower_string()
        data["password"] = encrypt_password(random_lower_string())
    elif auth_type == "windows_integrated":
        data["db_type"] = "mssql"

    db_obj = TargetDatabase.model_validate(data)
    session.add(db_obj)
    session.commit()
    session.refresh(db_obj)
    return db_obj
