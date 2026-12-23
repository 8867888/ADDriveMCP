"""Kernel / MSR / batch-read tools (ID86-ID107 range of the export map).

Only the read-only operations are registered as MCP tools. The matching
write/destructive exports (WriteMsr, WriteMsrEx, WriteKernelMemory,
TerminateProcessByPid, SetProcessSignatureLevel, AntiDebugProcess,
StripSeDebugPrivilege) are bound in driver.py for script use but are
deliberately not exposed to MCP clients by default. SetRoute is covered
by the route parameter of init_driver.
"""

from __future__ import annotations

import ctypes

from . import driver
from . import result
from .tools_memory import _addr, _hex_limited, _make_deadline, _budget_exceeded, MAX_DATA_SIZE

KERNEL_MIN_ADDRESS = 0xFFFF800000000000
MAX_MSRS_PER_CALL = 1
MAX_BATCH_ITEMS = 4096
MAX_BATCH_SIZE = 16 * 1024 * 1024


def _check_msr_index(value) -> int:
    if isinstance(value, bool):
        raise ValueError("msr_index must be an integer")
    index = int(value)
    if not 0 <= index <= 0xFFFFFFFF:
        raise ValueError("msr_index out of 32-bit range")
    return index


def _check_core(value) -> int:
    if isinstance(value, bool):
        raise ValueError("core must be an integer")
    core = int(value)
    if not 0 <= core <= 63:
        raise ValueError("core out of range (group 0, core 0..63)")
    return core


def _check_kernel_address(value) -> int:
    addr = _addr(value)
    if addr < KERNEL_MIN_ADDRESS:
        raise ValueError(
            f"address 0x{addr:X} is below the kernel range (>= 0x{KERNEL_MIN_ADDRESS:X})"
        )
    return addr


def _read_msr(msr_index: int, core: int | None = None) -> int:
    """Read one MSR; returns its value. Raises ValueError/OSError-style failures upstream."""
    driver.require_initialized()
    value = ctypes.c_uint64(0)
    if core is None:
        ok = driver.call(driver.ReadMsr, msr_index, ctypes.byref(value))
    else:
        ok = driver.call(driver.ReadMsrEx, core, msr_index, ctypes.byref(value))
    if not ok:
        raise OSError(f"MSR read failed (index 0x{msr_index:X})")
    return int(value.value)


