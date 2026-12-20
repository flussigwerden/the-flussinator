"""Tests for Discord replies to THE FLUSSINATOR's own messages."""
from __future__ import annotations

import asyncio
import re
from types import SimpleNamespace

import discord

from bot.cogs.ai_chat import (
    CLARIFY_FALLBACK,
    LOCAL_FALLBACK_AGREEMENT,
    LOCAL_FALLBACK_CONFUSION,
    LOCAL_FALLBACK_DISAGREEMENT,
    LOCAL_FALLBACK_GENERAL,
    LOCAL_FALLBACK_GREETING,
    LOCAL_FALLBACK_LAUGHTER,
    LOCAL_FALLBACK_QUESTION,
    LOCAL_FALLBACK_THANKS,
    AIChat,
)
from core.ai import AIError
from core.config import DEFAULT_MODULES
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


def _bot_message(clean: str = "pineapple on pizza is a war crime"):
    return SimpleNamespace(
        id=BOT_MESSAGE_ID,
        author=SimpleNamespace(id=BOT_ID),
        content=clean,
        clean_content=clean,
    )


class _UnconfiguredClient:
    configured = False
    calls: list[dict] = []

    async def complete(self, *args, **kwargs):
        raise AssertionError("provider should not be called")

    async def aclose(self) -> None:
        pass


class _FailingClient(_Client):
    def __init__(self, error: AIError | None = None):
        super().__init__()
        self.error = error or AIError(
            "The provider returned 402: insufficient credits", status_code=402
        )

    async def complete(self, messages, *, model, temperature=0.85, max_tokens=220):
        self.calls.append({"messages": messages, "model": model})
        raise self.error


def test_provider_outage_still_answers_with_local_fallback() -> None:
    channel = _Channel()
    mention = SimpleNamespace(id=BOT_ID, display_name="THE FLUSSINATOR.")
    message = _human_message(
        channel, "<@999> what do you think of the new update?", mentions=[mention]
    )
    cog, _ = _make_cog()
    failing = _FailingClient()
    cog.client = failing  # type: ignore[assignment]

    asyncio.run(AIChat.on_message(cog, message))

    assert len(channel.sent) == 1
    sent = channel.sent[0]
    assert sent["reference"] is message
    assert sent["mention_author"] is False
    content = sent["content"]
    assert content == content.lower()
    assert len(content.split()) >= 5
    assert cog._history[CHANNEL_ID][-1] == {"role": "assistant", "content": content}
    assert cog._bot_messages[(CHANNEL_ID, 555)] == content


def test_provider_outage_cooldown_skips_extra_api_calls() -> None:
    channel = _Channel()
    mention = SimpleNamespace(id=BOT_ID, display_name="THE FLUSSINATOR.")
    first = _human_message(channel, "<@999> what do you think?", mentions=[mention])
    cog, _ = _make_cog()
    failing = _FailingClient()
    cog.client = failing  # type: ignore[assignment]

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

    assert len(failing.calls) == 1
    assert len(channel.sent) == 2
    for entry in channel.sent:
        assert entry["content"] == entry["content"].lower()
        assert len(entry["content"].split()) >= 5
    assert channel.sent[0]["content"] != channel.sent[1]["content"]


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


class _FailingGenerator(_FakeGenerator):
    async def generate(self, channel_id, **kwargs):
        self.calls.append({"channel_id": channel_id, **kwargs})
        raise GeneratorServiceError("Couldn't reach the generator service.")


