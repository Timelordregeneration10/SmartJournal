from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from chronos.config import settings


def _fmt_time(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%H:%M UTC")


def _day_str(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d")


def _append(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = path.read_text(encoding="utf-8") if path.exists() else ""
    path.write_text(existing + content, encoding="utf-8")


def append_journal(raw_text: str, timestamp: datetime) -> str:
    """Append a journal entry to the daily journal vault file.

    Returns vault_path relative to DATA_DIR.
    """
    path = settings.vault_journal_dir / f"{_day_str(timestamp)}.md"
    _append(path, f"\n\n---\n### {_fmt_time(timestamp)}\n\n{raw_text}\n")
    return str(path.relative_to(settings.data_dir))


def append_chat_exchange(user_text: str, bot_reply: str, timestamp: datetime) -> str:
    """Append a user+bot exchange to the daily chat vault file.

    Returns vault_path relative to DATA_DIR.
    """
    path = settings.vault_chat_dir / f"{_day_str(timestamp)}.md"
    block = (
        f"\n\n---\n### {_fmt_time(timestamp)}\n\n"
        f"**User:** {user_text}\n"
        f"**Chronos:** {bot_reply}\n"
    )
    _append(path, block)
    return str(path.relative_to(settings.data_dir))


def read_chat_range(start: date, end: date) -> str:
    """Concatenate all chat vault files between start and end dates (inclusive)."""
    parts: list[str] = []
    current = start
    while current <= end:
        path = settings.vault_chat_dir / f"{current.isoformat()}.md"
        if path.exists():
            parts.append(path.read_text(encoding="utf-8"))
        current += timedelta(days=1)
    return "\n".join(parts)


def read_entry_raw(vault_path: str) -> str | None:
    """Read raw content from a vault file given its path relative to DATA_DIR."""
    full = settings.data_dir / vault_path
    return full.read_text(encoding="utf-8") if full.exists() else None


def read_day(date_str: str) -> str | None:
    """Read the full daily journal Markdown file for a given YYYY-MM-DD date string."""
    path = settings.vault_journal_dir / f"{date_str}.md"
    return path.read_text(encoding="utf-8") if path.exists() else None


def remove_entry_from_vault(vault_path: str, timestamp: datetime) -> None:
    """Remove an entry block from its daily vault file.

    Each entry is written as:  \\n\\n---\\n### HH:MM UTC\\n\\n{content}\\n
    We match on the exact timestamp header and remove the block up to (but not
    including) the next entry separator or the end of the file.
    """
    full = settings.data_dir / vault_path
    if not full.exists():
        return
    time_str = timestamp.astimezone(timezone.utc).strftime("%H:%M UTC")
    content = full.read_text(encoding="utf-8")
    # Match from the \n\n--- separator through the content up to the next separator or EOF.
    pattern = r"\n\n---\n### " + re.escape(time_str) + r"\n\n.*?(?=\n\n---\n###|\Z)"
    new_content = re.sub(pattern, "", content, count=1, flags=re.DOTALL)
    if new_content.strip():
        full.write_text(new_content, encoding="utf-8")
    else:
        full.unlink(missing_ok=True)


def update_entry_in_vault(vault_path: str, timestamp: datetime, new_content: str) -> None:
    """Replace the content of an entry block in its daily vault file, preserving the header."""
    full = settings.data_dir / vault_path
    if not full.exists():
        return
    time_str = timestamp.astimezone(timezone.utc).strftime("%H:%M UTC")
    content = full.read_text(encoding="utf-8")
    # Capture the header in group 1, replace everything after it up to next entry or EOF.
    pattern = r"(\n\n---\n### " + re.escape(time_str) + r"\n\n).*?(?=\n\n---\n###|\Z)"
    replacement = r"\g<1>" + new_content.strip() + "\n"
    updated = re.sub(pattern, replacement, content, count=1, flags=re.DOTALL)
    full.write_text(updated, encoding="utf-8")


def read_chat_day(date_str: str) -> str | None:
    """Read the full daily chat Markdown file for a given YYYY-MM-DD date string."""
    path = settings.vault_chat_dir / f"{date_str}.md"
    return path.read_text(encoding="utf-8") if path.exists() else None
