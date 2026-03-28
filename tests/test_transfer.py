"""Tests for data export/import (device migration)."""
from __future__ import annotations

import json
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import aiosqlite
import pytest

from chronos.transfer import EXPORT_VERSION, export_data, import_data


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_settings(tmp_path: Path) -> MagicMock:
    """Return a mock settings object rooted at tmp_path."""
    s = MagicMock()
    s.data_dir = tmp_path / "data"
    s.db_path = s.data_dir / "db" / "chronos.db"
    s.vault_dir = s.data_dir / "vault"
    s.vault_journal_dir = s.data_dir / "vault" / "journal"
    s.vault_chat_dir = s.data_dir / "vault" / "chat"
    s.entities_dir = s.data_dir / "entities"

    def ensure_dirs():
        for d in (s.vault_journal_dir, s.vault_chat_dir, s.db_path.parent, s.entities_dir / "people"):
            d.mkdir(parents=True, exist_ok=True)

    s.ensure_dirs.side_effect = ensure_dirs
    return s


async def _seed_db(db_path: Path) -> None:
    """Create entries table and insert 2 rows."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(db_path) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS entries (
                id TEXT PRIMARY KEY, timestamp DATETIME NOT NULL,
                vault_path TEXT NOT NULL, entry_type TEXT NOT NULL DEFAULT 'journal',
                summary TEXT, sentiment REAL, indexed_at DATETIME, is_fuzzy INTEGER DEFAULT 0
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS entities (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL,
                dossier_path TEXT, created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL
            )
        """)
        await db.execute("INSERT INTO entries VALUES ('e1','2025-01-01T10:00:00','vault/journal/2025-01-01.md','journal','Good day.',0.5,'2025-01-01T11:00:00',0)")
        await db.execute("INSERT INTO entries VALUES ('e2','2025-02-01T10:00:00','vault/journal/2025-02-01.md','journal','Busy month.',0.2,'2025-02-01T11:00:00',0)")
        await db.execute("INSERT INTO entities VALUES ('en1','Alice','Person','entities/people/alice.json','2025-01-01T00:00:00','2025-01-01T00:00:00')")
        await db.commit()


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

async def test_export_creates_zip_with_expected_members(tmp_path: Path) -> None:
    """ZIP must contain manifest.json, db/chronos.db, vault files, and entity dossiers."""
    mock_s = _make_settings(tmp_path)
    await _seed_db(mock_s.db_path)

    # Create a vault file and entity dossier
    journal_file = mock_s.vault_journal_dir
    journal_file.mkdir(parents=True, exist_ok=True)
    (journal_file / "2025-01-01.md").write_text("# Day one")

    entity_dir = mock_s.entities_dir / "people"
    entity_dir.mkdir(parents=True, exist_ok=True)
    (entity_dir / "alice.json").write_text('{"name": "Alice"}')

    output_zip = tmp_path / "export.zip"

    with patch("chronos.transfer.settings", mock_s):
        result = await export_data(output_zip)

    assert output_zip.exists()
    members = zipfile.ZipFile(output_zip).namelist()
    assert "manifest.json" in members
    assert "db/chronos.db" in members
    assert any("2025-01-01.md" in m for m in members)
    assert any("alice.json" in m for m in members)
    assert result["output_path"] == str(output_zip)


async def test_export_manifest_has_correct_counts(tmp_path: Path) -> None:
    """Manifest entry_count and entity_count must match DB rows."""
    mock_s = _make_settings(tmp_path)
    await _seed_db(mock_s.db_path)
    output_zip = tmp_path / "export.zip"

    with patch("chronos.transfer.settings", mock_s):
        result = await export_data(output_zip)

    assert result["entry_count"] == 2
    assert result["entity_count"] == 1

    with zipfile.ZipFile(output_zip) as zf:
        manifest = json.loads(zf.read("manifest.json"))
    assert manifest["entry_count"] == 2
    assert manifest["entity_count"] == 1
    assert manifest["version"] == EXPORT_VERSION


async def test_import_restores_files(tmp_path: Path) -> None:
    """After export + wipe + import, DB and vault files should be present."""
    src_settings = _make_settings(tmp_path / "src")
    await _seed_db(src_settings.db_path)
    vault_file = src_settings.vault_journal_dir
    vault_file.mkdir(parents=True, exist_ok=True)
    (vault_file / "2025-01-01.md").write_text("# Day one")

    archive = tmp_path / "export.zip"
    with patch("chronos.transfer.settings", src_settings):
        await export_data(archive)

    # Import into a fresh target data_dir
    dst_settings = _make_settings(tmp_path / "dst")

    with patch("chronos.transfer.settings", dst_settings):
        result = await import_data(archive, force=False, reembed=False)

    assert dst_settings.db_path.exists()
    assert (dst_settings.vault_journal_dir / "2025-01-01.md").exists()
    assert result["entry_count"] == 2
    assert result["reembedded"] is False


async def test_import_raises_if_existing_data_no_force(tmp_path: Path) -> None:
    """import_data without --force must raise FileExistsError if DB already exists."""
    src_settings = _make_settings(tmp_path / "src")
    await _seed_db(src_settings.db_path)
    archive = tmp_path / "export.zip"
    with patch("chronos.transfer.settings", src_settings):
        await export_data(archive)

    # Pre-create DB in destination
    dst_settings = _make_settings(tmp_path / "dst")
    dst_settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    dst_settings.db_path.write_bytes(b"existing")

    with patch("chronos.transfer.settings", dst_settings):
        with pytest.raises(FileExistsError):
            await import_data(archive, force=False, reembed=False)


async def test_import_force_overwrites(tmp_path: Path) -> None:
    """import_data with force=True must succeed even if DB already exists."""
    src_settings = _make_settings(tmp_path / "src")
    await _seed_db(src_settings.db_path)
    archive = tmp_path / "export.zip"
    with patch("chronos.transfer.settings", src_settings):
        await export_data(archive)

    dst_settings = _make_settings(tmp_path / "dst")
    dst_settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    dst_settings.db_path.write_bytes(b"old data")

    with patch("chronos.transfer.settings", dst_settings):
        result = await import_data(archive, force=True, reembed=False)

    assert result["entry_count"] == 2
    # DB was overwritten by the real exported DB
    assert dst_settings.db_path.stat().st_size > 3  # larger than b"old data"
