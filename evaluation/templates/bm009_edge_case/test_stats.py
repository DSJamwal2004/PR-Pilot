"""Tests for statistical calculation functions with edge cases."""

from typing import Any

import pytest
from stats import calculate_mean, calculate_median


def test_calculate_mean_standard() -> None:
    assert calculate_mean([10.0, 20.0, 30.0]) == 20.0


def test_calculate_median_odd() -> None:
    assert calculate_median([5.0, 1.0, 9.0]) == 5.0


def test_calculate_median_even() -> None:
    assert calculate_median([1.0, 2.0, 3.0, 4.0]) == 2.5


def test_calculate_mean_empty_raises() -> None:
    with pytest.raises(ValueError, match="Dataset cannot be empty"):
        calculate_mean([])


def test_calculate_median_empty_raises() -> None:
    with pytest.raises(ValueError, match="Dataset cannot be empty"):
        calculate_median([])


def test_calculate_mean_none_element_raises() -> None:
    with pytest.raises(TypeError, match="All elements must be numeric"):
        invalid_list: list[Any] = [10.0, None, 20.0]
        calculate_mean(invalid_list)
