"""Tests for Phase 2.10 — Clarification Inbox (Active Disambiguation).

API-level tests (those importing chronos.ingestion.api) are skipped here because
the api module transitively imports lancedb/pyarrow which require a working numpy
install — the same pre-existing limitation that affects test_shadow_index.py and
test_api.py in this environment.  The DB, disambiguator, and pipeline-hook tests
below run against only aiosqlite + the indexer, so they work everywhere.
"""
from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch

import aiosqlite
import pytest


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_entity(name="Mon", category="Person", facts=None):
    entity = MagicMock()
    entity.name = name
    entity.category = category
    entity.facts = facts or ["met at cafe"]
    return entity


async def _create_test_db(tmp_path):
    """Minimal DB with all tables needed for clarification tests."""
    db_path = tmp_path / "test.db"
    async with aiosqlite.connect(db_path) as db:
        await db.execute("""
            CREATE TABLE entity_candidates (
                name TEXT NOT NULL, category TEXT NOT NULL DEFAULT 'Person',
                mention_count INTEGER NOT NULL DEFAULT 1, vault_paths TEXT NOT NULL DEFAULT '[]',
                source_entry_ids TEXT NOT NULL DEFAULT '[]',
                status TEXT NOT NULL DEFAULT 'candidate',
                first_seen DATETIME NOT NULL, last_seen DATETIME NOT NULL,
                PRIMARY KEY (name, category)
            )
        """)
        await db.execute("""
            CREATE TABLE entities (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL,
                dossier_path TEXT, created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL
            )
        """)
        await db.execute("""
            CREATE TABLE entries (
                id TEXT PRIMARY KEY, timestamp DATETIME NOT NULL, vault_path TEXT NOT NULL,
                entry_type TEXT NOT NULL DEFAULT 'journal', summary TEXT,
                sentiment REAL, indexed_at DATETIME, is_fuzzy INTEGER NOT NULL DEFAULT 0
            )
        """)
        await db.execute("""
            CREATE TABLE entry_entities (
                entry_id TEXT NOT NULL, entity_id TEXT NOT NULL, mention_context TEXT,
                PRIMARY KEY (entry_id, entity_id)
            )
        """)
        await db.execute("""
            CREATE TABLE pending_clarifications (
                id TEXT PRIMARY KEY, source_entry_id TEXT NOT NULL,
                entity_string TEXT NOT NULL, options TEXT NOT NULL DEFAULT '[]',
                status TEXT NOT NULL DEFAULT 'pending', created_at DATETIME NOT NULL,
                resolved_at DATETIME, resolved_to TEXT, last_nudged_at DATETIME
            )
        """)
        await db.execute("""
            CREATE TABLE bot_sessions (
                chat_id INTEGER PRIMARY KEY, last_seen DATETIME NOT NULL
            )
        """)
        await db.commit()
    return db_path


# ---------------------------------------------------------------------------
# Disambiguation detection — DB query tests
# ---------------------------------------------------------------------------

async def test_find_similar_entities_substring_match(tmp_path) -> None:
    """'Mon' should match existing candidate 'Monica' (Mon is in Monica)."""
    from chronos.db import queries as q

    db_path = await _create_test_db(tmp_path)
    mock_settings = MagicMock(db_path=db_path)

    with patch("chronos.db.queries.settings", mock_settings):
        await q.upsert_candidate("Monica", "Person", "vault/journal/2026-01-01.md")
        similar = await q.find_similar_entity_names("Mon")

    assert "Monica" in similar


async def test_find_similar_entities_exact_excluded(tmp_path) -> None:
    """Exact name match should NOT be flagged as ambiguous."""
    from chronos.db import queries as q

    db_path = await _create_test_db(tmp_path)
    mock_settings = MagicMock(db_path=db_path)

    with patch("chronos.db.queries.settings", mock_settings):
        await q.upsert_candidate("Monica", "Person", "vault/journal/2026-01-01.md")
        similar = await q.find_similar_entity_names("Monica")

    assert similar == []


async def test_find_similar_entities_no_match(tmp_path) -> None:
    """Completely unrelated names return empty list."""
    from chronos.db import queries as q

    db_path = await _create_test_db(tmp_path)
    mock_settings = MagicMock(db_path=db_path)

    with patch("chronos.db.queries.settings", mock_settings):
        await q.upsert_candidate("Alice", "Person", "vault/journal/2026-01-01.md")
        similar = await q.find_similar_entity_names("Bob")

    assert similar == []


