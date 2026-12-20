"""Runtime resilience: transient Discord startup failures retry automatically."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import bot.runtime as runtime_module
from bot.runtime import BotRuntime


class _Hub:
    def __init__(self) -> None:
        self.errors: list[str] = []

    def connection_failed(self, error: str) -> None:
        self.errors.append(error)


def test_transient_discord_startup_failure_retries_until_connected(tmp_path, monkeypatch) -> None:
    attempts = 0
    closed = 0

    class _Bot:
        def __init__(self, store, hub, db) -> None:
            self.store = store
            self.hub = hub
            self.db = db
            self.ready = False

        async def start(self, token: str) -> None:
            nonlocal attempts
            assert token == "test-token"
            attempts += 1
            if attempts < 3:
                raise OSError("Cannot connect to host discord.com")
            self.ready = True
            runtime._closing = True  # stop after the successful connection for the test

        def is_ready(self) -> bool:
            return self.ready

        def is_closed(self) -> bool:
            return False

        async def close(self) -> None:
            nonlocal closed
            closed += 1
            self.ready = False

    delays: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        delays.append(seconds)

    monkeypatch.setattr(runtime_module, "KestrelBot", _Bot)
    monkeypatch.setattr(
        runtime_module,
        "asyncio",
        SimpleNamespace(sleep=fake_sleep, CancelledError=asyncio.CancelledError),
    )

    hub = _Hub()
    runtime = BotRuntime.__new__(BotRuntime)
    runtime.store = SimpleNamespace()
    runtime.hub = hub
    runtime.db = SimpleNamespace()
    runtime.bot = None
    runtime._task = None
    runtime._closing = False

    asyncio.run(runtime._run("test-token"))

    assert attempts == 3
    assert delays == [5.0, 10.0]
    assert len(hub.errors) == 2
    assert all("Retrying automatically" in error for error in hub.errors)
    assert closed == 3


def test_rejected_token_does_not_retry_forever(tmp_path, monkeypatch) -> None:
    attempts = 0

    class _RejectedBot:
        def __init__(self, store, hub, db) -> None:
            pass

        async def start(self, token: str) -> None:
            nonlocal attempts
            attempts += 1
            import discord

            raise discord.LoginFailure("bad token")

        def is_ready(self) -> bool:
            return False

        def is_closed(self) -> bool:
            return False

        async def close(self) -> None:
            pass

    monkeypatch.setattr(runtime_module, "KestrelBot", _RejectedBot)
    hub = _Hub()
    runtime = BotRuntime.__new__(BotRuntime)
    runtime.store = SimpleNamespace()
    runtime.hub = hub
    runtime.db = SimpleNamespace()
    runtime.bot = None
    runtime._task = None
    runtime._closing = False

    asyncio.run(runtime._run("bad-token"))

    assert attempts == 1
    assert len(hub.errors) == 1
    assert "rejected the bot token" in hub.errors[0]
