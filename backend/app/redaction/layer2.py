import re

# Regex patterns for common PHI not caught by column-level rules
_PATTERNS = [
    re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),                                          # SSN dashed
    re.compile(r"\b\d{3}\.\d{2}\.\d{4}\b"),                                        # SSN dotted
    re.compile(r"\b4\d{3}[\s\-]?\d{4}[\s\-]?\d{4}[\s\-]?\d{4}\b"),               # Visa
    re.compile(r"\b5[1-5]\d{2}[\s\-]?\d{4}[\s\-]?\d{4}[\s\-]?\d{4}\b"),          # Mastercard
    re.compile(r"\b3[47]\d{2}[\s\-]?\d{6}[\s\-]?\d{5}\b"),                        # Amex
    re.compile(r"\b(?:\+1[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b"),       # US phone
    re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"),         # Email
    re.compile(r"\b(?:0[1-9]|1[0-2])[/\-](?:0[1-9]|[12]\d|3[01])[/\-](?:19|20)\d{2}\b"),  # MM/DD/YYYY
    re.compile(r"\b(?:19|20)\d{2}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])\b"), # YYYY-MM-DD
]


def _scan(text: str) -> str:
    for pattern in _PATTERNS:
        text = pattern.sub("[REDACTED]", text)
    return text


def apply(rows: list[dict]) -> tuple[list[dict], int]:
    """Scan all remaining string values for PHI patterns."""
    redacted_count = 0
    result = []
    for row in rows:
        new_row: dict = {}
        for col, value in row.items():
            if isinstance(value, str) and value != "[REDACTED]":
                new_value = _scan(value)
                if new_value != value:
                    redacted_count += 1
                new_row[col] = new_value
            else:
                new_row[col] = value
        result.append(new_row)
    return result, redacted_count
