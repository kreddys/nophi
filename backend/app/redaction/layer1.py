from app.models import RedactionRule


def apply(
    rows: list[dict],
    column_origins: dict[str, dict[str, str]],
    rules: list[RedactionRule],
) -> tuple[list[dict], int]:
    """Mask columns whose origin matches a redaction rule.

    When the table origin is known (from sqlglot parsing), matches on
    (table, column) exactly — so an alias like `ssn AS social` is still caught.
    When the table is unknown (SELECT * or unqualified column), falls back to
    matching by column name only across all active rules.
    """
    rule_set = {
        (r.table_name.lower(), r.column_name.lower())
        for r in rules
        if r.is_active
    }
    col_only_set = {r.column_name.lower() for r in rules if r.is_active}

    redacted_count = 0
    result = []
    for row in rows:
        new_row: dict = {}
        for col_alias, value in row.items():
            origin = column_origins.get(col_alias, {})
            table = origin.get("table", "").lower()
            column = origin.get("column", col_alias).lower()
            if table:
                should_redact = (table, column) in rule_set
            else:
                should_redact = column in col_only_set
            if value is not None and should_redact:
                new_row[col_alias] = "[REDACTED]"
                redacted_count += 1
            else:
                new_row[col_alias] = value
        result.append(new_row)
    return result, redacted_count
