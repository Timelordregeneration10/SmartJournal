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


async def upsert_candidate(
    name: str, category: str, vault_path: str, entry_id: str = "", entry_timestamp: str = ""
) -> tuple[int, list[str], str]:
    """Upsert an entity candidate. mention_count only increments once per unique entry_id.

    Case-insensitive: if a candidate already exists with the same name (different casing)
    and category, the stored canonical name is used instead of the incoming variant.
    First-seen casing wins.

    entry_timestamp (ISO string) is used for first_seen/last_seen so they reflect
    the journal date, not the DB clock. Falls back to now() when not provided.

    Returns (mention_count, vault_paths, status).
    """
    now = _now()
    ts = entry_timestamp or now
    async with aiosqlite.connect(settings.db_path) as db:
        db.row_factory = aiosqlite.Row

        # Resolve to canonical casing — first-seen wins
        async with db.execute(
            "SELECT name FROM entity_candidates WHERE LOWER(name)=LOWER(?) AND category=?",
            (name, category),
        ) as cur:
            existing = await cur.fetchone()
        if existing:
            name = existing["name"]

        await db.execute(
            "INSERT OR IGNORE INTO entity_candidates "
            "(name, category, mention_count, vault_paths, source_entry_ids, status, first_seen, last_seen) "
            "VALUES (?, ?, 0, '[]', '[]', 'candidate', ?, ?)",
            (name, category, ts, ts),
        )
        async with db.execute(
            "SELECT mention_count, vault_paths, source_entry_ids, status "
            "FROM entity_candidates WHERE name=? AND category=?",
            (name, category),
        ) as cur:
            row = await cur.fetchone()

        current_paths: list[str] = json.loads(row["vault_paths"])
        source_ids: list[str] = json.loads(row["source_entry_ids"] or "[]")

        if vault_path and vault_path not in current_paths:
            current_paths.append(vault_path)

        # Only count this entry once — idempotent on re-index
        if entry_id and entry_id not in source_ids:
            source_ids.append(entry_id)
            new_count = row["mention_count"] + 1
        else:
            new_count = row["mention_count"]

        await db.execute(
            "UPDATE entity_candidates SET mention_count=?, vault_paths=?, source_entry_ids=?, last_seen=? "
            "WHERE name=? AND category=?",
            (new_count, json.dumps(current_paths), json.dumps(source_ids), ts, name, category),
        )
        await db.commit()
        async with db.execute(
            "SELECT mention_count, vault_paths, status FROM entity_candidates WHERE name=? AND category=?",
            (name, category),
        ) as cur:
            row = await cur.fetchone()
    return (row["mention_count"], json.loads(row["vault_paths"]), row["status"])


async def update_candidate_category(name: str, old_category: str, new_category: str) -> None:
    """Change the category of a candidate (re-inserts with new PK, merges if target exists)."""
    async with aiosqlite.connect(settings.db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM entity_candidates WHERE name=? AND category=?",
            (name, old_category),
        ) as cur:
            old_row = await cur.fetchone()
        if not old_row:
            return

        async with db.execute(
            "SELECT * FROM entity_candidates WHERE name=? AND category=?",
            (name, new_category),
        ) as cur:
            existing = await cur.fetchone()

        if existing:
            # Merge old into existing target
            old_paths: list[str] = json.loads(old_row["vault_paths"])
            tgt_paths: list[str] = json.loads(existing["vault_paths"])
            merged_paths = tgt_paths + [p for p in old_paths if p not in tgt_paths]
            old_ids: list[str] = json.loads(old_row["source_entry_ids"] or "[]")
            tgt_ids: list[str] = json.loads(existing["source_entry_ids"] or "[]")
            merged_ids = tgt_ids + [i for i in old_ids if i not in tgt_ids]
            await db.execute(
                "UPDATE entity_candidates SET vault_paths=?, source_entry_ids=?, mention_count=?, last_seen=? "
                "WHERE name=? AND category=?",
                (json.dumps(merged_paths), json.dumps(merged_ids), len(merged_ids) or existing["mention_count"],
                 _now(), name, new_category),
            )
        else:
            await db.execute(
                "INSERT INTO entity_candidates "
                "(name, category, mention_count, vault_paths, source_entry_ids, status, first_seen, last_seen) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (name, new_category, old_row["mention_count"], old_row["vault_paths"],
                 old_row["source_entry_ids"] or "[]", old_row["status"],
                 old_row["first_seen"], old_row["last_seen"]),
            )

        await db.execute(
            "DELETE FROM entity_candidates WHERE name=? AND category=?", (name, old_category)
        )
        # Keep entities table in sync if promoted
        await db.execute(
            "UPDATE entities SET category=?, updated_at=? WHERE LOWER(name)=LOWER(?) AND category=?",
            (new_category, _now(), name, old_category),
        )
        await db.commit()


