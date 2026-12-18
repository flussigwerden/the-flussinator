"""AutoMod: lightweight content filtering with per-user spam detection."""
from __future__ import annotations

import logging
import re
import time
from collections import defaultdict, deque
from datetime import timedelta
from typing import Any

import discord
from discord.ext import commands

from bot.helpers import (
    color_from_hex,
    is_primary,
    record_activity,
    resolve_channel,
    resolve_role,
    safe_send,
    send_log,
    truncate,
)

log = logging.getLogger("kestrel.automod")

INVITE_RE = re.compile(r"(?:discord\.(?:gg|com/invite|me)/[A-Za-z0-9\-_]+)", re.IGNORECASE)
LINK_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
ROSE = "#fb7185"
AMBER = "#fbbf24"


class AutoMod(commands.Cog):
    """Scans messages and keeps the rules enforced while moderators sleep."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._spam: dict[tuple[int, int], deque[float]] = defaultdict(deque)

    @property
    def cfg(self) -> dict[str, Any]:
        return self.bot.store.get_module("automod")  # type: ignore[attr-defined]

    def _is_exempt(self, message: discord.Message) -> bool:
        if message.guild is None or not isinstance(message.author, discord.Member):
            return True
        cfg = self.cfg
        if message.author.bot or message.author.guild_permissions.administrator:
            return True
        channel_id = str(message.channel.id)
        if channel_id in {str(c) for c in cfg.get("exempt_channels", [])}:
            return True
        for role_value in cfg.get("exempt_roles", []):
            role = resolve_role(message.guild, role_value)
            if role is not None and role in message.author.roles:
                return True
        return False

    async def _is_command(self, message: discord.Message) -> bool:
        try:
            prefixes = await self.bot.get_prefix(message)  # type: ignore[misc]
        except Exception:  # noqa: BLE001
            return False
        if isinstance(prefixes, str):
            prefixes = [prefixes]
        content = message.content or ""
        return any(p and content.startswith(p) for p in prefixes)

    def _find_violation(self, message: discord.Message) -> tuple[str, str] | None:
        """Return (rule label, detail) for the first broken rule, if any."""
        cfg = self.cfg
        content = message.content or ""

        if cfg.get("spam_enabled"):
            key = (message.guild.id if message.guild else 0, message.author.id)
            window = max(1, int(cfg.get("spam_messages", 6)))
            seconds = max(1, int(cfg.get("spam_seconds", 5)))
            now = time.monotonic()
            bucket = self._spam[key]
            while bucket and now - bucket[0] > seconds:
                bucket.popleft()
            bucket.append(now)
            if len(bucket) >= window:
                bucket.clear()
                return "Message spam", f"{window} messages within {seconds} seconds"

        if cfg.get("block_invites") and INVITE_RE.search(content):
            return "Invite link", "Discord server invites aren't allowed here"

        if cfg.get("block_links") and LINK_RE.search(content):
            return "Unauthorized link", "Links aren't allowed in this server"

        if cfg.get("block_mentions"):
            mentions = len(message.mentions)
            limit = int(cfg.get("mention_limit", 5))
            if mentions >= limit:
                return "Mass mentions", f"{mentions} mentions in one message (limit {limit})"

        if cfg.get("block_caps"):
            letters = [ch for ch in content if ch.isalpha()]
            if len(letters) >= 8:
                ratio = sum(1 for ch in letters if ch.isupper()) / len(letters)
                threshold = int(cfg.get("caps_threshold", 70)) / 100
                if ratio >= threshold:
                    return "Excessive caps", f"{round(ratio * 100)}% capital letters"

        if cfg.get("bad_words_enabled"):
            lowered = content.lower()
            for word in cfg.get("bad_words", []):
                w = str(word).strip().lower()
                if w and w in lowered:
                    return "Blocked phrase", "Contains a phrase on the server's blocked list"

        return None

    async def _handle_violation(
        self, message: discord.Message, rule: str, detail: str
    ) -> None:
        assert message.guild is not None
        cfg = self.cfg
        action = cfg.get("action", "delete")
        timeout_minutes = int(cfg.get("timeout_minutes", 10))
        member = message.author
        content_preview = truncate(message.content or "*[attachment or sticker]*", 500)

        deleted = False
        try:
            await message.delete()
            deleted = True
        except (discord.Forbidden, discord.HTTPException):
            log.info("AutoMod could not delete message %s in guild %s", message.id, message.guild.id)

        action_label = {"delete": "Message deleted", "warn": "Warning issued", "timeout": f"Timed out for {timeout_minutes} minutes"}.get(action, "Message deleted")
        if action == "timeout" and isinstance(member, discord.Member):
            try:
                await member.timeout(timedelta(minutes=timeout_minutes), reason=f"AutoMod: {rule}")
                action_label = f"Timed out for {timeout_minutes} minutes"
            except (discord.Forbidden, discord.HTTPException):
                action_label = "Message deleted (timeout could not be applied)"

        log_embed = discord.Embed(
            title="AutoMod intervention",
            description=f"**{rule}** — {detail}",
            color=color_from_hex(ROSE),
        )
        log_embed.add_field(name="Member", value=f"{member.mention} (`{member.id}`)", inline=True)
        log_embed.add_field(name="Channel", value=message.channel.mention, inline=True)
        log_embed.add_field(name="Action", value=action_label, inline=True)
        log_embed.add_field(name="Message", value=content_preview, inline=False)
        log_embed.timestamp = discord.utils.utcnow()
        log_embed.set_footer(text="THE FLUSSINATOR AutoMod")
        await send_log(self.bot, message.guild, "automod", "log_channel", log_embed)

        action_text = f"Action: **{action_label.lower()}**."
        notice = discord.Embed(
            title="THE FLUSSINATOR AutoMod",
            description=f"{member.mention}, your message in {message.channel.mention} was removed.\n**Rule:** {rule}\n{action_text}",
            color=color_from_hex(ROSE if action != "delete" else AMBER),
        )
        await safe_send(message.channel, embed=notice, delete_after=8)

        record_activity(
            self.bot,
            "automod",
            f"AutoMod caught {rule.lower()} in #{getattr(message.channel, 'name', 'channel')}",
            f"@{getattr(member, 'display_name', 'member')} · {detail} · {action_label}.",
            action=True,
        )

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.guild is None or not self.cfg.get("enabled") or not is_primary(self.bot, message.guild):
            return
        if message.author.bot or not isinstance(message.author, discord.Member):
            return
        if not (message.content or "").strip():
            return
        if self._is_exempt(message) or await self._is_command(message):
            return
        violation = self._find_violation(message)
        if violation is not None:
            await self._handle_violation(message, violation[0], violation[1])


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(AutoMod(bot))
