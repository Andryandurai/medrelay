"""One simulation write at a time: advancing the clock, switching scenarios, resetting and recomputing.

These requests read the simulated date and then write a whole day of stock movements or a full engine run;
two of them in parallel would apply the same day twice. The server runs one worker process, so a process
lock is enough: a second request gets 409 instead of waiting.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import HTTPException

_SIM_WRITE = threading.Lock()
BUSY = "Another simulation step is running. Try again when it finishes."


@contextmanager
def exclusive_sim_write() -> Iterator[None]:
    """Hold the simulation write lock for the block; 409 at once if another request holds it."""
    if not _SIM_WRITE.acquire(blocking=False):
        raise HTTPException(409, BUSY)
    try:
        yield
    finally:
        _SIM_WRITE.release()
