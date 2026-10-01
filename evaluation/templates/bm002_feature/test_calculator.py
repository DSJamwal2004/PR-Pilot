"""Tests for pricing calculator module with bulk discount expectations."""

import pytest
from calculator import calculate_discount


def test_calculate_discount_standard() -> None:
    assert calculate_discount(100.0, 20.0) == 80.0


def test_calculate_discount_zero() -> None:
    assert calculate_discount(50.0, 0.0) == 50.0


def test_calculate_discount_full() -> None:
    assert calculate_discount(75.0, 100.0) == 0.0


def test_calculate_discount_negative_price() -> None:
    with pytest.raises(ValueError, match="Price cannot be negative"):
        calculate_discount(-10.0, 10.0)


def test_calculate_discount_invalid_percent() -> None:
    with pytest.raises(ValueError, match="Discount percent must be between 0 and 100"):
        calculate_discount(50.0, 120.0)


def test_calculate_bulk_discount_tier_15_percent() -> None:
    """10 or more total items receive a 15% discount on total price."""
    import calculator

    assert hasattr(calculator, "calculate_bulk_discount"), "calculate_bulk_discount must exist"
    calculate_bulk_discount = getattr(calculator, "calculate_bulk_discount")
    # 5 items at 20.0 + 5 items at 10.0 = 150.0. 15% discount on 150 = 127.5
    items = [(20.0, 5), (10.0, 5)]
    assert calculate_bulk_discount(items) == 127.5


def test_calculate_bulk_discount_tier_10_percent() -> None:
    """5 to 9 total items receive a 10% discount on total price."""
    import calculator

    assert hasattr(calculator, "calculate_bulk_discount"), "calculate_bulk_discount must exist"
    calculate_bulk_discount = getattr(calculator, "calculate_bulk_discount")
    # 6 items at 10.0 = 60.0. 10% discount on 60 = 54.0
    items = [(10.0, 6)]
    assert calculate_bulk_discount(items) == 54.0


def test_calculate_bulk_discount_negative_quantity_raises() -> None:
    """Negative quantity or price must raise ValueError."""
    import calculator

    assert hasattr(calculator, "calculate_bulk_discount"), "calculate_bulk_discount must exist"
    calculate_bulk_discount = getattr(calculator, "calculate_bulk_discount")
    with pytest.raises(ValueError, match="Quantity and price must be non-negative"):
        calculate_bulk_discount([(10.0, -1)])
