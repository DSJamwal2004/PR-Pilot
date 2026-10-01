"""Invoice calculator module."""


class InvoiceCalculator:
    """Calculates invoice line totals and tax."""

    def __init__(self) -> None:
        self.tax_rate: float = 0.05

    def compute_subtotal(self, items: list[float]) -> float:
        """Compute sum of items."""
        return round(sum(items), 2)

    def compute_total(self, items: list[float]) -> float:
        """Compute total with tax in base USD currency."""
        subtotal = self.compute_subtotal(items)
        return round(subtotal * (1.0 + self.tax_rate), 2)
