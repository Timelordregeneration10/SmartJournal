from __future__ import annotations

import asyncio
import hashlib
import json
from collections import Counter
from datetime import date, timedelta
from typing import Any

from chronos.config import settings
from chronos.db.queries import (
    get_date_range,
    get_entity_mention_entries,
    list_entries_range,
)
from chronos.indexer.librarian import _find_entity_facts
from chronos.vault.writer import read_chat_day, read_day
from openai import AsyncOpenAI

MANAGER_SYSTEM = """You are a research strategist analyzing a personal journal. Given a user
question and the journal's date range, produce a research plan.

Return JSON exactly:
{
  "directive": "<2-3 sentence instruction telling a reading agent what evidence to look for>",
  "mode": "anchor_zoom",
  "entity_name": "<name of the person, place, or project the question is about>"
}

Use "anchor_zoom" when the query is about a specific person, place, or project (e.g. "What kind
of person is Iris?", "Tell me about Sarah", "Everything about my trip to Tokyo").
Use "quarterly" (with entity_name=null) for broad thematic questions such as
"How was my year?", "Summary of 2024", "How has my mood been?".
Be precise and concrete in the directive."""

WORKER_SYSTEM = """You are a research analyst reading a personal journal. Given a Research
Directive and a chunk of raw journal entries, extract the most relevant evidence. Respond with
JSON only:
{
  "evidence": ["<quote or paraphrase with date>", ...],   // up to 5 items, empty list if none
  "sentiment": <float -1.0 to 1.0 or null>,
  "low_signal": <true if this period has little relevant content>
}"""

SYNTHESIZER_SYSTEM = """You are Chronos, the user's personal journal assistant. Given a user
question, research fact sheets from multiple time periods, vault source paths, and optionally a
connection trend summary, synthesize a narrative answer in "story arc" format: show how things
evolved over time. Be concrete — cite dates, names, and quotes. If the trend shows a tapering
or low-frequency connection, characterize it. If evidence is sparse, say so. 3-6 sentences."""

MAX_WORKER_CHARS = 80_000
CACHE_TTL_HOURS = 24

_client: AsyncOpenAI | None = None


def _get_client() -> AsyncOpenAI:
    global _client
    if _client is None:
        _client = AsyncOpenAI(api_key=settings.openai_api_key)
    return _client


def _quarters(start: date, end: date) -> list[tuple[date, date]]:
    """Split [start, end] into 3-month blocks. Returns list of (q_start, q_end)."""
    quarters = []
    current = start
    while current <= end:
        month = current.month
        year = current.year
        end_month = month + 2
        end_year = year
        if end_month > 12:
            end_month -= 12
            end_year += 1
        if end_month == 12:
            q_end = date(end_year + 1, 1, 1) - timedelta(days=1)
        else:
            q_end = date(end_year, end_month + 1, 1) - timedelta(days=1)
        q_end = min(q_end, end)
        quarters.append((current, q_end))
        current = q_end + timedelta(days=1)
    return quarters


def _quarter_label(q_start: date) -> str:
    q = (q_start.month - 1) // 3 + 1
    return f"{q_start.year}-Q{q}"


def _fetch_window_text(window_start: date, window_end: date) -> str:
    """Read all vault files (journal + chat) day-by-day for a date window."""
    parts: list[str] = []
    current = window_start
    while current <= window_end:
        day_str = current.isoformat()
        journal = read_day(day_str)
        chat = read_chat_day(day_str)
        if journal:
            parts.append(journal)
        if chat:
            parts.append(chat)
        current += timedelta(days=1)
    combined = "\n".join(parts)
    return combined[:MAX_WORKER_CHARS]


def _cache_key(query: str, date_from: str | None, date_to: str | None) -> str:
    return hashlib.md5(f"{query}|{date_from}|{date_to}".encode()).hexdigest()


def _cache_path():
    return settings.data_dir / "cache" / "deep_searches.json"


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
    result = {k: v for k, v in entry.items() if k != "_cached_at"}
    return result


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


async def _generate_directive(query: str, date_from: str, date_to: str) -> dict:
    """Call GPT manager to get directive + mode + entity_name. Returns a dict."""
    client = _get_client()
    user_msg = f"User question: {query}\nJournal date range: {date_from} to {date_to}"
    response = await client.chat.completions.create(
        model=settings.openai_model,
        messages=[
            {"role": "system", "content": MANAGER_SYSTEM},
            {"role": "user", "content": user_msg},
        ],
        temperature=0.2,
        max_completion_tokens=200,
        response_format={"type": "json_object"},
    )
    raw = (response.choices[0].message.content or "{}").strip()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        data = {}
    return {
        "directive": data.get("directive", query),
        "mode": data.get("mode", "quarterly"),
        "entity_name": data.get("entity_name") or None,
    }


