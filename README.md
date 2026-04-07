# Chronos

> **License:** Free for personal, non-commercial use under the [PolyForm Noncommercial License 1.0.0](LICENSE).
> Commercial use is strictly prohibited without a separate written agreement — [contact me](#license) to inquire.

A local-first journaling engine. Send messages via Telegram or a REST API — Chronos automatically indexes them with GPT-4o-mini, tracks people and topics across time, and lets you search your journal with natural language.

## Features

- **Telegram bot** — journal by messaging your own bot; supports text and photos
- **REST API + Web UI** — ingest entries and search via API or the included Next.js frontend
- **Automatic indexing** — AI extracts summaries, sentiment, entities, and knowledge graph triplets from every entry
- **Entity dossiers** — per-person JSON profiles that accumulate facts across all mentions
- **Knowledge graph** — Kuzu-powered graph of people, events, locations, and concepts with social map, path finding, and centrality queries
- **Vector search** — semantic search over entry summaries via LanceDB
- **Deep search** — multi-agent pipeline that fans out across quarters of raw vault text and synthesizes a narrative answer
- **Full search** — life-chapter narrative report built from entry summaries and monthly rollups
- **Graph reason** — entity-aware query combining graph traversal with journal search
- **Monthly rollups** — LLM-generated narrative summaries of each past month, auto-backfilled on startup
- **Export / Import** — ZIP archive backup and restore with optional vector re-embedding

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

## Setup

**Prerequisites:** Python 3.11+, [uv](https://github.com/astral-sh/uv), Node.js 22+, pnpm 10+

### Backend

```bash
cd backend

# Install dependencies
uv sync

# Configure — create backend/.env and fill in your keys
cp .env.example .env
```

The `.env` file lives in `backend/` (next to `pyproject.toml`). Minimum contents:
```
OPENAI_API_KEY=sk-...
TELEGRAM_BOT_TOKEN=...   # only needed if using the bot
```

### Frontend

```bash
cd frontend
pnpm install
```

## Running

```bash
# Backend — API server only (no bot)
cd backend && uv run chronos api

# Backend — API + Telegram bot together
cd backend && uv run chronos start

# Frontend — dev server at http://localhost:3000
cd frontend && pnpm dev
```

The frontend proxies all `/api/*` requests to the backend at `localhost:8000`, so start both for the full experience.

## Configuration

All backend settings come from `.env` (or environment variables):

| Variable | Default | Description |
|---|---|---|
| `OPENAI_API_KEY` | — | **Required.** Your OpenAI API key |
| `TELEGRAM_BOT_TOKEN` | — | Required for Telegram bot |
| `OPENAI_MODEL` | `gpt-5.4-mini` | Model used for indexing, search, and reasoning |
| `OPENAI_EMBED_MODEL` | `text-embedding-3-small` | Model used for vector embeddings |
| `BOT_MODE` | `conversational` | `conversational` (bot replies) or `treehole` (bot only listens) |
| `DATA_DIR` | `./data` | Root directory for all stored data |
| `SESSION_HEARTBEAT_MINUTES` | `20` | Silence before a Telegram session is considered closed |
| `CHAT_INDEX_INTERVAL_HOURS` | `8` | How often deferred chat indexing runs |
| `ENTITY_PROMOTION_THRESHOLD` | `3` | Mentions before an entity gets a full dossier |
| `API_HOST` | `0.0.0.0` | API bind host |
| `API_PORT` | `8000` | API bind port |

## CLI Commands

All commands run from the `backend/` directory:

```bash
# Ingest a text file through the full pipeline (no Telegram needed)
uv run chronos ingest tests/fixtures/sample_session.txt

# Start API server only
uv run chronos api

# Start Telegram bot only
uv run chronos bot

# Start API + bot + scheduler together
uv run chronos start

# Generate monthly narrative rollup (defaults to previous month)
uv run chronos rollup
uv run chronos rollup 2025-11        # specific month
uv run chronos rollup --backfill     # generate all missing past months

# Rebuild knowledge graph from all indexed entries
uv run chronos graph-rebuild
uv run chronos graph-rebuild --force  # re-process already-graphed entries

# Export all data to a ZIP archive
uv run chronos export
uv run chronos export backup.zip

# Restore from a ZIP archive
uv run chronos import backup.zip
uv run chronos import backup.zip --force       # overwrite existing entries
uv run chronos import backup.zip --no-reembed  # skip rebuilding vector store
```

## API

### Ingest

```bash
# Journal entry (indexed immediately)
curl -X POST http://localhost:8000/ingest \
  -H "Content-Type: application/json" \
  -d '{"text": "Had a productive 1:1 with Sarah about the roadmap."}'

# Photo
curl -X POST http://localhost:8000/ingest/photo \
  -F "file=@photo.jpg" \
  -F "caption=Trip to the coast"

# Fuzzy-dated entry (tells Deep Search the timestamp may be approximate)
curl -X POST http://localhost:8000/ingest \
  -H "Content-Type: application/json" \
  -d '{"text": "Last summer I went to Tokyo.", "is_fuzzy": true}'
```

### Search

```bash
# Fast vector search + instant answer
curl "http://localhost:8000/search?q=What+did+Sarah+say+about+the+roadmap"

# Deep search — multi-agent story arc across quarters
curl -X POST http://localhost:8000/deep-search \
  -H "Content-Type: application/json" \
  -d '{"query": "How has my relationship with my boss evolved?"}'

# Full search — life-chapter narrative from summaries + rollups
curl -X POST http://localhost:8000/search/full \
  -H "Content-Type: application/json" \
  -d '{"query": "What were my major themes in 2025?"}'

# Graph reason — entity-aware query combining graph + journal
curl -X POST http://localhost:8000/graph/reason \
  -H "Content-Type: application/json" \
  -d '{"query": "Who has Sarah worked with?"}'

# All search endpoints accept optional date range
curl -X POST http://localhost:8000/deep-search \
  -H "Content-Type: application/json" \
  -d '{"query": "What were my major stressors?", "date_from": "2025-01-01", "date_to": "2025-06-30"}'
```

### Entries & Vault

```bash
# List entries
curl "http://localhost:8000/entries"
curl "http://localhost:8000/entries?date=2026-03-27"
curl "http://localhost:8000/entries?limit=20&offset=40"

# Entry detail + raw vault content
curl "http://localhost:8000/entries/<entry_id>"

# Raw vault files
curl "http://localhost:8000/vault/journal/2026-03-27"
curl "http://localhost:8000/vault/chat/2026-03-27"
```

### Entities

```bash
# List candidate entities (extracted but not yet promoted)
curl "http://localhost:8000/entities/candidates?status=candidate"

# List promoted entities (full dossiers created)
curl "http://localhost:8000/entities/candidates?status=promoted"

# Manually promote an entity (bypasses the mention threshold)
curl -X POST http://localhost:8000/entities/promote \
  -H "Content-Type: application/json" \
  -d '{"name": "Sarah", "category": "Person"}'
```

### Knowledge Graph

```bash
# Social map — all connections for a person
curl "http://localhost:8000/graph/social-map/sarah"

# Top people by connection count
curl "http://localhost:8000/graph/influential?limit=10"

# Path between two people
curl "http://localhost:8000/graph/path?from_node=alice&to_node=bob&max_hops=4"

# 2-hop neighborhood of a person
curl "http://localhost:8000/graph/community/sarah"
```

### Utilities

```bash
# Resolve a fuzzy date hint using existing journal entries as anchors
curl -X POST http://localhost:8000/resolve-time \
  -H "Content-Type: application/json" \
  -d '{"text": "the conference I went to last spring", "fuzzy_date": "spring 2025"}'
```

## Storage

All data lives under `DATA_DIR` (default `backend/data`):

```
data/
├── vault/
│   ├── journal/YYYY-MM-DD.md    # raw journal entries
│   ├── chat/YYYY-MM-DD.md       # Telegram conversation logs
│   └── rollups/YYYY-MM.md       # monthly narrative summaries
├── db/
│   └── chronos.db               # SQLite: entries, entities, candidates
├── lance/                        # LanceDB vector index
├── kuzu/                         # Kuzu knowledge graph
├── entities/
│   └── people/<slug>.json       # per-person fact dossiers
└── cache/
    └── deep_searches.json        # 24h deep search cache
```

## Development

```bash
cd backend

# Run all tests
.venv/bin/python -m pytest tests/

# Run a single test file
.venv/bin/python -m pytest tests/test_api.py -v
```

```bash
cd frontend

# Lint + format check
pnpm check

# Auto-fix lint/format
pnpm check:fix

# Type check
pnpm typecheck
```

## License

This project is licensed under the [PolyForm Noncommercial License 1.0.0](LICENSE).

You may freely use, modify, and self-host Chronos for personal or research purposes. **Commercial use — including use in any product, service, or organization that generates revenue — is strictly prohibited without a separate written agreement.**

For commercial licensing inquiries, contact: haoyu.xu910@gmail.com

Contributions are accepted under the terms of the [Contributor License Agreement](CLA.md).

© 2026 Haoyu Xu. All rights reserved.
