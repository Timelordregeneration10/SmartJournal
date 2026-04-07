from __future__ import annotations

import hashlib
import json
import logging
from collections import Counter
from typing import Any

from chronos.config import settings
from chronos.db.queries import (
    get_date_range,
    get_entity_mention_entries,
    list_entries_range,
)
from chronos.indexer.librarian import _find_entity_facts
from openai import AsyncOpenAI

logger = logging.getLogger(__name__)

CLASSIFIER_SYSTEM = """Given a journal search query, identify if it's about a specific person,
place, or project. Return JSON exactly:
{"entity_name": "<name or null>"}
Return null if the query is broad or thematic (e.g. "How was my year?")."""

FULL_SEARCH_SYSTEM = """You are Chronos, a personal journal analyst. Given a user question and
dated entry summaries, produce a structured life-chapter report. Return JSON exactly:
{
  "narrative": "<3-5 sentence chronological story using phase-based language>",
  "key_dates": ["<YYYY-MM-DD: brief event>", ...],
  "entity_connections": [
    {"name": "<entity>", "state": "active|dormant|fading", "note": "<1 sentence>"}
  ],
  "confidence_score": <0.0-1.0, reflecting how richly the summaries cover this topic>,
  "drill_down_hint": "<null, or specific suggestion like 'August 2024 appears significant — Deep Search may reveal more detail'>"
}
Use at most 5 key_dates. Use phase-based language in the narrative (e.g. "initially", "by mid-2024",
"recently"). If summaries are sparse, set confidence_score low and provide a drill_down_hint."""

MAX_SUMMARY_CHARS = 100_000
CACHE_TTL_HOURS = 24

_client: AsyncOpenAI | None = None


def _get_client() -> AsyncOpenAI:
    global _client
    if _client is None:
        _client = AsyncOpenAI(api_key=settings.openai_api_key)
    return _client


def _cache_key(query: str, date_from: str | None, date_to: str | None) -> str:
    return hashlib.md5(f"{query}|{date_from}|{date_to}".encode()).hexdigest()


def _cache_path():
    return settings.data_dir / "cache" / "full_searches.json"


def _read_cache(key: str) -> dict | None:
    import time
    path = _cache_path()
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    entry = data.get(key)
    if not entry:
        return None
    age_hours = (time.time() - entry.get("_cached_at", 0)) / 3600
    if age_hours > CACHE_TTL_HOURS:
        return None
    return {k: v for k, v in entry.items() if k != "_cached_at"}


def _write_cache(key: str, result: dict) -> None:
    import time
    path = _cache_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (json.JSONDecodeError, OSError):
        data = {}
    data[key] = {**result, "_cached_at": time.time()}
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


async def _classify_query(query: str) -> str | None:
    """Single cheap GPT call: extract entity name from query, or return None."""
    client = _get_client()
    try:
        response = await client.chat.completions.create(
            model=settings.openai_model,
            messages=[
                {"role": "system", "content": CLASSIFIER_SYSTEM},
                {"role": "user", "content": query},
            ],
            temperature=0.0,
            max_completion_tokens=30,
            response_format={"type": "json_object"},
        )
        raw = (response.choices[0].message.content or "{}").strip()
        data = json.loads(raw)
        name = data.get("entity_name")
        return name if name and name != "null" else None
    except Exception:
        logger.warning("Full search classifier failed", exc_info=True)
        return None


def _cluster_months(entries: list[dict], top_n: int = 6) -> list[str]:
    """Return top-N months (YYYY-MM) by entry count — Primary Chapters."""
    counts: Counter = Counter(e["timestamp"][:7] for e in entries)
    return [month for month, _ in counts.most_common(top_n)]


def _filter_to_months(entries: list[dict], months: list[str]) -> list[dict]:
    """Return only entries whose timestamp falls in the given YYYY-MM list."""
    month_set = set(months)
    return [e for e in entries if e["timestamp"][:7] in month_set]


