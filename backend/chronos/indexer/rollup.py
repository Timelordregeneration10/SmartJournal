"""Monthly rollup generation — pre-synthesized per-month narrative files.

Rollup files live at data/vault/rollups/YYYY-MM.md and are included in
chronos export / import automatically (vault_dir rglob covers them).
"""
from __future__ import annotations

import calendar
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from chronos.config import settings
from chronos.db.queries import get_date_range, list_entries_range
from openai import AsyncOpenAI

logger = logging.getLogger(__name__)

ROLLUP_SYSTEM = """\
You are Chronos, a personal journal archivist. Given dated entry summaries for a single
calendar month, write a detailed monthly chronicle for long-term memory storage.

## What to INCLUDE
- Named people: every person mentioned more than once, their role, and what happened with them
- Concrete milestones: decisions made, projects started or finished, places visited, events attended
- Emotional turning points: moments of stress, joy, uncertainty, or resolution — even if brief
- Recurring themes: patterns across the month (e.g., "work pressure", "social reconnection")
- Notable firsts or lasts: first time something happened, endings, transitions
- Any entry that seems anomalous or particularly significant

## What to OMIT
- Routine, uneventful days with no meaningful content
- Repetitive logistics (commutes, meals, errands) unless they carry meaning
- Vague filler phrases like "had a good day" with no supporting detail

## Format
Write in flowing prose divided into titled sections:

### Overview
2–3 sentences orienting the month — its dominant mood, main focus, and how it sits in the
broader arc of the journal.

### Key Events & Milestones
Narrative paragraphs covering the most significant developments, in rough chronological order.
Name specific dates when relevant (e.g., "On the 14th, ...").

### People & Relationships
For each person mentioned across the month, a short paragraph on what happened, the nature
of the interaction, and any shift in the relationship.
Omit people mentioned only once with no meaningful context.

### Themes & Patterns
1–3 paragraphs on recurring motifs, tensions, or growth areas visible across the month.

### Emotional Arc
A short paragraph (3–5 sentences) tracing the emotional trajectory: how the month opened,
any inflection points, and how it ended.

Total target: 400–800 words. Write more when the month is eventful; less when quiet.
Do not invent details not present in the summaries.
"""

_client: AsyncOpenAI | None = None


def _get_client() -> AsyncOpenAI:
    global _client
    if _client is None:
        _client = AsyncOpenAI(api_key=settings.openai_api_key)
    return _client


# ---------------------------------------------------------------------------
# Pure / sync helpers
# ---------------------------------------------------------------------------

def rollup_path(month: str) -> Path:
    """Return the filesystem path for a given YYYY-MM rollup (may not exist)."""
    return settings.rollups_dir / f"{month}.md"


def rollup_exists(month: str) -> bool:
    """Return True if the rollup file for YYYY-MM already exists on disk."""
    return rollup_path(month).exists()


def load_rollup(month: str) -> str | None:
    """Read an existing rollup file and return the prose body (frontmatter stripped).

    Returns None if no rollup exists for the month.
    """
    path = rollup_path(month)
    if not path.exists():
        return None
    content = path.read_text(encoding="utf-8")
    # Strip YAML frontmatter: split on "---" delimiters
    parts = content.split("---", 2)
    if len(parts) >= 3:
        return parts[2].strip()
    return content.strip()


def list_rollup_months() -> list[str]:
    """Return a sorted list of YYYY-MM strings for all existing rollup files."""
    if not settings.rollups_dir.exists():
        return []
    return sorted(
        p.stem for p in settings.rollups_dir.glob("*.md")
        if len(p.stem) == 7 and p.stem[4] == "-"
    )


def _complete_past_months(date_from: str, date_to: str) -> list[str]:
    """Return all YYYY-MM strings between date_from and date_to that are strictly
    before the current calendar month. Pure function — no I/O.

    Args:
        date_from: ISO date string YYYY-MM-DD (start bound).
        date_to:   ISO date string YYYY-MM-DD (end bound, inclusive).

    Returns:
        Sorted list of YYYY-MM strings representing complete past months.
    """
    from datetime import date
    today = date.today()
    current_month = today.strftime("%Y-%m")

    start_year, start_month = int(date_from[:4]), int(date_from[5:7])
    end_year, end_month = int(date_to[:4]), int(date_to[5:7])

    months: list[str] = []
    y, m = start_year, start_month
    while (y, m) <= (end_year, end_month):
        month_str = f"{y:04d}-{m:02d}"
        if month_str < current_month:
            months.append(month_str)
        if m == 12:
            y, m = y + 1, 1
        else:
            m += 1
    return months


