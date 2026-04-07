from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from chronos.config import settings
from chronos.db import queries
from chronos.db.schema import init_db
from chronos.indexer.agent import index_session
from chronos.indexer.dossier import sweep_and_promote
from chronos.vault.writer import append_chat_exchange, append_journal
from chronos.vector.store import upsert

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Journal path — write + immediate indexing
# ---------------------------------------------------------------------------

async def ingest_journal(raw_text: str, timestamp: datetime | None = None, is_fuzzy: bool = False) -> str:
    """Journal pipeline: vault write → SQLite insert → immediate AI index → vector store.

    Returns the created entry_id.
    """
    if timestamp is None:
        timestamp = datetime.now(timezone.utc)

    await init_db()

    vault_path = append_journal(raw_text, timestamp)
    entry_id = await queries.insert_entry(timestamp, vault_path, entry_type="journal", is_fuzzy=is_fuzzy)
    logger.info("Journal entry created: %s", entry_id)

    await _run_indexer(entry_id, raw_text, timestamp, vault_path)
    return entry_id


# ---------------------------------------------------------------------------
# Chat path — vault write only (indexing handled by scheduler)
# ---------------------------------------------------------------------------

async def save_chat_exchange(
    user_text: str,
    bot_reply: str,
    timestamp: datetime | None = None,
) -> str:
    """Chat pipeline: append exchange to chat vault + unindexed SQLite record.

    No AI indexing — that is deferred to the scheduler.
    Returns the created entry_id.
    """
    if timestamp is None:
        timestamp = datetime.now(timezone.utc)

    await init_db()

    vault_path = append_chat_exchange(user_text, bot_reply, timestamp)
    entry_id = await queries.insert_entry(timestamp, vault_path, entry_type="chat")
    logger.debug("Chat exchange saved: %s", entry_id)
    return entry_id


# ---------------------------------------------------------------------------
# Scheduled chat indexing
# ---------------------------------------------------------------------------

async def index_pending_chat() -> int:
    """Find all unindexed chat entries, group them into sessions, and index each session.

    Returns the number of entries indexed.
    """
    await init_db()
    pending = await queries.list_unindexed_chat_entries()
    if not pending:
        return 0

    sessions = _group_into_sessions(pending, gap_minutes=60)
    owner_name = await _get_owner_name()
    indexed = 0
    for session_entries in sessions:
        raw_text = _read_session_text(session_entries)
        if not raw_text.strip():
            continue
        ts = datetime.fromisoformat(session_entries[0]["timestamp"])
        try:
            result = await index_session(raw_text, ts, owner_name=owner_name)
        except Exception:
            logger.exception("Indexer failed for chat session starting at %s", ts)
            continue

        for entry in session_entries:
            await queries.update_entry_index(entry["id"], result.summary, result.sentiment)
            for entity in result.entities:
                await _handle_entity(entity, entry["vault_path"], entry["id"], entry["timestamp"])
            try:
                await upsert(entry["id"], result.summary, ts)
            except Exception:
                logger.exception("Vector upsert failed for chat entry %s", entry["id"])
            await _run_graph_upsert(result, entry["id"], ts, entry["vault_path"])
            indexed += 1

    logger.info("Indexed %d pending chat entries.", indexed)
    return indexed


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _group_into_sessions(
    entries: list[dict],
    gap_minutes: int = 60,
) -> list[list[dict]]:
    """Group entries into sessions where consecutive entries are within gap_minutes."""
    from datetime import timedelta

    sessions: list[list[dict]] = []
    current: list[dict] = []
    for entry in entries:
        ts = datetime.fromisoformat(entry["timestamp"])
        if current:
            prev_ts = datetime.fromisoformat(current[-1]["timestamp"])
            if ts - prev_ts > timedelta(minutes=gap_minutes):
                sessions.append(current)
                current = []
        current.append(entry)
    if current:
        sessions.append(current)
    return sessions


def _read_session_text(entries: list[dict]) -> str:
    """Read vault content for a list of entries and concatenate."""
    parts: list[str] = []
    for entry in entries:
        path = settings.data_dir / entry["vault_path"]
        if path.exists():
            parts.append(path.read_text(encoding="utf-8"))
    return "\n".join(parts)


