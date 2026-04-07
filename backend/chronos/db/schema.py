import aiosqlite
from chronos.config import settings

CREATE_ENTRIES = """
CREATE TABLE IF NOT EXISTS entries (
    id          TEXT PRIMARY KEY,
    timestamp   DATETIME NOT NULL,
    vault_path  TEXT NOT NULL,
    entry_type  TEXT NOT NULL DEFAULT 'journal',
    summary     TEXT,
    sentiment   REAL,
    indexed_at  DATETIME,
    is_fuzzy    INTEGER NOT NULL DEFAULT 0
);
"""

# Migration: add entry_type to existing databases that lack it
MIGRATE_ENTRY_TYPE = """
ALTER TABLE entries ADD COLUMN entry_type TEXT NOT NULL DEFAULT 'journal';
"""

# Migration: add is_fuzzy to existing databases that lack it
MIGRATE_IS_FUZZY = """
ALTER TABLE entries ADD COLUMN is_fuzzy INTEGER NOT NULL DEFAULT 0;
"""

# Migration: add source_entry_ids to entity_candidates for idempotent re-indexing
MIGRATE_ENTITY_CANDIDATES_SOURCE_ENTRY_IDS = """
ALTER TABLE entity_candidates ADD COLUMN source_entry_ids TEXT NOT NULL DEFAULT '[]';
"""

CREATE_ENTITIES = """
CREATE TABLE IF NOT EXISTS entities (
    id           TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    category     TEXT NOT NULL,
    dossier_path TEXT,
    created_at   DATETIME NOT NULL,
    updated_at   DATETIME NOT NULL
);
"""

CREATE_ENTRY_ENTITIES = """
CREATE TABLE IF NOT EXISTS entry_entities (
    entry_id        TEXT NOT NULL,
    entity_id       TEXT NOT NULL,
    mention_context TEXT,
    PRIMARY KEY (entry_id, entity_id),
    FOREIGN KEY (entry_id)  REFERENCES entries(id),
    FOREIGN KEY (entity_id) REFERENCES entities(id)
);
"""

CREATE_ENTITY_CANDIDATES = """
CREATE TABLE IF NOT EXISTS entity_candidates (
    name             TEXT     NOT NULL,
    category         TEXT     NOT NULL DEFAULT 'Person',
    mention_count    INTEGER  NOT NULL DEFAULT 1,
    vault_paths      TEXT     NOT NULL DEFAULT '[]',
    source_entry_ids TEXT     NOT NULL DEFAULT '[]',
    status           TEXT     NOT NULL DEFAULT 'candidate',
    hidden           INTEGER  NOT NULL DEFAULT 0,
    first_seen       DATETIME NOT NULL,
    last_seen        DATETIME NOT NULL,
    PRIMARY KEY (name, category)
);
"""

# Migration: add hidden flag to existing databases
MIGRATE_ENTITY_CANDIDATES_HIDDEN = """
ALTER TABLE entity_candidates ADD COLUMN hidden INTEGER NOT NULL DEFAULT 0;
"""

CREATE_PENDING_CLARIFICATIONS = """
CREATE TABLE IF NOT EXISTS pending_clarifications (
    id              TEXT PRIMARY KEY,
    source_entry_id TEXT NOT NULL,
    entity_string   TEXT NOT NULL,
    options         TEXT NOT NULL DEFAULT '[]',
    status          TEXT NOT NULL DEFAULT 'pending',
    created_at      DATETIME NOT NULL,
    resolved_at     DATETIME,
    resolved_to     TEXT,
    last_nudged_at  DATETIME,
    FOREIGN KEY (source_entry_id) REFERENCES entries(id)
);
"""

CREATE_BOT_SESSIONS = """
CREATE TABLE IF NOT EXISTS bot_sessions (
    chat_id   INTEGER PRIMARY KEY,
    last_seen DATETIME NOT NULL
);
"""

CREATE_APP_SETTINGS = """
CREATE TABLE IF NOT EXISTS app_settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

# Permanent alias map written when two entities are merged.
# Any future mention of alias_name/alias_category is silently redirected to
# canonical_name/canonical_category during ingestion.
CREATE_ENTITY_ALIASES = """
CREATE TABLE IF NOT EXISTS entity_aliases (
    alias_name       TEXT NOT NULL,
    alias_category   TEXT NOT NULL,
    canonical_name   TEXT NOT NULL,
    canonical_category TEXT NOT NULL,
    created_at       DATETIME NOT NULL,
    PRIMARY KEY (alias_name, alias_category)
);
"""


async def init_db() -> None:
    settings.ensure_dirs()
    async with aiosqlite.connect(settings.db_path) as db:
        await db.execute("PRAGMA journal_mode=WAL;")
        await db.execute(CREATE_ENTRIES)
        await db.execute(CREATE_ENTITIES)
        await db.execute(CREATE_ENTRY_ENTITIES)
        await db.execute(CREATE_ENTITY_CANDIDATES)
        await db.execute(CREATE_PENDING_CLARIFICATIONS)
        await db.execute(CREATE_BOT_SESSIONS)
        await db.execute(CREATE_APP_SETTINGS)
        await db.execute(CREATE_ENTITY_ALIASES)

        # Add columns to existing databases (safe to run multiple times)
        existing_entry_cols = {
            row[1]
            async for row in await db.execute("PRAGMA table_info(entries)")
        }
        if "entry_type" not in existing_entry_cols:
            await db.execute(MIGRATE_ENTRY_TYPE)
        if "is_fuzzy" not in existing_entry_cols:
            await db.execute(MIGRATE_IS_FUZZY)

        existing_candidate_cols = {
            row[1]
            async for row in await db.execute("PRAGMA table_info(entity_candidates)")
        }
        if "source_entry_ids" not in existing_candidate_cols:
            await db.execute(MIGRATE_ENTITY_CANDIDATES_SOURCE_ENTRY_IDS)
        if "hidden" not in existing_candidate_cols:
            await db.execute(MIGRATE_ENTITY_CANDIDATES_HIDDEN)

        await db.commit()
