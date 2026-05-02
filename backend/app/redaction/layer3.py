"""Layer 3: ML-based PHI detection using OpenAI Privacy Filter.

Runs locally (no external API) as a catch-all for PHI that escapes the
rule-based (L1) and regex (L2) layers — primarily names, addresses, and
dates wrapped in SQL functions or renamed via aliases.

The model (openai/privacy-filter, Apache 2.0) is a bidirectional token
classifier that labels spans as: private_person, private_address,
private_email, private_phone, private_url, private_date, account_number,
or secret.  It runs in a single forward pass over the full value text.

Requires: transformers>=4.40.0, torch>=2.0.0
Falls back silently (rows unchanged, count=0) if not installed.
"""

from __future__ import annotations

import threading
from typing import Any

_pipeline: Any = None
_lock = threading.Lock()


def _get_pipeline() -> Any:
    global _pipeline
    if _pipeline is None:
        with _lock:
            if _pipeline is None:
                from transformers import pipeline  # type: ignore[import-untyped]

                _pipeline = pipeline(
                    task="token-classification",
                    model="openai/privacy-filter",
                    aggregation_strategy="simple",
                )
    return _pipeline


def _redact_spans(text: str, entities: list[dict[str, Any]]) -> str:
    """Replace detected PHI spans in-place, iterating right-to-left so that
    earlier character offsets remain valid after each substitution."""
    for entity in sorted(entities, key=lambda e: e["start"], reverse=True):
        text = text[: entity["start"]] + "[REDACTED]" + text[entity["end"] :]
    return text


def apply(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """Scan unredacted string values for PHI using the privacy filter model.

    Skips values that are already '[REDACTED]', non-strings, and empty strings.
    Returns the updated rows and the number of values that were redacted.
    """
    if not rows:
        return rows, 0

    try:
        classifier = _get_pipeline()
    except ImportError:
        return rows, 0

    redacted_count = 0
    result = []

    for row in rows:
        new_row: dict[str, Any] = {}
        for col, value in row.items():
            if isinstance(value, str) and value and value != "[REDACTED]":
                entities = classifier(value)
                if entities:
                    new_value = _redact_spans(value, entities)
                    if new_value != value:
                        redacted_count += 1
                    new_row[col] = new_value
                else:
                    new_row[col] = value
            else:
                new_row[col] = value
        result.append(new_row)

    return result, redacted_count
