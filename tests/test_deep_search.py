"""Tests for POST /deep-search endpoint (Phase 3.1)."""
from __future__ import annotations

import json
import time
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from chronos.ingestion.api import app


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def test_deep_search_happy_path(client: AsyncClient, tmp_path: Path) -> None:
    q1_entries = [
        {"id": "e1", "timestamp": "2026-01-15T10:00:00", "vault_path": "vault/journal/2026-01-15.md"}
    ]
    q2_entries = [
        {"id": "e2", "timestamp": "2026-04-10T10:00:00", "vault_path": "vault/journal/2026-04-10.md"}
    ]

    worker_results = [
        {"quarter": "2026-Q1", "evidence": ["Jan 15: tense 1:1 with boss"], "sentiment": -0.5, "low_signal": False},
        {"quarter": "2026-Q2", "evidence": ["Apr 10: boss praised my work"], "sentiment": 0.8, "low_signal": False},
    ]

    # Use tmp cache path so tests don't pollute real cache
    fake_cache = tmp_path / "deep_searches.json"

    with (
        patch("chronos.indexer.deep_search.get_date_range", new_callable=AsyncMock) as mock_range,
        patch("chronos.indexer.deep_search._generate_directive", new_callable=AsyncMock) as mock_dir,
        patch("chronos.indexer.deep_search.list_entries_range", new_callable=AsyncMock) as mock_entries,
        patch("chronos.indexer.deep_search._run_worker", new_callable=AsyncMock) as mock_worker,
        patch("chronos.indexer.deep_search._synthesize", new_callable=AsyncMock) as mock_synth,
        patch("chronos.indexer.deep_search._find_entity_facts", return_value=[]),
        patch("chronos.indexer.deep_search._fetch_quarter_text", return_value="some journal text"),
        patch("chronos.indexer.deep_search._cache_path", return_value=fake_cache),
    ):
        mock_range.return_value = ("2026-01-01", "2026-06-30")
        mock_dir.return_value = "Look for mentions of boss, stress, praise."
        # Two quarters have entries, rest are empty
        mock_entries.side_effect = [q1_entries, q2_entries, [], []]
        mock_worker.side_effect = worker_results
        mock_synth.return_value = "Your relationship with your boss evolved from tense to positive."

        resp = await client.post(
            "/deep-search",
            json={"query": "How has my relationship with my boss evolved?"},
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["answer"] == "Your relationship with your boss evolved from tense to positive."
    assert len(body["fact_sheets"]) == 2
    assert body["cached"] is False
    assert "sources" in body


async def test_deep_search_empty_db(client: AsyncClient, tmp_path: Path) -> None:
    fake_cache = tmp_path / "deep_searches.json"

    with (
        patch("chronos.indexer.deep_search.get_date_range", new_callable=AsyncMock) as mock_range,
        patch("chronos.indexer.deep_search._cache_path", return_value=fake_cache),
    ):
        mock_range.return_value = None

        resp = await client.post(
            "/deep-search",
            json={"query": "How has my relationship with my boss evolved?"},
        )

    assert resp.status_code == 200
    body = resp.json()
    assert "no entries" in body["answer"].lower()
    assert body["fact_sheets"] == []
    assert body["cached"] is False


async def test_deep_search_cache_hit(client: AsyncClient, tmp_path: Path) -> None:
    fake_cache = tmp_path / "deep_searches.json"

    # Pre-seed the cache
    cached_result = {
        "query": "How has my relationship with my boss evolved?",
        "answer": "Cached: relationship improved over time.",
        "fact_sheets": [{"quarter": "2026-Q1", "evidence": [], "sentiment": None, "low_signal": True}],
        "sources": [],
        "_cached_at": time.time(),  # fresh timestamp
    }
    cache_data = {
        # Compute the same key the code will compute
        __import__("hashlib").md5("How has my relationship with my boss evolved?|None|None".encode()).hexdigest(): cached_result
    }
    fake_cache.write_text(json.dumps(cache_data))

    with (
        patch("chronos.indexer.deep_search.get_date_range", new_callable=AsyncMock) as mock_range,
        patch("chronos.indexer.deep_search._generate_directive", new_callable=AsyncMock) as mock_dir,
        patch("chronos.indexer.deep_search._cache_path", return_value=fake_cache),
    ):
        resp = await client.post(
            "/deep-search",
            json={"query": "How has my relationship with my boss evolved?"},
        )
        # These should not have been called
        mock_range.assert_not_called()
        mock_dir.assert_not_called()

    assert resp.status_code == 200
    body = resp.json()
    assert body["cached"] is True
    assert body["answer"] == "Cached: relationship improved over time."
