"""Learned corpus persistence, retention and wipe controls."""
from __future__ import annotations

import asyncio

from bot.database import Database


def test_corpus_add_list_wipe_and_retention(tmp_path) -> None:
    async def scenario() -> None:
        db = Database(tmp_path / "state.sqlite3")
        await db.connect()

        assert await db.add_ai_corpus_message(7, 10, 1001, 1, "mika", "hello from mika") is True
        # Duplicate message ids are ignored.
        assert await db.add_ai_corpus_message(7, 10, 1001, 1, "mika", "hello again") is False
        assert await db.add_ai_corpus_message(7, 10, 1002, 2, "rowan", "patch notes are wild")
        assert await db.add_ai_corpus_message(7, 11, 1003, 1, "mika", "other channel line")
        assert await db.add_ai_corpus_message(7, 11, 1004, 2, "rowan", "keep this line")
        assert await db.count_ai_corpus(7) == 4
        assert await db.count_ai_corpus(7, 10) == 2

        rows = await db.list_ai_corpus(7, 10)
        assert len(rows) == 2
        assert {row["author_name"] for row in rows} == {"mika", "rowan"}
        stats = await db.ai_corpus_channel_stats(7)
        assert {int(row["channel_id"]): int(row["messages"]) for row in stats} == {10: 2, 11: 2}

        # Bulk wipe by text pattern (LIKE wildcards are escaped).
        assert await db.clear_ai_corpus(7, pattern="patch") == 1
        assert await db.count_ai_corpus(7) == 3
        assert await db.clear_ai_corpus(7, pattern="%") == 0

        # Opting out removes that member's stored lines immediately.
        await db.set_ai_read_optout(7, 1, True)
        assert await db.is_ai_read_opted_out(7, 1) is True
        assert await db.count_ai_corpus(7) == 1
        assert await db.count_ai_read_optouts(7) == 1
        await db.set_ai_read_optout(7, 1, False)
        assert await db.is_ai_read_opted_out(7, 1) is False

        # Wipe a single message, then a channel, then the rest.
        assert await db.clear_ai_corpus(7, message_id=1004) == 1
        assert await db.count_ai_corpus(7) == 0
        await db.add_ai_corpus_message(7, 11, 2001, 3, "alex", "stale chatter")
        await db.execute(
            "UPDATE ai_corpus SET created_at = ? WHERE message_id = ?",
            ("2000-01-01T00:00:00+00:00", 2001),
        )
        assert await db.purge_ai_corpus(7, days=30) == 1
        assert await db.count_ai_corpus(7) == 0
        await db.add_ai_corpus_message(7, 11, 2002, 3, "alex", "wipe me")
        assert await db.clear_ai_corpus(7, channel_id=11) == 1
        await db.close()

    asyncio.run(scenario())