async def remove_entry_from_candidates(entry_id: str) -> None:
    """Undo a single entry's contribution to entity_candidates before re-indexing.

    Decrements mention_count for every candidate that lists this entry_id in
    source_entry_ids, removes the entry_id from that list, and deletes any
    candidate whose count drops to zero and is still 'candidate'.
    """
    async with aiosqlite.connect(settings.db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT name, category, mention_count, source_entry_ids "
            "FROM entity_candidates WHERE source_entry_ids LIKE ?",
            (f"%{entry_id}%",),
        ) as cur:
            rows = await cur.fetchall()

        for row in rows:
            source_ids: list[str] = json.loads(row["source_entry_ids"] or "[]")
            if entry_id not in source_ids:
                continue
            source_ids.remove(entry_id)
            new_count = max(0, row["mention_count"] - 1)
            if new_count == 0:
                await db.execute(
                    "DELETE FROM entity_candidates WHERE name=? AND category=? AND status='candidate'",
                    (row["name"], row["category"]),
                )
            else:
                await db.execute(
                    "UPDATE entity_candidates SET mention_count=?, source_entry_ids=? "
                    "WHERE name=? AND category=?",
                    (new_count, json.dumps(source_ids), row["name"], row["category"]),
                )
        await db.commit()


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


async def set_candidate_hidden(name: str, category: str, hidden: bool) -> None:
    """Show or hide an entity candidate."""
    async with aiosqlite.connect(settings.db_path) as db:
        await db.execute(
            "UPDATE entity_candidates SET hidden=? WHERE name=? AND category=?",
            (int(hidden), name, category),
        )
        await db.commit()


async def list_candidates(status: str | None = None, include_hidden: bool = False) -> list[dict[str, Any]]:
    """Return candidate rows, optionally filtered by status. Hidden rows excluded by default."""
    conditions: list[str] = []
    params: list[Any] = []
    if status:
        conditions.append("status=?")
        params.append(status)
    if not include_hidden:
        conditions.append("hidden=0")
    query = "SELECT * FROM entity_candidates"
    if conditions:
        query += " WHERE " + " AND ".join(conditions)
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


async def merge_entity_candidates(
    source_name: str,
    source_category: str,
    target_name: str,
    target_category: str,
) -> int:
    """Absorb source into target.

    - Merges vault_paths from source into target.
    - Moves entry_entities rows that reference the source promoted entity to the target.
    - Deletes source from entity_candidates and entities.

    Returns the number of entry_entities rows re-pointed.
    """
    async with aiosqlite.connect(settings.db_path) as db:
        db.row_factory = aiosqlite.Row

        # Fetch source candidate
        async with db.execute(
            "SELECT vault_paths FROM entity_candidates WHERE name=? AND category=?",
            (source_name, source_category),
        ) as cur:
            src_row = await cur.fetchone()
        if not src_row:
            return 0

        src_paths: list[str] = json.loads(src_row["vault_paths"])

        # Merge vault_paths into target candidate (upsert if target doesn't exist yet)
        async with db.execute(
            "SELECT vault_paths, mention_count FROM entity_candidates WHERE name=? AND category=?",
            (target_name, target_category),
        ) as cur:
            tgt_row = await cur.fetchone()

        now = _now()
        if tgt_row:
            tgt_paths: list[str] = json.loads(tgt_row["vault_paths"])
            merged_paths = tgt_paths + [p for p in src_paths if p not in tgt_paths]
            new_count = tgt_row["mention_count"] + len(src_paths)
            await db.execute(
                "UPDATE entity_candidates SET vault_paths=?, mention_count=?, last_seen=? WHERE name=? AND category=?",
                (json.dumps(merged_paths), new_count, now, target_name, target_category),
            )
        else:
            await db.execute(
                "INSERT INTO entity_candidates (name, category, mention_count, vault_paths, status, first_seen, last_seen) "
                "VALUES (?, ?, ?, ?, 'candidate', ?, ?)",
                (target_name, target_category, len(src_paths), json.dumps(src_paths), now, now),
            )

        # Move entry_entities: find source entity id and target entity id (if promoted)
        entries_moved = 0
        async with db.execute(
            "SELECT id FROM entities WHERE LOWER(name)=LOWER(?) AND category=?",
            (source_name, source_category),
        ) as cur:
            src_entity = await cur.fetchone()

        async with db.execute(
            "SELECT id FROM entities WHERE LOWER(name)=LOWER(?) AND category=?",
            (target_name, target_category),
        ) as cur:
            tgt_entity = await cur.fetchone()

        if src_entity:
            src_entity_id = src_entity["id"]
            if tgt_entity:
                tgt_entity_id = tgt_entity["id"]
                # Re-point entry_entities rows; use INSERT OR REPLACE to handle duplicates.
                async with db.execute(
                    "SELECT entry_id, mention_context FROM entry_entities WHERE entity_id=?",
                    (src_entity_id,),
                ) as cur:
                    ee_rows = await cur.fetchall()
                for ee in ee_rows:
                    await db.execute(
                        "INSERT OR REPLACE INTO entry_entities (entry_id, entity_id, mention_context) VALUES (?, ?, ?)",
                        (ee["entry_id"], tgt_entity_id, ee["mention_context"]),
                    )
                    entries_moved += 1
                await db.execute(
                    "DELETE FROM entry_entities WHERE entity_id=?", (src_entity_id,)
                )
            # Delete source from entities table
            await db.execute("DELETE FROM entities WHERE id=?", (src_entity_id,))

        # Delete source candidate row
        await db.execute(
            "DELETE FROM entity_candidates WHERE name=? AND category=?",
            (source_name, source_category),
        )

        # Permanently record the alias so future ingestion auto-routes to target
        await db.execute(
            "INSERT INTO entity_aliases "
            "(alias_name, alias_category, canonical_name, canonical_category, created_at) "
            "VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(alias_name, alias_category) DO UPDATE SET "
            "canonical_name=excluded.canonical_name, canonical_category=excluded.canonical_category",
            (source_name, source_category, target_name, target_category, now),
        )

        await db.commit()
    return entries_moved


