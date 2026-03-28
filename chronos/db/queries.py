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


async def insert_entry(timestamp: datetime, vault_path: str, entry_type: str = "journal", is_fuzzy: bool = False) -> str:
    entry_id = str(uuid.uuid4())
    async with aiosqlite.connect(settings.db_path) as db:
        await db.execute(
            "INSERT INTO entries (id, timestamp, vault_path, entry_type, is_fuzzy) VALUES (?, ?, ?, ?, ?)",
            (entry_id, timestamp.isoformat(), vault_path, entry_type, int(is_fuzzy)),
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


async def upsert_candidate(name: str, category: str, vault_path: str) -> tuple[int, list[str], str]:
    """Increment mention count and append vault_path. Returns (new_count, vault_paths, status)."""
    now = _now()
    async with aiosqlite.connect(settings.db_path) as db:
        db.row_factory = aiosqlite.Row
        # Insert if not exists (already-promoted rows are left alone by the UPDATE below)
        await db.execute(
            "INSERT OR IGNORE INTO entity_candidates (name, category, mention_count, vault_paths, status, first_seen, last_seen) "
            "VALUES (?, ?, 0, '[]', 'candidate', ?, ?)",
            (name, category, now, now),
        )
        # Fetch current row
        async with db.execute(
            "SELECT mention_count, vault_paths, status FROM entity_candidates WHERE name=? AND category=?",
            (name, category),
        ) as cur:
            row = await cur.fetchone()
        current_paths: list[str] = json.loads(row["vault_paths"])
        if vault_path not in current_paths:
            current_paths.append(vault_path)
        new_count = row["mention_count"] + 1
        await db.execute(
            "UPDATE entity_candidates SET mention_count=?, vault_paths=?, last_seen=? WHERE name=? AND category=?",
            (new_count, json.dumps(current_paths), now, name, category),
        )
        await db.commit()
        # Re-fetch status (may still be 'promoted' if previously promoted)
        async with db.execute(
            "SELECT mention_count, vault_paths, status FROM entity_candidates WHERE name=? AND category=?",
            (name, category),
        ) as cur:
            row = await cur.fetchone()
    return (row["mention_count"], json.loads(row["vault_paths"]), row["status"])


async def mark_candidate_promoted(name: str, category: str) -> None:
    """Set status='promoted' for a candidate."""
    async with aiosqlite.connect(settings.db_path) as db:
        await db.execute(
            "UPDATE entity_candidates SET status='promoted' WHERE name=? AND category=?",
            (name, category),
        )
        await db.commit()


async def get_candidate(name: str, category: str) -> dict | None:
    """Fetch a single candidate row, or None."""
    async with aiosqlite.connect(settings.db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM entity_candidates WHERE name=? AND category=?",
            (name, category),
        ) as cur:
            row = await cur.fetchone()
    return dict(row) if row else None


async def list_candidates(status: str | None = None) -> list[dict[str, Any]]:
    """Return all candidate rows, optionally filtered by status."""
    query = "SELECT * FROM entity_candidates"
    params: list[Any] = []
    if status:
        query += " WHERE status=?"
        params.append(status)
    query += " ORDER BY mention_count DESC"
    async with aiosqlite.connect(settings.db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(query, params) as cur:
            rows = await cur.fetchall()
    return [dict(r) for r in rows]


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


async def get_entity_mention_entries(
    name: str,
    date_from: str | None = None,
    date_to: str | None = None,
) -> list[dict[str, Any]]:
    """Return all entries linked to a promoted entity by name, ordered by timestamp ASC.

    JOINs entries ← entry_entities ← entities WHERE LOWER(entities.name) = LOWER(?).
    """
    sql = """
        SELECT DISTINCT e.*
        FROM entries e
        JOIN entry_entities ee ON e.id = ee.entry_id
        JOIN entities en ON ee.entity_id = en.id
        WHERE LOWER(en.name) = LOWER(?)
    """
    params: list[Any] = [name]
    if date_from:
        sql += " AND date(e.timestamp) >= ?"
        params.append(date_from)
    if date_to:
        sql += " AND date(e.timestamp) <= ?"
        params.append(date_to)
    sql += " ORDER BY e.timestamp ASC"

    async with aiosqlite.connect(settings.db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(sql, params) as cur:
            rows = await cur.fetchall()
    return [dict(r) for r in rows]


async def list_entries(date: str | None = None, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
    query = "SELECT id, timestamp, vault_path, summary, sentiment, indexed_at, is_fuzzy FROM entries"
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
