"""Tests for user account registration input validation."""

import pytest
from account import validate_registration


def test_registration_valid() -> None:
    assert validate_registration("alice123", "alice@example.com", 25) is True


def test_registration_invalid_email() -> None:
    with pytest.raises(ValueError, match="Invalid email format"):
        validate_registration("alice123", "invalid-email", 25)


def test_registration_short_username() -> None:
    match_msg = "Username must be alphanumeric and between 3 and 20 characters"
    with pytest.raises(ValueError, match=match_msg):
        validate_registration("ab", "ab@example.com", 25)


def test_registration_special_char_username() -> None:
    match_msg = "Username must be alphanumeric and between 3 and 20 characters"
    with pytest.raises(ValueError, match=match_msg):
        validate_registration("alice!#$", "alice@example.com", 25)


def test_registration_underage() -> None:
    with pytest.raises(ValueError, match="Age must be between 13 and 120"):
        validate_registration("bob99", "bob@example.com", 10)


def test_registration_overage() -> None:
    with pytest.raises(ValueError, match="Age must be between 13 and 120"):
        validate_registration("bob99", "bob@example.com", 150)
