"""Rebuild the Kuzu knowledge graph from all indexed entries."""
from __future__ import annotations

import logging
import shutil
from datetime import datetime

from chronos.config import settings

logger = logging.getLogger(__name__)


async def rebuild_graph(force: bool = False) -> dict:
    """Re-run triplet extraction on all indexed entries and populate the graph.

    If force=True, wipe the graph directory first.
    Returns {entries_processed, triplets_inserted}.
    """
    from chronos.db.queries import get_date_range, list_entries_range
    from chronos.db.schema import init_db
    from chronos.graph.store import Triplet, close, upsert_triplets
    from chronos.indexer.agent import index_session

    await init_db()

    if force and settings.kuzu_dir.exists():
        logger.info("Wiping existing graph at %s", settings.kuzu_dir)
        close()
        shutil.rmtree(settings.kuzu_dir)
        settings.kuzu_dir.mkdir(parents=True, exist_ok=True)

    date_range = await get_date_range()
    if not date_range:
        logger.info("No entries found — nothing to rebuild.")
        return {"entries_processed": 0, "triplets_inserted": 0}

    entries = await list_entries_range(date_range[0], date_range[1])
    total_triplets = 0
    processed = 0

    for entry in entries:
        if not entry.get("summary"):
            continue

        vault_path = settings.data_dir / entry["vault_path"]
        if not vault_path.exists():
            continue

        raw_text = vault_path.read_text(encoding="utf-8")
        ts = datetime.fromisoformat(entry["timestamp"])

        try:
            result = await index_session(raw_text, ts)
        except Exception:
            logger.warning("Index failed for entry %s, skipping", entry["id"])
            continue

        if result.triplets:
            from chronos.ingestion.pipeline import _map_category_to_node_type

            graph_triplets = [
                Triplet(
                    subject=t.subject,
                    subject_type=_map_category_to_node_type(t.subject_type),
                    relation=t.relation,
                    object=t.object,
                    object_type=_map_category_to_node_type(t.object_type),
                    date=t.date,
                )
                for t in result.triplets
            ]
            await upsert_triplets(
                graph_triplets,
                entry["id"],
                entry["timestamp"][:10],
                entry["vault_path"],
            )
            total_triplets += len(result.triplets)

        processed += 1
        if processed % 10 == 0:
            logger.info("Processed %d / %d entries (%d triplets so far)", processed, len(entries), total_triplets)

    logger.info("Graph rebuild complete: %d entries, %d triplets", processed, total_triplets)
    return {"entries_processed": processed, "triplets_inserted": total_triplets}
