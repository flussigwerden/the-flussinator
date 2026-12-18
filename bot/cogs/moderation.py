"""Moderation commands: warnings, timeouts, kicks, bans and channel controls."""
from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

import discord
from discord import app_commands
from discord.ext import commands

from bot.helpers import (
    color_from_hex,
    is_primary,
    record_activity,
    send_log,
    truncate,
)

log = logging.getLogger("kestrel.moderation")

ROSE = "#fb7185"
AMBER = "#fbbf24"
TEAL = "#5eead4"


class Moderation(commands.Cog):
    """Keep the server calm and the audit trail clean."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @property
    def cfg(self) -> dict[str, Any]:
        return self.bot.store.get_module("moderation")  # type: ignore[attr-defined]

    @property
    def ephemeral(self) -> bool:
        return bool(self.bot.store.get_module("utility").get("ephemeral_responses", True))  # type: ignore[attr-defined]

    # ------------------------------------------------------------- helpers
    async def _respond(self, ctx: commands.Context, **kwargs: Any) -> Any:
        return await ctx.send(ephemeral=self.ephemeral, **kwargs)

    async def _cleanup_invocation(self, ctx: commands.Context) -> None:
        if self.cfg.get("delete_command") and ctx.interaction is None and ctx.message is not None:
            try:
                await ctx.message.delete()
            except (discord.Forbidden, discord.HTTPException):
                pass

    def _reason(self, reason: str | None) -> str | None:
        text = (reason or "").strip()
        if not text:
            if self.cfg.get("require_reason"):
                return None
            return "No reason provided"
        return truncate(text, 400)

    def _hierarchy_error(self, ctx: commands.Context, target: discord.Member) -> str | None:
        guild = ctx.guild
        author = ctx.author
        if guild is None or not isinstance(author, discord.Member):
            return "This only works inside a server."
        if target.id == author.id:
            return "You can't use that on yourself."
        if target.id == guild.owner_id:
            return "The server owner can't be moderated."
        me = guild.me
        if me is None or target.top_role.position >= me.top_role.position:
            return f"I need a role higher than {target.top_role.mention} to do that."
        if author.id != guild.owner_id and author.top_role.position <= target.top_role.position:
            return "You can only moderate members whose highest role is below yours."
        return None

    async def _dm(self, member: discord.Member, guild: discord.Guild, text: str) -> None:
        if not self.cfg.get("dm_on_action"):
            return
        try:
            await member.send(text)
        except (discord.Forbidden, discord.HTTPException):
            pass

    async def _log(self, guild: discord.Guild, embed: discord.Embed) -> None:
        embed.timestamp = discord.utils.utcnow()
        embed.set_footer(text="THE FLUSSINATOR Moderation")
        await send_log(self.bot, guild, "moderation", "log_channel", embed)

    def _active(self, ctx: commands.Context) -> bool:
        return bool(self.cfg.get("enabled")) and is_primary(self.bot, ctx.guild)

    async def _error(self, ctx: commands.Context, message: str) -> None:
        embed = discord.Embed(title="Couldn't do that", description=message, color=color_from_hex(ROSE))
        await self._respond(ctx, embed=embed)

    # ------------------------------------------------------------ warnings
    @commands.hybrid_command(name="warn", description="Warn a member and log the reason.")
    @commands.guild_only()
    @commands.has_permissions(moderate_members=True)
    @app_commands.describe(member="The member to warn", reason="Why they are being warned")
    async def warn(
        self, ctx: commands.Context, member: discord.Member, reason: str | None = None
    ) -> None:
        if not self._active(ctx) or ctx.guild is None:
            return
        problem = self._hierarchy_error(ctx, member)
        if problem:
            await self._error(ctx, problem)
            return
        clean_reason = self._reason(reason)
        if clean_reason is None:
            await self._error(ctx, "A reason is required for moderation actions on this server.")
            return

        count = await self.bot.db.add_warning(ctx.guild.id, member.id, ctx.author.id, clean_reason)  # type: ignore[attr-defined]
        await self._cleanup_invocation(ctx)

        embed = discord.Embed(
            title="Warning issued",
            description=f"{member.mention} has been warned. **{count}** warning{'s' if count != 1 else ''} on record.",
            color=color_from_hex(AMBER),
        )
        embed.add_field(name="Reason", value=truncate(clean_reason, 1024), inline=False)
        await self._respond(ctx, embed=embed)

        log_embed = discord.Embed(title="Member warned", color=color_from_hex(AMBER))
        log_embed.add_field(name="Member", value=f"{member.mention} (`{member.id}`)", inline=True)
        log_embed.add_field(name="Warnings", value=str(count), inline=True)
        log_embed.add_field(name="Moderator", value=ctx.author.mention, inline=True)
        log_embed.add_field(name="Reason", value=truncate(clean_reason, 1024), inline=False)
        await self._log(ctx.guild, log_embed)

        await self._dm(
            member,
            ctx.guild,
            f"You received a warning in **{ctx.guild.name}**.\nReason: {clean_reason}",
        )
        record_activity(
            self.bot,
            "moderation",
            f"Warning issued to @{member.display_name}",
            f"Reason: {clean_reason} · warning {count} on record.",
            action=True,
        )
        await self._apply_escalation(ctx, member, count, clean_reason)

    async def _apply_escalation(
        self, ctx: commands.Context, member: discord.Member, count: int, reason: str
    ) -> None:
        thresholds = sorted(self.cfg.get("warn_thresholds", []), key=lambda t: t["warns"])
        rule = next((t for t in thresholds if t["warns"] == count), None)
        if rule is None or ctx.guild is None:
            return
        action = rule["action"]
        detail = f"Reached {count} warnings ({action.replace('_', ' ')})."
        try:
            if action == "timeout":
                minutes = int(rule.get("duration_minutes") or 60)
                await member.timeout(timedelta(minutes=minutes), reason=detail)
                title, color = "Auto-timeout from warnings", AMBER
                field_value = f"{minutes} minutes"
            elif action == "kick":
                await member.kick(reason=detail)
                title, color = "Auto-kick from warnings", ROSE
                field_value = "Removed from server"
            else:
                await member.ban(reason=detail, delete_message_days=0)
                title, color = "Auto-ban from warnings", ROSE
                field_value = "Banned from server"
        except (discord.Forbidden, discord.HTTPException) as exc:
            await self._log(
                ctx.guild,
                discord.Embed(
                    title="Escalation failed",
                    description=f"Could not apply **{action}** to {member.mention} after {count} warnings: {exc}",
                    color=color_from_hex(ROSE),
                ),
            )
            return

        log_embed = discord.Embed(title=title, color=color_from_hex(color))
        log_embed.add_field(name="Member", value=f"{member.mention} (`{member.id}`)", inline=True)
        log_embed.add_field(name="Result", value=field_value, inline=True)
        log_embed.add_field(name="Warnings", value=str(count), inline=True)
        log_embed.add_field(name="Last reason", value=truncate(reason, 1024), inline=False)
        await self._log(ctx.guild, log_embed)
        record_activity(
            self.bot,
            "moderation",
            f"Auto-{action} applied to @{member.display_name}",
            detail,
            action=True,
        )

    @commands.hybrid_command(name="warnings", description="List a member's active warnings.")
    @commands.guild_only()
    @commands.has_permissions(moderate_members=True)
    @app_commands.describe(member="Whose warnings to list")
    async def warnings(self, ctx: commands.Context, member: discord.Member) -> None:
        if not self._active(ctx) or ctx.guild is None:
            return
        rows = await self.bot.db.list_warnings(ctx.guild.id, member.id)  # type: ignore[attr-defined]
        embed = discord.Embed(
            title=f"Warnings for {member.display_name}",
            description=f"**{len(rows)}** warning{'s' if len(rows) != 1 else ''} on record.",
            color=color_from_hex(AMBER),
        )
        for row in rows[:8]:
            created = discord.utils.parse_time(row["created_at"]) if row["created_at"] else None
            when = discord.utils.format_dt(created, "R") if created else "Unknown time"
            embed.add_field(
                name=f"#{row['id']} · {when}",
                value=truncate(row["reason"], 300),
                inline=False,
            )
        if not rows:
            embed.description = "Clean slate — no warnings on record."
        await self._respond(ctx, embed=embed)

    @commands.hybrid_command(name="clearwarnings", description="Clear all warnings for a member.")
    @commands.guild_only()
    @commands.has_permissions(moderate_members=True)
    @app_commands.describe(member="Whose warnings to clear")
    async def clearwarnings(self, ctx: commands.Context, member: discord.Member) -> None:
        if not self._active(ctx) or ctx.guild is None:
            return
        removed = await self.bot.db.clear_warnings(ctx.guild.id, member.id)  # type: ignore[attr-defined]
        await self._cleanup_invocation(ctx)
        embed = discord.Embed(
            title="Warnings cleared",
            description=f"Removed **{removed}** warning{'s' if removed != 1 else ''} from {member.mention}.",
            color=color_from_hex(TEAL),
        )
        await self._respond(ctx, embed=embed)
        if ctx.guild:
            log_embed = discord.Embed(title="Warnings cleared", color=color_from_hex(TEAL))
            log_embed.add_field(name="Member", value=member.mention, inline=True)
            log_embed.add_field(name="Moderator", value=ctx.author.mention, inline=True)
            log_embed.add_field(name="Removed", value=str(removed), inline=True)
            await self._log(ctx.guild, log_embed)

    # ------------------------------------------------------------- timeout
    @commands.hybrid_command(name="timeout", description="Temporarily mute a member.")
    @commands.guild_only()
    @commands.has_permissions(moderate_members=True)
    @app_commands.describe(member="The member to time out", minutes="Duration in minutes (max 40320)", reason="Why")
    async def timeout(
        self,
        ctx: commands.Context,
        member: discord.Member,
        minutes: int,
        reason: str | None = None,
    ) -> None:
        if not self._active(ctx) or ctx.guild is None:
            return
        problem = self._hierarchy_error(ctx, member)
        if problem:
            await self._error(ctx, problem)
            return
        if not 1 <= minutes <= 40320:
            await self._error(ctx, "Minutes must be between 1 and 40,320 (28 days).")
            return
        clean_reason = self._reason(reason)
        if clean_reason is None:
            await self._error(ctx, "A reason is required for moderation actions on this server.")
            return
        try:
            await member.timeout(timedelta(minutes=minutes), reason=clean_reason)
        except discord.Forbidden:
            await self._error(ctx, "Discord didn't let me time out that member. Check my role position and permissions.")
            return
        await self._cleanup_invocation(ctx)
        embed = discord.Embed(
            title="Member timed out",
            description=f"{member.mention} is muted for **{minutes} minute{'s' if minutes != 1 else ''}**.",
            color=color_from_hex(AMBER),
        )
        embed.add_field(name="Reason", value=truncate(clean_reason, 1024), inline=False)
        await self._respond(ctx, embed=embed)
        log_embed = discord.Embed(title="Member timed out", color=color_from_hex(AMBER))
        log_embed.add_field(name="Member", value=f"{member.mention} (`{member.id}`)", inline=True)
        log_embed.add_field(name="Duration", value=f"{minutes} minutes", inline=True)
        log_embed.add_field(name="Moderator", value=ctx.author.mention, inline=True)
        log_embed.add_field(name="Reason", value=truncate(clean_reason, 1024), inline=False)
        await self._log(ctx.guild, log_embed)
        await self._dm(member, ctx.guild, f"You were timed out in **{ctx.guild.name}** for {minutes} minutes.\nReason: {clean_reason}")
        record_activity(
            self.bot,
            "moderation",
            f"Time-out issued to @{member.display_name}",
            f"Reason: {clean_reason} · {minutes} minutes.",
            action=True,
        )

    # ---------------------------------------------------------- kick / ban
    @commands.hybrid_command(name="kick", description="Remove a member from the server.")
    @commands.guild_only()
    @commands.has_permissions(kick_members=True)
    @app_commands.describe(member="The member to kick", reason="Why they are being kicked")
    async def kick(self, ctx: commands.Context, member: discord.Member, reason: str | None = None) -> None:
        if not self._active(ctx) or ctx.guild is None:
            return
        problem = self._hierarchy_error(ctx, member)
        if problem:
            await self._error(ctx, problem)
            return
        clean_reason = self._reason(reason)
        if clean_reason is None:
            await self._error(ctx, "A reason is required for moderation actions on this server.")
            return
        await self._dm(member, ctx.guild, f"You were removed from **{ctx.guild.name}**.\nReason: {clean_reason}")
        try:
            await member.kick(reason=clean_reason)
        except discord.Forbidden:
            await self._error(ctx, "Discord didn't let me kick that member. Check my role position and permissions.")
            return
        await self._cleanup_invocation(ctx)
        embed = discord.Embed(
            title="Member kicked",
            description=f"**{member}** was removed from the server.",
            color=color_from_hex(ROSE),
        )
        embed.add_field(name="Reason", value=truncate(clean_reason, 1024), inline=False)
        await self._respond(ctx, embed=embed)
        log_embed = discord.Embed(title="Member kicked", color=color_from_hex(ROSE))
        log_embed.add_field(name="Member", value=f"{member} (`{member.id}`)", inline=True)
        log_embed.add_field(name="Moderator", value=ctx.author.mention, inline=True)
        log_embed.add_field(name="Reason", value=truncate(clean_reason, 1024), inline=False)
        await self._log(ctx.guild, log_embed)
        record_activity(
            self.bot,
            "moderation",
            f"@{member.display_name} was kicked",
            f"Reason: {clean_reason}.",
            action=True,
        )

    @commands.hybrid_command(name="ban", description="Ban a member from the server.")
    @commands.guild_only()
    @commands.has_permissions(ban_members=True)
    @app_commands.describe(member="The member to ban", reason="Why they are being banned")
    async def ban(self, ctx: commands.Context, member: discord.Member, reason: str | None = None) -> None:
        if not self._active(ctx) or ctx.guild is None:
            return
        problem = self._hierarchy_error(ctx, member)
        if problem:
            await self._error(ctx, problem)
            return
        clean_reason = self._reason(reason)
        if clean_reason is None:
            await self._error(ctx, "A reason is required for moderation actions on this server.")
            return
        await self._dm(member, ctx.guild, f"You were banned from **{ctx.guild.name}**.\nReason: {clean_reason}")
        try:
            await member.ban(reason=clean_reason, delete_message_days=0)
        except discord.Forbidden:
            await self._error(ctx, "Discord didn't let me ban that member. Check my role position and permissions.")
            return
        await self._cleanup_invocation(ctx)
        embed = discord.Embed(
            title="Member banned",
            description=f"**{member}** was banned from the server.",
            color=color_from_hex(ROSE),
        )
        embed.add_field(name="Reason", value=truncate(clean_reason, 1024), inline=False)
        await self._respond(ctx, embed=embed)
        log_embed = discord.Embed(title="Member banned", color=color_from_hex(ROSE))
        log_embed.add_field(name="Member", value=f"{member} (`{member.id}`)", inline=True)
        log_embed.add_field(name="Moderator", value=ctx.author.mention, inline=True)
        log_embed.add_field(name="Reason", value=truncate(clean_reason, 1024), inline=False)
        await self._log(ctx.guild, log_embed)
        record_activity(
            self.bot,
            "moderation",
            f"@{member.display_name} was banned",
            f"Reason: {clean_reason}.",
            action=True,
        )

    # ------------------------------------------------------ channel controls
    @commands.hybrid_command(name="clear", description="Bulk delete recent messages in this channel.")
    @commands.guild_only()
    @commands.has_permissions(manage_messages=True)
    @app_commands.describe(amount="How many messages to delete (1-100)")
    async def clear(self, ctx: commands.Context, amount: int) -> None:
        if not self._active(ctx) or ctx.guild is None:
            return
        if not 1 <= amount <= 100:
            await self._error(ctx, "Choose an amount between 1 and 100.")
            return
        channel = ctx.channel
        if not isinstance(channel, discord.TextChannel):
            await self._error(ctx, "Bulk delete only works in regular text channels.")
            return
        limit = amount if ctx.interaction is not None else amount + 1
        try:
            deleted = await channel.purge(limit=min(limit, 100), bulk=True, reason=f"Cleared by {ctx.author}")
        except discord.Forbidden:
            await self._error(ctx, "I need **Manage Messages** to clear messages here.")
            return
        embed = discord.Embed(
            title="Channel cleaned",
            description=f"Deleted **{len(deleted)}** message{'s' if len(deleted) != 1 else ''}.",
            color=color_from_hex(TEAL),
        )
        await ctx.send(embed=embed, ephemeral=self.ephemeral, delete_after=None if ctx.interaction is not None else 6)
        if ctx.guild:
            log_embed = discord.Embed(title="Messages cleared", color=color_from_hex(TEAL))
            log_embed.add_field(name="Channel", value=channel.mention, inline=True)
            log_embed.add_field(name="Deleted", value=str(len(deleted)), inline=True)
            log_embed.add_field(name="Moderator", value=ctx.author.mention, inline=True)
            await self._log(ctx.guild, log_embed)

    @commands.hybrid_command(name="slowmode", description="Set the slowmode delay for a channel.")
    @commands.guild_only()
    @commands.has_permissions(manage_channels=True)
    @app_commands.describe(seconds="Delay in seconds (0 disables slowmode, max 21600)", channel="Channel to update")
    async def slowmode(
        self,
        ctx: commands.Context,
        seconds: int,
        channel: discord.TextChannel | None = None,
    ) -> None:
        if not self._active(ctx) or ctx.guild is None:
            return
        if not 0 <= seconds <= 21600:
            await self._error(ctx, "Slowmode must be between 0 and 21,600 seconds.")
            return
        target = channel or ctx.channel
        if not isinstance(target, discord.TextChannel):
            await self._error(ctx, "Slowmode only works in regular text channels.")
            return
        try:
            await target.edit(slowmode_delay=seconds, reason=f"Set by {ctx.author}")
        except discord.Forbidden:
            await self._error(ctx, "I need **Manage Channels** to change slowmode.")
            return
        embed = discord.Embed(
            title="Slowmode updated",
            description=(
                f"Slowmode is now **{seconds} seconds** in {target.mention}."
                if seconds
                else f"Slowmode is now **off** in {target.mention}."
            ),
            color=color_from_hex(TEAL),
        )
        await self._respond(ctx, embed=embed)

    async def _set_locked(self, ctx: commands.Context, channel: discord.TextChannel | None, locked: bool) -> None:
        if not self._active(ctx) or ctx.guild is None:
            return
        target = channel or ctx.channel
        if not isinstance(target, discord.TextChannel):
            await self._error(ctx, "Locking only works in regular text channels.")
            return
        try:
            await target.set_permissions(
                ctx.guild.default_role,
                send_messages=False if locked else None,
                reason=f"{'Locked' if locked else 'Unlocked'} by {ctx.author}",
            )
        except discord.Forbidden:
            await self._error(ctx, "I need **Manage Channels** to lock or unlock this channel.")
            return
        embed = discord.Embed(
            title="Channel locked" if locked else "Channel unlocked",
            description=(
                f"{target.mention} is now read-only for @everyone."
                if locked
                else f"{target.mention} is open for conversation again."
            ),
            color=color_from_hex(ROSE if locked else TEAL),
        )
        await self._respond(ctx, embed=embed)
        record_activity(
            self.bot,
            "moderation",
            f"#{target.name} {'locked' if locked else 'unlocked'}",
            f"Updated by @{getattr(ctx.author, 'display_name', 'a moderator')}.",
        )

    @commands.hybrid_command(name="lock", description="Make a channel read-only for @everyone.")
    @commands.guild_only()
    @commands.has_permissions(manage_channels=True)
    @app_commands.describe(channel="Channel to lock (defaults to this channel)")
    async def lock(self, ctx: commands.Context, channel: discord.TextChannel | None = None) -> None:
        await self._set_locked(ctx, channel, True)

    @commands.hybrid_command(name="unlock", description="Let @everyone send messages in a channel again.")
    @commands.guild_only()
    @commands.has_permissions(manage_channels=True)
    @app_commands.describe(channel="Channel to unlock (defaults to this channel)")
    async def unlock(self, ctx: commands.Context, channel: discord.TextChannel | None = None) -> None:
        await self._set_locked(ctx, channel, False)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Moderation(bot))
