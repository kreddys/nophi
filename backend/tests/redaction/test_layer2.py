"""Unit tests for regex-based PHI redaction (Layer 2)."""

import pytest

from app.redaction import layer2


@pytest.mark.parametrize(
    "text,should_redact",
    [
        # SSN formats
        ("SSN is 123-45-6789 in the record", True),
        ("SSN is 123.45.6789 in the record", True),
        # Credit cards
        ("Visa: 4111 1111 1111 1111 on file", True),
        ("MC: 5500-0000-0000-0004 charged", True),
        ("Amex: 3714 496353 98431 billed", True),
        # US phone numbers
        ("Call (555) 867-5309 for info", True),
        ("Phone: 555.234.5678", True),
        ("Mobile: +1-800-555-1234", True),
        ("Number: 773-555-9876", True),
        # Emails
        ("Email alice.johnson@example.com back", True),
        # Dates of birth
        ("DOB: 03/12/1985 per record", True),
        ("Date of birth: 1972-07-04", True),
        # Safe values — must NOT be redacted
        ("Status: APPROVED", False),
        ("Amount: 1200.50", False),
        ("Routine checkup", False),
        ("Claim CLM-2024-001 submitted", False),
    ],
)
def test_scan_single_value(text: str, should_redact: bool) -> None:
    result = layer2._scan(text)
    if should_redact:
        assert "[REDACTED]" in result, f"Expected redaction in: {text!r}"
    else:
        assert result == text, f"Unexpected redaction in: {text!r}"


def test_apply_redacts_phi_rows() -> None:
    rows = [
        {"note": "SSN is 123-45-6789, email: test@example.com"},
        {"note": "Routine checkup, no PHI here"},
    ]
    result, count = layer2.apply(rows)
    assert "[REDACTED]" in result[0]["note"]
    assert result[1]["note"] == "Routine checkup, no PHI here"
    assert count == 1


def test_apply_skips_already_redacted() -> None:
    rows = [{"ssn": "[REDACTED]"}]
    result, count = layer2.apply(rows)
    assert result[0]["ssn"] == "[REDACTED]"
    assert count == 0


def test_apply_skips_non_string_values() -> None:
    rows = [{"amount": 1200.50, "count": 42, "active": True}]
    result, count = layer2.apply(rows)
    assert result == rows
    assert count == 0


def test_apply_empty_rows() -> None:
    result, count = layer2.apply([])
    assert result == []
    assert count == 0


def test_bare_9digit_ssn_without_separators_not_caught() -> None:
    """Known gap: SSN stored without dashes or dots is not caught by L2 regex.

    Some systems store SSNs as '123456789'. L3 is also unlikely to recognise
    a plain 9-digit number as PHI without surrounding context.
    """
    result = layer2._scan("Patient SSN: 123456789 on file")
    assert "[REDACTED]" not in result


def test_multiple_phi_in_one_cell_counted_once() -> None:
    """A cell containing both an SSN and an email is counted as one redacted value.

    redacted_count tracks affected cells, not individual PHI matches within a cell.
    Both patterns are still replaced — only the count is per-cell.
    """
    rows = [{"note": "SSN 123-45-6789 and email foo@example.com on file"}]
    result, count = layer2.apply(rows)
    assert "[REDACTED]" in result[0]["note"]
    assert "123-45-6789" not in result[0]["note"]
    assert "foo@example.com" not in result[0]["note"]
    assert count == 1  # one cell, even though two PHI items were replaced
