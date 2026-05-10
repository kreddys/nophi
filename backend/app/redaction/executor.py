import re
from datetime import date, datetime
from decimal import Decimal

import sqlglot
import sqlglot.expressions as exp
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import URL

from app.core.crypto import decrypt_password
from app.models import RedactionRule, TargetDatabase
from app.redaction import layer1, layer2, layer3

# Matches block comments /* ... */ and single-line comments -- ...
_COMMENT_RE = re.compile(r"/\*.*?\*/|--[^\n]*", re.DOTALL)
# Matches single- and double-quoted string literals (handles \' and \" escapes)
_STRING_LITERAL_RE = re.compile(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"", re.DOTALL)
# Any INTO clause in a SELECT is unsafe: OUTFILE/DUMPFILE write to filesystem,
# and SELECT INTO #temp / SELECT INTO :var create side-effects or exfiltrate data.
_SELECT_INTO_RE = re.compile(r"\binto\b", re.IGNORECASE)

# Allowlist: only these first tokens are permitted. Everything else — including
# unknown future SQL keywords, conditional comments that strip to "", or any
# statement we haven't thought of — is rejected by default.
_ALLOWED_FIRST_TOKENS = frozenset({"select", "with"})

# Seconds to wait for a query result before giving up
_QUERY_TIMEOUT = 30

# SQLAlchemy dialect+driver strings per db_type value
_DIALECT_DRIVER: dict[str, str] = {
    "mysql": "mysql+pymysql",
    "postgresql": "postgresql+psycopg",
    "postgres": "postgresql+psycopg",
    "mssql": "mssql+pymssql",
    "sqlite": "sqlite",
    "oracle": "oracle+oracledb",
}

# sqlglot dialect names per db_type value
_SQLGLOT_DIALECT: dict[str, str] = {
    "mysql": "mysql",
    "postgresql": "postgres",
    "postgres": "postgres",
    "mssql": "tsql",
    "sqlite": "sqlite",
    "oracle": "oracle",
}


def _first_sql_token(sql: str) -> str:
    """Return the first meaningful SQL keyword, stripping comments first."""
    stripped = _COMMENT_RE.sub("", sql).strip()
    tokens = stripped.split()
    return tokens[0].lower() if tokens else ""


def _is_safe_select(sql: str) -> bool:
    """Return False if the SQL contains any INTO clause.

    Blocks OUTFILE/DUMPFILE (filesystem writes), SELECT INTO #temp (MSSQL temp
    tables), and SELECT INTO :var (PL/SQL variable assignment). Strips comments
    and string literals first to avoid false positives from literals like
    WHERE note = 'SELECT INTO outfile /x'.
    """
    body = _COMMENT_RE.sub("", sql)
    body = _STRING_LITERAL_RE.sub("''", body)
    return not bool(_SELECT_INTO_RE.search(body))


def _deduplicate_names(names: list[str]) -> list[str]:
    """Append _1, _2 ... suffixes to duplicate column names in order.

    Handles pre-existing _N suffixes to avoid collisions.
    """
    result: list[str] = []
    allocated: set[str] = set()
    for base in names:
        if base not in allocated:
            allocated.add(base)
            result.append(base)
        else:
            n = 1
            while f"{base}_{n}" in allocated:
                n += 1
            candidate = f"{base}_{n}"
            allocated.add(candidate)
            result.append(candidate)
    return result


