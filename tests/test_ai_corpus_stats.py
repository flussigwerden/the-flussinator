"""Live dashboard stats helpers for AI memory and the learned corpus."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

from bot.cogs.ai_chat import AIChat
from core.config import DEFAULT_MODULES


class FakeDB:
    async def ai_memory_overview(self, guild_id: int, limit: int = 8):
        return [{"user_id": 1, "kind": "preference", "content": "likes lo-fi"}]

    async def count_ai_memory(self, guild_id: int) -> int:
        return 1

    async def count_ai_memory_members(self, guild_id: int) -> int:
        return 1

    async def list_ai_channel_locks(self, guild_id: int):
        return [{"channel_id": 10}, {"channel_id": 404}]

    async def count_ai_corpus(self, guild_id: int) -> int:
        return 5

    async def count_ai_read_optouts(self, guild_id: int) -> int:
        return 2

    async def ai_corpus_channel_stats(self, guild_id: int):
        return [
            {"channel_id": 10, "messages": 4, "newest": "2026-01-02T03:04:05+00:00"},
            {"channel_id": 404, "messages": 1, "newest": "2026-01-01T00:00:00+00:00"},
        ]


class FakeGuild:
    id = 7

    def get_member(self, user_id: int):
        return SimpleNamespace(display_name="mika") if user_id == 1 else None

    def get_channel(self, channel_id: int):
        if channel_id == 10:
            return SimpleNamespace(name="genital")
        return None


def make_cog(**overrides):
    cfg = dict(DEFAULT_MODULES["ai_chat"])
    cfg.update(overrides)
    store = SimpleNamespace(get_module=lambda _module_id: cfg)
    bot = SimpleNamespace(db=FakeDB(), store=store)
    cog = AIChat.__new__(AIChat)
    cog.bot = bot
    return cog, cfg


def test_ai_reply_clean_enforces_lowercase_and_strips_prefix() -> None:
    assert AIChat._clean("THE FLUSSINATOR: Sure, it works.\n\n\n\nDone.") == "sure, it works.\n\ndone."
    assert AIChat._clean('  "It Works Fine."  ') == "it works fine."


def test_dead_end_reply_detection_rejects_stray_tokens_and_repeats() -> None:
    assert AIChat._needs_reply_retry("", []) is True
    assert AIChat._needs_reply_retry("at", []) is True
    assert AIChat._needs_reply_retry("i", []) is True
    assert AIChat._needs_reply_retry("[skip]", []) is True
    assert AIChat._needs_reply_retry("at me", []) is True
    good = "that actually makes sense, tell me more about it."
    assert AIChat._needs_reply_retry(good, []) is False
    repeated_history = [{"role": "assistant", "content": good.upper()}]
    assert AIChat._needs_reply_retry(good, repeated_history) is True


def test_memory_stats_reports_locks_corpus_and_reading_state() -> None:
    cog, _cfg = make_cog(read_messages=True)
    stats = asyncio.run(cog.memory_stats(FakeGuild()))
    assert stats["ok"] is True
    assert stats["count"] == 1
    assert stats["users"] == 1
    assert stats["notes"] == [{"user": "mika", "kind": "preference", "text": "likes lo-fi"}]
    assert stats["locked"] == [{"id": "10", "name": "genital"}, {"id": "404", "name": "404"}]
    assert stats["corpus_count"] == 5
    assert stats["optouts"] == 2
    assert stats["read_messages"] is True


def test_corpus_stats_reports_configured_opt_in_channels() -> None:
    cog, _cfg = make_cog(
        read_messages=True,
        read_channels=["10", "404"],
        auto_generate_enabled=True,
        auto_generate_interval=40,
        auto_generate_randomize=False,
        auto_generate_backend="hybrid",
        corpus_retention_days=14,
    )
    stats = asyncio.run(cog.corpus_stats(FakeGuild()))
    assert stats["ok"] is True
    assert stats["count"] == 5
    assert stats["channels"] == [
        {"id": "10", "name": "genital", "messages": 4, "newest": "2026-01-02T03:04:05+00:00"},
        {"id": "404", "name": "404", "messages": 1, "newest": "2026-01-01T00:00:00+00:00"},
    ]
    assert stats["read_channels"] == ["#genital", "404"]
    assert stats["read_channels_configured"] == 2
    assert stats["auto_generate_enabled"] is True
    assert stats["auto_generate_interval"] == 40
    assert stats["auto_generate_randomize"] is False
    assert stats["auto_generate_backend"] == "hybrid"
    assert stats["retention_days"] == 14
    assert stats["optouts"] == 2
