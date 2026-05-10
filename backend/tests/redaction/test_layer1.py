"""Unit tests for rule-based PHI redaction (Layer 1)."""

import uuid

from app.models import RedactionRule
from app.redaction import layer1


def _rule(table: str, column: str) -> RedactionRule:
    return RedactionRule(
        id=uuid.uuid4(),
        database_id=uuid.uuid4(),
        table_name=table,
        column_name=column,
        phi_type="SSN",
        is_active=True,
    )


def test_matching_column_is_redacted() -> None:
    rules = [_rule("patients", "ssn")]
    origins = {
        "ssn": {"table": "patients", "column": "ssn"},
        "first_name": {"table": "patients", "column": "first_name"},
    }
    rows = [{"ssn": "123-45-6789", "first_name": "Alice"}]
    result, count = layer1.apply(rows, origins, rules)
    assert result[0]["ssn"] == "[REDACTED]"
    assert result[0]["first_name"] == "Alice"
    assert count == 1


def test_non_matching_column_is_untouched() -> None:
    rules = [_rule("patients", "ssn")]
    origins = {"email": {"table": "patients", "column": "email"}}
    rows = [{"email": "test@example.com"}]
    result, count = layer1.apply(rows, origins, rules)
    assert result[0]["email"] == "test@example.com"
    assert count == 0


def test_case_insensitive_matching() -> None:
    rules = [_rule("Patients", "SSN")]
    origins = {"ssn": {"table": "patients", "column": "ssn"}}
    rows = [{"ssn": "123-45-6789"}]
    result, count = layer1.apply(rows, origins, rules)
    assert result[0]["ssn"] == "[REDACTED]"
    assert count == 1


def test_aliased_column_uses_origin() -> None:
    """SELECT ssn AS patient_ssn — alias in result, origin still matches."""
    rules = [_rule("patients", "ssn")]
    origins = {"patient_ssn": {"table": "patients", "column": "ssn"}}
    rows = [{"patient_ssn": "123-45-6789"}]
    result, count = layer1.apply(rows, origins, rules)
    assert result[0]["patient_ssn"] == "[REDACTED]"
    assert count == 1


def test_inactive_rule_is_skipped() -> None:
    rule = _rule("patients", "ssn")
    rule.is_active = False
    origins = {"ssn": {"table": "patients", "column": "ssn"}}
    rows = [{"ssn": "123-45-6789"}]
    result, count = layer1.apply(rows, origins, [rule])
    assert result[0]["ssn"] == "123-45-6789"
    assert count == 0


def test_null_values_not_counted() -> None:
    rules = [_rule("patients", "ssn")]
    origins = {"ssn": {"table": "patients", "column": "ssn"}}
    rows = [{"ssn": None}]
    result, count = layer1.apply(rows, origins, rules)
    assert result[0]["ssn"] is None
    assert count == 0


def test_multiple_rules_multiple_columns() -> None:
    rules = [_rule("patients", "ssn"), _rule("patients", "dob")]
    origins = {
        "ssn": {"table": "patients", "column": "ssn"},
        "dob": {"table": "patients", "column": "dob"},
        "first_name": {"table": "patients", "column": "first_name"},
    }
    rows = [{"ssn": "123-45-6789", "dob": "1985-03-12", "first_name": "Alice"}]
    result, count = layer1.apply(rows, origins, rules)
    assert result[0]["ssn"] == "[REDACTED]"
    assert result[0]["dob"] == "[REDACTED]"
    assert result[0]["first_name"] == "Alice"
    assert count == 2


def test_multiple_rows_counted_per_row() -> None:
    rules = [_rule("patients", "ssn")]
    origins = {"ssn": {"table": "patients", "column": "ssn"}}
    rows = [{"ssn": "111-22-3333"}, {"ssn": "444-55-6666"}]
    result, count = layer1.apply(rows, origins, rules)
    assert all(r["ssn"] == "[REDACTED]" for r in result)
    assert count == 2


def test_empty_rows() -> None:
    result, count = layer1.apply([], {}, [])
    assert result == []
    assert count == 0


def test_col_name_only_fallback_matches_when_table_unknown() -> None:
    """Origin with empty table (UNION, SELECT *, unqualified column) matches by column name only."""
    rules = [_rule("patients", "ssn")]
    origins = {"ssn": {"table": "", "column": "ssn"}}
    rows = [{"ssn": "123-45-6789"}]
    result, count = layer1.apply(rows, origins, rules)
    assert result[0]["ssn"] == "[REDACTED]"
    assert count == 1


def test_known_table_mismatch_does_not_redact() -> None:
    """When origin table is known but differs from the rule table, L1 must not redact.

    L2 would still catch the value via regex — this isolates L1 exact-match behaviour.
    The col-name-only fallback must NOT activate when a table is known.
    """
    rules = [_rule("patients", "ssn")]
    origins = {"ssn": {"table": "orders", "column": "ssn"}}
    rows = [{"ssn": "123-45-6789"}]
    result, count = layer1.apply(rows, origins, rules)
    assert result[0]["ssn"] == "123-45-6789"  # L1 skips — wrong table
    assert count == 0
