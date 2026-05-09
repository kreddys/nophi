"""Integration tests for execute_and_redact() against target databases.

Tests run against MySQL, PostgreSQL, and SQL Server if available.
"""

import os
import uuid

import pytest
from sqlalchemy import text

from app.core.crypto import encrypt_password
from app.models import RedactionRule, TargetDatabase
from app.redaction.executor import execute_and_redact, _build_engine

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
        "db_type": "postgresql",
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
                conn.execute(text("SELECT 1"))
            return str(host)
        except Exception:
            pass
        finally:
            engine.dispose()
    return None

@pytest.fixture(params=list(DATABASES.values()), ids=list(DATABASES.keys()))
def target_db(request: pytest.FixtureRequest) -> TargetDatabase:
    db_config = request.param
    working_host = _get_working_host(db_config)
    if not working_host:
        pytest.skip(f"Database {db_config['db_type']} not available")

    return TargetDatabase(
        id=uuid.uuid4(),
        password=encrypt_password(str(db_config["password"])),
        **{k: v for k, v in db_config.items() if k not in ("password", "host")},
        host=working_host,
        is_active=True
    )


def _rule(table: str, column: str, phi_type: str = "SSN") -> RedactionRule:
    return RedactionRule(
        id=uuid.uuid4(),
        database_id=uuid.uuid4(),
        table_name=table,
        column_name=column,
        phi_type=phi_type,
        is_active=True,
    )


# ---------------------------------------------------------------------------
# Layer 1: rule-based redaction
# ---------------------------------------------------------------------------


def test_l1_ssn_redacted_by_rule(target_db: TargetDatabase) -> None:
    rules = [_rule("patients", "ssn", "SSN")]
    result = execute_and_redact(target_db, "SELECT id, ssn FROM patients", rules)
    assert result["row_count"] == 5
    for row in result["rows"]:
        assert row["ssn"] == "[REDACTED]", f"ssn not redacted: {row}"
        assert isinstance(row["id"], int)  # integer — L3 skips non-strings
    assert result["redacted_count"] == 5
    assert result["redacted_by"] == {"l1_rules": 5, "l2_regex": 0, "l3_model": 0}


def test_l1_multiple_phi_columns(target_db: TargetDatabase) -> None:
    rules = [
        _rule("patients", "ssn", "SSN"),
        _rule("patients", "email", "EMAIL"),
        _rule("patients", "phone", "PHONE"),
    ]
    result = execute_and_redact(
        target_db,
        "SELECT id, ssn, email, phone FROM patients",
        rules,
    )
    for row in result["rows"]:
        assert row["ssn"] == "[REDACTED]"
        assert row["email"] == "[REDACTED]"
        assert row["phone"] == "[REDACTED]"
        assert isinstance(row["id"], int)  # integer — L3 skips non-strings
    assert result["redacted_count"] == 15  # 5 rows × 3 columns
    assert result["redacted_by"] == {"l1_rules": 15, "l2_regex": 0, "l3_model": 0}


def test_l1_aliased_column_redacted(target_db: TargetDatabase) -> None:
    """Alias in SELECT should not bypass rule lookup via origin tracking."""
    rules = [_rule("patients", "ssn", "SSN")]
    result = execute_and_redact(
        target_db,
        "SELECT ssn AS patient_ssn, id FROM patients WHERE id = 1",
        rules,
    )
    assert result["rows"][0]["patient_ssn"] == "[REDACTED]"
    assert isinstance(result["rows"][0]["id"], int)  # integer — L3 skips non-strings


def test_l1_join_origin_tracking(target_db: TargetDatabase) -> None:
    """In a JOIN, ssn from patients must still be redacted via metadata lineage."""
    rules = [_rule("patients", "ssn", "SSN")]
    sql = """
        SELECT p.first_name, p.ssn, c.claim_id, c.amount
        FROM patients p
        JOIN claims c ON c.patient_id = p.id
        WHERE p.id <= 3
    """
    result = execute_and_redact(target_db, sql, rules)
    for row in result["rows"]:
        assert row["ssn"] == "[REDACTED]"
        assert row["claim_id"] not in ("[REDACTED]", None)


def test_l1_no_rules_returns_raw(target_db: TargetDatabase) -> None:
    # Use non-PHI columns — names would be caught by L3 even without rules
    result = execute_and_redact(
        target_db, "SELECT id, state, member_id FROM patients", []
    )
    assert result["row_count"] == 5
    assert result["redacted_count"] == 0
    assert result["redacted_by"] == {"l1_rules": 0, "l2_regex": 0, "l3_model": 0}
    for row in result["rows"]:
        assert "[REDACTED]" not in str(row.values())


# ---------------------------------------------------------------------------
# Layer 2: regex catch-all on free-text
# ---------------------------------------------------------------------------


def test_l2_free_text_ssn_redacted(target_db: TargetDatabase) -> None:
    """free_text_notes.note contains raw SSNs in prose — no rule needed."""
    result = execute_and_redact(
        target_db, "SELECT id, note FROM free_text_notes", []
    )
    for row in result["rows"]:
        assert "123-45-6789" not in row["note"]
        assert "456-78-9012" not in row["note"]
    assert result["redacted_count"] > 0


