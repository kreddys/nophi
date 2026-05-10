from collections.abc import Generator
from typing import Annotated
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jwt.exceptions import InvalidTokenError
from pydantic import ValidationError
from sqlmodel import Session

from app.core import security
from app.core.config import settings
from app.core.db import engine
from app.models import TokenPayload, User

# In local mode, the Bearer token is optional so the REST API can be called
# without credentials (e.g. from the NOPHI Agent Skill scripts).
# In full-stack mode, auto_error=True so FastAPI raises 401 automatically.
reusable_oauth2 = OAuth2PasswordBearer(
    tokenUrl=f"{settings.API_V1_STR}/login/access-token",
    auto_error=not settings.LOCAL_MODE,
)


def get_db() -> Generator[Session, None, None]:
    with Session(engine) as session:
        yield session


SessionDep = Annotated[Session, Depends(get_db)]
TokenDep = Annotated[str | None, Depends(reusable_oauth2)]

_LOCAL_SYSTEM_USER = User(
    email="local@nophi.local",
    is_active=True,
    is_superuser=True,
    hashed_password="",
)


def get_current_user(session: SessionDep, token: TokenDep) -> User:
    # Unauthenticated local-mode access — return a system user with full access.
    # Tests always supply a JWT (obtained via superuser_token_headers), so
    # removing the auth gate here does not affect the test suite.
    if settings.LOCAL_MODE and not token:
        return _LOCAL_SYSTEM_USER
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
        )
    try:
        payload = jwt.decode(
            token, settings.SECRET_KEY, algorithms=[security.ALGORITHM]
        )
        token_data = TokenPayload(**payload)
    except (InvalidTokenError, ValidationError):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Could not validate credentials",
        )
    user = session.get(User, UUID(token_data.sub) if token_data.sub else None)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if not user.is_active:
        raise HTTPException(status_code=400, detail="Inactive user")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def get_current_active_superuser(current_user: CurrentUser) -> User:
    if not current_user.is_superuser:
        raise HTTPException(
            status_code=403, detail="The user doesn't have enough privileges"
        )
    return current_user
