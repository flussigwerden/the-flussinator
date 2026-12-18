"""SQLite persistence tests for AI channel locks and aggregate behavior stats."""
from __future__ import annotations

import asyncio

from bot.database import Database


def test_ai_channel_locks_persist_across_restarts(tmp_path) -> None:
    async def scenario() -> None:
        path = tmp_path / "state.sqlite3"
        db = Database(path)
        await db.connect()
        assert await db.lock_ai_channel(42, 100, 7) is True
        assert await db.lock_ai_channel(42, 100, 8) is False
        assert await db.is_ai_channel_locked(42, 100) is True
        assert await db.is_ai_channel_locked(99, 100) is False
        assert [int(row["channel_id"]) for row in await db.list_ai_channel_locks(42)] == [100]
        assert await db.unlock_ai_channel(42, 100) is True
        assert await db.unlock_ai_channel(42, 100) is False
        await db.lock_ai_channel(42, 200, 7)
        await db.close()

        reopened = Database(path)
        await reopened.connect()
        assert await reopened.is_ai_channel_locked(42, 200) is True
        assert await reopened.is_ai_channel_locked(42, 100) is False
        await reopened.unlock_ai_channel(42, 200)
        await reopened.close()

    asyncio.run(scenario())


def test_behavior_stats_aggregate_upsert_load_and_purge(tmp_path) -> None:
    async def scenario() -> None:
        db = Database(tmp_path / "state.sqlite3")
        await db.connect()
        today = __import__("datetime").datetime.now(__import__("datetime").timezone.utc).date().isoformat()
        await db.record_ai_observations([(42, 100, today, 21, 2, 90, 3)])
        await db.record_ai_observations([(42, 100, today, 21, 1, 40, 0)])
        await db.record_ai_observations([(42, 100, "2020-01-01", 10, 9, 999, 99)])

        hours, channels = await db.load_ai_behavior(42, days=30)
        assert hours == {21: 3}
        assert channels == {100: (3, 130, 3)}

        await db.purge_ai_behavior(42, days=30)
        row = await db.fetchone(
            "SELECT COUNT(*) AS total FROM ai_behavior_stats WHERE guild_id = 42"
        )
        assert row is not None and int(row["total"]) == 1  # recent row kept, old row purged
        await db.close()

    asyncio.run(scenario())
