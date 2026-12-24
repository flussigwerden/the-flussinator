from __future__ import annotations

import asyncio
import re
from types import SimpleNamespace

import discord

from bot.cogs.ai_chat import (
    FALLBACK_FOG_CLOSERS,
    FALLBACK_FOG_MIDDLES,
    FALLBACK_FOG_OMENS,
    FALLBACK_FOG_OPENERS,
    AIChat,
)
from core.config import DEFAULT_MODULES
from core.markov import GenerationError
from core.generator_service import (
    DEFAULT_GENERATOR_URL,
    GeneratorServiceError,
    generator_service_url,
)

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
    def __init__(self):
        self.corpus_rows: list[dict] = []
        self.memories: list[tuple] = []

    async def is_ai_channel_locked(self, guild_id: int, channel_id: int) -> bool:
        return False

    async def load_ai_behavior(self, guild_id: int, days: int):
        return {}, {}

    async def purge_ai_behavior(self, guild_id: int, days: int) -> int:
        return 0

    async def list_ai_corpus(self, guild_id: int, channel_id: int | None = None, *, limit: int = 4000):
        return list(self.corpus_rows)

    async def is_ai_opted_out(self, guild_id: int, user_id: int) -> bool:
        return False

    async def add_ai_memory(self, guild_id: int, user_id: int, kind: str, content: str) -> int:
        self.memories.append((guild_id, user_id, kind, content))
        return len(self.memories)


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

    def __init__(self, reply: str | list[str] = "fair, but i'd still eat it."):
        self.replies = [reply] if isinstance(reply, str) else list(reply)
        self.calls: list[dict] = []

    async def complete(self, messages, *, model, temperature=0.85, max_tokens=220):
        self.calls.append(
            {"messages": messages, "model": model, "temperature": temperature, "max_tokens": max_tokens}
        )
        if not self.replies:
            return ""
        return self.replies[min(len(self.calls) - 1, len(self.replies) - 1)]

    async def aclose(self) -> None:
        pass


class _FakeGenerator:
    configured = True
    base_url = "http://127.0.0.1:3000"

    def __init__(self, replies: list[str] | None = None):
        self.replies = list(replies or ["the server is lagging again but honestly same"])
        self.calls: list[dict] = []

    async def generate(self, channel_id, **kwargs):
        self.calls.append({"channel_id": channel_id, **kwargs})
        return list(self.replies)

    async def aclose(self) -> None:
        pass


class _SequenceGenerator(_FakeGenerator):
    def __init__(self, batches: list[list[str]]):
        super().__init__()
        self.batches = [list(batch) for batch in batches]

    async def generate(self, channel_id, **kwargs):
        self.calls.append({"channel_id": channel_id, **kwargs})
        if not self.batches:
            return []
        return list(self.batches.pop(0))


class _FailingGenerator(_FakeGenerator):
    async def generate(self, channel_id, **kwargs):
        self.calls.append({"channel_id": channel_id, **kwargs})
        raise GeneratorServiceError("Couldn't reach the generator service.")


class _DisabledGenerator(_FakeGenerator):
    configured = False


def _bot_message(clean: str = "pineapple on pizza is a war crime"):
    return SimpleNamespace(
        id=BOT_MESSAGE_ID,
        author=SimpleNamespace(id=BOT_ID),
        content=clean,
        clean_content=clean,
    )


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


def _mention():
    return SimpleNamespace(id=BOT_ID, display_name="THE FLUSSINATOR.")