async def delete_entry(entry_id: str, vault_path: str) -> None:
    """Hard-delete an entry and all dependent rows. Does NOT touch LanceDB or Kuzu graph."""
    async with aiosqlite.connect(settings.db_path) as db:
        db.row_factory = aiosqlite.Row
        # Use source_entry_ids (per-entry) rather than vault_path (per-day shared file)
        # to avoid wiping entity candidates shared by other entries in the same daily file.
        async with db.execute(
            "SELECT name, category, mention_count, source_entry_ids, vault_paths "
            "FROM entity_candidates WHERE source_entry_ids LIKE ?",
            (f"%{entry_id}%",),
        ) as cur:
            candidate_rows = await cur.fetchall()

        for row in candidate_rows:
            source_ids: list[str] = json.loads(row["source_entry_ids"] or "[]")
            if entry_id not in source_ids:
                continue
            source_ids.remove(entry_id)
            new_count = max(0, row["mention_count"] - 1)

            if new_count == 0:
                # No remaining entries reference this candidate — safe to delete
                await db.execute(
                    "DELETE FROM entity_candidates WHERE name=? AND category=? AND status='candidate'",
                    (row["name"], row["category"]),
                )
            else:
                # Remove vault_path only if no remaining sources could be in that file
                current_paths: list[str] = json.loads(row["vault_paths"])
                # Conservative: keep vault_path unless there are no source entries left at all
                new_paths = [p for p in current_paths if p != vault_path] if not source_ids else current_paths
                await db.execute(
                    "UPDATE entity_candidates SET mention_count=?, source_entry_ids=?, vault_paths=? "
                    "WHERE name=? AND category=?",
                    (new_count, json.dumps(source_ids), json.dumps(new_paths),
                     row["name"], row["category"]),
                )

        await db.execute("DELETE FROM entry_entities WHERE entry_id=?", (entry_id,))
        await db.execute(
            "DELETE FROM pending_clarifications WHERE source_entry_id=?", (entry_id,)
        )
        await db.execute("DELETE FROM entries WHERE id=?", (entry_id,))
        await db.commit()


async def upsert_alias(
    alias_name: str,
    alias_category: str,
    canonical_name: str,
    canonical_category: str,
) -> None:
    """Record that alias_name is a permanent alias for canonical_name after a merge."""
    async with aiosqlite.connect(settings.db_path) as db:
        await db.execute(
            "INSERT INTO entity_aliases "
            "(alias_name, alias_category, canonical_name, canonical_category, created_at) "
            "VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(alias_name, alias_category) DO UPDATE SET "
            "canonical_name=excluded.canonical_name, canonical_category=excluded.canonical_category",
            (alias_name, alias_category, canonical_name, canonical_category, _now()),
        )
        await db.commit()


async def resolve_alias(name: str, category: str) -> tuple[str, str] | None:
    """Return (canonical_name, canonical_category) if this name is a known alias, else None."""
    async with aiosqlite.connect(settings.db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT canonical_name, canonical_category FROM entity_aliases "
            "WHERE LOWER(alias_name)=LOWER(?) AND alias_category=?",
            (name, category),
        ) as cur:
            row = await cur.fetchone()
    return (row["canonical_name"], row["canonical_category"]) if row else None


