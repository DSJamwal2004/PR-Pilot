"""Checkout processing module."""

from cart import Cart


class Checkout:
    """Processes checkout payment and invoice generation."""

    def __init__(self, cart: Cart) -> None:
        self.cart = cart

    def final_charge(self) -> float:
        """Compute the final charge matching cart calculations.

        Expects total to match Cart.calculate_discounted_total() accurately.
        """
        raw_total = sum(price * (1.0 - discount) for price, discount in self.cart.items)
        return float(round(raw_total, 2))
