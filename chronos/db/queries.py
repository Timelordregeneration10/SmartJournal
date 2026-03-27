from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import aiosqlite

from chronos.config import settings


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


async def insert_entry(timestamp: datetime, vault_path: str, entry_type: str = "journal") -> str:
    entry_id = str(uuid.uuid4())
    async with aiosqlite.connect(settings.db_path) as db:
        await db.execute(
            "INSERT INTO entries (id, timestamp, vault_path, entry_type) VALUES (?, ?, ?, ?)",
            (entry_id, timestamp.isoformat(), vault_path, entry_type),
        )
        await db.commit()
    return entry_id


async def update_entry_index(
    entry_id: str,
    summary: str,
    sentiment: float,
) -> None:
    async with aiosqlite.connect(settings.db_path) as db:
        await db.execute(
            "UPDATE entries SET summary=?, sentiment=?, indexed_at=? WHERE id=?",
            (summary, sentiment, _now(), entry_id),
        )
        await db.commit()


async def upsert_entity(name: str, category: str, dossier_path: str) -> str:
    async with aiosqlite.connect(settings.db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id FROM entities WHERE name=? AND category=?", (name, category)
        ) as cur:
            row = await cur.fetchone()

        if row:
            entity_id = row["id"]
            await db.execute(
                "UPDATE entities SET updated_at=?, dossier_path=? WHERE id=?",
                (_now(), dossier_path, entity_id),
            )
        else:
            entity_id = str(uuid.uuid4())
            now = _now()
            await db.execute(
                "INSERT INTO entities (id, name, category, dossier_path, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (entity_id, name, category, dossier_path, now, now),
            )
        await db.commit()
    return entity_id


async def link_entry_entity(entry_id: str, entity_id: str, context: str) -> None:
    async with aiosqlite.connect(settings.db_path) as db:
        await db.execute(
            "INSERT OR REPLACE INTO entry_entities (entry_id, entity_id, mention_context) "
            "VALUES (?, ?, ?)",
            (entry_id, entity_id, context),
        )
        await db.commit()


async def get_entry(entry_id: str) -> dict[str, Any] | None:
    async with aiosqlite.connect(settings.db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM entries WHERE id=?", (entry_id,)) as cur:
            row = await cur.fetchone()
    return dict(row) if row else None


async def list_unindexed_chat_entries() -> list[dict[str, Any]]:
    """Return all chat entries that have not yet been indexed (indexed_at IS NULL)."""
    async with aiosqlite.connect(settings.db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM entries WHERE entry_type='chat' AND indexed_at IS NULL ORDER BY timestamp ASC"
        ) as cur:
            rows = await cur.fetchall()
    return [dict(r) for r in rows]


async def get_entries_by_ids(entry_ids: list[str]) -> list[dict[str, Any]]:
    """Fetch multiple entries by ID, preserving vector-search order."""
    if not entry_ids:
        return []
    placeholders = ",".join("?" * len(entry_ids))
    async with aiosqlite.connect(settings.db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            f"SELECT * FROM entries WHERE id IN ({placeholders})", entry_ids
        ) as cur:
            rows = await cur.fetchall()
    by_id = {dict(r)["id"]: dict(r) for r in rows}
    return [by_id[eid] for eid in entry_ids if eid in by_id]


async def list_entries_range(date_from: str, date_to: str) -> list[dict[str, Any]]:
    """Return all entries between two YYYY-MM-DD dates (inclusive), ordered by timestamp ASC."""
    async with aiosqlite.connect(settings.db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM entries WHERE date(timestamp) >= ? AND date(timestamp) <= ? ORDER BY timestamp ASC",
            (date_from, date_to),
        ) as cur:
            rows = await cur.fetchall()
    return [dict(r) for r in rows]


async def get_date_range() -> tuple[str, str] | None:
    """Return (earliest_date, latest_date) of all entries, or None if DB is empty."""
    async with aiosqlite.connect(settings.db_path) as db:
        async with db.execute(
            "SELECT date(MIN(timestamp)), date(MAX(timestamp)) FROM entries"
        ) as cur:
            row = await cur.fetchone()
    if row and row[0]:
        return (row[0], row[1])
    return None


async def list_entries(date: str | None = None, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
    query = "SELECT id, timestamp, vault_path, summary, sentiment, indexed_at FROM entries"
    params: list[Any] = []
    if date:
        query += " WHERE date(timestamp) = ?"
        params.append(date)
    query += " ORDER BY timestamp DESC LIMIT ? OFFSET ?"
    params += [limit, offset]

    async with aiosqlite.connect(settings.db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(query, params) as cur:
            rows = await cur.fetchall()
    return [dict(r) for r in rows]
