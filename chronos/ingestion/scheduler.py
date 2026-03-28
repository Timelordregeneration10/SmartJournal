from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from chronos.config import settings
from chronos.ingestion.pipeline import index_pending_chat

logger = logging.getLogger(__name__)


async def run_rollup_scheduler() -> None:
    """Backfill all missing monthly rollups on startup, then daily: generate
    a rollup for the previous month if it's within the first 3 days of a new month.
    """
    from chronos.indexer.rollup import backfill_rollups, generate_rollup, rollup_exists

    # Backfill on startup
    try:
        generated = await backfill_rollups()
        if generated:
            logger.info("Rollup backfill: %d rollup(s) generated: %s", len(generated), generated)
        else:
            logger.info("Rollup backfill: no missing rollups found.")
    except Exception:
        logger.exception("Rollup backfill failed on startup.")

    while True:
        await asyncio.sleep(86400)  # 24 hours
        now = datetime.now(timezone.utc)
        if now.day <= 3:
            prev_month = (now.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
            if not rollup_exists(prev_month):
                logger.info("Scheduler: generating rollup for %s", prev_month)
                try:
                    path = await generate_rollup(prev_month)
                    if path:
                        logger.info("Rollup written: %s", path)
                except Exception:
                    logger.exception("Scheduled rollup generation failed for %s.", prev_month)


async def run_scheduler() -> None:
    """Periodically index pending chat entries.

    Sleeps for CHAT_INDEX_INTERVAL_HOURS between runs so the first run
    happens after the initial interval (not immediately on startup).
    """
    interval = settings.chat_index_interval_hours * 3600
    logger.info(
        "Chat scheduler started — will index pending entries every %d hour(s).",
        settings.chat_index_interval_hours,
    )
    while True:
        await asyncio.sleep(interval)
        logger.info("Running scheduled chat indexing...")
        try:
            count = await index_pending_chat()
            logger.info("Scheduled chat indexing complete: %d entries indexed.", count)
        except Exception:
            logger.exception("Scheduled chat indexing failed.")
