import uuid
from datetime import datetime, timezone
from typing import Any

from pydantic import EmailStr
from sqlalchemy import DateTime
from sqlmodel import Field, Relationship, SQLModel


def get_datetime_utc() -> datetime:
    return datetime.now(timezone.utc)


# Shared properties
class UserBase(SQLModel):
    email: EmailStr = Field(unique=True, index=True, max_length=255)
    is_active: bool = True
    is_superuser: bool = False
    full_name: str | None = Field(default=None, max_length=255)


# Properties to receive via API on creation
class UserCreate(UserBase):
    password: str = Field(min_length=8, max_length=128)


class UserRegister(SQLModel):
    email: EmailStr = Field(max_length=255)
    password: str = Field(min_length=8, max_length=128)
    full_name: str | None = Field(default=None, max_length=255)


# Properties to receive via API on update, all are optional
class UserUpdate(UserBase):
    email: EmailStr | None = Field(default=None, max_length=255)  # type: ignore[assignment]
    password: str | None = Field(default=None, min_length=8, max_length=128)


class UserUpdateMe(SQLModel):
    full_name: str | None = Field(default=None, max_length=255)
    email: EmailStr | None = Field(default=None, max_length=255)


class UpdatePassword(SQLModel):
    current_password: str = Field(min_length=8, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


# Database model, database table inferred from class name
class User(UserBase, table=True):
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    hashed_password: str
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    items: list["Item"] = Relationship(back_populates="owner", cascade_delete=True)


# Properties to return via API, id is always required
class UserPublic(UserBase):
    id: uuid.UUID
    created_at: datetime | None = None


class UsersPublic(SQLModel):
    data: list[UserPublic]
    count: int


# Shared properties
class ItemBase(SQLModel):
    title: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=255)


# Properties to receive on item creation
class ItemCreate(ItemBase):
    pass


# Properties to receive on item update
class ItemUpdate(ItemBase):
    title: str | None = Field(default=None, min_length=1, max_length=255)  # type: ignore[assignment]


# Database model, database table inferred from class name
class Item(ItemBase, table=True):
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    owner_id: uuid.UUID = Field(
        foreign_key="user.id", nullable=False, ondelete="CASCADE"
    )
    owner: User | None = Relationship(back_populates="items")


# Properties to return via API, id is always required
class ItemPublic(ItemBase):
    id: uuid.UUID
    owner_id: uuid.UUID
    created_at: datetime | None = None


class ItemsPublic(SQLModel):
    data: list[ItemPublic]
    count: int


# ── Target Databases ────────────────────────────────────────────────────────

class TargetDatabaseBase(SQLModel):
    name: str = Field(max_length=255)
    auth_type: str = Field(default="stored", max_length=50)
    db_type: str = Field(default="mysql", max_length=50)
    host: str = Field(max_length=255)
    port: int = Field(default=3306)
    database_name: str = Field(max_length=255)
    username: str | None = Field(default=None, max_length=255)
    description: str | None = Field(default=None, max_length=500)
    is_active: bool = True


class TargetDatabaseCreate(TargetDatabaseBase):
    password: str | None = None


class TargetDatabaseUpdate(SQLModel):
    name: str | None = Field(default=None, max_length=255)
    auth_type: str | None = Field(default=None, max_length=50)
    host: str | None = Field(default=None, max_length=255)
    port: int | None = None
    database_name: str | None = Field(default=None, max_length=255)
    username: str | None = Field(default=None, max_length=255)
    password: str | None = None
    description: str | None = Field(default=None, max_length=500)
    is_active: bool | None = None


class TargetDatabase(TargetDatabaseBase, table=True):
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    password: str | None = None
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    rules: list["RedactionRule"] = Relationship(
        back_populates="database", cascade_delete=True
    )


class TargetDatabasePublic(TargetDatabaseBase):
    id: uuid.UUID
    created_at: datetime | None = None


class TargetDatabasesPublic(SQLModel):
    data: list[TargetDatabasePublic]
    count: int


# ── Redaction Rules ──────────────────────────────────────────────────────────

class RedactionRuleBase(SQLModel):
    table_name: str = Field(max_length=255)
    column_name: str = Field(max_length=255)
    phi_type: str = Field(max_length=100)
    is_active: bool = True


class RedactionRuleCreate(RedactionRuleBase):
    database_id: uuid.UUID


class RedactionRuleUpdate(SQLModel):
    table_name: str | None = Field(default=None, max_length=255)
    column_name: str | None = Field(default=None, max_length=255)
    phi_type: str | None = Field(default=None, max_length=100)
    is_active: bool | None = None


class RedactionRule(RedactionRuleBase, table=True):
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    database_id: uuid.UUID = Field(
        foreign_key="targetdatabase.id", nullable=False, ondelete="CASCADE"
    )
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    database: TargetDatabase | None = Relationship(back_populates="rules")


class RedactionRulePublic(RedactionRuleBase):
    id: uuid.UUID
    database_id: uuid.UUID
    created_at: datetime | None = None


class RedactionRulesPublic(SQLModel):
    data: list[RedactionRulePublic]
    count: int


# ── Query ────────────────────────────────────────────────────────────────────

class QueryRequest(SQLModel):
    database_id: uuid.UUID
    sql: str
    max_rows: int = Field(default=100, le=1000)


class RedactionBreakdown(SQLModel):
    l1_rules: int
    l2_regex: int
    l3_model: int


class QueryResult(SQLModel):
    columns: list[str]
    rows: list[dict[str, Any]]
    row_count: int
    redacted_count: int
    redacted_by: RedactionBreakdown


# ── Generic ──────────────────────────────────────────────────────────────────

# Generic message
class Message(SQLModel):
    message: str


# JSON payload containing access token
class Token(SQLModel):
    access_token: str
    token_type: str = "bearer"


# Contents of JWT token
class TokenPayload(SQLModel):
    sub: str | None = None


class NewPassword(SQLModel):
    token: str
    new_password: str = Field(min_length=8, max_length=128)
