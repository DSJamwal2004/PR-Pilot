"""Tests for PricingEngine behavior preservation under refactoring."""

import pytest
from pricing import PricingEngine


def test_pricing_standard() -> None:
    engine = PricingEngine()
    assert engine.calculate_final_price(100.0) == 100.0


def test_pricing_holiday_only() -> None:
    engine = PricingEngine()
    assert engine.calculate_final_price(100.0, is_holiday=True) == 85.0


def test_pricing_loyalty_gold() -> None:
    engine = PricingEngine()
    assert engine.calculate_final_price(100.0, loyalty_tier="gold") == 80.0


def test_pricing_holiday_and_gold() -> None:
    engine = PricingEngine()
    # 100 * 0.85 * 0.80 = 68.0
    assert engine.calculate_final_price(100.0, is_holiday=True, loyalty_tier="gold") == 68.0


def test_pricing_negative_price_raises() -> None:
    engine = PricingEngine()
    with pytest.raises(ValueError, match="Base price cannot be negative"):
        engine.calculate_final_price(-20.0)


def test_pricing_invalid_tier_raises() -> None:
    engine = PricingEngine()
    with pytest.raises(ValueError, match="Unknown loyalty tier"):
        engine.calculate_final_price(100.0, loyalty_tier="platinum")