def register(mcp):
    @mcp.tool()
    def read_msr(msr_index: str, core: int = -1) -> str:
        """Read an MSR by index (hex string, e.g. "0x1AD" or "C0010000").

        core=-1 reads on the current core; core 0..63 pins to that core
        (group 0) via ReadMsrEx. Requires driver initialization.
        """
        try:
            address = _addr(msr_index)
            msr = _check_msr_index(address)
            pinned = None if (isinstance(core, bool) or int(core) < 0) else _check_core(core)
            if isinstance(core, bool):
                return result.fail("core must be an integer (-1 = current core, 0..63 = pinned)")
            value = _read_msr(msr, pinned)
            return result.ok(
                {
                    "msr_index": f"0x{msr:X}",
                    "core": pinned,
                    "value": value,
                    "value_hex": f"0x{value:016X}",
                }
            )
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def get_kernel_module_base(driver_name: str) -> str:
        """Get the base address of a kernel module/driver by name (case-insensitive)."""
        try:
            if not str(driver_name).strip():
                return result.fail("driver_name is required", code="invalid_argument")
            driver.require_initialized()
            base = driver.call(
                driver.GetKernelModuleBase, str(driver_name).encode("utf-8")
            )
            base = int(base)
            if base == 0:
                return result.fail(
                    "kernel module not found", data={"driver": driver_name}
                )
            return result.ok(
                {"driver": driver_name, "base": f"0x{base:X}", "base_int": base}
            )
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def read_kernel_memory(address: str, size: int) -> str:
        """Read kernel memory. address must be in kernel space (>= 0xFFFF800000000000).
        Hex rendering is capped at 1MB per response with truncated=true."""
        try:
            if size <= 0:
                return result.fail("size must be positive")
            if size > MAX_DATA_SIZE * 16:
                return result.fail(
                    "size out of range", data={"size": size, "max_size": MAX_DATA_SIZE * 16}
                )
            addr = _check_kernel_address(address)
            driver.require_initialized()
            parts = []
            failed_at = None
            offset = 0
            while offset < size:
                chunk = min(size - offset, MAX_DATA_SIZE)
                buf = ctypes.create_string_buffer(chunk)
                ok = driver.call(driver.ReadKernelMemory, addr + offset, buf, chunk)
                if not ok:
                    failed_at = addr + offset
                    break
                parts.append(bytes(buf.raw[:chunk]))
                offset += chunk
            data = b"".join(parts)
            hex_text, truncated = _hex_limited(data)
            payload = {
                "address": f"0x{addr:X}",
                "requested": size,
                "read": len(data),
                "hex": hex_text,
                "hex_bytes_rendered": min(len(data), 0x100000),
                "truncated": truncated,
            }
            if failed_at is not None:
                payload["failed_at"] = f"0x{failed_at:X}"
                return result.fail(
                    "partial kernel read" if data else "kernel read failed", data=payload
                )
            return result.ok(payload)
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def read_memory_batch(
        pid: int,
        addresses: list[str],
        size: int = 8,
        mode: int = 0,
        time_budget_ms: int = 0,
    ) -> str:
        """Batch-read the same number of bytes at many virtual addresses in one driver call.

        addresses is a list of hex address strings (up to 4096); every item
        reads `size` bytes. The driver batches internally and reports a
        per-item status; failed items return ok=false with empty hex.
        time_budget_ms is accepted for interface consistency: the batch is
        submitted as chunked sub-batches of at most 256 items so the budget
        is honoured between sub-batches (0 = unlimited).
        """
        try:
            if not addresses:
                return result.fail("addresses must not be empty")
            if len(addresses) > MAX_BATCH_ITEMS:
                return result.fail(
                    "too many addresses",
                    data={"count": len(addresses), "max_count": MAX_BATCH_ITEMS},
                )
            size = int(size)
            if size <= 0 or size > MAX_DATA_SIZE:
                return result.fail(
                    "size out of range", data={"size": size, "max_size": MAX_DATA_SIZE}
                )
            if len(addresses) * size > MAX_BATCH_SIZE:
                return result.fail(
                    "batch too large (count * size > 16MB)",
                    data={"count": len(addresses), "size": size},
                )
            parsed = [_addr(item) for item in addresses]
            driver.require_initialized()
            deadline = _make_deadline(time_budget_ms)
            items: list[dict] = []
            budget_exceeded = False
            chunk_size = 256
            for start in range(0, len(parsed), chunk_size):
                if start and _budget_exceeded(deadline):
                    budget_exceeded = True
                    break
                group = parsed[start : start + chunk_size]
                buffers = [ctypes.create_string_buffer(size) for _ in group]
                arr_type = driver.MEM_READ_BATCH_ITEM * len(group)
                batch = arr_type()
                for i, (addr, buf) in enumerate(zip(group, buffers)):
                    batch[i].Address = addr
                    batch[i].Buffer = ctypes.cast(buf, ctypes.c_void_p).value
                    batch[i].Size = size
                    batch[i].Status = 0
                driver.call(driver.ReadMemoryBatch, pid, batch, len(group), mode)
                for i, addr in enumerate(group):
                    ok = int(batch[i].Status) == 1
                    data = bytes(buffers[i].raw[:size]) if ok else b""
                    hex_text, _trunc = _hex_limited(data)
                    items.append(
                        {
                            "address": f"0x{addr:X}",
                            "ok": ok,
                            "size": size if ok else 0,
                            "hex": hex_text if ok else "",
                        }
                    )
            return result.ok(
                {
                    "pid": pid,
                    "size": size,
                    "count": len(items),
                    "processed": len(items),
                    "remaining": len(parsed) - len(items),
                    "success": sum(1 for item in items if item["ok"]),
                    "items": items,
                    "time_budget_ms": int(time_budget_ms),
                    "budget_exceeded": budget_exceeded,
                }
            )
        except Exception as exc:
            return result.exception(exc)
