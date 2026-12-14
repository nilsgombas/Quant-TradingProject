"""Measure one historical audit in a fresh Python process and hash its result."""

import argparse
import hashlib
import json
import platform
import sys
from pathlib import Path
from time import perf_counter

from quant_market_maker.historical import audit_lobster


def peak_resident_bytes() -> int:
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class MemoryCounters(ctypes.Structure):
            _fields_ = [
                ("size", wintypes.DWORD),
                ("page_fault_count", wintypes.DWORD),
                ("peak_working_set", ctypes.c_size_t),
                ("working_set", ctypes.c_size_t),
                ("peak_paged_pool", ctypes.c_size_t),
                ("paged_pool", ctypes.c_size_t),
                ("peak_nonpaged_pool", ctypes.c_size_t),
                ("nonpaged_pool", ctypes.c_size_t),
                ("pagefile_usage", ctypes.c_size_t),
                ("peak_pagefile_usage", ctypes.c_size_t),
            ]

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        get_memory = kernel.K32GetProcessMemoryInfo
        get_memory.argtypes = (wintypes.HANDLE, ctypes.POINTER(MemoryCounters), wintypes.DWORD)
        get_memory.restype = wintypes.BOOL
        counters = MemoryCounters()
        counters.size = ctypes.sizeof(counters)
        if not get_memory(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.size):
            raise ctypes.WinError(ctypes.get_last_error())
        return counters.peak_working_set

    if sys.platform in ("linux", "darwin"):
        import resource

        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return peak if sys.platform == "darwin" else peak * 1024

    raise ValueError("peak resident memory is supported on Windows, Linux, and macOS")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("messages", type=Path)
    parser.add_argument("orderbook", type=Path)
    args = parser.parse_args()
    try:
        started = perf_counter()
        result = audit_lobster(args.messages, args.orderbook)
        elapsed = perf_counter() - started
        peak = peak_resident_bytes()
    except (OSError, ValueError) as error:
        parser.error(str(error))
    payload = json.dumps(result, sort_keys=True, separators=(",", ":")).encode("utf-8")
    print(json.dumps({
        "messages": args.messages.name,
        "orderbook": args.orderbook.name,
        "python": platform.python_version(),
        "platform": f"{platform.system()} {platform.machine()}",
        "rows": result["rows"],
        "elapsed_seconds": round(elapsed, 4),
        "peak_resident_bytes": peak,
        "audit_sha256": hashlib.sha256(payload).hexdigest(),
    }, indent=2))


if __name__ == "__main__":
    main()
