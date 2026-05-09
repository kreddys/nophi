import os
import uuid

import pytest
from sqlalchemy import text

from app.core.crypto import encrypt_password
from app.models import TargetDatabase
from app.redaction.executor import _build_engine

DATABASES = {
    "mysql": {
        "db_type": "mysql",
        "name": "Test MySQL",
        "host": os.getenv("TEST_MYSQL_HOST", "mysql"),
        "port": int(os.getenv("TEST_MYSQL_PORT", 3306)),
        "username": "root",
        "password": "nophi_test",
        "database_name": "intake_db",
    },
    "postgres": {
        "db_type": "postgres",
        "name": "Test PostgreSQL",
        "host": os.getenv("TEST_POSTGRES_HOST", "db"),
        "port": int(os.getenv("TEST_POSTGRES_PORT", 5432)),
        "username": "postgres",
        "password": "VwOGtqaanB48QQ5z1N_xgfT9GTqvsKq9mTiNn5q17L0",
        "database_name": "intake_db",
    },
    "mssql": {
        "db_type": "mssql",
        "name": "Test SQL Server",
        "host": os.getenv("TEST_MSSQL_HOST", "sqlserver"),
        "port": int(os.getenv("TEST_MSSQL_PORT", 1433)),
        "username": "sa",
        "password": "Nophi_test_123!",
        "database_name": "intake_db",
    },
    "oracle": {
        "db_type": "oracle",
        "name": "Test Oracle",
        "host": os.getenv("TEST_ORACLE_HOST", "oracle"),
        "port": int(os.getenv("TEST_ORACLE_PORT", 1521)),
        "username": "nophi",
        "password": "nophi_test",
        "database_name": "FREEPDB1",
    },
}

def _get_working_host(db_config: dict[str, object]) -> str | None:
    for host in [db_config["host"], "localhost"]:
        target_db = TargetDatabase(
            id=uuid.uuid4(),
            password=encrypt_password(str(db_config["password"])),
            **{k: v for k, v in db_config.items() if k not in ("password", "host")}
        )
        target_db.host = str(host)
        engine = _build_engine(target_db)
        try:
            with engine.connect() as conn:
                # Oracle requires FROM DUAL; other databases accept bare SELECT 1.
                probe = "SELECT 1 FROM DUAL" if db_config.get("db_type") == "oracle" else "SELECT 1"
                conn.execute(text(probe))
            return str(host)
        except Exception:
            pass
    return None

@pytest.fixture(params=list(DATABASES.values()), ids=list(DATABASES.keys()))
def target_db(request) -> TargetDatabase:
    """Provides a parameterized target database to run the test against.
    
    Skips the test if the target database is not reachable.
    """
    db_config = request.param
    working_host = _get_working_host(db_config)
    
    if not working_host:
        pytest.skip(f"Database {db_config['db_type']} is not reachable on host {db_config['host']} or localhost.")
        
    return TargetDatabase(
        id=uuid.uuid4(),
        password=encrypt_password(str(db_config["password"])),
        host=working_host,
        **{k: v for k, v in db_config.items() if k not in ("password", "host")}
    )
