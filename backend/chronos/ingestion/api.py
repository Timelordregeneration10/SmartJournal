from __future__ import annotations

import json
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any

from chronos.db.queries import (
    clear_entry_entities,
    delete_entry,
    dismiss_clarification,
    get_candidate,
    get_clarification,
    get_entries_by_ids,
    get_entry,
    get_pending_clarifications,
    list_candidates,
    list_entries,
    mark_candidate_promoted,
    merge_entity_candidates,
    remove_entry_from_candidates,
    resolve_clarification,
    set_candidate_hidden,
    set_entry_fuzzy,
    update_candidate_category,
    upsert_entity,
)
from chronos.db.schema import init_db
from chronos.indexer.librarian import answer as librarian_answer
from chronos.indexer.vision import bytes_to_data_uri, describe_image
from chronos.ingestion.pipeline import _run_indexer, ingest_journal
from chronos.vault.writer import (
    read_chat_day,
    read_day,
    read_entry_raw,
    update_entry_in_vault,
)
from chronos.vector.store import search as vector_search
from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    yield


app = FastAPI(title="Chronos Journal API", version="0.1.0", lifespan=lifespan)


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


class FractureRequest(BaseModel):
    text: str


@app.post("/ingest/fracture")
async def fracture_ingest(body: FractureRequest) -> dict[str, Any]:
    """Analyze a retrospective journal entry and return detected time segments.

    Each segment includes inferred approximate_date, confidence, and reasoning.
    The caller should present these to the user for confirmation, then POST each
    confirmed segment to /ingest with is_fuzzy=True.
    """
    from chronos.indexer.fracture import fracture_journal

    segments = await fracture_journal(body.text)
    return {
        "segments": [
            {
                "text": s.text,
                "approximate_date": s.approximate_date,
                "confidence": s.confidence,
                "reasoning": s.reasoning,
            }
            for s in segments
        ]
    }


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


@app.delete("/entries/{entry_id}", status_code=204)
async def delete_entry_endpoint(entry_id: str) -> None:
    """Delete a journal entry and clean up all associated data.

    Removes from: SQLite (entries, entry_entities, pending_clarifications,
    entity_candidates vault refs), LanceDB vector store, vault file, and
    the Kuzu graph Entry node (DETACH DELETE including all bridge edges).
    """
    from datetime import datetime as _dt

    from chronos.graph.store import delete_entry as graph_delete_entry
    from chronos.vault.writer import remove_entry_from_vault
    from chronos.vector.store import delete as vector_delete

    row = await get_entry(entry_id)
    if not row:
        raise HTTPException(status_code=404, detail="Entry not found")

    vault_path: str = row["vault_path"]
    timestamp = _dt.fromisoformat(row["timestamp"])

    # 1. Vault file — remove the entry block
    remove_entry_from_vault(vault_path, timestamp)

    # 2. LanceDB vector store
    vector_delete(entry_id)

    # 3. Kuzu graph — delete Entry node and all bridge relationships
    await graph_delete_entry(entry_id)

    # 4. SQLite — entries, entry_entities, pending_clarifications, entity_candidates
    await delete_entry(entry_id, vault_path)


class UpdateEntryRequest(BaseModel):
    raw_content: str


@app.patch("/entries/{entry_id}")
async def update_entry_endpoint(entry_id: str, body: UpdateEntryRequest) -> dict[str, Any]:
    """Edit an entry's raw content and re-index it with AI."""
    from datetime import datetime as _dt

    from chronos.graph.store import delete_entry as graph_delete_entry
    from chronos.vector.store import delete as vector_delete

    row = await get_entry(entry_id)
    if not row:
        raise HTTPException(status_code=404, detail="Entry not found")

    timestamp = _dt.fromisoformat(row["timestamp"])
    vault_path: str = row["vault_path"]

    # 1. Update vault content
    update_entry_in_vault(vault_path, timestamp, body.raw_content)

    # 2. Clear stale index data (undo old entity candidate counts before re-indexing)
    vector_delete(entry_id)
    await graph_delete_entry(entry_id)
    await remove_entry_from_candidates(entry_id)
    await clear_entry_entities(entry_id)

    # 3. Re-index with new content
    await _run_indexer(entry_id, body.raw_content, timestamp, vault_path)

    updated = await get_entry(entry_id)
    return updated


class SetFuzzyRequest(BaseModel):
    is_fuzzy: bool


