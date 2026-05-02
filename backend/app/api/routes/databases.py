import uuid
from typing import Any

from fastapi import APIRouter, HTTPException
from sqlmodel import col, func, select

from app.api.deps import CurrentUser, SessionDep
from app.core.crypto import encrypt_password
from app.models import (
    Message,
    TargetDatabase,
    TargetDatabaseCreate,
    TargetDatabasePublic,
    TargetDatabasesPublic,
    TargetDatabaseUpdate,
)

router = APIRouter(prefix="/databases", tags=["databases"])


@router.get("/", response_model=TargetDatabasesPublic)
def read_databases(
    session: SessionDep, _current_user: CurrentUser, skip: int = 0, limit: int = 100
) -> Any:
    count = session.exec(select(func.count()).select_from(TargetDatabase)).one()
    dbs = session.exec(
        select(TargetDatabase)
        .order_by(col(TargetDatabase.created_at).desc())
        .offset(skip)
        .limit(limit)
    ).all()
    return TargetDatabasesPublic(
        data=[TargetDatabasePublic.model_validate(d) for d in dbs], count=count
    )


@router.get("/{id}", response_model=TargetDatabasePublic)
def read_database(
    session: SessionDep, _current_user: CurrentUser, id: uuid.UUID
) -> Any:
    db = session.get(TargetDatabase, id)
    if not db:
        raise HTTPException(status_code=404, detail="Database not found")
    return db


@router.post("/", response_model=TargetDatabasePublic)
def create_database(
    *, session: SessionDep, _current_user: CurrentUser, db_in: TargetDatabaseCreate
) -> Any:
    data = db_in.model_dump()
    data["password"] = encrypt_password(data["password"])
    db = TargetDatabase.model_validate(data)
    session.add(db)
    session.commit()
    session.refresh(db)
    return db


@router.put("/{id}", response_model=TargetDatabasePublic)
def update_database(
    *,
    session: SessionDep,
    _current_user: CurrentUser,
    id: uuid.UUID,
    db_in: TargetDatabaseUpdate,
) -> Any:
    db = session.get(TargetDatabase, id)
    if not db:
        raise HTTPException(status_code=404, detail="Database not found")
    update_data = db_in.model_dump(exclude_unset=True)
    if "password" in update_data and update_data["password"]:
        update_data["password"] = encrypt_password(update_data["password"])
    db.sqlmodel_update(update_data)
    session.add(db)
    session.commit()
    session.refresh(db)
    return db


@router.delete("/{id}")
def delete_database(
    session: SessionDep, _current_user: CurrentUser, id: uuid.UUID
) -> Message:
    db = session.get(TargetDatabase, id)
    if not db:
        raise HTTPException(status_code=404, detail="Database not found")
    session.delete(db)
    session.commit()
    return Message(message="Database deleted successfully")
