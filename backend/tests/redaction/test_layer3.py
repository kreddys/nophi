"""Tests for Layer 3: OpenAI Privacy Filter ML-based PHI detection.

Unit tests cover _redact_spans (no model needed).
Integration tests use the real model — skipped if transformers not installed.
"""

import pytest

from app.redaction.layer3 import _redact_spans

# ---------------------------------------------------------------------------
# Unit tests: _redact_spans (pure function, no model)
# ---------------------------------------------------------------------------


def test_redact_single_span() -> None:
    entities = [{"start": 0, "end": 5, "entity_group": "private_person"}]
    assert _redact_spans("Alice lives here", entities) == "[REDACTED] lives here"


def test_redact_multiple_non_adjacent_spans() -> None:
    entities = [
        {"start": 0, "end": 5, "entity_group": "private_person"},
        {"start": 15, "end": 27, "entity_group": "private_address"},
    ]
    result = _redact_spans("Alice lives at 123 Maple St", entities)
    assert "Alice" not in result
    assert "123 Maple St" not in result
    assert "[REDACTED]" in result


def test_redact_adjacent_spans_both_replaced() -> None:
    # Adjacent spans like "Alice"(0-5) and " Johnson"(5-13)
    entities = [
        {"start": 0, "end": 5, "entity_group": "private_person"},
        {"start": 5, "end": 13, "entity_group": "private_person"},
    ]
    result = _redact_spans("Alice Johnson reviewed", entities)
    assert "Alice" not in result
    assert "Johnson" not in result


def test_redact_middle_span() -> None:
    text = "contact me: alice@example.com today"
    # "alice@example.com" starts at index 12, ends at 29
    entities = [{"start": 12, "end": 29, "entity_group": "private_email"}]
    result = _redact_spans(text, entities)
    assert "alice@example.com" not in result
    assert result.startswith("contact me: ")
    assert result.endswith(" today")


def test_no_entities_returns_original() -> None:
    text = "Routine checkup, no issues"
    assert _redact_spans(text, []) == text


def test_empty_string() -> None:
    assert _redact_spans("", []) == ""


# ---------------------------------------------------------------------------
# Integration tests: apply() with real model
# ---------------------------------------------------------------------------

transformers = pytest.importorskip(
    "transformers",
    reason="transformers not installed — skipping Layer 3 model tests",
)

from app.redaction.layer3 import apply  # noqa: E402


def test_apply_full_name_redacted() -> None:
    """CONCAT(first_name, ' ', last_name) gap: model catches mixed-case full name."""
    rows = [{"full_name": "Alice Johnson"}]
    result, count = apply(rows)
    assert "[REDACTED]" in result[0]["full_name"]
    assert count == 1


def test_apply_full_name_uppercase_redacted() -> None:
    """UPPER(first_name || last_name): model catches uppercase full name."""
    rows = [{"full_name": "ALICE JOHNSON"}]
    result, count = apply(rows)
    assert "[REDACTED]" in result[0]["full_name"]
    assert count == 1


def test_apply_single_first_name_uppercase_not_caught() -> None:
    """Known gap: single uppercase first name without context is missed."""
    rows = [{"fname": "ALICE"}]
    result, count = apply(rows)
    # Document the known miss — single all-caps first name is ambiguous
    assert result[0]["fname"] == "ALICE"
    assert count == 0


def test_apply_single_first_name_mixed_case_caught() -> None:
    """Single mixed-case first name in context IS caught."""
    rows = [{"note": "Follow up with Alice regarding results"}]
    result, count = apply(rows)
    assert "Alice" not in result[0]["note"]
    assert count == 1


def test_apply_address_redacted() -> None:
    rows = [{"loc": "123 Maple St, Springfield IL 62701"}]
    result, count = apply(rows)
    assert "Maple St" not in result[0]["loc"]
    assert count == 1


def test_apply_dob_redacted() -> None:
    rows = [{"dob_val": "03/12/1985"}]
    result, count = apply(rows)
    assert "03/12/1985" not in result[0]["dob_val"]
    assert count == 1


def test_apply_already_redacted_skipped() -> None:
    """Values already marked [REDACTED] must not be processed again."""
    rows = [{"ssn": "[REDACTED]", "name": "Alice Johnson"}]
    result, count = apply(rows)
    assert result[0]["ssn"] == "[REDACTED]"
    assert "Alice" not in result[0]["name"]
    assert count == 1


def test_apply_non_string_values_pass_through() -> None:
    """Numeric and None values must not be touched."""
    rows = [{"id": 1, "amount": 250.0, "note": None}]
    result, count = apply(rows)
    assert result[0] == {"id": 1, "amount": 250.0, "note": None}
    assert count == 0


def test_apply_safe_clinical_text_not_redacted() -> None:
    """No false positives on safe clinical content."""
    rows = [
        {"note": "Routine checkup, no issues found"},
        {"note": "Claim status: APPROVED"},
        {"note": "Diagnosis: lower back pain, MRI ordered"},
        {"note": "Total billed: 250.00"},
    ]
    result, count = apply(rows)
    for row in result:
        assert "[REDACTED]" not in row["note"], f"False positive: {row['note']}"
    assert count == 0


def test_apply_empty_rows() -> None:
    result, count = apply([])
    assert result == []
    assert count == 0


def test_apply_multiple_rows() -> None:
    rows = [
        {"name": "Alice Johnson", "note": "Routine checkup"},
        {"name": "Bob Martinez", "note": "MRI lower back"},
    ]
    result, count = apply(rows)
    assert "[REDACTED]" in result[0]["name"]
    assert "[REDACTED]" in result[1]["name"]
    assert "[REDACTED]" not in result[0]["note"]
    assert "[REDACTED]" not in result[1]["note"]
    assert count == 2
