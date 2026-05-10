from contextlib import asynccontextmanager

import sentry_sdk
from fastapi import FastAPI
from fastapi.routing import APIRoute
from starlette.middleware.cors import CORSMiddleware

from app.api.main import api_router
from app.core.config import settings
from app.core.mcp_auth import MCPAuthMiddleware
from app.mcp_server import mcp


def custom_generate_unique_id(route: APIRoute) -> str:
    return f"{route.tags[0]}-{route.name}"


if settings.SENTRY_DSN and settings.ENVIRONMENT != "local":
    sentry_sdk.init(dsn=str(settings.SENTRY_DSN), enable_tracing=True)


def _bootstrap_local() -> None:
    """Auto-generate the encryption key and seed databases from nophi.yaml."""
    from pathlib import Path

    from sqlmodel import Session

    from app.core.db import engine
    from app.core.local_config import load_or_create_encryption_key, seed_from_config

    if not settings.DB_ENCRYPTION_KEY:
        key = load_or_create_encryption_key(Path(".nophi-key"))
        object.__setattr__(settings, "DB_ENCRYPTION_KEY", key)

    config_path = Path(settings.LOCAL_CONFIG_FILE)
    if config_path.exists():
        with Session(engine) as session:
            seed_from_config(config_path, session)


@asynccontextmanager
async def lifespan(_app: FastAPI):  # type: ignore[no-untyped-def]
    if settings.LOCAL_MODE:
        _bootstrap_local()
    yield


app = FastAPI(
    title=settings.PROJECT_NAME,
    openapi_url=f"{settings.API_V1_STR}/openapi.json",
    generate_unique_id_function=custom_generate_unique_id,
    lifespan=lifespan,
)

# Set all CORS enabled origins
if settings.all_cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.all_cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

app.include_router(api_router, prefix=settings.API_V1_STR)
app.mount("/mcp", MCPAuthMiddleware(mcp.streamable_http_app()))
