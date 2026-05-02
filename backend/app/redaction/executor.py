from datetime import date, datetime
from decimal import Decimal

import pymysql
import pymysql.cursors

from app.models import RedactionRule, TargetDatabase
from app.redaction import layer1, layer2


def _connect(db: TargetDatabase) -> pymysql.Connection:  # type: ignore[type-arg]
    return pymysql.connect(
        host=db.host,
        port=db.port,
        user=db.username,
        password=db.password,
        database=db.database_name,
        connect_timeout=10,
    )


def _serialize(rows: list[tuple], fields: list) -> list[dict]:  # type: ignore[type-arg]
    result = []
    for row in rows:
        record: dict = {}
        for i, field in enumerate(fields):
            value = row[i]
            if isinstance(value, (datetime, date)):
                value = value.isoformat()
            elif isinstance(value, Decimal):
                value = float(value)
            elif isinstance(value, (bytes, bytearray)):
                value = value.decode("utf-8", errors="replace")
            record[field.name] = value
        result.append(record)
    return result


def execute_and_redact(
    db: TargetDatabase,
    sql: str,
    rules: list[RedactionRule],
    max_rows: int = 100,
) -> dict:  # type: ignore[type-arg]
    conn = _connect(db)
    try:
        with conn.cursor() as cursor:
            cursor.execute(sql)
            fields = cursor._result.fields  # type: ignore[union-attr]

            column_origins: dict[str, dict[str, str]] = {
                f.name: {
                    "table": f.org_table or f.table or "",
                    "column": f.org_name or f.name,
                }
                for f in fields
            }

            raw_rows = cursor.fetchmany(max_rows)
    finally:
        conn.close()

    rows = _serialize(raw_rows, fields)
    columns = list(column_origins.keys())

    rows, l1_count = layer1.apply(rows, column_origins, rules)
    rows, l2_count = layer2.apply(rows)

    return {
        "columns": columns,
        "rows": rows,
        "row_count": len(rows),
        "redacted_count": l1_count + l2_count,
    }
