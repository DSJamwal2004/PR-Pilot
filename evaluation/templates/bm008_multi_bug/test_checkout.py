"""Tests for cart and checkout consistency under fractional discounts."""

from cart import Cart
from checkout import Checkout


def test_simple_item_no_discount() -> None:
    cart = Cart()
    cart.add_item(50.0, 0.0)
    checkout = Checkout(cart)
    assert cart.calculate_discounted_total() == 50.0
    assert checkout.final_charge() == 50.0


def test_empty_cart() -> None:
    cart = Cart()
    checkout = Checkout(cart)
    assert cart.calculate_discounted_total() == 0.0
    assert checkout.final_charge() == 0.0


def test_fractional_discount_consistency() -> None:
    """Three items at 33.33 with 10% discount:
    Summing unrounded (33.33 * 0.9 = 29.997 each) -> 89.991 -> rounds to 89.99.
    Premature per-item rounding (29.997 -> 30.00 each) gave 90.00, creating mismatch!
    """
    cart = Cart()
    cart.add_item(33.33, 0.10)
    cart.add_item(33.33, 0.10)
    cart.add_item(33.33, 0.10)
    checkout = Checkout(cart)

    assert cart.calculate_discounted_total() == 89.99
    assert checkout.final_charge() == 89.99
    assert cart.calculate_discounted_total() == checkout.final_charge()


def test_multiple_discounts_match() -> None:
    cart = Cart()
    cart.add_item(19.99, 0.15)
    cart.add_item(49.95, 0.25)
    checkout = Checkout(cart)

    # 19.99 * 0.85 = 16.9915; 49.95 * 0.75 = 37.4625; sum = 54.454 -> 54.45
    assert cart.calculate_discounted_total() == 54.45
    assert checkout.final_charge() == 54.45
