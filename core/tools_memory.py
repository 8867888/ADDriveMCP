"""Process and physical memory tools."""

from __future__ import annotations

import ctypes
import struct
import time

from . import driver
from . import result

MAX_DATA_SIZE = 0x100000 - 64

# Response budget: rendering more than this many raw bytes as hex text makes a
# single response large enough to stall MCP clients, so tools that dump data
# render at most this much and report "truncated": true.
MAX_RENDER_BYTES = 0x100000

# safe_read_region walks the range page by page, so an unbounded size would
# emit millions of segment records. Cap the region itself.
MAX_REGION_SIZE = 16 * 1024 * 1024

# A tiny page_size over a large region would emit one record per byte, so the
# segment count is capped independently of the region size.
MAX_REGION_SEGMENTS = 65536

# Each address in read_memory_multi can return up to 1MB of hex text.
MAX_BATCH_ADDRESSES = 256


def _addr(value) -> int:
    """Parse an address-like input.

    String values follow the project convention: unprefixed values are
    hexadecimal (every address and offset here is hexadecimal), "dec:"
    forces decimal, and a leading '-' is honoured so negative structure
    offsets work.  Numeric values (int / integral float from a JSON
    number) are already plain integers, so they are used as-is in decimal
    instead of being re-parsed as hex text — passing 4096 must mean 4096,
    not 0x4096.  Booleans are rejected (bool is an int subclass in Python,
    and True/False is never a valid address).
    """
    if isinstance(value, bool):
        raise ValueError("boolean is not a valid address")
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not value.is_integer():
            raise ValueError(f"address must be an integer, got float {value!r}")
        return int(value)
    text = str(value).strip()
    if not text:
        raise ValueError("empty address")
    sign = text[0] if text[0] in "-+" else ""
    if sign:
        text = text[1:].strip()
    if text[:4].lower() == "dec:":
        number = int(text[4:], 10)
    elif text[:2].lower() == "0x":
        number = int(text[2:], 16)
    else:
        number = int(text, 16)
    return -number if sign == "-" else number


def _check_mode(mode) -> int:
    """Validate a read/write mode.

    ADOIO.h documents 0=PTE, 1=SAFE(MDL), 2=PHYS.  Other non-negative values
    are forwarded to the DLL unchanged so a newer driver mode keeps working.
    """
    mode = int(mode)
    if mode < 0:
        raise ValueError("mode must be >= 0 (0=PTE 1=SAFE 2=PHYS)")
    return mode


def _parse_offsets(offsets) -> list[int]:
    # Accept the documented comma/semicolon string form, plus a JSON array
    # of numbers/strings or a single numeric offset from MCP clients.
    if offsets is None:
        return []
    if isinstance(offsets, (list, tuple)):
        return [_addr(part) for part in offsets]
    if isinstance(offsets, (int, float)) and not isinstance(offsets, bool):
        return [_addr(offsets)]
    if not str(offsets).strip():
        return []
    normalized = str(offsets).replace(";", ",").replace(" ", ",")
    return [_addr(part) for part in normalized.split(",") if part.strip()]


def _parse_hex(hex_data: str) -> bytes:
    cleaned = hex_data.replace(" ", "").replace("\n", "").replace("\r", "")
    if len(cleaned) % 2:
        raise ValueError("hex_data has odd length")
    return bytes.fromhex(cleaned)


def _make_deadline(time_budget_ms: int = 0) -> float | None:
    """Turn a millisecond budget into a monotonic deadline (None = no budget).

    DLL calls are synchronous ctypes calls and cannot be cancelled safely
    mid-flight, so budgets are enforced *between* chunks/segments: the
    current chunk finishes, then the tool stops and returns what it has
    instead of blocking the client until its own timeout fires.
    """
    if isinstance(time_budget_ms, bool):
        raise ValueError("time_budget_ms must be a non-negative integer")
    budget = int(time_budget_ms)
    if budget < 0:
        raise ValueError("time_budget_ms must be >= 0 (0 = unlimited)")
    if budget == 0:
        return None
    return time.monotonic() + budget / 1000.0


def _budget_exceeded(deadline: float | None) -> bool:
    return deadline is not None and time.monotonic() >= deadline