def test_generator_service_is_the_default_brain() -> None:
    assert DEFAULT_GENERATOR_URL == "http://127.0.0.1:3000"
    for line in (
        *LOCAL_FALLBACK_GREETING,
        *LOCAL_FALLBACK_QUESTION,
        *LOCAL_FALLBACK_GENERAL,
        *LOCAL_FALLBACK_AGREEMENT,
        *LOCAL_FALLBACK_DISAGREEMENT,
        *LOCAL_FALLBACK_THANKS,
        *LOCAL_FALLBACK_LAUGHTER,
        *LOCAL_FALLBACK_CONFUSION,
    ):
        assert line == line.lower()
        assert "backup" not in line
        assert len(line.split()) >= 5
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
    assert not (set(produced) & set(LOCAL_FALLBACK_QUESTION + LOCAL_FALLBACK_GENERAL))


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

    cfg = cog.bot.store.get_module("ai_chat")
    cfg["max_tokens"] = 500
    assert cog._length_budget(60, cfg, "no") <= 260
    assert cog._length_budget(60, cfg, "explain why the new patch feels wrong") >= 420

    short_prompt = cog._semantic_flavor_prompt([], "no")
    long_prompt = cog._semantic_flavor_prompt([], "explain why the new patch feels wrong")
    assert "keep this one short" in short_prompt
    assert "needs a developed answer" in long_prompt

    short_line = cog._local_fallback([], "no")
    long_line = cog._local_fallback([], "explain why the new patch feels wrong")
    assert short_line == short_line.lower()
    assert long_line == long_line.lower()
    assert len(short_line.split()) < len(long_line.split())
    assert len(re.findall(r"[.!?]+", short_line)) <= 2
    assert len(re.findall(r"[.!?]+", long_line)) >= 3


def test_fallback_turns_are_hidden_from_the_model_history() -> None:
    cog, _ = _make_cog()
    fallback = cog._local_fallback([], "no")
    assert cog._prompt_history([{"role": "assistant", "content": fallback}]) == []
    assert cog._prompt_history(
        [
            {"role": "user", "content": "Mika: no"},
            {"role": "assistant", "content": "the fog disagrees in a very specific way."},
        ]
    ) == [
        {"role": "user", "content": "Mika: no"},
        {"role": "assistant", "content": "the fog disagrees in a very specific way."},
    ]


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
    assert channel.sent[0]["content"] == "the server is lagging again but honestly same"


