"""Pricing calculation engine."""


class PricingEngine:
    """Calculates discounted pricing based on seasonal and loyalty rules."""

    def calculate_final_price(
        self,
        base_price: float,
        is_holiday: bool = False,
        loyalty_tier: str = "standard",
    ) -> float:
        """Calculate final discounted price based on promotion conditions."""
        if base_price < 0:
            raise ValueError("Base price cannot be negative")

        # Monolithic legacy logic to be refactored into clean helpers
        price = base_price
        if is_holiday:
            price = price * 0.85

        tier = loyalty_tier.lower()
        if tier == "gold":
            price = price * 0.80
        elif tier == "silver":
            price = price * 0.90
        elif tier == "standard":
            price = price * 1.00
        else:
            raise ValueError(f"Unknown loyalty tier: {loyalty_tier}")

        return round(price, 2)