def _format_summaries(entries: list[dict]) -> str:
    """Format entries as '[YYYY-MM-DD] {summary}' lines. Skip entries without summary."""
    lines = []
    for e in entries:
        summary = e.get("summary")
        if not summary:
            continue
        date_str = e["timestamp"][:10]
        lines.append(f"[{date_str}] {summary}")
    combined = "\n".join(lines)
    return combined[:MAX_SUMMARY_CHARS]


def _load_rollup_context(months: list[str]) -> dict[str, str]:
    """For each YYYY-MM in months, load rollup prose if a rollup file exists.

    Returns a dict mapping YYYY-MM -> narrative_text for covered months only.
    """
    from chronos.indexer.rollup import load_rollup
    result: dict[str, str] = {}
    for month in months:
        narrative = load_rollup(month)
        if narrative and narrative.strip():
            result[month] = narrative
    return result


def _format_summaries_with_rollups(
    entries: list[dict],
    rollup_context: dict[str, str],
) -> str:
    """Rollup-first formatting: substitute rollup prose for months that have one.

    For months present in rollup_context, emit a single compact block:
        [YYYY-MM rollup] <narrative>
    For months without a rollup, fall back to per-entry [YYYY-MM-DD] lines.

    Combined output is truncated to MAX_SUMMARY_CHARS.
    """
    # Group months in chronological order
    all_months = sorted({e["timestamp"][:7] for e in entries})
    lines: list[str] = []
    entry_by_month: dict[str, list[dict]] = {}
    for e in entries:
        m = e["timestamp"][:7]
        entry_by_month.setdefault(m, []).append(e)

    for month in all_months:
        if month in rollup_context:
            lines.append(f"[{month} rollup] {rollup_context[month]}")
        else:
            for e in sorted(entry_by_month.get(month, []), key=lambda x: x["timestamp"]):
                summary = e.get("summary")
                if not summary:
                    continue
                lines.append(f"[{e['timestamp'][:10]}] {summary}")

    combined = "\n".join(lines)
    return combined[:MAX_SUMMARY_CHARS]


def _confidence_score(entries: list[dict]) -> float:
    """Structural confidence: fraction of entries that have a non-null summary."""
    if not entries:
        return 0.0
    indexed = sum(1 for e in entries if e.get("summary"))
    return round(indexed / len(entries), 2)


async def _fetch_graph_context(entity_name: str) -> str:
    """Fetch graph social map for an entity, returning a text summary or empty string."""
    try:
        from chronos.graph.queries import social_map
        slug = entity_name.lower().replace(" ", "_")
        data = await social_map(slug)
        conns = data.get("connections", [])
        if not conns:
            return ""
        lines = []
        for c in conns[:15]:
            rel = c.get("relationship", "")
            name = c.get("name") or c.get("title") or c.get("id", "")
            lines.append(f"  - {rel}: {name}")
        return f"\n\nKnowledge graph connections for {entity_name}:\n" + "\n".join(lines)
    except Exception:
        return ""


