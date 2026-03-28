from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel

import json

from chronos.db.queries import get_candidate, get_entries_by_ids, get_entry, list_candidates, list_entries, mark_candidate_promoted, upsert_entity
from chronos.indexer.librarian import answer as librarian_answer
from chronos.indexer.vision import bytes_to_data_uri, describe_image
from chronos.ingestion.pipeline import ingest_journal
from chronos.vault.writer import read_chat_day, read_day, read_entry_raw
from chronos.vector.store import search as vector_search

app = FastAPI(title="Chronos Journal API", version="0.1.0")


class IngestRequest(BaseModel):
    text: str
    timestamp: datetime | None = None
    is_fuzzy: bool = False


class IngestResponse(BaseModel):
    entry_id: str
    vault_path: str


@app.post("/ingest", response_model=IngestResponse)
async def ingest(body: IngestRequest) -> IngestResponse:
    ts = body.timestamp or datetime.now(timezone.utc)
    entry_id = await ingest_journal(body.text, ts, is_fuzzy=body.is_fuzzy)
    entry = await get_entry(entry_id)
    if not entry:
        raise HTTPException(status_code=500, detail="Entry not found after ingestion")
    return IngestResponse(entry_id=entry_id, vault_path=entry["vault_path"])


@app.post("/ingest/photo", response_model=IngestResponse)
async def ingest_photo(
    file: UploadFile = File(..., description="Image file (JPEG, PNG, etc.)"),
    caption: str = Form("", description="Optional caption"),
    timestamp: str | None = Form(None, description="ISO 8601 timestamp; defaults to now"),
) -> IngestResponse:
    ts = datetime.fromisoformat(timestamp) if timestamp else datetime.now(timezone.utc)
    data = await file.read()
    data_uri = bytes_to_data_uri(data, file.content_type or "image/jpeg")
    description = await describe_image(data_uri)
    raw_text = f"[Photo] {description}"
    if caption:
        raw_text += f"\nCaption: {caption}"
    entry_id = await ingest_journal(raw_text, ts)
    entry = await get_entry(entry_id)
    if not entry:
        raise HTTPException(status_code=500, detail="Entry not found after ingestion")
    return IngestResponse(entry_id=entry_id, vault_path=entry["vault_path"])


@app.get("/entries")
async def entries(
    date: str | None = Query(None, description="Filter by date, format YYYY-MM-DD"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> list[dict[str, Any]]:
    return await list_entries(date=date, limit=limit, offset=offset)


@app.get("/entries/{entry_id}")
async def entry_detail(entry_id: str) -> dict[str, Any]:
    row = await get_entry(entry_id)
    if not row:
        raise HTTPException(status_code=404, detail="Entry not found")
    raw = read_entry_raw(row["vault_path"])
    return {**row, "raw_content": raw}


@app.get("/vault/journal/{date}")
async def vault_journal_day(date: str) -> dict[str, str]:
    content = read_day(date)
    if content is None:
        raise HTTPException(status_code=404, detail=f"No journal vault file for {date}")
    return {"date": date, "content": content}


@app.get("/vault/chat/{date}")
async def vault_chat_day(date: str) -> dict[str, str]:
    content = read_chat_day(date)
    if content is None:
        raise HTTPException(status_code=404, detail=f"No chat vault file for {date}")
    return {"date": date, "content": content}


@app.get("/search")
async def search(
    q: str = Query(..., description="Natural language question"),
    date_from: str | None = Query(None, description="Filter from date YYYY-MM-DD"),
    date_to: str | None = Query(None, description="Filter to date YYYY-MM-DD"),
    limit: int = Query(10, ge=1, le=50),
) -> dict[str, Any]:
    hits = await vector_search(q, limit=limit, date_from=date_from, date_to=date_to)
    if not hits:
        return {"query": q, "answer": "I couldn't find anything relevant in your journal.", "sources": []}
    entry_ids = [h["entry_id"] for h in hits]
    entries = await get_entries_by_ids(entry_ids)
    synthesized = await librarian_answer(q, entries)
    sources = [{"entry_id": e["id"], "timestamp": e["timestamp"], "summary": e.get("summary")} for e in entries]
    return {"query": q, "answer": synthesized, "sources": sources}


class PromoteEntityRequest(BaseModel):
    name: str
    category: str = "Person"


@app.post("/entities/promote")
async def promote_entity(body: PromoteEntityRequest) -> dict[str, Any]:
    """Manually promote a candidate entity to a full dossier, bypassing the threshold."""
    from chronos.indexer.dossier import sweep_and_promote
    candidate = await get_candidate(body.name, body.category)
    if candidate is None:
        raise HTTPException(status_code=404, detail=f"No candidate found for '{body.name}' ({body.category})")
    if candidate["status"] == "promoted":
        return {"name": body.name, "category": body.category, "status": "already_promoted", "dossier_path": None}
    vault_paths = json.loads(candidate["vault_paths"])
    dossier_path = await sweep_and_promote(body.name, body.category, vault_paths)
    await mark_candidate_promoted(body.name, body.category)
    await upsert_entity(body.name, body.category, dossier_path)
    return {"name": body.name, "category": body.category, "status": "promoted", "dossier_path": dossier_path}


@app.get("/entities/candidates")
async def list_entity_candidates(
    status: str | None = Query(None, description="Filter by status: 'candidate' or 'promoted'"),
) -> list[dict[str, Any]]:
    """List all entity candidates, ordered by mention count descending."""
    return await list_candidates(status=status)


class DeepSearchRequest(BaseModel):
    query: str
    date_from: str | None = None  # YYYY-MM-DD
    date_to: str | None = None    # YYYY-MM-DD


@app.post("/deep-search")
async def deep_search_endpoint(body: DeepSearchRequest) -> dict[str, Any]:
    from chronos.indexer.deep_search import deep_search
    return await deep_search(body.query, body.date_from, body.date_to)


class FullSearchRequest(BaseModel):
    query: str
    date_from: str | None = None  # YYYY-MM-DD
    date_to: str | None = None    # YYYY-MM-DD
    include_sentiment: bool = True


@app.post("/search/full")
async def full_search_endpoint(body: FullSearchRequest) -> dict[str, Any]:
    """Full Search — reads entry summaries (no raw vault) to produce a life-chapter narrative."""
    from chronos.indexer.full_search import full_search
    return await full_search(body.query, body.date_from, body.date_to)


class ResolveTimeRequest(BaseModel):
    text: str
    fuzzy_date: str


@app.post("/resolve-time")
async def resolve_time(body: ResolveTimeRequest) -> dict[str, Any]:
    """Suggest a specific date from a fuzzy date hint by searching the journal for temporal anchors."""
    from chronos.indexer.temporal import resolve_fuzzy_date
    result = await resolve_fuzzy_date(body.text, body.fuzzy_date)
    return {
        "suggested_date": result.suggested_date,
        "reasoning": result.reasoning,
        "confidence": result.confidence,
        "anchor_entries": result.anchor_entries,
    }


@app.get("/vault/{date}")
async def vault_day(date: str) -> dict[str, str]:
    """Backwards-compatible alias — returns journal vault for the given date."""
    return await vault_journal_day(date)
