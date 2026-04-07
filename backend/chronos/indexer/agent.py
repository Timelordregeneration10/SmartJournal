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
class TripletExtract:
    subject: str
    subject_type: str  # Person | Event | Location | Concept
    relation: str      # MET_AT | WORKS_ON | HAPPENED_IN | DESCRIBED_AS | EVOLVED_FROM
    object: str
    object_type: str   # Person | Event | Location | Concept | Trait
    date: str | None = None


@dataclass
class IndexResult:
    summary: str
    events: list[str]
    entities: list[EntityExtract]
    tasks: list[str]
    sentiment: float
    triplets: list[TripletExtract] = field(default_factory=list)


_client: AsyncOpenAI | None = None


def _get_client() -> AsyncOpenAI:
    global _client
    if _client is None:
        _client = AsyncOpenAI(api_key=settings.openai_api_key)
    return _client


async def index_session(raw_text: str, timestamp: datetime, owner_name: str = "") -> IndexResult:
    client = _get_client()
    user_msg = INDEXER_USER_TEMPLATE.format(
        timestamp=timestamp.isoformat(),
        raw_text=raw_text,
    )

    system = INDEXER_SYSTEM
    if owner_name:
        system += (
            f"\n- The journal author's name is {owner_name}. "
            f"Use '{owner_name}' (not 'the author') when referring to the author in summary and events. "
            f"When first-person references (I, me, my, myself, 我, 我的) appear and concrete facts "
            f"about the author are stated, include {owner_name} as a Person entity with those facts "
            f"written in the input language. "
            f"In triplets, always use '{owner_name}' verbatim as the subject name for first-person actions."
        )

    response = await client.chat.completions.create(
        model=settings.openai_model,
        messages=[
            {"role": "system", "content": system},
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

    triplets = [
        TripletExtract(
            subject=t["subject"],
            subject_type=t["subject_type"],
            relation=t["relation"],
            object=t["object"],
            object_type=t["object_type"],
            date=t.get("date"),
        )
        for t in data.get("triplets", [])
        if t.get("subject") and t.get("object") and t.get("relation")
        and t.get("subject_type") and t.get("object_type")
    ]

    return IndexResult(
        summary=data.get("summary", ""),
        events=data.get("events", []),
        entities=entities,
        tasks=data.get("tasks", []),
        sentiment=float(data.get("sentiment", 0.0)),
        triplets=triplets,
    )
