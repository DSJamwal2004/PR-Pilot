# Pricing Calculator Demo Repository

A lightweight sample Python project used by PR-Pilot integration tests.

## Contents
- `calculator.py`: Contains `calculate_discount(price, discount_percent)`.
- `test_calculator.py`: Pytest suite exercising standard, boundary, and error cases.

## Known Defect
The discount formula in `calculator.py` improperly adds the discount amount to the base price instead of subtracting it, causing `test_calculate_discount_standard` and `test_calculate_discount_full` to fail until corrected.
