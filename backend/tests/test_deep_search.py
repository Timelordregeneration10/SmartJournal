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
        patch("chronos.indexer.deep_search._fetch_window_text", return_value="some journal text"),
        patch("chronos.indexer.deep_search._cache_path", return_value=fake_cache),
    ):
        mock_range.return_value = ("2026-01-01", "2026-06-30")
        mock_dir.return_value = {"directive": "Look for mentions of boss, stress, praise.", "mode": "quarterly", "entity_name": None}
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


# ---------------------------------------------------------------------------
# Phase 3.6 — Anchor & Zoom tests
# ---------------------------------------------------------------------------

async def test_anchor_windows_returns_origins_peak_current() -> None:
    """Given entries spanning 18 months, _anchor_windows returns Origins, Peak, and Current State."""
    from datetime import date, timedelta
    from chronos.indexer.deep_search import _anchor_windows

    # Entries: first in Jan 2024, peak in Aug 2024 (5 mentions), recent in Jun 2025
    first = date(2024, 1, 10)
    peak = date(2024, 8, 15)
    recent = date(2025, 6, 20)
    entries = (
        [{"timestamp": first.isoformat() + "T10:00:00"}] +
        [{"timestamp": (peak + timedelta(days=i)).isoformat() + "T10:00:00"} for i in range(5)] +
        [{"timestamp": recent.isoformat() + "T10:00:00"}]
    )

    with patch("chronos.indexer.deep_search.get_entity_mention_entries", new_callable=AsyncMock) as mock_get:
        mock_get.return_value = entries
        windows = await _anchor_windows("Iris", None, None)

    labels = [w["label"] for w in windows]
    assert "Origins" in labels
    assert any(l.startswith("Peak") for l in labels)
    assert "Current State" in labels


def test_mention_trend_detects_tapering() -> None:
    """_mention_trend classifies tapering when recent half-year has far fewer mentions."""
    from chronos.indexer.deep_search import _mention_trend

    # 10 mentions in 2024-H1, 1 mention in 2024-H2 → tapering, not active
    entries = (
        [{"timestamp": f"2024-0{m}-15T10:00:00"} for m in range(1, 7)] * 2 +  # H1 x10 approx
        [{"timestamp": "2024-08-15T10:00:00"}]  # H2 x1
    )
    result = _mention_trend(entries)
    assert result["trend"] == "tapering"
    assert result["active"] is False
    assert result["total_mentions"] > 0


async def test_deep_search_uses_anchor_zoom_for_entity_query(tmp_path: Path) -> None:
    """When manager returns mode=anchor_zoom and entity has entries, workers get anchor labels."""
    from chronos.indexer.deep_search import deep_search
    from datetime import date, timedelta

    fake_cache = tmp_path / "deep_searches.json"

    entity_entries = [
        {"timestamp": "2025-03-10T10:00:00", "vault_path": "vault/journal/2025-03-10.md"},
        {"timestamp": "2025-09-20T10:00:00", "vault_path": "vault/journal/2025-09-20.md"},
    ]

    worker_result = {"quarter": "Origins", "evidence": ["March 2025: met Iris at conference"], "sentiment": 0.7, "low_signal": False}

    with (
        patch("chronos.indexer.deep_search.get_date_range", new_callable=AsyncMock) as mock_range,
        patch("chronos.indexer.deep_search._generate_directive", new_callable=AsyncMock) as mock_dir,
        patch("chronos.indexer.deep_search.get_entity_mention_entries", new_callable=AsyncMock) as mock_entity,
        patch("chronos.indexer.deep_search._run_worker", new_callable=AsyncMock) as mock_worker,
        patch("chronos.indexer.deep_search._synthesize", new_callable=AsyncMock) as mock_synth,
        patch("chronos.indexer.deep_search._find_entity_facts", return_value=[]),
        patch("chronos.indexer.deep_search._fetch_window_text", return_value="Iris content"),
        patch("chronos.indexer.deep_search._cache_path", return_value=fake_cache),
    ):
        mock_range.return_value = ("2025-01-01", "2025-12-31")
        mock_dir.return_value = {"directive": "Find all info about Iris.", "mode": "anchor_zoom", "entity_name": "Iris"}
        mock_entity.return_value = entity_entries
        mock_worker.return_value = worker_result
        mock_synth.return_value = "You met Iris in March 2025."

        result = await deep_search("What kind of person is Iris?")

    assert result["mode"] == "anchor_zoom"
    assert result["entity_name"] == "Iris"
    # Worker was called with an anchor label (not a quarterly label like "2025-Q1")
    calls = mock_worker.call_args_list
    assert len(calls) > 0
    labels_used = [c.args[1] for c in calls]
    assert any(lbl in ("Origins", "Current State") or lbl.startswith("Peak") for lbl in labels_used)
    assert not any(lbl.endswith(("Q1", "Q2", "Q3", "Q4")) for lbl in labels_used)
