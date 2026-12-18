"""Leveling: XP for chatting, rank cards and reward roles."""
from __future__ import annotations

import logging
import random
import time
from typing import Any

import discord
from discord import app_commands
from discord.ext import commands

from bot.helpers import (
    color_from_hex,
    format_template,
    is_primary,
    record_activity,
    resolve_channel,
    resolve_role,
    safe_send,
)

log = logging.getLogger("kestrel.leveling")

CURVE_MULTIPLIERS = {"classic": 1.0, "fast": 0.75, "marathon": 1.5}


def xp_for_next_level(level: int, curve: str = "classic") -> int:
    """XP needed to move from ``level`` to ``level + 1``."""
    base = 5 * level * level + 50 * level + 100
    return max(25, int(round(base * CURVE_MULTIPLIERS.get(curve, 1.0) / 5.0) * 5))


def level_from_xp(total_xp: int, curve: str = "classic") -> tuple[int, int, int]:
    """Return (level, xp_into_level, xp_needed_for_next_level)."""
    level = 0
    remaining = max(0, int(total_xp))
    while level < 500:
        need = xp_for_next_level(level, curve)
        if remaining < need:
            return level, remaining, need
        remaining -= need
        level += 1
    return level, remaining, xp_for_next_level(level, curve)


class Leveling(commands.Cog):
    """Rewards members for taking part in the conversation."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._last_xp: dict[tuple[int, int], float] = {}

    @property
    def cfg(self) -> dict[str, Any]:
        return self.bot.store.get_module("leveling")  # type: ignore[attr-defined]

    @property
    def ephemeral(self) -> bool:
        return bool(self.bot.store.get_module("utility").get("ephemeral_responses", True))  # type: ignore[attr-defined]

    async def _is_command(self, message: discord.Message) -> bool:
        try:
            prefixes = await self.bot.get_prefix(message)  # type: ignore[misc]
        except Exception:  # noqa: BLE001
            return False
        if isinstance(prefixes, str):
            prefixes = [prefixes]
        content = message.content or ""
        return any(p and content.startswith(p) for p in prefixes)

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        cfg = self.cfg
        guild = message.guild
        if not cfg.get("enabled") or guild is None or not is_primary(self.bot, guild):
            return
        if message.author.bot or not isinstance(message.author, discord.Member):
            return
        if str(message.channel.id) in {str(c) for c in cfg.get("ignored_channels", [])}:
            return
        author_role_ids = {str(role.id) for role in message.author.roles}
        if author_role_ids & {str(r) for r in cfg.get("ignored_roles", [])}:
            return
        if await self._is_command(message):
            return
        now = time.monotonic()
        key = (guild.id, message.author.id)
        cooldown = max(0, int(cfg.get("cooldown_seconds", 60)))
        if now - self._last_xp.get(key, 0.0) < cooldown:
            return
        self._last_xp[key] = now

        low, high = int(cfg.get("xp_min", 15)), int(cfg.get("xp_max", 25))
        if low > high:
            low, high = high, low
        gained = random.randint(low, high)
        total_xp, _messages = await self.bot.db.add_xp(guild.id, message.author.id, gained)  # type: ignore[attr-defined]
        curve = cfg.get("level_curve", "classic")
        old_level, _, _ = level_from_xp(total_xp - gained, curve)
        new_level, _, _ = level_from_xp(total_xp, curve)
        if new_level > old_level:
            await self._handle_level_up(message.author, new_level, total_xp)

    async def _handle_level_up(self, member: discord.Member, new_level: int, total_xp: int) -> None:
        cfg = self.cfg
        guild = member.guild
        rewards_note = await self._apply_rewards(member, new_level)

        mode = cfg.get("announce_mode", "channel")
        message = format_template(
            cfg.get("level_up_message", "GG {user}, you reached level {level}!"),
            user=member.mention,
            username=member.display_name,
            server=guild.name,
            level=new_level,
            member_count=guild.member_count,
        )
        embed = discord.Embed(
            description=message,
            color=color_from_hex("#c8f56a"),
        )
        embed.set_author(name=f"{member.display_name} leveled up!", icon_url=member.display_avatar.url)
        embed.set_footer(text=f"Level {new_level} · {total_xp:,} XP")
        announced = ""
        if mode == "channel":
            channel = resolve_channel(guild, cfg.get("announce_channel"))
            if channel is not None and await safe_send(channel, embed=embed) is not None:
                announced = f"Announced in #{getattr(channel, 'name', 'channel')}"
            else:
                announced = "Announcement channel is not configured"
        elif mode == "dm":
            try:
                await member.send(embed=embed)
                announced = "Sent by DM"
            except (discord.Forbidden, discord.HTTPException):
                announced = "DMs are closed"
        else:
            announced = "Announcements are off"

        detail = f"Level {new_level} · {announced}"
        if rewards_note:
            detail += f" · {rewards_note}"
        record_activity(self.bot, "leveling", f"{member.display_name} reached level {new_level}", detail + ".")

    async def _apply_rewards(self, member: discord.Member, new_level: int) -> str:
        cfg = self.cfg
        guild = member.guild
        me = guild.me
        if me is None:
            return ""
        rewards = sorted(cfg.get("level_roles", []), key=lambda r: r["level"])
        eligible = [(entry, resolve_role(guild, entry["role_id"])) for entry in rewards if entry["level"] <= new_level]
        eligible = [(entry, role) for entry, role in eligible if role is not None and not role.managed and me.top_role.position > role.position]
        if not eligible:
            return ""
        add_roles: list[discord.Role] = []
        remove_roles: list[discord.Role] = []
        if cfg.get("stack_rewards", True):
            add_roles = [role for _, role in eligible if role not in member.roles]
        else:
            top_role = eligible[-1][1]
            if top_role not in member.roles:
                add_roles.append(top_role)
            reward_ids = {role.id for _, role in eligible}
            remove_roles = [role for role in member.roles if role.id in reward_ids and role.id != top_role.id]
        try:
            if add_roles:
                await member.add_roles(*add_roles, reason=f"Level {new_level} reward")
            if remove_roles:
                await member.remove_roles(*remove_roles, reason="Replaced by a higher level reward")
        except (discord.Forbidden, discord.HTTPException) as exc:
            log.warning("Could not update level rewards for %s: %s", member.id, exc)
            return "Level reward could not be applied"
        names = ", ".join(f"@{role.name}" for role in add_roles)
        return f"Reward {names} assigned" if names else ""

    # ------------------------------------------------------------- commands
    @commands.hybrid_command(name="rank", description="Show your (or another member's) level card.")
    @commands.guild_only()
    @app_commands.describe(member="Whose rank to show (defaults to you)")
    async def rank(self, ctx: commands.Context, member: discord.Member | None = None) -> None:
        if not self.cfg.get("enabled") or ctx.guild is None:
            return
        target = member or ctx.author
        row = await self.bot.db.get_level_row(ctx.guild.id, target.id)  # type: ignore[attr-defined]
        total_xp = int(row["xp"]) if row else 0
        messages = int(row["messages"]) if row else 0
        curve = self.cfg.get("level_curve", "classic")
        level, into, need = level_from_xp(total_xp, curve)
        rank = await self.bot.db.get_rank(ctx.guild.id, total_xp) if row else 0  # type: ignore[attr-defined]
        filled = max(0, min(10, round(into / need * 10))) if need else 10
        bar = "█" * filled + "░" * (10 - filled)
        embed = discord.Embed(
            title=f"{getattr(target, 'display_name', str(target))}'s rank",
            color=color_from_hex("#c8f56a"),
        )
        embed.set_thumbnail(url=target.display_avatar.url)
        embed.add_field(name="Level", value=f"**{level}**", inline=True)
        embed.add_field(name="Rank", value=f"#{rank}" if rank else "Unranked", inline=True)
        embed.add_field(name="Messages", value=f"{messages:,}", inline=True)
        embed.add_field(name="Progress", value=f"`{bar}` {into:,} / {need:,} XP", inline=False)
        embed.set_footer(text=f"{total_xp:,} total XP")
        await ctx.send(embed=embed, ephemeral=self.ephemeral)

    @commands.hybrid_command(name="leaderboard", description="See the most active members in this server.")
    @commands.guild_only()
    async def leaderboard(self, ctx: commands.Context) -> None:
        if not self.cfg.get("enabled") or ctx.guild is None:
            return
        rows = await self.bot.db.get_leaderboard(ctx.guild.id, 10)  # type: ignore[attr-defined]
        curve = self.cfg.get("level_curve", "classic")
        embed = discord.Embed(title="XP Leaderboard", color=color_from_hex("#c8f56a"))
        if not rows:
            embed.description = "Nobody has earned XP yet. Start chatting to claim the top spot!"
        else:
            lines: list[str] = []
            for index, row in enumerate(rows, start=1):
                member = ctx.guild.get_member(int(row["user_id"]))
                name = member.display_name if member else f"Member {row['user_id']}"
                level, _, _ = level_from_xp(int(row["xp"]), curve)
                medal = {1: "🥇", 2: "🥈", 3: "🥉"}.get(index, f"`{index:>2}.`")
                lines.append(f"{medal} **{name}** — Level {level} · {int(row['xp']):,} XP")
            embed.description = "\n".join(lines)
        await ctx.send(embed=embed, ephemeral=self.ephemeral)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Leveling(bot))
