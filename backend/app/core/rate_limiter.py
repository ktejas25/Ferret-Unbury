"""In-memory sliding-window rate limiter keyed by IP and account identifier."""
import threading
import time
from collections import defaultdict, deque
from typing import Deque, Dict, Tuple


class SlidingWindowRateLimiter:
    """Thread-safe sliding window rate limiter for auth and OTP endpoints."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._events: Dict[Tuple[str, str], Deque[float]] = defaultdict(deque)

    def check_and_record(
        self,
        bucket: str,
        key: str,
        limit: int,
        window_seconds: int,
    ) -> Tuple[bool, int]:
        """
        Check whether (bucket, key) is within `limit` in `window_seconds`.
        If allowed, records the current event and returns (True, 0).
        If limited, returns (False, retry_after_seconds).
        """
        now = time.monotonic()
        cutoff = now - window_seconds
        composite = (bucket, key)

        with self._lock:
            dq = self._events[composite]
            while dq and dq[0] <= cutoff:
                dq.popleft()

            if len(dq) >= limit:
                oldest = dq[0]
                retry_after = max(1, int(window_seconds - (now - oldest)) + 1)
                return False, retry_after

            dq.append(now)
            return True, 0

    def reset(self) -> None:
        """Clear all recorded rate-limit buckets (useful in tests)."""
        with self._lock:
            self._events.clear()


rate_limiter = SlidingWindowRateLimiter()
