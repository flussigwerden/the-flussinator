"""Reaction roles and self-assignable roles."""
from __future__ import annotations

import logging
from typing import Any

import discord
from discord import app_commands
from discord.ext import commands

from bot.helpers import (
    color_from_hex,
    is_primary,
    parse_id,
    record_activity,
    resolve_role,
)

log = logging.getLogger("kestrel.roles")


def _emoji_matches(configured: str, emoji: discord.PartialEmoji) -> bool:
    wanted = (configured or "").strip()
    if not wanted:
        return False
    if wanted == str(emoji) or wanted == emoji.name:
        return True
    if emoji.id is not None and str(emoji.id) in wanted:
        return True
    return False


class Roles(commands.Cog):
    """Reaction roles plus a small self-service role command."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @property
    def cfg(self) -> dict[str, Any]:
        return self.bot.store.get_module("roles")  # type: ignore[attr-defined]

    @property
    def ephemeral(self) -> bool:
        return bool(self.bot.store.get_module("utility").get("ephemeral_responses", True))  # type: ignore[attr-defined]

    def _rules_for_message(self, message_id: int) -> list[dict[str, Any]]:
        return [
            rule
            for rule in self.cfg.get("reaction_roles", [])
            if str(rule.get("message_id")) == str(message_id)
        ]

    def _can_assign(self, guild: discord.Guild, role: discord.Role) -> bool:
        me = guild.me
        return (
            not role.is_default()
            and not role.managed
            and me is not None
            and me.top_role.position > role.position
        )

    async def _apply_reaction(self, payload: discord.RawReactionActionEvent, adding: bool) -> None:
        if not self.cfg.get("enabled") or payload.guild_id is None:
            return
        rules = self._rules_for_message(payload.message_id)
        if not rules:
            return
        guild = self.bot.get_guild(payload.guild_id)
        if guild is None or not is_primary(self.bot, guild):
            return
        if guild.me is None:
            return
        member = guild.get_member(payload.user_id)
        if member is None:
            try:
                member = await guild.fetch_member(payload.user_id)
            except (discord.NotFound, discord.HTTPException):
                return
        if member.bot:
            return

        matching = [rule for rule in rules if _emoji_matches(rule.get("emoji", ""), payload.emoji)]
        if not matching:
            return

        mode = self.cfg.get("reaction_mode", "toggle")
        for rule in matching:
            role = resolve_role(guild, rule.get("role_id"))
            if role is None or not self._can_assign(guild, role):
                log.info("Reaction role %s is missing or above my top role", rule.get("role_id"))
                continue
            if adding:
                if mode == "unique":
                    for other in rules:
                        if other is rule:
                            continue
                        other_role = resolve_role(guild, other.get("role_id"))
                        if other_role is not None and other_role in member.roles:
                            try:
                                await member.remove_roles(other_role, reason="Reaction role (unique mode)")
                            except (discord.Forbidden, discord.HTTPException):
                                pass
                if role not in member.roles:
                    try:
                        await member.add_roles(role, reason=f"Reaction role: {rule.get('label', role.name)}")
                    except (discord.Forbidden, discord.HTTPException):
                        log.warning("Could not add role %s to %s", role.id, member.id)
                        continue
                    if self.cfg.get("dm_on_role"):
                        try:
                            await member.send(f"You picked up the **{role.name}** role in **{guild.name}**. ✨")
                        except (discord.Forbidden, discord.HTTPException):
                            pass
                    record_activity(
                        self.bot,
                        "role",
                        "Reaction role added",
                        f"@{member.display_name} picked up the {role.name} role from #{getattr(guild.get_channel(payload.channel_id), 'name', 'roles')}.",
                    )
            elif mode in {"toggle", "unique"}:
                if role in member.roles:
                    try:
                        await member.remove_roles(role, reason="Reaction role removed")
                    except (discord.Forbidden, discord.HTTPException):
                        log.warning("Could not remove role %s from %s", role.id, member.id)

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent) -> None:
        await self._apply_reaction(payload, adding=True)

    @commands.Cog.listener()
    async def on_raw_reaction_remove(self, payload: discord.RawReactionActionEvent) -> None:
        await self._apply_reaction(payload, adding=False)

    # ---------------------------------------------------------- role command
    @commands.hybrid_group(
        name="role",
        description="Manage self-assignable roles.",
        invoke_without_command=True,
    )
    @commands.guild_only()
    async def role(self, ctx: commands.Context) -> None:
        await self._list_assignable(ctx)

    async def _list_assignable(self, ctx: commands.Context) -> None:
        if not self.cfg.get("enabled") or ctx.guild is None:
            return
        roles = [
            role
            for value in self.cfg.get("assignable_roles", [])
            if (role := resolve_role(ctx.guild, value)) is not None
        ]
        embed = discord.Embed(
            title="Self-assignable roles",
            description=(
                "\n".join(f"• {role.mention}" for role in roles)
                if roles
                else "No self-assignable roles are configured yet. Add some in the THE FLUSSINATOR dashboard."
            ),
            color=color_from_hex("#c8f56a"),
        )
        embed.set_footer(text="Use /role add or /role remove")
        await ctx.send(embed=embed, ephemeral=self.ephemeral)

    @role.command(name="list", description="Show the roles you can assign yourself.")
    @commands.guild_only()
    async def role_list(self, ctx: commands.Context) -> None:
        await self._list_assignable(ctx)

    @role.command(name="add", description="Give yourself an assignable role.")
    @commands.guild_only()
    @app_commands.describe(role="The role you want")
    async def role_add(self, ctx: commands.Context, role: discord.Role) -> None:
        if not self.cfg.get("enabled") or ctx.guild is None or not isinstance(ctx.author, discord.Member):
            return
        if str(role.id) not in {str(r) for r in self.cfg.get("assignable_roles", [])}:
            embed = discord.Embed(
                title="Not self-assignable",
                description=f"{role.mention} isn't on the self-assignable list. Try `/role list` to see what's available.",
                color=color_from_hex("#fb7185"),
            )
            await ctx.send(embed=embed, ephemeral=self.ephemeral)
            return
        if not self._can_assign(ctx.guild, role):
            embed = discord.Embed(
                title="Can't assign that role",
                description="That role is managed by an integration or sits above my highest role.",
                color=color_from_hex("#fb7185"),
            )
            await ctx.send(embed=embed, ephemeral=self.ephemeral)
            return
        if role in ctx.author.roles:
            await ctx.send(f"You already have {role.mention}.", ephemeral=self.ephemeral)
            return
        try:
            await ctx.author.add_roles(role, reason="Self-assigned role")
        except discord.Forbidden:
            await ctx.send("I don't have permission to assign that role.", ephemeral=self.ephemeral)
            return
        embed = discord.Embed(
            title="Role added",
            description=f"You now have {role.mention}. Looking sharp. ✨",
            color=color_from_hex("#c8f56a"),
        )
        await ctx.send(embed=embed, ephemeral=self.ephemeral)
        record_activity(
            self.bot,
            "role",
            "Self-assigned role",
            f"@{ctx.author.display_name} added the {role.name} role.",
        )

    @role.command(name="remove", description="Remove one of your self-assignable roles.")
    @commands.guild_only()
    @app_commands.describe(role="The role you want to drop")
    async def role_remove(self, ctx: commands.Context, role: discord.Role) -> None:
        if not self.cfg.get("enabled") or ctx.guild is None or not isinstance(ctx.author, discord.Member):
            return
        if str(role.id) not in {str(r) for r in self.cfg.get("assignable_roles", [])}:
            embed = discord.Embed(
                title="Not self-assignable",
                description=f"{role.mention} can only be changed by moderators.",
                color=color_from_hex("#fb7185"),
            )
            await ctx.send(embed=embed, ephemeral=self.ephemeral)
            return
        if role not in ctx.author.roles:
            await ctx.send(f"You don't have {role.mention}.", ephemeral=self.ephemeral)
            return
        try:
            await ctx.author.remove_roles(role, reason="Self-removed role")
        except discord.Forbidden:
            await ctx.send("I don't have permission to remove that role.", ephemeral=self.ephemeral)
            return
        embed = discord.Embed(
            title="Role removed",
            description=f"Removed {role.mention} from your roles.",
            color=color_from_hex("#c8f56a"),
        )
        await ctx.send(embed=embed, ephemeral=self.ephemeral)
        record_activity(
            self.bot,
            "role",
            "Self-assigned role removed",
            f"@{ctx.author.display_name} dropped the {role.name} role.",
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Roles(bot))