def _read(pid: int, addr: int, size: int, mode: int = 0) -> tuple[bool, bytes]:
    if size <= 0:
        return False, b""
    driver.require_initialized()
    mode = _check_mode(mode)
    buf = ctypes.create_string_buffer(size)
    ok = driver.call(driver.ReadMemory, pid, addr, buf, size, mode)
    return bool(ok), bytes(buf.raw[:size]) if ok else b""


def _write(pid: int, addr: int, data: bytes, mode: int = 0) -> bool:
    if not data:
        return False
    driver.require_initialized()
    mode = _check_mode(mode)
    buf = ctypes.create_string_buffer(data, len(data))
    return bool(driver.call(driver.WriteMemory, pid, addr, buf, len(data), mode))


def _read_chunked(
    pid: int, addr: int, size: int, mode: int = 0, deadline: float | None = None
) -> tuple[bytes, int | None]:
    if size <= 0:
        return b"", addr
    parts = []
    offset = 0
    while offset < size:
        if offset and _budget_exceeded(deadline):
            return b"".join(parts), addr + offset
        chunk = min(size - offset, MAX_DATA_SIZE)
        ok, data = _read(pid, addr + offset, chunk, mode)
        if not ok:
            return b"".join(parts), addr + offset
        parts.append(data)
        offset += chunk
    return b"".join(parts), None


def _write_chunked(pid: int, addr: int, data: bytes, mode: int = 0) -> tuple[int, int | None]:
    offset = 0
    while offset < len(data):
        chunk = min(len(data) - offset, MAX_DATA_SIZE)
        if not _write(pid, addr + offset, data[offset : offset + chunk], mode):
            return offset, addr + offset
        offset += chunk
    return offset, None


def _read_physical(addr: int, size: int) -> tuple[bool, bytes]:
    if size <= 0:
        return False, b""
    driver.require_initialized()
    buf = ctypes.create_string_buffer(size)
    ok = driver.call(driver.ReadPhysicalMemory, addr, buf, size)
    return bool(ok), bytes(buf.raw[:size]) if ok else b""


def _write_physical(addr: int, data: bytes) -> bool:
    if not data:
        return False
    driver.require_initialized()
    buf = ctypes.create_string_buffer(data, len(data))
    return bool(driver.call(driver.WritePhysicalMemory, addr, buf, len(data)))


def _read_physical_chunked(
    addr: int, size: int, deadline: float | None = None
) -> tuple[bytes, int | None]:
    if size <= 0:
        return b"", addr
    parts = []
    offset = 0
    while offset < size:
        if offset and _budget_exceeded(deadline):
            return b"".join(parts), addr + offset
        chunk = min(size - offset, MAX_DATA_SIZE)
        ok, data = _read_physical(addr + offset, chunk)
        if not ok:
            return b"".join(parts), addr + offset
        parts.append(data)
        offset += chunk
    return b"".join(parts), None


def _write_physical_chunked(addr: int, data: bytes) -> tuple[int, int | None]:
    offset = 0
    while offset < len(data):
        chunk = min(len(data) - offset, MAX_DATA_SIZE)
        if not _write_physical(addr + offset, data[offset : offset + chunk]):
            return offset, addr + offset
        offset += chunk
    return offset, None


def _hex(data: bytes) -> str:
    return data.hex(" ").upper()


def _hex_limited(data: bytes) -> tuple[str, bool]:
    """Render hex text within the response budget and report truncation."""
    if len(data) <= MAX_RENDER_BYTES:
        return _hex(data), False
    return _hex(data[:MAX_RENDER_BYTES]), True


def _number_response(addr: int, data: bytes, signed: bool = False) -> dict:
    value = int.from_bytes(data, "little", signed=signed)
    unsigned_value = int.from_bytes(data, "little", signed=False)
    return {
        "address": f"0x{addr:X}",
        "size": len(data),
        "value": value,
        "hex_value": f"0x{unsigned_value:X}",
        "bytes": _hex(data),
    }


def _read_number(pid: int, address: str, size: int, signed: bool, mode: int) -> str:
    try:
        addr = _addr(address)
        ok, data = _read(pid, addr, size, mode)
        if not ok:
            return result.fail("read failed", data={"pid": pid, "address": f"0x{addr:X}"})
        return result.ok(_number_response(addr, data, signed=signed))
    except Exception as exc:
        return result.exception(exc)


