"""Configuration store and validation for THE FLUSSINATOR.

The dashboard, API and Discord bot all read from the same JSON document. This
module owns the defaults and makes sure whatever the browser sends is sane
before it is written to disk or handed to the bot.
"""
from __future__ import annotations

import copy
import json
import logging
import os
import re
import threading
from pathlib import Path
from typing import Any, Callable

from core.ai import DEFAULT_SYSTEM_PROMPT

log = logging.getLogger("kestrel.config")

CONFIG_VERSION = 1

DEFAULT_MODULES: dict[str, dict[str, Any]] = {
    "moderation": {
        "enabled": True,
        "dm_on_action": True,
        "require_reason": False,
        "delete_command": True,
        "log_channel": "mod-log",
        "warn_thresholds": [
            {"warns": 3, "action": "timeout", "duration_minutes": 60},
            {"warns": 5, "action": "kick", "duration_minutes": 0},
        ],
    },
    "automod": {
        "enabled": True,
        "block_invites": True,
        "block_links": False,
        "block_mentions": True,
        "mention_limit": 5,
        "block_caps": True,
        "caps_threshold": 70,
        "bad_words_enabled": True,
        "bad_words": ["buyfollowers", "freemoney", "crypto-pump"],
        "spam_enabled": True,
        "spam_messages": 6,
        "spam_seconds": 5,
        "action": "timeout",
        "timeout_minutes": 10,
        "log_channel": "mod-log",
        "exempt_channels": ["staff-chat"],
        "exempt_roles": ["moderator", "admin"],
    },
    "welcome": {
        "enabled": True,
        "welcome_channel": "welcome",
        "welcome_embed": True,
        "welcome_title": "A new member has landed",
        "welcome_message": (
            "Welcome to **{server}**, {user}! You're member **#{member_count}**. "
            "Grab a coffee and make yourself at home. 🌿"
        ),
        "welcome_color": "#c8f56a",
        "auto_role": "member",
        "dm_enabled": False,
        "dm_message": (
            "Hey {username}, welcome to {server}! We're glad you're here. "
            "Start with #rules when you're ready."
        ),
        "leave_enabled": True,
        "leave_channel": "welcome",
        "leave_message": "{username} has left the nest. We're now at **{member_count}** members.",
    },
    "logs": {
        "enabled": True,
        "log_channel": "audit-log",
        "log_messages": True,
        "log_members": True,
        "log_moderation": True,
        "log_roles": True,
        "log_voice": True,
        "log_server": False,
        "ignore_bots": True,
        "ignore_channels": ["bot-spam"],
    },
    "roles": {
        "enabled": True,
        "reaction_mode": "toggle",
        "reaction_roles": [
            {
                "channel_id": "roles",
                "message_id": "1180246987426504704",
                "emoji": "🎮",
                "role_id": "gamer",
                "label": "Gamer",
                "description": "Find a squad for game night",
            },
            {
                "channel_id": "roles",
                "message_id": "1180246987426504704",
                "emoji": "🎨",
                "role_id": "artist",
                "label": "Artist",
                "description": "Share what you're working on",
            },
            {
                "channel_id": "roles",
                "message_id": "1180246987426504704",
                "emoji": "📣",
                "role_id": "events",
                "label": "Event pings",
                "description": "Never miss a community night",
            },
            {
                "channel_id": "roles",
                "message_id": "1180246987426504704",
                "emoji": "🧪",
                "role_id": "playtester",
                "label": "Playtester",
                "description": "Early looks at community projects",
            },
        ],
        "dm_on_role": False,
        "assignable_roles": ["events", "polls", "announcements"],
    },
    "leveling": {
        "enabled": True,
        "xp_min": 15,
        "xp_max": 25,
        "cooldown_seconds": 60,
        "level_curve": "classic",
        "announce_mode": "channel",
        "announce_channel": "level-up",
        "level_up_message": "GG {user}, you just reached **level {level}**! 🎉",
        "level_roles": [
            {"level": 5, "role_id": "regular"},
            {"level": 10, "role_id": "trusted"},
            {"level": 20, "role_id": "veteran"},
        ],
        "stack_rewards": True,
        "ignored_channels": ["bot-spam"],
        "ignored_roles": [],
    },
    "tickets": {
        "enabled": True,
        "panel_channel": "open-a-ticket",
        "panel_title": "Need a hand?",
        "panel_message": (
            "Our support team is one click away. Open a ticket and we'll be with "
            "you as soon as we can."
        ),
        "panel_color": "#c8f56a",
        "button_label": "Open a ticket",
        "category_id": "tickets",
        "support_roles": ["moderator", "support"],
        "log_channel": "ticket-logs",
        "max_open_per_user": 1,
        "ping_support": True,
        "allow_user_close": True,
    },
    "temp_voice": {
        "enabled": True,
        "hub_channel_id": "join-to-create",
        "category_id": "voice-hub",
        "name_template": "🔊 {username}'s lounge",
        "user_limit": 0,
        "bitrate_kbps": 64,
        "delete_when_empty": True,
        "allowed_role_ids": [],
    },
    "custom_commands": {
        "enabled": True,
        "delete_trigger": False,
        "commands": [
            {
                "name": "rules",
                "description": "Where to find the rules",
                "response": (
                    "You can find our rules in <#rules>. Be kind, stay curious, "
                    "and leave every corner brighter than you found it. 🌿"
                ),
                "embed": True,
            },
            {
                "name": "socials",
                "description": "Our community links",
                "response": (
                    "Website: flussinator.example\nX: @flussinator\nStatus: status.flussinator.example"
                ),
                "embed": True,
            },
            {
                "name": "coffee",
                "description": "A tiny break",
                "response": "☕ Brewing a fresh virtual coffee for {user}...",
                "embed": False,
            },
        ],
    },
    "embeds": {
        "enabled": True,
        "destination_channel": "general",
        "default_color": "#c8f56a",
        "default_footer": "THE FLUSSINATOR HQ",
        "allowed_roles": ["admin", "moderator"],
        "allow_everyone": False,
    },
    "utility": {
        "enabled": True,
        "prefix": "!",
        "ephemeral_responses": True,
        "delete_invocation": False,
        "dm_help": False,
    },
    "ai_chat": {
        "enabled": True,
        "channels": ["general"],
        "respond_mode": "mentions",
        "creator_name": "Alex",
        "system_prompt": DEFAULT_SYSTEM_PROMPT,
        "extra_instructions": "",
        "model": "gpt-4o-mini",
        "temperature": 0.85,
        "max_tokens": 220,
        "history_turns": 12,
        "memory_enabled": True,
        "memory_retention_days": 90,
        "adapt_tone": True,
        "cooldown_seconds": 4,
        "ambient_share_percent": 8,
        "typing_indicator": True,
        # GenAI-style opt-in reading and learned auto-generation.
        "read_messages": False,
        "read_channels": [],
        "read_filter_words": [],
        "read_ignore_links": True,
        "read_ignore_commands": True,
        "read_ignore_mentions": False,
        "corpus_retention_days": 30,
        "auto_generate_enabled": False,
        "auto_generate_interval": 25,
        "auto_generate_randomize": True,
        "auto_generate_backend": "markov",
        "auto_generate_max_per_hour": 6,
        "strip_mentions": True,
        "strip_links": True,
        "locale": "en",
    },
}

