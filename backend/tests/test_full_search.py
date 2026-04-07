"""Tests for Phase 3.2 — Full Search (The Historian)."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from chronos.indexer.full_search import (
    _cluster_months,
    _confidence_score,
    _filter_to_months,
    _format_summaries,
    full_search,
)
from chronos.ingestion.api import app


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _entry(date: str, summary: str | None = "Met with Alice at the office.") -> dict:
    return {"id": f"e-{date}", "timestamp": f"{date}T10:00:00", "vault_path": f"vault/journal/{date}.md", "summary": summary}


@pytest.fixture
async def api_client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


# ---------------------------------------------------------------------------
# Pure helper unit tests
# ---------------------------------------------------------------------------

def test_cluster_months_returns_top_n() -> None:
    entries = (
        [_entry(f"2024-08-{d:02d}") for d in range(1, 11)] +  # 10 in Aug
        [_entry(f"2024-03-{d:02d}") for d in range(1, 4)] +   # 3 in Mar
        [_entry(f"2024-11-01")]                                 # 1 in Nov
    )
    months = _cluster_months(entries, top_n=2)
    assert months[0] == "2024-08"
    assert months[1] == "2024-03"
    assert len(months) == 2


def test_confidence_score_all_indexed() -> None:
    entries = [_entry("2024-01-01"), _entry("2024-01-02")]
    assert _confidence_score(entries) == 1.0


def test_confidence_score_none_indexed() -> None:
    entries = [_entry("2024-01-01", summary=None), _entry("2024-01-02", summary=None)]
    assert _confidence_score(entries) == 0.0


def test_format_summaries_skips_missing() -> None:
    entries = [_entry("2024-01-01", summary="Had a good day."), _entry("2024-01-02", summary=None)]
    result = _format_summaries(entries)
    assert "[2024-01-01] Had a good day." in result
    assert "2024-01-02" not in result


# ---------------------------------------------------------------------------
# Integration tests for full_search()
# ---------------------------------------------------------------------------

async def test_full_search_entity_path(tmp_path) -> None:
    """Entity query: uses anchor_cluster mode, calls get_entity_mention_entries."""
    fake_cache = tmp_path / "full_searches.json"
    entries = [_entry(f"2025-06-{d:02d}") for d in range(1, 6)]

    llm_response = MagicMock()
    llm_response.choices[0].message.content = '{"narrative": "You met Iris in June 2025.", "key_dates": ["2025-06-01: First meeting"], "entity_connections": [{"name": "Iris", "state": "active", "note": "Regular contact."}], "confidence_score": 0.9, "drill_down_hint": null}'

    with (
        patch("chronos.indexer.full_search.get_date_range", new_callable=AsyncMock) as mock_range,
        patch("chronos.indexer.full_search._classify_query", new_callable=AsyncMock) as mock_clf,
        patch("chronos.indexer.full_search.get_entity_mention_entries", new_callable=AsyncMock) as mock_entity,
        patch("chronos.indexer.full_search._find_entity_facts", return_value=[]),
        patch("chronos.indexer.full_search._get_client") as mock_client_fn,
        patch("chronos.indexer.full_search._cache_path", return_value=fake_cache),
    ):
        mock_range.return_value = ("2025-01-01", "2025-12-31")
        mock_clf.return_value = "Iris"
        mock_entity.return_value = entries
        mock_client = AsyncMock()
        mock_client.chat.completions.create = AsyncMock(return_value=llm_response)
        mock_client_fn.return_value = mock_client

        result = await full_search("My history with Iris")

    assert result["mode"] == "anchor_cluster"
    assert result["entity_name"] == "Iris"
    assert result["narrative"] == "You met Iris in June 2025."
    assert result["confidence_score"] == 1.0  # all entries have summaries
    assert result["cached"] is False
    mock_entity.assert_called_once()


async def test_full_search_thematic_path(tmp_path) -> None:
    """Non-entity query: uses temporal_scan mode, calls list_entries_range."""
    fake_cache = tmp_path / "full_searches.json"
    entries = [_entry(f"2025-0{m}-01") for m in range(1, 5)]

    llm_response = MagicMock()
    llm_response.choices[0].message.content = '{"narrative": "2025 started strong.", "key_dates": [], "entity_connections": [], "confidence_score": 0.8, "drill_down_hint": null}'

    with (
        patch("chronos.indexer.full_search.get_date_range", new_callable=AsyncMock) as mock_range,
        patch("chronos.indexer.full_search._classify_query", new_callable=AsyncMock) as mock_clf,
        patch("chronos.indexer.full_search.list_entries_range", new_callable=AsyncMock) as mock_list,
        patch("chronos.indexer.full_search._find_entity_facts", return_value=[]),
        patch("chronos.indexer.full_search._get_client") as mock_client_fn,
        patch("chronos.indexer.full_search._cache_path", return_value=fake_cache),
    ):
        mock_range.return_value = ("2025-01-01", "2025-12-31")
        mock_clf.return_value = None
        mock_list.return_value = entries
        mock_client = AsyncMock()
        mock_client.chat.completions.create = AsyncMock(return_value=llm_response)
        mock_client_fn.return_value = mock_client

        result = await full_search("How was my professional growth in 2025?")

    assert result["mode"] == "temporal_scan"
    assert result["entity_name"] is None
    mock_list.assert_called_once()


async def test_full_search_low_confidence_forces_drill_down_hint(tmp_path) -> None:
    """When entries lack summaries, confidence=0.0 and drill_down_hint is set."""
    fake_cache = tmp_path / "full_searches.json"
    entries = [_entry("2025-01-01", summary=None), _entry("2025-01-02", summary=None)]

    with (
        patch("chronos.indexer.full_search.get_date_range", new_callable=AsyncMock) as mock_range,
        patch("chronos.indexer.full_search._classify_query", new_callable=AsyncMock) as mock_clf,
        patch("chronos.indexer.full_search.list_entries_range", new_callable=AsyncMock) as mock_list,
        patch("chronos.indexer.full_search._cache_path", return_value=fake_cache),
    ):
        mock_range.return_value = ("2025-01-01", "2025-12-31")
        mock_clf.return_value = None
        mock_list.return_value = entries

        result = await full_search("Tell me about January 2025")

    assert result["confidence_score"] == 0.0
    assert result["drill_down_hint"] is not None
    assert "indexed" in result["drill_down_hint"].lower()


async def test_full_search_empty_db(tmp_path) -> None:
    """When the journal is empty, return a graceful response."""
    fake_cache = tmp_path / "full_searches.json"

    with (
        patch("chronos.indexer.full_search.get_date_range", new_callable=AsyncMock) as mock_range,
        patch("chronos.indexer.full_search._cache_path", return_value=fake_cache),
    ):
        mock_range.return_value = None
        result = await full_search("My history with anyone")

    assert result["narrative"]
    assert "no entries" in result["narrative"].lower()
    assert result["confidence_score"] == 0.0
    assert result["cached"] is False


async def test_full_search_endpoint(api_client: AsyncClient, tmp_path) -> None:
    """POST /search/full returns expected shape."""
    fake_cache = tmp_path / "full_searches.json"
    mock_result = {
        "query": "My history with Yuki",
        "narrative": "You met Yuki in 2024.",
        "key_dates": ["2024-03-10: First meeting"],
        "entity_connections": [{"name": "Yuki", "state": "active", "note": "Close friend."}],
        "confidence_score": 0.9,
        "drill_down_hint": None,
        "mode": "anchor_cluster",
        "entity_name": "Yuki",
        "cached": False,
    }

    with patch("chronos.indexer.full_search.full_search", new_callable=AsyncMock) as mock_fs:
        mock_fs.return_value = mock_result
        resp = await api_client.post("/search/full", json={"query": "My history with Yuki"})

    assert resp.status_code == 200
    body = resp.json()
    assert body["narrative"] == "You met Yuki in 2024."
    assert body["mode"] == "anchor_cluster"
    assert "key_dates" in body
    assert "entity_connections" in body
    mock_fs.assert_called_once()