def test_direct_reply_when_provider_unconfigured_uses_local_fallback(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setenv("GENAI_GENERATOR_KEEPER_PATH", str(tmp_path))
    channel = _Channel()
    mention = SimpleNamespace(id=BOT_ID, display_name="THE FLUSSINATOR.")
    message = _human_message(channel, "<@999> what do you think?", mentions=[mention])
    cog, client = _make_cog()
    cog.client = _UnconfiguredClient()  # type: ignore[assignment]
    fake = _FakeGenerator(["the server is lagging again but honestly same"])
    cog.generator = fake  # type: ignore[assignment]
    cog.bot.db.corpus_rows = [
        {"content": "the server is lagging again", "author_name": "Mika"},
        {"content": "honestly same every night", "author_name": "Mika"},
    ]

    asyncio.run(AIChat.on_message(cog, message))

    assert client.calls == []
    assert fake.calls == []
    assert len(channel.sent) == 1
    content = channel.sent[0]["content"]
    assert content not in (LOCAL_FALLBACK_QUESTION + LOCAL_FALLBACK_GENERAL)
    assert content == content.lower()
    assert content.endswith((".", "?", "!"))
    assert len(content.split()) >= 10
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
    assert channel.sent[0]["content"] == "the server is lagging again but honestly same"
    assert channel.sent[0]["reference"] is message


def test_both_brains_failing_still_sends_local_fallback(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("GENAI_GENERATOR_KEEPER_PATH", str(tmp_path))
    channel = _Channel()
    mention = SimpleNamespace(id=BOT_ID, display_name="THE FLUSSINATOR.")
    message = _human_message(channel, "<@999> are you there?", mentions=[mention])
    cog, _ = _make_cog()
    failing_client = _FailingClient()
    cog.client = failing_client  # type: ignore[assignment]
    cog.generator = _FailingGenerator()  # type: ignore[assignment]
    cog.bot.db.corpus_rows = [{"content": "hello world", "author_name": "Mika"}]

    asyncio.run(AIChat.on_message(cog, message))

    assert len(failing_client.calls) == 1
    assert len(channel.sent) == 1
    content = channel.sent[0]["content"]
    assert content == content.lower()
    assert len(content.split()) >= 5
    assert "backup" not in content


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


def test_ai_chat_answers_in_secondary_guilds_too() -> None:
    channel = _Channel()
    mention = SimpleNamespace(id=BOT_ID, display_name="THE FLUSSINATOR.")
    message = _human_message(channel, "<@999> you around in here too?", mentions=[mention])
    message.guild = SimpleNamespace(id=202, name="Second Server")
    cog, client = _make_cog("yeah, i'm here in this server too.")
    cog.bot.is_primary = lambda _guild: False  # type: ignore[attr-defined]

    asyncio.run(AIChat.on_message(cog, message))

    assert len(client.calls) == 1
    assert len(channel.sent) == 1
    assert channel.sent[0]["content"] == "yeah, i'm here in this server too."


def test_semantic_reply_answers_question_with_genai_flavor(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("GENAI_GENERATOR_KEEPER_PATH", str(tmp_path))
    channel = _Channel()
    mention = SimpleNamespace(id=BOT_ID, display_name="THE FLUSSINATOR.")
    message = _human_message(
        channel, "<@999> what do you think of the new update?", mentions=[mention]
    )
    cog, _ = _make_cog()
    semantic = _Client("The update is Decent, though the new map feels like a weird tangent.")
    cog.client = semantic  # type: ignore[assignment]
    fake = _FakeGenerator(
        [
            "the server is lagging again but honestly same",
            "a random tangent about pineapple pizza",
        ]
    )
    cog.generator = fake  # type: ignore[assignment]
    cog.bot.db.corpus_rows = [
        {"content": "the server is lagging again", "author_name": "Mika"},
        {"content": "a random tangent about pineapple pizza", "author_name": "Mika"},
    ]

    asyncio.run(AIChat.on_message(cog, message))

    assert len(semantic.calls) == 1
    system = semantic.calls[0]["messages"][0]["content"]
    assert "## Genai comprehension layer" in system
    assert "the server is lagging again but honestly same" in system
    assert "prophecy that only accidentally fits" in system
    assert "never name the topic plainly" in system
    assert "answer it obliquely" in system
    assert len(fake.calls) == 1
    assert fake.calls[0]["count"] == 5
    assert (tmp_path / f"{CHANNEL_ID}.txt").read_text(encoding="utf-8").splitlines() == [
        "the server is lagging again",
        "a random tangent about pineapple pizza",
    ]
    assert len(channel.sent) == 1
    content = channel.sent[0]["content"]
    assert content == "the update is decent, though the new map feels like a weird tangent."
    assert content == content.lower()


def test_semantic_reply_retries_stray_token_before_sending(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("GENAI_GENERATOR_KEEPER_PATH", str(tmp_path))
    channel = _Channel()
    mention = SimpleNamespace(id=BOT_ID, display_name="THE FLUSSINATOR.")
    message = _human_message(channel, "<@999> well?", mentions=[mention])
    cog, _ = _make_cog()
    semantic = _Client(["at", "honestly, the update is fine, just a weird patch."])
    cog.client = semantic  # type: ignore[assignment]
    cog.generator = _FakeGenerator(["the server is lagging again but honestly same"])  # type: ignore[assignment]
    cog.bot.db.corpus_rows = [{"content": "hello world", "author_name": "Mika"}]

    asyncio.run(AIChat.on_message(cog, message))

    assert len(semantic.calls) == 2
    assert "never reply with one word" in semantic.calls[1]["messages"][-1]["content"]
    assert len(channel.sent) == 1
    assert channel.sent[0]["content"] == "honestly, the update is fine, just a weird patch."


def test_semantic_reply_learns_voice_from_real_channel_chat(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("GENAI_GENERATOR_KEEPER_PATH", str(tmp_path))
    channel = _Channel()
    mention = SimpleNamespace(id=BOT_ID, display_name="THE FLUSSINATOR.")
    message = _human_message(
        channel, "<@999> what do you think about robots?", mentions=[mention]
    )
    cog, _ = _make_cog()
    semantic = _Client("robots are just haunted appliances with a confidence problem.")
    cog.client = semantic  # type: ignore[assignment]
    cog.generator = _FakeGenerator(["the server is lagging again but honestly same"])  # type: ignore[assignment]
    cog.bot.db.corpus_rows = [
        {"content": "robots are just haunted appliances with confidence", "author_name": "Mika"},
        {"content": "my haunted appliance keeps judging me", "author_name": "Mika"},
        {"content": "a haunted appliance stole my last sandwich", "author_name": "Mika"},
        {"content": "shut up faggot", "author_name": "Mika"},
        {"content": "the toaster has been plotting against me all week", "author_name": "Mika"},
    ]

    asyncio.run(AIChat.on_message(cog, message))

    assert len(semantic.calls) == 1
    system = semantic.calls[0]["messages"][0]["content"]
    assert "## Channel voice (learned from real members chatting)" in system
    assert "robots are just haunted appliances with confidence" in system
    assert "the toaster has been plotting against me all week" in system
    assert "shut up faggot" not in system
    assert "haunted appliance" in system
    assert system.find("## Channel voice") < system.find("## Ground rules")
    assert len(channel.sent) == 1
    assert channel.sent[0]["content"] == "robots are just haunted appliances with a confidence problem."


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


def test_semantic_failure_uses_coherent_local_fallback_for_direct_replies(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("GENAI_GENERATOR_KEEPER_PATH", str(tmp_path))
    channel = _Channel()
    mention = SimpleNamespace(id=BOT_ID, display_name="THE FLUSSINATOR.")
    message = _human_message(channel, "<@999> what do you think?", mentions=[mention])
    cog, _ = _make_cog()
    failing = _FailingClient()
    cog.client = failing  # type: ignore[assignment]
    fake = _FakeGenerator(["the server is lagging again but honestly same"])
    cog.generator = fake  # type: ignore[assignment]
    cog.bot.db.corpus_rows = [{"content": "hello world", "author_name": "Mika"}]

    asyncio.run(AIChat.on_message(cog, message))

    assert len(failing.calls) == 1
    assert len(channel.sent) == 1
    content = channel.sent[0]["content"]
    assert content not in (LOCAL_FALLBACK_QUESTION + LOCAL_FALLBACK_GENERAL)
    assert content != "the server is lagging again but honestly same"
    assert content == content.lower()
    assert content.endswith((".", "?", "!"))
    assert len(content.split()) >= 10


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


def test_one_word_dead_end_is_retried_and_not_sent() -> None:
    channel = _Channel()
    mention = SimpleNamespace(id=BOT_ID, display_name="THE FLUSSINATOR.")
    message = _human_message(channel, "<@999> what did you mean by that?", mentions=[mention])
    cog, client = _make_cog(
        ["at", "i meant the pizza take was mostly a joke. what did you think i meant?"]
    )

    asyncio.run(AIChat.on_message(cog, message))

    assert len(client.calls) == 2
    assert len(channel.sent) == 1
    final = channel.sent[0]["content"]
    assert final == "i meant the pizza take was mostly a joke. what did you think i meant?"
    assert channel.sent[0]["reference"] is message
    assert "too short" in client.calls[1]["messages"][-1]["content"]
    assert cog._history[CHANNEL_ID][-1] == {"role": "assistant", "content": final}
    assert cog._bot_messages[(CHANNEL_ID, 555)] == final


def test_still_one_word_after_retry_gets_clarifying_question() -> None:
    channel = _Channel()
    mention = SimpleNamespace(id=BOT_ID, display_name="THE FLUSSINATOR.")
    message = _human_message(channel, "<@999> well?", mentions=[mention])
    cog, client = _make_cog(["i", "at"])

    asyncio.run(AIChat.on_message(cog, message))

    assert len(client.calls) == 2
    assert len(channel.sent) == 1
    assert channel.sent[0]["content"] == CLARIFY_FALLBACK
    assert cog._history[CHANNEL_ID][-1] == {"role": "assistant", "content": CLARIFY_FALLBACK}
    assert cog._bot_messages[(CHANNEL_ID, 555)] == CLARIFY_FALLBACK


def test_direct_replies_ignore_cooldown_and_keep_answering() -> None:
    channel = _Channel()
    mention = SimpleNamespace(id=BOT_ID, display_name="THE FLUSSINATOR.")
    first = _human_message(channel, "<@999> what do you think?", mentions=[mention])
    cog, client = _make_cog(
        [
            "i think the whole thing is a bit overrated.",
            "yeah, i am sure. the pacing drags in the middle.",
        ],
        cooldown_seconds=60,
    )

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

    assert len(client.calls) == 2
    assert [entry["content"] for entry in channel.sent] == [
        "i think the whole thing is a bit overrated.",
        "yeah, i am sure. the pacing drags in the middle.",
    ]
    assert "Your earlier message" in client.calls[1]["messages"][0]["content"]
