"""Tests for Discord replies to THE FLUSSINATOR's own messages."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import discord

from bot.cogs.ai_chat import AIChat
from core.config import DEFAULT_MODULES

BOT_ID = 999
GUILD_ID = 1
CHANNEL_ID = 10
BOT_MESSAGE_ID = 777


class _Store:
    def __init__(self, cfg: dict):
        self.cfg = cfg

    def get_module(self, module_id: str):
        if module_id == "ai_chat":
            return self.cfg
        return {"prefix": "!"}


class _DB:
    async def is_ai_channel_locked(self, guild_id: int, channel_id: int) -> bool:
        return False

    async def load_ai_behavior(self, guild_id: int, days: int):
        return {}, {}

    async def purge_ai_behavior(self, guild_id: int, days: int) -> int:
        return 0


class _Channel:
    def __init__(self, target=None, *, fail_fetch: bool = False):
        self.id = CHANNEL_ID
        self.parent_id = None
        self.name = "general"
        self.sent: list[dict] = []
        self.fetched: list[int] = []
        self.target = target
        self.fail_fetch = fail_fetch

    async def send(self, **kwargs):
        self.sent.append(kwargs)
        return SimpleNamespace(id=555, content=kwargs.get("content", ""))

    async def fetch_message(self, message_id: int):
        self.fetched.append(message_id)
        if self.fail_fetch or self.target is None:
            raise RuntimeError("unknown message")
        return self.target


class _Client:
    configured = True

    def __init__(self, reply: str = "fair, but i'd still eat it."):
        self.reply = reply
        self.calls: list[dict] = []

    async def complete(self, messages, *, model, temperature=0.85, max_tokens=220):
        self.calls.append(
            {"messages": messages, "model": model, "temperature": temperature, "max_tokens": max_tokens}
        )
        return self.reply

    async def aclose(self) -> None:
        pass


def _bot_message(clean: str = "pineapple on pizza is a war crime"):
    return SimpleNamespace(
        id=BOT_MESSAGE_ID,
        author=SimpleNamespace(id=BOT_ID),
        content=clean,
        clean_content=clean,
    )


def _make_cog(reply: str = "fair, but i'd still eat it."):
    cfg = dict(DEFAULT_MODULES["ai_chat"])
    cfg.update(
        enabled=True,
        channels=[],
        respond_mode="mentions",
        typing_indicator=False,
        memory_enabled=False,
        cooldown_seconds=0,
        history_turns=12,
        model="test-model",
    )
    bot = SimpleNamespace(
        user=SimpleNamespace(id=BOT_ID),
        store=_Store(cfg),
        db=_DB(),
        hub=None,
    )
    cog = AIChat(bot)
    client = _Client(reply)
    cog.client = client  # type: ignore[assignment]
    return cog, client


def _human_message(channel: _Channel, content: str, *, reference=None, mentions=()):
    return SimpleNamespace(
        guild=SimpleNamespace(id=GUILD_ID, name="Test Server"),
        author=SimpleNamespace(id=100, bot=False, display_name="Mika"),
        channel=channel,
        content=content,
        type=discord.MessageType.reply if reference is not None else discord.MessageType.default,
        mentions=list(mentions),
        reference=reference,
    )


def test_reply_with_cold_cache_fetches_bot_message_and_quotes_it() -> None:
    target = _bot_message()
    channel = _Channel(target=target)
    reference = SimpleNamespace(resolved=None, message_id=BOT_MESSAGE_ID, cached_message=None)
    message = _human_message(channel, "yeah, it's a crime against food", reference=reference)
    cog, client = _make_cog()

    asyncio.run(AIChat.on_message(cog, message))

    assert channel.fetched == [BOT_MESSAGE_ID]
    assert len(client.calls) == 1
    system = client.calls[0]["messages"][0]["content"]
    assert "## Replying to your earlier message" in system
    assert 'Your earlier message: "pineapple on pizza is a war crime"' in system
    assert "Mirror their tone, energy and length" in system
    assert client.calls[0]["messages"][-1] == {
        "role": "user",
        "content": "Mika: yeah, it's a crime against food",
    }

    assert len(channel.sent) == 1
    sent = channel.sent[0]
    assert sent["content"] == "fair, but i'd still eat it."
    assert sent["reference"] is message
    assert sent["mention_author"] is False
    assert cog._history[CHANNEL_ID][-1] == {
        "role": "assistant",
        "content": "fair, but i'd still eat it.",
    }
    assert cog._bot_messages[(CHANNEL_ID, 555)] == "fair, but i'd still eat it."


def test_reply_with_cached_resolved_message_skips_fetch() -> None:
    target = _bot_message("salty fruit on bread, bold strategy")
    channel = _Channel(target=None, fail_fetch=True)
    reference = SimpleNamespace(resolved=target, message_id=BOT_MESSAGE_ID)
    message = _human_message(channel, "bold is one word for it", reference=reference)
    cog, client = _make_cog("you're welcome, i think.")

    asyncio.run(AIChat.on_message(cog, message))

    assert channel.fetched == []
    assert len(channel.sent) == 1
    system = client.calls[0]["messages"][0]["content"]
    assert 'Your earlier message: "salty fruit on bread, bold strategy"' in system


def test_reply_with_failed_fetch_still_uses_recent_bot_message_cache() -> None:
    channel = _Channel(target=None, fail_fetch=True)
    reference = SimpleNamespace(resolved=None, message_id=BOT_MESSAGE_ID, cached_message=None)
    message = _human_message(channel, "explain yourself", reference=reference)
    cog, client = _make_cog("no i don't think i will.")

    cog._bot_messages[(CHANNEL_ID, BOT_MESSAGE_ID)] = "pineapple on pizza is a war crime"
    asyncio.run(AIChat.on_message(cog, message))

    assert channel.fetched == []
    assert len(channel.sent) == 1
    system = client.calls[0]["messages"][0]["content"]
    assert 'Your earlier message: "pineapple on pizza is a war crime"' in system


def test_reply_to_another_member_is_not_a_direct_trigger() -> None:
    other = SimpleNamespace(
        id=888,
        author=SimpleNamespace(id=456),
        content="i love pineapple pizza",
        clean_content="i love pineapple pizza",
    )
    channel = _Channel(target=other)
    reference = SimpleNamespace(resolved=other, message_id=888)
    message = _human_message(channel, "yeah same honestly", reference=reference)
    cog, client = _make_cog()

    asyncio.run(AIChat.on_message(cog, message))

    assert channel.sent == []
    assert client.calls == []


def test_direct_mention_does_not_add_reply_section() -> None:
    channel = _Channel()
    mention = SimpleNamespace(id=BOT_ID, display_name="THE FLUSSINATOR.")
    message = _human_message(channel, "<@999> what do you think?", mentions=[mention])
    cog, client = _make_cog("it's fine. stop asking me.")

    asyncio.run(AIChat.on_message(cog, message))

    assert len(channel.sent) == 1
    system = client.calls[0]["messages"][0]["content"]
    assert "## Replying to your earlier message" not in system