MODULE_NAMES: dict[str, str] = {
    "moderation": "Moderation",
    "automod": "AutoMod",
    "welcome": "Welcome",
    "logs": "Server Logs",
    "roles": "Roles & Reaction Roles",
    "leveling": "Leveling",
    "tickets": "Tickets",
    "temp_voice": "Temp Voice",
    "custom_commands": "Custom Commands",
    "embeds": "Embeds",
    "utility": "Utility & Info",
    "ai_chat": "AI Chat",
}

LIST_OBJECT_KEYS = {"warn_thresholds", "reaction_roles", "level_roles", "commands"}
COLOR_KEYS = {
    "welcome_color",
    "panel_color",
    "default_color",
}
ENUMS: dict[tuple[str, str], set[str]] = {
    ("automod", "action"): {"delete", "warn", "timeout"},
    ("roles", "reaction_mode"): {"toggle", "add_only", "unique"},
    ("leveling", "level_curve"): {"classic", "fast", "marathon"},
    ("leveling", "announce_mode"): {"channel", "dm", "off"},
    ("ai_chat", "respond_mode"): {"mentions", "channel"},
    ("ai_chat", "auto_generate_backend"): {"markov", "ai", "hybrid"},
}
INT_BOUNDS: dict[tuple[str, str], tuple[int, int]] = {
    ("automod", "mention_limit"): (2, 25),
    ("automod", "caps_threshold"): (50, 100),
    ("automod", "spam_messages"): (2, 20),
    ("automod", "spam_seconds"): (1, 30),
    ("automod", "timeout_minutes"): (1, 10080),
    ("leveling", "xp_min"): (1, 100),
    ("leveling", "xp_max"): (1, 200),
    ("leveling", "cooldown_seconds"): (0, 3600),
    ("tickets", "max_open_per_user"): (1, 5),
    ("temp_voice", "user_limit"): (0, 99),
    ("temp_voice", "bitrate_kbps"): (8, 384),
    ("ai_chat", "max_tokens"): (60, 500),
    ("ai_chat", "history_turns"): (2, 40),
    ("ai_chat", "memory_retention_days"): (1, 365),
    ("ai_chat", "cooldown_seconds"): (0, 120),
    ("ai_chat", "ambient_share_percent"): (2, 20),
    ("ai_chat", "corpus_retention_days"): (1, 90),
    ("ai_chat", "auto_generate_interval"): (5, 500),
    ("ai_chat", "auto_generate_max_per_hour"): (1, 30),
}
FLOAT_BOUNDS: dict[tuple[str, str], tuple[float, float]] = {
    ("ai_chat", "temperature"): (0.0, 2.0),
}
CHANNEL_OR_ROLE_KEYS = {
    "log_channel",
    "welcome_channel",
    "auto_role",
    "leave_channel",
    "announce_channel",
    "panel_channel",
    "category_id",
    "hub_channel_id",
    "destination_channel",
}
STR_MAX = {
    "prefix": 3,
    "button_label": 80,
    "welcome_title": 256,
    "panel_title": 256,
    "name_template": 100,
    "default_footer": 256,
    "system_prompt": 8000,
    "extra_instructions": 2000,
    "creator_name": 80,
    "model": 80,
    "locale": 16,
}
OPTIONAL_STR_KEYS = {"extra_instructions"}
DEFAULT_STR_MAX = 2000
MAX_LIST_ITEMS = {
    "warn_thresholds": 8,
    "reaction_roles": 15,
    "level_roles": 30,
    "commands": 40,
    "bad_words": 100,
    "exempt_channels": 50,
    "exempt_roles": 50,
    "assignable_roles": 50,
    "ignored_channels": 50,
    "ignored_roles": 50,
    "support_roles": 25,
    "allowed_role_ids": 25,
    "allowed_roles": 25,
    "read_channels": 50,
    "read_filter_words": 100,
}
HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
COMMAND_NAME_RE = re.compile(r"^[a-z0-9_-]{1,32}$")
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class ConfigValidationError(ValueError):
    """Raised when a submitted module configuration is not valid."""


