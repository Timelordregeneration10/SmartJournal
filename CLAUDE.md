# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

Project Chronos — a local-first journaling engine. Users send messages via Telegram (or a REST API) and the system automatically groups them into sessions, indexes them with GPT-4o-mini, and stores them across a 6-layer storage model.

## Monorepo Structure

```
SmartJournal/
├── backend/          # Python/FastAPI — Chronos engine
│   ├── chronos/      # Source code
│   ├── tests/
│   ├── data/         # Vault, DB, vectors, graph (gitignored)
│   └── pyproject.toml
└── frontend/         # Next.js 16 — Chronos UI
    ├── app/
    └── package.json
```

## Commands

All backend commands must be run from the `backend/` directory:

```bash
cd backend

# Install dependencies
uv sync

# Run all tests
.venv/bin/python -m pytest tests/

# Run a single test file
.venv/bin/python -m pytest tests/test_session.py -v

# Ingest a text file through the full pipeline (no Telegram needed)
uv run chronos ingest tests/fixtures/sample_session.txt

# Start both the API server and Telegram bot together
uv run chronos start

# Start them individually
uv run chronos api
uv run chronos bot

# Generate monthly rollup for previous month (or backfill all missing)
uv run chronos rollup
uv run chronos rollup --backfill

# Rebuild the Kuzu knowledge graph from all indexed entries
uv run chronos graph-rebuild
uv run chronos graph-rebuild --force
```

Frontend commands run from the `frontend/` directory:

```bash
cd frontend

pnpm dev           # dev server with Turbopack
pnpm build         # production build
pnpm check         # Biome lint + format check
pnpm check:fix     # auto-fix lint/format issues
pnpm typecheck     # TypeScript type check
```

## Architecture

**6-layer storage model:**
1. **Vault** — raw Markdown, source of truth; split by mode:
   - Journal: `data/vault/journal/YYYY-MM-DD.md`
   - Chat: `data/vault/chat/YYYY-MM-DD.md` (format: `**User:** / **Chronos:**` exchange blocks)
   - Rollups: `data/vault/rollups/YYYY-MM.md` — LLM-synthesized monthly narrative (400–800 words); YAML frontmatter + structured prose sections; auto-included in export/import
2. **SQLite** (`data/db/chronos.db`) — structured metadata: entries (`entry_type`: `journal`|`chat`), entities, entry_entities
3. **LanceDB** (`data/lance/`) — vector embeddings of entry summaries (OpenAI `text-embedding-3-small`)
4. **Entity Dossiers** (`data/entities/people/<slug>.json`) — per-person JSON files updated on every mention
5. **Deep Search Cache** (`data/cache/deep_searches.json`) — 24h TTL cache for `/deep-search` results, keyed by MD5 of query+date_range
6. **Kuzu Graph** (`data/kuzu/`) — knowledge graph of entities and relationships (triplets). Node types: Person, Event, Location, Concept, Entry, Trait. Edge types: MET_AT, MET_AT_LOC, WORKS_ON, HAPPENED_IN, DESCRIBED_AS, EVOLVED_FROM, plus bridge rels (MENTIONED_IN, PART_OF, LOCATED_IN, ABOUT) linking to Entry nodes

**Two ingestion paths (`chronos/ingestion/pipeline.py`):**
- **Journal** (`ingest_journal`): called by `POST /ingest` → vault write → SQLite insert → immediate AI indexing → entity candidate routing → LanceDB upsert → Kuzu graph upsert (triplets)
- **Chat** (`save_chat_exchange`): called by Telegram bot per message → vault write → SQLite insert (unindexed). Indexing deferred. When indexed by scheduler, also upserts triplets into Kuzu graph.

**Chat indexing scheduler** (`ingestion/scheduler.py`): runs `index_pending_chat()` every `CHAT_INDEX_INTERVAL_HOURS` (default 8). Also runs `run_rollup_scheduler()` (backfills missing monthly rollups on startup, then daily check on first 3 days of a new month).

**Telegram bot** (`ingestion/telegram_bot.py`):
- Buffers messages in `SessionManager` (`ingestion/session.py`) for conversation context (cleared after `SESSION_HEARTBEAT_MINUTES` of silence, default 20)
- `BOT_MODE=conversational` — bot replies via GPT using session context (`indexer/responder.py`)
- `BOT_MODE=treehole` — bot only listens, no replies
- Photos: described via GPT-4o vision (`indexer/vision.py`), with fallback to file metadata

