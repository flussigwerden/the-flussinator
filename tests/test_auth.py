"""Server-side workspace authentication tests."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from server.auth import AuthManager
from server.main import create_app

PASSWORD = "Test-Workspace-Pass-7!"


@pytest.fixture()
def app(tmp_path):
    return create_app(tmp_path, start_bot=False, workspace_password=PASSWORD)


@pytest.fixture()
def client(app):
    with TestClient(app) as test_client:
        yield test_client


def test_health_and_auth_status_are_public(client: TestClient) -> None:
    assert client.get("/api/health").status_code == 200
    status = client.get("/api/auth/status")
    assert status.status_code == 200
    body = status.json()
    assert body["configured"] is True
    assert body["authenticated"] is False


def test_protected_endpoints_require_login(client: TestClient) -> None:
    assert client.get("/api/bootstrap").status_code == 401
    assert client.patch("/api/modules/welcome", json={"welcome_message": "nope"}).status_code == 401
    assert client.post("/api/actions/sync-commands", json={}).status_code == 401
    assert client.get("/openapi.json").status_code == 401


def test_password_is_case_sensitive_and_grants_session(client: TestClient) -> None:
    wrong_case = client.post("/api/auth/login", json={"password": PASSWORD.lower()})
    assert wrong_case.status_code == 401
    wrong_value = client.post("/api/auth/login", json={"password": PASSWORD + " "})
    assert wrong_value.status_code == 401
    assert client.get("/api/bootstrap").status_code == 401

    login = client.post("/api/auth/login", json={"password": PASSWORD})
    assert login.status_code == 200
    assert login.json()["authenticated"] is True
    assert "flussinator_session" in login.cookies
    assert client.get("/api/bootstrap").status_code == 200

    status = client.get("/api/auth/status").json()
    assert status["authenticated"] is True


def test_logout_revokes_session(client: TestClient) -> None:
    assert client.post("/api/auth/login", json={"password": PASSWORD}).status_code == 200
    assert client.get("/api/bootstrap").status_code == 200

    logout = client.post("/api/auth/logout")
    assert logout.status_code == 200
    assert logout.json()["authenticated"] is False
    assert client.get("/api/bootstrap").status_code == 401
    assert client.get("/api/auth/status").json()["authenticated"] is False


def test_unconfigured_password_keeps_workspace_locked(tmp_path) -> None:
    app = create_app(tmp_path, start_bot=False, workspace_password="")
    with TestClient(app) as client:
        status = client.get("/api/auth/status").json()
        assert status["configured"] is False
        login = client.post("/api/auth/login", json={"password": PASSWORD})
        assert login.status_code == 503
        assert client.get("/api/bootstrap").status_code == 401


def test_websocket_rejects_unauthenticated_connections(client: TestClient) -> None:
    with pytest.raises(Exception):
        with client.websocket_connect("/ws"):
            pass


def test_auth_manager_rate_limits_repeated_failures() -> None:
    clock = [0.0]
    auth = AuthManager(PASSWORD, clock=lambda: clock[0])
    for _ in range(8):
        ok, _, status_code, token = auth.login("wrong", ip="1.2.3.4")
        assert ok is False
        assert status_code == 401
        assert token is None
    ok, message, status_code, _ = auth.login(PASSWORD, ip="1.2.3.4")
    assert ok is False
    assert status_code == 429
    assert "Too many" in message

    # A different address is not blocked, and the window eventually clears.
    assert auth.login(PASSWORD, ip="5.6.7.8")[0] is True
    clock[0] = 301.0
    assert auth.login(PASSWORD, ip="1.2.3.4")[0] is True


def test_sessions_expire() -> None:
    clock = [0.0]
    auth = AuthManager(PASSWORD, ttl_seconds=60, clock=lambda: clock[0])
    ok, _, _, token = auth.login(PASSWORD)
    assert ok and token
    assert auth.is_authenticated(token) is True
    clock[0] = 61.0
    assert auth.is_authenticated(token) is False