def _build_engine(db: TargetDatabase):  # type: ignore[no-untyped-def]
    auth_type = db.auth_type or "stored"

    if auth_type == "windows_integrated":
        if db.db_type != "mssql":
            raise ValueError("Windows Integrated Auth is only supported for SQL Server (mssql)")
        url: URL | str = URL.create(
            drivername="mssql+pymssql",
            host=db.host,
            port=db.port,
            database=db.database_name,
            query={"trusted_connection": "yes"},
        )
        return create_engine(url, connect_args={"timeout": 10, "login_timeout": 10})

    drivername = _DIALECT_DRIVER.get(db.db_type, db.db_type)
    connect_args: dict[str, object] = {}

    if db.db_type == "mssql":
        # pymssql: `timeout` is the per-query timeout; `login_timeout` covers
        # the initial handshake. Keep query timeout in sync with _QUERY_TIMEOUT
        # so MSSQL behaves like the other engines (and so schema introspection
        # also inherits a 30s ceiling).
        connect_args["timeout"] = _QUERY_TIMEOUT
        connect_args["login_timeout"] = 10
    elif db.db_type not in ("oracle", "sqlite"):
        # oracledb and sqlite do not accept connect_timeout as a connect_arg
        connect_args["connect_timeout"] = 10

    if db.db_type == "mysql":
        connect_args["read_timeout"] = _QUERY_TIMEOUT
        connect_args["write_timeout"] = _QUERY_TIMEOUT

    if db.db_type in ("postgres", "postgresql"):
        # connect_timeout (above) covers the handshake; statement_timeout covers query execution
        connect_args["options"] = f"-c statement_timeout={_QUERY_TIMEOUT * 1000}"

    if db.db_type == "sqlite":
        url = f"sqlite:///{db.database_name}"
    elif db.db_type == "oracle":
        url = URL.create(
            drivername=drivername,
            username=db.username,
            password=decrypt_password(db.password) if db.password else None,
            host=db.host,
            port=db.port,
            query={"service_name": db.database_name},
        )
    else:
        url = URL.create(
            drivername=drivername,
            username=db.username,
            password=decrypt_password(db.password) if db.password else None,
            host=db.host,
            port=db.port,
            database=db.database_name,
        )
    engine = create_engine(url, connect_args=connect_args)

    if db.db_type == "oracle":
        @event.listens_for(engine, "connect")
        def _set_oracle_timeout(dbapi_conn, _record):  # type: ignore[no-untyped-def]
            dbapi_conn.callTimeout = _QUERY_TIMEOUT * 1000

    return engine


def _table_sources(
    select: exp.Select,
) -> tuple[dict[str, str], dict[str, exp.Select]]:
    """Extract {alias: real_table} and {alias: subquery_select} from FROM/JOINs."""
    table_aliases: dict[str, str] = {}
    subqueries: dict[str, exp.Select] = {}

    sources = []
    from_clause = select.args.get("from_")
    if from_clause:
        sources.append(from_clause.this)
    for join in select.args.get("joins") or []:
        sources.append(join.this)

    for source in sources:
        if isinstance(source, exp.Table):
            name = source.name.lower()
            alias = source.alias.lower() if source.alias else name
            table_aliases[alias] = name
            table_aliases[name] = name
        elif isinstance(source, exp.Subquery):
            alias = source.alias.lower() if source.alias else None  # type: ignore[assignment]
            inner = source.this
            if alias and isinstance(inner, exp.Select):
                subqueries[alias] = inner

    return table_aliases, subqueries


def _resolve_select_columns(
    select: exp.Select,
    ctes: dict[str, exp.Select],
) -> list[tuple[str, dict[str, str] | None]]:
    """Return ordered (output_name, origin) for each SELECT expression.

    origin = {table, column} when statically resolvable, None otherwise.
    Recursively resolves through CTEs and subqueries.
    """
    table_aliases, subqueries = _table_sources(select)

    # CTEs referenced as table names resolve like subqueries
    all_sources = {**subqueries}
    for cte_name, cte_sel in ctes.items():
        if cte_name not in all_sources:
            all_sources[cte_name] = cte_sel

    results: list[tuple[str, dict[str, str] | None]] = []

    for expr in select.expressions:
        if isinstance(expr, exp.Star):
            results.append(("*", None))
            continue

        if isinstance(expr, exp.Alias):
            output_name = expr.alias.lower()
            inner = expr.this
        elif isinstance(expr, exp.Column):
            output_name = expr.name.lower()
            inner = expr
        else:
            alias = getattr(expr, "alias", "")
            results.append((alias.lower() if alias else "", None))
            continue

        if not isinstance(inner, exp.Column):
            results.append((output_name, None))
            continue

        col_name = inner.name.lower()
        tbl_ref = inner.table.lower() if inner.table else None

        if tbl_ref and tbl_ref in all_sources:
            sub_results = _resolve_select_columns(all_sources[tbl_ref], ctes)
            sub_map = {n: o for n, o in sub_results if o is not None}
            results.append((output_name, sub_map.get(col_name)))
        elif tbl_ref:
            real_table = table_aliases.get(tbl_ref, tbl_ref)
            results.append((output_name, {"table": real_table, "column": col_name}))
        else:
            # Unqualified column — infer table when there is exactly one base table
            sole_table = (
                next(iter(table_aliases.values()))
                if len(table_aliases) == 1
                else ""
            )
            results.append((output_name, {"table": sole_table, "column": col_name}))

    return results


