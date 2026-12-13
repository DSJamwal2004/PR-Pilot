"""Tests for pricing calculator module."""

import pytest
from calculator import calculate_discount


def test_calculate_discount_standard() -> None:
    """Standard 20% discount on 100 should equal 80."""
    result = calculate_discount(100.0, 20.0)
    assert result == 80.0


def test_calculate_discount_zero() -> None:
    """0% discount should leave price unchanged."""
    result = calculate_discount(50.0, 0.0)
    assert result == 50.0


def test_calculate_discount_full() -> None:
    """100% discount should reduce price to 0."""
    result = calculate_discount(75.0, 100.0)
    assert result == 0.0


def test_calculate_discount_negative_price() -> None:
    """Negative prices must raise ValueError."""
    with pytest.raises(ValueError, match="Price cannot be negative"):
        calculate_discount(-10.0, 10.0)


def test_calculate_discount_invalid_percent() -> None:
    """Discount percent over 100 must raise ValueError."""
    with pytest.raises(ValueError, match="Discount percent must be between 0 and 100"):
        calculate_discount(50.0, 120.0)
