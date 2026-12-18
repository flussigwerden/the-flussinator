"""Dashboard hub: merges saved settings, live bot data and demo fixtures.

The hub is the single source of truth for the HTTP API and WebSocket feed. In
demo mode it simulates small changes every few seconds so the dashboard feels
alive. When the Discord bot logs in, ``go_live`` swaps the workspace over to
real guild data and the bot pushes events back through ``record_activity``.
"""
from __future__ import annotations

import asyncio
import copy
import logging
import random
import re
import time
from datetime import datetime, timezone
from importlib import metadata
from typing import Any

from starlette.websockets import WebSocket, WebSocketDisconnect

from core.config import (
    DEFAULT_MODULES,
    MODULE_NAMES,
    ConfigStore,
    ConfigValidationError,
)
from core.demo import build_demo_state, generate_demo_event

log = logging.getLogger("kestrel.hub")

BRAND = {
    "name": "THE FLUSSINATOR",
    "version": "1.0.0",
    "tagline": "Your server, in perfect formation.",
    "docs_url": "https://discord.com/developers/applications",
}
USER = {"name": "Alex", "initials": "AL", "role": "Owner"}
TICK_SECONDS = 4.5
HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


class ActionError(Exception):
    """An action that could not be completed; carries an HTTP status code."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def _library_version() -> str:
    try:
        return metadata.version("discord.py")
    except metadata.PackageNotFoundError:
        return "2.x"


def _pretty_keys(keys: list[str]) -> str:
    labels = [key.replace("_", " ") for key in keys[:3]]
    text = ", ".join(labels)
    if len(keys) > 3:
        text += f" +{len(keys) - 3} more"
    return text


class Hub:
    def __init__(self, store: ConfigStore, *, simulate: bool = True):
        self.store = store
        self.runtime: Any = None
        self.mode = "demo"
        self.connection_error: str | None = None
        self.demo = build_demo_state()
        self.live: dict[str, Any] | None = None
        self._sockets: set[WebSocket] = set()
        self._tick_task: asyncio.Task[None] | None = None
        self._simulate = simulate
        self._rng = random.Random()
        self._started_monotonic = time.monotonic()

    # ------------------------------------------------------------- lifecycle
    def attach_runtime(self, runtime: Any) -> None:
        self.runtime = runtime

    async def start(self) -> None:
        if self._tick_task is None:
            self._tick_task = asyncio.create_task(self._tick_loop(), name="kestrel-hub-tick")
        if self.runtime is not None:
            await self.runtime.start()

    async def stop(self) -> None:
        if self.runtime is not None:
            await self.runtime.stop()
        if self._tick_task is not None:
            self._tick_task.cancel()
            try:
                await self._tick_task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
            self._tick_task = None

    # ----------------------------------------------------------- state reads
    def _state(self) -> dict[str, Any]:
        if self.mode == "live" and self.live is not None:
            return self.live
        return self.demo

    def _bot_info(self) -> dict[str, Any]:
        if self.mode == "live" and self.live is not None:
            info: dict[str, Any] = {}
            if self.runtime is not None:
                try:
                    info = self.runtime.info() or {}
                except Exception:  # noqa: BLE001 - never break the dashboard
                    log.exception("Could not read live bot info")
            return {
                "mode": "live",
                "status": "online" if info.get("username") else "connecting",
                "username": "THE FLUSSINATOR.",
                "latency_ms": 0,
                "cpu_percent": 0,
                "memory_mb": 0,
                "uptime_seconds": int(time.monotonic() - self._started_monotonic),
                "version": BRAND["version"],
                "library": f"discord.py {_library_version()}",
                "shards": 1,
                "guild_count": 1,
                "commands": 34,
                "connection_error": None,
                **{k: v for k, v in info.items() if v is not None},
            }
        bot = self.demo["bot"]
        return {
            "mode": "demo",
            "status": "online",
            "username": "THE FLUSSINATOR.",
            "latency_ms": round(bot["latency_ms"], 1),
            "cpu_percent": round(bot["cpu_percent"], 1),
            "memory_mb": round(bot["memory_mb"], 1),
            "uptime_seconds": int(bot["uptime_seconds"]),
            "version": BRAND["version"],
            "library": f"discord.py {_library_version()}",
            "shards": 1,
            "guild_count": 1,
            "commands": 34,
            "connection_error": self.connection_error,
        }

    def _kpis(self, state: dict[str, Any]) -> list[dict[str, Any]]:
        m = state["metrics"]
        sparks = state.get("sparklines", self.demo["sparklines"])
        specs = [
            ("members", "Total members", "this week", "users", "teal"),
            ("active", "Weekly active", "vs last week", "activity", "blue"),
            ("scanned", "Messages scanned today", "vs yesterday", "scan", "amber"),
            ("actions", "Moderation actions", "vs last week", "shield-check", "rose"),
        ]
        kpis: list[dict[str, Any]] = []
        for key, label, delta_label, icon, tone in specs:
            delta = m[f"{key}_delta"]
            direction = "up" if delta >= 0 else "down"
            if key == "actions":
                tone_good = delta <= 0
            else:
                tone_good = delta >= 0
            kpis.append(
                {
                    "id": key,
                    "label": label,
                    "value": m[key],
                    "format": "number",
                    "delta": delta,
                    "delta_label": delta_label,
                    "direction": direction,
                    "tone": "good" if tone_good else "bad",
                    "icon": icon,
                    "accent": tone,
                    "spark": sparks[key],
                }
            )
        return kpis

    def bootstrap(self) -> dict[str, Any]:
        state = self._state()
        return {
            "brand": BRAND,
            "user": USER,
            "guild": copy.deepcopy(state["guild"]),
            "channels": copy.deepcopy(state["channels"]),
            "roles": copy.deepcopy(state["roles"]),
            "modules": self.store.all_modules(),
            "bot": self._bot_info(),
            "kpis": self._kpis(state),
            "top_commands": copy.deepcopy(state["top_commands"]),
            "activity": copy.deepcopy(state["activity"][:60]),
            "audit": copy.deepcopy(state["audit"][:40]),
            "server_time": _utcnow(),
            "tick_seconds": TICK_SECONDS,
        }

    def tick_payload(self) -> dict[str, Any]:
        state = self._state()
        return {
            "type": "tick",
            "guild": {
                "member_count": state["guild"]["member_count"],
                "online_count": state["guild"].get("online_count", 0),
            },
            "bot": self._bot_info(),
            "kpis": {k["id"]: k["value"] for k in self._kpis(state)},
            "top_commands": copy.deepcopy(state["top_commands"]),
        }

    # --------------------------------------------------------------- events
    def _next_id(self, state: dict[str, Any], prefix: str) -> str:
        state["id_counter"] = int(state.get("id_counter", 0)) + 1
        return f"{prefix}_{state['id_counter']}"

    def _emit(self, message: dict[str, Any]) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        loop.create_task(self.broadcast(message))

    def _append_activity(
        self, state: dict[str, Any], kind: str, title: str, description: str, timestamp: str | None = None
    ) -> dict[str, Any]:
        event = {
            "id": self._next_id(state, "evt"),
            "type": kind,
            "title": title,
            "description": description,
            "timestamp": timestamp or _utcnow(),
        }
        state["activity"].insert(0, event)
        del state["activity"][150:]
        return event

    def record_activity(
        self,
        kind_or_event: str | dict[str, Any],
        title: str | None = None,
        description: str | None = None,
        *,
        broadcast: bool = True,
    ) -> dict[str, Any]:
        """Record bot activity. Accepts an event dict or (type, title, description)."""
        state = self._state()
        if isinstance(kind_or_event, dict):
            event = {
                "id": self._next_id(state, "evt"),
                "type": str(kind_or_event.get("type", "system")),
                "title": str(kind_or_event.get("title", "Activity")),
                "description": str(kind_or_event.get("description", "")),
                "timestamp": kind_or_event.get("timestamp") or _utcnow(),
            }
            state["activity"].insert(0, event)
            del state["activity"][150:]
        else:
            event = self._append_activity(
                state, kind_or_event, title or "Activity", description or ""
            )
        if broadcast:
            self._emit({"type": "activity", "event": copy.deepcopy(event)})
        return event

    def _append_audit(self, module_id: str, title: str, detail: str) -> dict[str, Any]:
        state = self._state()
        entry = {
            "id": self._next_id(state, "aud"),
            "module": module_id,
            "title": title,
            "detail": detail,
            "timestamp": _utcnow(),
            "who": USER["name"],
        }
        state["audit"].insert(0, entry)
        del state["audit"][80:]
        return entry

    def bump(self, metric: str, amount: int | float = 1) -> None:
        """Increment a live counter (messages scanned, moderation actions...)."""
        if self.mode != "live" or self.live is None:
            return
        if metric not in {"members", "active", "scanned", "actions"}:
            return
        self.live["metrics"][metric] = max(0, self.live["metrics"].get(metric, 0) + amount)

    def bump_command(self, name: str) -> None:
        if self.mode != "live" or self.live is None:
            return
        commands = self.live["top_commands"]
        for command in commands:
            if command["name"] == name:
                command["count"] += 1
                return
        commands.append({"name": name, "count": 1})
        commands.sort(key=lambda c: c["count"], reverse=True)
        del commands[6:]

    # ---------------------------------------------------------- mode changes
    def go_live(
        self,
        bot_info: dict[str, Any],
        guild: dict[str, Any],
        channels: list[dict[str, Any]],
        roles: list[dict[str, Any]],
    ) -> None:
        """Switch the dashboard to real Discord data once the bot is ready."""
        was_live = self.mode == "live" and self.live is not None
        if not was_live:
            metrics = {
                "members": int(guild.get("member_count") or 0),
                "active": int(guild.get("online_count") or 0),
                "scanned": 0,
                "actions": 0,
                "members_delta": 0,
                "active_delta": 0.0,
                "scanned_delta": 0.0,
                "actions_delta": 0.0,
            }
            self.live = {
                "guild": copy.deepcopy(guild),
                "channels": copy.deepcopy(channels),
                "roles": copy.deepcopy(roles),
                "metrics": metrics,
                "sparklines": copy.deepcopy(self.demo["sparklines"]),
                "top_commands": [
                    {"name": "/help", "count": 0},
                    {"name": "/rank", "count": 0},
                    {"name": "/ticket", "count": 0},
                    {"name": "/warn", "count": 0},
                    {"name": "/embed", "count": 0},
                ],
                "activity": [],
                "audit": [],
                "id_counter": 1000,
            }
            self.mode = "live"
            self.connection_error = None
            username = bot_info.get("username") or "THE FLUSSINATOR."
            event = self._append_activity(
                self.live,
                "system",
                "THE FLUSSINATOR is online",
                f"Connected to {guild.get('name', 'Discord')} as {username}. Live data is now flowing into the dashboard.",
            )
            self._emit({"type": "activity", "event": copy.deepcopy(event)})
            log.info("Dashboard switched to live mode for guild %s", guild.get("name"))
        else:
            assert self.live is not None
            self.live["guild"].update(guild)
            self.live["channels"] = copy.deepcopy(channels)
            self.live["roles"] = copy.deepcopy(roles)
            self.live["metrics"]["members"] = int(guild.get("member_count") or 0)
            self.live["metrics"]["active"] = int(guild.get("online_count") or 0)
        self._emit({"type": "bot.status", "bot": self._bot_info(), "guild": copy.deepcopy(guild)})

    def connection_failed(self, error: str) -> None:
        self.connection_error = error[:300]
        if self.mode == "demo":
            event = self._append_activity(
                self.demo,
                "system",
                "Discord connection failed",
                "THE FLUSSINATOR is staying in demo mode. Check DISCORD_TOKEN and GUILD_ID in .env, then restart the app.",
            )
            self._emit({"type": "activity", "event": copy.deepcopy(event)})
            self._emit({"type": "bot.status", "bot": self._bot_info()})

    # ------------------------------------------------------- config mutations
    def patch_module(self, module_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        if module_id not in DEFAULT_MODULES:
            raise KeyError(module_id)
        old = self.store.get_module(module_id)
        new = self.store.patch_module(module_id, patch)
        changed = [key for key in old if old[key] != new[key]]
        if not changed:
            return {"module": new, "audit": None, "changed": [], "bot": self._bot_info()}

        name = MODULE_NAMES.get(module_id, module_id.title())
        state = self._state()
        if changed == ["enabled"]:
            if new["enabled"]:
                title = f"{name} enabled"
                detail = f"Alex switched the {name} module on."
            else:
                title = f"{name} paused"
                detail = f"Alex switched the {name} module off. Settings were kept."
        else:
            title = f"{name} settings updated"
            detail = f"Changed {_pretty_keys(changed)}."
        audit = self._append_audit(module_id, title, detail)
        self._emit(
            {
                "type": "config.updated",
                "module": module_id,
                "config": new,
                "audit": copy.deepcopy(audit),
                "changed": changed,
                "source": "api",
            }
        )
        return {"module": new, "audit": copy.deepcopy(audit), "changed": changed, "bot": self._bot_info()}

    def reset_module(self, module_id: str) -> dict[str, Any]:
        if module_id not in DEFAULT_MODULES:
            raise KeyError(module_id)
        fresh = self.store.reset_module(module_id)
        name = MODULE_NAMES.get(module_id, module_id.title())
        audit = self._append_audit(module_id, f"{name} reset to defaults", "Alex restored the original module settings.")
        self._emit(
            {
                "type": "config.updated",
                "module": module_id,
                "config": fresh,
                "audit": copy.deepcopy(audit),
                "changed": ["reset"],
                "source": "api",
            }
        )
        return {"module": fresh, "audit": copy.deepcopy(audit)}

    # ---------------------------------------------------------------- actions
    def _channel_name(self, channel_id: str, default: str) -> str:
        for channel in self._state()["channels"]:
            if str(channel.get("id")) == str(channel_id):
                return channel.get("name", default)
        return default or "channel"

    async def _run_live_action(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if self.runtime is None or self.mode != "live":
            raise ActionError("THE FLUSSINATOR is not connected to Discord right now.", 409)
        try:
            result = await self.runtime.run_action(action, payload)
        except ActionError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.exception("Live action %s failed", action)
            raise ActionError(f"Discord rejected the action: {exc}", 502) from exc
        if not result.get("ok", False):
            raise ActionError(result.get("message", "Discord rejected the action."), 502)
        return result

    async def run_action(self, action: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload or {}
        if action == "sync-commands":
            if self.mode == "live":
                result = await self._run_live_action(action, payload)
                count = int(result.get("count", 34))
                message = result.get("message") or f"{count} slash commands are in sync with Discord."
            else:
                await asyncio.sleep(0.35)
                count = 34
                message = "34 slash commands are in sync with Discord. (Demo workspace — nothing left this machine.)"
            event = self.record_activity(
                "system", "Slash commands synced", f"{count} commands registered with Discord."
            )
            return {"ok": True, "message": message, "activity": event}

        if action == "test-welcome":
            cfg = self.store.get_module("welcome")
            if not cfg["enabled"]:
                raise ActionError("Turn on the Welcome module before sending a test message.")
            channel_name = self._channel_name(cfg["welcome_channel"], "welcome")
            if self.mode == "live":
                result = await self._run_live_action(action, payload)
                message = result.get("message") or f"Test welcome sent to #{channel_name}."
            else:
                await asyncio.sleep(0.35)
                message = f"Test welcome sent to #{channel_name} for @Mika."
            event = self.record_activity(
                "welcome",
                "Test welcome sent",
                f"THE FLUSSINATOR posted a preview welcome in #{channel_name}."
                + (" (demo)" if self.mode == "demo" else ""),
            )
            return {"ok": True, "message": message, "activity": event}

        if action == "send-test-embed":
            cfg = self.store.get_module("embeds")
            if not cfg["enabled"]:
                raise ActionError("Turn on the Embeds module before sending a test embed.")
            draft = self._validate_embed_draft(payload, cfg)
            channel_name = self._channel_name(cfg["destination_channel"], "general")
            if self.mode == "live":
                result = await self._run_live_action(action, draft)
                message = result.get("message") or f"Embed sent to #{channel_name}."
            else:
                await asyncio.sleep(0.35)
                message = f"Test embed sent to #{channel_name}."
            event = self.record_activity(
                "embed",
                "Test embed sent",
                f"“{draft['title'] or 'Untitled embed'}” posted in #{channel_name}.",
            )
            return {"ok": True, "message": message, "activity": event}

        if action == "post-ticket-panel":
            cfg = self.store.get_module("tickets")
            if not cfg["enabled"]:
                raise ActionError("Turn on the Tickets module before posting the support panel.")
            channel_name = self._channel_name(cfg["panel_channel"], "open-a-ticket")
            if self.mode == "live":
                result = await self._run_live_action(action, payload)
                message = result.get("message") or f"Support panel posted to #{channel_name}."
            else:
                await asyncio.sleep(0.35)
                message = f"Support panel posted to #{channel_name}."
            event = self.record_activity(
                "ticket",
                "Support panel refreshed",
                f"“{cfg['panel_title']}” is live in #{channel_name}.",
            )
            return {"ok": True, "message": message, "activity": event}

        if action == "test-ai-chat":
            cfg = self.store.get_module("ai_chat")
            if not cfg["enabled"]:
                raise ActionError("Turn on the AI Chat module before testing it.")
            channel_name = self._channel_name((cfg.get("channels") or ["general"])[0], "general")
            if self.mode == "live":
                result = await self._run_live_action(action, payload)
                message = result.get("message") or f"Test reply sent to #{channel_name}."
            else:
                await asyncio.sleep(0.45)
                message = (
                    f"Demo reply sent to #{channel_name}. "
                    "Add AI_API_KEY and connect the bot for real answers."
                )
            event = self.record_activity(
                "ai_chat",
                "AI test reply",
                f"THE FLUSSINATOR said something in character in #{channel_name}."
                + (" (demo)" if self.mode == "demo" else ""),
            )
            return {"ok": True, "message": message, "activity": event}

        if action == "purge-ai-memory":
            if self.mode == "live":
                result = await self._run_live_action(action, payload)
                message = result.get("message") or "AI memory cleared."
            else:
                await asyncio.sleep(0.3)
                message = "Demo memory cleared. Nothing was stored on this machine."
            event = self.record_activity(
                "ai_chat", "AI memory cleared", "Every stored AI memory note was deleted."
            )
            return {"ok": True, "message": message, "activity": event}

        if action == "ai-memory-stats":
            if self.mode == "live":
                return await self._run_live_action(action, payload)
            return {
                "ok": True,
                "count": 6,
                "users": 3,
                "notes": [
                    {"user": "Mika", "kind": "preference", "text": "likes lo-fi and cold brew"},
                    {"user": "Mika", "kind": "joke", "text": "running joke: pineapple belongs in ramen"},
                    {"user": "Rowan", "kind": "fact", "text": "building a roguelike in godot"},
                ],
                "locked": [{"id": "staff-chat", "name": "staff-chat"}],
            }

        if action == "ai-corpus-stats":
            if self.mode == "live":
                return await self._run_live_action(action, payload)
            cfg = self.store.get_module("ai_chat")
            return {
                "ok": True,
                "count": 42,
                "channels": [
                    {"id": "general", "name": "general", "messages": 31},
                    {"id": "bot-spam", "name": "bot-spam", "messages": 11},
                ],
                "optouts": 1,
                "read_messages": bool(cfg.get("read_messages")),
                "read_channels": list(cfg.get("read_channels") or [])[:8],
                "read_channels_configured": len(cfg.get("read_channels") or []),
                "auto_generate_enabled": bool(cfg.get("auto_generate_enabled")),
                "auto_generate_interval": int(cfg.get("auto_generate_interval") or 25),
                "auto_generate_randomize": bool(cfg.get("auto_generate_randomize", True)),
                "auto_generate_backend": str(cfg.get("auto_generate_backend") or "markov"),
                "retention_days": int(cfg.get("corpus_retention_days") or 30),
            }

        if action == "wipe-ai-corpus":
            if self.mode == "live":
                result = await self._run_live_action(action, payload)
                message = result.get("message") or "Learned messages wiped."
            else:
                await asyncio.sleep(0.25)
                message = "Demo corpus wiped. Nothing was stored on this machine."
            event = self.record_activity(
                "ai_chat", "Learned messages wiped", "The learned message corpus was cleared."
            )
            return {"ok": True, "message": message, "activity": event}

        if action == "post-generated-message":
            cfg = self.store.get_module("ai_chat")
            if not cfg["enabled"]:
                raise ActionError("Turn on the AI Chat module before generating a message.")
            if not cfg.get("read_messages"):
                raise ActionError("Turn on message reading before generating a message.")
            mode = str(payload.get("mode") or "message").lower()
            channel_name = self._channel_name((cfg.get("read_channels") or ["general"])[0], "general")
            if self.mode == "live":
                result = await self._run_live_action(action, payload)
                message = result.get("message") or f"Learned message posted in #{channel_name}."
            else:
                await asyncio.sleep(0.35)
                message = f"Demo learned {mode} posted in #{channel_name}."
            event = self.record_activity(
                "ai_chat",
                "Learned message generated",
                f"THE FLUSSINATOR posted a learned {mode} in #{channel_name}."
                + (" (demo)" if self.mode == "demo" else ""),
            )
            return {"ok": True, "message": message, "activity": event}

        raise ActionError(f"Unknown action: {action}", 404)

    @staticmethod
    def _validate_embed_draft(payload: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
        title = str(payload.get("title") or "").strip()[:256]
        description = str(payload.get("description") or "").strip()
        color = str(payload.get("color") or cfg["default_color"]).strip().lower()
        footer = str(payload.get("footer") or cfg["default_footer"]).strip()[:256]
        if not title and not description:
            raise ActionError("Add a title or description to the embed before sending it.")
        if len(description) > 4000:
            raise ActionError("Embed descriptions cannot exceed 4000 characters.")
        if not HEX_COLOR_RE.fullmatch(color):
            raise ActionError("Embed colour must be a hex value like #c8f56a.")
        return {"title": title, "description": description, "color": color, "footer": footer}

    # ----------------------------------------------------------- websockets
    async def websocket_session(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self._sockets.add(websocket)
        try:
            await websocket.send_json({"type": "hello", "mode": self.mode})
            while True:
                message = await websocket.receive_text()
                if message == "ping":
                    await websocket.send_json({"type": "pong"})
        except WebSocketDisconnect:
            pass
        except Exception:  # noqa: BLE001 - client vanished mid-send
            pass
        finally:
            self._sockets.discard(websocket)

    async def broadcast(self, message: dict[str, Any]) -> None:
        if not self._sockets:
            return
        dead: list[WebSocket] = []
        for socket in list(self._sockets):
            try:
                await socket.send_json(message)
            except Exception:  # noqa: BLE001
                dead.append(socket)
        for socket in dead:
            self._sockets.discard(socket)

    # -------------------------------------------------------------- demo tick
    def _simulate_demo_tick(self) -> None:
        rng = self._rng
        state = self.demo
        metrics = state["metrics"]
        guild = state["guild"]
        bot = state["bot"]

        if rng.random() < 0.2:
            metrics["members"] += 1
            metrics["members_delta"] += 1
        metrics["active"] = max(0, min(metrics["members"], metrics["active"] + rng.randint(-5, 9)))
        metrics["scanned"] += rng.randint(18, 64)
        if rng.random() < 0.16:
            metrics["actions"] += 1
        guild["member_count"] = metrics["members"]
        guild["online_count"] = metrics["active"]

        for command in state["top_commands"]:
            command["count"] += rng.randint(0, 6)
        bot["latency_ms"] = max(16.0, min(38.0, bot["latency_ms"] + rng.uniform(-2.5, 2.5)))
        bot["cpu_percent"] = max(3.5, min(17.0, bot["cpu_percent"] + rng.uniform(-1.3, 1.3)))
        bot["memory_mb"] = max(136.0, min(152.0, bot["memory_mb"] + rng.uniform(-0.8, 0.8)))
        bot["uptime_seconds"] += TICK_SECONDS

    async def _tick_loop(self) -> None:
        while True:
            await asyncio.sleep(TICK_SECONDS)
            try:
                if self.mode == "demo":
                    if self._simulate:
                        self._simulate_demo_tick()
                    await self.broadcast(self.tick_payload())
                    if self._simulate and self._rng.random() < 0.58:
                        state = self.demo
                        state["id_counter"] = int(state.get("id_counter", 0)) + 1
                        event = generate_demo_event(state["id_counter"], self._rng)
                        self.record_activity(event)
                else:
                    await self.broadcast(self.tick_payload())
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                log.exception("Hub tick failed")
