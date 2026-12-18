"""Support tickets with a persistent button panel and private channels."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

import discord
from discord.ext import commands

from bot.helpers import (
    color_from_hex,
    is_primary,
    record_activity,
    resolve_channel,
    resolve_role,
    safe_send,
    sanitize_channel_name,
    send_log,
    truncate,
)

log = logging.getLogger("kestrel.tickets")


class OpenTicketButton(discord.ui.Button):
    def __init__(self, cog: "Tickets", label: str = "Open a ticket"):
        super().__init__(
            label=(label or "Open a ticket")[:80],
            style=discord.ButtonStyle.success,
            emoji="🎫",
            custom_id="kestrel:ticket:open",
        )
        self.cog = cog

    async def callback(self, interaction: discord.Interaction) -> None:
        await self.cog.open_ticket(interaction)


class CloseTicketButton(discord.ui.Button):
    def __init__(self, cog: "Tickets"):
        super().__init__(
            label="Close ticket",
            style=discord.ButtonStyle.secondary,
            emoji="🔒",
            custom_id="kestrel:ticket:close",
        )
        self.cog = cog

    async def callback(self, interaction: discord.Interaction) -> None:
        await self.cog.close_ticket(interaction)


def panel_view(cog: "Tickets", label: str | None = None) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(OpenTicketButton(cog, label or "Open a ticket"))
    return view


def close_view(cog: "Tickets") -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(CloseTicketButton(cog))
    return view


class Tickets(commands.Cog):
    """One-click support tickets that live in private channels."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self) -> None:
        # Register the custom IDs once so buttons keep working after restarts.
        self.bot.add_view(panel_view(self))
        self.bot.add_view(close_view(self))

    @property
    def cfg(self) -> dict[str, Any]:
        return self.bot.store.get_module("tickets")  # type: ignore[attr-defined]

    @property
    def ephemeral(self) -> bool:
        return bool(self.bot.store.get_module("utility").get("ephemeral_responses", True))  # type: ignore[attr-defined]

    def _support_roles(self, guild: discord.Guild) -> list[discord.Role]:
        roles: list[discord.Role] = []
        for value in self.cfg.get("support_roles", []):
            role = resolve_role(guild, value)
            if role is not None:
                roles.append(role)
        return roles

    def panel_embed(self, guild: discord.Guild) -> discord.Embed:
        cfg = self.cfg
        embed = discord.Embed(
            title=truncate(cfg.get("panel_title", "Need a hand?"), 256),
            description=truncate(cfg.get("panel_message", ""), 4096),
            color=color_from_hex(cfg.get("panel_color", "#c8f56a")),
        )
        embed.set_footer(text=f"{guild.name} · Support")
        return embed

    async def post_panel(
        self, guild: discord.Guild, channel: discord.abc.Messageable | None = None
    ) -> tuple[bool, str]:
        cfg = self.cfg
        if not cfg.get("enabled"):
            return False, "The Tickets module is disabled."
        target = channel or resolve_channel(guild, cfg.get("panel_channel"))
        if target is None or not hasattr(target, "send"):
            return False, "I couldn't find the selected ticket panel channel in this server. Pick one in the dashboard and try again."
        result = await safe_send(
            target,
            embed=self.panel_embed(guild),
            view=panel_view(self, cfg.get("button_label", "Open a ticket")),
        )
        if result is None:
            return False, f"I couldn't post in #{getattr(target, 'name', 'the panel channel')}. Check my Send Messages permission."
        return True, f"Support panel posted to #{getattr(target, 'name', 'the panel channel')}."

    @commands.hybrid_command(name="ticket-panel", description="Post THE FLUSSINATOR's support ticket panel.")
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def ticket_panel(self, ctx: commands.Context) -> None:
        if ctx.guild is None:
            return
        if not self.cfg.get("enabled") or not is_primary(self.bot, ctx.guild):
            return
        if ctx.interaction is not None:
            await ctx.defer(ephemeral=True)
        ok, message = await self.post_panel(ctx.guild)
        if ctx.interaction is not None:
            await ctx.send(message, ephemeral=True)
        else:
            await ctx.send(message)

    async def open_ticket(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        guild = interaction.guild
        if guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.followup.send("Tickets only work inside a server.", ephemeral=True)
            return
        cfg = self.cfg
        if not cfg.get("enabled") or not is_primary(self.bot, guild):
            await interaction.followup.send("Tickets are currently disabled here.", ephemeral=True)
            return
        if guild.me is None:
            await interaction.followup.send("I'm not fully ready yet — try again in a moment.", ephemeral=True)
            return

        user = interaction.user
        open_count = await self.bot.db.count_open_tickets(guild.id, user.id)  # type: ignore[attr-defined]
        limit = int(cfg.get("max_open_per_user", 1))
        if open_count >= limit:
            await interaction.followup.send(
                f"You already have {open_count} open ticket{'s' if open_count != 1 else ''} (limit {limit}). "
                "Please continue in your existing channel or close it first.",
                ephemeral=True,
            )
            return

        category = resolve_channel(guild, cfg.get("category_id"))
        if not isinstance(category, discord.CategoryChannel):
            await interaction.followup.send(
                "The ticket category isn't set up correctly. Please ask an administrator to pick a category in the THE FLUSSINATOR dashboard.",
                ephemeral=True,
            )
            return

        support_roles = self._support_roles(guild)
        overwrites: dict[Any, discord.PermissionOverwrite] = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            guild.me: discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                manage_channels=True,
                manage_messages=True,
                embed_links=True,
                attach_files=True,
            ),
            user: discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                attach_files=True,
                embed_links=True,
            ),
        }
        for role in support_roles:
            overwrites[role] = discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                attach_files=True,
                embed_links=True,
                manage_messages=True,
            )

        channel_name = sanitize_channel_name(f"ticket-{user.name}")
        try:
            channel = await guild.create_text_channel(
                name=channel_name,
                category=category,
                overwrites=overwrites,
                topic=f"Support ticket opened by {user} ({user.id}) · managed by THE FLUSSINATOR",
                reason=f"Ticket opened by {user}",
            )
        except discord.Forbidden:
            await interaction.followup.send(
                "I don't have permission to create ticket channels. I need **Manage Channels**.",
                ephemeral=True,
            )
            return
        except discord.HTTPException as exc:
            log.warning("Ticket channel creation failed: %s", exc)
            await interaction.followup.send("Discord rejected the ticket channel. Please try again in a moment.", ephemeral=True)
            return

        ticket_id = await self.bot.db.create_ticket(guild.id, channel.id, user.id)  # type: ignore[attr-defined]
        embed = discord.Embed(
            title=f"Ticket #{ticket_id:04d}",
            description=(
                f"Thanks for reaching out, {user.mention}. A member of the support team will be with you shortly.\n\n"
                "While you wait, describe your question in as much detail as you can."
            ),
            color=color_from_hex(cfg.get("panel_color", "#c8f56a")),
        )
        embed.set_footer(text="Use the button below when your question is answered.")
        content: str | None = None
        allowed_mentions = discord.AllowedMentions.none()
        if cfg.get("ping_support", True) and support_roles:
            content = " ".join([user.mention] + [role.mention for role in support_roles])
            allowed_mentions = discord.AllowedMentions(users=True, roles=True, everyone=False)
        elif cfg.get("ping_support", True):
            content = user.mention
            allowed_mentions = discord.AllowedMentions(users=True)
        await safe_send(channel, content=content, embed=embed, view=close_view(self), allowed_mentions=allowed_mentions)

        log_embed = discord.Embed(title="Ticket opened", color=color_from_hex("#5eead4"))
        log_embed.add_field(name="Ticket", value=f"#{ticket_id:04d} · {channel.mention}", inline=True)
        log_embed.add_field(name="Opened by", value=f"{user.mention} (`{user.id}`)", inline=True)
        log_embed.add_field(name="Support roles", value=len(support_roles), inline=True)
        log_embed.timestamp = discord.utils.utcnow()
        log_embed.set_footer(text="THE FLUSSINATOR Tickets")
        await send_log(self.bot, guild, "tickets", "log_channel", log_embed)

        record_activity(
            self.bot,
            "ticket",
            f"Ticket #{ticket_id:04d} opened",
            f"@{user.display_name} opened a ticket in #{channel.name}.",
        )
        await interaction.followup.send(f"Your ticket is ready: {channel.mention}", ephemeral=True)

    async def close_ticket(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        guild = interaction.guild
        channel = interaction.channel
        if guild is None or channel is None or not isinstance(interaction.user, discord.Member):
            await interaction.followup.send("This doesn't look like a ticket channel.", ephemeral=True)
            return
        ticket = await self.bot.db.get_ticket_by_channel(channel.id)  # type: ignore[attr-defined]
        if ticket is None:
            await interaction.followup.send("This channel isn't an open ticket.", ephemeral=True)
            return

        cfg = self.cfg
        support_ids = {role.id for role in self._support_roles(guild)}
        user_role_ids = {role.id for role in interaction.user.roles}
        is_support = bool(support_ids & user_role_ids) or interaction.user.guild_permissions.manage_channels
        is_opener = int(ticket["user_id"]) == interaction.user.id
        if not is_support and not (is_opener and cfg.get("allow_user_close", True)):
            await interaction.followup.send(
                "Only the ticket opener or a support team member can close this ticket.",
                ephemeral=True,
            )
            return

        ticket_id = int(ticket["id"])
        await self.bot.db.close_ticket(channel.id)  # type: ignore[attr-defined]
        closing = discord.Embed(
            title="Ticket closed",
            description=f"Closed by {interaction.user.mention}. This channel will be removed in a few seconds. Thanks for reaching out!",
            color=color_from_hex("#c8f56a"),
        )
        await safe_send(channel, embed=closing)

        log_embed = discord.Embed(title="Ticket closed", color=color_from_hex("#7dd3fc"))
        log_embed.add_field(name="Ticket", value=f"#{ticket_id:04d}", inline=True)
        log_embed.add_field(name="Closed by", value=f"{interaction.user.mention} (`{interaction.user.id}`)", inline=True)
        log_embed.add_field(name="Channel", value=f"`#{getattr(channel, 'name', 'ticket')}`", inline=True)
        log_embed.timestamp = discord.utils.utcnow()
        log_embed.set_footer(text="THE FLUSSINATOR Tickets")
        await send_log(self.bot, guild, "tickets", "log_channel", log_embed)

        record_activity(
            self.bot,
            "ticket",
            f"Ticket #{ticket_id:04d} closed",
            f"Closed by @{interaction.user.display_name}. Transcript summary saved to the ticket log.",
        )
        await interaction.followup.send("Ticket closed. This channel will be removed shortly.", ephemeral=True)
        await asyncio.sleep(4)
        try:
            await channel.delete(reason=f"Ticket #{ticket_id:04d} closed by {interaction.user}")
        except (discord.Forbidden, discord.HTTPException, discord.NotFound):
            pass


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Tickets(bot))
