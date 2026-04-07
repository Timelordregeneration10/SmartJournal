"""Temporal fracturing — split a retrospective journal entry into dated segments."""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import date

from openai import AsyncOpenAI

from chronos.config import settings
from chronos.db.queries import get_date_range
from chronos.vector.store import search as vector_search

logger = logging.getLogger(__name__)

FRACTURE_SYSTEM = """\
You are a temporal parser for a personal journal. Given a retrospective journal entry \
that spans multiple time periods, split it into chronological segments and infer the \
approximate date for each.

Return valid JSON only — no markdown fences, no extra text:
{
  "segments": [
    {
      "text": "<segment text — verbatim content from the input>",
      "approximate_date": "<YYYY-MM-DD>",
      "confidence": <float 0.0-1.0>,
      "reasoning": "<one sentence: how you inferred this date>"
    }
  ]
}

Rules:
- Split at natural temporal boundaries ("In May 2023", "Later that year", "the next month", etc.)
- For explicit dates/months, use the 1st of the month if no day is given
- TEMPORAL CHAINING — this is critical: when a relative expression appears ("4 months later",
  "the following week", "two years after that", "a month later"), you MUST arithmetically
  compute the actual calendar date by adding the offset to the most recent explicit anchor.
  Example: anchor = May 2023, "4 months later" → September 2023 (2023-09-01).
  Never leave a relative reference unresolved — always produce a concrete YYYY-MM-DD.
- Chain multiple hops: if segment 2 is "3 months later" after segment 1 (which was itself
  inferred from a relative reference), carry the computed date forward as the new anchor.
- Preserve ALL text between the delimiter lines — every sentence from the journal entry must appear in exactly one segment. The context above the delimiter (today's date, journal range, anchors) is metadata only — never include it in any segment's text
- Sort segments chronologically by approximate_date
- If the whole entry refers to one time period, return a single segment
- Match the language of the input in all text fields
- Today's date and existing journal anchors are provided in the user message — use them to calibrate inferred dates
"""


@dataclass
class FracturedSegment:
    text: str
    approximate_date: str  # YYYY-MM-DD
    confidence: float
    reasoning: str


async def fracture_journal(text: str) -> list[FracturedSegment]:
    """Split a retrospective journal entry into time-stamped segments."""
    client = AsyncOpenAI(api_key=settings.openai_api_key)
    today = date.today().isoformat()

    # Search existing journal for temporal anchors to help calibrate inferred dates
    try:
        hits = await vector_search(text[:300], limit=8)
    except Exception:
        logger.warning("Vector search failed during fracture — proceeding without anchors", exc_info=True)
        hits = []

    anchor_lines = [
        f"[{h['timestamp'][:10]}] {h['summary']}"
        for h in hits
        if h.get("summary")
    ]

    date_range = await get_date_range()
    range_line = (
        f"Journal spans {date_range[0]} to {date_range[1]}."
        if date_range
        else "Journal is empty."
    )

    anchors_block = (
        "Existing journal anchors (use these to calibrate inferred dates):\n"
        + "\n".join(anchor_lines)
        if anchor_lines
        else "No existing journal anchors found."
    )

    user_msg = (
        f"Today is {today}.\n"
        f"{range_line}\n\n"
        f"{anchors_block}\n\n"
        f"--- JOURNAL ENTRY TO FRACTURE (split only the text below this line) ---\n"
        f"{text}\n"
        f"--- END OF JOURNAL ENTRY ---"
    )

    response = await client.chat.completions.create(
        model=settings.openai_model,
        messages=[
            {"role": "system", "content": FRACTURE_SYSTEM},
            {"role": "user", "content": user_msg},
        ],
        response_format={"type": "json_object"},
        temperature=0.1,
    )

    raw = response.choices[0].message.content or "{}"
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        logger.error("Fracture returned invalid JSON: %s", raw)
        return [FracturedSegment(text=text, approximate_date=today, confidence=0.3, reasoning="Parse error — falling back to today")]

    segments = [
        FracturedSegment(
            text=s["text"],
            approximate_date=s["approximate_date"],
            confidence=float(s.get("confidence", 0.5)),
            reasoning=s.get("reasoning", ""),
        )
        for s in data.get("segments", [])
        if s.get("text") and s.get("approximate_date")
    ]

    if not segments:
        segments = [FracturedSegment(text=text, approximate_date=today, confidence=0.3, reasoning="No segments detected")]

    return segments
