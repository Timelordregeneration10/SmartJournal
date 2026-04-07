"""Tests for the indexer agent JSON parsing logic."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from chronos.indexer.agent import IndexResult, index_session


def _make_openai_response(content: str) -> MagicMock:
    msg = MagicMock()
    msg.content = content
    choice = MagicMock()
    choice.message = msg
    resp = MagicMock()
    resp.choices = [choice]
    return resp


VALID_JSON = json.dumps({
    "summary": "Had lunch with Sarah. She's joining Google soon.",
    "events": ["Lunch with Sarah", "Wrapped up Q1 report"],
    "entities": [
        {"name": "Sarah", "category": "Person", "facts": ["starting at Google next month"]},
    ],
    "tasks": ["Send Tom the final numbers by Friday"],
    "sentiment": 0.7,
})


async def test_index_session_happy_path() -> None:
    with patch("chronos.indexer.agent._get_client") as mock_client_fn:
        client = AsyncMock()
        mock_client_fn.return_value = client
        client.chat.completions.create = AsyncMock(return_value=_make_openai_response(VALID_JSON))

        ts = datetime(2026, 3, 27, 12, 0, tzinfo=timezone.utc)
        result = await index_session("some raw text", ts)

    assert isinstance(result, IndexResult)
    assert result.summary == "Had lunch with Sarah. She's joining Google soon."
    assert len(result.events) == 2
    assert len(result.entities) == 1
    assert result.entities[0].name == "Sarah"
    assert result.entities[0].category == "Person"
    assert result.tasks == ["Send Tom the final numbers by Friday"]
    assert result.sentiment == pytest.approx(0.7)


async def test_index_session_invalid_json_returns_empty() -> None:
    with patch("chronos.indexer.agent._get_client") as mock_client_fn:
        client = AsyncMock()
        mock_client_fn.return_value = client
        client.chat.completions.create = AsyncMock(
            return_value=_make_openai_response("this is not json")
        )

        result = await index_session("some text", datetime.now(timezone.utc))

    assert result.summary == ""
    assert result.events == []
    assert result.entities == []
    assert result.sentiment == 0.0


async def test_index_session_missing_fields_use_defaults() -> None:
    partial = json.dumps({"summary": "Short summary."})
    with patch("chronos.indexer.agent._get_client") as mock_client_fn:
        client = AsyncMock()
        mock_client_fn.return_value = client
        client.chat.completions.create = AsyncMock(
            return_value=_make_openai_response(partial)
        )

        result = await index_session("text", datetime.now(timezone.utc))

    assert result.summary == "Short summary."
    assert result.events == []
    assert result.entities == []
    assert result.tasks == []
    assert result.sentiment == 0.0
