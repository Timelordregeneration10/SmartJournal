"""Tests for Phase 5 — Fuzzy Backfill (Temporal Anchors)."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import aiosqlite
import pytest
from httpx import ASGITransport, AsyncClient

from chronos.ingestion.api import app
from chronos.indexer.temporal import ResolveResult, resolve_fuzzy_date


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_hit(entry_id: str, timestamp: str, summary: str) -> dict:
    return {"entry_id": entry_id, "timestamp": timestamp, "summary": summary}


@pytest.fixture
async def api_client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


# ---------------------------------------------------------------------------
# Temporal Reconciler unit tests
# ---------------------------------------------------------------------------

async def test_resolve_returns_suggested_date() -> None:
    """Resolve with anchor entries: should return a high-confidence suggested date."""
    hits = [
        _make_hit("e1", "2025-07-10T08:00:00", "Ran 20 miles — marathon training milestone"),
        _make_hit("e2", "2025-07-15T09:00:00", "Team dinner after the long run"),
    ]
    gpt_response = MagicMock()
    gpt_response.choices[0].message.content = (
        '{"suggested_date": "2025-07-15", "reasoning": "Two marathon-related entries in July 2025.", "confidence": "high"}'
    )

    with (
        patch("chronos.indexer.temporal.vector_search", new_callable=AsyncMock) as mock_search,
        patch("chronos.indexer.temporal.get_date_range", new_callable=AsyncMock) as mock_range,
        patch("chronos.indexer.temporal._get_client") as mock_client_fn,
    ):
        mock_search.return_value = hits
        mock_range.return_value = ("2025-01-01", "2026-03-28")
        mock_client = AsyncMock()
        mock_client.chat.completions.create = AsyncMock(return_value=gpt_response)
        mock_client_fn.return_value = mock_client

        result = await resolve_fuzzy_date(
            "We had a great team dinner after the long run",
            "last summer during the marathon"
        )

    assert result.suggested_date == "2025-07-15"
    assert result.confidence == "high"
    assert len(result.anchor_entries) == 2


async def test_resolve_empty_journal() -> None:
    """When there are no entries, resolve should return low confidence and not crash."""
    gpt_response = MagicMock()
    gpt_response.choices[0].message.content = (
        '{"suggested_date": "2025-07-01", "reasoning": "Estimating from relative hint.", "confidence": "low"}'
    )

    with (
        patch("chronos.indexer.temporal.vector_search", new_callable=AsyncMock) as mock_search,
        patch("chronos.indexer.temporal.get_date_range", new_callable=AsyncMock) as mock_range,
        patch("chronos.indexer.temporal._get_client") as mock_client_fn,
    ):
        mock_search.return_value = []
        mock_range.return_value = None
        mock_client = AsyncMock()
        mock_client.chat.completions.create = AsyncMock(return_value=gpt_response)
        mock_client_fn.return_value = mock_client

        result = await resolve_fuzzy_date("Some old memory", "about a year ago")

    assert result.confidence == "low"
    assert result.anchor_entries == []
    assert result.suggested_date  # some date returned


# ---------------------------------------------------------------------------
# DB integration test
# ---------------------------------------------------------------------------

async def test_ingest_fuzzy_flag_stored(tmp_path) -> None:
    """insert_entry with is_fuzzy=True → row has is_fuzzy=1."""
    from chronos.db import queries as q
    from datetime import datetime, timezone

    db_path = tmp_path / "test.db"
    mock_settings = MagicMock()
    mock_settings.db_path = db_path

    with patch("chronos.db.queries.settings", mock_settings):
        async with aiosqlite.connect(db_path) as db:
            await db.execute("""
                CREATE TABLE entries (
                    id TEXT PRIMARY KEY, timestamp DATETIME NOT NULL,
                    vault_path TEXT NOT NULL, entry_type TEXT NOT NULL DEFAULT 'journal',
                    summary TEXT, sentiment REAL, indexed_at DATETIME,
                    is_fuzzy INTEGER NOT NULL DEFAULT 0
                )
            """)
            await db.commit()

        ts = datetime(2025, 7, 15, tzinfo=timezone.utc)
        entry_id = await q.insert_entry(ts, "vault/journal/2025-07-15.md", is_fuzzy=True)

        async with aiosqlite.connect(db_path) as db:
            async with db.execute("SELECT is_fuzzy FROM entries WHERE id=?", (entry_id,)) as cur:
                row = await cur.fetchone()

    assert row is not None
    assert row[0] == 1


# ---------------------------------------------------------------------------
# API endpoint test
# ---------------------------------------------------------------------------

async def test_resolve_time_endpoint(api_client: AsyncClient) -> None:
    """POST /resolve-time returns suggested_date, reasoning, confidence, anchor_entries."""
    mock_result = ResolveResult(
        suggested_date="2025-07-15",
        reasoning="Found marathon entries in July 2025.",
        confidence="high",
        anchor_entries=[{"entry_id": "e1", "timestamp": "2025-07-15T08:00:00", "summary": "Marathon run"}],
    )

    with patch("chronos.indexer.temporal.resolve_fuzzy_date", new_callable=AsyncMock) as mock_resolve:
        mock_resolve.return_value = mock_result
        resp = await api_client.post(
            "/resolve-time",
            json={"text": "Team dinner after the race", "fuzzy_date": "last summer"},
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["suggested_date"] == "2025-07-15"
    assert body["confidence"] == "high"
    assert isinstance(body["anchor_entries"], list)
    mock_resolve.assert_called_once()