def test_l2_free_text_email_redacted(target_db: TargetDatabase) -> None:
    result = execute_and_redact(
        target_db, "SELECT id, note FROM free_text_notes", []
    )
    for row in result["rows"]:
        assert "@example.com" not in row["note"]


def test_l2_free_text_phone_redacted(target_db: TargetDatabase) -> None:
    result = execute_and_redact(
        target_db, "SELECT id, note FROM free_text_notes", []
    )
    for row in result["rows"]:
        assert "555.234.5678" not in row["note"]
        assert "+1-800-555-1234" not in row["note"]


def test_l2_credit_card_redacted(target_db: TargetDatabase) -> None:
    result = execute_and_redact(
        target_db, "SELECT id, note FROM free_text_notes WHERE id = 3", []
    )
    assert "4111 1111 1111 1111" not in result["rows"][0]["note"]
    assert "[REDACTED]" in result["rows"][0]["note"]


def test_l2_date_redacted_in_prose(target_db: TargetDatabase) -> None:
    result = execute_and_redact(
        target_db, "SELECT id, note FROM free_text_notes WHERE id = 1", []
    )
    assert "03/12/1985" not in result["rows"][0]["note"]


# ---------------------------------------------------------------------------
# Both layers together
# ---------------------------------------------------------------------------


def test_both_layers_combined(target_db: TargetDatabase) -> None:
    """SSN column redacted by Layer 1; free-text notes redacted by Layer 2."""
    rules = [_rule("patients", "ssn", "SSN")]
    sql = """
        SELECT p.ssn, n.note
        FROM patients p
        JOIN free_text_notes n ON n.patient_id = p.id
    """
    result = execute_and_redact(target_db, sql, rules)
    for row in result["rows"]:
        assert row["ssn"] == "[REDACTED]"
        assert "123-45-6789" not in row["note"]
        assert "@example.com" not in row["note"]


def test_all_three_layers_contribute_to_redacted_by(target_db: TargetDatabase) -> None:
    """Verify redacted_by shows a non-zero count from each of the three layers.

    ssn column + rule       → L1 fires
    free_text note          → L2 fires (SSN/email patterns in prose)
    CONCAT(first, last)     → L3 fires (full name, no rule or regex)
    """
    rules = [_rule("patients", "ssn", "SSN")]
    sql = """
        SELECT p.ssn, n.note, CONCAT(p.first_name, ' ', p.last_name) AS full_name
        FROM patients p
        JOIN free_text_notes n ON n.patient_id = p.id
        WHERE p.id = 1
    """
    result = execute_and_redact(target_db, sql, rules)
    rb = result["redacted_by"]
    assert rb["l1_rules"] >= 1, "Layer 1 (rule) did not fire"
    assert rb["l2_regex"] >= 1, "Layer 2 (regex) did not fire"
    assert rb["l3_model"] >= 1, "Layer 3 (ML model) did not fire"
    assert result["redacted_count"] == rb["l1_rules"] + rb["l2_regex"] + rb["l3_model"]


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------


def test_select_star_phi_rule_redacts_via_name_fallback(target_db: TargetDatabase) -> None:
    """SELECT * triggers has_star branch — L1 falls back to col-name-only matching."""
    rules = [_rule("patients", "ssn")]
    result = execute_and_redact(target_db, "SELECT * FROM patients WHERE id = 1", rules)
    assert result["rows"][0]["ssn"] == "[REDACTED]"


def test_nested_cte_origin_tracking(target_db: TargetDatabase) -> None:
    """Two-level CTE chain resolves origin back to patients through both levels."""
    rules = [_rule("patients", "ssn")]
    sql = (
        "WITH base AS (SELECT ssn, id FROM patients), "
        "     filtered AS (SELECT ssn, id FROM base) "
        "SELECT ssn, id FROM filtered WHERE id = 1"
    )
    result = execute_and_redact(target_db, sql, rules)
    assert result["rows"][0]["ssn"] == "[REDACTED]"
    assert isinstance(result["rows"][0]["id"], int)


def test_max_rows_limit(target_db: TargetDatabase) -> None:
    result = execute_and_redact(
        target_db, "SELECT id FROM patients", [], max_rows=2
    )
    assert result["row_count"] == 2


def test_empty_result_set(target_db: TargetDatabase) -> None:
    result = execute_and_redact(
        target_db, "SELECT id FROM patients WHERE id = 99999", []
    )
    assert result["row_count"] == 0
    assert result["rows"] == []
    assert result["redacted_count"] == 0


def test_numeric_and_date_columns_serialized(target_db: TargetDatabase) -> None:
    result = execute_and_redact(
        target_db, "SELECT id, amount, service_date FROM claims WHERE id = 1", []
    )
    row = result["rows"][0]
    assert isinstance(row["amount"], float)
    assert isinstance(row["service_date"], str)  # serialized from date
