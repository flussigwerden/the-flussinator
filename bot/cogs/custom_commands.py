"""Prefix-triggered custom text and embed responses."""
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
    safe_send,
    truncate,
)

log = logging.getLogger("kestrel.custom_commands")

RESERVED_NAMES = {"embed"}


class CustomCommands(commands.Cog):
    """Server-defined commands like !rules or !socials, managed in the dashboard."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @property
    def cfg(self) -> dict[str, Any]:
        return self.bot.store.get_module("custom_commands")  # type: ignore[attr-defined]

    def _reserved(self, name: str) -> bool:
        return name in RESERVED_NAMES or self.bot.get_command(name) is not None

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        cfg = self.cfg
        guild = message.guild
        if not cfg.get("enabled") or guild is None or message.author.bot:
            return
        if not isinstance(message.author, discord.Member) or not is_primary(self.bot, guild):
            return
        content = message.content or ""
        prefix = self.bot.store.get_module("utility").get("prefix", "!")  # type: ignore[attr-defined]
        if not prefix or not content.startswith(prefix):
            return
        remainder = content[len(prefix):]
        if not remainder or remainder[0].isspace():
            return
        first, _, _rest = remainder.partition(" ")
        name = first.lower()
        if self._reserved(name):
            return
        command = next((c for c in cfg.get("commands", []) if c["name"].lower() == name), None)
        if command is None:
            return

        placeholders = member_placeholders(message.author, guild)
        placeholders["member_count"] = f"{guild.member_count:,}"
        response = format_template(command["response"], **placeholders)

        if cfg.get("delete_trigger"):
            try:
                await message.delete()
            except (discord.Forbidden, discord.HTTPException):
                pass

        if command.get("embed", True):
            embed = discord.Embed(
                description=truncate(response, 4096),
                color=color_from_hex("#c8f56a"),
            )
            embed.set_footer(text=f"!{command['name']}")
            await safe_send(message.channel, embed=embed)
        else:
            await safe_send(message.channel, content=truncate(response, 2000))


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(CustomCommands(bot))