async def test_find_similar_entities_reverse_substring(tmp_path) -> None:
    """'Monica' should match existing candidate 'Mon' (Mon is in Monica)."""
    from chronos.db import queries as q

    db_path = await _create_test_db(tmp_path)
    mock_settings = MagicMock(db_path=db_path)

    with patch("chronos.db.queries.settings", mock_settings):
        await q.upsert_candidate("Mon", "Person", "vault/journal/2026-01-01.md")
        similar = await q.find_similar_entity_names("Monica")

    assert "Mon" in similar


async def test_find_similar_entities_checks_promoted_entities(tmp_path) -> None:
    """Promoted entities table is also checked for similarity."""
    from chronos.db import queries as q

    db_path = await _create_test_db(tmp_path)
    mock_settings = MagicMock(db_path=db_path)

    with patch("chronos.db.queries.settings", mock_settings):
        # Insert directly into entities (promoted)
        async with aiosqlite.connect(db_path) as db:
            await db.execute(
                "INSERT INTO entities (id, name, category, dossier_path, created_at, updated_at) "
                "VALUES ('e1', 'Monica Cheng', 'Person', NULL, '2026-01-01', '2026-01-01')"
            )
            await db.commit()
        similar = await q.find_similar_entity_names("Monica")

    assert "Monica Cheng" in similar


# ---------------------------------------------------------------------------
# Clarification CRUD tests
# ---------------------------------------------------------------------------

async def test_create_and_get_clarification(tmp_path) -> None:
    from chronos.db import queries as q

    db_path = await _create_test_db(tmp_path)
    mock_settings = MagicMock(db_path=db_path)

    with patch("chronos.db.queries.settings", mock_settings):
        clar_id = await q.create_clarification("entry-1", "Mon", ["Monica", "__new__"])
        clar = await q.get_clarification(clar_id)

    assert clar is not None
    assert clar["entity_string"] == "Mon"
    assert clar["status"] == "pending"
    assert json.loads(clar["options"]) == ["Monica", "__new__"]
    assert clar["source_entry_id"] == "entry-1"
    assert clar_id.startswith("clar_")


async def test_resolve_clarification(tmp_path) -> None:
    from chronos.db import queries as q

    db_path = await _create_test_db(tmp_path)
    mock_settings = MagicMock(db_path=db_path)

    with patch("chronos.db.queries.settings", mock_settings):
        clar_id = await q.create_clarification("entry-1", "Mon", ["Monica", "__new__"])
        await q.resolve_clarification(clar_id, "Monica")
        clar = await q.get_clarification(clar_id)

    assert clar["status"] == "resolved"
    assert clar["resolved_to"] == "Monica"
    assert clar["resolved_at"] is not None


async def test_dismiss_clarification(tmp_path) -> None:
    from chronos.db import queries as q

    db_path = await _create_test_db(tmp_path)
    mock_settings = MagicMock(db_path=db_path)

    with patch("chronos.db.queries.settings", mock_settings):
        clar_id = await q.create_clarification("entry-1", "Mon", ["Monica", "__new__"])
        await q.dismiss_clarification(clar_id)
        clar = await q.get_clarification(clar_id)

    assert clar["status"] == "dismissed"
    assert clar["resolved_at"] is not None


async def test_get_pending_clarifications_filters_by_status(tmp_path) -> None:
    from chronos.db import queries as q

    db_path = await _create_test_db(tmp_path)
    mock_settings = MagicMock(db_path=db_path)

    with patch("chronos.db.queries.settings", mock_settings):
        id1 = await q.create_clarification("entry-1", "Mon", ["Monica", "__new__"])
        id2 = await q.create_clarification("entry-2", "Alex", ["Alexander", "__new__"])
        await q.resolve_clarification(id1, "Monica")

        pending = await q.get_pending_clarifications(status="pending")
        resolved = await q.get_pending_clarifications(status="resolved")

    assert len(pending) == 1
    assert pending[0]["id"] == id2
    assert len(resolved) == 1
    assert resolved[0]["id"] == id1


