"""CLI entry point for Chronos."""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path


def _ingest(args: list[str]) -> None:
    from chronos.ingestion.pipeline import ingest_journal

    if args:
        path = Path(args[0])
        if not path.exists():
            print(f"Error: file not found: {path}", file=sys.stderr)
            sys.exit(1)
        raw_text = path.read_text(encoding="utf-8")
    else:
        print("Reading from stdin (Ctrl-D to finish)...")
        raw_text = sys.stdin.read()

    entry_id = asyncio.run(ingest_journal(raw_text))
    print(f"Ingested entry: {entry_id}")


def _api(args: list[str]) -> None:
    import uvicorn
    from chronos.config import settings

    uvicorn.run(
        "chronos.ingestion.api:app",
        host=settings.api_host,
        port=settings.api_port,
        reload=False,
    )


def _bot(_args: list[str]) -> None:
    from chronos.ingestion.telegram_bot import run_bot
    run_bot()


def _start(_args: list[str]) -> None:
    import uvicorn
    from chronos.config import settings
    from chronos.ingestion.scheduler import run_scheduler
    from chronos.ingestion.telegram_bot import run_bot_async

    async def _run() -> None:
        config = uvicorn.Config(
            "chronos.ingestion.api:app",
            host=settings.api_host,
            port=settings.api_port,
            log_level="info",
        )
        server = uvicorn.Server(config)
        await asyncio.gather(server.serve(), run_bot_async(), run_scheduler())

    import logging
    logging.basicConfig(level=logging.INFO)
    asyncio.run(_run())


COMMANDS = {
    "ingest": (_ingest, "ingest <file.txt>  — run full pipeline on a text file (or stdin)"),
    "api": (_api, "api                — start the FastAPI HTTP server"),
    "bot": (_bot, "bot                — start the Telegram bot"),
    "start": (_start, "start              — start both the API server and Telegram bot"),
}


def main() -> None:
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        print("Usage: chronos <command> [args]\n\nCommands:")
        for _, desc in COMMANDS.values():
            print(f"  {desc}")
        sys.exit(0)

    cmd = args[0]
    if cmd not in COMMANDS:
        print(f"Unknown command: {cmd}", file=sys.stderr)
        sys.exit(1)

    COMMANDS[cmd][0](args[1:])


if __name__ == "__main__":
    main()
