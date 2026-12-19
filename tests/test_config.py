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


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("corpus_retention_days", 0),
        ("corpus_retention_days", 91),
        ("auto_generate_interval", 4),
        ("auto_generate_interval", 501),
    ],
)
def test_learned_generation_bounds_are_enforced(key: str, value: int) -> None:
    with pytest.raises(ConfigValidationError):
        validate_module_config("ai_chat", {key: value}, partial=True)


def test_auto_generation_has_no_hourly_cap_setting() -> None:
    assert "auto_generate_max_per_hour" not in DEFAULT_MODULES["ai_chat"]
    with pytest.raises(ConfigValidationError):
        validate_module_config("ai_chat", {"auto_generate_max_per_hour": 6}, partial=True)


def test_learned_generation_enums_and_lists_validate() -> None:
    with pytest.raises(ConfigValidationError):
        validate_module_config("ai_chat", {"auto_generate_backend": "magic"}, partial=True)
    with pytest.raises(ConfigValidationError):
        validate_module_config("ai_chat", {"read_channels": "general"}, partial=True)
    with pytest.raises(ConfigValidationError):
        validate_module_config(
            "ai_chat", {"read_filter_words": [f"word{i}" for i in range(101)]}, partial=True
        )
    cleaned = validate_module_config(
        "ai_chat",
        {
            "read_messages": True,
            "read_channels": ["10", "general"],
            "read_filter_words": ["spoilers", "leak"],
            "corpus_retention_days": 30,
            "auto_generate_enabled": True,
            "auto_generate_interval": 25,
            "auto_generate_randomize": True,
            "auto_generate_backend": "hybrid",
            "strip_mentions": True,
            "strip_links": False,
            "locale": "en",
        },
        partial=True,
    )
    assert cleaned["read_channels"] == ["10", "general"]
    assert cleaned["strip_links"] is False
    assert cleaned["auto_generate_backend"] == "hybrid"
