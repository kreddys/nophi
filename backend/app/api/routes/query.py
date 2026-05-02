from typing import Any

from fastapi import APIRouter, HTTPException
from sqlmodel import select

from app.api.deps import CurrentUser, SessionDep
from app.models import QueryRequest, QueryResult, RedactionRule, TargetDatabase
from app.redaction import executor

router = APIRouter(prefix="/query", tags=["query"])

_DISALLOWED = frozenset(
    {"insert", "update", "delete", "drop", "truncate", "alter", "create", "replace", "grant", "revoke"}
)


@router.post("/", response_model=QueryResult)
def execute_query(
    *, session: SessionDep, _current_user: CurrentUser, req: QueryRequest
) -> Any:
    first_token = req.sql.strip().split()[0].lower() if req.sql.strip() else ""
    if first_token in _DISALLOWED:
        raise HTTPException(status_code=400, detail="Only SELECT queries are allowed")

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
        raise HTTPException(status_code=400, detail=str(e))

    return QueryResult(**result)
