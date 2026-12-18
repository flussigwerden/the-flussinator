"""Built-in informational and utility commands."""
from __future__ import annotations

import platform
import time
from typing import Any

import discord
from discord import app_commands
from discord.ext import commands

from bot import __version__
from bot.helpers import color_from_hex, format_template


def _enabled_commands(bot: commands.Bot) -> list[tuple[str, str]]:
    store = bot.store  # type: ignore[attr-defined]
    rows: list[tuple[str, str]] = [
        ("/help", "Command overview"),
        ("/ping", "Check latency"),
        ("/botinfo", "About THE FLUSSINATOR."),
        ("/serverinfo", "Server details"),
        ("/userinfo", "Member details"),
        ("/avatar", "Show an avatar"),
    ]
    if store.get_module("moderation")["enabled"]:
        rows += [
            ("/warn, /warnings", "Warn and review members"),
            ("/timeout, /kick, /ban", "Moderate members"),
            ("/clear, /slowmode, /lock", "Manage channels"),
        ]
    if store.get_module("leveling")["enabled"]:
        rows += [("/rank", "Your level card"), ("/leaderboard", "Top members")]
    if store.get_module("roles")["enabled"]:
        rows += [("/role add | remove", "Self-assignable roles")]
    if store.get_module("tickets")["enabled"]:
        rows += [("/ticket-panel", "Post the support panel")]
    if store.get_module("embeds")["enabled"]:
        rows += [("/embed", "Compose a custom embed")]
    return rows


