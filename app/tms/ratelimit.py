"""Per-API-key rate limiter shared by all threads in one process.

Rules (CONTRACT 7.1):
- No more than RATE_LIMIT_PER_MINUTE requests in any rolling 60s window.
- Pace requests at about 60/limit seconds each after a short burst.
- A 429 sets a cooldown for the whole key, so other threads wait too.
"""

from __future__ import annotations

import hashlib
import threading
import time
from collections import deque

RATE_LIMIT_PER_MINUTE = 30
BURST = 5
MAX_WAIT_SECONDS = 65.0


def key_hash(api_key: str) -> str:
    return hashlib.sha256((api_key or "").encode("utf-8")).hexdigest()


class RateLimiter:
    """Sliding-window limiter with pacing and a 429 cooldown.

    time_fn and sleep_fn are injectable so tests can use a fake clock.
    """

    def __init__(
        self,
        limit_per_minute: int = RATE_LIMIT_PER_MINUTE,
        *,
        burst: int | None = None,
        time_fn=time.monotonic,
        sleep_fn=time.sleep,
    ):
        self.limit = max(1, int(limit_per_minute))
        self.burst = min(BURST if burst is None else int(burst), self.limit)
        self.time_fn = time_fn
        self.sleep_fn = sleep_fn
        self._lock = threading.Lock()
        self._window: deque[float] = deque()
        self._cooldown_until = 0.0

    def wait(self) -> float:
        """Block until a request slot is free. Returns seconds slept."""
        slept = 0.0
        while True:
            with self._lock:
                now = self.time_fn()
                if now < self._cooldown_until:
                    delay = min(self._cooldown_until - now, MAX_WAIT_SECONDS)
                else:
                    cutoff = now - 60.0
                    while self._window and self._window[0] <= cutoff:
                        self._window.popleft()
                    if len(self._window) >= self.limit:
                        delay = self._window[0] + 60.0 - now
                    elif len(self._window) >= self.burst:
                        # Pace at 60/limit per request after the burst.
                        delay = self._window[-1] + (60.0 / self.limit) - now
                    else:
                        delay = 0.0
                    if delay <= 0:
                        self._window.append(now)
                        return slept
                # Sleep outside the lock.
                delay = max(0.001, min(delay, MAX_WAIT_SECONDS))
            self.sleep_fn(delay)
            slept += delay
            if slept > 120.0:
                # Safety cap: never block forever.
                with self._lock:
                    self._window.append(self.time_fn())
                return slept

    def on_429(self, retry_after: float) -> None:
        """Set a global cooldown for this key after a 429."""
        try:
            seconds = float(retry_after)
        except (TypeError, ValueError):
            seconds = 2.0
        seconds = max(0.0, min(seconds, 60.0))
        with self._lock:
            self._cooldown_until = max(
                self._cooldown_until, self.time_fn() + seconds
            )

    def reset(self) -> None:
        with self._lock:
            self._window.clear()
            self._cooldown_until = 0.0


_registry_lock = threading.Lock()
_registry: dict[tuple[str, int], RateLimiter] = {}


def get_limiter(api_key: str, limit_per_minute: int = RATE_LIMIT_PER_MINUTE) -> RateLimiter:
    """One limiter per key (hashed) and limit, shared across clients."""
    key = (key_hash(api_key), int(limit_per_minute))
    with _registry_lock:
        limiter = _registry.get(key)
        if limiter is None:
            limiter = RateLimiter(limit_per_minute=int(limit_per_minute))
            _registry[key] = limiter
        return limiter


def reset_limiters() -> None:
    """Test helper: drop all shared limiters."""
    with _registry_lock:
        _registry.clear()