async def find_similar_entity_names(name: str) -> list[str]:
    """Return distinct entity names (from candidates + entities) that are substrings of `name`
    or that contain `name` as a substring, excluding exact case-insensitive matches."""
    name_lower = name.lower()
    results: set[str] = set()
    async with aiosqlite.connect(settings.db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT DISTINCT name FROM entity_candidates") as cur:
            rows = await cur.fetchall()
        for row in rows:
            existing = row["name"]
            el = existing.lower()
            if el != name_lower and (name_lower in el or el in name_lower):
                results.add(existing)
        async with db.execute("SELECT DISTINCT name FROM entities") as cur:
            rows = await cur.fetchall()
        for row in rows:
            existing = row["name"]
            el = existing.lower()
            if el != name_lower and (name_lower in el or el in name_lower):
                results.add(existing)
    return sorted(results)


async def create_clarification(source_entry_id: str, entity_string: str, options: list[str]) -> str:
    """Create a pending clarification row. Returns the new id."""
    import uuid as _uuid
    clar_id = "clar_" + str(_uuid.uuid4())[:8]
    now = _now()
    async with aiosqlite.connect(settings.db_path) as db:
        await db.execute(
            "INSERT INTO pending_clarifications "
            "(id, source_entry_id, entity_string, options, status, created_at) "
            "VALUES (?, ?, ?, ?, 'pending', ?)",
            (clar_id, source_entry_id, entity_string, json.dumps(options), now),
        )
        await db.commit()
    return clar_id


async def get_clarification(clar_id: str) -> dict[str, Any] | None:
    async with aiosqlite.connect(settings.db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM pending_clarifications WHERE id=?", (clar_id,)
        ) as cur:
            row = await cur.fetchone()
    return dict(row) if row else None


async def get_pending_clarifications(status: str | None = "pending") -> list[dict[str, Any]]:
    """Return clarifications, optionally filtered by status."""
    query = "SELECT * FROM pending_clarifications"
    params: list[Any] = []
    if status:
        query += " WHERE status=?"
        params.append(status)
    query += " ORDER BY created_at ASC"
    async with aiosqlite.connect(settings.db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(query, params) as cur:
            rows = await cur.fetchall()
    return [dict(r) for r in rows]


async def resolve_clarification(clar_id: str, resolved_to: str) -> None:
    """Mark a clarification as resolved."""
    async with aiosqlite.connect(settings.db_path) as db:
        await db.execute(
            "UPDATE pending_clarifications SET status='resolved', resolved_to=?, resolved_at=? WHERE id=?",
            (resolved_to, _now(), clar_id),
        )
        await db.commit()


async def dismiss_clarification(clar_id: str) -> None:
    async with aiosqlite.connect(settings.db_path) as db:
        await db.execute(
            "UPDATE pending_clarifications SET status='dismissed', resolved_at=? WHERE id=?",
            (_now(), clar_id),
        )
        await db.commit()


async def mark_clarification_nudged(clar_id: str) -> None:
    async with aiosqlite.connect(settings.db_path) as db:
        await db.execute(
            "UPDATE pending_clarifications SET last_nudged_at=? WHERE id=?",
            (_now(), clar_id),
        )
        await db.commit()


async def upsert_bot_session(chat_id: int) -> None:
    async with aiosqlite.connect(settings.db_path) as db:
        await db.execute(
            "INSERT INTO bot_sessions (chat_id, last_seen) VALUES (?, ?) "
            "ON CONFLICT(chat_id) DO UPDATE SET last_seen=excluded.last_seen",
            (chat_id, _now()),
        )
        await db.commit()


async def get_bot_chat_ids() -> list[int]:
    async with aiosqlite.connect(settings.db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT chat_id FROM bot_sessions") as cur:
            rows = await cur.fetchall()
    return [row["chat_id"] for row in rows]


async def set_entry_fuzzy(entry_id: str, is_fuzzy: bool) -> None:
    """Update the is_fuzzy flag on an entry without re-indexing."""
    async with aiosqlite.connect(settings.db_path) as db:
        await db.execute(
            "UPDATE entries SET is_fuzzy=? WHERE id=?",
            (int(is_fuzzy), entry_id),
        )
        await db.commit()


async def clear_entry_entities(entry_id: str) -> None:
    """Remove all entity links for an entry (used before re-indexing)."""
    async with aiosqlite.connect(settings.db_path) as db:
        await db.execute("DELETE FROM entry_entities WHERE entry_id=?", (entry_id,))
        await db.commit()


async def get_setting(key: str) -> str | None:
    """Return a value from app_settings, or None if not set."""
    async with aiosqlite.connect(settings.db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT value FROM app_settings WHERE key=?", (key,)) as cur:
            row = await cur.fetchone()
    return row["value"] if row else None


async def set_setting(key: str, value: str) -> None:
    """Insert or update a key in app_settings."""
    async with aiosqlite.connect(settings.db_path) as db:
        await db.execute(
            "INSERT INTO app_settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )
        await db.commit()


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
