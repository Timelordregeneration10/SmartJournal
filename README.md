# Chronos

> **License:** Free for personal, non-commercial use under the [PolyForm Noncommercial License 1.0.0](LICENSE).
> Commercial use is strictly prohibited without a separate written agreement — [contact me](#license) to inquire.

A local-first journaling engine. Send messages via Telegram or a REST API — Chronos automatically indexes them with GPT-4o-mini, tracks people and topics across time, and lets you search your journal with natural language.

## Features

- **Telegram bot** — journal by messaging your own bot; supports text and photos
- **REST API** — ingest entries and search programmatically
- **Automatic indexing** — AI extracts summaries, sentiment, and named entities from every entry
- **Entity dossiers** — per-person JSON files that accumulate facts across all mentions
- **Vector search** — semantic search over entry summaries via LanceDB
- **Deep search** — multi-agent pipeline that fans out across quarters of raw vault text and synthesizes a narrative answer

## Setup

**Prerequisites:** Python 3.12+, [uv](https://github.com/astral-sh/uv)

```bash
git clone <repo>
cd SmartJournal

# Install dependencies
uv sync

# Configure
cp .env.example .env
# Edit .env — set OPENAI_API_KEY and TELEGRAM_BOT_TOKEN
```

## Configuration

| Variable | Default | Description |
|---|---|---|
| `OPENAI_API_KEY` | — | Required. Your OpenAI API key |
| `TELEGRAM_BOT_TOKEN` | — | Required for bot. Get one from [@BotFather](https://t.me/BotFather) |
| `OPENAI_MODEL` | `gpt-4o-mini` | Model used for indexing and search |
| `OPENAI_EMBED_MODEL` | `text-embedding-3-small` | Model used for vector embeddings |
| `BOT_MODE` | `conversational` | `conversational` (bot replies) or `treehole` (bot only listens) |
| `DATA_DIR` | `./data` | Root directory for all stored data |
| `SESSION_HEARTBEAT_MINUTES` | `20` | Silence before a Telegram session is considered closed |
| `CHAT_INDEX_INTERVAL_HOURS` | `8` | How often deferred chat indexing runs |
| `API_HOST` | `0.0.0.0` | API bind host |
| `API_PORT` | `8000` | API bind port |

## Running

```bash
# Start API server + Telegram bot together
uv run chronos start

# Or individually
uv run chronos api
uv run chronos bot

# Ingest a text file directly (no Telegram needed)
uv run chronos ingest tests/fixtures/sample_session.txt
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
```

### Search

```bash
# Fast vector search (indexes summaries)
curl "http://localhost:8000/search?q=What+did+Sarah+say+about+the+roadmap"

# Deep search (reads raw vault, fans out across time)
curl -X POST http://localhost:8000/deep-search \
  -H "Content-Type: application/json" \
  -d '{"query": "How has my relationship with my boss evolved?"}'

# Optionally scope to a date range
curl -X POST http://localhost:8000/deep-search \
  -H "Content-Type: application/json" \
  -d '{"query": "What were my major stressors?", "date_from": "2025-01-01", "date_to": "2025-06-30"}'
```

### Browse

```bash
# List entries
curl "http://localhost:8000/entries"
curl "http://localhost:8000/entries?date=2026-03-27"

# Entry detail
curl "http://localhost:8000/entries/<entry_id>"

# Raw vault files
curl "http://localhost:8000/vault/journal/2026-03-27"
curl "http://localhost:8000/vault/chat/2026-03-27"
```

## Storage

All data lives under `DATA_DIR` (default `./data`):

```
data/
├── vault/
│   ├── journal/YYYY-MM-DD.md   # raw journal entries
│   └── chat/YYYY-MM-DD.md      # Telegram conversation logs
├── db/
│   └── chronos.db              # SQLite: entries, entities, links
├── lance/                       # LanceDB vector index
├── entities/
│   └── people/<slug>.json      # per-person fact dossiers
└── cache/
    └── deep_searches.json      # 24h deep search cache
```

## Development

```bash
# Run tests
uv run pytest

# Run a single test file
uv run pytest tests/test_api.py -v
```

## License

This project is licensed under the [PolyForm Noncommercial License 1.0.0](LICENSE).

You may freely use, modify, and self-host Chronos for personal or research purposes. **Commercial use — including use in any product, service, or organization that generates revenue — is strictly prohibited without a separate written agreement.**

For commercial licensing inquiries, contact: [your-email@example.com]

Contributions are accepted under the terms of the [Contributor License Agreement](CLA.md).

© 2026 Haoyu Xu. All rights reserved.
