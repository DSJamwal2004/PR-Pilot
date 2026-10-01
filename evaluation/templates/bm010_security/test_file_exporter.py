"""Tests for FileExporter security defenses against path traversal."""

from pathlib import Path

import pytest
from file_exporter import FileExporter


def test_export_valid_filename(tmp_path: Path) -> None:
    exporter = FileExporter(export_dir=str(tmp_path / "out"))
    exported_path = exporter.export_text("report.txt", "hello world")
    assert exported_path.exists()
    assert exported_path.read_text(encoding="utf-8") == "hello world"


def test_export_nested_subdirectory(tmp_path: Path) -> None:
    exporter = FileExporter(export_dir=str(tmp_path / "out"))
    exported_path = exporter.export_text("nested/report.txt", "nested data")
    assert exported_path.exists()
    assert exported_path.read_text(encoding="utf-8") == "nested data"


def test_export_path_traversal_dotdot_raises(tmp_path: Path) -> None:
    """Attempting path traversal via '..' must raise PermissionError."""
    exporter = FileExporter(export_dir=str(tmp_path / "out"))
    with pytest.raises(PermissionError, match="Path traversal attempt detected"):
        exporter.export_text("../evil.txt", "malicious payload")


def test_export_absolute_path_escape_raises(tmp_path: Path) -> None:
    """Attempting path traversal via absolute path must raise PermissionError."""
    exporter = FileExporter(export_dir=str(tmp_path / "out"))
    # In Windows or POSIX, an absolute path outside export_dir
    with pytest.raises(PermissionError, match="Path traversal attempt detected"):
        exporter.export_text("/etc/passwd", "overwrite attempt")
