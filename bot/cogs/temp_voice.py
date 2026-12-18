"""Join-to-Create temporary voice channels."""
from __future__ import annotations

import logging
import re
from typing import Any

import discord
from discord.ext import commands

from bot.helpers import (
    format_template,
    is_primary,
    parse_id,
    record_activity,
    resolve_channel,
    resolve_role,
)

log = logging.getLogger("kestrel.temp_voice")


class TempVoice(commands.Cog):
    """Members join a hub channel and get a private room of their own."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._temp: dict[int, int] = {}
        self._restored = False

    @property
    def cfg(self) -> dict[str, Any]:
        return self.bot.store.get_module("temp_voice")  # type: ignore[attr-defined]

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        if self._restored:
            return
        self._restored = True
        try:
            rows = await self.bot.db.list_temp_voices()  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            return
        for row in rows:
            channel_id = int(row["channel_id"])
            channel = self.bot.get_channel(channel_id)
            if channel is None:
                await self.bot.db.remove_temp_voice(channel_id)  # type: ignore[attr-defined]
            else:
                self._temp[channel_id] = int(row["owner_id"])

    def _allowed(self, member: discord.Member) -> bool:
        allowed = self.cfg.get("allowed_role_ids", [])
        if not allowed:
            return True
        member_role_ids = {role.id for role in member.roles}
        for value in allowed:
            role = resolve_role(member.guild, value)
            if role is not None and role.id in member_role_ids:
                return True
        return False

    @commands.Cog.listener()
    async def on_voice_state_update(
        self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState
    ) -> None:
        cfg = self.cfg
        guild = member.guild
        if not cfg.get("enabled") or not is_primary(self.bot, guild):
            return
        hub_id = parse_id(cfg.get("hub_channel_id"))
        if hub_id is None:
            return

        # Joined the hub → create a room.
        if (
            after.channel is not None
            and after.channel.id == hub_id
            and (before.channel is None or before.channel.id != hub_id)
        ):
            if member.bot or not self._allowed(member) or guild.me is None:
                return
            await self._create_room(member, after.channel)

        # Left a temporary room → clean it up if it is now empty.
        if before.channel is not None and before.channel.id in self._temp:
            if after.channel is None or after.channel.id != before.channel.id:
                channel = before.channel
                if cfg.get("delete_when_empty", True) and len(getattr(channel, "members", [])) == 0:
                    await self._delete_room(guild, channel)

    async def _create_room(self, member: discord.Member, hub: discord.VoiceChannel) -> None:
        cfg = self.cfg
        guild = member.guild
        category = resolve_channel(guild, cfg.get("category_id"))
        if not isinstance(category, discord.CategoryChannel):
            category = hub.category
        raw_name = format_template(
            cfg.get("name_template", "🔊 {username}'s lounge"),
            username=member.display_name,
            user=member.name,
            server=guild.name,
        )
        name = re.sub(r"\s+", " ", raw_name).strip()[:100] or f"{member.display_name}'s lounge"
        limit = max(0, min(99, int(cfg.get("user_limit", 0))))
        max_bitrate = int(getattr(guild, "bitrate_limit", 96000) or 96000)
        bitrate = max(8000, min(int(cfg.get("bitrate_kbps", 64)) * 1000, max_bitrate))
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=True, connect=True),
            member: discord.PermissionOverwrite(
                view_channel=True,
                connect=True,
                manage_channels=True,
                move_members=True,
                mute_members=True,
                deafen_members=True,
            ),
            guild.me: discord.PermissionOverwrite(
                view_channel=True,
                connect=True,
                manage_channels=True,
                move_members=True,
            ),
        }
        try:
            channel = await guild.create_voice_channel(
                name=name,
                category=category,
                user_limit=limit,
                bitrate=bitrate,
                overwrites=overwrites,
                reason=f"Temporary voice room for {member}",
            )
        except (discord.Forbidden, discord.HTTPException) as exc:
            log.warning("Could not create temp voice room for %s: %s", member.id, exc)
            return
        self._temp[channel.id] = member.id
        await self.bot.db.add_temp_voice(channel.id, guild.id, member.id)  # type: ignore[attr-defined]
        try:
            await member.move_to(channel, reason="Joined the temporary voice hub")
        except (discord.Forbidden, discord.HTTPException):
            pass
        record_activity(
            self.bot,
            "temp_voice",
            "Temporary room created",
            f"“{name}” opened for @{member.display_name}.",
        )

    async def _delete_room(self, guild: discord.Guild, channel: Any) -> None:
        channel_id = getattr(channel, "id", None)
        if channel_id is None:
            return
        name = getattr(channel, "name", "temporary room")
        self._temp.pop(channel_id, None)
        await self.bot.db.remove_temp_voice(channel_id)  # type: ignore[attr-defined]
        try:
            await channel.delete(reason="Temporary voice room is empty")
        except (discord.Forbidden, discord.HTTPException, discord.NotFound):
            return
        record_activity(
            self.bot,
            "temp_voice",
            "Temporary room closed",
            f"“{name}” was removed after everyone left.",
        )

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
        if channel.id in self._temp:
            self._temp.pop(channel.id, None)
            await self.bot.db.remove_temp_voice(channel.id)  # type: ignore[attr-defined]


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(TempVoice(bot))
