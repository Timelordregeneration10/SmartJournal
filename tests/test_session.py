"""Tests for SessionManager context buffering logic."""
from __future__ import annotations

import pytest

from chronos.ingestion.session import SessionManager


@pytest.fixture
def manager() -> SessionManager:
    mgr = SessionManager()
    mgr._heartbeat_seconds = 9999  # disable auto-clear during tests
    return mgr


async def test_messages_are_buffered(manager: SessionManager) -> None:
    await manager.add_message("chat1", "Hello")
    await manager.add_message("chat1", "World")
    assert len(manager._buffers["chat1"].messages) == 2


async def test_get_context_returns_all_messages(manager: SessionManager) -> None:
    await manager.add_message("chat1", "Line one")
    await manager.add_message("chat1", "Line two")
    ctx = manager.get_context("chat1")
    assert ctx == ["Line one", "Line two"]


async def test_get_context_empty_for_unknown_chat(manager: SessionManager) -> None:
    assert manager.get_context("nonexistent") == []


async def test_clear_removes_buffer(manager: SessionManager) -> None:
    await manager.add_message("chat1", "Some text")
    manager.clear("chat1")
    assert "chat1" not in manager._buffers
    assert manager.get_context("chat1") == []


async def test_clear_nonexistent_is_safe(manager: SessionManager) -> None:
    manager.clear("ghost")  # should not raise


async def test_multiple_chats_are_independent(manager: SessionManager) -> None:
    await manager.add_message("chat1", "Message A")
    await manager.add_message("chat2", "Message B")
    assert manager.get_context("chat1") == ["Message A"]
    assert manager.get_context("chat2") == ["Message B"]


async def test_pending_chats(manager: SessionManager) -> None:
    await manager.add_message("chat1", "hi")
    await manager.add_message("chat2", "hey")
    assert set(manager.pending_chats()) == {"chat1", "chat2"}
