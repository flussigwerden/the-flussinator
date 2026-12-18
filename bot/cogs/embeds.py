"""Custom embed composer: /embed opens a modal and posts a rich embed."""
from __future__ import annotations

import logging
import re
from typing import Any

import discord
from discord import app_commands
from discord.ext import commands

from bot.helpers import (
    color_from_hex,
    is_primary,
    record_activity,
    resolve_channel,
    resolve_role,
    safe_send,
    truncate,
)

log = logging.getLogger("kestrel.embeds")
HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
ROSE = "#fb7185"


class EmbedModal(discord.ui.Modal, title="Compose an embed"):
    def __init__(self, cog: "Embeds", cfg: dict[str, Any]):
        super().__init__(timeout=300)
        self.cog = cog
        self.title_input = discord.ui.TextInput(
            label="Title",
            placeholder="Optional headline",
            max_length=256,
            required=False,
        )
        self.description_input = discord.ui.TextInput(
            label="Description",
            placeholder="Supports **Markdown**, line breaks and emoji.",
            style=discord.TextStyle.paragraph,
            max_length=4000,
            required=True,
        )
        self.color_input = discord.ui.TextInput(
            label="Colour (hex)",
            default=cfg.get("default_color", "#c8f56a"),
            min_length=7,
            max_length=7,
            required=False,
        )
        self.footer_input = discord.ui.TextInput(
            label="Footer",
            default=cfg.get("default_footer", ""),
            max_length=256,
            required=False,
        )
        self.add_item(self.title_input)
        self.add_item(self.description_input)
        self.add_item(self.color_input)
        self.add_item(self.footer_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        color = (self.color_input.value or self.cog.cfg.get("default_color", "#c8f56a")).strip()
        if not HEX_COLOR_RE.fullmatch(color):
            await interaction.response.send_message(
                "Colour must be a 6-digit hex value like `#c8f56a`.", ephemeral=True
            )
            return
        await self.cog.publish_embed(
            interaction,
            title=(self.title_input.value or "").strip(),
            description=self.description_input.value.strip(),
            color=color,
            footer=(self.footer_input.value or "").strip(),
        )


class Embeds(commands.Cog):
    """Lets trusted members compose polished embeds without touching code."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @property
    def cfg(self) -> dict[str, Any]:
        return self.bot.store.get_module("embeds")  # type: ignore[attr-defined]

    def _allowed_role_ids(self, guild: discord.Guild) -> set[int]:
        ids: set[int] = set()
        for value in self.cfg.get("allowed_roles", []):
            role = resolve_role(guild, value)
            if role is not None:
                ids.add(role.id)
        return ids

    def _is_allowed(self, member: discord.Member) -> bool:
        if member.guild_permissions.administrator:
            return True
        allowed = self._allowed_role_ids(member.guild)
        if allowed:
            return bool({role.id for role in member.roles} & allowed)
        return member.guild_permissions.manage_messages

    def build_embed(self, title: str, description: str, color: str, footer: str) -> discord.Embed:
        embed = discord.Embed(
            title=truncate(title, 256) or None,
            description=truncate(description, 4096),
            color=color_from_hex(color, 0xC8F56A),
        )
        if footer:
            embed.set_footer(text=truncate(footer, 2048))
        embed.timestamp = discord.utils.utcnow()
        return embed

    @app_commands.command(name="embed", description="Compose and post a custom embed in this channel.")
    @app_commands.guild_only()
    async def embed_command(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        if guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("Embeds only work inside a server.", ephemeral=True)
            return
        if not self.cfg.get("enabled") or not is_primary(self.bot, guild):
            await interaction.response.send_message("The Embeds module is currently disabled.", ephemeral=True)
            return
        if not self._is_allowed(interaction.user):
            await interaction.response.send_message(
                "You don't have a role that can use `/embed` here.", ephemeral=True
            )
            return
        await interaction.response.send_modal(EmbedModal(self, self.cfg))

    async def publish_embed(
        self, interaction: discord.Interaction, *, title: str, description: str, color: str, footer: str
    ) -> None:
        cfg = self.cfg
        guild = interaction.guild
        channel = interaction.channel
        if guild is None or channel is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("Embeds only work inside a server channel.", ephemeral=True)
            return
        if not cfg.get("enabled") or not is_primary(self.bot, guild):
            await interaction.response.send_message("The Embeds module is currently disabled.", ephemeral=True)
            return
        if not self._is_allowed(interaction.user):
            await interaction.response.send_message("You don't have a role that can use `/embed` here.", ephemeral=True)
            return
        lowered = description.lower()
        if ("@everyone" in lowered or "@here" in lowered) and not cfg.get("allow_everyone", False):
            await interaction.response.send_message(
                "Mass mentions are disabled for embeds on this server. Remove `@everyone` or `@here` and try again.",
                ephemeral=True,
            )
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        embed = self.build_embed(title, description, color, footer)
        allowed_mentions = discord.AllowedMentions(
            everyone=bool(cfg.get("allow_everyone", False)), roles=False, users=True
        )
        sent = await safe_send(channel, embed=embed, allowed_mentions=allowed_mentions)
        if sent is None:
            await interaction.followup.send(
                "I couldn't post the embed here. Check that I can send messages and embed links in this channel.",
                ephemeral=True,
            )
            return
        await interaction.followup.send(f"Embed posted in {channel.mention}.", ephemeral=True)
        record_activity(
            self.bot,
            "embed",
            "Embed posted",
            f"“{title or 'Untitled embed'}” shared in #{getattr(channel, 'name', 'channel')} by @{interaction.user.display_name}.",
        )

    async def send_test_embed(self, guild: discord.Guild, draft: dict[str, Any]) -> tuple[bool, str]:
        """Used by the dashboard's 'Send test embed' action in live mode."""
        cfg = self.cfg
        channel = resolve_channel(guild, cfg.get("destination_channel"))
        if channel is None:
            return False, "I couldn't find the selected destination channel in this server. Pick one in the dashboard and try again."
        embed = self.build_embed(
            str(draft.get("title") or ""),
            str(draft.get("description") or ""),
            str(draft.get("color") or cfg.get("default_color", "#c8f56a")),
            str(draft.get("footer") or ""),
        )
        result = await safe_send(
            channel,
            embed=embed,
            allowed_mentions=discord.AllowedMentions(
                everyone=bool(cfg.get("allow_everyone", False)), roles=False, users=True
            ),
        )
        if result is None:
            return False, f"I couldn't post in #{getattr(channel, 'name', 'destination channel')}. Check my Send Messages permission."
        return True, f"Test embed sent to #{channel.name}."


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Embeds(bot))