async def _run_worker(
    directive: str,
    window_label: str,
    content: str,
    entity_facts: list[str],
) -> dict:
    client = _get_client()
    facts_section = ""
    if entity_facts:
        facts_section = "\n\nKnown entity facts:\n" + "\n".join(f"- {f}" for f in entity_facts)
    user_msg = (
        f"Research Directive: {directive}\n\n"
        f"Window: {window_label}\n\n"
        f"Journal content:\n{content}"
        f"{facts_section}"
    )
    try:
        response = await client.chat.completions.create(
            model=settings.openai_model,
            messages=[
                {"role": "system", "content": WORKER_SYSTEM},
                {"role": "user", "content": user_msg},
            ],
            temperature=0.1,
            max_completion_tokens=400,
            response_format={"type": "json_object"},
        )
        raw = (response.choices[0].message.content or "").strip()
        parsed = json.loads(raw)
        return {
            "quarter": window_label,
            "evidence": parsed.get("evidence", []),
            "sentiment": parsed.get("sentiment"),
            "low_signal": parsed.get("low_signal", False),
        }
    except (json.JSONDecodeError, Exception):
        return {
            "quarter": window_label,
            "evidence": [],
            "sentiment": None,
            "low_signal": True,
        }


async def _fetch_graph_context(entity_name: str | None) -> str:
    """Fetch graph social map for an entity, returning a text summary or empty string."""
    if not entity_name:
        return ""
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


async def _synthesize(
    query: str,
    fact_sheets: list[dict],
    vault_sources: list[str],
    connection_trend: dict | None = None,
    graph_context: str = "",
) -> str:
    client = _get_client()
    sheets_text = ""
    for fs in fact_sheets:
        evidence_lines = "\n".join(f"  - {e}" for e in fs.get("evidence", []))
        low = " [low signal]" if fs.get("low_signal") else ""
        sentiment = f" (sentiment: {fs['sentiment']:.2f})" if fs.get("sentiment") is not None else ""
        sheets_text += f"\n### {fs['quarter']}{low}{sentiment}\n{evidence_lines or '  (no relevant evidence)'}\n"
    sources_text = "\n".join(vault_sources) if vault_sources else "(none)"

    trend_section = ""
    if connection_trend:
        t = connection_trend
        active_str = "active (mentioned recently)" if t["active"] else "not recently active"
        trend_section = (
            f"\n\nConnection trend: {t['total_mentions']} total mentions, "
            f"trend={t['trend']}, {active_str}\n"
            f"Frequency by period: {t['buckets']}"
        )

    user_msg = (
        f"User question: {query}\n\n"
        f"Research fact sheets:\n{sheets_text}\n"
        f"Vault sources:\n{sources_text}"
        f"{trend_section}"
        f"{graph_context}"
    )
    response = await client.chat.completions.create(
        model=settings.openai_model,
        messages=[
            {"role": "system", "content": SYNTHESIZER_SYSTEM},
            {"role": "user", "content": user_msg},
        ],
        temperature=0.4,
        max_completion_tokens=350,
    )
    return (response.choices[0].message.content or "").strip()


def _mention_trend(entries: list[dict]) -> dict:
    """Phase 2.9 — compute mention-frequency trend for connection analysis."""
    dates = [e["timestamp"][:10] for e in entries]
    half_years = Counter(
        f"{d[:4]}-H{'1' if int(d[5:7]) <= 6 else '2'}" for d in dates
    )
    sorted_buckets = sorted(half_years.items())
    counts = [v for _, v in sorted_buckets]

    if len(counts) >= 2:
        recent = counts[-1]
        avg_older = sum(counts[:-1]) / len(counts[:-1])
        trend = "tapering" if recent < avg_older * 0.5 else (
            "rising" if recent > avg_older * 1.5 else "stable"
        )
    else:
        trend = "stable"

    today = date.today()
    last_mention = max(dates) if dates else ""
    active = bool(last_mention and (today - date.fromisoformat(last_mention)).days <= 90)

    return {
        "buckets": dict(sorted_buckets),
        "trend": trend,
        "active": active,
        "total_mentions": len(entries),
    }


async def _anchor_windows(
    entity_name: str,
    date_from: str | None,
    date_to: str | None,
) -> list[dict]:
    """Compute Origins, Peak, and Current State windows for an entity.

    Returns list of {label, date_from: date, date_to: date} dicts.
    Returns empty list if entity has no promoted entries (caller falls back to quarterly).
    """
    entries = await get_entity_mention_entries(entity_name, date_from, date_to)
    if not entries:
        return []

    dates = sorted({date.fromisoformat(e["timestamp"][:10]) for e in entries})
    windows: list[dict] = []

    # Origins: first contact ± 14 days
    first = dates[0]
    origins_start = first - timedelta(days=14)
    origins_end = first + timedelta(days=14)
    windows.append({"label": "Origins", "date_from": origins_start, "date_to": origins_end})

    # Peak intensity: top 3 months by mention count (skip if fully inside Origins window)
    month_counts: Counter = Counter(d.strftime("%Y-%m") for d in dates)
    for month_str, _ in month_counts.most_common(3):
        y, m = int(month_str[:4]), int(month_str[5:])
        m_start = date(y, m, 1)
        next_m = m % 12 + 1
        next_y = y + (1 if m == 12 else 0)
        m_end = date(next_y, next_m, 1) - timedelta(days=1)
        # Skip if fully contained within Origins
        if m_start >= origins_start and m_end <= origins_end:
            continue
        windows.append({"label": f"Peak {month_str}", "date_from": m_start, "date_to": m_end})

    # Current State: 30-day window ending at last mention (skip if same as Origins)
    last = dates[-1]
    if last > origins_end:
        windows.append({
            "label": "Current State",
            "date_from": last - timedelta(days=30),
            "date_to": last,
        })

    return windows


