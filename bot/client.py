"""The Discord client for THE FLUSSINATOR and its event plumbing."""
from __future__ import annotations

import logging
import os
import time
from typing import Any

import discord
from discord import app_commands
from discord.ext import commands

from bot.database import Database
from bot.helpers import color_from_hex

log = logging.getLogger("kestrel.bot")

EXTENSIONS = [
    "bot.cogs",
    "bot.cogs.moderation",
    "bot.cogs.automod",
    "bot.cogs.welcome",
    "bot.cogs.logs",
    "bot.cogs.roles",
    "bot.cogs.leveling",
    "bot.cogs.tickets",
    "bot.cogs.temp_voice",
    "bot.cogs.custom_commands",
    "bot.cogs.embeds",
    "bot.cogs.ai_chat",
]


def _initials(name: str) -> str:
    parts = [part for part in name.replace("-", " ").split() if part]
    if len(parts) >= 2:
        return (parts[0][0] + parts[1][0]).upper()
    return (name[:2] or "KS").upper()


def guild_payload(guild: discord.Guild) -> dict[str, Any]:
    channels: list[dict[str, Any]] = []
    for channel in guild.channels:
        if isinstance(channel, discord.CategoryChannel):
            kind = "category"
            category_name = None
        elif isinstance(channel, (discord.VoiceChannel, discord.StageChannel)):
            kind = "voice"
            category_name = channel.category.name if channel.category else None
        else:
            kind = "text"
            category_name = channel.category.name if channel.category else None
        channels.append(
            {
                "id": str(channel.id),
                "name": channel.name,
                "type": kind,
                "category": category_name,
            }
        )
    channels.sort(key=lambda c: (c["type"] != "category", c["category"] or "", c["name"].lower()))

    roles: list[dict[str, Any]] = []
    for role in reversed(guild.roles):
        if role.is_default() or role.managed:
            continue
        color_value = role.color.value if role.color and role.color.value else 0x94A3B8
        roles.append(
            {
                "id": str(role.id),
                "name": role.name,
                "color": f"#{color_value:06x}",
                "position": role.position,
            }
        )

    online = 0
    try:
        online = sum(1 for member in guild.members if member.status != discord.Status.offline)
    except Exception:  # noqa: BLE001
        online = 0
    if not online:
        online = int(getattr(guild, "approximate_presence_count", 0) or 0)

    return {
        "id": str(guild.id),
        "name": guild.name,
        "initials": _initials(guild.name),
        "icon_url": guild.icon.url if guild.icon else None,
        "member_count": guild.member_count or len(guild.members),
        "online_count": online,
        "boosts": guild.premium_subscription_count or 0,
        "boost_tier": guild.premium_tier,
        "created_at": guild.created_at.isoformat(),
        "owner_name": str(guild.owner) if guild.owner else "Unknown",
    }


