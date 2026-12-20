"""Owns the Discord client task and exposes dashboard actions."""
from __future__ import annotations

import asyncio
import logging
import os
import time
from pathlib import Path
from typing import Any

import discord
import psutil

from bot.client import KestrelBot
from bot.database import Database

log = logging.getLogger("kestrel.runtime")


class BotRuntime:
    def __init__(self, store: Any, hub: Any, data_dir: Path):
        self.store = store
        self.hub = hub
        self.data_dir = Path(data_dir)
        self.db = Database(self.data_dir / "kestrel.sqlite3")
        self.bot: KestrelBot | None = None
        self._task: asyncio.Task[None] | None = None
        self._closing = False
        self._process = psutil.Process()
        self._process.cpu_percent(interval=None)  # prime the CPU counter

    async def start(self) -> None:
        token = os.getenv("DISCORD_TOKEN", "").strip()
        if not token:
            return
        if self._task is not None and not self._task.done():
            return
        self.bot = KestrelBot(self.store, self.hub, self.db)
        self._task = asyncio.create_task(self._run(token), name="kestrel-discord-bot")

    async def _run(self, token: str) -> None:
        retry_delay = 5.0
        while not self._closing:
            self.bot = KestrelBot(self.store, self.hub, self.db)
            fatal = False
            connected = False
            try:
                await self.bot.start(token)
            except discord.LoginFailure:
                fatal = True
                log.error("Discord rejected DISCORD_TOKEN. Staying in demo mode.")
                self.hub.connection_failed(
                    "Discord rejected the bot token. Double-check DISCORD_TOKEN in .env, then restart."
                )
            except discord.PrivilegedIntentsRequired:
                fatal = True
                log.error(
                    "Discord rejected privileged intents. Enable Server Members and Message Content "
                    "in the Developer Portal under Bot settings, then restart."
                )
                self.hub.connection_failed(
                    "Enable Server Members Intent and Message Content Intent in the Discord Developer "
                    "Portal (Bot settings), then restart THE FLUSSINATOR."
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                log.exception("The Discord bot stopped unexpectedly")
                if not self._closing:
                    self.hub.connection_failed(
                        f"The Discord bot stopped unexpectedly: {exc}. Retrying automatically."
                    )
            finally:
                connected = bool(
                    connected or (self.bot is not None and self.bot.is_ready())
                )
                try:
                    if self.bot is not None and not self.bot.is_closed():
                        await self.bot.close()
                except Exception:  # noqa: BLE001
                    pass
            if fatal or self._closing:
                break
            if connected:
                retry_delay = 5.0
            log.info("Retrying Discord connection in %.0f seconds", retry_delay)
            try:
                await asyncio.sleep(retry_delay)
            except asyncio.CancelledError:
                raise
            retry_delay = min(60.0, retry_delay * 2)

    async def stop(self) -> None:
        self._closing = True
        if self.bot is not None and not self.bot.is_closed():
            try:
                await self.bot.close()
            except Exception:  # noqa: BLE001
                log.debug("Error while closing the bot", exc_info=True)
        if self._task is not None:
            if not self._task.done():
                self._task.cancel()
            try:
                await asyncio.wait_for(self._task, timeout=5)
            except (asyncio.CancelledError, asyncio.TimeoutError, Exception):  # noqa: BLE001
                pass
            self._task = None

    def info(self) -> dict[str, Any]:
        if self.bot is None or not self.bot.is_ready():
            return {}
        guild = None
        if self.bot.primary_guild_id is not None:
            guild = self.bot.get_guild(self.bot.primary_guild_id)
        if guild is None and self.bot.guilds:
            guild = self.bot.guilds[0]
        try:
            memory_mb = round(self._process.memory_info().rss / (1024 * 1024), 1)
        except Exception:  # noqa: BLE001
            memory_mb = 0.0
        try:
            cpu_percent = round(self._process.cpu_percent(interval=None), 1)
        except Exception:  # noqa: BLE001
            cpu_percent = 0.0
        online = 0
        if guild is not None:
            try:
                online = sum(1 for member in guild.members if member.status != discord.Status.offline)
            except Exception:  # noqa: BLE001
                online = 0
        return {
            "username": str(self.bot.user) if self.bot.user else "THE FLUSSINATOR.",
            "latency_ms": round(self.bot.latency * 1000),
            "uptime_seconds": int(time.time() - self.bot.boot_time),
            "cpu_percent": cpu_percent,
            "memory_mb": memory_mb,
            "guild_count": len(self.bot.guilds),
            "commands": len(self.bot.tree.get_commands()),
            "shards": getattr(self.bot, "shard_count", 1) or 1,
            "online_count": online,
        }

    async def run_action(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        bot = self.bot
        if bot is None or not bot.is_ready():
            return {"ok": False, "message": "THE FLUSSINATOR isn't connected to Discord yet."}
        guild = None
        if bot.primary_guild_id is not None:
            guild = bot.get_guild(bot.primary_guild_id)
        if guild is None and bot.guilds:
            guild = bot.guilds[0]
        if guild is None:
            return {"ok": False, "message": "THE FLUSSINATOR isn't in a server yet."}

        if action == "sync-commands":
            count = await bot.sync_app_commands()
            return {"ok": True, "count": count, "message": f"{count} slash commands are now synced with Discord."}

        if action == "test-welcome":
            cog = bot.get_cog("Welcome")
            if cog is None:
                return {"ok": False, "message": "The Welcome cog is not loaded."}
            ok, message = await cog.send_test_welcome(guild)  # type: ignore[attr-defined]
            return {"ok": ok, "message": message}

        if action == "send-test-embed":
            cog = bot.get_cog("Embeds")
            if cog is None:
                return {"ok": False, "message": "The Embeds cog is not loaded."}
            ok, message = await cog.send_test_embed(guild, payload)  # type: ignore[attr-defined]
            return {"ok": ok, "message": message}

        if action == "post-ticket-panel":
            cog = bot.get_cog("Tickets")
            if cog is None:
                return {"ok": False, "message": "The Tickets cog is not loaded."}
            ok, message = await cog.post_panel(guild)  # type: ignore[attr-defined]
            return {"ok": ok, "message": message}

        if action == "test-ai-chat":
            cog = bot.get_cog("AIChat")
            if cog is None:
                return {"ok": False, "message": "The AI Chat cog is not loaded."}
            ok, message = await cog.send_test(guild)  # type: ignore[attr-defined]
            return {"ok": ok, "message": message}

        if action == "purge-ai-memory":
            cog = bot.get_cog("AIChat")
            if cog is None:
                return {"ok": False, "message": "The AI Chat cog is not loaded."}
            ok, message = await cog.clear_all_memory(guild)  # type: ignore[attr-defined]
            return {"ok": ok, "message": message}

        if action == "ai-memory-stats":
            cog = bot.get_cog("AIChat")
            if cog is None:
                return {"ok": True, "count": 0, "users": 0, "notes": []}
            return await cog.memory_stats(guild)  # type: ignore[attr-defined]

        if action == "ai-corpus-stats":
            cog = bot.get_cog("AIChat")
            if cog is None:
                return {"ok": True, "count": 0, "channels": [], "optouts": 0}
            return await cog.corpus_stats(guild)  # type: ignore[attr-defined]

        if action == "wipe-ai-corpus":
            cog = bot.get_cog("AIChat")
            if cog is None:
                return {"ok": False, "message": "The AI Chat cog is not loaded."}
            ok, message = await cog.wipe_all_corpus(guild)  # type: ignore[attr-defined]
            return {"ok": ok, "message": message}

        if action == "post-generated-message":
            cog = bot.get_cog("AIChat")
            if cog is None:
                return {"ok": False, "message": "The AI Chat cog is not loaded."}
            channel = None
            raw_channel = payload.get("channel_id")
            if raw_channel is not None and str(raw_channel).strip().isdigit():
                candidate = guild.get_channel(int(raw_channel))
                if isinstance(candidate, discord.TextChannel):
                    channel = candidate
            mode = str(payload.get("mode") or "message").lower()
            if mode not in {"message", "dialogue", "butthurts"}:
                mode = "message"
            try:
                lines = int(payload.get("lines") or 4)
            except (TypeError, ValueError):
                lines = 4
            ok, message = await cog.generate_and_post(  # type: ignore[attr-defined]
                guild, channel=channel, mode=mode, lines=lines
            )
            return {"ok": ok, "message": message}

        return {"ok": False, "message": f"Unknown action: {action}"}
