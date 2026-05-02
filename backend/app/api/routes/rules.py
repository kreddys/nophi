import uuid
from typing import Any

from fastapi import APIRouter, HTTPException
from sqlmodel import col, func, select

from app.api.deps import CurrentUser, SessionDep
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


@router.post("/", response_model=RedactionRulePublic)
def create_rule(
    *, session: SessionDep, _current_user: CurrentUser, rule_in: RedactionRuleCreate
) -> Any:
    if not session.get(TargetDatabase, rule_in.database_id):
        raise HTTPException(status_code=404, detail="Target database not found")
    rule = RedactionRule.model_validate(rule_in)
    session.add(rule)
    session.commit()
    session.refresh(rule)
    return rule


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
    rule.sqlmodel_update(rule_in.model_dump(exclude_unset=True))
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
