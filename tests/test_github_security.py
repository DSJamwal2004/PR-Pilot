"""Tests for GitHub webhook signature verification and security utilities."""

import hashlib
import hmac

from prpilot.github.security import verify_webhook_signature


def test_verify_webhook_signature_valid() -> None:
    secret = "my-test-webhook-secret"
    payload = b'{"action": "labeled", "issue": {"number": 1}}'
    expected_hex = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    header = f"sha256={expected_hex}"

    assert verify_webhook_signature(payload, secret, header) is True


def test_verify_webhook_signature_invalid() -> None:
    secret = "my-test-webhook-secret"
    payload = b'{"action": "labeled", "issue": {"number": 1}}'
    wrong_header = "sha256=0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"

    assert verify_webhook_signature(payload, secret, wrong_header) is False


def test_verify_webhook_signature_missing_header() -> None:
    secret = "my-test-webhook-secret"
    payload = b'{"action": "ping"}'

    assert verify_webhook_signature(payload, secret, None) is False
    assert verify_webhook_signature(payload, secret, "") is False


def test_verify_webhook_signature_malformed_header() -> None:
    secret = "my-test-webhook-secret"
    payload = b'{"action": "ping"}'
    # Missing 'sha256=' prefix
    header = "invalid_prefix_without_sha256"

    assert verify_webhook_signature(payload, secret, header) is False


def test_verify_webhook_signature_empty_secret() -> None:
    payload = b'{"action": "ping"}'
    header = "sha256=12345"

    assert verify_webhook_signature(payload, "", header) is False
