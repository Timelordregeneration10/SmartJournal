"""Tests for the graph API endpoints."""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from chronos.ingestion.api import app


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def test_social_map_endpoint(client: AsyncClient) -> None:
    mock_data = {
        "person": "alice",
        "name": "Alice",
        "connections": [
            {"relationship": "MET_AT", "node_type": "Event", "id": "conf1", "title": "Conference"},
        ],
    }
    with patch("chronos.ingestion.api.social_map", new_callable=AsyncMock, create=True) as mock_fn:
        mock_fn.return_value = mock_data
        with patch("chronos.graph.queries.social_map", new_callable=AsyncMock) as mock_query:
            mock_query.return_value = mock_data
            resp = await client.get("/graph/social-map/alice")

    assert resp.status_code == 200
    data = resp.json()
    assert data["person"] == "alice"
    assert len(data["connections"]) == 1


async def test_path_endpoint(client: AsyncClient) -> None:
    mock_paths = [
        {"nodes": [{"name": "Alice"}, {"title": "Conf"}, {"name": "Bob"}], "relationships": [], "length": 2}
    ]
    with patch("chronos.graph.queries.find_path", new_callable=AsyncMock) as mock_fn:
        mock_fn.return_value = mock_paths
        resp = await client.get("/graph/path", params={"from_node": "Alice", "to_node": "Bob"})

    assert resp.status_code == 200
    data = resp.json()
    assert data["from"] == "Alice"
    assert data["to"] == "Bob"
    assert len(data["paths"]) == 1


async def test_influential_endpoint(client: AsyncClient) -> None:
    mock_data = [
        {"slug": "alice", "name": "Alice", "degree": 5},
        {"slug": "bob", "name": "Bob", "degree": 3},
    ]
    with patch("chronos.graph.queries.influential_nodes", new_callable=AsyncMock) as mock_fn:
        mock_fn.return_value = mock_data
        resp = await client.get("/graph/influential", params={"limit": 10})

    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 2
    assert data[0]["slug"] == "alice"


async def test_community_endpoint(client: AsyncClient) -> None:
    mock_data = {
        "center": "Alice",
        "slug": "alice",
        "neighborhood": [
            {"label": "Event", "id": "conf1", "title": "Conference"},
        ],
    }
    with patch("chronos.graph.queries.community_for", new_callable=AsyncMock) as mock_fn:
        mock_fn.return_value = mock_data
        resp = await client.get("/graph/community/Alice")

    assert resp.status_code == 200
    data = resp.json()
    assert data["center"] == "Alice"
    assert len(data["neighborhood"]) == 1
