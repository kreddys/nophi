import re
from datetime import date, datetime
from decimal import Decimal

import pymysql
import pymysql.cursors

from app.core.crypto import decrypt_password
from app.models import RedactionRule, TargetDatabase
from app.redaction import layer1, layer2

# Matches block comments /* ... */ and single-line comments -- ...
_COMMENT_RE = re.compile(r"/\*.*?\*/|--[^\n]*", re.DOTALL)
# Matches single- and double-quoted string literals (handles \' and \" escapes)
_STRING_LITERAL_RE = re.compile(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"", re.DOTALL)
# SELECT ... INTO OUTFILE/DUMPFILE writes data to the filesystem
_SELECT_INTO_RE = re.compile(r"\binto\s+(outfile|dumpfile)\b", re.IGNORECASE)

# Allowlist: only these first tokens are permitted. Everything else — including
# unknown future SQL keywords, conditional comments that strip to "", or any
# statement we haven't thought of — is rejected by default.
_ALLOWED_FIRST_TOKENS = frozenset({"select", "with"})

# Seconds to wait for a query result before giving up
_QUERY_TIMEOUT = 30


def _first_sql_token(sql: str) -> str:
    """Return the first meaningful SQL keyword, stripping comments first."""
    stripped = _COMMENT_RE.sub("", sql).strip()
    tokens = stripped.split()
    return tokens[0].lower() if tokens else ""


def _is_safe_select(sql: str) -> bool:
    """Return False if the SQL contains an INTO OUTFILE/DUMPFILE clause.

    Strips comments and string literals first to avoid false positives from
    WHERE conditions like: WHERE note = 'INTO OUTFILE /x'
    """
    body = _COMMENT_RE.sub("", sql)
    body = _STRING_LITERAL_RE.sub("''", body)
    return not bool(_SELECT_INTO_RE.search(body))


def _deduplicate_names(fields: list) -> list[str]:  # type: ignore[type-arg]
    """Build column names, appending _1, _2 ... suffixes for duplicates.

    Handles the case where a column is already named with a _N suffix that
    would collide with a generated suffix (e.g. columns id, id_1, id).
    """
    names: list[str] = []
    allocated: set[str] = set()
    for f in fields:
        base = f.name
        if base not in allocated:
            allocated.add(base)
            names.append(base)
        else:
            n = 1
            while f"{base}_{n}" in allocated:
                n += 1
            candidate = f"{base}_{n}"
            allocated.add(candidate)
            names.append(candidate)
    return names


def _connect(db: TargetDatabase) -> pymysql.Connection:  # type: ignore[type-arg]
    return pymysql.connect(
        host=db.host,
        port=db.port,
        user=db.username,
        password=decrypt_password(db.password),
        database=db.database_name,
        connect_timeout=10,
        read_timeout=_QUERY_TIMEOUT,
        write_timeout=_QUERY_TIMEOUT,
    )


def _serialize(
    rows: list[tuple],  # type: ignore[type-arg]
    fields: list,  # type: ignore[type-arg]
    names: list[str],
) -> list[dict]:  # type: ignore[type-arg]
    result = []
    for row in rows:
        record: dict = {}
        for i, _field in enumerate(fields):
            value = row[i]
            if isinstance(value, (datetime, date)):
                value = value.isoformat()
            elif isinstance(value, Decimal):
                value = float(value)
            elif isinstance(value, (bytes, bytearray)):
                value = value.decode("utf-8", errors="replace")
            record[names[i]] = value
        result.append(record)
    return result


def execute_and_redact(
    db: TargetDatabase,
    sql: str,
    rules: list[RedactionRule],
    max_rows: int = 100,
) -> dict:  # type: ignore[type-arg]
    if _first_sql_token(sql) not in _ALLOWED_FIRST_TOKENS or not _is_safe_select(sql):
        raise ValueError("Only SELECT queries are allowed")

    conn = _connect(db)
    try:
        with conn.cursor() as cursor:
            cursor.execute(sql)
            result_meta = cursor._result  # type: ignore[union-attr]
            fields = result_meta.fields if result_meta is not None else []

            if not fields:
                return {
                    "columns": [],
                    "rows": [],
                    "row_count": 0,
                    "redacted_count": 0,
                }

            names = _deduplicate_names(fields)

            column_origins: dict[str, dict[str, str]] = {
                names[i]: {
                    "table": f.org_table or f.table or "",
                    "column": f.org_name or f.name,
                }
                for i, f in enumerate(fields)
            }

            raw_rows = cursor.fetchmany(max_rows)
    finally:
        conn.close()

    rows = _serialize(raw_rows, fields, names)
    columns = list(column_origins.keys())

    rows, l1_count = layer1.apply(rows, column_origins, rules)
    rows, l2_count = layer2.apply(rows)

    return {
        "columns": columns,
        "rows": rows,
        "row_count": len(rows),
        "redacted_count": l1_count + l2_count,
    }
