"""Learned auto-generation cadence and caps."""
from __future__ import annotations

import asyncio
import random
from collections import defaultdict
from types import SimpleNamespace

from bot.cogs.ai_chat import GENERATION_MIN_THRESHOLD, AIChat
from core.config import DEFAULT_MODULES


class _Channel:
    id = 10
    name = "genital"

    def __init__(self) -> None:
        self.sent: list[str] = []

    async def send(self, content: str | None = None, **_kwargs):
        self.sent.append(str(content or ""))
        return SimpleNamespace(id=len(self.sent), content=content)


class _DB:
    async def count_ai_corpus(self, guild_id: int, channel_id: int) -> int:
        return 25


def _cog() -> AIChat:
    cog = AIChat.__new__(AIChat)
    cog.bot = SimpleNamespace(db=_DB(), hub=None)
    cog._rng = random.Random(7)
    cog._generation_counts = defaultdict(int)
    cog._generation_thresholds = {}
    cog._last_generation = {}
    cog.tracker = SimpleNamespace(note_bot_message=lambda *args, **kwargs: None)
    return cog


def test_random_threshold_is_five_to_twenty_five_by_default() -> None:
    cog = _cog()
    cfg = dict(DEFAULT_MODULES["ai_chat"])
    assert cfg["auto_generate_interval"] == 25
    assert cfg["auto_generate_randomize"] is True
    values = [cog._next_generation_threshold(cfg) for _ in range(500)]
    assert min(values) == GENERATION_MIN_THRESHOLD == 5
    assert max(values) == 25
    assert all(5 <= value <= 25 for value in values)


def test_fixed_threshold_uses_interval_unchanged() -> None:
    cog = _cog()
    cfg = dict(DEFAULT_MODULES["ai_chat"], auto_generate_interval=17, auto_generate_randomize=False)
    assert cog._next_generation_threshold(cfg) == 17


def test_auto_generation_posts_more_than_six_times_per_hour() -> None:
    cog = _cog()
    cfg = dict(
        DEFAULT_MODULES["ai_chat"],
        auto_generate_enabled=True,
        auto_generate_interval=5,
        auto_generate_randomize=False,
    )
    channel = _Channel()
    guild = SimpleNamespace(id=7)
    now = [1000.0]
    cog._clock = lambda: now[0]
    counter = {"n": 0}

    async def fake_generate(*_args, **_kwargs) -> str:
        counter["n"] += 1
        return f"learned line {counter['n']}"

    cog._generate_text = fake_generate  # type: ignore[method-assign]

    for _ in range(35):
        now[0] += 60.0
        asyncio.run(
            cog._after_learned_message(SimpleNamespace(channel=channel), guild, cfg)
        )

    # Posts at calls 5, 10, 15, 20, 25, 30 and 35: all within one hour, and
    # the old 6/hour cap would have blocked the seventh.
    assert len(channel.sent) == 7
    assert now[0] - 1000.0 < 3600.0