def _fail(module_id: str, key: str, message: str) -> None:
    raise ConfigValidationError(f"{module_id}.{key}: {message}")


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_item_list(module_id: str, key: str, value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        _fail(module_id, key, "must be a list")
    if len(value) > MAX_LIST_ITEMS.get(key, 30):
        _fail(module_id, key, f"cannot contain more than {MAX_LIST_ITEMS.get(key, 30)} items")

    cleaned: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    for index, raw in enumerate(value):
        where = f"{key}[{index}]"
        if not isinstance(raw, dict):
            _fail(module_id, where, "must be an object")

        if key == "warn_thresholds":
            expected = {"warns", "action", "duration_minutes"}
            if set(raw) != expected:
                _fail(module_id, where, f"expected keys {sorted(expected)}")
            warns = raw["warns"]
            if not _is_int(warns) or not 1 <= warns <= 20:
                _fail(module_id, where, "warns must be an integer between 1 and 20")
            if raw["action"] not in {"timeout", "kick", "ban"}:
                _fail(module_id, where, "action must be timeout, kick or ban")
            duration = raw["duration_minutes"]
            if not _is_int(duration) or not 0 <= duration <= 10080:
                _fail(module_id, where, "duration_minutes must be between 0 and 10080")
            if raw["action"] == "timeout" and duration < 1:
                _fail(module_id, where, "a timeout needs at least 1 minute")
            cleaned.append(
                {"warns": warns, "action": raw["action"], "duration_minutes": duration}
            )
        elif key == "reaction_roles":
            expected = {"channel_id", "message_id", "emoji", "role_id", "label", "description"}
            if set(raw) != expected:
                _fail(module_id, where, f"expected keys {sorted(expected)}")
            for field in expected:
                if not isinstance(raw[field], str):
                    _fail(module_id, f"{where}.{field}", "must be text")
            if not ID_RE.fullmatch(raw["channel_id"]):
                _fail(module_id, f"{where}.channel_id", "must be a channel ID")
            if not ID_RE.fullmatch(raw["message_id"]):
                _fail(module_id, f"{where}.message_id", "must be a message ID")
            if not ID_RE.fullmatch(raw["role_id"]):
                _fail(module_id, f"{where}.role_id", "must be a role ID")
            emoji = raw["emoji"].strip()
            if not 1 <= len(emoji) <= 64:
                _fail(module_id, f"{where}.emoji", "needs one emoji or custom emoji mention")
            label = raw["label"].strip()
            if not 1 <= len(label) <= 80:
                _fail(module_id, f"{where}.label", "must be between 1 and 80 characters")
            description = raw["description"].strip()
            if len(description) > 120:
                _fail(module_id, f"{where}.description", "cannot exceed 120 characters")
            cleaned.append(
                {
                    "channel_id": raw["channel_id"],
                    "message_id": raw["message_id"],
                    "emoji": emoji,
                    "role_id": raw["role_id"],
                    "label": label,
                    "description": description,
                }
            )
        elif key == "level_roles":
            expected = {"level", "role_id"}
            if set(raw) != expected:
                _fail(module_id, where, f"expected keys {sorted(expected)}")
            level = raw["level"]
            if not _is_int(level) or not 1 <= level <= 500:
                _fail(module_id, where, "level must be between 1 and 500")
            if not isinstance(raw["role_id"], str) or not ID_RE.fullmatch(raw["role_id"]):
                _fail(module_id, where, "role_id must be a role ID")
            cleaned.append({"level": level, "role_id": raw["role_id"]})
        elif key == "commands":
            expected = {"name", "description", "response", "embed"}
            if set(raw) != expected:
                _fail(module_id, where, f"expected keys {sorted(expected)}")
            name = raw["name"].strip().lower() if isinstance(raw["name"], str) else ""
            if not COMMAND_NAME_RE.fullmatch(name):
                _fail(module_id, f"{where}.name", "use 1-32 lowercase letters, numbers, - or _")
            if name in seen_names:
                _fail(module_id, f"{where}.name", "command names must be unique")
            seen_names.add(name)
            if not isinstance(raw["description"], str) or len(raw["description"]) > 100:
                _fail(module_id, f"{where}.description", "must be text up to 100 characters")
            if not isinstance(raw["response"], str) or not 1 <= len(raw["response"].strip()) <= 1500:
                _fail(module_id, f"{where}.response", "must be between 1 and 1500 characters")
            if not isinstance(raw["embed"], bool):
                _fail(module_id, f"{where}.embed", "must be true or false")
            cleaned.append(
                {
                    "name": name,
                    "description": raw["description"].strip(),
                    "response": raw["response"].strip(),
                    "embed": raw["embed"],
                }
            )
    return cleaned


def validate_module_config(
    module_id: str,
    incoming: Any,
    *,
    partial: bool = False,
    base: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate and normalize a module config.

    When partial is False every default key must be present (the dashboard sends
    the complete module config). When partial is True, incoming is merged over
    base before validation, which is handy for API consumers and tests.
    """
    if module_id not in DEFAULT_MODULES:
        raise KeyError(module_id)
    if not isinstance(incoming, dict):
        raise ConfigValidationError("Module configuration must be a JSON object")

    defaults = DEFAULT_MODULES[module_id]
    if partial:
        unknown = set(incoming) - set(defaults)
        if unknown:
            raise ConfigValidationError(f"Unknown setting(s): {', '.join(sorted(unknown))}")
        merged = copy.deepcopy(base if base is not None else defaults)
        merged.update(copy.deepcopy(incoming))
        incoming = merged
    else:
        unknown = set(incoming) - set(defaults)
        if unknown:
            raise ConfigValidationError(f"Unknown setting(s): {', '.join(sorted(unknown))}")
        missing = set(defaults) - set(incoming)
        if missing:
            raise ConfigValidationError(f"Missing setting(s): {', '.join(sorted(missing))}")

    cleaned: dict[str, Any] = {}
    for key, default in defaults.items():
        value = incoming[key]

        if key in LIST_OBJECT_KEYS:
            cleaned[key] = _validate_item_list(module_id, key, value)
            continue

        if isinstance(default, bool):
            if not isinstance(value, bool):
                _fail(module_id, key, "must be true or false")
            cleaned[key] = value
            continue

        if isinstance(default, float):
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                _fail(module_id, key, "must be a number")
            number = float(value)
            bounds = FLOAT_BOUNDS.get((module_id, key))
            if bounds and not bounds[0] <= number <= bounds[1]:
                _fail(module_id, key, f"must be between {bounds[0]} and {bounds[1]}")
            cleaned[key] = round(number, 2)
            continue

        if isinstance(default, int):
            if not _is_int(value):
                _fail(module_id, key, "must be a whole number")
            bounds = INT_BOUNDS.get((module_id, key))
            if bounds and not bounds[0] <= value <= bounds[1]:
                _fail(module_id, key, f"must be between {bounds[0]} and {bounds[1]}")
            cleaned[key] = value
            continue

        if isinstance(default, list):
            if not isinstance(value, list):
                _fail(module_id, key, "must be a list")
            limit = MAX_LIST_ITEMS.get(key, 100)
            if len(value) > limit:
                _fail(module_id, key, f"cannot contain more than {limit} items")
            result: list[str] = []
            for item in value:
                if not isinstance(item, str):
                    _fail(module_id, key, "every item must be text")
                text = item.strip()
                if not text:
                    _fail(module_id, key, "items cannot be empty")
                if len(text) > 150:
                    _fail(module_id, key, "items cannot exceed 150 characters")
                result.append(text)
            cleaned[key] = result
            continue

        # Remaining defaults are strings.
        if not isinstance(value, str):
            _fail(module_id, key, "must be text")
        if key in COLOR_KEYS:
            if not HEX_COLOR_RE.fullmatch(value):
                _fail(module_id, key, "must be a hex color like #c8f56a")
            cleaned[key] = value.lower()
            continue
        if key == "prefix":
            if not 1 <= len(value) <= 3 or any(ch.isspace() for ch in value):
                _fail(module_id, key, "must be 1-3 characters with no spaces")
            cleaned[key] = value
            continue

        max_len = STR_MAX.get(key, DEFAULT_STR_MAX)
        if len(value) > max_len:
            _fail(module_id, key, f"cannot exceed {max_len} characters")
        allow_empty = key in CHANNEL_OR_ROLE_KEYS or key in OPTIONAL_STR_KEYS
        if not allow_empty and not value.strip():
            _fail(module_id, key, "cannot be empty")
        if value != value.strip():
            value = value.strip()
        cleaned[key] = value

    # Cross-field rules.
    if module_id == "leveling":
        if cleaned["xp_min"] > cleaned["xp_max"]:
            raise ConfigValidationError("leveling.xp_min: cannot be greater than xp_max")
        if cleaned["level_curve"] not in ENUMS[("leveling", "level_curve")]:
            raise ConfigValidationError("leveling.level_curve: unknown curve")
        if cleaned["announce_mode"] not in ENUMS[("leveling", "announce_mode")]:
            raise ConfigValidationError("leveling.announce_mode: unknown mode")
    if module_id == "automod" and cleaned["action"] not in ENUMS[("automod", "action")]:
        raise ConfigValidationError("automod.action: unknown action")
    if module_id == "roles" and cleaned["reaction_mode"] not in ENUMS[("roles", "reaction_mode")]:
        raise ConfigValidationError("roles.reaction_mode: unknown mode")
    if module_id == "ai_chat":
        if cleaned["respond_mode"] not in ENUMS[("ai_chat", "respond_mode")]:
            raise ConfigValidationError("ai_chat.respond_mode: unknown mode")
        if cleaned["auto_generate_backend"] not in ENUMS[("ai_chat", "auto_generate_backend")]:
            raise ConfigValidationError("ai_chat.auto_generate_backend: unknown generator")
    return cleaned


class ConfigStore:
    """Thread-safe JSON-backed store for all module settings."""

    def __init__(self, path: str | os.PathLike[str]):
        self.path = Path(path)
        self._lock = threading.RLock()
        self._subscribers: list[Callable[[str, dict[str, Any]], None]] = []
        self._data: dict[str, Any] = {"version": CONFIG_VERSION, "modules": {}}
        self._load()

    # ------------------------------------------------------------------ load
    def _load(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        raw: dict[str, Any] | None = None
        if self.path.exists():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                if not isinstance(raw, dict) or not isinstance(raw.get("modules"), dict):
                    raise ValueError("config root is malformed")
            except Exception as exc:  # noqa: BLE001 - recover from any corrupt file
                backup = self.path.with_suffix(".corrupt.json")
                try:
                    self.path.replace(backup)
                except OSError:
                    pass
                log.warning("Could not read %s (%s); starting from defaults", self.path, exc)
                raw = None

        modules: dict[str, Any] = {}
        for module_id, defaults in DEFAULT_MODULES.items():
            stored = raw["modules"].get(module_id) if raw else None
            if isinstance(stored, dict):
                candidate = copy.deepcopy(defaults)
                candidate.update(copy.deepcopy(stored))
                # Preserve any keys added in newer versions, drop unknown ones.
                candidate = {key: candidate[key] for key in defaults}
                try:
                    modules[module_id] = validate_module_config(module_id, candidate)
                except ConfigValidationError as exc:
                    log.warning("Using defaults for %s (%s)", module_id, exc)
                    modules[module_id] = copy.deepcopy(defaults)
            else:
                modules[module_id] = copy.deepcopy(defaults)

        self._data = {"version": CONFIG_VERSION, "modules": modules}
        if raw is None or raw.get("version") != CONFIG_VERSION or raw.get("modules") != modules:
            self._save()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(self._data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        os.replace(tmp, self.path)

    # ---------------------------------------------------------------- reads
    def all_modules(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            return copy.deepcopy(self._data["modules"])

    def get_module(self, module_id: str) -> dict[str, Any]:
        if module_id not in DEFAULT_MODULES:
            raise KeyError(module_id)
        with self._lock:
            return copy.deepcopy(self._data["modules"][module_id])

    # --------------------------------------------------------------- writes
    def patch_module(self, module_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        if module_id not in DEFAULT_MODULES:
            raise KeyError(module_id)
        with self._lock:
            current = self._data["modules"][module_id]
            merged = validate_module_config(module_id, patch, partial=True, base=current)
            self._data["modules"][module_id] = merged
            self._save()
            result = copy.deepcopy(merged)
        self._notify(module_id, result)
        return result

    def replace_module(self, module_id: str, config: dict[str, Any]) -> dict[str, Any]:
        if module_id not in DEFAULT_MODULES:
            raise KeyError(module_id)
        with self._lock:
            validated = validate_module_config(module_id, config)
            self._data["modules"][module_id] = validated
            self._save()
            result = copy.deepcopy(validated)
        self._notify(module_id, result)
        return result

    def reset_module(self, module_id: str) -> dict[str, Any]:
        if module_id not in DEFAULT_MODULES:
            raise KeyError(module_id)
        with self._lock:
            fresh = copy.deepcopy(DEFAULT_MODULES[module_id])
            self._data["modules"][module_id] = fresh
            self._save()
            result = copy.deepcopy(fresh)
        self._notify(module_id, result)
        return result

    # ---------------------------------------------------------- subscribers
    def subscribe(self, callback: Callable[[str, dict[str, Any]], None]) -> None:
        self._subscribers.append(callback)

    def _notify(self, module_id: str, config: dict[str, Any]) -> None:
        for callback in list(self._subscribers):
            try:
                callback(module_id, copy.deepcopy(config))
            except Exception:  # noqa: BLE001 - a bad listener must not break saves
                log.exception("Config subscriber failed for %s", module_id)
