"""Tests for the FastAPI HTTP endpoints."""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from chronos.ingestion.api import app


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def test_ingest_endpoint(client: AsyncClient) -> None:
    with (
        patch("chronos.ingestion.api.ingest_journal", new_callable=AsyncMock) as mock_ingest,
        patch("chronos.ingestion.api.get_entry", new_callable=AsyncMock) as mock_get,
    ):
        mock_ingest.return_value = "entry-abc"
        mock_get.return_value = {
            "id": "entry-abc",
            "timestamp": "2026-03-27T12:00:00+00:00",
            "vault_path": "vault/2026-03-27.md",
            "summary": None,
            "sentiment": None,
            "indexed_at": None,
        }

        resp = await client.post("/ingest", json={"text": "Lunch with Sarah today."})

    assert resp.status_code == 200
    body = resp.json()
    assert body["entry_id"] == "entry-abc"
    assert body["vault_path"] == "vault/2026-03-27.md"


async def test_ingest_requires_text(client: AsyncClient) -> None:
    resp = await client.post("/ingest", json={})
    assert resp.status_code == 422


async def test_entries_endpoint(client: AsyncClient) -> None:
    with patch("chronos.ingestion.api.list_entries", new_callable=AsyncMock) as mock_list:
        mock_list.return_value = [
            {"id": "e1", "timestamp": "2026-03-27T12:00:00", "vault_path": "vault/2026-03-27.md",
             "summary": "A good day", "sentiment": 0.5, "indexed_at": "2026-03-27T12:01:00"}
        ]
        resp = await client.get("/entries?date=2026-03-27")

    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 1
    assert data[0]["id"] == "e1"


async def test_entry_detail_not_found(client: AsyncClient) -> None:
    with patch("chronos.ingestion.api.get_entry", new_callable=AsyncMock) as mock_get:
        mock_get.return_value = None
        resp = await client.get("/entries/nonexistent-id")

    assert resp.status_code == 404


async def test_vault_day_not_found(client: AsyncClient) -> None:
    with patch("chronos.ingestion.api.read_day", return_value=None):
        resp = await client.get("/vault/1999-01-01")

    assert resp.status_code == 404


async def test_vault_day_returns_content(client: AsyncClient) -> None:
    with patch("chronos.ingestion.api.read_day", return_value="# 2026-03-27\n\nHello world"):
        resp = await client.get("/vault/2026-03-27")

    assert resp.status_code == 200
    assert resp.json()["content"] == "# 2026-03-27\n\nHello world"


async def test_search_endpoint(client: AsyncClient) -> None:
    with (
        patch("chronos.ingestion.api.vector_search", new_callable=AsyncMock) as mock_search,
        patch("chronos.ingestion.api.get_entries_by_ids", new_callable=AsyncMock) as mock_entries,
        patch("chronos.ingestion.api.librarian_answer", new_callable=AsyncMock) as mock_answer,
    ):
        mock_search.return_value = [
            {"entry_id": "entry-1", "summary": "John recommended The Diamond Age.", "timestamp": "2026-03-27T10:00:00+00:00", "score": 0.9}
        ]
        mock_entries.return_value = [
            {"id": "entry-1", "timestamp": "2026-03-27T10:00:00+00:00", "summary": "John recommended The Diamond Age.", "vault_path": "vault/2026-03-27.md"}
        ]
        mock_answer.return_value = "On 2026-03-27, John recommended the book 'The Diamond Age'."

        resp = await client.get("/search?q=What+book+did+John+recommend")

    assert resp.status_code == 200
    body = resp.json()
    assert body["query"] == "What book did John recommend"
    assert "Diamond Age" in body["answer"]
    assert len(body["sources"]) == 1
    assert body["sources"][0]["entry_id"] == "entry-1"


async def test_search_no_results(client: AsyncClient) -> None:
    with patch("chronos.ingestion.api.vector_search", new_callable=AsyncMock) as mock_search:
        mock_search.return_value = []
        resp = await client.get("/search?q=something+not+in+journal")

    assert resp.status_code == 200
    body = resp.json()
    assert "couldn't find" in body["answer"]
    assert body["sources"] == []
