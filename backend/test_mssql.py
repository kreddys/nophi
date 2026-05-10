import os
import uuid
from sqlalchemy import text
from app.models import TargetDatabase
from app.redaction.executor import _build_engine
from app.core.crypto import encrypt_password

target_db = TargetDatabase(
    id=uuid.uuid4(),
    name="Test SQL Server",
    db_type="mssql",
    host="sqlserver",
    port=1433,
    username="sa",
    password=encrypt_password("Nophi_test_123!"),
    database_name="intake_db"
)
engine = _build_engine(target_db)
try:
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    print("Success")
except Exception as e:
    print(f"Failed: {e}")