async def test_mark_clarification_nudged(tmp_path) -> None:
    from chronos.db import queries as q

    db_path = await _create_test_db(tmp_path)
    mock_settings = MagicMock(db_path=db_path)

    with patch("chronos.db.queries.settings", mock_settings):
        clar_id = await q.create_clarification("entry-1", "Mon", ["Monica", "__new__"])
        await q.mark_clarification_nudged(clar_id)
        clar = await q.get_clarification(clar_id)

    assert clar["last_nudged_at"] is not None
    assert clar["status"] == "pending"  # nudging doesn't resolve


# ---------------------------------------------------------------------------
# Bot session tests
# ---------------------------------------------------------------------------

async def test_bot_session_upsert_and_fetch(tmp_path) -> None:
    from chronos.db import queries as q

    db_path = await _create_test_db(tmp_path)
    mock_settings = MagicMock(db_path=db_path)

    with patch("chronos.db.queries.settings", mock_settings):
        await q.upsert_bot_session(12345)
        await q.upsert_bot_session(67890)
        await q.upsert_bot_session(12345)  # update last_seen, no duplicate
        chat_ids = await q.get_bot_chat_ids()

    assert set(chat_ids) == {12345, 67890}


async def test_bot_session_empty_initially(tmp_path) -> None:
    from chronos.db import queries as q

    db_path = await _create_test_db(tmp_path)
    mock_settings = MagicMock(db_path=db_path)

    with patch("chronos.db.queries.settings", mock_settings):
        chat_ids = await q.get_bot_chat_ids()

    assert chat_ids == []


# ---------------------------------------------------------------------------
# Pipeline hook tests (mock lancedb away so they run without the env issue)
# ---------------------------------------------------------------------------

async def test_handle_entity_creates_clarification_when_ambiguous() -> None:
    """When similar entities exist, skip upsert_candidate and queue a clarification."""
    # Import the pipeline module with lancedb mocked out at the sys.modules level
    # before the module is loaded. We import inline so the mock is in place first.
    import sys
    _lancedb_sentinel = object()
    if "chronos.ingestion.pipeline" not in sys.modules:
        with patch.dict("sys.modules", {"lancedb": MagicMock(), "pyarrow": MagicMock()}):
            import chronos.ingestion.pipeline as _pipeline_mod
    else:
        _pipeline_mod = sys.modules["chronos.ingestion.pipeline"]

    entity = _make_entity("Mon")
    with (
        patch(
            "chronos.indexer.disambiguator.find_similar_entities",
            new_callable=AsyncMock,
            return_value=["Monica"],
        ),
        patch.object(_pipeline_mod.queries, "create_clarification", new_callable=AsyncMock) as mock_clar,
        patch.object(_pipeline_mod.queries, "upsert_candidate", new_callable=AsyncMock) as mock_upsert,
    ):
        await _pipeline_mod._handle_entity(entity, "vault/journal/2026-04-07.md", "entry-1")

    mock_clar.assert_called_once_with("entry-1", "Mon", ["Monica", "__new__"])
    mock_upsert.assert_not_called()


async def test_handle_entity_normal_flow_when_unambiguous() -> None:
    """When no similar entities exist, normal candidate upsert proceeds."""
    import sys
    if "chronos.ingestion.pipeline" not in sys.modules:
        with patch.dict("sys.modules", {"lancedb": MagicMock(), "pyarrow": MagicMock()}):
            import chronos.ingestion.pipeline as _pipeline_mod
    else:
        _pipeline_mod = sys.modules["chronos.ingestion.pipeline"]

    entity = _make_entity("Alice")
    with (
        patch(
            "chronos.indexer.disambiguator.find_similar_entities",
            new_callable=AsyncMock,
            return_value=[],
        ),
        patch.object(_pipeline_mod.queries, "create_clarification", new_callable=AsyncMock) as mock_clar,
        patch.object(_pipeline_mod.queries, "upsert_candidate", new_callable=AsyncMock) as mock_upsert,
        patch.object(_pipeline_mod, "sweep_and_promote", new_callable=AsyncMock),
    ):
        mock_upsert.return_value = (1, ["vault/journal/2026-04-07.md"], "candidate")
        await _pipeline_mod._handle_entity(entity, "vault/journal/2026-04-07.md", "entry-1")

    mock_clar.assert_not_called()
    mock_upsert.assert_called_once()
