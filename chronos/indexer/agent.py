from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime

from openai import AsyncOpenAI

from chronos.config import settings
from chronos.indexer.prompts import INDEXER_SYSTEM, INDEXER_USER_TEMPLATE

logger = logging.getLogger(__name__)


@dataclass
class EntityExtract:
    name: str
    category: str
    facts: list[str] = field(default_factory=list)


@dataclass
class IndexResult:
    summary: str
    events: list[str]
    entities: list[EntityExtract]
    tasks: list[str]
    sentiment: float


_client: AsyncOpenAI | None = None


def _get_client() -> AsyncOpenAI:
    global _client
    if _client is None:
        _client = AsyncOpenAI(api_key=settings.openai_api_key)
    return _client


async def index_session(raw_text: str, timestamp: datetime) -> IndexResult:
    client = _get_client()
    user_msg = INDEXER_USER_TEMPLATE.format(
        timestamp=timestamp.isoformat(),
        raw_text=raw_text,
    )

    response = await client.chat.completions.create(
        model=settings.openai_model,
        messages=[
            {"role": "system", "content": INDEXER_SYSTEM},
            {"role": "user", "content": user_msg},
        ],
        response_format={"type": "json_object"},
        temperature=0.2,
    )

    raw = response.choices[0].message.content or "{}"
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        logger.error("Indexer returned invalid JSON: %s", raw)
        data = {}

    entities = [
        EntityExtract(
            name=e.get("name", ""),
            category=e.get("category", "Topic"),
            facts=e.get("facts", []),
        )
        for e in data.get("entities", [])
        if e.get("name")
    ]

    return IndexResult(
        summary=data.get("summary", ""),
        events=data.get("events", []),
        entities=entities,
        tasks=data.get("tasks", []),
        sentiment=float(data.get("sentiment", 0.0)),
    )
