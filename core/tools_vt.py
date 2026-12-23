"""VT/VMX-root memory tools - ADDriver V8.0."""

from __future__ import annotations

import ctypes

from . import driver
from . import result
from .tools_memory import (
    MAX_DATA_SIZE,
    MAX_REGION_SIZE,
    MAX_RENDER_BYTES,
    _addr,
    _hex,
    _hex_limited,
    _parse_hex,
)


def _read_physical_chunked(address: int, size: int) -> tuple[bytes, int | None]:
    parts = []
    offset = 0
    while offset < size:
        chunk = min(size - offset, MAX_DATA_SIZE)
        buf = ctypes.create_string_buffer(chunk)
        ok = driver.call(driver.VtReadPhysicalMemory, address + offset, buf, chunk)
        if not ok:
            return b"".join(parts), address + offset
        parts.append(bytes(buf.raw[:chunk]))
        offset += chunk
    return b"".join(parts), None


def _write_physical_chunked(address: int, data: bytes) -> tuple[int, int | None]:
    offset = 0
    while offset < len(data):
        chunk = min(len(data) - offset, MAX_DATA_SIZE)
        part = data[offset : offset + chunk]
        buf = ctypes.create_string_buffer(part, len(part))
        ok = driver.call(driver.VtWritePhysicalMemory, address + offset, buf, len(part))
        if not ok:
            return offset, address + offset
        offset += chunk
    return offset, None


