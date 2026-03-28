"""Tests for chronos/indexer/rollup.py — monthly rollup generation."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from chronos.indexer.full_search import _format_summaries_with_rollups
from chronos.indexer.rollup import (
    _build_rollup_markdown,
    _complete_past_months,
    backfill_rollups,
    generate_rollup,
    list_rollup_months,
    load_rollup,
    rollup_exists,
    rollup_path,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _entry(date: str, summary: str | None = "Had a productive day.") -> dict:
    return {
        "id": f"e-{date}",
        "timestamp": f"{date}T10:00:00",
        "vault_path": f"vault/journal/{date}.md",
        "summary": summary,
    }


def _write_rollup(rollups_dir: Path, month: str, body: str = "Some narrative.") -> Path:
    rollups_dir.mkdir(parents=True, exist_ok=True)
    path = rollups_dir / f"{month}.md"
    path.write_text(
        f"---\nmonth: {month}\ngenerated_at: 2025-02-01T00:00:00Z\n"
        f"entry_count: 5\ncoverage: 0.5\n---\n\n{body}\n",
        encoding="utf-8",
    )
    return path


# ---------------------------------------------------------------------------
# Pure unit tests
# ---------------------------------------------------------------------------

def test_complete_past_months_excludes_current_month() -> None:
    # System date is 2026-03-28, so 2026-03 is current and should be excluded
    months = _complete_past_months("2026-01-01", "2026-03-28")
    assert "2026-01" in months
    assert "2026-02" in months
    assert "2026-03" not in months


def test_complete_past_months_returns_sorted_list() -> None:
    months = _complete_past_months("2025-11-01", "2026-01-31")
    assert "2025-11" in months
    assert "2025-12" in months
    assert "2026-01" in months
    assert months == sorted(months)


def test_complete_past_months_single_month() -> None:
    months = _complete_past_months("2025-01-01", "2025-01-31")
    assert months == ["2025-01"]


def test_complete_past_months_empty_for_current_month_only() -> None:
    # Range entirely within the current month
    months = _complete_past_months("2026-03-01", "2026-03-28")
    assert months == []


def test_build_rollup_markdown_has_frontmatter() -> None:
    content = _build_rollup_markdown("2025-01", "In January 2025, things happened.", 18, 0.58)
    assert "---" in content
    assert "month: 2025-01" in content
    assert "entry_count: 18" in content
    assert "coverage: 0.58" in content
    assert "In January 2025, things happened." in content


def test_build_rollup_markdown_body_after_frontmatter() -> None:
    content = _build_rollup_markdown("2025-02", "February narrative.", 5, 0.3)
    parts = content.split("---", 2)
    assert len(parts) == 3
    assert "February narrative." in parts[2]


def test_rollup_path_returns_expected_location(tmp_path: Path) -> None:
    with patch("chronos.indexer.rollup.settings") as mock_s:
        mock_s.rollups_dir = tmp_path / "rollups"
        path = rollup_path("2025-01")
    assert path == tmp_path / "rollups" / "2025-01.md"


def test_rollup_exists_true(tmp_path: Path) -> None:
    rollups_dir = tmp_path / "rollups"
    _write_rollup(rollups_dir, "2025-01")
    with patch("chronos.indexer.rollup.settings") as mock_s:
        mock_s.rollups_dir = rollups_dir
        assert rollup_exists("2025-01") is True


def test_rollup_exists_false(tmp_path: Path) -> None:
    with patch("chronos.indexer.rollup.settings") as mock_s:
        mock_s.rollups_dir = tmp_path / "rollups"
        assert rollup_exists("2025-01") is False


def test_load_rollup_strips_frontmatter(tmp_path: Path) -> None:
    rollups_dir = tmp_path / "rollups"
    _write_rollup(rollups_dir, "2025-01", body="My January narrative here.")
    with patch("chronos.indexer.rollup.settings") as mock_s:
        mock_s.rollups_dir = rollups_dir
        result = load_rollup("2025-01")
    assert result is not None
    assert "---" not in result
    assert "My January narrative here." in result


def test_load_rollup_returns_none_when_missing(tmp_path: Path) -> None:
    with patch("chronos.indexer.rollup.settings") as mock_s:
        mock_s.rollups_dir = tmp_path / "rollups"
        result = load_rollup("2099-12")
    assert result is None


def test_list_rollup_months(tmp_path: Path) -> None:
    rollups_dir = tmp_path / "rollups"
    _write_rollup(rollups_dir, "2025-01")
    _write_rollup(rollups_dir, "2025-03")
    with patch("chronos.indexer.rollup.settings") as mock_s:
        mock_s.rollups_dir = rollups_dir
        months = list_rollup_months()
    assert months == ["2025-01", "2025-03"]


def test_list_rollup_months_empty_dir(tmp_path: Path) -> None:
    with patch("chronos.indexer.rollup.settings") as mock_s:
        mock_s.rollups_dir = tmp_path / "rollups"
        months = list_rollup_months()
    assert months == []


# ---------------------------------------------------------------------------
# _format_summaries_with_rollups unit tests
# ---------------------------------------------------------------------------

def test_format_summaries_with_rollups_uses_rollup_for_covered_month() -> None:
    entries = [
        _entry("2025-01-05"),
        _entry("2025-01-10"),
        _entry("2025-02-03"),
    ]
    rollup_context = {"2025-01": "In January 2025, great things happened."}
    result = _format_summaries_with_rollups(entries, rollup_context)
    assert "[2025-01 rollup]" in result
    assert "In January 2025, great things happened." in result
    # Individual January entries should NOT appear
    assert "[2025-01-05]" not in result
    assert "[2025-01-10]" not in result
    # February entries still present individually
    assert "[2025-02-03]" in result


def test_format_summaries_with_rollups_empty_context_falls_back_to_entries() -> None:
    entries = [_entry("2025-01-05"), _entry("2025-01-10")]
    result = _format_summaries_with_rollups(entries, {})
    assert "[2025-01-05]" in result
    assert "[2025-01-10]" in result
    assert "rollup" not in result


def test_format_summaries_with_rollups_skips_null_summaries() -> None:
    entries = [_entry("2025-02-01", summary=None), _entry("2025-02-02")]
    result = _format_summaries_with_rollups(entries, {})
    assert "2025-02-01" not in result
    assert "[2025-02-02]" in result


# ---------------------------------------------------------------------------
# Async integration tests
# ---------------------------------------------------------------------------

async def test_generate_rollup_writes_file(tmp_path: Path) -> None:
    """generate_rollup writes a .md file with correct frontmatter."""
    entries = [_entry(f"2025-01-{d:02d}") for d in range(1, 6)]
    rollups_dir = tmp_path / "rollups"

    with (
        patch("chronos.indexer.rollup.settings") as mock_s,
        patch("chronos.indexer.rollup.list_entries_range", new_callable=AsyncMock) as mock_list,
        patch("chronos.indexer.rollup._call_rollup_llm", new_callable=AsyncMock) as mock_llm,
    ):
        mock_s.rollups_dir = rollups_dir
        mock_list.return_value = entries
        mock_llm.return_value = (
            "### Overview\nIn January 2025, lots happened.\n\n"
            "### Emotional Arc\nSteady throughout."
        )

        result = await generate_rollup("2025-01")

    assert result is not None
    assert result == rollups_dir / "2025-01.md"
    assert result.exists()
    content = result.read_text(encoding="utf-8")
    assert "month: 2025-01" in content
    assert "entry_count: 5" in content
    assert "In January 2025, lots happened." in content


async def test_generate_rollup_no_overwrite_skips_llm(tmp_path: Path) -> None:
    """If rollup file exists and overwrite=False, LLM is not called."""
    rollups_dir = tmp_path / "rollups"
    existing = _write_rollup(rollups_dir, "2025-01", "Existing narrative.")

    with (
        patch("chronos.indexer.rollup.settings") as mock_s,
        patch("chronos.indexer.rollup._call_rollup_llm", new_callable=AsyncMock) as mock_llm,
    ):
        mock_s.rollups_dir = rollups_dir
        result = await generate_rollup("2025-01", overwrite=False)

    assert result == existing
    mock_llm.assert_not_called()
    assert "Existing narrative." in existing.read_text(encoding="utf-8")


async def test_generate_rollup_overwrite_regenerates(tmp_path: Path) -> None:
    """If overwrite=True, LLM is called even when file already exists."""
    entries = [_entry("2025-01-15")]
    rollups_dir = tmp_path / "rollups"
    _write_rollup(rollups_dir, "2025-01", "Old narrative.")

    with (
        patch("chronos.indexer.rollup.settings") as mock_s,
        patch("chronos.indexer.rollup.list_entries_range", new_callable=AsyncMock) as mock_list,
        patch("chronos.indexer.rollup._call_rollup_llm", new_callable=AsyncMock) as mock_llm,
    ):
        mock_s.rollups_dir = rollups_dir
        mock_list.return_value = entries
        mock_llm.return_value = "New narrative content."

        result = await generate_rollup("2025-01", overwrite=True)

    mock_llm.assert_called_once()
    assert result is not None
    file_content = result.read_text(encoding="utf-8")
    assert "New narrative content." in file_content
    assert "Old narrative." not in file_content


async def test_generate_rollup_no_entries_returns_none(tmp_path: Path) -> None:
    """Returns None without writing a file when no indexed entries exist."""
    rollups_dir = tmp_path / "rollups"

    with (
        patch("chronos.indexer.rollup.settings") as mock_s,
        patch("chronos.indexer.rollup.list_entries_range", new_callable=AsyncMock) as mock_list,
        patch("chronos.indexer.rollup._call_rollup_llm", new_callable=AsyncMock) as mock_llm,
    ):
        mock_s.rollups_dir = rollups_dir
        mock_list.return_value = []
        result = await generate_rollup("2025-01")

    assert result is None
    assert not (rollups_dir / "2025-01.md").exists()
    mock_llm.assert_not_called()


async def test_generate_rollup_rejects_current_month() -> None:
    """Raises ValueError for the current or a future month."""
    from datetime import date
    current = date.today().strftime("%Y-%m")
    with pytest.raises(ValueError, match="complete past months"):
        await generate_rollup(current)


async def test_backfill_generates_missing_months(tmp_path: Path) -> None:
    """backfill_rollups generates rollups for all complete months in the DB range."""
    rollups_dir = tmp_path / "rollups"
    rollups_dir.mkdir()

    generated_paths: list[Path] = []

    async def fake_generate(month: str, *, overwrite: bool = False) -> Path:
        p = rollups_dir / f"{month}.md"
        p.write_text("fake", encoding="utf-8")
        generated_paths.append(p)
        return p

    with (
        patch("chronos.indexer.rollup.settings") as mock_s,
        patch("chronos.indexer.rollup.get_date_range", new_callable=AsyncMock) as mock_range,
        patch("chronos.indexer.rollup.generate_rollup", side_effect=fake_generate),
    ):
        mock_s.rollups_dir = rollups_dir
        mock_range.return_value = ("2025-01-01", "2025-02-28")
        results = await backfill_rollups()

    assert "2025-01" in results
    assert "2025-02" in results


async def test_backfill_skips_existing_rollups(tmp_path: Path) -> None:
    """backfill_rollups does not regenerate months that already have rollup files."""
    rollups_dir = tmp_path / "rollups"
    _write_rollup(rollups_dir, "2025-01")  # already exists

    call_log: list[str] = []

    async def fake_generate(month: str, *, overwrite: bool = False) -> Path:
        call_log.append(month)
        p = rollups_dir / f"{month}.md"
        p.write_text("fake", encoding="utf-8")
        return p

    with (
        patch("chronos.indexer.rollup.settings") as mock_s,
        patch("chronos.indexer.rollup.get_date_range", new_callable=AsyncMock) as mock_range,
        patch("chronos.indexer.rollup.generate_rollup", side_effect=fake_generate),
    ):
        mock_s.rollups_dir = rollups_dir
        mock_range.return_value = ("2025-01-01", "2025-02-28")
        results = await backfill_rollups(overwrite=False)

    assert "2025-01" not in results
    assert "2025-02" in results
    assert call_log == ["2025-02"]


async def test_backfill_empty_db_returns_empty_list() -> None:
    """backfill_rollups returns [] when the journal has no entries."""
    with (
        patch("chronos.indexer.rollup.settings"),
        patch("chronos.indexer.rollup.get_date_range", new_callable=AsyncMock) as mock_range,
    ):
        mock_range.return_value = None
        results = await backfill_rollups()

    assert results == []
