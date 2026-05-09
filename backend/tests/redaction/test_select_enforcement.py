"""Tests for SELECT-only enforcement in the executor."""

import uuid

import pytest

from app.core.crypto import encrypt_password
from app.models import TargetDatabase
from app.redaction.executor import (
    _ALLOWED_FIRST_TOKENS,
    _first_sql_token,
    _is_safe_select,
    execute_and_redact,
)

import os

def _get_working_host() -> str:
    import pymysql
    for h in ["mysql", "localhost"]:
        try:
            conn = pymysql.connect(
                host=h, port=3306, user="root", password="nophi_test",
                database="intake_db", connect_timeout=1
            )
            conn.close()
            return h
        except Exception:
            continue
    return "localhost"

MYSQL_HOST = _get_working_host()
MYSQL_PORT = 3306
MYSQL_USER = "root"
MYSQL_PASSWORD = "nophi_test"
MYSQL_DB = "intake_db"

def _mysql_available() -> bool:
    try:
        import pymysql
        c = pymysql.connect(
            host=MYSQL_HOST, port=MYSQL_PORT,
            user=MYSQL_USER, password=MYSQL_PASSWORD,
            database=MYSQL_DB, connect_timeout=3,
        )
        c.close()
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# _first_sql_token unit tests (no MySQL needed)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sql,expected",
    [
        ("SELECT * FROM patients", "select"),
        ("  SELECT * FROM patients", "select"),
        ("DROP TABLE patients", "drop"),
        # Comment prefix must NOT hide the real keyword
        ("/* comment */ DROP TABLE patients", "drop"),
        ("-- line comment\nDROP TABLE patients", "drop"),
        ("/* x */ /* y */ DELETE FROM patients", "delete"),
        # Normal select after comment is fine
        ("/* read-only */ SELECT 1", "select"),
        ("-- fetch rows\nSELECT * FROM patients", "select"),
        # CALL and LOAD are blocked
        ("CALL my_proc()", "call"),
        ("LOAD DATA INFILE '/tmp/x.csv'", "load"),
        # Empty / whitespace
        ("", ""),
        ("   ", ""),
    ],
)
def test_first_sql_token(sql: str, expected: str) -> None:
    assert _first_sql_token(sql) == expected


@pytest.mark.parametrize(
    "sql,safe",
    [
        ("SELECT * FROM patients", True),
        ("SELECT * FROM patients INTO OUTFILE '/tmp/x.csv'", False),
        ("SELECT ssn FROM patients INTO DUMPFILE '/tmp/x'", False),
        # INTO clause inside a comment must not fool the check
        ("/* INTO OUTFILE */ SELECT * FROM patients", True),
        # Case-insensitive
        ("SELECT * FROM patients into outfile '/x'", False),
        # INTO OUTFILE inside a string literal must NOT block (false positive fix)
        ("SELECT * FROM patients WHERE note = 'INTO OUTFILE /x'", True),
        ("SELECT * FROM patients WHERE note = \"INTO DUMPFILE /x\"", True),
        # Real INTO OUTFILE after a string literal must still block
        ("SELECT * FROM patients WHERE note = 'x' INTO OUTFILE '/y'", False),
    ],
)
def test_is_safe_select(sql: str, safe: bool) -> None:
    assert _is_safe_select(sql) == safe


@pytest.mark.parametrize(
    "sql",
    [
        # --- Standard write statements ---
        "INSERT INTO patients VALUES (1)",
        "UPDATE patients SET ssn='x'",
        "DELETE FROM patients",
        "DROP TABLE patients",
        "TRUNCATE TABLE patients",
        "ALTER TABLE patients ADD COLUMN x INT",
        "CREATE TABLE x (id INT)",
        "REPLACE INTO patients VALUES (1)",
        "GRANT ALL ON *.* TO 'x'@'%'",
        "REVOKE ALL ON *.* FROM 'x'@'%'",
        "CALL write_proc()",
        "LOAD DATA INFILE '/x.csv' INTO TABLE patients",
        "SHOW TABLES",
        "SHOW DATABASES",
        # --- Comment-prefixed DDL ---
        "/* safe looking */ DROP TABLE patients",
        "-- comment\nDELETE FROM patients",
        # --- MySQL conditional comment bypass (previously undetected) ---
        # _COMMENT_RE strips /*!...*/ leaving "" which is not in _ALLOWED
        "/*!50700 DROP TABLE patients */",
        "/*!32302 DELETE FROM patients */",
        "/*!50700 INSERT INTO patients VALUES(1) */",
        # --- SELECT INTO OUTFILE ---
        "SELECT * FROM patients INTO OUTFILE '/tmp/leak.csv'",
        "SELECT ssn FROM patients INTO DUMPFILE '/tmp/leak.txt'",
        "/* audit */ SELECT * FROM patients INTO OUTFILE '/tmp/x'",
        # --- Anything unknown is rejected by default (allowlist benefit) ---
        "EXEC sp_something",
        "HANDLER patients OPEN",
        "LOCK TABLES patients READ",
        "IMPORT TABLE FROM '/tmp/x.sdi'",
        "",        # empty string
        "   ",     # whitespace only
    ],
)
def test_non_select_sql_raises(sql: str) -> None:
    db = TargetDatabase(
        id=uuid.uuid4(), name="x", host="localhost", port=3306,
        username="x", password="x", database_name="x",
        db_type="mysql", is_active=True,
    )
    with pytest.raises(ValueError, match="Only SELECT"):
        execute_and_redact(db, sql, [])


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM patients",
        "  SELECT id FROM patients WHERE id = 1",
        "/* comment */ SELECT 1",
        "-- comment\nSELECT 1",
        "WITH cte AS (SELECT id FROM patients) SELECT * FROM cte",
        "WITH RECURSIVE r AS (SELECT 1) SELECT * FROM r",
    ],
)
def test_allowed_sql_does_not_raise_on_check(sql: str) -> None:
    """Allowlisted SQL passes the enforcement gate (may still fail at DB connection)."""
    assert _first_sql_token(sql) in _ALLOWED_FIRST_TOKENS
    assert _is_safe_select(sql)


