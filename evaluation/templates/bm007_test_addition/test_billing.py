"""Tests for billing module with an outdated assertion."""

import pytest
from billing import calculate_cancellation_fee


def test_cancellation_fee_standard() -> None:
    # 10 days active -> fee is 15.0
    assert calculate_cancellation_fee(10, 50.0) == 15.0


def test_cancellation_fee_within_grace_period() -> None:
    # Outdated test failure: asserts 10.0 instead of new policy 0.0
    assert calculate_cancellation_fee(2, 50.0) == 10.0


def test_cancellation_fee_negative_price_raises() -> None:
    with pytest.raises(ValueError, match="Subscription price cannot be negative"):
        calculate_cancellation_fee(5, -10.0)
