import logging
from contextlib import asynccontextmanager

import sentry_sdk
from fastapi import FastAPI
from fastapi.routing import APIRoute
from starlette.middleware.cors import CORSMiddleware

from app.api.main import api_router
from app.core.config import settings
from app.core.mcp_auth import MCPAuthMiddleware
from app.mcp_server import mcp

logger = logging.getLogger("nophi.startup")


def custom_generate_unique_id(route: APIRoute) -> str:
    return f"{route.tags[0]}-{route.name}"


if settings.SENTRY_DSN and settings.ENVIRONMENT != "local":
    sentry_sdk.init(dsn=str(settings.SENTRY_DSN), enable_tracing=True)


def _bootstrap_local() -> None:
    """Auto-generate the encryption key and seed databases from nophi.yaml."""
    import sys
    from pathlib import Path

    from sqlmodel import Session

    from app.core.db import engine
    from app.core.local_config import (
        ConfigError,
        load_or_create_encryption_key,
        seed_from_config,
    )

    if not settings.DB_ENCRYPTION_KEY:
        key = load_or_create_encryption_key(Path(".nophi-key"))
        object.__setattr__(settings, "DB_ENCRYPTION_KEY", key)

    config_path = Path(settings.LOCAL_CONFIG_FILE)
    if config_path.exists():
        try:
            with Session(engine) as session:
                seed_from_config(config_path, session)
        except ConfigError as exc:
            logger.error("nophi.yaml is invalid — aborting startup\n%s", exc)
            # Exit non-zero so the user sees a clean failure rather than a
            # half-bootstrapped server that 500s on every query.
            sys.exit(1)


def _log_redaction_layer_status() -> None:
    """Report which redaction layers are operational at startup.

    L1 (rules) and L2 (regex) have no external dependencies. L3 (ML model)
    requires the `transformers` package and can be explicitly disabled via
    NOPHI_DISABLE_L3=true. Operators must know L3 status rather than discover
    it later when a query returns unredacted PHI.
    """
    import os

    logger.info("NOPHI L1 (rule-based redaction): enabled")
    logger.info("NOPHI L2 (regex-based redaction): enabled")

    if os.environ.get("NOPHI_DISABLE_L3", "false").lower() in ("true", "1", "yes"):
        logger.warning(
            "NOPHI L3 (ML privacy filter): DISABLED via NOPHI_DISABLE_L3. "
            "Queries will run with L1 (rules) + L2 (regex) only."
        )
        return

    try:
        import transformers  # noqa: F401
    except ImportError:
        logger.warning(
            "NOPHI L3 (ML privacy filter): UNAVAILABLE — `transformers` is not "
            "installed. Queries will run with L1 (rules) + L2 (regex) only. "
            "Install with: uv pip install transformers torch"
        )
        return

    prewarm = os.environ.get("NOPHI_PREWARM_L3", "false").lower() in ("true", "1", "yes")
    if prewarm:
        from app.redaction import layer3
        logger.info(
            "NOPHI L3 (ML privacy filter): pre-warming model "
            "(first run downloads ~1.5GB, subsequent runs load from cache)"
        )
        if layer3.prewarm():
            logger.info("NOPHI L3 (ML privacy filter): ready")
        else:
            logger.warning("NOPHI L3 (ML privacy filter): pre-warm failed")
    else:
        logger.info(
            "NOPHI L3 (ML privacy filter): available "
            "(lazy-loaded on first query — first run downloads ~1.5GB; "
            "set NOPHI_PREWARM_L3=true to load at startup instead)"
        )


@asynccontextmanager
async def lifespan(_app: FastAPI):  # type: ignore[no-untyped-def]
    if settings.LOCAL_MODE:
        _bootstrap_local()
    _log_redaction_layer_status()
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
