"""Shared access key and usage limit.

One key is shared by everyone who may use the app. There are no user accounts.
"""

import hmac
import os
import time
from collections import deque
from collections.abc import Callable
from threading import Lock

# Long enough that a random key cannot be guessed.
MIN_KEY_CHARS = 16
DEFAULT_ANALYSES_PER_HOUR = 30
HOUR_SECONDS = 3600


def load_access_key() -> str | None:
    """Return the key, or None for open access. Errors never include the value.

    REQUIRE_ACCESS_KEY=on, set in the container image, stops a deployment from starting
    without a key.
    """
    key = os.getenv("APP_ACCESS_KEY", "").strip()
    if not key:
        if os.getenv("REQUIRE_ACCESS_KEY", "off").lower() == "on":
            raise RuntimeError("Set APP_ACCESS_KEY. This setup does not allow open access.")
        return None
    if len(key) < MIN_KEY_CHARS or not key.isascii():
        raise RuntimeError(f"APP_ACCESS_KEY needs at least {MIN_KEY_CHARS} ASCII characters.")
    return key


def key_matches(expected: str, given: str | None) -> bool:
    # compare_digest takes the same time wherever the first difference is.
    return hmac.compare_digest(expected.encode(), (given or "").encode())


class RateLimiter:
    """Allows a number of calls in any window of time. Counts are kept in memory."""

    def __init__(
        self,
        limit: int,
        window_seconds: int = HOUR_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._limit = limit
        self._window = window_seconds
        self._clock = clock
        self._calls: deque[float] = deque()
        self._lock = Lock()

    def seconds_to_wait(self) -> int:
        """Count one call and return 0, or return how long to wait without counting it."""
        with self._lock:
            now = self._clock()
            while self._calls and now - self._calls[0] >= self._window:
                self._calls.popleft()
            if len(self._calls) >= self._limit:
                return int(self._window - (now - self._calls[0])) + 1
            self._calls.append(now)
            return 0


def load_limiter() -> RateLimiter:
    text = os.getenv("ANALYSES_PER_HOUR", "").strip() or str(DEFAULT_ANALYSES_PER_HOUR)
    if not text.isdecimal() or int(text) < 1:
        raise RuntimeError("ANALYSES_PER_HOUR must be a whole number above 0.")
    return RateLimiter(int(text))
