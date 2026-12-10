"""Peak memory of N simultaneous argon2id password checks, with and without the MAX_PARALLEL_HASHES cap.

Windows only (reads the process's peak working set with GetProcessMemoryInfo). Not collected by pytest. Run one
mode per process, from backend/:

    python -m app.tests.params_security.argon2_memory_check uncapped 20   # before the cap: ~+1.2 GiB
    python -m app.tests.params_security.argon2_memory_check capped 20     # app code path: ~+65 MiB

Each verification allocates argon2's memory_cost (64 MiB), so the uncapped peak grows with N; the capped one
stays at MAX_PARALLEL_HASHES x 64 MiB minus the one hash made before measuring.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import sys
import threading
import time

from argon2.exceptions import VerifyMismatchError

from app.core import security


class _Counters(ctypes.Structure):  # PROCESS_MEMORY_COUNTERS
    _fields_ = [("cb", wt.DWORD), ("PageFaultCount", wt.DWORD), ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t), ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t), ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t)]


def peak_working_set_mib() -> float:
    k32 = ctypes.WinDLL("kernel32")
    psapi = ctypes.WinDLL("psapi")
    k32.GetCurrentProcess.restype = wt.HANDLE  # a 64-bit pseudo-handle: without restype ctypes truncates it
    psapi.GetProcessMemoryInfo.argtypes = [wt.HANDLE, ctypes.POINTER(_Counters), wt.DWORD]
    psapi.GetProcessMemoryInfo.restype = wt.BOOL
    counters = _Counters()
    counters.cb = ctypes.sizeof(_Counters)
    if not psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
        raise OSError("GetProcessMemoryInfo failed")
    return counters.PeakWorkingSetSize / 2**20


def _uncapped_verify(plain: str, hashed: str) -> bool:
    try:
        return security._ph.verify(hashed, plain)
    except VerifyMismatchError:
        return False


def main(mode: str, n: int) -> None:
    hashed = security.hash_password("right-password")  # one hash first: its 64 MiB is part of the baseline
    base = peak_working_set_mib()
    verify = security.verify_password if mode == "capped" else _uncapped_verify
    barrier = threading.Barrier(n)

    def run() -> None:
        barrier.wait()
        verify("wrong-password", hashed)

    threads = [threading.Thread(target=run) for _ in range(n)]
    t0 = time.perf_counter()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    wall = time.perf_counter() - t0
    print(f"{mode}: {n} simultaneous verifications, peak working set +{peak_working_set_mib() - base:,.0f} MiB "
          f"(baseline {base:,.0f} MiB, MAX_PARALLEL_HASHES={security.MAX_PARALLEL_HASHES}), wall {wall:.2f} s")


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in ("capped", "uncapped"):
        raise SystemExit("usage: python -m app.tests.params_security.argon2_memory_check capped|uncapped [N]")
    main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 20)
