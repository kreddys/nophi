"""Tests that the /mcp endpoint enforces JWT authentication."""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.security import create_access_token
from app.main import app

# MCP auth is intentionally disabled in local mode — skip the rejection tests.
pytestmark = pytest.mark.skipif(
    settings.LOCAL_MODE,
    reason="MCP JWT auth is bypassed in local mode; these tests apply to full-stack mode only",
)


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture(scope="module")
def valid_token() -> str:
    return create_access_token(
        subject=str(settings.FIRST_SUPERUSER),
        expires_delta=timedelta(minutes=30),
    )


def _mcp_post(client: TestClient, headers: dict) -> int:
    """POST to the MCP endpoint and return the HTTP status code."""
    r = client.post(
        "/mcp/",
        json={"jsonrpc": "2.0", "method": "tools/list", "id": 1},
        headers=headers,
    )
    return r.status_code


def test_mcp_rejects_missing_token(client: TestClient) -> None:
    assert _mcp_post(client, {}) == 401


def test_mcp_rejects_wrong_scheme(client: TestClient) -> None:
    assert _mcp_post(client, {"Authorization": "Basic dXNlcjpwYXNz"}) == 401


def test_mcp_rejects_malformed_token(client: TestClient) -> None:
    assert _mcp_post(client, {"Authorization": "Bearer not.a.jwt"}) == 403


def test_mcp_rejects_tampered_token(client: TestClient, valid_token: str) -> None:
    tampered = valid_token[:-4] + "XXXX"
    assert _mcp_post(client, {"Authorization": f"Bearer {tampered}"}) == 403


def test_mcp_rejects_expired_token(client: TestClient) -> None:
    expired = create_access_token(
        subject=str(settings.FIRST_SUPERUSER),
        expires_delta=timedelta(seconds=-1),
    )
    assert _mcp_post(client, {"Authorization": f"Bearer {expired}"}) == 403


def test_mcp_accepts_valid_token(client: TestClient, valid_token: str) -> None:
    status = _mcp_post(client, {"Authorization": f"Bearer {valid_token}"})
    # 200 = MCP handled it; anything other than 401/403 means auth passed
    assert status not in (401, 403)
