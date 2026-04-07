from __future__ import annotations

import json
from typing import Any

from chronos.config import settings
from openai import AsyncOpenAI

LIBRARIAN_SYSTEM = """\
You are Chronos, the user's personal journal assistant. \
Given relevant journal entries and known facts about people or topics mentioned, \
synthesize a direct, specific answer to the user's question. \
Be concrete — include names, dates, and details when available. \
If the information is not in the context, say so honestly. \
Keep your response to 2–4 sentences.\
"""

_client: AsyncOpenAI | None = None


def _get_client() -> AsyncOpenAI:
    global _client
    if _client is None:
        _client = AsyncOpenAI(api_key=settings.openai_api_key)
    return _client


def _find_entity_facts(query: str) -> list[str]:
    """Return 'Name: fact' strings for any entity whose name appears in the query."""
    facts = []
    for json_path in settings.entities_dir.rglob("*.json"):
        data = json.loads(json_path.read_text())
        name = data.get("name", "")
        if name and name.lower() in query.lower():
            for fact in data.get("facts", []):
                facts.append(f"{name}: {fact}")
    return facts


async def synthesize_answer(query: str, entries: list[dict[str, Any]], entity_facts: list[str]) -> str:
    context = "\n".join(
        f"[{e['timestamp'][:10]}] {e.get('summary', '')}"
        for e in entries if e.get("summary")
    )
    entity_ctx = (
        "\n\nKnown facts:\n" + "\n".join(f"- {f}" for f in entity_facts)
        if entity_facts else ""
    )
    user_msg = f"Question: {query}\n\nJournal entries:\n{context}{entity_ctx}"
    client = _get_client()
    response = await client.chat.completions.create(
        model=settings.openai_model,
        messages=[
            {"role": "system", "content": LIBRARIAN_SYSTEM},
            {"role": "user", "content": user_msg},
        ],
        temperature=0.3,
        max_completion_tokens=200,
    )
    return (response.choices[0].message.content or "").strip()


async def answer(query: str, entries: list[dict[str, Any]]) -> str:
    entity_facts = _find_entity_facts(query)
    return await synthesize_answer(query, entries, entity_facts)