class KestrelBot(commands.Bot):
    def __init__(self, store: Any, hub: Any, db: Database):
        intents = discord.Intents.default()
        intents.message_content = True
        intents.members = True
        intents.guilds = True
        intents.reactions = True
        intents.voice_states = True
        super().__init__(
            command_prefix=self._prefix,
            intents=intents,
            help_command=None,
            case_insensitive=True,
            allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=True),
        )
        self.store = store
        self.hub = hub
        self.db = db
        self.boot_time = time.time()
        self._ready_once = False
        self._synced = False
        primary = os.getenv("GUILD_ID", "").strip()
        self.primary_guild_id: int | None = int(primary) if primary.isdigit() else None

    async def _prefix(self, _bot: commands.Bot, message: discord.Message) -> list[str]:
        try:
            prefix = self.store.get_module("utility").get("prefix", "!")
        except Exception:  # noqa: BLE001
            prefix = "!"
        return commands.when_mentioned_or(prefix)(self, message)

    # ------------------------------------------------------------ lifecycle
    async def setup_hook(self) -> None:
        await self.db.connect()
        for extension in EXTENSIONS:
            try:
                await self.load_extension(extension)
            except Exception:  # noqa: BLE001
                log.exception("Could not load extension %s", extension)
        self.tree.on_error = self.on_app_command_error

    async def on_ready(self) -> None:
        if self.user is None:
            return
        guild = None
        if self.primary_guild_id is not None:
            guild = self.get_guild(self.primary_guild_id)
            if guild is None:
                log.warning("GUILD_ID %s is not visible to the bot; using the first available guild", self.primary_guild_id)
        if guild is None and self.guilds:
            guild = self.guilds[0]
            self.primary_guild_id = guild.id
        if guild is None:
            log.error("THE FLUSSINATOR is in no servers. Invite it to Discord and restart.")
            return

        if not self._ready_once:
            self._ready_once = True
            log.info("Logged in as %s (primary guild: %s)", self.user, guild.name)
            try:
                await self.change_presence(
                    activity=discord.Activity(
                        type=discord.ActivityType.playing,
                        name="my favorite color is white",
                    ),
                    status=discord.Status.online,
                )
            except Exception:  # noqa: BLE001
                pass
        try:
            payload = guild_payload(guild)
            bot_info = {"username": str(self.user), "id": str(self.user.id)}
            self.hub.go_live(bot_info, payload, self._extract_channels(guild), self._role_payload(guild))
        except Exception:  # noqa: BLE001
            log.exception("Could not publish live guild data to the dashboard")

        if not self._synced:
            try:
                count = await self.sync_app_commands()
                self._synced = True
                self.hub.record_activity(
                    "system", "Slash commands synced", f"{count} commands registered with Discord."
                )
            except Exception as exc:  # noqa: BLE001
                log.warning("Slash command sync failed: %s", exc)

    @staticmethod
    def _extract_channels(guild: discord.Guild) -> list[dict[str, Any]]:
        channels: list[dict[str, Any]] = []
        for channel in guild.channels:
            if isinstance(channel, discord.CategoryChannel):
                kind = "category"
                category_name = None
            elif isinstance(channel, (discord.VoiceChannel, discord.StageChannel)):
                kind = "voice"
                category_name = channel.category.name if channel.category else None
            else:
                kind = "text"
                category_name = channel.category.name if channel.category else None
            channels.append(
                {
                    "id": str(channel.id),
                    "name": channel.name,
                    "type": kind,
                    "category": category_name,
                }
            )
        channels.sort(key=lambda c: (c["type"] != "category", c["category"] or "", c["name"].lower()))
        return channels

    @staticmethod
    def _role_payload(guild: discord.Guild) -> list[dict[str, Any]]:
        roles: list[dict[str, Any]] = []
        for role in reversed(guild.roles):
            if role.is_default() or role.managed:
                continue
            color_value = role.color.value if role.color and role.color.value else 0x94A3B8
            roles.append(
                {
                    "id": str(role.id),
                    "name": role.name,
                    "color": f"#{color_value:06x}",
                    "position": role.position,
                }
            )
        return roles

    async def on_guild_join(self, guild: discord.Guild) -> None:
        log.info("Joined guild %s (%s)", guild.name, guild.id)
        try:
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not sync slash commands to new guild %s: %s", guild.id, exc)
        try:
            if self.hub is not None:
                self.hub.record_activity(
                    "system", "Joined a server", f"THE FLUSSINATOR joined {guild.name}."
                )
        except Exception:  # noqa: BLE001
            pass

    async def sync_app_commands(self) -> int:
        """Sync slash commands to every server the bot is in (instant per guild)."""
        if not self.guilds:
            synced = await self.tree.sync()
            return len(synced)
        count = 0
        for guild in self.guilds:
            try:
                self.tree.copy_global_to(guild=guild)
                synced = await self.tree.sync(guild=guild)
                count = max(count, len(synced))
            except Exception as exc:  # noqa: BLE001
                log.warning("Could not sync slash commands to guild %s: %s", guild.id, exc)
        return count

    def is_primary(self, guild: discord.Guild | None) -> bool:
        if guild is None:
            return False
        return self.primary_guild_id is None or guild.id == self.primary_guild_id

    async def close(self) -> None:
        try:
            await super().close()
        finally:
            await self.db.close()

    # --------------------------------------------------------------- events
    async def on_message(self, message: discord.Message) -> None:
        if message.guild is not None and not message.author.bot and self.is_primary(message.guild):
            self.hub.bump("scanned")
        await self.process_commands(message)

    async def on_command_completion(self, ctx: commands.Context) -> None:
        try:
            prefix = self.store.get_module("utility").get("prefix", "!")
            self.hub.bump_command(f"{prefix}{ctx.command.qualified_name}")
        except Exception:  # noqa: BLE001
            pass

    async def on_command_error(self, ctx: commands.Context, error: commands.CommandError) -> None:
        if isinstance(error, commands.CommandNotFound):
            return
        if isinstance(error, (commands.CheckFailure, commands.MissingPermissions, commands.MissingRole)):
            text = "You don't have permission to use that command."
        elif isinstance(error, commands.BadArgument):
            text = "That argument didn't look right. Check the command usage and try again."
        elif isinstance(error, commands.MissingRequiredArgument):
            text = f"Missing argument: **{error.param.name}**."
        elif isinstance(error, commands.CommandOnCooldown):
            text = f"Slow down — try again in {error.retry_after:.0f} seconds."
        else:
            log.exception("Prefix command failed", exc_info=error)
            text = "Something went wrong while running that command. The error was logged."
        try:
            embed = discord.Embed(title="Command error", description=text, color=color_from_hex("#fb7185"))
            await ctx.send(embed=embed, ephemeral=True)
        except Exception:  # noqa: BLE001
            pass

    async def on_app_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        original = getattr(error, "original", error)
        if isinstance(original, app_commands.MissingPermissions):
            text = "You don't have permission to use that command."
        elif isinstance(original, app_commands.CommandOnCooldown):
            text = f"Slow down — try again in {original.retry_after:.0f} seconds."
        elif isinstance(original, app_commands.CheckFailure):
            text = "You can't use that command here."
        else:
            log.exception("Slash command failed", exc_info=original)
            text = "Something went wrong while running that command. The error was logged."
        try:
            embed = discord.Embed(title="Command error", description=text, color=color_from_hex("#fb7185"))
            if interaction.response.is_done():
                await interaction.followup.send(embed=embed, ephemeral=True)
            else:
                await interaction.response.send_message(embed=embed, ephemeral=True)
        except Exception:  # noqa: BLE001
            pass