async def full_search(
    query: str,
    date_from: str | None = None,
    date_to: str | None = None,
) -> dict[str, Any]:
    # 1. Cache check
    cache_key = _cache_key(query, date_from, date_to)
    cached = _read_cache(cache_key)
    if cached is not None:
        return {**cached, "cached": True}

    # 2. Resolve date range
    db_range = await get_date_range()
    if db_range is None:
        return {
            "query": query,
            "narrative": "There are no entries in the journal yet.",
            "key_dates": [],
            "entity_connections": [],
            "confidence_score": 0.0,
            "drill_down_hint": None,
            "mode": "temporal_scan",
            "entity_name": None,
            "cached": False,
        }
    db_start, db_end = db_range
    resolved_from = date_from or db_start
    resolved_to = date_to or db_end

    # 3. Classify query
    entity_name = await _classify_query(query)

    # 4. Fetch relevant entries
    mode: str
    entries: list[dict]

    if entity_name:
        all_entity_entries = await get_entity_mention_entries(entity_name, resolved_from, resolved_to)
        if all_entity_entries:
            primary_months = _cluster_months(all_entity_entries, top_n=6)
            entries = _filter_to_months(all_entity_entries, primary_months)
            mode = "anchor_cluster"
        else:
            # Entity not promoted yet — fall back to full range scan
            entries = await list_entries_range(resolved_from, resolved_to)
            mode = "temporal_scan"
    else:
        entries = await list_entries_range(resolved_from, resolved_to)
        mode = "temporal_scan"

    if not entries:
        result: dict[str, Any] = {
            "query": query,
            "narrative": "No entries found in the specified date range.",
            "key_dates": [],
            "entity_connections": [],
            "confidence_score": 0.0,
            "drill_down_hint": "No journal entries found — try ingesting some entries first.",
            "mode": mode,
            "entity_name": entity_name,
            "cached": False,
        }
        _write_cache(cache_key, result)
        return result

    # 5. Compute structural confidence before the LLM call
    confidence = _confidence_score(entries)

    # 6. Format summaries for LLM (rollup-first: substitute monthly rollups where available)
    all_months = list({e["timestamp"][:7] for e in entries})
    rollup_context = _load_rollup_context(all_months)
    summaries_text = _format_summaries_with_rollups(entries, rollup_context)

    if not summaries_text.strip():
        result = {
            "query": query,
            "narrative": "Entries exist but none have been indexed yet — summaries are not available.",
            "key_dates": [],
            "entity_connections": [],
            "confidence_score": 0.0,
            "drill_down_hint": "Entries are not yet indexed. Run the indexer or use Deep Search to scan raw vault files.",
            "mode": mode,
            "entity_name": entity_name,
            "cached": False,
        }
        _write_cache(cache_key, result)
        return result

    # 7. Inject known entity facts + graph context
    entity_facts = _find_entity_facts(query)
    facts_section = ""
    if entity_facts:
        facts_section = "\n\nKnown facts:\n" + "\n".join(f"- {f}" for f in entity_facts)

    graph_section = ""
    if entity_name:
        graph_section = await _fetch_graph_context(entity_name)

    user_msg = (
        f"User question: {query}\n\n"
        f"Entry summaries ({len(entries)} entries, {resolved_from} to {resolved_to}):\n"
        f"{summaries_text}"
        f"{facts_section}"
        f"{graph_section}"
    )

    # 8. Single LLM call
    client = _get_client()
    try:
        response = await client.chat.completions.create(
            model=settings.openai_model,
            messages=[
                {"role": "system", "content": FULL_SEARCH_SYSTEM},
                {"role": "user", "content": user_msg},
            ],
            temperature=0.3,
            max_completion_tokens=600,
            response_format={"type": "json_object"},
        )
        raw = (response.choices[0].message.content or "{}").strip()
        data = json.loads(raw)
    except Exception:
        logger.exception("Full search LLM call failed")
        data = {}

    narrative = data.get("narrative", "Unable to synthesize a narrative from the available summaries.")
    key_dates = data.get("key_dates", [])
    entity_connections = data.get("entity_connections", [])
    drill_down_hint = data.get("drill_down_hint") or None

    # 9. Force drill_down_hint if structural confidence is low
    if confidence < 0.3 and not drill_down_hint:
        drill_down_hint = (
            f"Only {int(confidence * 100)}% of entries in this period are indexed. "
            "Consider using Deep Search to scan raw vault files for more detail."
        )

    result = {
        "query": query,
        "narrative": narrative,
        "key_dates": key_dates,
        "entity_connections": entity_connections,
        "confidence_score": confidence,
        "drill_down_hint": drill_down_hint,
        "mode": mode,
        "entity_name": entity_name,
        "rollup_months_used": len(rollup_context),
        "cached": False,
    }
    _write_cache(cache_key, result)
    return result
