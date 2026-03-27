from __future__ import annotations

import asyncio
import logging

from chronos.config import settings
from chronos.ingestion.pipeline import index_pending_chat

logger = logging.getLogger(__name__)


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
