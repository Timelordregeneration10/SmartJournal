"""Tests for the Kuzu graph store and queries."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from chronos.indexer.agent import IndexResult, TripletExtract, index_session


def _make_openai_response(content: str) -> MagicMock:
    msg = MagicMock()
    msg.content = content
    choice = MagicMock()
    choice.message = msg
    resp = MagicMock()
    resp.choices = [choice]
    return resp


# ── Triplet extraction parsing ───────────────────────────────────────────

VALID_JSON_WITH_TRIPLETS = json.dumps({
    "summary": "Met Alice at the London conference. She works on Project X.",
    "events": ["London conference"],
    "entities": [
        {"name": "Alice", "category": "Person", "facts": ["works on Project X"]},
    ],
    "tasks": [],
    "sentiment": 0.6,
    "triplets": [
        {
            "subject": "Alice",
            "subject_type": "Person",
            "relation": "MET_AT",
            "object": "London conference",
            "object_type": "Event",
            "date": "2024-06-15",
        },
        {
            "subject": "Alice",
            "subject_type": "Person",
            "relation": "WORKS_ON",
            "object": "Project X",
            "object_type": "Concept",
            "date": None,
        },
        {
            "subject": "London conference",
            "subject_type": "Event",
            "relation": "HAPPENED_IN",
            "object": "London",
            "object_type": "Location",
            "date": None,
        },
    ],
})


async def test_triplet_extraction_parsing() -> None:
    with patch("chronos.indexer.agent._get_client") as mock_client_fn:
        client = AsyncMock()
        mock_client_fn.return_value = client
        client.chat.completions.create = AsyncMock(
            return_value=_make_openai_response(VALID_JSON_WITH_TRIPLETS)
        )

        ts = datetime(2024, 6, 15, 12, 0, tzinfo=timezone.utc)
        result = await index_session("Met Alice at the London conference", ts)

    assert isinstance(result, IndexResult)
    assert len(result.triplets) == 3
    assert result.triplets[0].subject == "Alice"
    assert result.triplets[0].relation == "MET_AT"
    assert result.triplets[0].object == "London conference"
    assert result.triplets[0].date == "2024-06-15"
    assert result.triplets[1].relation == "WORKS_ON"
    assert result.triplets[2].relation == "HAPPENED_IN"


async def test_triplet_extraction_empty() -> None:
    no_triplets = json.dumps({
        "summary": "Quiet day.",
        "events": [],
        "entities": [],
        "tasks": [],
        "sentiment": 0.0,
        "triplets": [],
    })
    with patch("chronos.indexer.agent._get_client") as mock_client_fn:
        client = AsyncMock()
        mock_client_fn.return_value = client
        client.chat.completions.create = AsyncMock(
            return_value=_make_openai_response(no_triplets)
        )

        result = await index_session("nothing happened", datetime.now(timezone.utc))

    assert result.triplets == []


async def test_triplet_extraction_malformed_skipped() -> None:
    """Triplets missing required fields should be silently skipped."""
    malformed = json.dumps({
        "summary": "Test.",
        "events": [],
        "entities": [],
        "tasks": [],
        "sentiment": 0.0,
        "triplets": [
            {"subject": "Alice", "relation": "MET_AT"},  # missing fields
            {"subject": "", "subject_type": "Person", "relation": "MET_AT",
             "object": "Event1", "object_type": "Event"},  # empty subject
        ],
    })
    with patch("chronos.indexer.agent._get_client") as mock_client_fn:
        client = AsyncMock()
        mock_client_fn.return_value = client
        client.chat.completions.create = AsyncMock(
            return_value=_make_openai_response(malformed)
        )

        result = await index_session("test", datetime.now(timezone.utc))

    assert result.triplets == []


# ── Graph store (requires kuzu) ──────────────────────────────────────────

@pytest.fixture
def kuzu_dir(tmp_path):
    """Provide a temp dir for Kuzu and patch settings."""
    kuzu_path = tmp_path / "kuzu"
    with patch("chronos.graph.store.settings") as mock_settings:
        mock_settings.kuzu_dir = kuzu_path
        mock_settings.ensure_dirs.return_value = None
        # Reset module-level state
        import chronos.graph.store as store_mod
        store_mod._db = None
        store_mod._conn = None
        yield kuzu_path
        store_mod.close()


def test_graph_upsert_creates_nodes(kuzu_dir):
    from chronos.graph.store import Triplet, _upsert_triplets_sync, _get_conn

    triplets = [
        Triplet("Alice", "Person", "MET_AT", "Conference", "Event", "2024-01-15"),
        Triplet("Alice", "Person", "WORKS_ON", "ProjectX", "Concept", None),
        Triplet("Conference", "Event", "HAPPENED_IN", "London", "Location", None),
    ]
    _upsert_triplets_sync(triplets, "entry-1", "2024-01-15", "vault/journal/2024-01-15.md")

    from chronos.graph.store import _lock
    conn = _get_conn()

    # Verify Person node
    with _lock:
        result = conn.execute("MATCH (p:Person {slug: 'alice'}) RETURN p.name")
    rows = []
    while result.has_next():
        rows.append(result.get_next())
    assert len(rows) == 1
    assert rows[0][0] == "Alice"

    # Verify Event node
    with _lock:
        result = conn.execute("MATCH (e:Event {id: 'Conference'}) RETURN e.title")
    rows = []
    while result.has_next():
        rows.append(result.get_next())
    assert len(rows) == 1

    # Verify relationship
    with _lock:
        result = conn.execute(
            "MATCH (p:Person {slug: 'alice'})-[r:MET_AT]->(e:Event) RETURN e.id, r.date"
        )
    rows = []
    while result.has_next():
        rows.append(result.get_next())
    assert len(rows) == 1
    assert rows[0][0] == "Conference"
    assert rows[0][1] == "2024-01-15"


def test_social_map(kuzu_dir):
    from chronos.graph.store import Triplet, _upsert_triplets_sync
    from chronos.graph.queries import _social_map_sync

    triplets = [
        Triplet("Bob", "Person", "MET_AT", "Workshop", "Event", "2024-03-01"),
        Triplet("Bob", "Person", "WORKS_ON", "AIProject", "Concept", None),
    ]
    _upsert_triplets_sync(triplets, "entry-2", "2024-03-01", "vault/journal/2024-03-01.md")

    data = _social_map_sync("bob")
    assert data["person"] == "bob"
    assert data["name"] == "Bob"
    assert len(data["connections"]) >= 2
    rels = {c["relationship"] for c in data["connections"]}
    assert "MET_AT" in rels
    assert "WORKS_ON" in rels


def test_influential_nodes(kuzu_dir):
    from chronos.graph.store import Triplet, _upsert_triplets_sync
    from chronos.graph.queries import _influential_nodes_sync

    # Alice has 3 relationships, Bob has 1
    triplets_alice = [
        Triplet("Alice", "Person", "MET_AT", "Conf1", "Event", None),
        Triplet("Alice", "Person", "MET_AT", "Conf2", "Event", None),
        Triplet("Alice", "Person", "WORKS_ON", "ProjectY", "Concept", None),
    ]
    _upsert_triplets_sync(triplets_alice, "e1", "2024-01-01", "v1")

    triplets_bob = [
        Triplet("Bob", "Person", "WORKS_ON", "ProjectZ", "Concept", None),
    ]
    _upsert_triplets_sync(triplets_bob, "e2", "2024-02-01", "v2")

    result = _influential_nodes_sync(limit=5)
    assert len(result) >= 2
    # Alice should be ranked higher
    assert result[0]["slug"] == "alice"
    assert result[0]["degree"] >= result[1]["degree"]
