import json
import logging
import re
import subprocess
from pathlib import Path

from prpilot.context.models import SearchResult

logger = logging.getLogger(__name__)


class RepositoryScanner:
    def __init__(self, workspace_path: Path):
        self.workspace_path = workspace_path.resolve()

    def _check_path(self, path: Path) -> None:
        canonical = path.resolve()
        if not canonical.is_relative_to(self.workspace_path):
            raise ValueError(f"Path traversal attempt: {path}")
        if any(part.startswith(".env") for part in canonical.parts):
            raise ValueError(f"Access to secret files denied: {path}")

    def list_files(self, max_files: int = 1000) -> list[str]:
        """Lists files using rg if available, falling back to python rglob."""
        try:
            result = subprocess.run(
                ["rg", "--files", "--hidden", "-g", "!.git/", "-g", "!*.env*"],
                cwd=self.workspace_path,
                capture_output=True,
                text=True,
                check=True,
                timeout=10,
            )
            files = [f for f in result.stdout.split("\n") if f.strip() and not f.startswith(".env")]
            return files[:max_files]
        except (FileNotFoundError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
            logger.info("rg not found or failed, falling back to Python glob")
            return self._fallback_list_files(max_files)

    def _fallback_list_files(self, max_files: int) -> list[str]:
        files = []
        for path in self.workspace_path.rglob("*"):
            if (
                path.is_file()
                and ".git" not in path.parts
                and not any(p.startswith(".env") for p in path.parts)
            ):
                try:
                    rel_path = path.relative_to(self.workspace_path).as_posix()
                    files.append(rel_path)
                    if len(files) >= max_files:
                        break
                except ValueError:
                    pass
        return files

    def search(
        self, query: str, is_regex: bool = False, max_results: int = 50
    ) -> list[SearchResult]:
        """Searches repository using rg if available, falling back to python search."""
        try:
            cmd = ["rg", "--json", "--max-count", str(max_results), "-g", "!.git/", "-g", "!*.env*"]
            if not is_regex:
                cmd.append("-F")
            cmd.append(query)

            result = subprocess.run(
                cmd, cwd=self.workspace_path, capture_output=True, text=True, timeout=30
            )

            if result.returncode > 1:
                logger.error(f"rg error: {result.stderr}")
                return []

            results = []
            for line in result.stdout.split("\n"):
                if not line.strip():
                    continue
                try:
                    data = json.loads(line)
                    if data.get("type") == "match":
                        match = data["data"]
                        file_path = match["path"]["text"]
                        line_number = match["line_number"]
                        content = match["lines"]["text"].strip()
                        results.append(
                            SearchResult(
                                file_path=file_path, line_number=line_number, content=content
                            )
                        )
                except json.JSONDecodeError:
                    continue
            return results[:max_results]
        except (FileNotFoundError, subprocess.TimeoutExpired):
            logger.info("rg not found or failed for search, falling back to python search")
            return self._fallback_search(query, is_regex, max_results)

    def _fallback_search(self, query: str, is_regex: bool, max_results: int) -> list[SearchResult]:
        results = []
        if is_regex:
            try:
                pattern = re.compile(query)
            except re.error as e:
                logger.error(f"Invalid regex: {e}")
                return []
        else:
            pattern = None

        for path in self.workspace_path.rglob("*"):
            if (
                path.is_file()
                and ".git" not in path.parts
                and not any(p.startswith(".env") for p in path.parts)
            ):
                try:
                    rel_path = path.relative_to(self.workspace_path).as_posix()
                    with path.open("r", encoding="utf-8", errors="ignore") as f:
                        for line_idx, line in enumerate(f):
                            match = False
                            if is_regex and pattern:
                                if pattern.search(line):
                                    match = True
                            else:
                                if query in line:
                                    match = True

                            if match:
                                results.append(
                                    SearchResult(
                                        file_path=rel_path,
                                        line_number=line_idx + 1,
                                        content=line.strip(),
                                    )
                                )
                                if len(results) >= max_results:
                                    return results
                except Exception:
                    continue
        return results

    def read_file_snippet(self, file_path: str, start_line: int, end_line: int) -> str:
        """Reads a snippet of lines (1-indexed) from a file."""
        target = (self.workspace_path / file_path).resolve()
        self._check_path(target)

        if not target.exists() or not target.is_file():
            return ""

        try:
            with target.open("r", encoding="utf-8", errors="ignore") as f:
                lines = f.readlines()
                start = max(0, start_line - 1)
                end = min(len(lines), end_line)
                return "".join(lines[start:end])
        except Exception as e:
            logger.error(f"Failed to read snippet from {file_path}: {e}")
            return ""