class Utility(commands.Cog):
    """Info and quality-of-life commands."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @property
    def cfg(self) -> dict[str, Any]:
        return self.bot.store.get_module("utility")  # type: ignore[attr-defined]

    def _ephemeral(self) -> bool:
        return bool(self.cfg.get("ephemeral_responses", True))

    async def _send(self, ctx: commands.Context, **kwargs: Any) -> Any:
        if self.cfg.get("delete_invocation") and ctx.interaction is None:
            try:
                await ctx.message.delete()
            except (discord.Forbidden, discord.HTTPException, AttributeError):
                pass
        return await ctx.send(ephemeral=self._ephemeral(), **kwargs)

    # ------------------------------------------------------------- commands
    @commands.hybrid_command(name="ping", description="Check THE FLUSSINATOR's latency.")
    async def ping(self, ctx: commands.Context) -> None:
        if not self.cfg.get("enabled", True):
            return
        latency = round(self.bot.latency * 1000)
        embed = discord.Embed(
            title="🏓 Pong!",
            description=f"Gateway latency: **{latency} ms**\nWebSocket: {'connected' if self.bot.is_ws_ratelimited() is False else 'rate limited'}",
            color=color_from_hex("#c8f56a"),
        )
        await self._send(ctx, embed=embed)

    @commands.hybrid_command(name="help", description="See everything THE FLUSSINATOR can do.")
    async def help_command(self, ctx: commands.Context) -> None:
        if not self.cfg.get("enabled", True):
            return
        prefix = self.cfg.get("prefix", "!")
        embed = discord.Embed(
            title="THE FLUSSINATOR — command guide",
            description=format_template(
                "Prefix commands start with **{prefix}** · slash commands work anywhere.\nUse `/command` or `{prefix}command`.",
                prefix=prefix,
            ),
            color=color_from_hex("#c8f56a"),
        )
        rows = _enabled_commands(self.bot)
        half = (len(rows) + 1) // 2
        chunks = [rows[:half], rows[half:]]
        for index, chunk in enumerate(chunks):
            if not chunk:
                continue
            value = "\n".join(f"**{name}** — {desc}" for name, desc in chunk)
            embed.add_field(name="Commands" if index == 0 else "More commands", value=value[:1024], inline=False)
        embed.set_footer(text=f"THE FLUSSINATOR v{__version__} · {sum(1 for m in self.bot.store.all_modules().values() if m['enabled'])} modules active")
        if self.cfg.get("dm_help") and ctx.guild is not None:
            try:
                await ctx.author.send(embed=embed)
                await ctx.send("📬 I sent the command guide to your DMs.", ephemeral=self._ephemeral())
                return
            except discord.Forbidden:
                pass
        await self._send(ctx, embed=embed)

    @commands.hybrid_command(name="botinfo", description="Learn a little about THE FLUSSINATOR.")
    async def botinfo(self, ctx: commands.Context) -> None:
        if not self.cfg.get("enabled", True):
            return
        uptime = int(time.time() - getattr(self.bot, "boot_time", time.time()))
        days, rem = divmod(uptime, 86400)
        hours, rem = divmod(rem, 3600)
        minutes = rem // 60
        enabled = [name for name, cfg in self.bot.store.all_modules().items() if cfg["enabled"]]  # type: ignore[attr-defined]
        embed = discord.Embed(
            title="THE FLUSSINATOR.",
            description="A sharp-eyed community bot: moderation, automod, welcome, leveling, tickets and more.",
            color=color_from_hex("#c8f56a"),
        )
        embed.add_field(name="Uptime", value=f"{days}d {hours}h {minutes}m", inline=True)
        embed.add_field(name="Latency", value=f"{round(self.bot.latency * 1000)} ms", inline=True)
        embed.add_field(name="Guilds", value=str(len(self.bot.guilds)), inline=True)
        embed.add_field(name="Active modules", value=f"{len(enabled)} / {len(self.bot.store.all_modules())}" if hasattr(self.bot, "store") else "—", inline=False)  # type: ignore[attr-defined]
        embed.add_field(name="Built with", value=f"discord.py {discord.__version__} · Python {platform.python_version()}", inline=False)
        embed.set_footer(text=f"THE FLUSSINATOR v{__version__}")
        await self._send(ctx, embed=embed)

    @commands.hybrid_command(name="serverinfo", description="Show details about this server.")
    @commands.guild_only()
    async def serverinfo(self, ctx: commands.Context) -> None:
        guild = ctx.guild
        assert guild is not None
        embed = discord.Embed(title=guild.name, color=color_from_hex("#c8f56a"))
        if guild.icon:
            embed.set_thumbnail(url=guild.icon.url)
        embed.add_field(name="Owner", value=guild.owner.mention if guild.owner else "Unknown", inline=True)
        embed.add_field(name="Members", value=f"{guild.member_count:,}", inline=True)
        embed.add_field(name="Boosts", value=f"{guild.premium_subscription_count} (Tier {guild.premium_tier})", inline=True)
        embed.add_field(name="Channels", value=str(len(guild.channels)), inline=True)
        embed.add_field(name="Roles", value=str(len(guild.roles)), inline=True)
        embed.add_field(name="Created", value=discord.utils.format_dt(guild.created_at, "D"), inline=True)
        await self._send(ctx, embed=embed)

    @commands.hybrid_command(name="userinfo", description="Show details about a member.")
    @commands.guild_only()
    @app_commands.describe(member="The member to inspect (defaults to you)")
    async def userinfo(self, ctx: commands.Context, member: discord.Member | None = None) -> None:
        member = member or ctx.author  # type: ignore[assignment]
        assert ctx.guild is not None
        roles = [role.mention for role in getattr(member, "roles", []) if role.name != "@everyone"]
        embed = discord.Embed(title=str(member), color=color_from_hex("#c8f56a"))
        avatar = member.display_avatar.url
        embed.set_thumbnail(url=avatar)
        embed.add_field(name="Joined", value=discord.utils.format_dt(member.joined_at, "R") if getattr(member, "joined_at", None) else "Unknown", inline=True)
        embed.add_field(name="Registered", value=discord.utils.format_dt(member.created_at, "R"), inline=True)
        embed.add_field(name="Top role", value=getattr(member, "top_role", None).mention if getattr(member, "top_role", None) else "None", inline=True)
        embed.add_field(name="Roles", value=" ".join(roles)[:1024] if roles else "No roles", inline=False)
        await self._send(ctx, embed=embed)

    @commands.hybrid_command(name="avatar", description="Show a member's avatar.")
    @app_commands.describe(member="Whose avatar to show (defaults to you)")
    async def avatar(self, ctx: commands.Context, member: discord.Member | None = None) -> None:
        member = member or ctx.author  # type: ignore[assignment]
        embed = discord.Embed(title=f"{member.display_name}'s avatar", color=color_from_hex("#c8f56a"))
        embed.set_image(url=member.display_avatar.url)
        await self._send(ctx, embed=embed)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Utility(bot))
