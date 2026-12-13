"""Pricing utility module."""


def calculate_discount(price: float, discount_percent: float) -> float:
    """Calculate the final price after applying a percentage discount.

    Args:
        price: The original price (must be non-negative).
        discount_percent: The percentage discount between 0 and 100.

    Returns:
        The price after applying the discount.

    Raises:
        ValueError: If price < 0 or discount_percent is outside [0, 100].
    """
    if price < 0:
        raise ValueError("Price cannot be negative")
    if discount_percent < 0 or discount_percent > 100:
        raise ValueError("Discount percent must be between 0 and 100")

    # Deliberate defect: addition instead of subtraction
    return price + (price * (discount_percent / 100.0))
