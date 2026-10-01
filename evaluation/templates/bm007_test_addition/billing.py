"""Subscription billing and cancellation module."""


def calculate_cancellation_fee(days_active: int, subscription_price: float) -> float:
    """Calculate the fee for cancelling a subscription.

    Policy:
    - If cancelled within 3 days (grace period), fee is 0.0 (full waiver).
    - If cancelled after 3 days, fee is a flat 15.0.

    Raises:
        ValueError: If days_active < 0 or subscription_price < 0.
    """
    if days_active < 0:
        raise ValueError("Days active cannot be negative")
    if subscription_price < 0:
        raise ValueError("Subscription price cannot be negative")

    if days_active <= 3:
        return 0.0

    return 15.0
