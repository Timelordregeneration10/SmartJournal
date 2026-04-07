from __future__ import annotations

import logging
from datetime import datetime, timezone

import lancedb
import pyarrow as pa
from openai import AsyncOpenAI

from chronos.config import settings

logger = logging.getLogger(__name__)

TABLE_NAME = "entries"
EMBED_DIM = 1536  # text-embedding-3-small dimension

_schema = pa.schema([
    pa.field("id", pa.utf8()),
    pa.field("entry_id", pa.utf8()),
    pa.field("text", pa.utf8()),
    pa.field("vector", pa.list_(pa.float32(), EMBED_DIM)),
    pa.field("timestamp", pa.utf8()),
])

_client: AsyncOpenAI | None = None


def _get_client() -> AsyncOpenAI:
    global _client
    if _client is None:
        _client = AsyncOpenAI(api_key=settings.openai_api_key)
    return _client


def _get_table() -> lancedb.table.Table:
    db = lancedb.connect(str(settings.lance_dir))
    if TABLE_NAME in db.table_names():
        return db.open_table(TABLE_NAME)
    return db.create_table(TABLE_NAME, schema=_schema)


async def embed(text: str) -> list[float]:
    client = _get_client()
    response = await client.embeddings.create(
        model=settings.openai_embed_model,
        input=text,
    )
    return response.data[0].embedding


async def search(
    query: str,
    limit: int = 10,
    date_from: str | None = None,
    date_to: str | None = None,
) -> list[dict]:
    """Embed query and return top-k semantically similar entries."""
    vector = await embed(query)
    table = _get_table()
    results = table.search(vector).limit(limit * 3).to_list()

    if date_from or date_to:
        results = [
            r for r in results
            if (not date_from or r["timestamp"][:10] >= date_from)
            and (not date_to or r["timestamp"][:10] <= date_to)
        ]

    return [
        {
            "entry_id": r["entry_id"],
            "summary": r["text"],
            "timestamp": r["timestamp"],
            "score": float(1 - r.get("_distance", 1.0)),
        }
        for r in results[:limit]
    ]


def delete(entry_id: str) -> None:
    """Remove an entry from the vector store. No-op if the entry doesn't exist."""
    try:
        table = _get_table()
        table.delete(f"id = '{entry_id}'")
    except Exception:
        logger.debug("Vector delete skipped for entry %s (table may not exist yet)", entry_id)


async def upsert(entry_id: str, summary: str, timestamp: datetime) -> None:
    if not summary:
        return
    vector = await embed(summary)
    table = _get_table()
    row = {
        "id": entry_id,
        "entry_id": entry_id,
        "text": summary,
        "vector": vector,
        "timestamp": timestamp.isoformat(),
    }
    # LanceDB upsert: delete existing row then add
    try:
        table.delete(f"id = '{entry_id}'")
    except Exception:
        pass
    table.add([row])
    logger.debug("Upserted vector for entry %s", entry_id)
