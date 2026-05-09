"""Integration tests that document known redaction gaps.

These tests run against the real MySQL container and confirm exactly which
queries are protected and which leak PHI — so the behaviour is explicit rather
than assumed.  Each test includes a comment explaining WHY the gap exists.

Run only when MySQL is available:
    docker compose up -d mysql
"""

import uuid

import pymysql
import pytest

from app.core.crypto import encrypt_password
from app.models import RedactionRule, TargetDatabase
from app.redaction.executor import execute_and_redact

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
        conn = pymysql.connect(
            host=MYSQL_HOST, port=MYSQL_PORT,
            user=MYSQL_USER, password=MYSQL_PASSWORD,
            database=MYSQL_DB, connect_timeout=3,
        )
        conn.close()
        return True
    except Exception:
        return False


pytestmark = pytest.mark.skipif(
    not _mysql_available(),
    reason="MySQL container not running — start with: docker compose up -d mysql",
)


@pytest.fixture
def target_db() -> TargetDatabase:
    return TargetDatabase(
        id=uuid.uuid4(), name="Test MySQL",
        host=MYSQL_HOST, port=MYSQL_PORT,
        username=MYSQL_USER, password=encrypt_password(MYSQL_PASSWORD),
        database_name=MYSQL_DB, db_type="mysql", is_active=True,
    )


def _rule(table: str, column: str, phi_type: str = "SSN") -> RedactionRule:
    return RedactionRule(
        id=uuid.uuid4(), database_id=uuid.uuid4(),
        table_name=table, column_name=column,
        phi_type=phi_type, is_active=True,
    )


# ---------------------------------------------------------------------------
# Baseline: plain column aliases work correctly (control cases)
# ---------------------------------------------------------------------------


def test_baseline_plain_ssn_redacted(target_db: TargetDatabase) -> None:
    """Control: plain column alias is caught via sqlglot origin tracking."""
    rules = [_rule("patients", "ssn")]
    result = execute_and_redact(
        target_db,
        "SELECT ssn AS social_security FROM patients LIMIT 1",
        rules,
    )
    assert result["rows"][0]["social_security"] == "[REDACTED]"


# ---------------------------------------------------------------------------
# Function-wrapped PHI: UPPER(), CONCAT(), COALESCE()
# ---------------------------------------------------------------------------


def test_upper_ssn_same_alias_caught_by_col_name_fallback(
    target_db: TargetDatabase,
) -> None:
    """UPPER(ssn) AS ssn — output name matches rule column name.

    sqlglot resolves the origin as None (function, not a column reference).
    Executor falls back to {"table": "", "column": "ssn"}.
    Layer 1 col-name-only fallback matches "ssn" in the rule set → redacted.
    Layer 2 would also catch the SSN pattern as a second line of defence.
    """
    rules = [_rule("patients", "ssn")]
    result = execute_and_redact(
        target_db,
        "SELECT UPPER(ssn) AS ssn FROM patients LIMIT 1",
        rules,
    )
    assert result["rows"][0]["ssn"] == "[REDACTED]"


def test_upper_ssn_different_alias_l2_catches_pattern(
    target_db: TargetDatabase,
) -> None:
    """UPPER(ssn) AS social — alias differs from the rule column name.

    Layer 1 misses: origin is None, output name "social" is not in the rule
    column set.  Layer 2 catches because "123-45-6789" still matches the SSN
    regex after UPPER (no letters to transform).
    """
    rules = [_rule("patients", "ssn")]
    result = execute_and_redact(
        target_db,
        "SELECT UPPER(ssn) AS social FROM patients LIMIT 1",
        rules,
    )
    # L2 catches — value is redacted, but only because of regex match
    assert result["rows"][0]["social"] == "[REDACTED]"


def test_upper_first_name_different_alias_leaks(target_db: TargetDatabase) -> None:
    """UPPER(first_name) AS fname — CONFIRMED PHI LEAK.

    Layer 1 misses: origin is None, output name "fname" is not in the rule
    column set (rule says "first_name").
    Layer 2 misses: there is no regex pattern for names.
    The uppercased name appears in the result unredacted.
    """
    rules = [_rule("patients", "first_name", "NAME")]
    result = execute_and_redact(
        target_db,
        "SELECT UPPER(first_name) AS fname FROM patients LIMIT 1",
        rules,
    )
    # PHI leaks — the value is NOT redacted
    assert result["rows"][0]["fname"] != "[REDACTED]"
    assert result["rows"][0]["fname"] == "ALICE"
    assert result["redacted_count"] == 0


def test_concat_full_name_caught_by_l3(target_db: TargetDatabase) -> None:
    """CONCAT(first_name, ' ', last_name) AS full_name — closed by Layer 3.

    L1 misses (no column origin for CONCAT).  L2 misses (no regex for names).
    Layer 3 (privacy-filter model) detects "Alice Johnson" as private_person.
    """
    rules = [
        _rule("patients", "first_name", "NAME"),
        _rule("patients", "last_name", "NAME"),
    ]
    result = execute_and_redact(
        target_db,
        "SELECT CONCAT(first_name, ' ', last_name) AS full_name FROM patients LIMIT 1",
        rules,
    )
    assert "[REDACTED]" in result["rows"][0]["full_name"]
    assert "Alice" not in result["rows"][0]["full_name"]
    assert "Johnson" not in result["rows"][0]["full_name"]


