import uuid
from typing import Any

from fastapi import APIRouter, HTTPException
from sqlmodel import col, func, select

from app.api.deps import CurrentUser, SessionDep
from app.core import credential_check
from app.core.config import settings
from app.core.crypto import encrypt_password
from app.models import (
    Message,
    TargetDatabase,
    TargetDatabaseCreate,
    TargetDatabasePublic,
    TargetDatabasesPublic,
    TargetDatabaseUpdate,
)

# Fields whose change warrants re-running the readonly check on update
_CREDENTIAL_FIELDS = frozenset({"host", "port", "username", "password", "database_name", "db_type", "auth_type"})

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
    auth_type = db_in.auth_type or "stored"
    if auth_type == "stored" and not db_in.password:
        raise HTTPException(status_code=422, detail="Password is required for stored credentials")

    data = db_in.model_dump()
    if data.get("password"):
        data["password"] = encrypt_password(data["password"])
    db = TargetDatabase.model_validate(data)

    if settings.ENFORCE_DB_READONLY_CHECK and auth_type != "windows_integrated":
        _run_readonly_check(db)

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
    if "password" in update_data:
        if update_data["password"]:
            update_data["password"] = encrypt_password(update_data["password"])
        else:
            del update_data["password"]  # empty string = "leave unchanged"
    credentials_changed = bool(set(update_data) & _CREDENTIAL_FIELDS)
    db.sqlmodel_update(update_data)

    auth_type = db.auth_type or "stored"
    if settings.ENFORCE_DB_READONLY_CHECK and credentials_changed and auth_type != "windows_integrated":
        _run_readonly_check(db)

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


def _run_readonly_check(db: TargetDatabase) -> None:
    """Run the readonly credential check and raise HTTP 400 on any violation."""
    try:
        violations = credential_check.check_readonly(db)
    except Exception as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Could not connect to database to verify credentials: {exc}",
        ) from exc

    if violations:
        raise HTTPException(
            status_code=400,
            detail=(
                "Credentials have write-level privileges which are not permitted. "
                f"Violations: {', '.join(violations)}. "
                "Register a read-only database user instead."
            ),
        )