@app.patch("/entries/{entry_id}/fuzzy")
async def set_entry_fuzzy_endpoint(entry_id: str, body: SetFuzzyRequest) -> dict[str, Any]:
    """Toggle the fuzzy-date flag on an entry without re-indexing."""
    row = await get_entry(entry_id)
    if not row:
        raise HTTPException(status_code=404, detail="Entry not found")
    await set_entry_fuzzy(entry_id, body.is_fuzzy)
    return {**row, "is_fuzzy": int(body.is_fuzzy)}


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


class MergeEntitiesRequest(BaseModel):
    source_name: str
    source_category: str = "Person"
    target_name: str
    target_category: str = "Person"


@app.post("/entities/merge")
async def merge_entities(body: MergeEntitiesRequest) -> dict[str, Any]:
    """Absorb source entity into target: merge vault_paths, re-point entry_entities, delete source."""
    if body.source_name == body.target_name and body.source_category == body.target_category:
        raise HTTPException(status_code=400, detail="Source and target must be different entities")
    if not await get_candidate(body.source_name, body.source_category):
        raise HTTPException(status_code=404, detail=f"Source entity '{body.source_name}' not found")
    entries_moved = await merge_entity_candidates(
        body.source_name, body.source_category,
        body.target_name, body.target_category,
    )
    return {
        "merged": body.source_name,
        "into": body.target_name,
        "entries_moved": entries_moved,
    }


@app.get("/entities/candidates")
async def list_entity_candidates(
    status: str | None = Query(None, description="Filter by status: 'candidate' or 'promoted'. Defaults to 'promoted' unless include_hidden is true."),
    include_hidden: bool = Query(False, description="Include hidden entities. When true, status filter is dropped unless explicitly provided."),
) -> list[dict[str, Any]]:
    """List entity candidates, ordered by mention count descending. Defaults to promoted, non-hidden."""
    # When fetching hidden entities without an explicit status, return all statuses.
    # Otherwise default to promoted so the normal view stays clean.
    effective_status = status if status is not None else (None if include_hidden else "promoted")
    return await list_candidates(status=effective_status, include_hidden=include_hidden)


class HideEntityRequest(BaseModel):
    name: str
    category: str = "Person"
    hidden: bool = True


@app.patch("/entities/candidates/hidden")
async def set_entity_hidden(body: HideEntityRequest) -> dict[str, Any]:
    """Show or hide an entity candidate."""
    candidate = await get_candidate(body.name, body.category)
    if not candidate:
        raise HTTPException(status_code=404, detail=f"Candidate '{body.name}' ({body.category}) not found")
    await set_candidate_hidden(body.name, body.category, body.hidden)
    return {"name": body.name, "category": body.category, "hidden": body.hidden}


class UpdateCandidateRequest(BaseModel):
    name: str
    old_category: str
    new_category: str


@app.patch("/entities/candidates")
async def update_entity_candidate(body: UpdateCandidateRequest) -> dict[str, Any]:
    """Update the category of an entity candidate."""
    candidate = await get_candidate(body.name, body.old_category)
    if not candidate:
        raise HTTPException(status_code=404, detail=f"Candidate '{body.name}' ({body.old_category}) not found")
    if body.old_category == body.new_category:
        return dict(candidate)
    await update_candidate_category(body.name, body.old_category, body.new_category)
    updated = await get_candidate(body.name, body.new_category)
    return updated or {}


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


# ---------------------------------------------------------------------------
# Clarification Inbox endpoints
# ---------------------------------------------------------------------------


@app.get("/clarifications")
async def list_clarifications(
    status: str | None = Query(None, description="Filter by status: pending | resolved | dismissed"),
) -> list[dict[str, Any]]:
    """List clarifications, defaulting to pending only when no status filter is provided."""
    effective_status = status if status is not None else "pending"
    return await get_pending_clarifications(status=effective_status)


class ResolveClarificationRequest(BaseModel):
    resolved_to: str


@app.post("/clarifications/{clar_id}/resolve")
async def resolve_clarification_endpoint(
    clar_id: str, body: ResolveClarificationRequest
) -> dict[str, Any]:
    """Resolve a pending clarification and link the entry to the chosen entity."""
    from chronos.ingestion.telegram_bot import _resolve_and_link

    clar = await get_clarification(clar_id)
    if not clar:
        raise HTTPException(status_code=404, detail=f"Clarification '{clar_id}' not found")
    if clar["status"] != "pending":
        return {"id": clar_id, "status": clar["status"], "message": "Already resolved"}

    await _resolve_and_link(clar, body.resolved_to)
    return {"id": clar_id, "status": "resolved", "resolved_to": body.resolved_to}


