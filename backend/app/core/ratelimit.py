"""In-memory sliding-window limiter for failed sign-ins (brute-force protection for POST /auth/login).

Each key (``ip:<addr>``, ``email:<address>``) keeps the timestamps of its recent failures. Once a key has
``max_events`` failures inside ``window_s`` seconds, further attempts are refused with 429 until the oldest
counted failure leaves the window; ``retry_after`` returns that wait in whole seconds (the Retry-After
header). State lives in this process only (one container instance) and the number of tracked keys
is bounded, so a spray of random emails cannot grow memory without limit.
"""

from __future__ import annotations

import math
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable

from starlette.requests import Request

from app.core.config import get_settings


class SlidingWindowLimiter:
    """In-memory sliding-window counter per key (bounded number of keys, oldest evicted first)."""
    def __init__(self, max_events: int, window_s: float, max_keys: int = 10_000,
                 clock: Callable[[], float] = time.monotonic) -> None:
        if max_events < 1 or window_s <= 0:
            raise ValueError("max_events must be >= 1 and window_s > 0")
        self.max_events = max_events
        self.window_s = float(window_s)
        self.max_keys = max_keys
        self._clock = clock
        self._events: OrderedDict[str, deque[float]] = OrderedDict()
        self._lock = threading.Lock()

    def _trim(self, key: str, now: float) -> deque[float] | None:
        dq = self._events.get(key)
        if dq is None:
            return None
        while dq and dq[0] <= now - self.window_s:
            dq.popleft()
        if not dq:
            del self._events[key]
            return None
        return dq

    def _wait(self, keys: tuple[str, ...], now: float) -> int:
        wait = 0.0
        for key in keys:
            dq = self._trim(key, now)
            if dq is not None and len(dq) >= self.max_events:
                # the failure that has to leave the window before one more attempt is allowed
                oldest_counted = dq[len(dq) - self.max_events]
                wait = max(wait, oldest_counted + self.window_s - now)
        return max(1, math.ceil(wait)) if wait > 0 else 0

    def _record(self, keys: tuple[str, ...], now: float) -> None:
        for key in keys:
            dq = self._trim(key, now)
            if dq is None:
                dq = self._events[key] = deque(maxlen=self.max_events * 2)
            dq.append(now)
            self._events.move_to_end(key)
        while len(self._events) > self.max_keys:  # bounded memory: drop the least recently failed key
            self._events.popitem(last=False)

    def retry_after(self, *keys: str) -> int:
        """Seconds until every key is below the limit again (0 = allowed now)."""
        now = self._clock()
        with self._lock:
            return self._wait(keys, now)

    def acquire(self, *keys: str) -> tuple[int, float | None]:
        """Atomic check-and-count for one attempt. Blocked: (retry_after, None) and nothing is recorded.
        Allowed: (0, stamp) after recording the attempt for every key; it counts as a failure unless
        undo(stamp, ...) removes it. Counting before the slow password check closes the check-then-act race in
        which a burst of parallel requests all passed a separate check before the first failure was recorded."""
        now = self._clock()
        with self._lock:
            wait = self._wait(keys, now)
            if wait:
                return wait, None
            self._record(keys, now)
            return 0, now

    def undo(self, stamp: float, *keys: str) -> None:
        """Remove one attempt recorded by acquire(): it was not a failure (e.g. the password was right)."""
        with self._lock:
            for key in keys:
                dq = self._events.get(key)
                if dq is not None and stamp in dq:
                    dq.remove(stamp)
                    if not dq:
                        del self._events[key]

    def hit(self, *keys: str) -> None:
        """Record one failure for each key."""
        now = self._clock()
        with self._lock:
            self._record(keys, now)

    def reset(self, *keys: str) -> None:
        with self._lock:
            for key in keys:
                self._events.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._events.clear()

    def __len__(self) -> int:
        return len(self._events)


_login_limiter: SlidingWindowLimiter | None = None
_copilot_limiter: SlidingWindowLimiter | None = None
COPILOT_MAX_QUESTIONS = 30  # per user and minute: every question writes a log row and may call the LLM
COPILOT_WINDOW_SECONDS = 60


def login_limiter() -> SlidingWindowLimiter:
    """The process-wide limiter for failed sign-ins (limits from Settings)."""
    global _login_limiter
    if _login_limiter is None:
        st = get_settings()
        _login_limiter = SlidingWindowLimiter(st.login_max_failures, st.login_window_seconds)
    return _login_limiter


def copilot_limiter() -> SlidingWindowLimiter:
    """The process-wide limiter for copilot questions (per user)."""
    global _copilot_limiter
    if _copilot_limiter is None:
        _copilot_limiter = SlidingWindowLimiter(COPILOT_MAX_QUESTIONS, COPILOT_WINDOW_SECONDS)
    return _copilot_limiter


def client_ip(request: Request) -> str:
    """The caller's address. With FORWARDED_FOR_HOPS=n (n trusted proxies in front of the app) it is the n-th
    address from the right of X-Forwarded-For, i.e. the one our own proxy appended (client-supplied entries
    on the left cannot spoof it); otherwise the socket peer. Several X-Forwarded-For header lines form one list
    in order (RFC 9110 5.3): reading only the first line would let a client's own line win over the line a
    proxy appended."""
    hops = get_settings().forwarded_for_hops
    if hops > 0:
        chain = ",".join(request.headers.getlist("x-forwarded-for"))
        parts = [p.strip() for p in chain.split(",") if p.strip()]
        if len(parts) >= hops:
            return parts[-hops]
    return request.client.host if request.client else "unknown"
