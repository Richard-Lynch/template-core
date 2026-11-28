"""Driven adapter: the real ``Clock``."""

from datetime import UTC, datetime


class SystemClock:
    """Implements the ``Clock`` port with the system clock, in UTC."""

    def now(self) -> datetime:
        """The current UTC time."""
        return datetime.now(UTC)