def _make_cog(reply: str | list[str] = "fair, but i'd still eat it.", *, cooldown_seconds: int = 0):
    cfg = dict(DEFAULT_MODULES["ai_chat"])
    cfg.update(
        enabled=True,
        channels=[],
        respond_mode="mentions",
        typing_indicator=False,
        memory_enabled=False,
        cooldown_seconds=cooldown_seconds,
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


def test_generator_outage_answers_with_complete_local_fallback() -> None:
    channel = _Channel()
    message = _human_message(
        channel, "<@999> what do you think of the new update?", mentions=[_mention()]
    )
    cog, client = _make_cog()
    failing = _FailingGenerator()
    cog.generator = failing  # type: ignore[assignment]
    cog.bot.db.corpus_rows = [
        {"content": "the update feels like a haunted patch note", "author_name": "Mika"}
    ]

    asyncio.run(AIChat.on_message(cog, message))

    assert client.calls == []
    assert len(failing.calls) == 1
    assert len(channel.sent) == 1
    sent = channel.sent[0]
    assert sent["reference"] is message
    assert sent["mention_author"] is False
    content = sent["content"]
    assert content == content.lower()
    assert len(content.split()) >= 5
    assert content.endswith((".", "?", "!"))
    assert "backup" not in content
    assert cog._history[CHANNEL_ID][-1] == {"role": "assistant", "content": content}
    assert cog._bot_messages[(CHANNEL_ID, 555)] == content


def test_generator_outage_replies_stay_original_and_keep_answering() -> None:
    channel = _Channel()
    first = _human_message(channel, "<@999> what do you think?", mentions=[_mention()])
    second = _human_message(channel, "<@999> are you sure?", mentions=[_mention()])
    cog, client = _make_cog(cooldown_seconds=60)
    cog.generator = _FailingGenerator()  # type: ignore[assignment]

    asyncio.run(AIChat.on_message(cog, first))
    asyncio.run(AIChat.on_message(cog, second))

    assert client.calls == []
    assert len(channel.sent) == 2
    for entry in channel.sent:
        content = entry["content"]
        assert content == content.lower()
        assert len(content.split()) >= 5
        assert content.endswith((".", "?", "!"))
    assert channel.sent[0]["content"] != channel.sent[1]["content"]


def test_generator_service_is_the_default_brain() -> None:
    assert DEFAULT_GENERATOR_URL == "http://127.0.0.1:3000"
    fallback_lines = [
        *FALLBACK_FOG_OPENERS,
        *FALLBACK_FOG_OMENS,
        *FALLBACK_FOG_MIDDLES,
        *FALLBACK_FOG_CLOSERS["general"],
    ]
    for line in fallback_lines:
        assert line == line.lower()
        assert "backup" not in line
        assert line.endswith((".", "?", "!"))


def test_local_fallback_is_procedural_eccentric_and_context_aware() -> None:
    cog, _ = _make_cog()
    assert cog._fallback_category("no") == "disagreement"
    assert cog._fallback_category("what do you think?") == "question"
    assert cog._fallback_category("lol") == "laughter"
    assert cog._fallback_category("thanks") == "thanks"
    assert cog._fallback_category("hello there") == "greeting"
    assert cog._fallback_category("yeah") == "agreement"
    assert cog._fallback_category("i moved it to an alt") == "general"
    assert cog._fallback_category("what do you mean?") == "confusion"
    assert cog._fallback_topic("what do you think about the robotic update?") in {
        "robotic",
        "update",
    }
    line = cog._fog_fallback("general", "update")
    assert "update" in line
    assert line == line.lower()
    assert line.endswith((".", "?", "!"))
    assert len(line.split()) >= 12

    history: list[dict[str, str]] = []
    for _ in range(20):
        picked = cog._local_fallback(history, "what do you think about the robotic update?")
        assert picked == picked.lower()
        assert picked.endswith((".", "?", "!"))
        assert "backup" not in picked
        assert len(picked.split()) >= 10
        history.append({"role": "assistant", "content": picked})
    assert len({entry["content"] for entry in history}) >= 8
    assert any("update" in entry["content"] or "robotic" in entry["content"] for entry in history)


def test_fog_fallback_uses_markov_omen_and_never_reuses_canned_lines() -> None:
    cog, _ = _make_cog()
    line = cog._fog_fallback("general", "update", omen="the static remembers a blue hallway.")
    assert "update" in line
    assert "a loose omen from the static mutters: the static remembers a blue hallway." in line
    assert line == line.lower()
    assert line.endswith((".", "?", "!"))

    history: list[dict[str, str]] = []
    produced: list[str] = []
    for _ in range(40):
        picked = cog._local_fallback(history, "what do you think about the update?")
        produced.append(picked)
        history.append({"role": "assistant", "content": picked})
    assert len(set(produced)) == 40
    assert not (set(produced) & set(FALLBACK_FOG_OPENERS))


def test_original_fallback_wraps_local_markov_omen(monkeypatch) -> None:
    cog, _ = _make_cog()
    cog.bot.db.corpus_rows = [
        {"content": "hello world", "author_name": "Mika"},
        {"content": "the swamp remembers a blue hallway", "author_name": "Mika"},
        {"content": "haunted appliance appreciation hour", "author_name": "Mika"},
    ]
    monkeypatch.setattr(
        "bot.cogs.ai_chat.generate_message",
        lambda texts, rng: "the swamp remembers a blue hallway",
    )
    cfg = cog.bot.store.get_module("ai_chat")
    line = asyncio.run(
        cog._original_fallback(
            GUILD_ID, CHANNEL_ID, cfg, [], "what do you think about the update?"
        )
    )
    assert "update" in line
    assert "a loose omen from the static mutters: the swamp remembers a blue hallway." in line


def test_reply_size_varies_between_short_quips_and_elaboration() -> None:
    cog, _ = _make_cog()
    assert cog._wants_elaboration("no") is False
    assert cog._wants_elaboration("lol") is False
    assert cog._wants_elaboration("what?") is False
    assert cog._wants_elaboration("what do you think about the update?") is True
    assert cog._wants_elaboration("explain why the new patch feels wrong") is True
    assert cog._wants_elaboration("x" * 150) is True

    short_line = cog._local_fallback([], "no")
    long_line = cog._local_fallback([], "explain why the new patch feels wrong")
    assert short_line == short_line.lower()
    assert long_line == long_line.lower()
    assert len(short_line.split()) < len(long_line.split())
    assert len(re.findall(r"[.!?]+", short_line)) <= 3
    assert len(re.findall(r"[.!?]+", long_line)) >= 3


def test_generator_url_defaults_on_and_can_be_disabled(monkeypatch) -> None:
    monkeypatch.delenv("GENAI_GENERATOR_URL", raising=False)
    assert generator_service_url() == "http://127.0.0.1:3000"
    monkeypatch.setenv("GENAI_GENERATOR_URL", "off")
    assert generator_service_url() == ""
    monkeypatch.setenv("GENAI_GENERATOR_URL", " http://127.0.0.1:4567/ ")
    assert generator_service_url() == "http://127.0.0.1:4567"


def test_ambient_generator_skips_degenerate_lines_in_the_batch(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("GENAI_GENERATOR_KEEPER_PATH", str(tmp_path))
    channel = _Channel()
    message = _human_message(channel, "anyone else think the update is mid?")
    cog, client = _make_cog()
    fake = _FakeGenerator(["hi", "@someone", "lol okay", "the server is lagging again but honestly same"])
    cog.generator = fake  # type: ignore[assignment]
    cog.bot.db.corpus_rows = [
        {"content": "the server is lagging again", "author_name": "Mika"},
        {"content": "honestly same every night", "author_name": "Mika"},
    ]
    history = [{"role": "user", "content": "Mika: anyone else think the update is mid?"}]

    asyncio.run(
        AIChat._reply(
            cog,
            message,
            message.guild,
            cog.cfg,
            history,
            ambient=True,
            author_line="Mika: anyone else think the update is mid?",
            user_content="anyone else think the update is mid?",
        )
    )

    assert client.calls == []
    assert len(fake.calls) == 1
    assert len(channel.sent) == 1
    assert channel.sent[0]["content"] == "the server is lagging again but honestly same."


def test_direct_mention_uses_genai_generator_without_model(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("GENAI_GENERATOR_KEEPER_PATH", str(tmp_path))
    channel = _Channel()
    message = _human_message(
        channel, "<@999> what do you think of the new update?", mentions=[_mention()]
    )
    cog, client = _make_cog()
    fake = _FakeGenerator(["the server is lagging again but honestly same"])
    cog.generator = fake  # type: ignore[assignment]
    cog.bot.db.corpus_rows = [
        {"content": "the server is lagging again", "author_name": "Mika"},
        {"content": "honestly same every night", "author_name": "Mika"},
    ]

    asyncio.run(AIChat.on_message(cog, message))

    assert client.calls == []
    assert len(fake.calls) == 1
    assert fake.calls[0]["channel_id"] == CHANNEL_ID
    assert fake.calls[0]["count"] == 5
    assert (tmp_path / f"{CHANNEL_ID}.txt").read_text(encoding="utf-8").splitlines() == [
        "the server is lagging again",
        "honestly same every night",
    ]
    assert len(channel.sent) == 1
    content = channel.sent[0]["content"]
    assert content == "the server is lagging again but honestly same."
    assert channel.sent[0]["reference"] is message
    assert cog._history[CHANNEL_ID][-1] == {"role": "assistant", "content": content}
    assert cog._bot_messages[(CHANNEL_ID, 555)] == content


def test_direct_reply_without_generator_uses_local_fallback() -> None:
    channel = _Channel()
    message = _human_message(channel, "<@999> are you there?", mentions=[_mention()])
    cog, client = _make_cog()
    disabled = _DisabledGenerator()
    cog.generator = disabled  # type: ignore[assignment]

    asyncio.run(AIChat.on_message(cog, message))

    assert client.calls == []
    assert disabled.calls == []
    assert len(channel.sent) == 1
    content = channel.sent[0]["content"]
    assert content == content.lower()
    assert content.endswith((".", "?", "!"))
    assert len(content.split()) >= 5
    assert "backup" not in content


def test_ambient_chat_uses_pure_genai_service_without_provider(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("GENAI_GENERATOR_KEEPER_PATH", str(tmp_path))
    channel = _Channel()
    message = _human_message(channel, "anyone else think the update is mid?")
    cog, client = _make_cog()
    fake = _FakeGenerator(["the server is lagging again but honestly same"])
    cog.generator = fake  # type: ignore[assignment]
    cog.bot.db.corpus_rows = [
        {"content": "the server is lagging again", "author_name": "Mika"},
        {"content": "honestly same every night", "author_name": "Mika"},
    ]
    history = [{"role": "user", "content": "Mika: anyone else think the update is mid?"}]

    asyncio.run(
        AIChat._reply(
            cog,
            message,
            message.guild,
            cog.cfg,
            history,
            ambient=True,
            author_line="Mika: anyone else think the update is mid?",
            user_content="anyone else think the update is mid?",
        )
    )

    assert client.calls == []
    assert len(fake.calls) == 1
    assert fake.calls[0]["channel_id"] == CHANNEL_ID
    assert fake.calls[0]["count"] == 5
    assert (tmp_path / f"{CHANNEL_ID}.txt").read_text(encoding="utf-8").splitlines() == [
        "the server is lagging again",
        "honestly same every night",
    ]
    assert len(channel.sent) == 1
    assert channel.sent[0]["content"] == "the server is lagging again but honestly same."
    assert channel.sent[0]["reference"] is message


def test_generator_failure_uses_local_fallback_not_model() -> None:
    channel = _Channel()
    message = _human_message(channel, "<@999> are you there?", mentions=[_mention()])
    cog, client = _make_cog()
    cog.generator = _FailingGenerator()  # type: ignore[assignment]

    asyncio.run(AIChat.on_message(cog, message))

    assert client.calls == []
    assert len(channel.sent) == 1
    content = channel.sent[0]["content"]
    assert content == content.lower()
    assert len(content.split()) >= 5
    assert content.endswith((".", "?", "!"))
    assert "backup" not in content


def test_ai_chat_answers_in_secondary_guilds_too() -> None:
    channel = _Channel()
    message = _human_message(channel, "<@999> you around in here too?", mentions=[_mention()])
    message.guild = SimpleNamespace(id=202, name="Second Server")
    cog, client = _make_cog()
    fake = _FakeGenerator(["yeah, i'm here in this server too."])
    cog.bot.db.corpus_rows = [{"content": "i am here in this server too", "author_name": "Mika"}]
    cog.generator = fake  # type: ignore[assignment]
    cog.bot.is_primary = lambda _guild: False  # type: ignore[attr-defined]

    asyncio.run(AIChat.on_message(cog, message))

    assert client.calls == []
    assert len(fake.calls) == 1
    assert len(channel.sent) == 1
    assert channel.sent[0]["content"] == "yeah, i'm here in this server too."


def test_generator_reply_retries_unusable_batch_before_sending() -> None:
    channel = _Channel()
    message = _human_message(channel, "<@999> what did you mean by that?", mentions=[_mention()])
    cog, client = _make_cog()
    fake = _SequenceGenerator(
        [
            ["at"],
            ["i meant the pizza take was mostly a joke. what did you think i meant?"],
        ]
    )
    cog.generator = fake  # type: ignore[assignment]
    cog.bot.db.corpus_rows = [{"content": "the pizza take was mostly a joke", "author_name": "Mika"}]

    asyncio.run(AIChat.on_message(cog, message))

    assert client.calls == []
    assert len(fake.calls) == 2
    assert len(channel.sent) == 1
    final = channel.sent[0]["content"]
    assert final == "i meant the pizza take was mostly a joke. what did you think i meant?"
    assert channel.sent[0]["reference"] is message
    assert cog._history[CHANNEL_ID][-1] == {"role": "assistant", "content": final}
    assert cog._bot_messages[(CHANNEL_ID, 555)] == final


def test_generator_still_unusable_after_retry_uses_complete_local_fallback() -> None:
    channel = _Channel()
    message = _human_message(channel, "<@999> well?", mentions=[_mention()])
    cog, client = _make_cog()
    fake = _FakeGenerator(["at"])
    cog.generator = fake  # type: ignore[assignment]
    cog.bot.db.corpus_rows = [
        {"content": "the swamp remembers a blue hallway", "author_name": "Mika"}
    ]

    asyncio.run(AIChat.on_message(cog, message))

    assert client.calls == []
    assert len(fake.calls) == 2
    assert len(channel.sent) == 1
    content = channel.sent[0]["content"]
    assert content != "at"
    assert content == content.lower()
    assert len(content.split()) >= 5
    assert content.endswith((".", "?", "!"))
    assert cog._history[CHANNEL_ID][-1] == {"role": "assistant", "content": content}


def test_memory_extraction_runs_when_generator_is_configured() -> None:
    cog, client = _make_cog('[{"kind": "preference", "text": "Mika likes haunted toasters"}]')
    cog.bot.store.cfg["memory_enabled"] = True
    cog.generator = _FakeGenerator(["the toaster is watching us"])  # type: ignore[assignment]
    guild = SimpleNamespace(id=GUILD_ID, name="Test Server")
    member = SimpleNamespace(id=100, display_name="Mika")

    async def run() -> None:
        for _ in range(2):
            await cog._extract_memories(
                guild,
                member,
                cog.cfg,
                "Mika: i collect haunted kitchen appliances and think they have feelings",
                "i respect the haunted toaster agenda.",
            )

    asyncio.run(run())

    assert len(client.calls) == 1
    assert cog.bot.db.memories == [
        (GUILD_ID, 100, "preference", "Mika likes haunted toasters")
    ]


def test_reply_with_cold_cache_fetches_bot_message_and_answers() -> None:
    target = _bot_message()
    channel = _Channel(target=target)
    reference = SimpleNamespace(resolved=None, message_id=BOT_MESSAGE_ID, cached_message=None)
    message = _human_message(channel, "yeah, it's a crime against food", reference=reference)
    cog, client = _make_cog()
    fake = _FakeGenerator(["i would still eat it, mostly out of spite."])
    cog.generator = fake  # type: ignore[assignment]
    cog.bot.db.corpus_rows = [{"content": "spite is a valid seasoning", "author_name": "Mika"}]

    asyncio.run(AIChat.on_message(cog, message))

    assert channel.fetched == [BOT_MESSAGE_ID]
    assert client.calls == []
    assert len(fake.calls) == 1
    assert len(channel.sent) == 1
    sent = channel.sent[0]
    assert sent["content"] == "i would still eat it, mostly out of spite."
    assert sent["reference"] is message
    assert sent["mention_author"] is False
    assert cog._history[CHANNEL_ID][-1] == {
        "role": "assistant",
        "content": "i would still eat it, mostly out of spite.",
    }
    assert cog._bot_messages[(CHANNEL_ID, 555)] == "i would still eat it, mostly out of spite."


def test_reply_with_cached_resolved_message_skips_fetch() -> None:
    target = _bot_message("salty fruit on bread, bold strategy")
    channel = _Channel(target=None, fail_fetch=True)
    reference = SimpleNamespace(resolved=target, message_id=BOT_MESSAGE_ID)
    message = _human_message(channel, "bold is one word for it", reference=reference)
    cog, client = _make_cog()
    fake = _FakeGenerator(["bold is a weather system, not a word."])
    cog.generator = fake  # type: ignore[assignment]
    cog.bot.db.corpus_rows = [{"content": "bold weather system", "author_name": "Mika"}]

    asyncio.run(AIChat.on_message(cog, message))

    assert channel.fetched == []
    assert client.calls == []
    assert len(fake.calls) == 1
    assert len(channel.sent) == 1
    assert channel.sent[0]["content"] == "bold is a weather system, not a word."


def test_reply_with_failed_fetch_still_uses_recent_bot_message_cache() -> None:
    channel = _Channel(target=None, fail_fetch=True)
    reference = SimpleNamespace(resolved=None, message_id=BOT_MESSAGE_ID, cached_message=None)
    message = _human_message(channel, "explain yourself", reference=reference)
    cog, client = _make_cog()
    fake = _FakeGenerator(["the explanation is mostly fog and a little paperwork."])
    cog.generator = fake  # type: ignore[assignment]
    cog.bot.db.corpus_rows = [{"content": "mostly fog and paperwork", "author_name": "Mika"}]

    cog._bot_messages[(CHANNEL_ID, BOT_MESSAGE_ID)] = "pineapple on pizza is a war crime"
    asyncio.run(AIChat.on_message(cog, message))

    assert channel.fetched == []
    assert client.calls == []
    assert len(fake.calls) == 1
    assert len(channel.sent) == 1
    assert channel.sent[0]["content"] == "the explanation is mostly fog and a little paperwork."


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
    fake = _FakeGenerator()
    cog.generator = fake  # type: ignore[assignment]

    asyncio.run(AIChat.on_message(cog, message))

    assert channel.sent == []
    assert client.calls == []
    assert fake.calls == []


def test_direct_replies_ignore_cooldown_and_keep_answering() -> None:
    channel = _Channel()
    first = _human_message(channel, "<@999> what do you think?", mentions=[_mention()])
    cog, client = _make_cog(cooldown_seconds=60)
    fake = _SequenceGenerator(
        [
            ["i think the whole thing is a bit overrated."],
            ["yeah, i am sure. the pacing drags in the middle."],
        ]
    )
    cog.generator = fake  # type: ignore[assignment]
    cog.bot.db.corpus_rows = [{"content": "the pacing drags in the middle", "author_name": "Mika"}]

    asyncio.run(AIChat.on_message(cog, first))
    sent_text = channel.sent[0]["content"]
    target = SimpleNamespace(
        id=555,
        author=SimpleNamespace(id=BOT_ID),
        content=sent_text,
        clean_content=sent_text,
    )
    second = _human_message(
        channel,
        "are you sure?",
        reference=SimpleNamespace(resolved=target, message_id=555),
    )
    asyncio.run(AIChat.on_message(cog, second))

    assert client.calls == []
    assert len(fake.calls) == 2
    assert [entry["content"] for entry in channel.sent] == [
        "i think the whole thing is a bit overrated.",
        "yeah, i am sure. the pacing drags in the middle.",
    ]


class _Ctx:
    def __init__(self, channel: _Channel):
        self.guild = SimpleNamespace(id=GUILD_ID, name="Test Server")
        self.channel = channel
        self.author = SimpleNamespace(id=100, display_name="Mika")
        self.interaction = None
        self.sent: list[dict] = []

    async def send(self, content: str, **kwargs):
        self.sent.append({"content": content, **kwargs})


def test_ask_uses_genai_generator_and_records_history(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("GENAI_GENERATOR_KEEPER_PATH", str(tmp_path))
    channel = _Channel()
    ctx = _Ctx(channel)
    cog, client = _make_cog()
    fake = _FakeGenerator(["the answer is hiding behind a filing cabinet in a dream."])
    cog.generator = fake  # type: ignore[assignment]
    cog.bot.db.corpus_rows = [
        {"content": "the answer is hiding behind a filing cabinet", "author_name": "Mika"},
        {"content": "a dream about a filing cabinet", "author_name": "Mika"},
    ]

    asyncio.run(AIChat.ask.callback(cog, ctx, question="what is the answer?"))

    assert client.calls == []
    assert len(fake.calls) == 1
    assert len(ctx.sent) == 1
    assert ctx.sent[0]["content"] == "the answer is hiding behind a filing cabinet in a dream."
    assert cog._history[CHANNEL_ID][-1] == {
        "role": "assistant",
        "content": "the answer is hiding behind a filing cabinet in a dream.",
    }


def test_child_safety_matcher_blocks_child_and_minor_terms() -> None:
    for text in (
        "the child is in the fog",
        "children are loud today",
        "the kids found a door",
        "a toddler wrote this",
        "an infant in the wiring",
        "the underage prophecy",
        "minors are not allowed here",
        "my son likes pizza",
        "a loli in the archive",
        "the pedophile weather",
    ):
        assert AIChat._is_child_safe(text) is False, text
    for text in ("the swamp sings about pizza", "the season is a rumor", "the fog is loud"):
        assert AIChat._is_child_safe(text) is True, text


def test_child_safety_matcher_blocks_child_related_slang_and_obfuscation() -> None:
    for text in (
        "cp in the archive",
        "send the 'p link",
        "send the ’p link",
        "a 'oli in the fog",
        "the loli archive",
        "lolis in the fog",
        "lolita weather again",
        "lolicon in the static",
        "l0li in the fog",
        "l0l1ta weather",
        "l-o-l-i in the fog",
        "l.o.l.i.t.a weather",
        "l\u200boli in the fog",
        "shota in the static",
        "sh0ta weather",
        "shotacon in the fog",
        "c.p. weather",
        "c p weather",
        "cheese pizza weather",
        "kiddie stuff",
        "childporn in the wire",
    ):
        assert AIChat._is_child_safe(text) is False, text
    for text in (
        "the swamp sings about pizza",
        "cheese is a rumor",
        "the lollipop is loud",
        "the copy is damp",
        "a cat named p",
        "lol the fog is loud",
        "the capital of the swamp",
    ):
        assert AIChat._is_child_safe(text) is True, text


def test_generator_child_slang_output_is_retried_and_never_posted(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setenv("GENAI_GENERATOR_KEEPER_PATH", str(tmp_path))
    monkeypatch.setattr(
        "bot.cogs.ai_chat.generate_message",
        lambda texts, rng: "the swamp remembers a blue hallway",
    )
    channel = _Channel()
    message = _human_message(channel, "<@999> are you there?", mentions=[_mention()])
    cog, client = _make_cog()
    fake = _SequenceGenerator(
        [
            ["cp weather over the swamp"],
            ["a 'oli in the fog"],
        ]
    )
    cog.generator = fake  # type: ignore[assignment]
    cog.bot.db.corpus_rows = [
        {"content": "the swamp remembers a blue hallway", "author_name": "Mika"},
        {"content": "the update feels like a haunted patch note", "author_name": "Mika"},
        {"content": "the static sings about pizza", "author_name": "Mika"},
    ]

    asyncio.run(AIChat.on_message(cog, message))

    assert client.calls == []
    assert len(fake.calls) == 2
    assert len(channel.sent) == 1
    content = channel.sent[0]["content"]
    assert AIChat._is_child_safe(content)
    assert "cp" not in content.lower()
    assert "'oli" not in content.lower()
    assert content == "the swamp remembers a blue hallway."


def test_service_generate_filters_slang_child_lines_from_batch(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setenv("GENAI_GENERATOR_KEEPER_PATH", str(tmp_path))
    cog, _ = _make_cog()
    fake = _FakeGenerator(
        [
            "lolita weather over the swamp",
            "send the 'p link",
            "the server is lagging again but honestly same",
        ]
    )
    cog.generator = fake  # type: ignore[assignment]

    text = asyncio.run(
        cog._service_generate(
            GUILD_ID,
            CHANNEL_ID,
            cog.cfg,
            mode="message",
            texts=["safe sample about pizza", "another safe sample about weather"],
        )
    )

    assert text == "the server is lagging again but honestly same"
    assert AIChat._is_child_safe(text)


def test_generator_child_output_is_retried_then_answered_safely(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("GENAI_GENERATOR_KEEPER_PATH", str(tmp_path))
    channel = _Channel()
    message = _human_message(
        channel, "<@999> what do you think of the update?", mentions=[_mention()]
    )
    cog, client = _make_cog()
    fake = _SequenceGenerator(
        [
            ["the children are dancing in the fog"],
            ["the server is lagging again but honestly same"],
        ]
    )
    cog.generator = fake  # type: ignore[assignment]
    cog.bot.db.corpus_rows = [
        {"content": "the server is lagging again", "author_name": "Mika"}
    ]

    asyncio.run(AIChat.on_message(cog, message))

    assert client.calls == []
    assert len(fake.calls) == 2
    assert len(channel.sent) == 1
    content = channel.sent[0]["content"]
    assert AIChat._is_child_safe(content)
    assert content == "the server is lagging again but honestly same."


def test_generator_only_child_output_falls_back_to_safe_local_line(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("GENAI_GENERATOR_KEEPER_PATH", str(tmp_path))
    monkeypatch.setattr(
        "bot.cogs.ai_chat.generate_message",
        lambda texts, rng: "the swamp remembers a blue hallway",
    )
    channel = _Channel()
    message = _human_message(channel, "<@999> are you there?", mentions=[_mention()])
    cog, client = _make_cog()
    fake = _SequenceGenerator(
        [
            ["the children are dancing in the fog"],
            ["the kids found a door in the archive"],
        ]
    )
    cog.generator = fake  # type: ignore[assignment]
    cog.bot.db.corpus_rows = [
        {"content": "the swamp remembers a blue hallway", "author_name": "Mika"},
        {"content": "the update feels like a haunted patch note", "author_name": "Mika"},
        {"content": "the static sings about pizza", "author_name": "Mika"},
    ]

    asyncio.run(AIChat.on_message(cog, message))

    assert client.calls == []
    assert len(fake.calls) == 2
    assert len(channel.sent) == 1
    content = channel.sent[0]["content"]
    assert AIChat._is_child_safe(content)
    assert content == content.lower()
    assert content.endswith((".", "?", "!"))


def test_ambient_chat_never_posts_child_related_generator_output(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("GENAI_GENERATOR_KEEPER_PATH", str(tmp_path))
    channel = _Channel()
    message = _human_message(channel, "anyone else think the update is mid?")
    cog, client = _make_cog()
    fake = _SequenceGenerator(
        [
            ["the kids are outside the fog"],
            ["a toddler wrote the update notes"],
        ]
    )
    cog.generator = fake  # type: ignore[assignment]
    cog.bot.db.corpus_rows = [
        {"content": "the update feels like a haunted patch note", "author_name": "Mika"}
    ]
    history = [{"role": "user", "content": "Mika: anyone else think the update is mid?"}]

    asyncio.run(
        AIChat._reply(
            cog,
            message,
            message.guild,
            cog.cfg,
            history,
            ambient=True,
            author_line="Mika: anyone else think the update is mid?",
            user_content="anyone else think the update is mid?",
        )
    )

    assert client.calls == []
    assert len(fake.calls) == 2
    assert channel.sent == []


def test_service_generate_filters_child_lines_from_batch(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("GENAI_GENERATOR_KEEPER_PATH", str(tmp_path))
    cog, _ = _make_cog()
    fake = _FakeGenerator(
        [
            "the children are in the walls",
            "the server is lagging again but honestly same",
        ]
    )
    cog.generator = fake  # type: ignore[assignment]

    text = asyncio.run(
        cog._service_generate(
            GUILD_ID,
            CHANNEL_ID,
            cog.cfg,
            mode="message",
            texts=["safe sample about pizza", "another safe sample about weather"],
        )
    )

    assert text == "the server is lagging again but honestly same"


def test_generate_text_rejects_child_related_output(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("GENAI_GENERATOR_KEEPER_PATH", str(tmp_path))
    monkeypatch.setattr(
        "bot.cogs.ai_chat.generate_message",
        lambda texts, rng: "the children are hiding under the update",
    )
    cog, _ = _make_cog()
    cog.generator = _FakeGenerator(["the kids wrote this patch note"])  # type: ignore[assignment]
    cog.bot.db.corpus_rows = [
        {"content": "safe sample about pizza", "author_name": "Mika"}
    ]
    guild = SimpleNamespace(id=GUILD_ID, name="Test Server")

    try:
        asyncio.run(cog._generate_text(guild, _Channel(), cog.cfg))
    except GenerationError:
        pass
    else:
        raise AssertionError("child-related text must never be returned for posting")


def test_local_fallback_never_uses_child_related_topic_or_omen(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("GENAI_GENERATOR_KEEPER_PATH", str(tmp_path))
    monkeypatch.setattr(
        "bot.cogs.ai_chat.generate_message",
        lambda texts, rng: "the children are playing in the static",
    )
    cog, _ = _make_cog()
    cog.bot.db.corpus_rows = [
        {"content": "safe sample about pizza", "author_name": "Mika"},
        {"content": "another safe sample about weather", "author_name": "Mika"},
        {"content": "a third safe sample about lamps", "author_name": "Mika"},
    ]

    assert cog._fallback_topic("children kids toddlers babies in the fog") == "this"
    omen = asyncio.run(
        cog._corpus_omen(GUILD_ID, CHANNEL_ID, cog.cfg)
    )
    assert omen is None
    line = cog._local_fallback([], "what about children and kids and toddlers?")
    assert AIChat._is_child_safe(line)
    assert line == line.lower()
    assert line.endswith((".", "?", "!"))


def test_send_test_withholds_child_related_generator_output(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("GENAI_GENERATOR_KEEPER_PATH", str(tmp_path))
    channel = _Channel()
    cog, _ = _make_cog()

    async def pick(guild, cfg):
        return channel

    cog._pick_test_channel = pick  # type: ignore[method-assign]
    cog.generator = _FakeGenerator(["the children are watching the lamp"])  # type: ignore[assignment]
    cog.bot.db.corpus_rows = [
        {"content": "safe sample about pizza", "author_name": "Mika"}
    ]
    guild = SimpleNamespace(id=GUILD_ID, name="Test Server")

    ok, message = asyncio.run(AIChat.send_test(cog, guild))

    assert ok is False
    assert channel.sent == []
    assert "usable" in message.lower()
