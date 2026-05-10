from typing import Any

from fastapi import APIRouter, HTTPException
from sqlmodel import select

from app.api.deps import CurrentUser, SessionDep
from app.core import audit
from app.models import QueryRequest, QueryResult, RedactionRule, TargetDatabase
from app.redaction import executor

router = APIRouter(prefix="/query", tags=["query"])

# Errors that originate from our own validation layer (SELECT-only, INTO blocked,
# etc.) carry safe, user-actionable messages and can be surfaced as-is.
_SAFE_ERROR_PREFIXES = (
    "Only SELECT queries are allowed",
)


@router.post("/", response_model=QueryResult)
def execute_query(
    *, session: SessionDep, _current_user: CurrentUser, req: QueryRequest
) -> Any:

    db = session.get(TargetDatabase, req.database_id)
    if not db or not db.is_active:
        raise HTTPException(status_code=404, detail="Target database not found")

    rules = list(
        session.exec(
            select(RedactionRule).where(
                RedactionRule.database_id == req.database_id,
                RedactionRule.is_active == True,  # noqa: E712
            )
        ).all()
    )

    try:
        result = executor.execute_and_redact(db, req.sql, rules, req.max_rows)
    except Exception as e:
        msg = str(e)
        if any(msg.startswith(p) for p in _SAFE_ERROR_PREFIXES):
            audit.log_query(
                database_id=str(db.id),
                database_name=db.name,
                sql=req.sql,
                row_count=None,
                redacted_count=None,
                source="rest",
                error=msg,
            )
            raise HTTPException(status_code=400, detail=msg) from e

        # Unknown error from SQLAlchemy/DBAPI/elsewhere — sanitize the response,
        # log the full error to the audit log keyed by a short error_id.
        error_id = audit.new_error_id()
        audit.log_query(
            database_id=str(db.id),
            database_name=db.name,
            sql=req.sql,
            row_count=None,
            redacted_count=None,
            source="rest",
            error=f"{type(e).__name__}: {msg}",
            error_id=error_id,
        )
        raise HTTPException(
            status_code=400,
            detail=f"Query execution failed (error_id={error_id}). See server audit log for details.",
        ) from e

    audit.log_query(
        database_id=str(db.id),
        database_name=db.name,
        sql=req.sql,
        row_count=result.get("row_count"),
        redacted_count=result.get("redacted_count"),
        source="rest",
    )
    return QueryResult(**result)