**API endpoints** (`ingestion/api.py`):
- `POST /ingest` — journal path (immediate full index)
- `POST /ingest/photo` — multipart upload; vision-describes the image then runs journal pipeline
- `POST /deep-search` — multi-agent fan-out search: parallel quarterly workers → synthesized "story arc" narrative; results cached 24h at `data/cache/deep_searches.json`
- `GET /entries` — list entries (filter by `?date=YYYY-MM-DD`)
- `GET /entries/{id}` — entry detail + raw vault content
- `GET /vault/journal/{date}` — journal vault file for a date
- `GET /vault/chat/{date}` — chat vault file for a date
- `GET /vault/{date}` — alias for journal vault (backwards compat)
- `POST /entities/promote` — manually promote a candidate entity to a full dossier (bypasses threshold)
- `GET /entities/candidates` — list candidate table; filter by `?status=candidate|promoted`
- `POST /resolve-time` — resolve a fuzzy date hint ("last summer") to a specific date using journal anchors; returns `{suggested_date, reasoning, confidence, anchor_entries}`
- `POST /ingest` accepts optional `is_fuzzy: bool` (default false); tags the entry so Deep Search knows it may be chronologically approximate
- `GET /graph/social-map/{person_slug}` — all connections for a person in the knowledge graph
- `GET /graph/path?from_node=X&to_node=Y&max_hops=4` — find paths between two person nodes
- `GET /graph/influential?limit=10` — top person nodes ranked by degree centrality
- `GET /graph/community/{node_name}` — 2-hop neighborhood of a person node
- `POST /graph/reason` — graph-augmented reasoning: extracts entities from query, traverses graph, combines with vector search, synthesizes answer

**Shadow Index / Entity Candidates** (`db/schema.py` table `entity_candidates`): extracted entities are logged as candidates (mention_count, vault_paths JSON list, status). When `mention_count` hits `ENTITY_PROMOTION_THRESHOLD` (default 3), the **Dossier Agent** (`indexer/dossier.py`) sweeps all vault paths and synthesizes a full JSON profile. Already-promoted entities skip the candidate check and update their dossier directly. Users can also force-promote via `POST /entities/promote`.

**Temporal Reconciler** (`indexer/temporal.py`): `resolve_fuzzy_date(text, fuzzy_date)` — vector-searches existing entries for temporal anchors, calls GPT to suggest a specific ISO date. Used by `POST /resolve-time`.

**Monthly Rollup generation** (`indexer/rollup.py`): `generate_rollup(month)` — fetches indexed entries for YYYY-MM, calls GPT (max_completion_tokens=1500), writes structured narrative to `data/vault/rollups/YYYY-MM.md`. `backfill_rollups()` generates all missing complete past months. `full_search` uses rollup-first formatting: months with a rollup file emit a single `[YYYY-MM rollup]` block instead of per-entry lines.

**GraphRAG / Knowledge Graph** (`graph/store.py`, `graph/queries.py`): The indexer extracts `triplets` (subject-relation-object) from each journal session alongside the existing summary/entities. Triplets are upserted into a Kuzu embedded graph database during ingestion. `graph/queries.py` provides social map, pathfinding, centrality, community detection, and before/after comparison queries. Graph context is injected into deep_search and full_search synthesis prompts when an entity is identified. `graph/rebuild.py` provides a backfill command to rebuild the graph from all existing indexed entries. Kuzu's sync API is wrapped with `asyncio.run_in_executor` + `threading.Lock` for async safety.

**Shared indexer utilities** (`indexer/librarian.py`): `_find_entity_facts(query)` — scans entity dossiers for name matches; imported directly by other indexers (e.g. `deep_search.py`).

**Key config** (`chronos/config.py`): all settings come from `.env` via `pydantic-settings`. Copy `.env.example` to `.env` and fill in `OPENAI_API_KEY` and `TELEGRAM_BOT_TOKEN`.

**Testing gotcha:** `patch.object(settings, ...)` fails on Pydantic BaseSettings (no `__delattr__`). Instead use `patch("chronos.db.queries.settings", MagicMock(db_path=...))` to swap the whole object. Also: lazy imports inside function bodies (`from module import func`) must be patched at the source module (`chronos.indexer.dossier.sweep_and_promote`), not the caller. To make module-level names patchable, import them at the top of the module (not inside functions) — see `chronos/indexer/rollup.py` importing `get_date_range`/`list_entries_range` at module level for this reason.

**Running tests:** Always run from `backend/`. Use `backend/.venv/bin/python -m pytest tests/` directly rather than `uv run pytest` — the latter can silently fall back to the system/anaconda Python if `VIRTUAL_ENV` is set from a different project, causing `ModuleNotFoundError` even though packages are installed.

**Known flaky tests:** `test_rollup.py::test_complete_past_months_excludes_current_month` and `test_complete_past_months_empty_for_current_month_only` are date-dependent and fail when `date.today()` is past the month they were written for. Not a regression — ignore them.

**Kuzu gotchas:** (1) `Database(path)` requires a path that does NOT yet exist as a directory — pass `data_dir / "kuzu"` and let Kuzu create it. (2) Relationship MERGE requires `MATCH (a:NodeA), (b:NodeB) MERGE (a)-[:REL]->(b)` — bare `MERGE (a)-[:REL]->(b)` fails. (3) Each rel table has fixed FROM/TO node types — `(Person)-[:MET_AT]->(Event/Location)` must be two separate tables.

**Schema migrations:** To add a column to an existing table, add `ALTER TABLE ... ADD COLUMN ...` DDL and guard it with a `PRAGMA table_info(<table>)` check inside `init_db()` — see `MIGRATE_ENTRY_TYPE` and `MIGRATE_IS_FUZZY` in `db/schema.py` as the pattern to follow.
