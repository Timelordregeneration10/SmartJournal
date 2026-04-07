from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone

from chronos.config import settings

logger = logging.getLogger(__name__)


@dataclass
class _Buffer:
    messages: list[str] = field(default_factory=list)
    timer: asyncio.TimerHandle | None = None
    first_ts: datetime | None = None


class SessionManager:
    """Buffers incoming chat messages per chat_id for conversation context.

    The buffer is used to give the bot full session context when generating
    replies. Vault writes and indexing are handled separately — this class
    no longer triggers the pipeline directly.
    """

    def __init__(self) -> None:
        self._buffers: dict[str | int, _Buffer] = {}
        self._heartbeat_seconds = settings.session_heartbeat_minutes * 60

    def _get_or_create(self, chat_id: str | int) -> _Buffer:
        if chat_id not in self._buffers:
            self._buffers[chat_id] = _Buffer()
        return self._buffers[chat_id]

    async def add_message(self, chat_id: str | int, text: str) -> None:
        """Add a message to the session buffer and reset the inactivity timer."""
        buf = self._get_or_create(chat_id)

        if buf.first_ts is None:
            buf.first_ts = datetime.now(timezone.utc)

        buf.messages.append(text)

        if buf.timer is not None:
            buf.timer.cancel()

        loop = asyncio.get_running_loop()
        buf.timer = loop.call_later(
            self._heartbeat_seconds,
            lambda: self.clear(chat_id),
        )
        logger.debug("Buffered message for chat %s (%d total)", chat_id, len(buf.messages))

    def get_context(self, chat_id: str | int) -> list[str]:
        """Return the current message buffer for a chat (for response generation)."""
        buf = self._buffers.get(chat_id)
        return list(buf.messages) if buf else []

    def clear(self, chat_id: str | int) -> None:
        """Clear the buffer for a chat (called on inactivity timeout)."""
        buf = self._buffers.pop(chat_id, None)
        if buf and buf.timer:
            buf.timer.cancel()
        logger.debug("Cleared session buffer for chat %s", chat_id)

    def pending_chats(self) -> list[str | int]:
        return list(self._buffers.keys())


# Module-level singleton used by the Telegram bot
session_manager = SessionManager()