def _write_dossier(name: str, category: str, facts: list[str]) -> str:
    """Write or update a JSON dossier file for an entity. Returns relative path."""
    slug = name.lower().replace(" ", "_")
    folder = (
        settings.entities_dir / "people"
        if category == "Person"
        else settings.entities_dir / category.lower()
    )
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{slug}.json"

    existing: dict = {}
    if path.exists():
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass

    existing.setdefault("name", name)
    existing.setdefault("category", category)
    existing_facts: list[str] = existing.get("facts", [])
    for fact in facts:
        if fact not in existing_facts:
            existing_facts.append(fact)
    existing["facts"] = existing_facts

    path.write_text(json.dumps(existing, indent=2, ensure_ascii=False), encoding="utf-8")
    return str(path.relative_to(settings.data_dir))


async def _handle_entity(entity, vault_path: str, entry_id: str, entry_timestamp: str = "") -> None:
    """Route an extracted entity through the candidate/promotion logic."""
    from chronos.indexer.disambiguator import find_similar_entities

    # If this name was previously merged into another entity, silently redirect.
    canonical = await queries.resolve_alias(entity.name, entity.category)
    if canonical:
        logger.info("Entity '%s' is an alias for '%s' — redirecting", entity.name, canonical[0])
        entity.name, entity.category = canonical

    similar = await find_similar_entities(entity.name)
    if similar:
        options = similar + ["__new__"]
        await queries.create_clarification(entry_id, entity.name, options)
        logger.info("Ambiguous entity '%s' queued for clarification (similar: %s)", entity.name, similar)
        return  # defer all linking until user resolves

    mention_count, vault_paths, status = await queries.upsert_candidate(
        entity.name, entity.category, vault_path, entry_id, entry_timestamp
    )

    if status == "promoted":
        # Already has a full dossier — just append new facts
        dossier_path = _write_dossier(entity.name, entity.category, entity.facts)
        entity_id = await queries.upsert_entity(entity.name, entity.category, dossier_path)
        await queries.link_entry_entity(entry_id, entity_id, ", ".join(entity.facts[:2]))

    elif mention_count >= settings.entity_promotion_threshold:
        # Just crossed the threshold — sweep all vault paths and synthesize a dossier
        try:
            dossier_path = await sweep_and_promote(entity.name, entity.category, vault_paths)
        except Exception:
            logger.exception("Dossier sweep failed for %s", entity.name)
            return
        await queries.mark_candidate_promoted(entity.name, entity.category)
        entity_id = await queries.upsert_entity(entity.name, entity.category, dossier_path)
        await queries.link_entry_entity(entry_id, entity_id, ", ".join(entity.facts[:2]))
    # else: still a candidate, nothing further to do


def _map_category_to_node_type(category: str) -> str:
    """Map indexer entity categories to graph node types."""
    return {"Person": "Person", "Place": "Location", "Project": "Concept", "Topic": "Concept"}.get(
        category, "Concept"
    )


async def _run_graph_upsert(result, entry_id: str, timestamp: datetime, vault_path: str) -> None:
    """Upsert extracted triplets into the Kuzu graph."""
    if not result.triplets:
        return
    try:
        from chronos.graph.store import Triplet, upsert_triplets

        graph_triplets = [
            Triplet(
                subject=t.subject,
                subject_type=_map_category_to_node_type(t.subject_type),
                relation=t.relation,
                object=t.object,
                object_type=_map_category_to_node_type(t.object_type),
                date=t.date,
            )
            for t in result.triplets
        ]
        await upsert_triplets(
            graph_triplets,
            entry_id,
            timestamp.isoformat()[:10],
            vault_path,
        )
    except Exception:
        logger.exception("Graph upsert failed for entry %s", entry_id)


async def _get_owner_name() -> str:
    """Return the configured owner name from DB, env, or empty string."""
    name = await queries.get_setting("owner_name")
    return name or settings.owner_name


async def _run_indexer(entry_id: str, raw_text: str, timestamp: datetime, vault_path: str) -> None:
    """Shared indexing logic: AI extract → SQLite update → entity candidate routing → vector."""
    owner_name = await _get_owner_name()
    try:
        result = await index_session(raw_text, timestamp, owner_name=owner_name)
    except Exception:
        logger.exception("Indexer failed for entry %s", entry_id)
        return

    await queries.update_entry_index(entry_id, result.summary, result.sentiment)

    ts_str = timestamp.isoformat()
    for entity in result.entities:
        await _handle_entity(entity, vault_path, entry_id, ts_str)

    try:
        await upsert(entry_id, result.summary, timestamp)
    except Exception:
        logger.exception("Vector upsert failed for entry %s", entry_id)

    await _run_graph_upsert(result, entry_id, timestamp, vault_path)
