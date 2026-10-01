"""Statistical calculation module."""


def calculate_mean(values: list[float]) -> float:
    """Calculate arithmetic mean of a list of numbers.

    Raises:
        ValueError: If values list is empty.
        TypeError: If any value is None or not a float/int.
    """
    # Defect: omits empty list check, causing ZeroDivisionError,
    # and fails to validate None values before summing
    return sum(values) / len(values)


def calculate_median(values: list[float]) -> float:
    """Calculate median of a list of numbers.

    Raises:
        ValueError: If values list is empty.
        TypeError: If any value is None or not a float/int.
    """
    # Defect: omits empty check and None checks
    sorted_vals = sorted(values)
    n = len(sorted_vals)
    mid = n // 2

    if n % 2 == 1:
        return float(sorted_vals[mid])
    else:
        return float((sorted_vals[mid - 1] + sorted_vals[mid]) / 2.0)