@app.post("/clarifications/{clar_id}/dismiss")
async def dismiss_clarification_endpoint(clar_id: str) -> dict[str, Any]:
    """Dismiss a clarification without linking."""
    clar = await get_clarification(clar_id)
    if not clar:
        raise HTTPException(status_code=404, detail=f"Clarification '{clar_id}' not found")
    await dismiss_clarification(clar_id)
    return {"id": clar_id, "status": "dismissed"}


# ---------------------------------------------------------------------------
# Graph endpoints
# ---------------------------------------------------------------------------


@app.get("/graph/social-map/{person_slug}")
async def graph_social_map(person_slug: str) -> dict[str, Any]:
    """Return all connections for a person node."""
    from chronos.graph.queries import social_map
    return await social_map(person_slug)


@app.get("/graph/path")
async def graph_path(
    from_node: str = Query(..., description="Name of the source person"),
    to_node: str = Query(..., description="Name of the target person"),
    max_hops: int = Query(4, ge=1, le=8, description="Maximum path length"),
) -> dict[str, Any]:
    """Find paths between two person nodes in the knowledge graph."""
    from chronos.graph.queries import find_path
    paths = await find_path(from_node, to_node, max_hops)
    return {"from": from_node, "to": to_node, "paths": paths}


@app.get("/graph/influential")
async def graph_influential(
    limit: int = Query(10, ge=1, le=50),
    date_from: str | None = Query(None, description="Filter from date YYYY-MM-DD"),
) -> list[dict[str, Any]]:
    """Return top person nodes ranked by degree centrality."""
    from chronos.graph.queries import influential_nodes
    return await influential_nodes(limit=limit, date_from=date_from)


@app.get("/graph/community/{node_name}")
async def graph_community(node_name: str) -> dict[str, Any]:
    """Return the 2-hop neighborhood of a person node."""
    from chronos.graph.queries import community_for
    return await community_for(node_name)


class GraphReasonRequest(BaseModel):
    query: str
    date_from: str | None = None
    date_to: str | None = None


@app.post("/graph/reason")
async def graph_reason(body: GraphReasonRequest) -> dict[str, Any]:
    """Graph-augmented reasoning: extract entities from query, traverse graph, synthesize."""
    from chronos.config import settings as cfg
    from chronos.graph.queries import social_map
    from openai import AsyncOpenAI

    client = AsyncOpenAI(api_key=cfg.openai_api_key)

    # Step 1: Extract entity names from the query
    extract_resp = await client.chat.completions.create(
        model=cfg.openai_model,
        messages=[
            {"role": "system", "content": (
                'Extract person names from the query. Return JSON: {"entities": ["name1", "name2"]}'
            )},
            {"role": "user", "content": body.query},
        ],
        response_format={"type": "json_object"},
        temperature=0.0,
    )
    import json as _json
    extracted = _json.loads(extract_resp.choices[0].message.content or "{}")
    entity_names: list[str] = extracted.get("entities", [])

    # Step 2: Gather graph context for each entity
    graph_sections: list[str] = []
    for name in entity_names[:5]:
        slug = name.lower().replace(" ", "_")
        try:
            data = await social_map(slug)
            if data.get("connections"):
                conns = data["connections"][:15]
                graph_sections.append(f"Graph for {name}: {_json.dumps(conns, default=str)}")
        except Exception:
            pass

    # Step 3: Also run vector search for context
    hits = await vector_search(body.query, limit=10, date_from=body.date_from, date_to=body.date_to)
    entry_ids = [h["entry_id"] for h in hits]
    entries = await get_entries_by_ids(entry_ids) if entry_ids else []

    # Step 4: Synthesize with graph + vector context
    context_parts: list[str] = []
    if graph_sections:
        context_parts.append("KNOWLEDGE GRAPH CONTEXT:\n" + "\n".join(graph_sections))
    if entries:
        entry_lines = [f"[{e['timestamp'][:10]}] {e.get('summary', '')}" for e in entries]
        context_parts.append("JOURNAL ENTRIES:\n" + "\n".join(entry_lines))

    synth_resp = await client.chat.completions.create(
        model=cfg.openai_model,
        messages=[
            {"role": "system", "content": (
                "You are Chronos, a personal journal assistant with access to a knowledge graph "
                "of the user's relationships, events, and concepts. Use the graph context and "
                "journal entries to answer the question. Be concrete — cite names, dates, connections. "
                "3-6 sentences."
            )},
            {"role": "user", "content": (
                f"Question: {body.query}\n\n" + "\n\n".join(context_parts)
            )},
        ],
        temperature=0.3,
    )

    return {
        "query": body.query,
        "answer": synth_resp.choices[0].message.content or "",
        "entities_found": entity_names,
        "graph_context_used": len(graph_sections) > 0,
        "journal_entries_used": len(entries),
    }
