from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone

from chronos.config import settings
from chronos.db.queries import get_date_range
from chronos.vector.store import search as vector_search
from openai import AsyncOpenAI

logger = logging.getLogger(__name__)

TEMPORAL_SYSTEM = """You are a temporal reasoning assistant for a personal journal.
Given a fuzzy date description, the journal's date range, today's date, and relevant journal
excerpts with their timestamps, determine the most likely specific date for the user's memory.

Return JSON exactly:
{
  "suggested_date": "YYYY-MM-DD",
  "reasoning": "<one or two sentences explaining why>",
  "confidence": "high|medium|low"
}

Use "high" when anchor entries closely match the hint, "medium" when there are partial matches or
you are inferring from relative time, "low" when no relevant anchors exist and you are estimating."""

_client: AsyncOpenAI | None = None


def _get_client() -> AsyncOpenAI:
    global _client
    if _client is None:
        _client = AsyncOpenAI(api_key=settings.openai_api_key)
    return _client


@dataclass
class ResolveResult:
    suggested_date: str
    reasoning: str
    confidence: str
    anchor_entries: list[dict] = field(default_factory=list)


async def resolve_fuzzy_date(text: str, fuzzy_date: str) -> ResolveResult:
    """Search existing journal entries for temporal anchors and use GPT to resolve a fuzzy date.

    Returns a ResolveResult with a suggested ISO date and reasoning.
    """
    # Search for contextually related entries
    query = fuzzy_date + " " + text[:200]
    try:
        hits = await vector_search(query, limit=8)
    except Exception:
        logger.warning("Vector search failed during temporal resolution", exc_info=True)
        hits = []

    anchor_entries = [
        {"entry_id": h["entry_id"], "timestamp": h["timestamp"], "summary": h["summary"]}
        for h in hits
    ]

    # Get the journal's overall date range for context
    date_range = await get_date_range()
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    # Build context block for GPT
    if anchor_entries:
        excerpts = "\n".join(
            f"[{e['timestamp'][:10]}] {e['summary']}"
            for e in anchor_entries
        )
        context_block = f"Relevant journal excerpts:\n{excerpts}"
    else:
        context_block = "No relevant journal excerpts found."

    range_block = (
        f"Journal spans {date_range[0]} to {date_range[1]}."
        if date_range
        else "Journal is empty."
    )

    user_msg = (
        f"Today's date: {today}\n"
        f"{range_block}\n\n"
        f"User's fuzzy date hint: \"{fuzzy_date}\"\n"
        f"User's memory text: \"{text[:500]}\"\n\n"
        f"{context_block}"
    )

    client = _get_client()
    try:
        response = await client.chat.completions.create(
            model=settings.openai_model,
            messages=[
                {"role": "system", "content": TEMPORAL_SYSTEM},
                {"role": "user", "content": user_msg},
            ],
            temperature=0.2,
            max_completion_tokens=200,
            response_format={"type": "json_object"},
        )
        raw = (response.choices[0].message.content or "{}").strip()
        data = json.loads(raw)
    except Exception:
        logger.exception("Temporal Reconciler GPT call failed")
        data = {}

    suggested_date = data.get("suggested_date", today)
    reasoning = data.get("reasoning", "Could not determine a specific date; defaulting to today.")
    confidence = data.get("confidence", "low")
    if confidence not in ("high", "medium", "low"):
        confidence = "low"

    return ResolveResult(
        suggested_date=suggested_date,
        reasoning=reasoning,
        confidence=confidence,
        anchor_entries=anchor_entries,
    )
