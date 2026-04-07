"""Tests for Phase 2.5 — Shadow Index (Lazy Entity Loading)."""
from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch

import aiosqlite
import pytest
from httpx import ASGITransport, AsyncClient

from chronos.ingestion.api import app
from chronos.ingestion.pipeline import _handle_entity


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_entity(name="Sarah", category="Person", facts=None):
    entity = MagicMock()
    entity.name = name
    entity.category = category
    entity.facts = facts or ["works at Acme", "met at conference"]
    return entity


@pytest.fixture
async def api_client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


# ---------------------------------------------------------------------------
# Pipeline unit tests
# ---------------------------------------------------------------------------

async def test_candidate_stays_below_threshold() -> None:
    """Entity below threshold: no dossier write, no upsert_entity."""
    entity = _make_entity()
    with (
        patch("chronos.ingestion.pipeline.queries.upsert_candidate", new_callable=AsyncMock) as mock_upsert,
        patch("chronos.ingestion.pipeline.sweep_and_promote", new_callable=AsyncMock) as mock_sweep,
        patch("chronos.ingestion.pipeline.queries.upsert_entity", new_callable=AsyncMock) as mock_entity,
        patch("chronos.ingestion.pipeline._write_dossier") as mock_dossier,
    ):
        mock_upsert.return_value = (1, ["vault/journal/2026-01-01.md"], "candidate")
        await _handle_entity(entity, "vault/journal/2026-01-01.md", "entry-1")

    mock_sweep.assert_not_called()
    mock_entity.assert_not_called()
    mock_dossier.assert_not_called()


async def test_candidate_promoted_on_threshold() -> None:
    """Entity hitting threshold: sweep triggered, candidate marked promoted, entity upserted."""
    entity = _make_entity()
    vault_paths = [
        "vault/journal/2026-01-01.md",
        "vault/journal/2026-01-15.md",
        "vault/journal/2026-02-01.md",
    ]
    with (
        patch("chronos.ingestion.pipeline.queries.upsert_candidate", new_callable=AsyncMock) as mock_upsert,
        patch("chronos.ingestion.pipeline.sweep_and_promote", new_callable=AsyncMock) as mock_sweep,
        patch("chronos.ingestion.pipeline.queries.mark_candidate_promoted", new_callable=AsyncMock) as mock_mark,
        patch("chronos.ingestion.pipeline.queries.upsert_entity", new_callable=AsyncMock) as mock_entity,
        patch("chronos.ingestion.pipeline.queries.link_entry_entity", new_callable=AsyncMock),
    ):
        mock_upsert.return_value = (3, vault_paths, "candidate")
        mock_sweep.return_value = "entities/people/sarah.json"
        mock_entity.return_value = "entity-uuid-123"

        await _handle_entity(entity, vault_paths[-1], "entry-3")

    mock_sweep.assert_called_once_with("Sarah", "Person", vault_paths)
    mock_mark.assert_called_once_with("Sarah", "Person")
    mock_entity.assert_called_once_with("Sarah", "Person", "entities/people/sarah.json")


async def test_already_promoted_updates_dossier() -> None:
    """Already-promoted entity: _write_dossier called, sweep NOT called."""
    entity = _make_entity()
    with (
        patch("chronos.ingestion.pipeline.queries.upsert_candidate", new_callable=AsyncMock) as mock_upsert,
        patch("chronos.ingestion.pipeline.sweep_and_promote", new_callable=AsyncMock) as mock_sweep,
        patch("chronos.ingestion.pipeline._write_dossier") as mock_dossier,
        patch("chronos.ingestion.pipeline.queries.upsert_entity", new_callable=AsyncMock) as mock_entity,
        patch("chronos.ingestion.pipeline.queries.link_entry_entity", new_callable=AsyncMock),
    ):
        mock_upsert.return_value = (5, ["vault/journal/2026-01-01.md"], "promoted")
        mock_dossier.return_value = "entities/people/sarah.json"
        mock_entity.return_value = "entity-uuid-123"

        await _handle_entity(entity, "vault/journal/2026-03-01.md", "entry-5")

    mock_sweep.assert_not_called()
    mock_dossier.assert_called_once_with("Sarah", "Person", entity.facts)
    mock_entity.assert_called_once()


# ---------------------------------------------------------------------------
# DB integration test
# ---------------------------------------------------------------------------

async def test_upsert_candidate_merges_paths(tmp_path) -> None:
    """upsert_candidate called twice with different paths → mention_count=2, both paths present."""
    from chronos.db import queries as q
    from unittest.mock import MagicMock

    db_path = tmp_path / "test.db"
    mock_settings = MagicMock()
    mock_settings.db_path = db_path

    with patch("chronos.db.queries.settings", mock_settings):
        # Create table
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
            await db.commit()

        count1, paths1, status1 = await q.upsert_candidate("Alice", "Person", "vault/journal/2026-01-01.md", "entry-1")
        count2, paths2, status2 = await q.upsert_candidate("Alice", "Person", "vault/journal/2026-01-15.md", "entry-2")

    assert count2 == 2
    assert "vault/journal/2026-01-01.md" in paths2
    assert "vault/journal/2026-01-15.md" in paths2
    assert status2 == "candidate"


# ---------------------------------------------------------------------------
# API endpoint tests
# ---------------------------------------------------------------------------

async def test_manual_promote_endpoint(api_client: AsyncClient) -> None:
    candidate_row = {
        "name": "Sarah", "category": "Person",
        "mention_count": 1,
        "vault_paths": json.dumps(["vault/journal/2026-01-01.md"]),
        "status": "candidate",
        "first_seen": "2026-01-01T10:00:00",
        "last_seen": "2026-01-01T10:00:00",
    }
    with (
        patch("chronos.ingestion.api.get_candidate", new_callable=AsyncMock) as mock_get,
        patch("chronos.indexer.dossier.sweep_and_promote", new_callable=AsyncMock) as mock_sweep,
        patch("chronos.ingestion.api.mark_candidate_promoted", new_callable=AsyncMock),
        patch("chronos.ingestion.api.upsert_entity", new_callable=AsyncMock),
    ):
        mock_get.return_value = candidate_row
        mock_sweep.return_value = "entities/people/sarah.json"

        resp = await api_client.post("/entities/promote", json={"name": "Sarah", "category": "Person"})

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "promoted"
    assert body["dossier_path"] == "entities/people/sarah.json"
    mock_sweep.assert_called_once()


async def test_manual_promote_not_found(api_client: AsyncClient) -> None:
    with patch("chronos.ingestion.api.get_candidate", new_callable=AsyncMock) as mock_get:
        mock_get.return_value = None
        resp = await api_client.post("/entities/promote", json={"name": "Nobody", "category": "Person"})

    assert resp.status_code == 404


async def test_manual_promote_already_promoted(api_client: AsyncClient) -> None:
    candidate_row = {
        "name": "Sarah", "category": "Person",
        "mention_count": 5,
        "vault_paths": json.dumps(["vault/journal/2026-01-01.md"]),
        "status": "promoted",
        "first_seen": "2026-01-01T10:00:00",
        "last_seen": "2026-03-01T10:00:00",
    }
    with (
        patch("chronos.ingestion.api.get_candidate", new_callable=AsyncMock) as mock_get,
        patch("chronos.indexer.dossier.sweep_and_promote", new_callable=AsyncMock) as mock_sweep,
    ):
        mock_get.return_value = candidate_row
        resp = await api_client.post("/entities/promote", json={"name": "Sarah", "category": "Person"})

    assert resp.status_code == 200
    assert resp.json()["status"] == "already_promoted"
    mock_sweep.assert_not_called()
