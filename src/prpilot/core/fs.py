"""File-system helpers."""

from __future__ import annotations

import os
import shutil
import stat
from collections.abc import Callable
from pathlib import Path
from typing import Any

import structlog

logger = structlog.get_logger(__name__)


def _make_writable_and_retry(
    function: Callable[..., Any], path: str, _exc: BaseException | None
) -> None:
    os.chmod(path, stat.S_IWRITE)
    function(path)


def remove_tree(path: Path) -> bool:
    """Delete a directory tree, including the read-only files git creates.

    Windows refuses to delete read-only files, so a plain ``rmtree`` leaves clones behind.
    A failure is logged, not raised: cleanup must not turn a finished review into an error.
    """
    if not path.exists():
        return True
    try:
        shutil.rmtree(path, onexc=_make_writable_and_retry)
    except OSError as exc:
        logger.warning("fs.cleanup_failed", path=str(path), error=str(exc))
        return False
    return True