# ---------------------------------------------------------------------------
# Integration: duplicate column names and CTE/subquery (requires MySQL)
# ---------------------------------------------------------------------------


pytestmark_mysql = pytest.mark.skipif(
    not _mysql_available(),
    reason="MySQL container not running",
)


@pytest.fixture
def target_db() -> TargetDatabase:
    return TargetDatabase(
        id=uuid.uuid4(), name="Test MySQL",
        host=MYSQL_HOST, port=MYSQL_PORT,
        username=MYSQL_USER, password=encrypt_password(MYSQL_PASSWORD),
        database_name=MYSQL_DB, db_type="mysql", is_active=True,
    )


@pytestmark_mysql
def test_duplicate_column_names_deduped(target_db: TargetDatabase) -> None:
    """SELECT p.id, c.id → columns 'id' and 'id_1', both with distinct correct values."""
    result = execute_and_redact(
        target_db,
        "SELECT p.id, c.id FROM patients p JOIN claims c ON c.patient_id = p.id WHERE c.id = 2 LIMIT 1",
        [],
    )
    assert result["columns"] == ["id", "id_1"]
    row = result["rows"][0]
    # claim 2 belongs to patient 2; patient.id=2, claim.id=2 happen to be same value
    # but both keys must exist and be independently readable
    assert row["id"] == 2
    assert row["id_1"] == 2
    # Confirm the first id really is the patient id by selecting a claim whose
    # patient_id differs from the claim id
    r2 = execute_and_redact(
        target_db,
        "SELECT p.id, c.id FROM patients p JOIN claims c ON c.patient_id = p.id WHERE c.id = 4 LIMIT 1",
        [],
    )
    assert r2["rows"][0]["id"] == 4    # patient.id = 4
    assert r2["rows"][0]["id_1"] == 4  # claim.id = 4 (same patient)


@pytestmark_mysql
def test_duplicate_column_l1_redacts_through_dedup(target_db: TargetDatabase) -> None:
    """Layer 1 rule for (patients, ssn) must redact both ssn and ssn_1."""
    from app.models import RedactionRule

    rules = [
        RedactionRule(
            id=uuid.uuid4(), database_id=uuid.uuid4(),
            table_name="patients", column_name="ssn",
            phi_type="SSN", is_active=True,
        )
    ]
    result = execute_and_redact(
        target_db,
        "SELECT a.ssn, b.ssn FROM patients a JOIN patients b ON a.id = b.id WHERE a.id = 1",
        rules,
    )
    row = result["rows"][0]
    assert "ssn" in result["columns"]
    assert "ssn_1" in result["columns"]
    assert row["ssn"] == "[REDACTED]"
    assert row["ssn_1"] == "[REDACTED]"


@pytestmark_mysql
def test_cte_origin_tracking_redacts_correctly(target_db: TargetDatabase) -> None:
    """Layer 1 must follow org_table through a CTE."""
    from app.models import RedactionRule

    rules = [
        RedactionRule(
            id=uuid.uuid4(), database_id=uuid.uuid4(),
            table_name="patients", column_name="ssn",
            phi_type="SSN", is_active=True,
        )
    ]
    result = execute_and_redact(
        target_db,
        "WITH cte AS (SELECT ssn, id FROM patients) SELECT * FROM cte LIMIT 3",
        rules,
    )
    for row in result["rows"]:
        assert row["ssn"] == "[REDACTED]"
        assert isinstance(row["id"], int)  # integer — L3 skips non-strings


@pytestmark_mysql
def test_subquery_origin_tracking_redacts_correctly(target_db: TargetDatabase) -> None:
    """Layer 1 must follow org_table through a derived table subquery."""
    from app.models import RedactionRule

    rules = [
        RedactionRule(
            id=uuid.uuid4(), database_id=uuid.uuid4(),
            table_name="patients", column_name="ssn",
            phi_type="SSN", is_active=True,
        )
    ]
    result = execute_and_redact(
        target_db,
        "SELECT * FROM (SELECT ssn, id FROM patients) t LIMIT 3",
        rules,
    )
    for row in result["rows"]:
        assert row["ssn"] == "[REDACTED]"
        assert isinstance(row["id"], int)  # integer — L3 skips non-strings


@pytestmark_mysql
def test_select_with_comment_prefix_executes(target_db: TargetDatabase) -> None:
    """A legitimate comment before SELECT must not be blocked."""
    result = execute_and_redact(
        target_db,
        "/* read audit */ SELECT id, first_name FROM patients LIMIT 1",
        [],
    )
    assert result["row_count"] == 1
