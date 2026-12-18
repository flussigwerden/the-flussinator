"""Config store and validation tests."""
from __future__ import annotations

import pytest

from core.config import (
    DEFAULT_MODULES,
    ConfigStore,
    ConfigValidationError,
    validate_module_config,
)


@pytest.mark.parametrize("module_id", sorted(DEFAULT_MODULES))
def test_every_default_module_validates(module_id: str) -> None:
    cleaned = validate_module_config(module_id, DEFAULT_MODULES[module_id])
    assert cleaned == DEFAULT_MODULES[module_id]


def test_partial_patch_merges_over_base() -> None:
    cleaned = validate_module_config(
        "automod", {"block_links": True}, partial=True
    )
    assert cleaned["block_links"] is True
    assert cleaned["block_invites"] == DEFAULT_MODULES["automod"]["block_invites"]


def test_unknown_setting_is_rejected() -> None:
    with pytest.raises(ConfigValidationError):
        validate_module_config("welcome", {"nope": True}, partial=True)


def test_invalid_escalation_is_rejected() -> None:
    bad = [{"warns": 3, "action": "timeout", "duration_minutes": 0}]
    with pytest.raises(ConfigValidationError):
        validate_module_config("moderation", {"warn_thresholds": bad}, partial=True)


def test_store_persists_and_resets(tmp_path) -> None:
    store = ConfigStore(tmp_path / "config.json")

    store.patch_module("welcome", {"welcome_message": "Hello {user}"})
    assert store.get_module("welcome")["welcome_message"] == "Hello {user}"

    reloaded = ConfigStore(tmp_path / "config.json")
    assert reloaded.get_module("welcome")["welcome_message"] == "Hello {user}"

    reset = reloaded.reset_module("welcome")
    assert reset["welcome_message"] == DEFAULT_MODULES["welcome"]["welcome_message"]

def test_ai_chat_rejects_bad_tone_and_temperature() -> None:
    with pytest.raises(ConfigValidationError):
        validate_module_config("ai_chat", {"respond_mode": "always"}, partial=True)
    with pytest.raises(ConfigValidationError):
        validate_module_config("ai_chat", {"temperature": 9}, partial=True)
    with pytest.raises(ConfigValidationError):
        validate_module_config("ai_chat", {"history_turns": 1}, partial=True)


def test_ai_chat_allows_empty_extra_instructions() -> None:
    cleaned = validate_module_config("ai_chat", {"extra_instructions": ""}, partial=True)
    assert cleaned["extra_instructions"] == ""