def register(mcp):
    @mcp.tool()
    def vt_init(stealth_mode: int = 0) -> str:
        """Initialize VT. stealth_mode: 1=simulate VT off, 0=normal. Returns 1 on success."""
        try:
            ret = driver.call(driver.VtInit, stealth_mode)
            if ret != 1:
                return result.fail("vt init failed", code=ret)
            return result.ok({"initialized": True, "stealth_mode": stealth_mode})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def vt_shutdown() -> str:
        """Shutdown VT. Returns 1 on success."""
        try:
            ret = driver.call(driver.VtShutdown)
            if ret != 1:
                return result.fail("vt shutdown failed", code=ret)
            return result.ok({"shutdown": True})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def vt_status() -> str:
        """Query VT status. Returns number of virtualized cores, 0=inactive."""
        try:
            cores = driver.call(driver.VtStatus)
            return result.ok({"active_cores": int(cores), "active": cores > 0})
        except Exception as exc:
            return result.exception(exc)

    # ---- VT Memory ----

    @mcp.tool()
    def vt_read_memory(pid: int, va: str, size: int) -> str:
        """Read process memory via VT (VMX-root)."""
        try:
            driver.require_initialized()
            if size <= 0 or size > MAX_DATA_SIZE:
                return result.fail("size out of range", data={"size": size, "max_size": MAX_DATA_SIZE})
            va_int = _addr(va)
            buf = ctypes.create_string_buffer(size)
            ok = driver.call(driver.VtReadMemory, pid, va_int, buf, size)
            if not ok:
                return result.fail("vt read failed", data={"pid": pid, "va": f"0x{va_int:X}"})
            data = bytes(buf.raw[:size])
            return result.ok({"pid": pid, "va": f"0x{va_int:X}", "size": size, "hex": _hex(data)})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def vt_write_memory(pid: int, va: str, hex_data: str) -> str:
        """Write process memory via VT (VMX-root)."""
        try:
            driver.require_initialized()
            va_int = _addr(va)
            data = _parse_hex(hex_data)
            if not data or len(data) > MAX_DATA_SIZE:
                return result.fail("data size out of range", data={"size": len(data), "max_size": MAX_DATA_SIZE})
            buf = ctypes.create_string_buffer(data, len(data))
            ok = driver.call(driver.VtWriteMemory, pid, va_int, buf, len(data))
            if not ok:
                return result.fail("vt write failed", data={"pid": pid, "va": f"0x{va_int:X}"})
            return result.ok({"pid": pid, "va": f"0x{va_int:X}", "written": len(data)})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def vt_read_physical_memory(address: str, size: int) -> str:
        """Read physical memory through VMX-root only. Requires active VT; no Ring-0 fallback. Auto-chunks at the shared-memory limit."""
        try:
            driver.require_initialized()
            if size <= 0:
                return result.fail("size must be positive")
            if size > MAX_REGION_SIZE:
                return result.fail("size out of range", data={"size": size, "max_size": MAX_REGION_SIZE})
            addr = _addr(address)
            data, failed_at = _read_physical_chunked(addr, size)
            hex_text, truncated = _hex_limited(data)
            payload = {
                "address": f"0x{addr:X}",
                "requested": size,
                "read": len(data),
                "hex": hex_text,
                "hex_bytes_rendered": min(len(data), MAX_RENDER_BYTES),
                "truncated": truncated,
                "layer": "VMX-root",
                "r0_fallback": False,
            }
            if failed_at is not None:
                payload["failed_at"] = f"0x{failed_at:X}"
                return result.fail("partial VT physical read" if data else "VT physical read failed", data=payload)
            return result.ok(payload)
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def vt_write_physical_memory(address: str, hex_data: str) -> str:
        """Write physical memory through VMX-root only. Requires active VT; no Ring-0 fallback. Auto-chunks at the shared-memory limit."""
        try:
            driver.require_initialized()
            addr = _addr(address)
            data = _parse_hex(hex_data)
            if not data:
                return result.fail("hex_data must not be empty")
            written, failed_at = _write_physical_chunked(addr, data)
            payload = {
                "address": f"0x{addr:X}",
                "requested": len(data),
                "written": written,
                "layer": "VMX-root",
                "r0_fallback": False,
            }
            if failed_at is not None:
                payload["failed_at"] = f"0x{failed_at:X}"
                return result.fail("partial VT physical write" if written else "VT physical write failed", data=payload)
            return result.ok(payload)
        except Exception as exc:
            return result.exception(exc)

    # ---- VT Module Enumeration ----

    @mcp.tool()
    def vt_enum_modules(pid: int, buf_size_kb: int = 64, entry_size: int = 64) -> str:
        """Enumerate process modules via VT. Returns raw hex buffer.
        entry_size is the bytes per module record used to size the returned buffer;
        ADOIO.h does not define the record layout, so adjust it if the driver returns more per module."""
        try:
            driver.require_initialized()
            buf_size = min(max(buf_size_kb * 1024, 4096), 1024 * 1024)
            entry_size = min(max(1, entry_size), 4096)
            buf = ctypes.create_string_buffer(buf_size)
            count = driver.call(driver.VtEnumModules, pid, buf, buf_size)
            if count == 0:
                return result.fail("vt enum modules failed", data={"pid": pid})
            data = bytes(buf.raw[: min(count * entry_size, buf_size)])
            return result.ok(
                {
                    "pid": pid,
                    "module_count": int(count),
                    "entry_size": entry_size,
                    "truncated": count * entry_size > buf_size,
                    "hex": _hex(data),
                }
            )
        except Exception as exc:
            return result.exception(exc)

    # ---- VT Memory Management ----

    @mcp.tool()
    def vt_free_memory(pid: int, address: str) -> str:
        """Free memory allocated via VT."""
        try:
            driver.require_initialized()
            addr = _addr(address)
            ok = driver.call(driver.VtFreeMemory, pid, addr)
            if not ok:
                return result.fail("vt free memory failed", data={"pid": pid, "address": f"0x{addr:X}"})
            return result.ok({"pid": pid, "address": f"0x{addr:X}"})
        except Exception as exc:
            return result.exception(exc)

    # ---- VT Module ----

    @mcp.tool()
    def vt_get_module_base(pid: int, module_name: str) -> str:
        """Get module base address via VT."""
        try:
            driver.require_initialized()
            addr = driver.call(driver.VtGetModuleBase, pid, module_name.encode("utf-8"))
            if addr == 0:
                return result.fail("module not found", data={"pid": pid, "module": module_name})
            return result.ok({"pid": pid, "module": module_name, "base": f"0x{addr:X}", "base_int": addr})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def vt_alloc_memory(pid: int, size: int, protect: int = 0x04) -> str:
        """Allocate process memory via VT (VtAllocMemory, pairs with vt_free_memory).
        protect defaults to PAGE_READWRITE."""
        try:
            driver.require_initialized()
            if size <= 0 or size > 1024 * 1024 * 1024:
                return result.fail("size out of range", data={"size": size})
            addr = driver.call(driver.VtAllocMemory, pid, size, protect)
            if addr == 0:
                return result.fail("vt alloc memory failed", data={"pid": pid, "size": size, "protect": protect})
            return result.ok({
                "pid": pid,
                "address": f"0x{addr:X}",
                "address_int": addr,
                "size": size,
                "protect": f"0x{protect:X}",
            })
        except Exception as exc:
            return result.exception(exc)
