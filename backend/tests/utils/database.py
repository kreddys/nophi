from sqlmodel import Session

from app.core.crypto import encrypt_password
from app.models import TargetDatabase, TargetDatabaseCreate
from tests.utils.utils import random_lower_string


def create_random_database(session: Session) -> TargetDatabase:
    password = random_lower_string()
    db_in = TargetDatabaseCreate(
        name=random_lower_string(),
        db_type="postgresql",
        host="localhost",
        port=5432,
        database_name=random_lower_string(),
        username=random_lower_string(),
        password=password,
        description="A test database",
        is_active=True,
    )
    
    data = db_in.model_dump()
    data["password"] = encrypt_password(data["password"])
    db_obj = TargetDatabase.model_validate(data)
    
    session.add(db_obj)
    session.commit()
    session.refresh(db_obj)
    return db_obj
