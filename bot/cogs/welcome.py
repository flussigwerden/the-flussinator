"""Welcome and farewell messages for new members."""
from __future__ import annotations

import logging
from typing import Any

import discord
from discord.ext import commands

from bot.helpers import (
    color_from_hex,
    format_template,
    is_primary,
    member_placeholders,
    record_activity,
    resolve_channel,
    resolve_role,
    safe_send,
    truncate,
)

log = logging.getLogger("kestrel.welcome")


def build_welcome_payload(
    cfg: dict[str, Any], placeholders: dict[str, Any], avatar_url: str | None = None
) -> dict[str, Any]:
    """Build the kwargs for channel.send from the Welcome module config."""
    message = truncate(format_template(cfg.get("welcome_message", ""), **placeholders), 2000)
    if not cfg.get("welcome_embed", True):
        return {"content": message}
    embed = discord.Embed(
        title=truncate(format_template(cfg.get("welcome_title", "Welcome!"), **placeholders), 256),
        description=truncate(format_template(cfg.get("welcome_message", ""), **placeholders), 4096),
        color=color_from_hex(cfg.get("welcome_color", "#c8f56a")),
    )
    if avatar_url:
        embed.set_thumbnail(url=avatar_url)
    embed.set_footer(text=f"{placeholders.get('server', 'Server')} · Member #{placeholders.get('member_count', '?')}")
    embed.timestamp = discord.utils.utcnow()
    return {"embed": embed}


class Welcome(commands.Cog):
    """Greets arrivals warmly and shows the door to departing members."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @property
    def cfg(self) -> dict[str, Any]:
        return self.bot.store.get_module("welcome")  # type: ignore[attr-defined]

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        cfg = self.cfg
        guild = member.guild
        if not cfg.get("enabled") or not is_primary(self.bot, guild):
            return
        placeholders = member_placeholders(member, guild)
        placeholders["member_count"] = f"{guild.member_count:,}"

        channel = resolve_channel(guild, cfg.get("welcome_channel"))
        channel_name = getattr(channel, "name", None)
        sent = False
        if channel is not None:
            payload = build_welcome_payload(cfg, placeholders, member.display_avatar.url)
            sent = (await safe_send(channel, **payload)) is not None

        role_note = ""
        role = resolve_role(guild, cfg.get("auto_role"))
        if role is not None:
            me = guild.me
            if me is not None and me.top_role.position > role.position:
                try:
                    await member.add_roles(role, reason="Welcome auto-role")
                    role_note = f" · @{role.name} auto-role applied"
                except (discord.Forbidden, discord.HTTPException):
                    role_note = " · auto-role could not be applied"
            else:
                role_note = " · auto-role sits above my highest role"

        dm_note = ""
        if cfg.get("dm_enabled"):
            try:
                await member.send(truncate(format_template(cfg.get("dm_message", ""), **placeholders), 2000))
                dm_note = " · welcome DM sent"
            except (discord.Forbidden, discord.HTTPException):
                dm_note = " · DMs closed"

        if sent or role_note or dm_note:
            where = f"#{channel_name}" if sent and channel_name else "the configured channel"
            if not sent and channel is None:
                detail = f"Welcome message skipped (no valid channel){role_note}{dm_note}."
            else:
                detail = f"Welcome message {'sent to ' + where if sent else 'not sent'}{role_note}{dm_note}."
            record_activity(self.bot, "welcome", f"{member.display_name} joined the server", detail)

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member) -> None:
        cfg = self.cfg
        guild = member.guild
        if not cfg.get("enabled") or not cfg.get("leave_enabled") or not is_primary(self.bot, guild):
            return
        channel = resolve_channel(guild, cfg.get("leave_channel"))
        if channel is None:
            return
        placeholders = member_placeholders(member, guild)
        placeholders["member_count"] = f"{max(0, guild.member_count - 1):,}"
        text = truncate(format_template(cfg.get("leave_message", ""), **placeholders), 2000)
        await safe_send(channel, content=text)

    async def send_test_welcome(self, guild: discord.Guild) -> tuple[bool, str]:
        """Used by the dashboard's 'Send test welcome' action in live mode."""
        cfg = self.cfg
        if not cfg.get("enabled"):
            return False, "The Welcome module is disabled."
        channel = resolve_channel(guild, cfg.get("welcome_channel"))
        if channel is None:
            return False, "I couldn't find the selected welcome channel in this server. Pick one in the dashboard and try again."
        sample = guild.me or guild.owner
        if sample is None:
            return False, "I couldn't find a member to use for the sample welcome."
        placeholders = {
            "user": sample.mention,
            "username": "Mika",
            "name": "Mika",
            "server": guild.name,
            "member_count": f"{guild.member_count:,}",
        }
        payload = build_welcome_payload(cfg, placeholders, sample.display_avatar.url)
        result = await safe_send(channel, **payload)
        if result is None:
            return False, f"I couldn't send a message in #{channel.name}. Check my Send Messages permission."
        return True, f"Test welcome sent to #{channel.name}."


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Welcome(bot))
