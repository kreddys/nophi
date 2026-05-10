from mcp.server.fastmcp import FastMCP

mcp = FastMCP("NOPHI")


def _get_db(database_id: str):  # type: ignore[no-untyped-def]
    """Resolve a database_id string to a TargetDatabase, or raise ValueError."""
    import uuid as _uuid

    from sqlmodel import Session

    from app.core.db import engine
    from app.models import TargetDatabase

    try:
        db_uuid = _uuid.UUID(database_id)
    except ValueError as exc:
        raise ValueError("Invalid database_id format") from exc

    with Session(engine) as session:
        db = session.get(TargetDatabase, db_uuid)

    if not db or not db.is_active:
        raise ValueError(f"Database {database_id} not found")
    return db


@mcp.tool()
def list_databases() -> list[dict]:  # type: ignore[type-arg]
    """List all active registered target databases (no credentials returned)."""
    from sqlmodel import Session, select

    from app.core.db import engine
    from app.models import TargetDatabase

    with Session(engine) as session:
        dbs = session.exec(
            select(TargetDatabase).where(TargetDatabase.is_active == True)  # noqa: E712
        ).all()
        return [
            {
                "id": str(d.id),
                "name": d.name,
                "db_type": d.db_type,
                "database": d.database_name,
                "host": d.host,
            }
            for d in dbs
        ]


@mcp.tool()
def list_tables(database_id: str) -> list[dict]:  # type: ignore[type-arg]
    """
    List all tables and views in a registered target database.

    Returns each object's name, type (BASE TABLE or VIEW), and an optional
    description where the database supports it (MySQL table comments).
    Schema metadata is returned verbatim — it is structural information, not PHI.

    Call this first to understand what is available before writing queries.
    """
    from app.redaction import schema

    try:
        return schema.list_tables(_get_db(database_id))
    except Exception as e:
        return [{"error": str(e)}]


@mcp.tool()
def describe_table(database_id: str, table_name: str) -> list[dict]:  # type: ignore[type-arg]
    """
    Return the column definitions for a specific table or view.

    Each row describes one column: name, data type, nullability, default value,
    and (where available) key type and comments. Use this after list_tables to
    understand the schema before writing a query.
    """
    from app.redaction import schema

    try:
        return schema.describe_table(_get_db(database_id), table_name)
    except Exception as e:
        return [{"error": str(e)}]


@mcp.tool()
def list_views(database_id: str) -> list[dict]:  # type: ignore[type-arg]
    """
    Return all views in a registered target database together with their
    definition SQL.

    Knowing view logic helps the AI understand derived data, business rules
    embedded in SQL, and which columns are computed vs. stored.

    Note: SQL Server requires the VIEW DEFINITION permission on the database
    user for full definitions. Without it, definitions may be truncated or NULL.
    """
    from app.redaction import schema

    try:
        return schema.list_views(_get_db(database_id))
    except Exception as e:
        return [{"error": str(e)}]


@mcp.tool()
def list_routines(database_id: str) -> list[dict]:  # type: ignore[type-arg]
    """
    Return stored procedures and functions with their full source code.

    Understanding procedure logic helps the AI reason about business rules,
    data transformations, and side effects that are not visible from the schema
    alone.

    Permission notes by database:
    - SQL Server: requires VIEW DEFINITION. Without it, the definition column is NULL.
    - MySQL: definitions visible only to the routine definer or with SHOW ROUTINE privilege.
    - Oracle: requires SELECT on ALL_SOURCE (grant from DBA).
    - PostgreSQL: pg_catalog is readable by all users by default.
    """
    from app.redaction import schema

    try:
        return schema.list_routines(_get_db(database_id))
    except Exception as e:
        return [{"error": str(e)}]


@mcp.tool()
def list_agent_jobs(database_id: str) -> list[dict]:  # type: ignore[type-arg]
    """
    Return SQL Server Agent jobs and their step details (SQL Server only).

    Agent jobs reveal scheduled ETL processes, maintenance tasks, and data
    pipelines that affect the database. This context helps the AI understand
    how data arrives and changes over time.

    Requirements: the database must be SQL Server, and the login must exist in
    msdb with SQLAgentReaderRole. Returns a descriptive note for other engines.
    """
    from app.redaction import schema

    try:
        return schema.list_agent_jobs(_get_db(database_id))
    except Exception as e:
        return [{"error": str(e)}]


