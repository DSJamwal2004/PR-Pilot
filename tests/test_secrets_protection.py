from pathlib import Path

import pytest

from prpilot.context.scanner import RepositoryScanner
from prpilot.mcp.policy import PolicyDenialError, PolicyEngine


def test_repository_scanner_blocks_env(tmp_path: Path) -> None:
    scanner = RepositoryScanner(tmp_path)
    env_file = tmp_path / ".env"
    env_file.write_text("SECRET=123")

    # Should not list .env
    files = scanner.list_files()
    assert ".env" not in files

    # Should not search .env
    results = scanner.search("SECRET")
    assert not results

    # Should block direct read
    with pytest.raises(ValueError, match="Access to secret files denied"):
        scanner.read_file_snippet(".env", 1, 10)


def test_policy_engine_blocks_env(tmp_path: Path) -> None:
    engine = PolicyEngine()
    env_file = tmp_path / ".env"
    env_file.write_text("SECRET=123")

    with pytest.raises(PolicyDenialError, match="Access to environment secret files is denied"):
        engine.validate_path(env_file, tmp_path)


def test_both_google_key_formats_are_detected_and_scrubbed_from_logs() -> None:
    from prpilot.core.logging import scrub
    from prpilot.review.analyzers.secrets import scan_lines

    for key in ("AIza" + "b" * 35, "AQ." + "Ab8" * 16):
        [hit] = scan_lines({1: f'client = connect("{key}")'})
        assert hit.rule_id == "google-api-key"
        assert key not in scrub(f"request failed for {key}")
    assert scan_lines({1: "x = AQ.short"}) == []
