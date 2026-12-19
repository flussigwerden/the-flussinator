"""Multi-server behavior: slash commands and AI chat work beyond the home guild."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

from bot.client import KestrelBot


class _Tree:
    def __init__(self) -> None:
        self.calls: list[tuple[str, int | None]] = []

    def copy_global_to(self, *, guild) -> None:
        self.calls.append(("copy", int(guild.id)))

    async def sync(self, *, guild=None):
        self.calls.append(("sync", int(guild.id) if guild is not None else None))
        return [object(), object(), object()]


def test_sync_app_commands_syncs_to_every_visible_guild() -> None:
    tree = _Tree()
    bot = SimpleNamespace(tree=tree, guilds=[SimpleNamespace(id=1), SimpleNamespace(id=2)])

    count = asyncio.run(KestrelBot.sync_app_commands(bot))

    assert count == 3
    assert tree.calls == [("copy", 1), ("sync", 1), ("copy", 2), ("sync", 2)]


def test_sync_app_commands_keeps_going_when_one_guild_fails() -> None:
    tree = _Tree()
    original_sync = tree.sync

    async def flaky_sync(*, guild=None):
        if guild is not None and guild.id == 1:
            raise RuntimeError("missing access")
        return await original_sync(guild=guild)

    tree.sync = flaky_sync  # type: ignore[method-assign]
    bot = SimpleNamespace(tree=tree, guilds=[SimpleNamespace(id=1), SimpleNamespace(id=2)])

    count = asyncio.run(KestrelBot.sync_app_commands(bot))

    assert count == 3
    assert ("sync", 2) in tree.calls
