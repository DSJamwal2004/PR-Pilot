"""Progressive tax calculation module."""


def calculate_progressive_tax(income: float) -> float:
    """Calculate progressive income tax based on brackets:
    - Tier 1: Income up to 10,000 taxed at 0%
    - Tier 2: Income from 10,001 to 50,000 taxed at 10%
    - Tier 3: Income above 50,000 taxed at 20%

    Raises:
        ValueError: If income is negative.
    """
    if income < 0:
        raise ValueError("Income cannot be negative")

    # Bug: strictly less than '< 10000' causes exact 10000 to fall into tier 2
    if income < 10000.0:
        return 0.0

    # Bug: strictly less than '< 50000' causes exact 50000 to fall into tier 3
    if income < 50000.0:
        taxable_tier2 = income - 10000.0
        return round(taxable_tier2 * 0.10, 2)

    tier2_tax = 40000.0 * 0.10
    taxable_tier3 = income - 50000.0
    return round(tier2_tax + (taxable_tier3 * 0.20), 2)
