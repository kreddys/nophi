"""ASGI middleware that enforces JWT Bearer auth on the MCP sub-application."""

from uuid import UUID

import jwt
from jwt.exceptions import InvalidTokenError
from pydantic import ValidationError
from sqlmodel import Session
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core import security
from app.core.config import settings
from app.core.db import engine
from app.models import TokenPayload, User

_UNAUTH = JSONResponse({"detail": "Not authenticated"}, status_code=401)
_FORBIDDEN = JSONResponse({"detail": "Could not validate credentials"}, status_code=403)
_INACTIVE = JSONResponse({"detail": "Inactive user"}, status_code=403)


class MCPAuthMiddleware:
    """Validates the Authorization: Bearer <token> header for every MCP request."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        if settings.LOCAL_MODE:
            await self.app(scope, receive, send)
            return

        headers: dict[bytes, bytes] = dict(scope.get("headers", []))
        raw_auth = headers.get(b"authorization", b"")
        auth = raw_auth.decode("latin-1")

        if not auth.startswith("Bearer "):
            await _UNAUTH(scope, receive, send)
            return

        token = auth[len("Bearer "):]

        try:
            payload = jwt.decode(
                token, settings.SECRET_KEY, algorithms=[security.ALGORITHM]
            )
            token_data = TokenPayload(**payload)
        except (InvalidTokenError, ValidationError):
            await _FORBIDDEN(scope, receive, send)
            return

        with Session(engine) as session:
            user = session.get(User, UUID(token_data.sub) if token_data.sub else None)

        if not user:
            await _FORBIDDEN(scope, receive, send)
            return
        if not user.is_active:
            await _INACTIVE(scope, receive, send)
            return

        await self.app(scope, receive, send)
