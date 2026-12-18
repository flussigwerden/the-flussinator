"""Server event logging: messages, members, roles, voice and server changes."""
from __future__ import annotations

import logging
from typing import Any

import discord
from discord.ext import commands

from bot.helpers import color_from_hex, is_primary, send_log, truncate

log = logging.getLogger("kestrel.logs")

SLATE = "#7dd3fc"
ROSE = "#fb7185"
AMBER = "#fbbf24"
TEAL = "#5eead4"
VIOLET = "#c4b5fd"


class ServerLogs(commands.Cog):
    """Quietly writes an audit trail into the configured log channel."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @property
    def cfg(self) -> dict[str, Any]:
        return self.bot.store.get_module("logs")  # type: ignore[attr-defined]

    def _ignored_channel(self, channel: Any) -> bool:
        channel_id = getattr(channel, "id", None)
        return channel_id is not None and str(channel_id) in {
            str(c) for c in self.cfg.get("ignore_channels", [])
        }

    def _active(self, guild: discord.Guild, flag: str) -> bool:
        cfg = self.cfg
        return bool(cfg.get("enabled")) and bool(cfg.get(flag)) and is_primary(self.bot, guild)

    def _skip_author(self, author: Any) -> bool:
        return bool(self.cfg.get("ignore_bots")) and bool(getattr(author, "bot", False))

    async def _emit(self, guild: discord.Guild, embed: discord.Embed) -> None:
        embed.timestamp = discord.utils.utcnow()
        embed.set_footer(text="THE FLUSSINATOR Logs")
        await send_log(self.bot, guild, "logs", "log_channel", embed)

    # ------------------------------------------------------------- messages
    @commands.Cog.listener()
    async def on_message_delete(self, message: discord.Message) -> None:
        guild = message.guild
        if guild is None or not self._active(guild, "log_messages"):
            return
        if self._skip_author(message.author) or self._ignored_channel(message.channel):
            return
        content = message.content or ""
        if not content and not message.attachments:
            return
        embed = discord.Embed(
            title="Message deleted",
            description=truncate(content, 1024) if content else "*Attachment only*",
            color=color_from_hex(ROSE),
        )
        embed.add_field(name="Author", value=f"{message.author.mention} (`{message.author.id}`)", inline=True)
        embed.add_field(name="Channel", value=message.channel.mention, inline=True)
        if message.attachments:
            embed.add_field(
                name="Attachments",
                value=truncate(", ".join(a.filename for a in message.attachments), 1024),
                inline=False,
            )
        await self._emit(guild, embed)

    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message) -> None:
        guild = after.guild
        if guild is None or not self._active(guild, "log_messages"):
            return
        if self._skip_author(after.author) or self._ignored_channel(after.channel):
            return
        if before.content == after.content:
            return
        embed = discord.Embed(title="Message edited", url=after.jump_url, color=color_from_hex(AMBER))
        embed.add_field(name="Author", value=f"{after.author.mention} (`{after.author.id}`)", inline=True)
        embed.add_field(name="Channel", value=after.channel.mention, inline=True)
        embed.add_field(name="Before", value=truncate(before.content or "*empty*", 1024), inline=False)
        embed.add_field(name="After", value=truncate(after.content or "*empty*", 1024), inline=False)
        await self._emit(guild, embed)

    # -------------------------------------------------------------- members
    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        guild = member.guild
        if not self._active(guild, "log_members") or self._skip_author(member):
            return
        embed = discord.Embed(
            title="Member joined",
            description=f"{member.mention} · **{member}**",
            color=color_from_hex(TEAL),
        )
        embed.set_thumbnail(url=member.display_avatar.url)
        embed.add_field(name="Account created", value=discord.utils.format_dt(member.created_at, "R"), inline=True)
        embed.add_field(name="Members now", value=f"{guild.member_count:,}", inline=True)
        await self._emit(guild, embed)

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member) -> None:
        guild = member.guild
        if not self._active(guild, "log_members") or self._skip_author(member):
            return
        embed = discord.Embed(
            title="Member left",
            description=f"**{member}** ({member.mention})",
            color=color_from_hex(AMBER),
        )
        embed.set_thumbnail(url=member.display_avatar.url)
        joined = getattr(member, "joined_at", None)
        if joined:
            embed.add_field(name="Had joined", value=discord.utils.format_dt(joined, "R"), inline=True)
        embed.add_field(name="Members now", value=f"{guild.member_count:,}", inline=True)
        await self._emit(guild, embed)

    @commands.Cog.listener()
    async def on_member_ban(self, guild: discord.Guild, user: discord.User | discord.Member) -> None:
        if not self._active(guild, "log_moderation"):
            return
        embed = discord.Embed(
            title="Member banned",
            description=f"**{user}** (`{user.id}`)",
            color=color_from_hex(ROSE),
        )
        embed.set_thumbnail(url=user.display_avatar.url)
        await self._emit(guild, embed)

    @commands.Cog.listener()
    async def on_member_unban(self, guild: discord.Guild, user: discord.User) -> None:
        if not self._active(guild, "log_moderation"):
            return
        embed = discord.Embed(
            title="Member unbanned",
            description=f"**{user}** (`{user.id}`)",
            color=color_from_hex(TEAL),
        )
        embed.set_thumbnail(url=user.display_avatar.url)
        await self._emit(guild, embed)

    # ---------------------------------------------------------------- roles
    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member) -> None:
        guild = after.guild
        if not self._active(guild, "log_roles") or self._skip_author(after):
            return
        added = [role for role in after.roles if role not in before.roles]
        removed = [role for role in before.roles if role not in after.roles]
        if added or removed:
            embed = discord.Embed(title="Member roles updated", color=color_from_hex(VIOLET))
            embed.add_field(name="Member", value=f"{after.mention} (`{after.id}`)", inline=False)
            if added:
                embed.add_field(name="Added", value=" ".join(r.mention for r in added)[:1024], inline=True)
            if removed:
                embed.add_field(name="Removed", value=" ".join(r.mention for r in removed)[:1024], inline=True)
            await self._emit(guild, embed)
        if before.timed_out_until != after.timed_out_until and self._active(guild, "log_moderation"):
            if after.timed_out_until is not None:
                value = discord.utils.format_dt(after.timed_out_until, "R")
                title = "Member timed out"
            else:
                value = "Timeout cleared"
                title = "Timeout removed"
            embed = discord.Embed(
                title=title,
                description=f"{after.mention} — {value}",
                color=color_from_hex(AMBER),
            )
            await self._emit(guild, embed)

    # ---------------------------------------------------------------- voice
    @commands.Cog.listener()
    async def on_voice_state_update(
        self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState
    ) -> None:
        guild = member.guild
        if not self._active(guild, "log_voice") or self._skip_author(member):
            return
        if before.channel == after.channel:
            return
        if before.channel is None:
            title, color = "Joined voice", TEAL
        elif after.channel is None:
            title, color = "Left voice", AMBER
        else:
            title, color = "Moved voice channels", SLATE
        embed = discord.Embed(title=title, color=color_from_hex(color))
        embed.add_field(name="Member", value=f"{member.mention} (`{member.id}`)", inline=False)
        embed.add_field(name="From", value=before.channel.mention if before.channel else "—", inline=True)
        embed.add_field(name="To", value=after.channel.mention if after.channel else "—", inline=True)
        await self._emit(guild, embed)

    # --------------------------------------------------------------- server
    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel: discord.abc.GuildChannel) -> None:
        guild = channel.guild
        if not self._active(guild, "log_server"):
            return
        embed = discord.Embed(
            title="Channel created",
            description=f"{channel.mention} (`{channel.name}` · {channel.type})",
            color=color_from_hex(TEAL),
        )
        await self._emit(guild, embed)

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
        guild = channel.guild
        if not self._active(guild, "log_server"):
            return
        embed = discord.Embed(
            title="Channel deleted",
            description=f"`#{channel.name}` ({channel.type})",
            color=color_from_hex(ROSE),
        )
        await self._emit(guild, embed)

    @commands.Cog.listener()
    async def on_guild_role_create(self, role: discord.Role) -> None:
        guild = role.guild
        if not self._active(guild, "log_server"):
            return
        embed = discord.Embed(title="Role created", description=f"{role.mention} (`{role.name}`)", color=color_from_hex(TEAL))
        await self._emit(guild, embed)

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role: discord.Role) -> None:
        guild = role.guild
        if not self._active(guild, "log_server"):
            return
        embed = discord.Embed(title="Role deleted", description=f"`{role.name}`", color=color_from_hex(ROSE))
        await self._emit(guild, embed)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(ServerLogs(bot))
