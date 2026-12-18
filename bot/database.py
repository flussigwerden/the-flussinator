"""Small SQLite layer for bot state that needs to survive restarts."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import aiosqlite


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


SCHEMA = """
CREATE TABLE IF NOT EXISTS warnings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    moderator_id INTEGER NOT NULL,
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS levels (
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    xp INTEGER NOT NULL DEFAULT 0,
    messages INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (guild_id, user_id)
);

CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    created_at TEXT NOT NULL,
    closed_at TEXT
);

CREATE TABLE IF NOT EXISTS temp_voice (
    channel_id INTEGER PRIMARY KEY,
    guild_id INTEGER NOT NULL,
    owner_id INTEGER NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ai_memory (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    kind TEXT NOT NULL DEFAULT 'fact',
    content TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ai_memory_member ON ai_memory (guild_id, user_id);

CREATE TABLE IF NOT EXISTS ai_memory_optout (
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (guild_id, user_id)
);

CREATE TABLE IF NOT EXISTS ai_channel_locks (
    guild_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    locked_by INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (guild_id, channel_id)
);

CREATE TABLE IF NOT EXISTS ai_behavior_stats (
    guild_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    day TEXT NOT NULL,
    hour INTEGER NOT NULL,
    messages INTEGER NOT NULL DEFAULT 0,
    chars INTEGER NOT NULL DEFAULT 0,
    emojis INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (guild_id, channel_id, day, hour)
);

CREATE INDEX IF NOT EXISTS idx_ai_behavior_guild_day ON ai_behavior_stats (guild_id, day);

CREATE TABLE IF NOT EXISTS ai_corpus (
    guild_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    author_id INTEGER NOT NULL,
    author_name TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (guild_id, message_id)
);

CREATE INDEX IF NOT EXISTS idx_ai_corpus_channel
    ON ai_corpus (guild_id, channel_id, created_at);

CREATE TABLE IF NOT EXISTS ai_generation_optout (
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (guild_id, user_id)
);
"""


class Database:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._db: aiosqlite.Connection | None = None
        self._lock = asyncio.Lock()

    async def connect(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = await aiosqlite.connect(self.path)
        self._db.row_factory = aiosqlite.Row
        await self._db.executescript(SCHEMA)
        await self._db.commit()

    async def close(self) -> None:
        if self._db is not None:
            await self._db.close()
            self._db = None

    @property
    def db(self) -> aiosqlite.Connection:
        if self._db is None:
            raise RuntimeError("Database.connect() has not been called")
        return self._db

    async def fetchone(self, query: str, params: tuple[Any, ...] = ()) -> aiosqlite.Row | None:
        async with self._lock:
            cursor = await self.db.execute(query, params)
            try:
                return await cursor.fetchone()
            finally:
                await cursor.close()

    async def fetchall(self, query: str, params: tuple[Any, ...] = ()) -> list[aiosqlite.Row]:
        async with self._lock:
            cursor = await self.db.execute(query, params)
            try:
                return list(await cursor.fetchall())
            finally:
                await cursor.close()

    async def execute(self, query: str, params: tuple[Any, ...] = ()) -> int:
        async with self._lock:
            cursor = await self.db.execute(query, params)
            await self.db.commit()
            rowid = cursor.lastrowid or 0
            await cursor.close()
            return rowid

    # ------------------------------------------------------------- warnings
    async def add_warning(self, guild_id: int, user_id: int, moderator_id: int, reason: str) -> int:
        await self.execute(
            "INSERT INTO warnings (guild_id, user_id, moderator_id, reason, created_at) VALUES (?, ?, ?, ?, ?)",
            (guild_id, user_id, moderator_id, reason, _now()),
        )
        return await self.count_warnings(guild_id, user_id)

    async def count_warnings(self, guild_id: int, user_id: int) -> int:
        row = await self.fetchone(
            "SELECT COUNT(*) AS total FROM warnings WHERE guild_id = ? AND user_id = ?",
            (guild_id, user_id),
        )
        return int(row["total"]) if row else 0

    async def list_warnings(self, guild_id: int, user_id: int, limit: int = 10) -> list[aiosqlite.Row]:
        return await self.fetchall(
            "SELECT * FROM warnings WHERE guild_id = ? AND user_id = ? ORDER BY id DESC LIMIT ?",
            (guild_id, user_id, limit),
        )

    async def clear_warnings(self, guild_id: int, user_id: int) -> int:
        row = await self.fetchone(
            "SELECT COUNT(*) AS total FROM warnings WHERE guild_id = ? AND user_id = ?",
            (guild_id, user_id),
        )
        await self.execute(
            "DELETE FROM warnings WHERE guild_id = ? AND user_id = ?", (guild_id, user_id)
        )
        return int(row["total"]) if row else 0

    # --------------------------------------------------------------- levels
    async def get_level_row(self, guild_id: int, user_id: int) -> aiosqlite.Row | None:
        return await self.fetchone(
            "SELECT * FROM levels WHERE guild_id = ? AND user_id = ?", (guild_id, user_id)
        )

    async def add_xp(self, guild_id: int, user_id: int, amount: int) -> tuple[int, int]:
        """Add XP and a message count, returning (total_xp, message_count)."""
        async with self._lock:
            await self.db.execute(
                """
                INSERT INTO levels (guild_id, user_id, xp, messages, updated_at)
                VALUES (?, ?, ?, 1, ?)
                ON CONFLICT(guild_id, user_id) DO UPDATE SET
                    xp = xp + excluded.xp,
                    messages = messages + 1,
                    updated_at = excluded.updated_at
                """,
                (guild_id, user_id, amount, _now()),
            )
            await self.db.commit()
            cursor = await self.db.execute(
                "SELECT xp, messages FROM levels WHERE guild_id = ? AND user_id = ?",
                (guild_id, user_id),
            )
            row = await cursor.fetchone()
            await cursor.close()
        if row is None:
            return amount, 1
        return int(row["xp"]), int(row["messages"])

    async def get_leaderboard(self, guild_id: int, limit: int = 10) -> list[aiosqlite.Row]:
        return await self.fetchall(
            "SELECT * FROM levels WHERE guild_id = ? ORDER BY xp DESC LIMIT ?",
            (guild_id, limit),
        )

    async def get_rank(self, guild_id: int, xp: int) -> int:
        row = await self.fetchone(
            "SELECT COUNT(*) AS total FROM levels WHERE guild_id = ? AND xp > ?",
            (guild_id, xp),
        )
        return int(row["total"]) + 1 if row else 1

    # -------------------------------------------------------------- tickets
    async def create_ticket(self, guild_id: int, channel_id: int, user_id: int) -> int:
        return await self.execute(
            "INSERT INTO tickets (guild_id, channel_id, user_id, status, created_at) VALUES (?, ?, ?, 'open', ?)",
            (guild_id, channel_id, user_id, _now()),
        )

    async def count_open_tickets(self, guild_id: int, user_id: int) -> int:
        row = await self.fetchone(
            "SELECT COUNT(*) AS total FROM tickets WHERE guild_id = ? AND user_id = ? AND status = 'open'",
            (guild_id, user_id),
        )
        return int(row["total"]) if row else 0

    async def get_ticket_by_channel(self, channel_id: int) -> aiosqlite.Row | None:
        return await self.fetchone(
            "SELECT * FROM tickets WHERE channel_id = ? AND status = 'open' ORDER BY id DESC LIMIT 1",
            (channel_id,),
        )

    async def close_ticket(self, channel_id: int) -> None:
        await self.execute(
            "UPDATE tickets SET status = 'closed', closed_at = ? WHERE channel_id = ? AND status = 'open'",
            (_now(), channel_id),
        )

    # ----------------------------------------------------------- temp voice
    async def add_temp_voice(self, channel_id: int, guild_id: int, owner_id: int) -> None:
        await self.execute(
            "INSERT OR REPLACE INTO temp_voice (channel_id, guild_id, owner_id, created_at) VALUES (?, ?, ?, ?)",
            (channel_id, guild_id, owner_id, _now()),
        )

    async def remove_temp_voice(self, channel_id: int) -> None:
        await self.execute("DELETE FROM temp_voice WHERE channel_id = ?", (channel_id,))

    async def list_temp_voices(self) -> list[aiosqlite.Row]:
        return await self.fetchall("SELECT * FROM temp_voice")

    # ------------------------------------------------------------- ai memory
    async def add_ai_memory(self, guild_id: int, user_id: int, kind: str, content: str) -> int:
        """Store one durable note, updating instead of duplicating an exact match."""
        existing = await self.fetchone(
            "SELECT id FROM ai_memory WHERE guild_id = ? AND user_id = ? AND lower(content) = lower(?)",
            (guild_id, user_id, content),
        )
        now = _now()
        if existing:
            await self.execute(
                "UPDATE ai_memory SET kind = ?, updated_at = ? WHERE id = ?",
                (kind, now, int(existing["id"])),
            )
            return int(existing["id"])
        return await self.execute(
            "INSERT INTO ai_memory (guild_id, user_id, kind, content, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (guild_id, user_id, kind, content, now, now),
        )

    async def list_ai_memory(
        self, guild_id: int, user_id: int, limit: int = 40
    ) -> list[aiosqlite.Row]:
        return await self.fetchall(
            "SELECT * FROM ai_memory WHERE guild_id = ? AND user_id = ? "
            "ORDER BY updated_at DESC LIMIT ?",
            (guild_id, user_id, limit),
        )

    async def count_ai_memory(self, guild_id: int, user_id: int | None = None) -> int:
        if user_id is None:
            row = await self.fetchone(
                "SELECT COUNT(*) AS total FROM ai_memory WHERE guild_id = ?", (guild_id,)
            )
        else:
            row = await self.fetchone(
                "SELECT COUNT(*) AS total FROM ai_memory WHERE guild_id = ? AND user_id = ?",
                (guild_id, user_id),
            )
        return int(row["total"]) if row else 0

    async def count_ai_memory_members(self, guild_id: int) -> int:
        row = await self.fetchone(
            "SELECT COUNT(DISTINCT user_id) AS total FROM ai_memory WHERE guild_id = ?",
            (guild_id,),
        )
        return int(row["total"]) if row else 0

    async def clear_ai_memory(self, guild_id: int, user_id: int | None = None) -> int:
        total = await self.count_ai_memory(guild_id, user_id)
        if user_id is None:
            await self.execute("DELETE FROM ai_memory WHERE guild_id = ?", (guild_id,))
        else:
            await self.execute(
                "DELETE FROM ai_memory WHERE guild_id = ? AND user_id = ?", (guild_id, user_id)
            )
        return total

    async def ai_memory_overview(self, guild_id: int, limit: int = 12) -> list[aiosqlite.Row]:
        return await self.fetchall(
            "SELECT * FROM ai_memory WHERE guild_id = ? ORDER BY updated_at DESC LIMIT ?",
            (guild_id, limit),
        )

    async def purge_ai_memory(self, guild_id: int, days: int) -> int:
        """Delete notes older than the configured retention window."""
        before = await self.count_ai_memory(guild_id)
        cutoff = datetime.now(timezone.utc).timestamp() - max(1, days) * 86400
        cutoff_iso = datetime.fromtimestamp(cutoff, timezone.utc).isoformat()
        await self.execute(
            "DELETE FROM ai_memory WHERE guild_id = ? AND updated_at < ?", (guild_id, cutoff_iso)
        )
        after = await self.count_ai_memory(guild_id)
        return max(0, before - after)

    async def is_ai_opted_out(self, guild_id: int, user_id: int) -> bool:
        row = await self.fetchone(
            "SELECT 1 FROM ai_memory_optout WHERE guild_id = ? AND user_id = ?", (guild_id, user_id)
        )
        return row is not None

    async def set_ai_optout(self, guild_id: int, user_id: int, opted_out: bool) -> None:
        if opted_out:
            await self.execute(
                "INSERT OR REPLACE INTO ai_memory_optout (guild_id, user_id, created_at) "
                "VALUES (?, ?, ?)",
                (guild_id, user_id, _now()),
            )
        else:
            await self.execute(
                "DELETE FROM ai_memory_optout WHERE guild_id = ? AND user_id = ?",
                (guild_id, user_id),
            )

    # ---------------------------------------------------------- ai channel locks
    async def lock_ai_channel(self, guild_id: int, channel_id: int, locked_by: int) -> bool:
        """Lock a channel for AI chat. Returns False if it was already locked."""
        existing = await self.fetchone(
            "SELECT 1 FROM ai_channel_locks WHERE guild_id = ? AND channel_id = ?",
            (guild_id, channel_id),
        )
        if existing is not None:
            return False
        await self.execute(
            "INSERT INTO ai_channel_locks (guild_id, channel_id, locked_by, created_at) "
            "VALUES (?, ?, ?, ?)",
            (guild_id, channel_id, locked_by, _now()),
        )
        return True

    async def unlock_ai_channel(self, guild_id: int, channel_id: int) -> bool:
        """Unlock a channel for AI chat. Returns False if it wasn't locked."""
        existing = await self.fetchone(
            "SELECT 1 FROM ai_channel_locks WHERE guild_id = ? AND channel_id = ?",
            (guild_id, channel_id),
        )
        if existing is None:
            return False
        await self.execute(
            "DELETE FROM ai_channel_locks WHERE guild_id = ? AND channel_id = ?",
            (guild_id, channel_id),
        )
        return True

    async def is_ai_channel_locked(self, guild_id: int, channel_id: int) -> bool:
        row = await self.fetchone(
            "SELECT 1 FROM ai_channel_locks WHERE guild_id = ? AND channel_id = ?",
            (guild_id, channel_id),
        )
        return row is not None

    async def list_ai_channel_locks(self, guild_id: int) -> list[aiosqlite.Row]:
        return await self.fetchall(
            "SELECT * FROM ai_channel_locks WHERE guild_id = ? ORDER BY created_at ASC",
            (guild_id,),
        )

    # ------------------------------------------------------- ai behavior stats
    async def record_ai_observations(
        self, rows: list[tuple[int, int, str, int, int, int, int]]
    ) -> None:
        """Upsert aggregate samples: (guild, channel, day, hour, msgs, chars, emojis)."""
        if not rows:
            return
        async with self._lock:
            await self.db.executemany(
                """
                INSERT INTO ai_behavior_stats
                    (guild_id, channel_id, day, hour, messages, chars, emojis)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(guild_id, channel_id, day, hour) DO UPDATE SET
                    messages = messages + excluded.messages,
                    chars = chars + excluded.chars,
                    emojis = emojis + excluded.emojis
                """,
                rows,
            )
            await self.db.commit()

    async def load_ai_behavior(
        self, guild_id: int, days: int = 30
    ) -> tuple[dict[int, int], dict[int, tuple[int, int, int]]]:
        """Return (hour_counts, {channel_id: (messages, chars, emojis)})."""
        cutoff = (datetime.now(timezone.utc).date() - timedelta(days=max(1, days))).isoformat()
        hour_rows = await self.fetchall(
            "SELECT hour, SUM(messages) AS messages FROM ai_behavior_stats "
            "WHERE guild_id = ? AND day >= ? GROUP BY hour",
            (guild_id, cutoff),
        )
        channel_rows = await self.fetchall(
            "SELECT channel_id, SUM(messages) AS messages, SUM(chars) AS chars, "
            "SUM(emojis) AS emojis FROM ai_behavior_stats "
            "WHERE guild_id = ? AND day >= ? GROUP BY channel_id",
            (guild_id, cutoff),
        )
        hours = {int(row["hour"]): int(row["messages"] or 0) for row in hour_rows}
        channels = {
            int(row["channel_id"]): (
                int(row["messages"] or 0),
                int(row["chars"] or 0),
                int(row["emojis"] or 0),
            )
            for row in channel_rows
        }
        return hours, channels

    async def purge_ai_behavior(self, guild_id: int, days: int = 30) -> None:
        cutoff = (datetime.now(timezone.utc).date() - timedelta(days=max(1, days))).isoformat()
        await self.execute(
            "DELETE FROM ai_behavior_stats WHERE guild_id = ? AND day < ?", (guild_id, cutoff)
        )

    # ------------------------------------------------------- ai learned corpus
    async def add_ai_corpus_message(
        self,
        guild_id: int,
        channel_id: int,
        message_id: int,
        author_id: int,
        author_name: str,
        content: str,
    ) -> bool:
        """Store one opted-in message for learned generation (deduplicated)."""
        async with self._lock:
            cursor = await self.db.execute(
                "INSERT OR IGNORE INTO ai_corpus "
                "(guild_id, channel_id, message_id, author_id, author_name, content, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    int(guild_id),
                    int(channel_id),
                    int(message_id),
                    int(author_id),
                    str(author_name)[:64],
                    str(content)[:600],
                    _now(),
                ),
            )
            await self.db.commit()
            inserted = cursor.rowcount > 0
            await cursor.close()
            return inserted

    async def list_ai_corpus(
        self,
        guild_id: int,
        channel_id: int | None = None,
        *,
        limit: int = 4000,
    ) -> list[aiosqlite.Row]:
        if channel_id is None:
            return await self.fetchall(
                "SELECT * FROM ai_corpus WHERE guild_id = ? ORDER BY created_at DESC LIMIT ?",
                (int(guild_id), int(limit)),
            )
        return await self.fetchall(
            "SELECT * FROM ai_corpus WHERE guild_id = ? AND channel_id = ? "
            "ORDER BY created_at DESC LIMIT ?",
            (int(guild_id), int(channel_id), int(limit)),
        )

    async def ai_corpus_channel_stats(self, guild_id: int) -> list[aiosqlite.Row]:
        return await self.fetchall(
            "SELECT channel_id, COUNT(*) AS messages, MIN(created_at) AS oldest, "
            "MAX(created_at) AS newest FROM ai_corpus WHERE guild_id = ? "
            "GROUP BY channel_id ORDER BY messages DESC",
            (int(guild_id),),
        )

    async def count_ai_corpus(self, guild_id: int, channel_id: int | None = None) -> int:
        if channel_id is None:
            row = await self.fetchone(
                "SELECT COUNT(*) AS total FROM ai_corpus WHERE guild_id = ?", (int(guild_id),)
            )
        else:
            row = await self.fetchone(
                "SELECT COUNT(*) AS total FROM ai_corpus WHERE guild_id = ? AND channel_id = ?",
                (int(guild_id), int(channel_id)),
            )
        return int(row["total"]) if row else 0

    async def purge_ai_corpus(self, guild_id: int, days: int = 30) -> int:
        """Delete learned messages older than the retention window."""
        cutoff = (
            datetime.now(timezone.utc) - timedelta(days=max(1, int(days)))
        ).isoformat()
        async with self._lock:
            cursor = await self.db.execute(
                "DELETE FROM ai_corpus WHERE guild_id = ? AND created_at < ?",
                (int(guild_id), cutoff),
            )
            await self.db.commit()
            removed = cursor.rowcount or 0
            await cursor.close()
            return int(removed)

    async def clear_ai_corpus(
        self,
        guild_id: int,
        *,
        channel_id: int | None = None,
        pattern: str | None = None,
        user_id: int | None = None,
        message_id: int | None = None,
    ) -> int:
        """Wipe learned messages by channel, member, message id or text pattern."""
        conditions = ["guild_id = ?"]
        params: list[Any] = [int(guild_id)]
        if channel_id is not None:
            conditions.append("channel_id = ?")
            params.append(int(channel_id))
        if user_id is not None:
            conditions.append("author_id = ?")
            params.append(int(user_id))
        if message_id is not None:
            conditions.append("message_id = ?")
            params.append(int(message_id))
        if pattern:
            escaped = (
                str(pattern).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            )
            conditions.append("content LIKE ? ESCAPE '\\'")
            params.append(f"%{escaped}%")
        query = "DELETE FROM ai_corpus WHERE " + " AND ".join(conditions)
        async with self._lock:
            cursor = await self.db.execute(query, tuple(params))
            await self.db.commit()
            removed = cursor.rowcount or 0
            await cursor.close()
            return int(removed)

    async def is_ai_read_opted_out(self, guild_id: int, user_id: int) -> bool:
        row = await self.fetchone(
            "SELECT 1 FROM ai_generation_optout WHERE guild_id = ? AND user_id = ?",
            (int(guild_id), int(user_id)),
        )
        return row is not None

    async def set_ai_read_optout(self, guild_id: int, user_id: int, opted_out: bool) -> None:
        if opted_out:
            await self.execute(
                "INSERT OR IGNORE INTO ai_generation_optout (guild_id, user_id, created_at) "
                "VALUES (?, ?, ?)",
                (int(guild_id), int(user_id), _now()),
            )
            # Existing learned lines from this member are removed immediately.
            await self.clear_ai_corpus(guild_id, user_id=user_id)
        else:
            await self.execute(
                "DELETE FROM ai_generation_optout WHERE guild_id = ? AND user_id = ?",
                (int(guild_id), int(user_id)),
            )

    async def count_ai_read_optouts(self, guild_id: int) -> int:
        row = await self.fetchone(
            "SELECT COUNT(*) AS total FROM ai_generation_optout WHERE guild_id = ?",
            (int(guild_id),),
        )
        return int(row["total"]) if row else 0