async def deep_search(
    query: str,
    date_from: str | None = None,
    date_to: str | None = None,
) -> dict:
    # 1. Check cache
    cache_key = _cache_key(query, date_from, date_to)
    cached = _read_cache(cache_key)
    if cached is not None:
        return {**cached, "cached": True}

    # 2. Resolve date range
    db_range = await get_date_range()
    if db_range is None:
        return {
            "query": query,
            "answer": "There are no entries in the journal yet.",
            "fact_sheets": [],
            "sources": [],
            "cached": False,
        }
    db_start, db_end = db_range
    resolved_from = date_from if date_from else db_start
    resolved_to = date_to if date_to else db_end

    start = date.fromisoformat(resolved_from)
    end = date.fromisoformat(resolved_to)

    # 3. Generate research directive (now returns dict with mode + entity_name)
    manager_data = await _generate_directive(query, resolved_from, resolved_to)
    directive = manager_data["directive"]
    mode = manager_data.get("mode", "quarterly")
    entity_name = manager_data.get("entity_name")

    entity_facts = _find_entity_facts(query)

    # 4. Choose strategy: Anchor & Zoom vs. Quarterly
    use_anchor_zoom = mode == "anchor_zoom" and bool(entity_name)
    connection_trend: dict | None = None

    if use_anchor_zoom:
        # type: ignore[arg-type]
        all_entries = await get_entity_mention_entries(entity_name, resolved_from, resolved_to)
        connection_trend = _mention_trend(all_entries) if all_entries else None
        windows = await _anchor_windows(entity_name, resolved_from, resolved_to)  # type: ignore[arg-type]

        if windows:
            tasks = []
            window_labels: list[str] = []
            for w in windows:
                content = _fetch_window_text(w["date_from"], w["date_to"])
                if not content.strip():
                    continue
                window_labels.append(w["label"])
                tasks.append(_run_worker(directive, w["label"], content, entity_facts))

            if tasks:
                fact_sheets: list[dict] = await asyncio.gather(*tasks)
                vault_sources = []
                sources = []
                for label, fs in zip(window_labels, fact_sheets):
                    sources.append({"quarter": label, "vault_paths": []})
                graph_ctx = await _fetch_graph_context(entity_name)
                answer = await _synthesize(query, fact_sheets, vault_sources, connection_trend, graph_ctx)
                result: dict[str, Any] = {
                    "query": query,
                    "answer": answer,
                    "fact_sheets": fact_sheets,
                    "sources": sources,
                    "mode": "anchor_zoom",
                    "entity_name": entity_name,
                    "connection_trend": connection_trend,
                    "cached": False,
                }
                _write_cache(cache_key, result)
                return result
        # Entity not promoted / no entries — fall through to quarterly

    # 5. Quarterly path (original logic, untouched)
    quarter_tuples = _quarters(start, end)
    tasks = []
    quarter_meta: list[tuple[str, list[str]]] = []

    for q_start, q_end in quarter_tuples:
        entries = await list_entries_range(q_start.isoformat(), q_end.isoformat())
        if not entries:
            continue
        label = _quarter_label(q_start)
        content = _fetch_window_text(q_start, q_end)
        vault_paths = list({e["vault_path"] for e in entries})
        quarter_meta.append((label, vault_paths))
        tasks.append(_run_worker(directive, label, content, entity_facts))

    if not tasks:
        result = {
            "query": query,
            "answer": "No relevant entries found in the specified date range.",
            "fact_sheets": [],
            "sources": [],
            "mode": "quarterly",
            "entity_name": None,
            "connection_trend": None,
            "cached": False,
        }
        _write_cache(cache_key, result)
        return result

    fact_sheets = await asyncio.gather(*tasks)

    vault_sources = []
    sources = []
    for (label, vpaths), fs in zip(quarter_meta, fact_sheets):
        vault_sources.extend(vpaths)
        sources.append({"quarter": label, "vault_paths": vpaths})

    answer = await _synthesize(query, fact_sheets, vault_sources, connection_trend)

    result = {
        "query": query,
        "answer": answer,
        "fact_sheets": fact_sheets,
        "sources": sources,
        "mode": "quarterly",
        "entity_name": entity_name,
        "connection_trend": None,
        "cached": False,
    }
    _write_cache(cache_key, result)
    return result
