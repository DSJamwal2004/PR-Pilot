"""Data export utility module with path handling."""

from pathlib import Path


class FileExporter:
    """Exports structured data to disk within a configured directory."""

    def __init__(self, export_dir: str = "exports") -> None:
        self.export_dir = Path(export_dir)

    def export_text(self, filename: str, content: str) -> Path:
        """Export text content to file within export directory.

        Vulnerability: Does not validate or sanitize filename, permitting
        path traversal (e.g. '../secret.txt' or '/tmp/evil').
        """
        target = self.export_dir / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return target