def _resolve_column_origins(
    sql: str,
    dialect: str = "",
) -> list[tuple[str, dict[str, str] | None]]:
    """Parse SQL and return ordered (output_name, origin) pairs.

    Returns an empty list if the SQL cannot be parsed.
    """
    try:
        parsed = sqlglot.parse_one(sql, dialect=dialect or None)
    except sqlglot.errors.ParseError:
        return []

    if not isinstance(parsed, exp.Select):
        return []

    # CTEs are stored in the select's with_ arg
    ctes: dict[str, exp.Select] = {}
    with_clause = parsed.args.get("with_")
    if with_clause:
        for cte_expr in with_clause.expressions:
            if cte_expr.alias and isinstance(cte_expr.this, exp.Select):
                ctes[cte_expr.alias.lower()] = cte_expr.this

    return _resolve_select_columns(parsed, ctes)


def _serialize_rows(
    rows: list,  # type: ignore[type-arg]
    names: list[str],
) -> list[dict]:  # type: ignore[type-arg]
    result = []
    for row in rows:
        record: dict[str, object] = {}
        for i, name in enumerate(names):
            value = row[i]
            if isinstance(value, (datetime, date)):
                value = value.isoformat()
            elif isinstance(value, Decimal):
                value = float(value)
            elif isinstance(value, (bytes, bytearray)):
                value = value.decode("utf-8", errors="replace")
            record[name] = value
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

    dialect = _SQLGLOT_DIALECT.get(db.db_type, "")
    raw_origins = _resolve_column_origins(sql, dialect=dialect)
    has_star = any(name == "*" for name, _ in raw_origins)

    engine = _build_engine(db)
    try:
        with engine.connect() as conn:
            result = conn.execute(text(sql))
            col_names = list(result.keys())
            raw_rows = result.fetchmany(max_rows)
    finally:
        engine.dispose()

    if not col_names:
        return {
            "columns": [], "rows": [], "row_count": 0, "redacted_count": 0,
            "redacted_by": {"l1_rules": 0, "l2_regex": 0, "l3_model": 0},
        }

    deduped_names = _deduplicate_names(col_names)

    if has_star:
        # Can't do positional matching — fall back to name-only matching
        name_origin_map = {
            name: origin
            for name, origin in raw_origins
            if name != "*" and origin is not None
        }
        column_origins: dict[str, dict[str, str]] = {
            n: name_origin_map.get(n, {"table": "", "column": n})
            for n in deduped_names
        }
    else:
        # Positional matching: sqlglot SELECT order matches DB result order
        column_origins = {}
        for i, name in enumerate(deduped_names):
            if i < len(raw_origins):
                _, origin = raw_origins[i]
                column_origins[name] = origin if origin else {"table": "", "column": name}
            else:
                column_origins[name] = {"table": "", "column": name}

    rows = _serialize_rows(raw_rows, deduped_names)
    rows, l1_count = layer1.apply(rows, column_origins, rules)
    rows, l2_count = layer2.apply(rows)
    rows, l3_count = layer3.apply(rows)

    return {
        "columns": deduped_names,
        "rows": rows,
        "row_count": len(rows),
        "redacted_count": l1_count + l2_count + l3_count,
        "redacted_by": {"l1_rules": l1_count, "l2_regex": l2_count, "l3_model": l3_count},
    }
