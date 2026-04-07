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
    from chronos.ingestion.scheduler import (
        run_clarification_nudger,
        run_rollup_scheduler,
        run_scheduler,
    )
    from chronos.ingestion.telegram_bot import build_app, run_bot_async

    async def _run() -> None:
        bot_app = build_app()
        config = uvicorn.Config(
            "chronos.ingestion.api:app",
            host=settings.api_host,
            port=settings.api_port,
            log_level="info",
        )
        server = uvicorn.Server(config)
        await asyncio.gather(
            server.serve(),
            run_bot_async(bot_app),
            run_scheduler(),
            run_rollup_scheduler(),
            run_clarification_nudger(bot_app),
        )

    import logging
    logging.basicConfig(level=logging.INFO)
    asyncio.run(_run())


def _rollup(args: list[str]) -> None:
    from chronos.indexer.rollup import backfill_rollups, generate_rollup

    backfill = "--backfill" in args
    month_args = [a for a in args if not a.startswith("--")]

    if backfill:
        results = asyncio.run(backfill_rollups(overwrite=False))
        if results:
            print(f"Backfill: {len(results)} rollup(s) generated.")
            for m in results:
                print(f"  {m}")
        else:
            print("Backfill: no missing rollups found.")
        return

    if month_args:
        month = month_args[0]
    else:
        from datetime import date, timedelta
        first = date.today().replace(day=1)
        month = (first - timedelta(days=1)).strftime("%Y-%m")

    try:
        path = asyncio.run(generate_rollup(month))
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    if path:
        print(f"Rollup written: {path}")
    else:
        print(f"No indexed entries for {month} — rollup not generated.")


def _export(args: list[str]) -> None:
    from datetime import datetime

    from chronos.transfer import export_data

    if args:
        output = Path(args[0])
    else:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        output = Path(f"chronos_export_{stamp}.zip")

    result = asyncio.run(export_data(output))
    print(f"Exported {result['entry_count']} entries and {result['entity_count']} entities")
    print(f"Archive: {result['output_path']}")


def _import(args: list[str]) -> None:
    from chronos.transfer import import_data

    if not args or args[0].startswith("--"):
        print("Usage: chronos import <export.zip> [--force] [--no-reembed]", file=sys.stderr)
        sys.exit(1)

    archive = Path(args[0])
    force = "--force" in args
    reembed = "--no-reembed" not in args

    if not archive.exists():
        print(f"Error: archive not found: {archive}", file=sys.stderr)
        sys.exit(1)

    try:
        result = asyncio.run(import_data(archive, force=force, reembed=reembed))
    except FileExistsError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    print(f"Imported {result['entry_count']} entries")
    if result["reembedded"]:
        print(f"Re-embedded {result['embedded_count']} entries into vector store")
    else:
        print("Skipped vector store rebuild. Run `chronos import <zip> --force` without --no-reembed to rebuild later.")


def _graph_rebuild(args: list[str]) -> None:
    from chronos.graph.rebuild import rebuild_graph

    force = "--force" in args
    result = asyncio.run(rebuild_graph(force=force))
    print(f"Graph rebuild complete: {result['entries_processed']} entries, {result['triplets_inserted']} triplets")


COMMANDS = {
    "ingest": (_ingest, "ingest <file.txt>  — run full pipeline on a text file (or stdin)"),
    "api": (_api, "api                — start the FastAPI HTTP server"),
    "bot": (_bot, "bot                — start the Telegram bot"),
    "start": (_start, "start              — start both the API server and Telegram bot"),
    "export": (_export, "export [out.zip]   — export all journal data to a ZIP archive"),
    "import": (_import, "import <export.zip> [--force] [--no-reembed]  — restore from ZIP"),
    "rollup": (_rollup, "rollup [YYYY-MM] [--backfill]  — generate monthly narrative rollup(s)"),
    "graph-rebuild": (_graph_rebuild, "graph-rebuild [--force]  — rebuild knowledge graph from all entries"),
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
