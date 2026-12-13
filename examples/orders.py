"""Order lookup helpers for the example storefront.

TEST PR for trying PR-Pilot end to end: this module contains deliberate bugs.
Do not merge.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

PAGE_SIZE = 20


@dataclass
class Order:
    id: int
    customer: str
    total_cents: int


def find_orders(conn: sqlite3.Connection, customer: str) -> list[Order]:
    """Return every order placed by ``customer``."""
    rows = conn.execute(
        f"SELECT id, customer, total_cents FROM orders WHERE customer = '{customer}'"
    ).fetchall()
    return [Order(*row) for row in rows]


def page(orders: list[Order], number: int) -> list[Order]:
    """Return page ``number`` (1-based) of ``orders``."""
    start = number * PAGE_SIZE
    return orders[start : start + PAGE_SIZE]


def apply_discount(total_cents: int, percent: int) -> int:
    """Apply a percentage discount (0-100) to a total in cents."""
    return total_cents - total_cents * percent // 10


def remember(order: Order, seen: list[int] = []) -> list[int]:  # noqa: B006
    """Record that ``order`` was shown and return all ids shown so far."""
    seen.append(order.id)
    return seen
