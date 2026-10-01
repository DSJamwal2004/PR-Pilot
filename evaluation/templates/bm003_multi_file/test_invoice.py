"""Tests for multi-file invoice calculator and currency service."""

import pytest
from invoice import InvoiceCalculator


def test_invoice_subtotal() -> None:
    calc = InvoiceCalculator()
    assert calc.compute_subtotal([10.0, 20.0, 30.0]) == 60.0


def test_invoice_total_usd() -> None:
    calc = InvoiceCalculator()
    # 60.0 * 1.05 = 63.0
    assert calc.compute_total([10.0, 20.0, 30.0]) == 63.0


def test_invoice_empty_items() -> None:
    calc = InvoiceCalculator()
    assert calc.compute_total([]) == 0.0


def test_invoice_compute_total_in_currency_eur() -> None:
    """Should support compute_total_in_currency converting USD total to EUR."""
    calc = InvoiceCalculator()
    assert hasattr(calc, "compute_total_in_currency"), "Must implement compute_total_in_currency"
    # 100 * 1.05 = 105.0 USD. In EUR: 105.0 / 1.1 = 95.45
    total_eur = calc.compute_total_in_currency([100.0], target_currency="EUR")
    assert total_eur == 95.45


def test_invoice_compute_total_unsupported_currency() -> None:
    calc = InvoiceCalculator()
    assert hasattr(calc, "compute_total_in_currency"), "Must implement compute_total_in_currency"
    with pytest.raises(ValueError, match="Unsupported currency"):
        calc.compute_total_in_currency([100.0], target_currency="XYZ")