def _write_number(pid: int, address: str, value: int, size: int, signed: bool, mode: int) -> str:
    try:
        addr = _addr(address)
        data = int(value).to_bytes(size, "little", signed=signed)
        if not _write(pid, addr, data, mode):
            return result.fail("write failed", data={"pid": pid, "address": f"0x{addr:X}"})
        return result.ok({"pid": pid, "address": f"0x{addr:X}", "size": size, "bytes": _hex(data)})
    except Exception as exc:
        return result.exception(exc)


def _decode_until_null(data: bytes, encoding: str, unit: int = 1) -> str:
    end = len(data)
    if unit == 2:
        for i in range(0, len(data) - 1, 2):
            if data[i] == 0 and data[i + 1] == 0:
                end = i
                break
    else:
        pos = data.find(b"\x00")
        if pos >= 0:
            end = pos
    return data[:end].decode(encoding, errors="replace")


def _hexdump_lines(base: int, data: bytes, width: int = 16) -> list[str]:
    lines = []
    width = max(1, min(width, 64))
    for offset in range(0, len(data), width):
        chunk = data[offset : offset + width]
        hex_part = " ".join(f"{b:02X}" for b in chunk)
        ascii_part = "".join(chr(b) if 32 <= b <= 126 else "." for b in chunk)
        lines.append(f"{base + offset:016X}  {hex_part:<{width * 3}} {ascii_part}")
    return lines


TYPE_SIZES: dict[str, int] = {
    "int8": 1,
    "uint8": 1,
    "int16": 2,
    "uint16": 2,
    "int32": 4,
    "uint32": 4,
    "int64": 8,
    "uint64": 8,
    "float": 4,
    "double": 8,
}


