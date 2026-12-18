"""AI Chat: THE FLUSSINATOR as a chat regular with pacing, tone and memory.

The heavy lifting (prompt, tone detection, provider call) lives in ``core.ai``.
Adaptive participation and style learning live in ``core.behavior``. This cog
owns the Discord side: when to speak, when to stay quiet, short-term context
(RAM only), durable notes, channel locks, and member privacy controls.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from collections import defaultdict
from typing import Any

import discord
from discord import app_commands
from discord.ext import commands

from bot.helpers import is_primary, record_activity, resolve_channel, safe_send
from core.ai import (
    AIError,
    AIClient,
    EXTRACTION_PROMPT,
    build_system_prompt,
    detect_tone,
    parse_memories,
    provider_config,
)
from core.behavior import BehaviorTracker, ChatDecision, Observation, reply_token_budget

log = logging.getLogger("flussinator.ai_chat")

MAX_REPLY = 1900
HISTORY_PREFIX_RE = re.compile(
    r"^\s*(?:the\s+flussinator|flussinator|assistant|ai)\s*[.:]\s*", re.IGNORECASE
)
SKIP_RE = re.compile(r"^[\[(]?skip[\])]?\.?$", re.IGNORECASE)
FLUSH_INTERVAL = 30.0
BEHAVIOR_RETENTION_DAYS = 30


class AIChat(commands.Cog):
    """Conversational AI with adaptive pacing, a fixed persona and member-controlled memory."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.client = AIClient()
        # Short-term context stays in RAM on purpose: it is not a transcript.
        self._history: dict[int, list[dict[str, str]]] = {}
        # Recent messages the bot sent (channel_id, message_id) -> text, so
        # Discord replies to them still resolve when the message cache is cold.
        self._bot_messages: dict[tuple[int, int], str] = {}
        self._cooldowns: dict[tuple[int, int], float] = {}
        self._extract_counter: dict[tuple[int, int], int] = defaultdict(int)
        self._warned_channels: set[int] = set()
        self._last_purge: dict[int, float] = {}
        self.tracker = BehaviorTracker()
        self._obs_buffer: dict[tuple[int, int, str, int], list[int]] = {}
        self._loaded_guilds: set[int] = set()
        self._behavior_purged: set[int] = set()
        self._flush_task: asyncio.Task[None] | None = None

    async def cog_load(self) -> None:
        if self._flush_task is None or self._flush_task.done():
            self._flush_task = asyncio.create_task(self._flush_loop(), name="flussinator-ai-flush")

    async def cog_unload(self) -> None:
        if self._flush_task is not None:
            self._flush_task.cancel()
            try:
                await self._flush_task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
            self._flush_task = None
        try:
            await self.flush_observations()
        except Exception:  # noqa: BLE001
            log.debug("Could not flush AI observations during unload", exc_info=True)
        await self.client.aclose()

    @property
    def cfg(self) -> dict[str, Any]:
        return self.bot.store.get_module("ai_chat")  # type: ignore[attr-defined]

    def _prefix(self) -> str:
        try:
            return str(self.bot.store.get_module("utility").get("prefix", "!"))  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            return "!"

    # ------------------------------------------------------------ config/scope
    @staticmethod
    def _resolve_configured_channel(guild: discord.Guild, value: Any) -> Any | None:
        text = str(value).strip()
        if not text:
            return None
        if text.isdigit():
            return resolve_channel(guild, text)
        lowered = text.casefold()
        for channel in guild.text_channels:
            if channel.name.casefold() == lowered:
                return channel
        return None

    def _allowed_channel_ids(self, guild: discord.Guild, cfg: dict[str, Any]) -> set[int] | None:
        values = [str(value).strip() for value in (cfg.get("channels") or []) if str(value).strip()]
        if not values:
            return None
        allowed: set[int] = set()
        for value in values:
            if value.isdigit():
                allowed.add(int(value))
            else:
                channel = self._resolve_configured_channel(guild, value)
                if channel is not None:
                    allowed.add(int(channel.id))
        return allowed

    def _channel_allowed(self, channel: Any, guild: discord.Guild, cfg: dict[str, Any]) -> bool:
        allowed = self._allowed_channel_ids(guild, cfg)
        if allowed is None:
            return True
        channel_id = int(getattr(channel, "id", 0) or 0)
        if channel_id in allowed:
            return True
        parent_id = getattr(channel, "parent_id", None)
        return parent_id is not None and int(parent_id) in allowed

    async def _is_locked(self, guild_id: int, channel: Any) -> bool:
        channel_id = int(getattr(channel, "id", 0) or 0)
        if channel_id and await self.bot.db.is_ai_channel_locked(guild_id, channel_id):  # type: ignore[attr-defined]
            return True
        parent_id = getattr(channel, "parent_id", None)
        if parent_id and await self.bot.db.is_ai_channel_locked(guild_id, int(parent_id)):  # type: ignore[attr-defined]
            return True
        return False

    # ------------------------------------------------------------- triggers
    def _mentions_bot(self, message: discord.Message) -> bool:
        if self.bot.user is None:
            return False
        bot_id = int(self.bot.user.id)
        for member in getattr(message, "mentions", None) or ():
            if int(getattr(member, "id", 0) or 0) == bot_id:
                return True
        reference = getattr(message, "reference", None)
        resolved = getattr(reference, "resolved", None) if reference is not None else None
        author = getattr(resolved, "author", None) if resolved is not None else None
        return author is not None and int(getattr(author, "id", 0) or 0) == bot_id

    @staticmethod
    def _quoted_text(target: Any) -> str:
        text = getattr(target, "clean_content", None)
        if not isinstance(text, str) or not text:
            text = getattr(target, "content", "") or ""
        cleaned = re.sub(r"\s+", " ", str(text)).strip()
        if len(cleaned) > 500:
            cleaned = cleaned[:497].rstrip() + "..."
        return cleaned

    def _remember_bot_message(self, channel_id: int, sent: Any) -> None:
        message_id = getattr(sent, "id", None)
        if message_id is None:
            return
        cache = getattr(self, "_bot_messages", None)
        if cache is None:
            cache = {}
            self._bot_messages = cache
        if len(cache) >= 250:
            cache.pop(next(iter(cache)), None)
        content = getattr(sent, "content", None)
        cache[(int(channel_id), int(message_id))] = content if isinstance(content, str) else ""

    async def _reply_to_bot(self, message: discord.Message) -> tuple[bool, str]:
        """Return (is_reply_to_bot, quoted_text) for a Discord reply message."""
        reference = getattr(message, "reference", None)
        if reference is None or self.bot.user is None:
            return False, ""
        bot_id = int(self.bot.user.id)

        resolved = getattr(reference, "resolved", None)
        if resolved is not None:
            author = getattr(resolved, "author", None)
            if author is not None and int(getattr(author, "id", 0) or 0) == bot_id:
                return True, self._quoted_text(resolved)
            # Resolved to someone else's message, or a deleted-message placeholder.
            return False, ""

        channel = getattr(message, "channel", None)
        channel_id = int(getattr(channel, "id", 0) or 0)
        message_id = getattr(reference, "message_id", None)
        if message_id is None:
            return False, ""
        message_id = int(message_id)

        cache = getattr(self, "_bot_messages", None) or {}
        key = (channel_id, message_id)
        if key in cache:
            return True, cache[key]

        # The reference may still know its cached message even when .resolved is None.
        cached = getattr(reference, "cached_message", None)
        author = getattr(cached, "author", None) if cached is not None else None
        if author is not None and int(getattr(author, "id", 0) or 0) == bot_id:
            return True, self._quoted_text(cached)

        # Message cache was cold (restart, old message, or disabled cache): ask Discord.
        fetch = getattr(channel, "fetch_message", None)
        if fetch is None:
            return False, ""
        try:
            target = await fetch(message_id)
        except Exception:  # noqa: BLE001 - deleted message or missing history permission
            return False, ""
        author = getattr(target, "author", None)
        if author is not None and int(getattr(author, "id", 0) or 0) == bot_id:
            return True, self._quoted_text(target)
        return False, ""

    def _message_content(
        self, message: discord.Message, *, direct: bool, is_reply: bool = False
    ) -> str:
        raw = (message.content or "").strip()
        if not direct:
            return raw
        cleaned = self._strip_mention(message)
        cleaned = re.sub(r"<@!?(\d+)>", r"@\1", cleaned).strip()
        if cleaned:
            return cleaned
        if is_reply:
            return "(replied to your message without saying anything)"
        return "(mentioned you without saying anything)"

    def _cooldown_remaining(self, guild_id: int, user_id: int, seconds: int) -> float:
        if seconds <= 0:
            return 0.0
        last = self._cooldowns.get((guild_id, user_id), 0.0)
        return max(0.0, seconds - (time.monotonic() - last))

    def _cooldown_ok(self, message: discord.Message, cfg: dict[str, Any]) -> bool:
        seconds = max(0, int(cfg.get("cooldown_seconds") or 0))
        key = (message.guild.id, message.author.id)  # type: ignore[union-attr]
        if self._cooldown_remaining(key[0], key[1], seconds) > 0:
            return False
        self._cooldowns[key] = time.monotonic()
        return True

    # -------------------------------------------------------------- replies
    @staticmethod
    def _clean(text: str) -> str:
        cleaned = (text or "").strip()
        cleaned = HISTORY_PREFIX_RE.sub("", cleaned)
        cleaned = cleaned.strip().strip('"').strip("“”")
        cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
        return cleaned[:MAX_REPLY]

    @staticmethod
    def _is_skip(text: str) -> bool:
        return bool(SKIP_RE.fullmatch((text or "").strip()))

    def _strip_mention(self, message: discord.Message) -> str:
        content = message.content or ""
        bot_id = self.bot.user.id if self.bot.user is not None else None
        for member in message.mentions:
            if member.id == bot_id:
                content = re.sub(rf"<@!?{member.id}>", "", content)
            else:
                for token in (f"<@{member.id}>", f"<@!{member.id}>"):
                    content = content.replace(token, f"@{member.display_name}")
        return content.strip()

    @staticmethod
    def _trim_history(history: list[dict[str, str]], cfg: dict[str, Any]) -> list[dict[str, str]]:
        limit = max(2, int(cfg.get("history_turns") or 12)) * 2
        if len(history) > limit:
            del history[: len(history) - limit]
        return history

    def _history_for(self, channel_id: int, cfg: dict[str, Any]) -> list[dict[str, str]]:
        history = self._history.setdefault(int(channel_id), [])
        return self._trim_history(history, cfg)

    async def _memories_for(
        self, guild: discord.Guild, user_id: int, cfg: dict[str, Any]
    ) -> list[dict[str, str]]:
        if not cfg.get("memory_enabled"):
            return []
        if await self.bot.db.is_ai_opted_out(guild.id, user_id):  # type: ignore[attr-defined]
            return []
        rows = await self.bot.db.list_ai_memory(guild.id, user_id, limit=12)  # type: ignore[attr-defined]
        return [{"kind": row["kind"], "text": row["content"]} for row in rows]

    async def _note_failure(self, message: discord.Message, error: AIError) -> None:
        channel_id = message.channel.id
        if channel_id in self._warned_channels:
            return
        self._warned_channels.add(channel_id)
        provider = provider_config()
        if not provider.configured:
            text = (
                "ai chat isn't wired up yet. add AI_API_KEY to .env (or point "
                "AI_API_BASE at a local model) and restart me."
            )
        else:
            text = f"my brain's offline right now: {error}"
        await safe_send(
            message.channel,
            content=text[:MAX_REPLY],
            reference=message,
            mention_author=False,
            allowed_mentions=discord.AllowedMentions.none(),
        )

    # ------------------------------------------------------------- behavior
    def _style_payload(
        self,
        guild_id: int,
        channel_id: int,
        cfg: dict[str, Any],
        *,
        ambient: bool,
        decision: ChatDecision | None = None,
    ) -> dict[str, Any]:
        if decision is None:
            decision = self.tracker.inspect(
                guild_id,
                channel_id,
                share_percent=int(cfg.get("ambient_share_percent") or 8),
            )
        return {
            "target_chars": decision.target_chars,
            "emoji_rate": decision.emoji_rate,
            "recent_messages": decision.recent_messages,
            "active_humans": decision.active_humans,
            "ambient": ambient,
            "busy": decision.recent_messages >= 12,
        }

    async def _maybe_load_stats(self, guild: discord.Guild) -> None:
        if guild.id in self._loaded_guilds:
            return
        self._loaded_guilds.add(guild.id)
        try:
            hours, channels = await self.bot.db.load_ai_behavior(guild.id, days=BEHAVIOR_RETENTION_DAYS)  # type: ignore[attr-defined]
            self.tracker.merge_aggregates(guild.id, hours, channels)
            if guild.id not in self._behavior_purged:
                self._behavior_purged.add(guild.id)
                await self.bot.db.purge_ai_behavior(guild.id, days=BEHAVIOR_RETENTION_DAYS)  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            log.warning("Could not load AI behavior stats for guild %s", guild.id, exc_info=True)

    def _buffer_observation(
        self, guild_id: int, channel_id: int, observation: Observation
    ) -> None:
        key = (int(guild_id), int(channel_id), observation.day, int(observation.hour))
        bucket = self._obs_buffer.setdefault(key, [0, 0, 0])
        bucket[0] += 1
        bucket[1] += observation.chars
        bucket[2] += observation.emojis

    async def _flush_loop(self) -> None:
        try:
            while True:
                await asyncio.sleep(FLUSH_INTERVAL)
                await self.flush_observations()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("AI behavior flush loop stopped unexpectedly")

    async def flush_observations(self) -> None:
        if not self._obs_buffer:
            return
        pending = self._obs_buffer
        self._obs_buffer = {}
        rows = [
            (guild_id, channel_id, day, hour, values[0], values[1], values[2])
            for (guild_id, channel_id, day, hour), values in pending.items()
        ]
        try:
            await self.bot.db.record_ai_observations(rows)  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            log.warning("Could not persist AI behavior samples", exc_info=True)
            for key, values in pending.items():
                bucket = self._obs_buffer.setdefault(key, [0, 0, 0])
                bucket[0] += values[0]
                bucket[1] += values[1]
                bucket[2] += values[2]

    def _purge_if_due(self, guild: discord.Guild, cfg: dict[str, Any]) -> None:
        if not cfg.get("memory_enabled"):
            return
        last = self._last_purge.get(guild.id, 0.0)
        if time.monotonic() - last < 86400:
            return
        self._last_purge[guild.id] = time.monotonic()
        asyncio.create_task(
            self.bot.db.purge_ai_memory(  # type: ignore[attr-defined]
                guild.id, int(cfg.get("memory_retention_days") or 90)
            )
        )

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        guild = message.guild
        if guild is None or message.author.bot:
            return
        if not is_primary(self.bot, guild):
            return
        cfg = self.cfg
        if not cfg.get("enabled"):
            return
        if message.type not in (discord.MessageType.default, discord.MessageType.reply):
            return
        prefix = self._prefix()
        if prefix and (message.content or "").startswith(prefix):
            return
        if await self._is_locked(guild.id, message.channel):
            return
        if not self._channel_allowed(message.channel, guild, cfg):
            return

        raw = (message.content or "").strip()
        mentioned = self._mentions_bot(message)
        is_reply, reply_text = await self._reply_to_bot(message)
        direct = mentioned or is_reply
        if not raw and not direct:
            return

        await self._maybe_load_stats(guild)
        # Replace member mentions with readable names for learning and prompts.
        cleaned_text = self._strip_mention(message) if direct else raw
        if direct:
            cleaned_text = re.sub(r"<@!?(\d+)>", r"@\1", cleaned_text).strip()
        if cleaned_text:
            observation = self.tracker.observe_human(
                guild.id, message.channel.id, message.author.id, cleaned_text
            )
            self._buffer_observation(guild.id, message.channel.id, observation)
        self._purge_if_due(guild, cfg)

        content = self._message_content(message, direct=direct, is_reply=is_reply)
        author_line = f"{message.author.display_name}: {content}"
        history = self._history_for(message.channel.id, cfg)
        history.append({"role": "user", "content": author_line})
        self._trim_history(history, cfg)

        if direct:
            if not self._cooldown_ok(message, cfg):
                return
            await self._reply(
                message,
                guild,
                cfg,
                history,
                ambient=False,
                reply_to=reply_text if is_reply else None,
                author_line=author_line,
                user_content=content,
            )
            return

        if cfg.get("respond_mode") != "channel":
            return
        # Ambient chatting needs a working brain. Don't announce missing keys.
        if not self.client.configured:
            return
        decision = self.tracker.decide_ambient(
            guild.id,
            message.channel.id,
            share_percent=int(cfg.get("ambient_share_percent") or 8),
        )
        if not decision.speak:
            return
        await self._reply(
            message,
            guild,
            cfg,
            history,
            ambient=True,
            decision=decision,
            author_line=author_line,
            user_content=content,
        )

    async def _reply(
        self,
        message: discord.Message,
        guild: discord.Guild,
        cfg: dict[str, Any],
        history: list[dict[str, str]],
        *,
        ambient: bool,
        decision: ChatDecision | None = None,
        reply_to: str | None = None,
        author_line: str | None = None,
        user_content: str | None = None,
    ) -> None:
        if user_content is None:
            user_content = self._message_content(message, direct=not ambient)
        content = user_content
        if author_line is None:
            author_line = history[-1]["content"] if history else f"{message.author.display_name}: {content}"

        style = self._style_payload(
            guild.id, message.channel.id, cfg, ambient=ambient, decision=decision
        )
        messages = [
            {
                "role": "system",
                "content": build_system_prompt(
                    cfg,
                    guild_name=guild.name,
                    author_name=message.author.display_name,
                    memories=await self._memories_for(guild, message.author.id, cfg),
                    tone=detect_tone(content),
                    style=style,
                    reply_to=reply_to,
                ),
            },
            *history,
        ]
        model = str(cfg.get("model") or "gpt-4o-mini")
        temperature = float(cfg.get("temperature") or 0.85)
        max_tokens = reply_token_budget(style["target_chars"], int(cfg.get("max_tokens") or 220))

        try:
            if cfg.get("typing_indicator", True):
                async with message.channel.typing():
                    raw_reply = await self.client.complete(
                        messages, model=model, temperature=temperature, max_tokens=max_tokens
                    )
            else:
                raw_reply = await self.client.complete(
                    messages, model=model, temperature=temperature, max_tokens=max_tokens
                )
        except AIError as exc:
            log.warning("AI reply failed in %s: %s", message.channel.id, exc)
            if not ambient:
                await self._note_failure(message, exc)
            return

        reply = self._clean(raw_reply)
        if ambient and (not reply or self._is_skip(reply)):
            # Count the skipped attempt so the bot doesn't hover over the same chat.
            self.tracker.note_bot_message(guild.id, message.channel.id, ambient=True)
            return
        if not reply:
            return

        history.append({"role": "assistant", "content": reply})
        self._trim_history(history, cfg)
        sent = await safe_send(
            message.channel,
            content=reply,
            reference=message,
            mention_author=False,
            allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=True),
        )
        if sent is None:
            return
        self._remember_bot_message(message.channel.id, sent)

        self.tracker.note_bot_message(guild.id, message.channel.id, ambient=ambient)
        channel_name = getattr(message.channel, "name", "chat")
        if ambient:
            description = (
                f"THE FLUSSINATOR jumped into the conversation in #{channel_name} "
                f"after {message.author.display_name} spoke."
            )
        else:
            description = f"THE FLUSSINATOR answered {message.author.display_name} in #{channel_name}."
        record_activity(self.bot, "ai_chat", "AI replied", description)
        asyncio.create_task(
            self._extract_memories(guild, message.author, cfg, author_line, reply)
        )

    # -------------------------------------------------------------- memory
    async def _extract_memories(
        self,
        guild: discord.Guild,
        member: discord.Member,
        cfg: dict[str, Any],
        author_line: str,
        reply: str,
    ) -> None:
        if not cfg.get("memory_enabled"):
            return
        if len(author_line) < 40:
            return
        if await self.bot.db.is_ai_opted_out(guild.id, member.id):  # type: ignore[attr-defined]
            return

        key = (guild.id, member.id)
        self._extract_counter[key] += 1
        if self._extract_counter[key] % 2:
            return

        prompt = [
            {"role": "system", "content": EXTRACTION_PROMPT},
            {
                "role": "user",
                "content": (
                    f"Member: {member.display_name}\n"
                    f"Conversation:\n{author_line}\nTHE FLUSSINATOR: {reply}"
                ),
            },
        ]
        try:
            raw = await self.client.complete(
                prompt,
                model=str(cfg.get("model") or "gpt-4o-mini"),
                temperature=0.2,
                max_tokens=300,
            )
        except AIError:
            return

        for note in parse_memories(raw, limit=3):
            await self.bot.db.add_ai_memory(  # type: ignore[attr-defined]
                guild.id, member.id, note["kind"], note["text"]
            )

    # ------------------------------------------------------------- commands
    async def _respond(self, ctx: commands.Context, text: str) -> None:
        content = text[:MAX_REPLY]
        if ctx.interaction is not None:
            if ctx.interaction.response.is_done():
                await ctx.interaction.followup.send(content, ephemeral=True)
            else:
                await ctx.interaction.response.send_message(content, ephemeral=True)
            return
        try:
            await ctx.reply(
                content, mention_author=False, allowed_mentions=discord.AllowedMentions.none()
            )
        except (discord.Forbidden, discord.HTTPException):
            await ctx.send(content, allowed_mentions=discord.AllowedMentions.none())

    @commands.hybrid_group(
        name="memory",
        invoke_without_command=True,
        description="Review or clear what THE FLUSSINATOR remembers about you.",
    )
    async def memory(self, ctx: commands.Context) -> None:
        await self._memory_view(ctx)

    @memory.command(name="view", description="Show the notes THE FLUSSINATOR keeps about you.")
    async def memory_view(self, ctx: commands.Context) -> None:
        await self._memory_view(ctx)

    async def _memory_view(self, ctx: commands.Context) -> None:
        if ctx.guild is None:
            await self._respond(ctx, "this only works inside the server.")
            return
        rows = await self.bot.db.list_ai_memory(ctx.guild.id, ctx.author.id)  # type: ignore[attr-defined]
        if not rows:
            await self._respond(
                ctx, "i've got nothing on you. either you're new or impressively forgettable."
            )
            return
        lines = "\n".join(f"• [{row['kind']}] {row['content']}" for row in rows[:15])
        await self._respond(
            ctx,
            f"here's what i've got:\n{lines}\n\nuse /memory forget if you want it gone.",
        )

    @memory.command(name="forget", description="Delete every note THE FLUSSINATOR has about you.")
    async def memory_forget(self, ctx: commands.Context) -> None:
        if ctx.guild is None:
            await self._respond(ctx, "this only works inside the server.")
            return
        count = await self.bot.db.clear_ai_memory(ctx.guild.id, ctx.author.id)  # type: ignore[attr-defined]
        await self._respond(
            ctx, f"deleted {count} note{'s' if count != 1 else ''}. i'll pretend we just met."
        )

    @memory.command(name="optout", description="Stop THE FLUSSINATOR from storing new notes about you.")
    async def memory_optout(self, ctx: commands.Context) -> None:
        if ctx.guild is None:
            await self._respond(ctx, "this only works inside the server.")
            return
        await self.bot.db.set_ai_optout(ctx.guild.id, ctx.author.id, True)  # type: ignore[attr-defined]
        await self.bot.db.clear_ai_memory(ctx.guild.id, ctx.author.id)  # type: ignore[attr-defined]
        await self._respond(
            ctx, "opted out. no new notes about you, and the old ones are gone."
        )

    @memory.command(name="optin", description="Allow THE FLUSSINATOR to store notes about you again.")
    async def memory_optin(self, ctx: commands.Context) -> None:
        if ctx.guild is None:
            await self._respond(ctx, "this only works inside the server.")
            return
        await self.bot.db.set_ai_optout(ctx.guild.id, ctx.author.id, False)  # type: ignore[attr-defined]
        await self._respond(ctx, "opted back in. i'll remember the useful stuff, not the weird stuff.")

    @commands.hybrid_group(
        name="ai",
        invoke_without_command=True,
        description="Control where THE FLUSSINATOR is allowed to talk.",
    )
    @commands.guild_only()
    async def ai(self, ctx: commands.Context) -> None:
        await self._ai_status(ctx)

    @ai.command(name="lock", description="Stop THE FLUSSINATOR from speaking in a channel.")
    @commands.has_permissions(manage_channels=True)
    @app_commands.describe(channel="Channel to lock (defaults to this channel)")
    async def ai_lock(
        self, ctx: commands.Context, channel: discord.TextChannel | None = None
    ) -> None:
        if ctx.guild is None:
            await self._respond(ctx, "this only works inside the server.")
            return
        target = channel or ctx.channel
        if not isinstance(target, discord.TextChannel):
            await self._respond(ctx, "pick a normal text channel to lock.")
            return
        added = await self.bot.db.lock_ai_channel(ctx.guild.id, target.id, ctx.author.id)  # type: ignore[attr-defined]
        if added:
            msg = f"locked. i won't speak in {target.mention} until someone unlocks it."
            record_activity(self.bot, "ai_chat", "AI channel locked", f"{target.name} was locked for AI chat.")
        else:
            msg = f"{target.mention} is already locked for me."
        await self._respond(ctx, msg)

    @ai.command(name="unlock", description="Let THE FLUSSINATOR speak in a channel again.")
    @commands.has_permissions(manage_channels=True)
    @app_commands.describe(channel="Channel to unlock (defaults to this channel)")
    async def ai_unlock(
        self, ctx: commands.Context, channel: discord.TextChannel | None = None
    ) -> None:
        if ctx.guild is None:
            await self._respond(ctx, "this only works inside the server.")
            return
        target = channel or ctx.channel
        if not isinstance(target, discord.TextChannel):
            await self._respond(ctx, "pick a normal text channel to unlock.")
            return
        removed = await self.bot.db.unlock_ai_channel(ctx.guild.id, target.id)  # type: ignore[attr-defined]
        if removed:
            msg = f"unlocked. i can talk in {target.mention} again."
            record_activity(self.bot, "ai_chat", "AI channel unlocked", f"{target.name} was unlocked for AI chat.")
        else:
            msg = f"{target.mention} wasn't locked in the first place."
        await self._respond(ctx, msg)

    @ai.command(name="status", description="Show AI chat settings and locked channels.")
    async def ai_status(self, ctx: commands.Context) -> None:
        await self._ai_status(ctx)

    async def _ai_status(self, ctx: commands.Context) -> None:
        if ctx.guild is None:
            await self._respond(ctx, "this only works inside the server.")
            return
        await self._respond(ctx, await self._status_text(ctx.guild))

    async def _status_text(self, guild: discord.Guild) -> str:
        cfg = self.cfg
        if not cfg.get("enabled"):
            return "ai chat is paused right now. turn it on in the dashboard."
        mode = "auto-chat" if cfg.get("respond_mode") == "channel" else "mentions only"
        provider = provider_config()
        brain = f"{provider.label} · {cfg.get('model') or 'gpt-4o-mini'}" if provider.configured else "not connected — set AI_API_KEY"
        locks = await self.bot.db.list_ai_channel_locks(guild.id)  # type: ignore[attr-defined]
        if locks:
            names = []
            for row in locks:
                target = guild.get_channel(int(row["channel_id"]))
                names.append(f"<#{row['channel_id']}>" if target is None else target.mention)
            lock_line = ", ".join(names)
        else:
            lock_line = "none"
        return (
            f"ai chat is on ({mode}). brain: {brain}. "
            f"locked channels: {lock_line}. "
            "use `!ai lock #channel`, `!ai unlock #channel`, or `!ai status`."
        )

    @commands.hybrid_command(name="ask", description="Ask THE FLUSSINATOR something directly.")
    @commands.guild_only()
    @app_commands.describe(question="What do you want to ask?")
    async def ask(self, ctx: commands.Context, *, question: str) -> None:
        cfg = self.cfg
        if not cfg.get("enabled"):
            await self._respond(ctx, "ai chat is paused right now.")
            return
        if ctx.guild is None:
            await self._respond(ctx, "this only works inside the server.")
            return
        if await self._is_locked(ctx.guild.id, ctx.channel):
            await self._respond(ctx, "this channel is locked for me. try somewhere else or ask an admin to unlock it.")
            return
        seconds = max(0, int(cfg.get("cooldown_seconds") or 0))
        key = (ctx.guild.id, ctx.author.id)
        remaining = self._cooldown_remaining(key[0], key[1], seconds)
        if remaining > 0:
            await self._respond(ctx, f"give it {remaining:.0f}s. i'm not a vending machine.")
            return
        self._cooldowns[key] = time.monotonic()
        if ctx.interaction is not None:
            await ctx.defer()

        guild = ctx.guild
        history = self._history_for(ctx.channel.id, cfg)
        author_line = f"{ctx.author.display_name}: {question}"
        history.append({"role": "user", "content": author_line})
        self._trim_history(history, cfg)
        style = self._style_payload(guild.id, ctx.channel.id, cfg, ambient=False)
        messages = [
            {
                "role": "system",
                "content": build_system_prompt(
                    cfg,
                    guild_name=guild.name,
                    author_name=ctx.author.display_name,
                    memories=await self._memories_for(guild, ctx.author.id, cfg),
                    tone=detect_tone(question),
                    style=style,
                ),
            },
            *history,
        ]
        try:
            reply = await self.client.complete(
                messages,
                model=str(cfg.get("model") or "gpt-4o-mini"),
                temperature=float(cfg.get("temperature") or 0.85),
                max_tokens=reply_token_budget(style["target_chars"], int(cfg.get("max_tokens") or 220)),
            )
        except AIError as exc:
            await self._respond(ctx, f"my brain's offline right now: {exc}")
            return

        reply = self._clean(reply)
        if not reply:
            return
        history.append({"role": "assistant", "content": reply})
        self._trim_history(history, cfg)
        await ctx.send(reply, allowed_mentions=discord.AllowedMentions.none())
        self.tracker.note_bot_message(guild.id, ctx.channel.id, ambient=False)
        channel_name = getattr(ctx.channel, "name", "chat")
        record_activity(
            self.bot,
            "ai_chat",
            "AI replied",
            f"THE FLUSSINATOR answered {ctx.author.display_name} in #{channel_name}.",
        )

    # -------------------------------------------------------- dashboard API
    async def _pick_test_channel(
        self, guild: discord.Guild, cfg: dict[str, Any]
    ) -> discord.TextChannel | None:
        for value in cfg.get("channels") or []:
            channel = self._resolve_configured_channel(guild, value)
            if not isinstance(channel, discord.TextChannel):
                continue
            if not channel.permissions_for(guild.me).send_messages:
                continue
            if await self._is_locked(guild.id, channel):
                continue
            return channel
        for candidate in guild.text_channels:
            if not candidate.permissions_for(guild.me).send_messages:
                continue
            if await self._is_locked(guild.id, candidate):
                continue
            return candidate
        return None

    async def send_test(self, guild: discord.Guild) -> tuple[bool, str]:
        cfg = self.cfg
        if not cfg.get("enabled"):
            return False, "Turn on the AI Chat module first."
        if not self.client.configured:
            return (
                False,
                "Set AI_API_KEY in .env (or point AI_API_BASE at a local model), then restart THE FLUSSINATOR.",
            )

        channel = await self._pick_test_channel(guild, cfg)
        if channel is None:
            return False, "No writable, unlocked text channel was found."

        style = self._style_payload(guild.id, channel.id, cfg, ambient=False)
        system = build_system_prompt(
            cfg, guild_name=guild.name, author_name="a new member", memories=[], tone="casual", style=style
        )
        try:
            reply = await self.client.complete(
                [
                    {"role": "system", "content": system},
                    {
                        "role": "user",
                        "content": "say something in character to test the channel. one or two sentences, lowercase. don't mention testing.",
                    },
                ],
                model=str(cfg.get("model") or "gpt-4o-mini"),
                temperature=float(cfg.get("temperature") or 0.85),
                max_tokens=reply_token_budget(style["target_chars"], int(cfg.get("max_tokens") or 220)),
            )
        except AIError as exc:
            return False, str(exc)

        sent = await safe_send(
            channel,
            content=self._clean(reply),
            allowed_mentions=discord.AllowedMentions.none(),
        )
        if sent is None:
            return False, f"Couldn't post in #{channel.name}."
        self._remember_bot_message(channel.id, sent)
        self.tracker.note_bot_message(guild.id, channel.id, ambient=False)
        return True, f"Test reply sent to #{channel.name}."

    async def clear_all_memory(self, guild: discord.Guild) -> tuple[bool, str]:
        count = await self.bot.db.clear_ai_memory(guild.id)  # type: ignore[attr-defined]
        self._history.clear()
        return True, f"Cleared {count} memory note{'s' if count != 1 else ''}."

    async def memory_stats(self, guild: discord.Guild) -> dict[str, Any]:
        rows = await self.bot.db.ai_memory_overview(guild.id, limit=8)  # type: ignore[attr-defined]
        total = await self.bot.db.count_ai_memory(guild.id)  # type: ignore[attr-defined]
        members = await self.bot.db.count_ai_memory_members(guild.id)  # type: ignore[attr-defined]
        notes: list[dict[str, str]] = []
        for row in rows:
            member = guild.get_member(int(row["user_id"]))
            notes.append(
                {
                    "user": member.display_name if member else f"user {row['user_id']}",
                    "kind": row["kind"],
                    "text": row["content"],
                }
            )
        locks = await self.bot.db.list_ai_channel_locks(guild.id)  # type: ignore[attr-defined]
        locked: list[dict[str, str]] = []
        for row in locks:
            target = guild.get_channel(int(row["channel_id"]))
            locked.append(
                {
                    "id": str(row["channel_id"]),
                    "name": target.name if target is not None else str(row["channel_id"]),
                }
            )
        return {"ok": True, "count": total, "users": members, "notes": notes, "locked": locked}


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(AIChat(bot))
