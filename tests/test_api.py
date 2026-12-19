"""Dashboard API smoke tests against an isolated data directory."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from core.config import DEFAULT_MODULES
from server.main import create_app


TEST_PASSWORD = "Test-Workspace-Pass-7!"


@pytest.fixture()
def app(tmp_path):
    return create_app(tmp_path, start_bot=False, workspace_password=TEST_PASSWORD)


@pytest.fixture()
def client(app):
    with TestClient(app) as test_client:
        login = test_client.post("/api/auth/login", json={"password": TEST_PASSWORD})
        assert login.status_code == 200
        yield test_client


def test_health_reports_demo_mode(client: TestClient) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["mode"] == "demo"
    assert body["connected"] is False


def test_bootstrap_has_every_module(client: TestClient) -> None:
    response = client.get("/api/bootstrap")
    assert response.status_code == 200
    body = response.json()
    assert set(body["modules"]) == set(DEFAULT_MODULES)
    assert body["guild"]["name"]
    assert body["channels"] and body["roles"]
    assert len(body["kpis"]) == 4


def test_patch_persists_and_reset_restores(client: TestClient) -> None:
    patch = client.patch("/api/modules/welcome", json={"welcome_message": "Hi {user}!"})
    assert patch.status_code == 200
    body = patch.json()
    assert body["module"]["welcome_message"] == "Hi {user}!"
    assert "welcome_message" in body["changed"]

    assert client.get("/api/modules/welcome").json()["module"]["welcome_message"] == "Hi {user}!"

    reset = client.post("/api/modules/welcome/reset")
    assert reset.status_code == 200
    assert (
        reset.json()["module"]["welcome_message"]
        == DEFAULT_MODULES["welcome"]["welcome_message"]
    )


def test_ai_personality_brief_is_editable_and_persists(client: TestClient) -> None:
    patch = client.patch(
        "/api/modules/ai_chat",
        json={
            "system_prompt": "You are THE FLUSSINATOR, dry and sarcastic.",
            "extra_instructions": "never use emoji",
        },
    )
    assert patch.status_code == 200
    body = patch.json()
    assert body["module"]["system_prompt"] == "You are THE FLUSSINATOR, dry and sarcastic."
    assert body["module"]["extra_instructions"] == "never use emoji"
    saved = client.get("/api/modules/ai_chat").json()["module"]
    assert saved["system_prompt"] == "You are THE FLUSSINATOR, dry and sarcastic."
    assert saved["extra_instructions"] == "never use emoji"


def test_invalid_patch_is_rejected(client: TestClient) -> None:
    response = client.patch("/api/modules/automod", json={"enabled": "yes"})
    assert response.status_code == 422


def test_unknown_module_is_404(client: TestClient) -> None:
    assert client.get("/api/modules/nope").status_code == 404
    assert client.patch("/api/modules/nope", json={}).status_code == 404


def test_demo_action_returns_activity(client: TestClient) -> None:
    response = client.post("/api/actions/test-welcome", json={})
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["activity"]["type"]

def test_ai_memory_stats_action_in_demo(client: TestClient) -> None:
    response = client.post("/api/actions/ai-memory-stats", json={})
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["count"] >= 1
    assert body["notes"]


def test_ai_chat_action_in_demo_returns_activity(client: TestClient) -> None:
    response = client.post("/api/actions/test-ai-chat", json={})
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["activity"]["type"] == "ai_chat"
