"""Small helpers shared by THE FLUSSINATOR's cogs."""
from __future__ import annotations

import logging
import re
from typing import Any

import discord

log = logging.getLogger("kestrel.bot")

DEFAULT_COLOR = 0xC8F56A
DEFAULT_COLOR_HEX = "#c8f56a"


def parse_id(value: Any) -> int | None:
    """Turn a stored channel/role ID into an int, or None if it is a demo slug."""
    if value is None:
        return None
    text = str(value).strip()
    if not text.isdigit():
        return None
    try:
        return int(text)
    except ValueError:
        return None


def resolve_channel(guild: discord.Guild, value: Any) -> Any | None:
    channel_id = parse_id(value)
    if channel_id is None:
        return None
    channel = guild.get_channel(channel_id)
    if channel is None:
        try:
            channel = guild.get_thread(channel_id)
        except Exception:  # noqa: BLE001
            channel = None
    return channel


def resolve_role(guild: discord.Guild, value: Any) -> discord.Role | None:
    role_id = parse_id(value)
    return guild.get_role(role_id) if role_id is not None else None


def resolve_member(guild: discord.Guild, value: Any) -> discord.Member | None:
    member_id = parse_id(value)
    return guild.get_member(member_id) if member_id is not None else None


def color_from_hex(value: str | None, fallback: int = DEFAULT_COLOR) -> discord.Color:
    try:
        return discord.Color.from_str(value or DEFAULT_COLOR_HEX)
    except (ValueError, TypeError):
        return discord.Color(fallback)


def format_template(template: str, **values: Any) -> str:
    """Replace {placeholders} without crashing on stray braces in user text."""
    result = template or ""
    for key, value in values.items():
        result = result.replace("{" + key + "}", str(value))
    return result


def truncate(text: str, limit: int = 1024) -> str:
    text = str(text or "")
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)] + "…"


def member_placeholders(member: discord.Member, guild: discord.Guild) -> dict[str, Any]:
    return {
        "user": member.mention,
        "username": member.display_name,
        "name": member.name,
        "server": guild.name,
        "member_count": guild.member_count,
    }


def is_primary(bot: Any, guild: discord.Guild | None) -> bool:
    checker = getattr(bot, "is_primary", None)
    if checker is None:
        return True
    return bool(checker(guild))


def record_activity(bot: Any, kind: str, title: str, description: str, *, action: bool = False) -> None:
    hub = getattr(bot, "hub", None)
    if hub is None:
        return
    try:
        hub.record_activity(kind, title, description)
        if action:
            hub.bump("actions")
    except Exception:  # noqa: BLE001
        log.debug("Could not report activity", exc_info=True)


def bump(bot: Any, metric: str, amount: int = 1) -> None:
    hub = getattr(bot, "hub", None)
    if hub is not None:
        try:
            hub.bump(metric, amount)
        except Exception:  # noqa: BLE001
            pass


async def safe_send(channel: Any, **kwargs: Any) -> Any | None:
    if channel is None or not hasattr(channel, "send"):
        return None
    try:
        return await channel.send(**kwargs)
    except discord.Forbidden:
        log.warning("Missing permissions to send in channel %s", getattr(channel, "id", "?"))
    except discord.HTTPException as exc:
        log.warning("Discord rejected a message in %s: %s", getattr(channel, "id", "?"), exc)
    return None


async def send_log(bot: Any, guild: discord.Guild, module: str, key: str, embed: discord.Embed) -> bool:
    """Send an embed to the log channel configured for a module."""
    cfg = bot.store.get_module(module)
    channel = resolve_channel(guild, cfg.get(key))
    if channel is None:
        return False
    result = await safe_send(channel, embed=embed)
    return result is not None


def sanitize_channel_name(text: str, fallback: str = "ticket") -> str:
    cleaned = re.sub(r"[^a-z0-9_-]+", "-", text.lower()).strip("-")
    return (cleaned or fallback)[:90]
