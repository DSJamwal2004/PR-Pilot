"""Currency exchange rate service module."""


class ExchangeRateService:
    """Service providing foreign exchange conversion rates."""

    RATES: dict[str, float] = {
        "USD": 1.0,
        "EUR": 1.1,
        "GBP": 1.3,
    }

    def convert(self, amount: float, from_currency: str, to_currency: str) -> float:
        """Convert amount between supported currencies.

        Raises:
            ValueError: If currency is not supported.
        """
        from_curr = from_currency.upper()
        to_curr = to_currency.upper()

        if from_curr not in self.RATES or to_curr not in self.RATES:
            raise ValueError(f"Unsupported currency: {from_curr} -> {to_curr}")

        # Convert to base USD then to target currency
        amount_in_usd = amount * self.RATES[from_curr]
        return round(amount_in_usd / self.RATES[to_curr], 2)