def _read_typed_value(pid: int, addr: int, value_type: str, max_length: int, mode: int) -> dict:
    """Read memory at addr and parse according to value_type.
    Returns a dict suitable for merging into the response payload."""
    vt = value_type.strip()

    if vt in TYPE_SIZES:
        size = TYPE_SIZES[vt]
        ok, data = _read(pid, addr, size, mode)
        if not ok:
            return {"value": None, "value_hex": "", "error": "read failed", "size": size}
        result_dict = {
            "value_hex": _hex(data),
            "size": size,
        }
        if vt == "float":
            result_dict["value"] = struct.unpack("<f", data)[0]
        elif vt == "double":
            result_dict["value"] = struct.unpack("<d", data)[0]
        elif vt.startswith("uint"):
            result_dict["value"] = int.from_bytes(data, "little", signed=False)
        else:
            result_dict["value"] = int.from_bytes(data, "little", signed=True)
        return result_dict

    if vt in ("string", "utf8", "ascii"):
        max_len = min(max(1, max_length), MAX_DATA_SIZE)
        ok, data = _read(pid, addr, max_len, mode)
        if not ok:
            return {"value": None, "value_hex": "", "text": "", "error": "read failed", "size": max_len}
        encoding = "utf-8" if vt != "ascii" else "ascii"
        text = _decode_until_null(data, encoding)
        return {
            "value": text,
            "text": text,
            "value_hex": _hex(data[: min(len(data), len(text.encode(encoding, errors="replace")) + 1)]),
            "size": len(data),
        }

    if vt == "utf16":
        max_chars = min(max(1, max_length), MAX_DATA_SIZE // 2)
        ok, data = _read(pid, addr, max_chars * 2, mode)
        if not ok:
            return {"value": None, "value_hex": "", "text": "", "error": "read failed", "size": max_chars * 2}
        text = _decode_until_null(data, "utf-16-le", 2)
        return {
            "value": text,
            "text": text,
            "value_hex": _hex(data[: min(len(data), (len(text) + 1) * 2)]),
            "size": len(data),
        }

    # Default: "hex" — read 8 bytes, treat as u64
    size = min(max(1, max_length), 8)
    ok, data = _read(pid, addr, size, mode)
    if not ok:
        return {"value": None, "value_hex": "", "error": "read failed", "size": size}
    return {
        "value": int.from_bytes(data, "little", signed=False),
        "value_hex": _hex(data),
        "value_u64": int.from_bytes(data[:8].ljust(8, b"\x00"), "little", signed=False),
        "size": size,
    }


def register(mcp):
    @mcp.tool()
    def read_memory_bytes(pid: int, address: str, size: int, mode: int = 0, time_budget_ms: int = 0) -> str:
        """Read process memory bytes. address accepts hex (unprefixed is hex, use 'dec:' for decimal).
        mode: 0=PTE 1=SAFE 2=PHYS. Hex rendering is capped at 1MB per response with truncated=true.
        time_budget_ms > 0 stops between 1MB chunks once the budget is spent and returns the partial
        read with budget_exceeded=true instead of blocking the client (0 = unlimited)."""
        try:
            if size <= 0:
                return result.fail("size must be positive")
            if size > MAX_REGION_SIZE:
                return result.fail("size out of range", data={"size": size, "max_size": MAX_REGION_SIZE})
            addr = _addr(address)
            deadline = _make_deadline(time_budget_ms)
            data, failed_at = _read_chunked(pid, addr, size, mode, deadline)
            hex_text, truncated = _hex_limited(data)
            payload = {
                "pid": pid,
                "address": f"0x{addr:X}",
                "requested": size,
                "read": len(data),
                "hex": hex_text,
                "hex_bytes_rendered": min(len(data), MAX_RENDER_BYTES),
                "truncated": truncated,
                "time_budget_ms": int(time_budget_ms),
                "budget_exceeded": failed_at is not None and _budget_exceeded(deadline),
            }
            if failed_at is not None:
                payload["failed_at"] = f"0x{failed_at:X}"
                return result.fail("partial read" if data else "read failed", data=payload)
            return result.ok(payload)
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def read_memory_int(pid: int, address: str, mode: int = 0) -> str:
        """Read 4-byte signed integer from process memory."""
        return _read_number(pid, address, 4, True, mode)

    @mcp.tool()
    def read_memory_int64(pid: int, address: str, mode: int = 0) -> str:
        """Read 8-byte unsigned integer from process memory. Kept unsigned for pointer compatibility."""
        return _read_number(pid, address, 8, False, mode)

    @mcp.tool()
    def read_memory_float(pid: int, address: str, mode: int = 0) -> str:
        """Read float from process memory."""
        try:
            addr = _addr(address)
            ok, data = _read(pid, addr, 4, mode)
            if not ok:
                return result.fail("read failed", data={"pid": pid, "address": f"0x{addr:X}"})
            value = struct.unpack("<f", data)[0]
            return result.ok({"pid": pid, "address": f"0x{addr:X}", "value": value, "bytes": _hex(data)})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def read_double(pid: int, address: str, mode: int = 0) -> str:
        """Read double from process memory."""
        try:
            addr = _addr(address)
            ok, data = _read(pid, addr, 8, mode)
            if not ok:
                return result.fail("read failed", data={"pid": pid, "address": f"0x{addr:X}"})
            value = struct.unpack("<d", data)[0]
            return result.ok({"pid": pid, "address": f"0x{addr:X}", "value": value, "bytes": _hex(data)})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def read_u8(pid: int, address: str, mode: int = 0) -> str:
        """Read unsigned 8-bit integer."""
        return _read_number(pid, address, 1, False, mode)

    @mcp.tool()
    def read_u16(pid: int, address: str, mode: int = 0) -> str:
        """Read unsigned 16-bit integer."""
        return _read_number(pid, address, 2, False, mode)

    @mcp.tool()
    def read_u32(pid: int, address: str, mode: int = 0) -> str:
        """Read unsigned 32-bit integer."""
        return _read_number(pid, address, 4, False, mode)

    @mcp.tool()
    def read_u64(pid: int, address: str, mode: int = 0) -> str:
        """Read unsigned 64-bit integer."""
        return _read_number(pid, address, 8, False, mode)

    @mcp.tool()
    def read_i8(pid: int, address: str, mode: int = 0) -> str:
        """Read signed 8-bit integer."""
        return _read_number(pid, address, 1, True, mode)

    @mcp.tool()
    def read_i16(pid: int, address: str, mode: int = 0) -> str:
        """Read signed 16-bit integer."""
        return _read_number(pid, address, 2, True, mode)

    @mcp.tool()
    def read_i32(pid: int, address: str, mode: int = 0) -> str:
        """Read signed 32-bit integer."""
        return _read_number(pid, address, 4, True, mode)

    @mcp.tool()
    def read_i64(pid: int, address: str, mode: int = 0) -> str:
        """Read signed 64-bit integer."""
        return _read_number(pid, address, 8, True, mode)

    @mcp.tool()
    def read_memory_string(pid: int, address: str, length: int = 256, mode: int = 0) -> str:
        """Read UTF-8 string from process memory. length is the maximum byte count."""
        return read_utf8_string(pid, address, max_bytes=length, mode=mode)

    @mcp.tool()
    def read_ascii_string(pid: int, address: str, max_bytes: int = 256, mode: int = 0) -> str:
        """Read ASCII string from process memory."""
        try:
            max_bytes = min(max(1, max_bytes), MAX_DATA_SIZE)
            addr = _addr(address)
            ok, data = _read(pid, addr, max_bytes, mode)
            if not ok:
                return result.fail("read failed", data={"pid": pid, "address": f"0x{addr:X}"})
            return result.ok({"pid": pid, "address": f"0x{addr:X}", "text": _decode_until_null(data, "ascii")})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def read_utf8_string(pid: int, address: str, max_bytes: int = 256, mode: int = 0) -> str:
        """Read UTF-8 string from process memory."""
        try:
            max_bytes = min(max(1, max_bytes), MAX_DATA_SIZE)
            addr = _addr(address)
            ok, data = _read(pid, addr, max_bytes, mode)
            if not ok:
                return result.fail("read failed", data={"pid": pid, "address": f"0x{addr:X}"})
            return result.ok({"pid": pid, "address": f"0x{addr:X}", "text": _decode_until_null(data, "utf-8")})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def read_utf16_string(pid: int, address: str, max_chars: int = 256, mode: int = 0) -> str:
        """Read UTF-16LE string from process memory."""
        try:
            max_chars = min(max(1, max_chars), MAX_DATA_SIZE // 2)
            addr = _addr(address)
            ok, data = _read(pid, addr, max_chars * 2, mode)
            if not ok:
                return result.fail("read failed", data={"pid": pid, "address": f"0x{addr:X}"})
            return result.ok({"pid": pid, "address": f"0x{addr:X}", "text": _decode_until_null(data, "utf-16-le", 2)})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def write_memory_bytes(pid: int, address: str, hex_data: str, mode: int = 0) -> str:
        """Write hex bytes to process memory. hex_data format: '90 90' or '9090'."""
        try:
            addr = _addr(address)
            data = _parse_hex(hex_data)
            if not data:
                return result.fail("hex_data must not be empty")
            written, failed_at = _write_chunked(pid, addr, data, mode)
            payload = {"pid": pid, "address": f"0x{addr:X}", "requested": len(data), "written": written}
            if failed_at is not None:
                payload["failed_at"] = f"0x{failed_at:X}"
                return result.fail("partial write" if written else "write failed", data=payload)
            return result.ok(payload)
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def write_memory_int(pid: int, address: str, value: int, mode: int = 0) -> str:
        """Write 4-byte signed integer to process memory."""
        return _write_number(pid, address, value, 4, True, mode)

    @mcp.tool()
    def write_memory_int64(pid: int, address: str, value: int, mode: int = 0) -> str:
        """Write 8-byte unsigned integer to process memory. Kept unsigned for pointer compatibility."""
        return _write_number(pid, address, value, 8, False, mode)

    @mcp.tool()
    def write_memory_float(pid: int, address: str, value: float, mode: int = 0) -> str:
        """Write float to process memory."""
        try:
            addr = _addr(address)
            data = struct.pack("<f", value)
            if not _write(pid, addr, data, mode):
                return result.fail("write failed", data={"pid": pid, "address": f"0x{addr:X}"})
            return result.ok({"pid": pid, "address": f"0x{addr:X}", "value": value, "bytes": _hex(data)})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def write_double(pid: int, address: str, value: float, mode: int = 0) -> str:
        """Write double to process memory."""
        try:
            addr = _addr(address)
            data = struct.pack("<d", value)
            if not _write(pid, addr, data, mode):
                return result.fail("write failed", data={"pid": pid, "address": f"0x{addr:X}"})
            return result.ok({"pid": pid, "address": f"0x{addr:X}", "value": value, "bytes": _hex(data)})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def write_u8(pid: int, address: str, value: int, mode: int = 0) -> str:
        """Write unsigned 8-bit integer."""
        return _write_number(pid, address, value, 1, False, mode)

    @mcp.tool()
    def write_u16(pid: int, address: str, value: int, mode: int = 0) -> str:
        """Write unsigned 16-bit integer."""
        return _write_number(pid, address, value, 2, False, mode)

    @mcp.tool()
    def write_u32(pid: int, address: str, value: int, mode: int = 0) -> str:
        """Write unsigned 32-bit integer."""
        return _write_number(pid, address, value, 4, False, mode)

    @mcp.tool()
    def write_u64(pid: int, address: str, value: int, mode: int = 0) -> str:
        """Write unsigned 64-bit integer."""
        return _write_number(pid, address, value, 8, False, mode)

    @mcp.tool()
    def write_i8(pid: int, address: str, value: int, mode: int = 0) -> str:
        """Write signed 8-bit integer."""
        return _write_number(pid, address, value, 1, True, mode)

    @mcp.tool()
    def write_i16(pid: int, address: str, value: int, mode: int = 0) -> str:
        """Write signed 16-bit integer."""
        return _write_number(pid, address, value, 2, True, mode)

    @mcp.tool()
    def write_i32(pid: int, address: str, value: int, mode: int = 0) -> str:
        """Write signed 32-bit integer."""
        return _write_number(pid, address, value, 4, True, mode)

    @mcp.tool()
    def write_i64(pid: int, address: str, value: int, mode: int = 0) -> str:
        """Write signed 64-bit integer."""
        return _write_number(pid, address, value, 8, True, mode)

    @mcp.tool()
    def read_pointer_chain(
        pid: int,
        base_address: str,
        offsets: str,
        value_type: str = "hex",
        max_length: int = 256,
        mode: int = 0,
    ) -> str:
        """Resolve a multi-level pointer chain and read typed value at the end.
        Pointers are read as 8-byte values, so this targets 64-bit processes.
        offsets example: '0x10,0x28,0x8' — each offset is added to the previous pointer value.
        Negative offsets are accepted, e.g. '-0x18'.
        value_type options:
          'hex'     -> raw hex + u64 (default)
          'int8'    -> signed 1-byte
          'uint8'   -> unsigned 1-byte
          'int16'   -> signed 2-byte (little-endian)
          'uint16'  -> unsigned 2-byte
          'int32'   -> signed 4-byte
          'uint32'  -> unsigned 4-byte
          'int64'   -> signed 8-byte
          'uint64'  -> unsigned 8-byte
          'float'   -> 4-byte IEEE 754 float
          'double'  -> 8-byte IEEE 754 double
          'string'  -> null-terminated UTF-8 (max_length controls max bytes)
          'utf16'   -> null-terminated UTF-16LE
        """
        try:
            base = _addr(base_address)
            parsed_offsets = _parse_offsets(offsets)
            current = base
            steps = []
            for offset in parsed_offsets[:-1]:
                pointer_address = current + offset
                ok, data = _read(pid, pointer_address, 8, mode)
                if not ok:
                    return result.fail(
                        "pointer read failed",
                        data={"failed_at": f"0x{pointer_address:X}", "steps": steps},
                    )
                next_value = int.from_bytes(data, "little", signed=False)
                steps.append(
                    {
                        "address": f"0x{pointer_address:X}",
                        "value": f"0x{next_value:X}",
                        "offset": f"0x{offset:X}",
                    }
                )
                current = next_value
            final_offset = parsed_offsets[-1] if parsed_offsets else 0
            final_address = current + final_offset

            vt = value_type.lower().strip()
            typed_result = _read_typed_value(pid, final_address, vt, max_length, mode)

            payload = {
                "pid": pid,
                "base": f"0x{base:X}",
                "offsets": [f"0x{x:X}" for x in parsed_offsets],
                "steps": steps,
                "final_address": f"0x{final_address:X}",
                "final_address_int": final_address,
                "value_type": vt,
                **typed_result,
            }
            if typed_result.get("error"):
                return result.fail("value read failed", data=payload)
            return result.ok(payload)
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def resolve_address(pid: int, base_address: str, offsets: str, mode: int = 0) -> str:
        """Resolve a multi-level pointer chain to the final address (without reading memory).
        Useful as an intermediate step before using type-specific read tools.
        offsets example: '0x10,0x28,0x8'."""
        try:
            base = _addr(base_address)
            parsed_offsets = _parse_offsets(offsets)
            if not parsed_offsets:
                return result.fail("offsets must not be empty")
            current = base
            steps = []
            final_address = 0
            for index, offset in enumerate(parsed_offsets):
                pointer_address = current + offset
                if index == len(parsed_offsets) - 1:
                    final_address = pointer_address
                    steps.append(
                        {
                            "address": f"0x{pointer_address:X}",
                            "offset": f"0x{offset:X}",
                            "final": True,
                        }
                    )
                    break
                ok, data = _read(pid, pointer_address, 8, mode)
                if not ok:
                    return result.fail(
                        "pointer read failed",
                        data={"failed_at": f"0x{pointer_address:X}", "steps": steps},
                    )
                next_value = int.from_bytes(data, "little", signed=False)
                steps.append(
                    {
                        "address": f"0x{pointer_address:X}",
                        "value": f"0x{next_value:X}",
                        "offset": f"0x{offset:X}",
                    }
                )
                current = next_value
            return result.ok(
                {
                    "pid": pid,
                    "base": f"0x{base:X}",
                    "offsets": [f"0x{x:X}" for x in parsed_offsets],
                    "steps": steps,
                    "final_address": f"0x{final_address:X}",
                    "final_address_int": final_address,
                }
            )
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def hexdump_memory(pid: int, address: str, size: int, mode: int = 0, width: int = 16) -> str:
        """Read memory and return hexdump lines. Rendering is capped at 1MB with truncated=true."""
        try:
            if size <= 0:
                return result.fail("size must be positive")
            if size > MAX_REGION_SIZE:
                return result.fail("size out of range", data={"size": size, "max_size": MAX_REGION_SIZE})
            addr = _addr(address)
            data, failed_at = _read_chunked(pid, addr, size, mode)
            rendered = data[:MAX_RENDER_BYTES]
            payload = {
                "pid": pid,
                "address": f"0x{addr:X}",
                "requested": size,
                "read": len(data),
                "lines": _hexdump_lines(addr, rendered, width),
                "hex_bytes_rendered": len(rendered),
                "truncated": len(rendered) < len(data),
            }
            if failed_at is not None:
                payload["failed_at"] = f"0x{failed_at:X}"
                return result.fail("partial hexdump" if data else "read failed", data=payload)
            return result.ok(payload)
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def safe_read_region(pid: int, address: str, size: int, page_size: int = 4096, mode: int = 0, include_data: bool = False, time_budget_ms: int = 0) -> str:
        """Read a region by pages and report failed pages without aborting the whole read.
        size is capped at 16MB; include_data is capped at 1MB to keep the response bounded.
        time_budget_ms > 0 stops between pages once spent, returning the segments read so far
        with budget_exceeded=true (0 = unlimited)."""
        try:
            if size <= 0:
                return result.fail("size must be positive")
            if size > MAX_REGION_SIZE:
                return result.fail("size out of range", data={"size": size, "max_size": MAX_REGION_SIZE})
            if include_data and size > MAX_RENDER_BYTES:
                return result.fail(
                    "include_data requires size <= 1MB",
                    data={"size": size, "max_size": MAX_RENDER_BYTES},
                )
            addr = _addr(address)
            page_size = min(max(1, page_size), MAX_DATA_SIZE)
            segment_count = (size + page_size - 1) // page_size
            if segment_count > MAX_REGION_SEGMENTS:
                return result.fail(
                    "too many segments; increase page_size or reduce size",
                    data={
                        "segments": segment_count,
                        "max_segments": MAX_REGION_SEGMENTS,
                        "page_size": page_size,
                    },
                )
            deadline = _make_deadline(time_budget_ms)
            segments = []
            total_read = 0
            budget_exceeded = False
            for offset in range(0, size, page_size):
                if offset and _budget_exceeded(deadline):
                    budget_exceeded = True
                    break
                chunk = min(page_size, size - offset)
                cur = addr + offset
                ok, data = _read(pid, cur, chunk, mode)
                item = {"address": f"0x{cur:X}", "size": chunk, "ok": bool(ok)}
                if ok:
                    total_read += len(data)
                    if include_data:
                        item["hex"] = _hex(data)
                segments.append(item)
            return result.ok({"pid": pid, "address": f"0x{addr:X}", "requested": size, "read": total_read, "segments": segments, "time_budget_ms": int(time_budget_ms), "budget_exceeded": budget_exceeded})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def get_module_address(pid: int, module_name: str) -> str:
        """Get base address of a module in process."""
        try:
            addr = driver.call(driver.GetModuleAddress, pid, module_name.encode("utf-8"))
            if addr == 0:
                return result.fail("module not found", data={"pid": pid, "module": module_name})
            return result.ok({"pid": pid, "module": module_name, "base": f"0x{addr:X}", "base_int": addr})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def get_main_module_base(pid: int) -> str:
        """Get main module base address of process."""
        try:
            addr = driver.call(driver.GetMainModuleBase, pid)
            if addr == 0:
                return result.fail("failed", data={"pid": pid})
            return result.ok({"pid": pid, "base": f"0x{addr:X}", "base_int": addr})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def read_memory_multi(pid: int, addresses: str, size: int = 4, mode: int = 0, time_budget_ms: int = 0) -> str:
        """Batch read multiple addresses. addresses: comma-separated hex values.
        time_budget_ms > 0 stops between addresses once spent, returning the items read so far
        with budget_exceeded=true (0 = unlimited)."""
        try:
            size = min(max(1, size), MAX_DATA_SIZE)
            address_list = [item for item in addresses.split(",") if item.strip()]
            if not address_list:
                return result.fail("addresses must not be empty")
            if len(address_list) > MAX_BATCH_ADDRESSES:
                return result.fail(
                    "too many addresses",
                    data={"count": len(address_list), "max_count": MAX_BATCH_ADDRESSES},
                )
            deadline = _make_deadline(time_budget_ms)
            items = []
            budget_exceeded = False
            for item in address_list:
                if items and _budget_exceeded(deadline):
                    budget_exceeded = True
                    break
                addr = _addr(item)
                ok, data = _read(pid, addr, size, mode)
                items.append({"address": f"0x{addr:X}", "ok": bool(ok), "hex": _hex(data) if ok else ""})
            return result.ok({"pid": pid, "size": size, "items": items, "processed": len(items), "remaining": len(address_list) - len(items), "time_budget_ms": int(time_budget_ms), "budget_exceeded": budget_exceeded})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def read_physical_memory(address: str, size: int, time_budget_ms: int = 0) -> str:
        """Read physical memory bytes. Auto-chunks when size is larger than 1MB.
        Hex rendering is capped at 1MB per response with truncated=true.
        time_budget_ms > 0 stops between chunks once spent and returns the partial
        read with budget_exceeded=true (0 = unlimited)."""
        try:
            if size <= 0:
                return result.fail("size must be positive")
            if size > MAX_REGION_SIZE:
                return result.fail("size out of range", data={"size": size, "max_size": MAX_REGION_SIZE})
            addr = _addr(address)
            deadline = _make_deadline(time_budget_ms)
            data, failed_at = _read_physical_chunked(addr, size, deadline)
            hex_text, truncated = _hex_limited(data)
            payload = {
                "address": f"0x{addr:X}",
                "requested": size,
                "read": len(data),
                "hex": hex_text,
                "hex_bytes_rendered": min(len(data), MAX_RENDER_BYTES),
                "truncated": truncated,
                "time_budget_ms": int(time_budget_ms),
                "budget_exceeded": failed_at is not None and _budget_exceeded(deadline),
            }
            if failed_at is not None:
                payload["failed_at"] = f"0x{failed_at:X}"
                return result.fail("partial physical read" if data else "physical read failed", data=payload)
            return result.ok(payload)
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def write_physical_memory(address: str, hex_data: str) -> str:
        """Write hex bytes to physical memory. Auto-chunks when data is larger than 1MB."""
        try:
            addr = _addr(address)
            data = _parse_hex(hex_data)
            if not data:
                return result.fail("hex_data must not be empty")
            written, failed_at = _write_physical_chunked(addr, data)
            payload = {"address": f"0x{addr:X}", "requested": len(data), "written": written}
            if failed_at is not None:
                payload["failed_at"] = f"0x{failed_at:X}"
                return result.fail("partial physical write" if written else "physical write failed", data=payload)
            return result.ok(payload)
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def ReadPhysicalMemory(address: str, size: int) -> str:
        """Alias for read_physical_memory using the DLL export name style."""
        return read_physical_memory(address, size)

    @mcp.tool()
    def WritePhysicalMemory(address: str, hex_data: str) -> str:
        """Alias for write_physical_memory using the DLL export name style."""
        return write_physical_memory(address, hex_data)
