"""Pattern scanning tools."""

from __future__ import annotations

import ctypes

from . import driver
from . import result
from .tools_memory import _addr, _budget_exceeded, _make_deadline


# PatternScan runs the requested range inside the driver while the global
# call lock is held, so an oversized range would stall every other tool.
# ADOIO.h treats start/end as 0 = "main module", which is small enough to
# leave unbounded. Explicit ranges are scanned in segments of this size so
# a time budget can stop the scan between segments and return partial
# results plus the resume address instead of hanging until client timeout.
MAX_SCAN_RANGE = 0x20000000
SCAN_SEGMENT_SIZE = 8 * 1024 * 1024


def _scan_once(pid, pattern_bytes, start, end, rip_offset, max_results):
    """One PatternScan call. Returns (count, [addresses]) or raises ValueError."""
    arr_type = ctypes.c_uint64 * max_results
    results = arr_type()
    count = driver.call(
        driver.PatternScan,
        pid,
        pattern_bytes,
        results,
        max_results,
        start,
        end,
        rip_offset,
    )
    count = int(count)
    if count < 0 or count > max_results:
        raise ValueError(f"pattern scan returned invalid count: {count}")
    return count, [int(results[i]) for i in range(count)]


def _scan_range(pid, pattern, start, end, rip_offset, max_results, time_budget_ms=0):
    """Scan an explicit range in segments under an optional time budget.

    Returns (addresses, scanned_to, segments, budget_exceeded).
    The main-module mode (start/end == 0) cannot be segmented because the
    driver resolves the range internally; it runs as a single call.
    """
    pattern_bytes = pattern.encode("utf-8")
    deadline = _make_deadline(time_budget_ms)
    if start == 0 or end == 0:
        _count, values = _scan_once(pid, pattern_bytes, start, end, rip_offset, max_results)
        return values, end, 1, False
    collected: list[int] = []
    scanned_to = start
    segments = 0
    budget_exceeded = False
    seg_start = start
    while seg_start < end and len(collected) < max_results:
        if segments and _budget_exceeded(deadline):
            budget_exceeded = True
            break
        seg_end = min(end, seg_start + SCAN_SEGMENT_SIZE)
        remaining = max_results - len(collected)
        _count, values = _scan_once(
            pid, pattern_bytes, seg_start, seg_end, rip_offset, remaining
        )
        collected.extend(values)
        segments += 1
        scanned_to = seg_end
        seg_start = seg_end
    return collected, scanned_to, segments, budget_exceeded


def register(mcp):
    @mcp.tool()
    def pattern_scan(
        pid: int,
        pattern: str,
        max_results: int = 32,
        start_address: str = "0",
        end_address: str = "0",
        rip_offset: int = 0,
        time_budget_ms: int = 0,
    ) -> str:
        """Scan process memory for a byte pattern.

        Warning: keep start_address/end_address narrowly scoped. Scanning an
        overly large address range can make the driver appear hung for a long
        time. Prefer scanning one module or small region at a time.
        Supports '?' wildcards and optional RIP offset.
        Explicit ranges are scanned in 8MB segments; with time_budget_ms > 0
        the scan stops between segments once the budget is spent and returns
        the partial results with budget_exceeded=true and scanned_to as the
        resume address (0 = unlimited; not applicable to main-module mode).
        """
        try:
            max_results = min(max(1, max_results), 4096)
            start = _addr(start_address)
            end = _addr(end_address)
            if end and end <= start:
                return result.fail(
                    "end_address must be greater than start_address",
                    data={"start_address": f"0x{start:X}", "end_address": f"0x{end:X}"},
                )
            if end - start > MAX_SCAN_RANGE:
                return result.fail(
                    "scan range too large",
                    data={"range": end - start, "max_range": MAX_SCAN_RANGE},
                )
            driver.require_initialized()
            explicit_range = start != 0 and end != 0
            values, scanned_to, segments, budget_exceeded = _scan_range(
                pid, pattern, start, end, rip_offset, max_results, time_budget_ms
            )
            return result.ok(
                {
                    "pid": pid,
                    "pattern": pattern,
                    "start_address": f"0x{start:X}",
                    "end_address": f"0x{end:X}",
                    "rip_offset": rip_offset,
                    "count": len(values),
                    "results": [f"0x{value:X}" for value in values],
                    "results_int": values,
                    "segments": segments,
                    "scanned_to": f"0x{scanned_to:X}",
                    "time_budget_ms": int(time_budget_ms),
                    "budget_exceeded": budget_exceeded,
                    "budget_applied": explicit_range,
                }
            )
        except Exception as exc:
            return result.exception(exc)
