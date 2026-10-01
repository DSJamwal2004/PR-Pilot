"""Tests for progressive income tax calculation."""

import pytest
from tax import calculate_progressive_tax


def test_tax_zero_income() -> None:
    assert calculate_progressive_tax(0.0) == 0.0


def test_tax_negative_income_raises() -> None:
    with pytest.raises(ValueError, match="Income cannot be negative"):
        calculate_progressive_tax(-1000.0)


def test_tax_tier_3_high_income() -> None:
    # 100,000 -> tier 2 tax = 4000, tier 3 = (50,000 * 0.20) = 10,000 -> total 14,000
    assert calculate_progressive_tax(100000.0) == 14000.0


def test_tax_exact_tier_1_boundary() -> None:
    """Income of exactly 10,000 must be taxed at 0% (tax = 0.0)."""
    assert calculate_progressive_tax(10000.0) == 0.0


def test_tax_exact_tier_2_boundary() -> None:
    """Income of exactly 50,000 must be taxed at tier 2 rate: (50000 - 10000) * 0.10 = 4000.0."""
    assert calculate_progressive_tax(50000.0) == 4000.0
