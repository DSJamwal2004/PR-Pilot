"""Time and clock utilities for PR-Pilot."""

from datetime import UTC, datetime, timedelta
from typing import Protocol


class Clock(Protocol):
    """Protocol for time retrieval, allowing deterministic mocking in tests."""

    def now(self) -> datetime:
        """Return the current timezone-aware UTC datetime."""
        ...


class UTCClock:
    """Production clock returning current UTC time."""

    def now(self) -> datetime:
        return datetime.now(UTC)


class MockClock:
    """Deterministic clock for testing."""

    def __init__(self, current_time: datetime | None = None) -> None:
        self._current_time = current_time or datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)

    def now(self) -> datetime:
        return self._current_time

    def advance(self, seconds: int) -> None:
        self._current_time += timedelta(seconds=seconds)


default_clock: Clock = UTCClock()
