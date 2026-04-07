"""Data export and import for device-to-device migration."""
from __future__ import annotations

import json
import logging
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import aiosqlite

from chronos.config import settings

logger = logging.getLogger(__name__)

EXPORT_VERSION = "1"


async def _entry_count() -> int:
    """Return number of rows in the entries table."""
    if not settings.db_path.exists():
        return 0
    async with aiosqlite.connect(settings.db_path) as db:
        async with db.execute("SELECT COUNT(*) FROM entries") as cur:
            row = await cur.fetchone()
    return row[0] if row else 0


async def _rollup_count() -> int:
    """Return number of .md files in the rollups directory."""
    if not settings.rollups_dir.exists():
        return 0
    return sum(1 for _ in settings.rollups_dir.glob("*.md"))


async def _entity_count() -> int:
    """Return number of rows in the entities table."""
    if not settings.db_path.exists():
        return 0
    async with aiosqlite.connect(settings.db_path) as db:
        async with db.execute("SELECT COUNT(*) FROM entities") as cur:
            row = await cur.fetchone()
    return row[0] if row else 0


async def export_data(output_path: Path) -> dict[str, Any]:
    """Bundle vault + SQLite + entity dossiers into a ZIP archive.

    Excludes LanceDB (regenerable) and cache (stale after migration).
    Returns summary: {entry_count, entity_count, output_path}.
    """
    entry_count = await _entry_count()
    entity_count = await _entity_count()
    rollup_count = await _rollup_count()

    manifest = {
        "version": EXPORT_VERSION,
        "export_at": datetime.now(timezone.utc).isoformat(),
        "entry_count": entry_count,
        "entity_count": entity_count,
        "rollup_count": rollup_count,
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        # 1. Manifest
        zf.writestr("manifest.json", json.dumps(manifest, indent=2))

        # 2. SQLite database
        if settings.db_path.exists():
            zf.write(settings.db_path, arcname="db/chronos.db")

        # 3. Vault files (all .md files)
        if settings.vault_dir.exists():
            for md_file in settings.vault_dir.rglob("*.md"):
                rel = md_file.relative_to(settings.data_dir)
                zf.write(md_file, arcname=str(rel))

        # 4. Entity dossiers (all .json files)
        if settings.entities_dir.exists():
            for json_file in settings.entities_dir.rglob("*.json"):
                rel = json_file.relative_to(settings.data_dir)
                zf.write(json_file, arcname=str(rel))

    logger.info(
        "Exported %d entries, %d entities, %d rollups to %s",
        entry_count, entity_count, rollup_count, output_path,
    )
    return {
        "entry_count": entry_count,
        "entity_count": entity_count,
        "rollup_count": rollup_count,
        "output_path": str(output_path),
    }


async def import_data(
    archive_path: Path,
    force: bool = False,
    reembed: bool = True,
) -> dict[str, Any]:
    """Restore journal data from a ZIP archive.

    Args:
        archive_path: Path to the .zip created by export_data().
        force: Overwrite existing data. If False and chronos.db already exists, raises FileExistsError.
        reembed: Rebuild LanceDB vector store from summaries after restoring. Requires OpenAI API key.

    Returns summary: {entry_count, embedded_count, reembedded}.
    """
    if not archive_path.exists():
        raise FileNotFoundError(f"Archive not found: {archive_path}")

    # Guard against overwriting existing data
    if settings.db_path.exists() and not force:
        raise FileExistsError(
            f"Data already exists at {settings.db_path}. "
            "Pass force=True to overwrite, or delete the existing data first."
        )

    with zipfile.ZipFile(archive_path, "r") as zf:
        # Read and validate manifest
        try:
            manifest = json.loads(zf.read("manifest.json"))
        except KeyError:
            raise ValueError("Archive is missing manifest.json — may not be a valid Chronos export.")

        archive_version = manifest.get("version", "unknown")
        if archive_version != EXPORT_VERSION:
            logger.warning(
                "Archive version %s differs from current %s — proceeding anyway.",
                archive_version, EXPORT_VERSION,
            )

        entry_count: int = manifest.get("entry_count", 0)
        rollup_count: int = manifest.get("rollup_count", 0)

        # Ensure destination directories exist
        settings.ensure_dirs()

        # Extract everything except manifest.json (handled separately)
        members = [m for m in zf.namelist() if m != "manifest.json"]
        for member in members:
            dest = settings.data_dir / member
            dest.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(member) as src, open(dest, "wb") as dst:
                dst.write(src.read())

    logger.info("Restored %d entries from %s", entry_count, archive_path)

    embedded_count = 0
    if reembed:
        embedded_count = await _rebuild_vector_store()
        logger.info("Re-embedded %d entries into vector store", embedded_count)

    return {
        "entry_count": entry_count,
        "rollup_count": rollup_count,
        "embedded_count": embedded_count,
        "reembedded": reembed,
    }


async def _rebuild_vector_store() -> int:
    """Re-embed all indexed entries into LanceDB from their stored summaries.

    Reuses list_entries_range + get_date_range from db.queries and upsert from vector.store.
    Returns count of entries successfully embedded.
    """
    from datetime import datetime as dt

    from chronos.db.queries import get_date_range, list_entries_range
    from chronos.vector.store import upsert

    db_range = await get_date_range()
    if not db_range:
        return 0

    entries = await list_entries_range(*db_range)
    count = 0
    for e in entries:
        if not e.get("summary"):
            continue
        try:
            ts = dt.fromisoformat(e["timestamp"])
            await upsert(e["id"], e["summary"], ts)
            count += 1
        except Exception:
            logger.warning("Failed to embed entry %s", e["id"], exc_info=True)

    return count
