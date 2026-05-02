from mcp.server.fastmcp import FastMCP

mcp = FastMCP("NOPHI")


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
def execute_query(sql: str, database_id: str) -> dict:  # type: ignore[type-arg]
    """
    Execute a SQL SELECT query against a registered target database.
    Results are automatically redacted through two layers:
    1. Rule-based column redaction (configured per database)
    2. Regex-based PHI pattern scanning (SSN, email, phone, credit card, DOB)
    """
    import uuid as _uuid

    from sqlmodel import Session, select

    from app.core.db import engine
    from app.models import RedactionRule, TargetDatabase
    from app.redaction import executor

    disallowed = {"insert", "update", "delete", "drop", "truncate", "alter", "create"}
    first_token = sql.strip().split()[0].lower() if sql.strip() else ""
    if first_token in disallowed:
        return {"error": "Only SELECT queries are allowed"}

    try:
        db_uuid = _uuid.UUID(database_id)
    except ValueError:
        return {"error": "Invalid database_id format"}

    with Session(engine) as session:
        db = session.get(TargetDatabase, db_uuid)
        if not db or not db.is_active:
            return {"error": f"Database {database_id} not found"}

        rules = list(
            session.exec(
                select(RedactionRule).where(
                    RedactionRule.database_id == db_uuid,
                    RedactionRule.is_active == True,  # noqa: E712
                )
            ).all()
        )

        try:
            return executor.execute_and_redact(db, sql, rules)
        except Exception as e:
            return {"error": str(e)}