def _build_rollup_markdown(
    month: str,
    narrative: str,
    entry_count: int,
    coverage: float,
) -> str:
    """Render the complete rollup .md file content with YAML frontmatter + prose body."""
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return (
        f"---\n"
        f"month: {month}\n"
        f"generated_at: {generated_at}\n"
        f"entry_count: {entry_count}\n"
        f"coverage: {coverage}\n"
        f"---\n\n"
        f"{narrative}\n"
    )


# ---------------------------------------------------------------------------
# Async helpers
# ---------------------------------------------------------------------------

async def _call_rollup_llm(month: str, summaries_text: str, entry_count: int) -> str:
    """Single LLM call → structured prose narrative string.

    Uses settings.openai_model with temperature=0.4, max_completion_tokens=1500.
    Returns empty string on failure (caller logs and skips).
    """
    client = _get_client()
    month_label = datetime.strptime(month, "%Y-%m").strftime("%B %Y")
    user_msg = (
        f"Month: {month_label}\n"
        f"Entries ({entry_count} indexed):\n\n"
        f"{summaries_text}"
    )
    try:
        response = await client.chat.completions.create(
            model=settings.openai_model,
            messages=[
                {"role": "system", "content": ROLLUP_SYSTEM},
                {"role": "user", "content": user_msg},
            ],
            temperature=0.4,
            max_completion_tokens=1500,
        )
        return (response.choices[0].message.content or "").strip()
    except Exception:
        logger.exception("Rollup LLM call failed for %s", month)
        return ""


# ---------------------------------------------------------------------------
# Public async API
# ---------------------------------------------------------------------------

async def generate_rollup(month: str, *, overwrite: bool = False) -> Path | None:
    """Generate and write a rollup for YYYY-MM.

    Args:
        month:     Target month in "YYYY-MM" format.
        overwrite: If False and the rollup file already exists, return the
                   existing path without regenerating.

    Returns:
        Path to the written (or existing) rollup file, or None if the month
        has no indexed entries.

    Raises:
        ValueError: If month is the current month or a future month.
    """
    from datetime import date
    today = date.today()
    current_month = today.strftime("%Y-%m")

    if month >= current_month:
        raise ValueError(
            f"Cannot generate rollup for {month}: only complete past months are allowed "
            f"(current month is {current_month})."
        )

    path = rollup_path(month)
    if path.exists() and not overwrite:
        return path

    # Determine month date boundaries
    year, mon = int(month[:4]), int(month[5:7])
    last_day = calendar.monthrange(year, mon)[1]
    month_start = f"{month}-01"
    month_end = f"{month}-{last_day:02d}"

    entries = await list_entries_range(month_start, month_end)

    indexed = [e for e in entries if e.get("summary")]
    if not indexed:
        logger.debug("No indexed entries for %s — skipping rollup.", month)
        return None

    # Coverage: fraction of calendar days in the month with at least one entry
    entry_days = {e["timestamp"][:10] for e in entries}
    coverage = round(len(entry_days) / last_day, 2)

    summaries_text = "\n".join(
        f"[{e['timestamp'][:10]}] {e['summary']}"
        for e in sorted(indexed, key=lambda x: x["timestamp"])
    )

    narrative = await _call_rollup_llm(month, summaries_text, len(indexed))
    if not narrative:
        logger.warning("Rollup LLM returned empty narrative for %s.", month)
        return None

    content = _build_rollup_markdown(month, narrative, len(indexed), coverage)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    logger.info(
        "Rollup written for %s: %d indexed entries, coverage=%.2f", month, len(indexed), coverage
    )
    return path


async def backfill_rollups(*, overwrite: bool = False) -> list[str]:
    """Generate rollups for all complete past months that lack one.

    A month is "complete" if its last calendar day is strictly before today.
    Months with zero indexed entries are skipped silently.

    Returns:
        Sorted list of YYYY-MM strings for which rollups were successfully written.
    """
    db_range = await get_date_range()
    if not db_range:
        return []

    months = _complete_past_months(db_range[0], db_range[1])
    generated: list[str] = []
    for month in months:
        if not overwrite and rollup_exists(month):
            continue
        try:
            path = await generate_rollup(month, overwrite=overwrite)
            if path:
                generated.append(month)
        except Exception:
            logger.exception("Failed to generate rollup for %s during backfill.", month)
    return generated
