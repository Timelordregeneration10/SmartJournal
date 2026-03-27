from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import date, timedelta
from typing import Any

from openai import AsyncOpenAI

from chronos.config import settings
from chronos.db.queries import get_date_range, list_entries_range
from chronos.indexer.librarian import _find_entity_facts
from chronos.vault.writer import read_chat_day, read_day

MANAGER_SYSTEM = """You are a research strategist analyzing a personal journal. Given a user
question and the journal's date range, produce a focused Research Directive: a 2-3 sentence
instruction that tells a reading agent exactly what evidence to look for (specific names, themes,
sentiment patterns, keywords). Be precise and concrete."""

WORKER_SYSTEM = """You are a research analyst reading a personal journal. Given a Research
Directive and a chunk of raw journal entries, extract the most relevant evidence. Respond with
JSON only:
{
  "evidence": ["<quote or paraphrase with date>", ...],   // up to 5 items, empty list if none
  "sentiment": <float -1.0 to 1.0 or null>,
  "low_signal": <true if this period has little relevant content>
}"""

SYNTHESIZER_SYSTEM = """You are Chronos, the user's personal journal assistant. Given a user
question, research fact sheets from multiple time periods, and vault source paths, synthesize
a narrative answer in "story arc" format: show how things evolved over time. Be concrete —
cite dates, names, and quotes. If evidence is sparse, say so. 3-6 sentences."""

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
        # Determine quarter end: last day of a 3-month window
        month = current.month
        year = current.year
        # Quarter end month
        end_month = month + 2
        end_year = year
        if end_month > 12:
            end_month -= 12
            end_year += 1
        # Last day of end_month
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


def _fetch_quarter_text(q_start: date, q_end: date) -> str:
    parts: list[str] = []
    current = q_start
    while current <= q_end:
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


async def _generate_directive(query: str, date_from: str, date_to: str) -> str:
    client = _get_client()
    user_msg = f"User question: {query}\nJournal date range: {date_from} to {date_to}"
    response = await client.chat.completions.create(
        model=settings.openai_model,
        messages=[
            {"role": "system", "content": MANAGER_SYSTEM},
            {"role": "user", "content": user_msg},
        ],
        temperature=0.2,
        max_tokens=150,
    )
    return (response.choices[0].message.content or "").strip()


async def _run_worker(
    directive: str,
    quarter_label: str,
    content: str,
    entity_facts: list[str],
) -> dict:
    client = _get_client()
    facts_section = ""
    if entity_facts:
        facts_section = "\n\nKnown entity facts:\n" + "\n".join(f"- {f}" for f in entity_facts)
    user_msg = (
        f"Research Directive: {directive}\n\n"
        f"Quarter: {quarter_label}\n\n"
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
            max_tokens=400,
            response_format={"type": "json_object"},
        )
        raw = (response.choices[0].message.content or "").strip()
        parsed = json.loads(raw)
        return {
            "quarter": quarter_label,
            "evidence": parsed.get("evidence", []),
            "sentiment": parsed.get("sentiment"),
            "low_signal": parsed.get("low_signal", False),
        }
    except (json.JSONDecodeError, Exception):
        return {
            "quarter": quarter_label,
            "evidence": [],
            "sentiment": None,
            "low_signal": True,
        }


async def _synthesize(
    query: str,
    fact_sheets: list[dict],
    vault_sources: list[str],
) -> str:
    client = _get_client()
    sheets_text = ""
    for fs in fact_sheets:
        evidence_lines = "\n".join(f"  - {e}" for e in fs.get("evidence", []))
        low = " [low signal]" if fs.get("low_signal") else ""
        sentiment = f" (sentiment: {fs['sentiment']:.2f})" if fs.get("sentiment") is not None else ""
        sheets_text += f"\n### {fs['quarter']}{low}{sentiment}\n{evidence_lines or '  (no relevant evidence)'}\n"
    sources_text = "\n".join(vault_sources) if vault_sources else "(none)"
    user_msg = (
        f"User question: {query}\n\n"
        f"Research fact sheets:\n{sheets_text}\n"
        f"Vault sources:\n{sources_text}"
    )
    response = await client.chat.completions.create(
        model=settings.openai_model,
        messages=[
            {"role": "system", "content": SYNTHESIZER_SYSTEM},
            {"role": "user", "content": user_msg},
        ],
        temperature=0.4,
        max_tokens=350,
    )
    return (response.choices[0].message.content or "").strip()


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

    # 3. Generate research directive
    directive = await _generate_directive(query, resolved_from, resolved_to)

    # 4. Split into quarters
    quarter_tuples = _quarters(start, end)

    # 5. Filter quarters with zero entries
    entity_facts = _find_entity_facts(query)
    tasks = []
    quarter_meta: list[tuple[str, list[str]]] = []  # (label, vault_paths)

    for q_start, q_end in quarter_tuples:
        entries = await list_entries_range(q_start.isoformat(), q_end.isoformat())
        if not entries:
            continue
        label = _quarter_label(q_start)
        content = _fetch_quarter_text(q_start, q_end)
        vault_paths = list({e["vault_path"] for e in entries})
        quarter_meta.append((label, vault_paths))
        tasks.append(_run_worker(directive, label, content, entity_facts))

    if not tasks:
        result: dict[str, Any] = {
            "query": query,
            "answer": "No relevant entries found in the specified date range.",
            "fact_sheets": [],
            "sources": [],
            "cached": False,
        }
        _write_cache(cache_key, result)
        return result

    # 6. Run workers in parallel
    fact_sheets: list[dict] = await asyncio.gather(*tasks)

    # 7. Build vault sources list
    vault_sources = []
    sources = []
    for (label, vpaths), fs in zip(quarter_meta, fact_sheets):
        vault_sources.extend(vpaths)
        sources.append({"quarter": label, "vault_paths": vpaths})

    # 8. Synthesize
    answer = await _synthesize(query, fact_sheets, vault_sources)

    result = {
        "query": query,
        "answer": answer,
        "fact_sheets": fact_sheets,
        "sources": sources,
        "cached": False,
    }
    _write_cache(cache_key, result)
    return result
