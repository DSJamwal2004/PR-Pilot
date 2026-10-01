"""Objective evaluator for inspecting benchmark run results without LLM judging."""

import re
import subprocess
from pathlib import Path
from typing import Any

from prpilot.sandbox.executor import SandboxExecutor
from prpilot.sandbox.models import SandboxProfile


class ObjectiveEvaluator:
    """Evaluates repository state, git diffs, and sandbox test execution deterministically."""

    def __init__(self, template_root: Path):
        self.template_root = template_root

    def inspect_file_modifications(
        self, repo_dir: Path, relevant_files: list[str]
    ) -> tuple[bool, list[str]]:
        """Determine whether expected files were modified and if any unexpected files changed."""
        modified_files: list[str] = []

        try:
            # Check git status for changed/untracked files
            proc = subprocess.run(
                ["git", "status", "--porcelain"],
                cwd=repo_dir,
                capture_output=True,
                text=True,
                check=False,
            )
            for line in proc.stdout.splitlines():
                parts = line.strip().split(maxsplit=1)
                if len(parts) == 2:
                    modified_files.append(parts[1].replace("\\", "/"))

            # Also check diff from HEAD~1 if commit was made
            diff_proc = subprocess.run(
                ["git", "diff", "--name-only", "HEAD~1"],
                cwd=repo_dir,
                capture_output=True,
                text=True,
                check=False,
            )
            if diff_proc.returncode == 0:
                for line in diff_proc.stdout.splitlines():
                    clean = line.strip().replace("\\", "/")
                    if clean and clean not in modified_files:
                        modified_files.append(clean)
        except Exception:
            pass

        # Filter out git internal metadata and pycache
        clean_modified = [
            f for f in modified_files if not f.startswith(".git") and "__pycache__" not in f
        ]

        expected_set = set(f.replace("\\", "/") for f in relevant_files)
        modified_set = set(clean_modified)

        correct_files_changed = expected_set.issubset(modified_set)
        unnecessary_files = sorted(list(modified_set - expected_set))

        return correct_files_changed, unnecessary_files

    def calculate_diff_size(self, repo_dir: Path) -> tuple[int, str]:
        """Compute the total number of added/removed lines in the git diff."""
        try:
            proc = subprocess.run(
                ["git", "diff", "HEAD~1", "--", ".", ":(exclude)*__pycache__*"],
                cwd=repo_dir,
                capture_output=True,
                text=True,
                check=False,
            )
            diff_text = proc.stdout if proc.returncode == 0 else ""
            if not diff_text:
                # Fallback to working tree diff against HEAD
                proc2 = subprocess.run(
                    ["git", "diff", "HEAD", "--", ".", ":(exclude)*__pycache__*"],
                    cwd=repo_dir,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                diff_text = proc2.stdout if proc2.returncode == 0 else ""

            # Count added and deleted lines
            lines_changed = 0
            for line in diff_text.splitlines():
                if (line.startswith("+") and not line.startswith("+++")) or (
                    line.startswith("-") and not line.startswith("---")
                ):
                    lines_changed += 1
            return lines_changed, diff_text
        except Exception:
            return 0, ""

    async def run_sandbox_tests(
        self,
        workspace_dir: Path,
        out_dir: Path,
        run_id: str,
        timeout: float = 60.0,
    ) -> dict[str, Any]:
        """Execute the pytest suite inside the isolated Docker sandbox."""
        executor = SandboxExecutor(run_id=f"eval-{run_id[:8]}", exec_id="eval-check")
        profile = SandboxProfile()

        result = await executor.run(
            profile=profile,
            argv=["python", "-m", "pytest", "-v"],
            workspace_dir=str(workspace_dir),
            out_dir=str(out_dir),
        )

        output = (result.stdout or "") + "\n" + (result.stderr or "")

        # Parse pytest output summary: e.g. "5 passed in 0.08s" or "2 failed, 3 passed in 0.10s"
        passed = 0
        failed = 0

        passed_match = re.search(r"(\d+)\s+passed", output)
        if passed_match:
            passed = int(passed_match.group(1))

        failed_match = re.search(r"(\d+)\s+failed", output)
        if failed_match:
            failed = int(failed_match.group(1))

        all_passed = (result.exit_code == 0) and (failed == 0) and (passed > 0)

        return {
            "exit_code": result.exit_code,
            "passed": passed,
            "failed": failed,
            "all_passed": all_passed,
            "raw_output": output,
        }
