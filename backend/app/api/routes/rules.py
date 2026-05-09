import uuid
from typing import Any

from fastapi import APIRouter, HTTPException
from sqlmodel import col, func, select

from app.api.deps import CurrentUser, SessionDep
from app.core.config import settings
from app.models import (
    Message,
    RedactionRule,
    RedactionRuleCreate,
    RedactionRulePublic,
    RedactionRulesPublic,
    RedactionRuleUpdate,
    TargetDatabase,
)

router = APIRouter(prefix="/rules", tags=["rules"])


@router.get("/", response_model=RedactionRulesPublic)
def read_rules(
    session: SessionDep,
    _current_user: CurrentUser,
    database_id: uuid.UUID | None = None,
    skip: int = 0,
    limit: int = 100,
) -> Any:
    stmt = select(RedactionRule)
    count_stmt = select(func.count()).select_from(RedactionRule)
    if database_id:
        stmt = stmt.where(RedactionRule.database_id == database_id)
        count_stmt = count_stmt.where(RedactionRule.database_id == database_id)
    count = session.exec(count_stmt).one()
    rules = session.exec(
        stmt.order_by(col(RedactionRule.created_at).desc()).offset(skip).limit(limit)
    ).all()
    return RedactionRulesPublic(
        data=[RedactionRulePublic.model_validate(r) for r in rules], count=count
    )


@router.get("/{id}", response_model=RedactionRulePublic)
def read_rule(
    session: SessionDep, _current_user: CurrentUser, id: uuid.UUID
) -> Any:
    rule = session.get(RedactionRule, id)
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")
    return rule


def _run_schema_check(
    session: SessionDep,  # type: ignore[valid-type]
    database_id: uuid.UUID,
    table_name: str,
    column_name: str,
) -> None:
    """Validate that table_name/column_name exist on the target database.

    Raises HTTP 400 if either is not found. No-op when ENFORCE_RULE_SCHEMA_CHECK
    is false or when the target database is not reachable.
    """
    if not settings.ENFORCE_RULE_SCHEMA_CHECK:
        return
    from app.redaction import schema as db_schema

    db = session.get(TargetDatabase, database_id)
    if not db or not db.is_active:
        return  # DB not found — let the FK constraint handle it
    try:
        if not db_schema.column_exists(db, table_name, column_name):
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Column '{column_name}' not found on table '{table_name}' "
                    f"in database '{db.name}'. "
                    "Check table_name and column_name, or disable "
                    "ENFORCE_RULE_SCHEMA_CHECK to pre-register rules."
                ),
            )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Could not verify column existence on target database: {exc}",
        ) from exc


@router.post("/", response_model=RedactionRulePublic)
def create_rule(
    *, session: SessionDep, _current_user: CurrentUser, rule_in: RedactionRuleCreate
) -> Any:
    if not session.get(TargetDatabase, rule_in.database_id):
        raise HTTPException(status_code=404, detail="Target database not found")
    _run_schema_check(session, rule_in.database_id, rule_in.table_name, rule_in.column_name)
    rule = RedactionRule.model_validate(rule_in)
    session.add(rule)
    session.commit()
    session.refresh(rule)
    return rule


_SCHEMA_FIELDS = frozenset({"table_name", "column_name", "database_id"})


@router.put("/{id}", response_model=RedactionRulePublic)
def update_rule(
    *,
    session: SessionDep,
    _current_user: CurrentUser,
    id: uuid.UUID,
    rule_in: RedactionRuleUpdate,
) -> Any:
    rule = session.get(RedactionRule, id)
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")
    update_data = rule_in.model_dump(exclude_unset=True)
    if set(update_data) & _SCHEMA_FIELDS:
        table_name = update_data.get("table_name", rule.table_name)
        column_name = update_data.get("column_name", rule.column_name)
        database_id = update_data.get("database_id", rule.database_id)
        _run_schema_check(session, database_id, table_name, column_name)
    rule.sqlmodel_update(update_data)
    session.add(rule)
    session.commit()
    session.refresh(rule)
    return rule


@router.delete("/{id}")
def delete_rule(
    session: SessionDep, _current_user: CurrentUser, id: uuid.UUID
) -> Message:
    rule = session.get(RedactionRule, id)
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")
    session.delete(rule)
    session.commit()
    return Message(message="Rule deleted successfully")
