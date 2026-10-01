"""Shopping cart module."""


class Cart:
    """Represents an active shopping cart with item prices and discounts."""

    def __init__(self) -> None:
        self.items: list[tuple[float, float]] = []  # (price, discount_ratio)

    def add_item(self, price: float, discount_ratio: float = 0.0) -> None:
        self.items.append((price, discount_ratio))

    def calculate_discounted_total(self) -> float:
        """Calculate total discounted price.

        Defect: Rounds each item intermediate price to 2 decimals prematurely,
        causing rounding discrepancy with checkout.
        """
        total = 0.0
        for price, discount in self.items:
            discounted_item = round(price * (1.0 - discount), 2)
            total += discounted_item
        return round(total, 2)