def test_coalesce_ssn_same_alias_caught(target_db: TargetDatabase) -> None:
    """COALESCE(ssn, 'N/A') AS ssn — output name matches rule column.

    Same col-name fallback as test_upper_ssn_same_alias: Layer 1 catches via
    col-name-only matching because the output alias is still "ssn".
    """
    rules = [_rule("patients", "ssn")]
    result = execute_and_redact(
        target_db,
        "SELECT COALESCE(ssn, 'N/A') AS ssn FROM patients LIMIT 1",
        rules,
    )
    assert result["rows"][0]["ssn"] == "[REDACTED]"


# ---------------------------------------------------------------------------
# CTE chain: unqualified column resolves to CTE name, not base table
# ---------------------------------------------------------------------------


def test_cte_chain_ssn_l2_catches_but_l1_misses(target_db: TargetDatabase) -> None:
    """Unqualified SSN column through a CTE — L1 misses, L2 saves it.

    sqlglot resolves origin to {"table": "cte", "column": "ssn"}.
    The rule says ("patients", "ssn") — table mismatch, Layer 1 skips it.
    Layer 2 catches because the value "123-45-6789" matches the SSN regex.

    This means SSN is redacted but only due to its recognisable format, NOT
    because the column rule was applied.  A non-patterned PHI value would leak.
    """
    rules = [_rule("patients", "ssn")]
    sql = "WITH cte AS (SELECT ssn FROM patients) SELECT ssn FROM cte LIMIT 1"
    result = execute_and_redact(target_db, sql, rules)
    # Redacted — but only by Layer 2 regex, not Layer 1 rule
    assert result["rows"][0]["ssn"] == "[REDACTED]"


def test_cte_chain_first_name_caught_by_l3(target_db: TargetDatabase) -> None:
    """Unqualified name column through a CTE — closed by Layer 3.

    L1 misses (origin resolves to "cte" not "patients").
    L2 misses (no regex for names).
    Layer 3 detects "Alice" in sentence context as private_person.

    Note: bare "Alice" alone (not in a sentence) is still a known gap —
    see test_apply_single_first_name_uppercase_not_caught in test_layer3.py.
    The CTE query returns one column, but the note context around it in
    real queries usually provides enough signal for the model.
    """
    rules = [_rule("patients", "first_name", "NAME")]
    sql = "WITH cte AS (SELECT first_name FROM patients) SELECT first_name FROM cte LIMIT 1"
    result = execute_and_redact(target_db, sql, rules)
    assert "[REDACTED]" in result["rows"][0]["first_name"]
    assert "Alice" not in result["rows"][0]["first_name"]


# ---------------------------------------------------------------------------
# UNION: sqlglot returns no origins, col-name fallback kicks in
# ---------------------------------------------------------------------------


def test_union_ssn_caught_by_col_name_fallback(target_db: TargetDatabase) -> None:
    """UNION query — sqlglot sees Union not Select, returns no origins.

    Executor falls back to {"table": "", "column": "ssn"} for every output
    column.  Layer 1 col-name-only fallback matches "ssn" in the rule set.
    """
    rules = [_rule("patients", "ssn")]
    sql = (
        "SELECT ssn FROM patients WHERE id = 1 "
        "UNION "
        "SELECT ssn FROM patients WHERE id = 2"
    )
    result = execute_and_redact(target_db, sql, rules)
    for row in result["rows"]:
        assert row["ssn"] == "[REDACTED]"


# ---------------------------------------------------------------------------
# CASE WHEN: L1 misses (no column origin), L2/L3 are the safety net
# ---------------------------------------------------------------------------


def test_case_when_ssn_l2_catches(target_db: TargetDatabase) -> None:
    """CASE WHEN returning an SSN — L1 misses, L2 saves it via regex.

    The CASE expression produces origin=None so L1 skips it.  The output
    alias 'result' is not in the rule col-name set either.
    Layer 2 catches because the value '123-45-6789' matches the SSN regex.
    """
    rules = [_rule("patients", "ssn")]
    result = execute_and_redact(
        target_db,
        "SELECT CASE WHEN 1=1 THEN ssn ELSE 'N/A' END AS result FROM patients LIMIT 1",
        rules,
    )
    assert result["rows"][0]["result"] == "[REDACTED]"


# ---------------------------------------------------------------------------
# Partial PHI: SUBSTR / LEFT truncates the value below pattern threshold
# ---------------------------------------------------------------------------


def test_substr_partial_ssn_leaks_all_layers(target_db: TargetDatabase) -> None:
    """LEFT(ssn, 5) — PARTIAL LEAK: value is not cleanly redacted.

    L1 misses: no column origin for LEFT().
    L2 misses: '123-4' does not match the full SSN regex (needs ddd-dd-dddd).
    L3 may flag a token within the fragment and partially rewrite the value,
    but the result is not a clean [REDACTED] — residual characters can remain.
    Partial identifiers can only be fully protected by not selecting them.
    """
    rules = [_rule("patients", "ssn")]
    result = execute_and_redact(
        target_db,
        "SELECT LEFT(ssn, 5) AS partial_ssn FROM patients LIMIT 1",
        rules,
    )
    # Value is not cleanly redacted — the fragment is still (at least partially) visible
    assert result["rows"][0]["partial_ssn"] != "[REDACTED]"