@mcp.tool()
def list_foreign_keys(database_id: str) -> list[dict]:  # type: ignore[type-arg]
    """
    Return all foreign key relationships across tables in a registered database.

    Each row describes one FK column: from_table, from_column, to_table,
    to_column, and constraint_name. Use this to discover valid join paths
    between tables rather than inferring them from column names alone.

    SQLite returns an empty list (no FK metadata catalog).
    """
    from app.redaction import schema

    try:
        return schema.list_foreign_keys(_get_db(database_id))
    except Exception as e:
        return [{"error": str(e)}]


@mcp.tool()
def get_row_counts(database_id: str) -> list[dict]:  # type: ignore[type-arg]
    """
    Return approximate row counts for all user tables using statistics catalogs.

    No full table scans — reads optimizer statistics so this is fast even on
    large tables. Counts may be slightly stale between statistics refreshes.
    Use this to understand data volume before writing queries (e.g., to choose
    between a full scan and a sampled approach).

    SQLite returns an empty list (no statistics catalog).
    """
    from app.redaction import schema

    try:
        return schema.get_row_counts(_get_db(database_id))
    except Exception as e:
        return [{"error": str(e)}]


@mcp.tool()
def list_redaction_rules(database_id: str) -> list[dict]:  # type: ignore[type-arg]
    """
    Return all active redaction rules configured for a registered database.

    Each rule specifies a (table_name, column_name) pair that will be
    automatically redacted when returned by execute_query. Use this to
    understand what data is considered PHI for this database before writing
    queries, so you can avoid requesting columns that will always be redacted.
    """
    import uuid as _uuid

    from sqlmodel import Session, select

    from app.core.db import engine
    from app.models import RedactionRule

    try:
        db_uuid = _uuid.UUID(database_id)
    except ValueError:
        return [{"error": "Invalid database_id format"}]

    with Session(engine) as session:
        rules = session.exec(
            select(RedactionRule).where(
                RedactionRule.database_id == db_uuid,
                RedactionRule.is_active == True,  # noqa: E712
            )
        ).all()
        return [
            {
                "table_name": r.table_name,
                "column_name": r.column_name,
                "phi_type": r.phi_type,
            }
            for r in rules
        ]


@mcp.tool()
def execute_query(sql: str, database_id: str) -> dict:  # type: ignore[type-arg]
    """
    Execute a SQL SELECT query against a registered target database.
    Results are automatically redacted through three layers:
    1. Rule-based column redaction (configured per database)
    2. Regex-based PHI pattern scanning (SSN, email, phone, credit card, DOB)
    3. ML-based PHI detection (names, addresses, etc.)
    """
    import uuid as _uuid

    from sqlmodel import Session, select

    from app.core import audit
    from app.core.db import engine
    from app.models import RedactionRule
    from app.redaction import executor
    from app.redaction.executor import _ALLOWED_FIRST_TOKENS, _first_sql_token

    if _first_sql_token(sql) not in _ALLOWED_FIRST_TOKENS:
        return {"error": "Only SELECT queries are allowed"}

    try:
        db = _get_db(database_id)
    except ValueError as e:
        return {"error": str(e)}

    db_uuid = _uuid.UUID(database_id)
    with Session(engine) as session:
        rules = list(
            session.exec(
                select(RedactionRule).where(
                    RedactionRule.database_id == db_uuid,
                    RedactionRule.is_active == True,  # noqa: E712
                )
            ).all()
        )

    try:
        result = executor.execute_and_redact(db, sql, rules)
    except Exception as e:
        error_id = audit.new_error_id()
        audit.log_query(
            database_id=database_id,
            database_name=db.name,
            sql=sql,
            row_count=None,
            redacted_count=None,
            source="mcp",
            error=f"{type(e).__name__}: {e}",
            error_id=error_id,
        )
        return {
            "error": f"Query execution failed (error_id={error_id}). See server audit log for details."
        }

    audit.log_query(
        database_id=database_id,
        database_name=db.name,
        sql=sql,
        row_count=result.get("row_count"),
        redacted_count=result.get("redacted_count"),
        source="mcp",
    )
    return result
