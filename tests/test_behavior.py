"""Tests for adaptive auto-chat pacing and channel-rhythm learning."""
from __future__ import annotations

import asyncio
from datetime import datetime
from types import SimpleNamespace

import discord

from bot.cogs.ai_chat import AIChat
from core.behavior import BehaviorTracker, count_emojis, reply_token_budget
from core.config import DEFAULT_MODULES

NOW = 1_763_000_000.0


class _FixedRng:
    def __init__(self, value: float):
        self.value = value

    def random(self) -> float:
        return self.value


def _feed_rolling(tracker: BehaviorTracker, now: float, *, guild: int = 1, channel: int = 10) -> None:
    """Five recent messages from two authors inside the rolling-chat window."""
    stamps = [now - 240, now - 200, now - 150, now - 100, now - 50]
    authors = [100, 200, 100, 200, 100]
    for ts, author in zip(stamps, authors):
        tracker.observe_human(guild, channel, author, "yeah that's a solid take honestly", now=ts)


def test_count_emojis_counts_unicode_and_custom() -> None:
    assert count_emojis("hi 😂 <:cat:123456789012345678>") == 2
    assert count_emojis("plain text with no emoji") == 0


def test_observe_human_learns_length_and_emoji_use() -> None:
    tracker = BehaviorTracker()
    text = "honestly the new update is pretty fun but the grind is rough 😂"
    observation = tracker.observe_human(1, 10, 100, text, now=NOW)

    assert observation.chars == len(text)
    assert observation.emojis == 1
    decision = tracker.inspect(1, 10, now=NOW)
    assert decision.recent_messages == 1
    assert decision.active_humans == 1
    assert decision.emoji_rate == 1.0
    assert 30 <= decision.target_chars <= 220
    assert reply_token_budget(decision.target_chars) >= 60


def test_merge_aggregates_warms_up_style_without_live_samples() -> None:
    tracker = BehaviorTracker()
    tracker.merge_aggregates(
        1,
        {0: 5, 12: 60},
        {10: (40, 40 * 120, 40 * 0)},
    )
    decision = tracker.inspect(1, 10, now=NOW)
    assert decision.target_chars == int(round(120 * 1.45))
    assert decision.emoji_rate == 0.0


def test_ambient_chat_stays_quiet_until_the_room_is_rolling() -> None:
    tracker = BehaviorTracker()
    tracker.observe_human(1, 10, 100, "hello", now=NOW - 60)
    tracker.observe_human(1, 10, 200, "hey", now=NOW - 30)

    decision = tracker.decide_ambient(
        1, 10, share_percent=20, now=NOW, rng=_FixedRng(0.0)
    )
    assert decision.speak is False
    assert decision.reason == "chat is slow"


def test_ambient_chat_joins_rolling_chat_by_share_and_respects_gap() -> None:
    tracker = BehaviorTracker()
    _feed_rolling(tracker, NOW)

    hit = tracker.decide_ambient(
        1, 10, share_percent=20, now=NOW, rng=_FixedRng(0.0)
    )
    assert hit.speak is True
    assert hit.reason == "join"
    assert 0 < hit.probability <= 0.2

    miss = tracker.decide_ambient(
        1, 10, share_percent=20, now=NOW, rng=_FixedRng(0.99)
    )
    assert miss.speak is False
    assert miss.reason == "roll missed"

    tracker.note_bot_message(1, 10, ambient=True, now=NOW)
    for offset in range(1, 6):
        tracker.observe_human(1, 10, 100 + offset % 2, "still talking here", now=NOW + offset)
    blocked = tracker.decide_ambient(
        1, 10, share_percent=20, now=NOW + 5, rng=_FixedRng(0.0)
    )
    assert blocked.speak is False
    assert blocked.reason == "just spoke"


def test_ambient_chat_blocks_during_learned_quiet_hours() -> None:
    tracker = BehaviorTracker()
    current_hour = datetime.fromtimestamp(NOW).astimezone().hour
    busy = {hour: 100 for hour in range(24)}
    busy[current_hour] = 0
    tracker.merge_aggregates(1, busy, {})
    _feed_rolling(tracker, NOW)

    decision = tracker.inspect(1, 10, share_percent=20, now=NOW)
    assert decision.hour_factor <= 0.70
    assert decision.probability == 0.0
    assert decision.reason == "quiet hour"
    assert tracker.decide_ambient(
        1, 10, share_percent=20, now=NOW, rng=_FixedRng(0.0)
    ).speak is False


def test_ambient_chat_respects_recent_volume_cap() -> None:
    tracker = BehaviorTracker()
    for offset in range(6):
        tracker.observe_human(1, 10, 100 + offset % 2, "chatting away", now=NOW - 30 + offset)
    for ago in (400, 300, 200, 100):
        tracker.note_bot_message(1, 10, ambient=True, now=NOW - ago)

    decision = tracker.decide_ambient(
        1, 10, share_percent=20, now=NOW, rng=_FixedRng(0.0)
    )
    assert decision.speak is False
    assert decision.reason == "ten-minute cap"


class _LockedStore:
    def get_module(self, module_id: str):
        if module_id == "utility":
            return {"prefix": "!"}
        return DEFAULT_MODULES["ai_chat"]


class _LockedDB:
    async def is_ai_channel_locked(self, guild_id: int, channel_id: int) -> bool:
        return guild_id == 1 and channel_id == 55


def test_locked_channel_ignores_direct_mentions() -> None:
    cog = object.__new__(AIChat)
    cog.bot = SimpleNamespace(store=_LockedStore(), db=_LockedDB())
    cog.tracker = BehaviorTracker()
    message = SimpleNamespace(
        guild=SimpleNamespace(id=1),
        author=SimpleNamespace(bot=False, id=99),
        channel=SimpleNamespace(id=55, parent_id=None),
        content="<@123> hello there",
        type=discord.MessageType.default,
    )

    asyncio.run(AIChat.on_message(cog, message))

    assert cog.tracker.ambient_summary(1, 55, now=NOW)["channel_day"] == 0
    assert cog.tracker.inspect(1, 55, now=NOW).recent_messages == 0
