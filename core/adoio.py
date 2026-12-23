"""Focused Python ctypes wrapper for the ADOIOx64 memory API.

This module intentionally exposes only initialization, process/physical/kernel
memory read-write, batch reads, MSR reads, pattern scanning, pointer-chain
resolution, and module-base helpers.  It does not expose injection, execution,
input, process-hiding, or other unrelated DLL exports.
"""

from __future__ import annotations

import ctypes
import json
import os
import struct
import threading
from pathlib import Path


DEFAULT_MAX_TRANSFER = 0x100000 - 64
DEFAULT_MODE = 0  # 0=PTE, 1=SAFE/MDL, 2=PHYS (DLL-defined)
KERNEL_MIN_ADDRESS = 0xFFFF800000000000


class MEM_READ_BATCH_ITEM(ctypes.Structure):
    """Packed batch item from ADOIO.h (24 bytes on x64)."""

    _pack_ = 1
    _fields_ = [
        ("Address", ctypes.c_uint64),
        ("Buffer", ctypes.c_void_p),
        ("Size", ctypes.c_ulong),
        ("Status", ctypes.c_ulong),
    ]


class ADOIOError(RuntimeError):
    """Raised when the DLL cannot be loaded or an operation fails."""


class ADOIO:
    """Small, reusable wrapper around the memory-related ADOIO exports.

    The DLL and export map default to files next to this module.  Pass an
    explicit ``dll_path`` when using the wrapper from another project.
    """

    def __init__(
        self,
        dll_path: str | os.PathLike[str] | None = None,
        export_map_path: str | os.PathLike[str] | None = None,
        max_transfer: int = DEFAULT_MAX_TRANSFER,
    ) -> None:
        if max_transfer <= 0:
            raise ValueError("max_transfer must be positive")
        self.dll_path = Path(dll_path) if dll_path else Path(__file__).with_name("ADOIOx64.dll")
        self.export_map_path = (
            Path(export_map_path)
            if export_map_path
            else Path(__file__).with_name("exports_map.json")
        )
        self.max_transfer = max_transfer
        self._initialized = False
        # The DLL is not documented as thread-safe, so serialize calls the same
        # way driver.py does for the MCP server.
        self._lock = threading.RLock()
        self._exports = self._load_export_map()
        self._dll = self._load_dll()
        self._bind_functions()

    @property
    def initialized(self) -> bool:
        return self._initialized

    def _load_export_map(self) -> dict[str, str]:
        if not self.export_map_path.exists():
            return {}
        try:
            # utf-8-sig tolerates a BOM written by Notepad/PowerShell editors.
            data = json.loads(self.export_map_path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ADOIOError(f"cannot read export map: {self.export_map_path}") from exc
        exports = data.get("exports", {})
        return {str(key): str(value) for key, value in exports.items() if value}

    def _load_dll(self):
        if os.name != "nt":
            raise ADOIOError("ADOIOx64.dll requires Windows")
        if not self.dll_path.exists():
            raise ADOIOError(f"DLL not found: {self.dll_path}")
        try:
            return ctypes.WinDLL(str(self.dll_path))
        except OSError as exc:
            raise ADOIOError(f"failed to load DLL: {self.dll_path}") from exc

    def _bind(self, logical_name: str, argtypes: list[object], restype: object):
        export_name = self._exports.get(logical_name, logical_name)
        try:
            function = getattr(self._dll, export_name)
        except AttributeError as exc:
            raise ADOIOError(
                f"DLL export missing: {logical_name} -> {export_name}"
            ) from exc
        function.argtypes = argtypes
        function.restype = restype
        return function

    def _bind_functions(self) -> None:
        ulong = ctypes.c_ulong
        u64 = ctypes.c_uint64
        void_p = ctypes.c_void_p
        self._verify_card = self._bind("VerifyCard", [ctypes.c_char_p], ctypes.c_int)
        # Optional: older DLL builds may not export SetRoute (ID106). Only
        # overseas initialization (route=1) needs it, so bind lazily-tolerant.
        try:
            self._set_route = self._bind("SetRoute", [ctypes.c_int], None)
        except ADOIOError:
            self._set_route = None
        self._read_memory = self._bind(
            "ReadMemory", [ulong, u64, void_p, ulong, ulong], ctypes.c_int
        )
        self._write_memory = self._bind(
            "WriteMemory", [ulong, u64, void_p, ulong, ulong], ctypes.c_int
        )
        self._read_physical_memory = self._bind(
            "ReadPhysicalMemory", [u64, void_p, ulong], ctypes.c_int
        )
        self._write_physical_memory = self._bind(
            "WritePhysicalMemory", [u64, void_p, ulong], ctypes.c_int
        )
        self._get_module_address = self._bind(
            "GetModuleAddress", [ulong, ctypes.c_char_p], u64
        )
        self._get_main_module_base = self._bind("GetMainModuleBase", [ulong], u64)
        # Newer exports are optional so older DLL builds still construct;
        # calling a method whose export is missing raises ADOIOError.
        self._read_memory_batch = self._bind_optional(
            "ReadMemoryBatch", [ulong, ctypes.POINTER(MEM_READ_BATCH_ITEM), ulong, ulong], ulong
        )
        self._pattern_scan = self._bind_optional(
            "PatternScan",
            [ulong, ctypes.c_char_p, ctypes.POINTER(u64), ulong, u64, u64, ctypes.c_long],
            ulong,
        )
        self._read_msr = self._bind_optional(
            "ReadMsr", [ulong, ctypes.POINTER(u64)], ctypes.c_int
        )
        self._read_msr_ex = self._bind_optional(
            "ReadMsrEx", [ulong, ulong, ctypes.POINTER(u64)], ctypes.c_int
        )
        self._get_kernel_module_base = self._bind_optional(
            "GetKernelModuleBase", [ctypes.c_char_p], u64
        )
        self._read_kernel_memory = self._bind_optional(
            "ReadKernelMemory", [u64, void_p, ulong], ctypes.c_int
        )

    def _bind_optional(self, logical_name: str, argtypes: list[object], restype: object):
        try:
            return self._bind(logical_name, argtypes, restype)
        except ADOIOError:
            return None

    @staticmethod
    def _require_bound(function, logical_name: str):
        if function is None:
            raise ADOIOError(
                f"DLL export missing: {logical_name}; update the driver DLL"
            )
        return function

    def _invoke(self, function, *arguments):
        with self._lock:
            return function(*arguments)

    @staticmethod
    def _check_pid(pid: int) -> int:
        pid = int(pid)
        if not 0 < pid <= 0xFFFFFFFF:
            raise ValueError("pid must be a 32-bit positive integer")
        return pid

    @staticmethod
    def _check_address(address: int) -> int:
        address = int(address)
        if not 0 <= address <= 0xFFFFFFFFFFFFFFFF:
            raise ValueError("address must be an unsigned 64-bit integer")
        return address

    @staticmethod
    def _as_bytes(data: bytes | bytearray | memoryview) -> bytes:
        try:
            return bytes(data)
        except (TypeError, ValueError) as exc:
            raise TypeError("data must be bytes-like") from exc

    def initialize(self, card_key: str | bytes, route: int = 0) -> None:
        """Initialize the driver; ADOIO reports success with return value 200.

        route selects the VerifyCard route: 0 = default, 1 = overseas.
        Overseas initialization must call SetRoute(1) before VerifyCard.
        """
        if isinstance(route, bool) or route not in (0, 1):
            raise ValueError("route must be 0 (default) or 1 (overseas)")
        if isinstance(card_key, str):
            card_key = card_key.encode("utf-8")
        if not isinstance(card_key, bytes) or not card_key:
            raise ValueError("card_key must be a non-empty string or bytes")
        if route == 1:
            if self._set_route is None:
                raise ADOIOError(
                    "DLL does not export SetRoute (ID106); update the driver DLL for overseas route"
                )
            self._invoke(self._set_route, 1)
        result = int(self._invoke(self._verify_card, card_key))
        if result != 200:
            raise ADOIOError(f"driver initialization failed (return value: {result})")
        self._initialized = True

    def close(self) -> None:
        """Mark the session closed; the DLL exposes no explicit shutdown export."""
        self._initialized = False

    def __enter__(self) -> "ADOIO":
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()

    def _require_initialized(self) -> None:
        if not self._initialized:
            raise ADOIOError("driver is not initialized; call initialize() first")

    def read_memory(self, pid: int, address: int, size: int, mode: int = DEFAULT_MODE) -> bytes:
        """Read process virtual memory and return raw bytes."""
        self._require_initialized()
        pid = self._check_pid(pid)
        address = self._check_address(address)
        size = int(size)
        if size < 0:
            raise ValueError("size must not be negative")
        if size == 0:
            return b""
        mode = int(mode)
        parts: list[bytes] = []
        offset = 0
        while offset < size:
            length = min(size - offset, self.max_transfer)
            buffer = ctypes.create_string_buffer(length)
            ok = self._invoke(self._read_memory, pid, address + offset, buffer, length, mode)
            if not ok:
                raise ADOIOError(
                    f"ReadMemory failed at 0x{address + offset:X} (requested {length} bytes)"
                )
            parts.append(buffer.raw[:length])
            offset += length
        return b"".join(parts)

    def write_memory(
        self,
        pid: int,
        address: int,
        data: bytes | bytearray | memoryview,
        mode: int = DEFAULT_MODE,
    ) -> int:
        """Write raw bytes to process virtual memory and return bytes written."""
        self._require_initialized()
        pid = self._check_pid(pid)
        address = self._check_address(address)
        payload = self._as_bytes(data)
        if not payload:
            raise ValueError("data must not be empty")
        mode = int(mode)
        offset = 0
        while offset < len(payload):
            chunk = payload[offset : offset + self.max_transfer]
            buffer = ctypes.create_string_buffer(chunk, len(chunk))
            ok = self._invoke(self._write_memory, pid, address + offset, buffer, len(chunk), mode)
            if not ok:
                raise ADOIOError(
                    f"WriteMemory failed at 0x{address + offset:X} (requested {len(chunk)} bytes)"
                )
            offset += len(chunk)
        return offset

    def read_physical_memory(self, address: int, size: int) -> bytes:
        """Read physical memory and return raw bytes."""
        self._require_initialized()
        address = self._check_address(address)
        size = int(size)
        if size < 0:
            raise ValueError("size must not be negative")
        if size == 0:
            return b""
        parts: list[bytes] = []
        offset = 0
        while offset < size:
            length = min(size - offset, self.max_transfer)
            buffer = ctypes.create_string_buffer(length)
            ok = self._invoke(self._read_physical_memory, address + offset, buffer, length)
            if not ok:
                raise ADOIOError(f"ReadPhysicalMemory failed at 0x{address + offset:X}")
            parts.append(buffer.raw[:length])
            offset += length
        return b"".join(parts)

    def write_physical_memory(
        self, address: int, data: bytes | bytearray | memoryview
    ) -> int:
        """Write raw bytes to physical memory and return bytes written."""
        self._require_initialized()
        address = self._check_address(address)
        payload = self._as_bytes(data)
        if not payload:
            raise ValueError("data must not be empty")
        offset = 0
        while offset < len(payload):
            chunk = payload[offset : offset + self.max_transfer]
            buffer = ctypes.create_string_buffer(chunk, len(chunk))
            ok = self._invoke(self._write_physical_memory, address + offset, buffer, len(chunk))
            if not ok:
                raise ADOIOError(f"WritePhysicalMemory failed at 0x{address + offset:X}")
            offset += len(chunk)
        return offset

    def read_memory_batch(
        self, pid: int, addresses: list[int], size: int = 8, mode: int = DEFAULT_MODE
    ) -> list[bytes | None]:
        """Batch-read `size` bytes at each address in one driver call.

        Returns one entry per address: raw bytes on success, None on failure.
        """
        self._require_initialized()
        function = self._require_bound(self._read_memory_batch, "ReadMemoryBatch")
        pid = self._check_pid(pid)
        size = int(size)
        if not (0 < size <= DEFAULT_MAX_TRANSFER):
            raise ValueError(f"size must be in 1..{DEFAULT_MAX_TRANSFER}")
        checked = [self._check_address(int(a)) for a in addresses]
        if not checked or len(checked) > 4096:
            raise ValueError("addresses must contain 1..4096 entries")
        if len(checked) * size > 16 * 1024 * 1024:
            raise ValueError("batch too large (count * size > 16MB)")
        buffers = [ctypes.create_string_buffer(size) for _ in checked]
        arr_type = MEM_READ_BATCH_ITEM * len(checked)
        batch = arr_type()
        for i, (addr, buf) in enumerate(zip(checked, buffers)):
            batch[i].Address = addr
            batch[i].Buffer = ctypes.cast(buf, ctypes.c_void_p).value
            batch[i].Size = size
            batch[i].Status = 0
        self._invoke(function, pid, batch, len(checked), int(mode))
        return [
            bytes(buffers[i].raw[:size]) if int(batch[i].Status) == 1 else None
            for i in range(len(checked))
        ]

    def pattern_scan(
        self,
        pid: int,
        pattern: str | bytes,
        max_results: int = 32,
        start_address: int = 0,
        end_address: int = 0,
        rip_offset: int = 0,
    ) -> list[int]:
        """Scan process memory for a byte pattern ('?' wildcards supported).

        The pattern is hex text as in ADOIO.h, e.g. "48 8B ?? 90" or
        "488B????90" (bytes input must likewise be hex-text bytes, not raw
        payload bytes). start/end == 0 selects the main module
        (driver-resolved range). Keep explicit ranges narrow; large
        ranges block in the driver.
        """
        self._require_initialized()
        function = self._require_bound(self._pattern_scan, "PatternScan")
        pid = self._check_pid(pid)
        max_results = int(max_results)
        if not (1 <= max_results <= 4096):
            raise ValueError("max_results must be in 1..4096")
        pattern_bytes = pattern.encode("utf-8") if isinstance(pattern, str) else bytes(pattern)
        if not pattern_bytes:
            raise ValueError("pattern must not be empty")
        arr_type = ctypes.c_uint64 * max_results
        results = arr_type()
        count = int(
            self._invoke(
                function, pid, pattern_bytes, results, max_results,
                int(start_address), int(end_address), int(rip_offset),
            )
        )
        if count < 0 or count > max_results:
            raise ADOIOError(f"PatternScan returned invalid count: {count}")
        return [int(results[i]) for i in range(count)]

    def read_msr(self, msr_index: int, core: int | None = None) -> int:
        """Read one MSR. core=None reads the current core; 0..63 pins to a core (group 0)."""
        self._require_initialized()
        msr_index = int(msr_index)
        if not 0 <= msr_index <= 0xFFFFFFFF:
            raise ValueError("msr_index out of 32-bit range")
        value = ctypes.c_uint64(0)
        if core is None:
            function = self._require_bound(self._read_msr, "ReadMsr")
            ok = self._invoke(function, msr_index, ctypes.byref(value))
        else:
            core = int(core)
            if not 0 <= core <= 63:
                raise ValueError("core out of range (group 0, core 0..63)")
            function = self._require_bound(self._read_msr_ex, "ReadMsrEx")
            ok = self._invoke(function, core, msr_index, ctypes.byref(value))
        if not ok:
            raise ADOIOError(f"MSR read failed (index 0x{msr_index:X})")
        return int(value.value)

    def get_kernel_module_base(self, driver_name: str) -> int:
        """Return a kernel module base address, or 0 if not found."""
        self._require_initialized()
        function = self._require_bound(self._get_kernel_module_base, "GetKernelModuleBase")
        if not driver_name:
            raise ValueError("driver_name must not be empty")
        return int(self._invoke(function, str(driver_name).encode("utf-8")))

    def read_kernel_memory(self, address: int, size: int) -> bytes:
        """Read kernel memory (>= 0xFFFF800000000000) and return raw bytes."""
        self._require_initialized()
        function = self._require_bound(self._read_kernel_memory, "ReadKernelMemory")
        address = self._check_address(address)
        if address < KERNEL_MIN_ADDRESS:
            raise ValueError("address is below the kernel range")
        size = int(size)
        if size < 0:
            raise ValueError("size must not be negative")
        if size == 0:
            return b""
        parts: list[bytes] = []
        offset = 0
        while offset < size:
            length = min(size - offset, self.max_transfer)
            buffer = ctypes.create_string_buffer(length)
            ok = self._invoke(function, address + offset, buffer, length)
            if not ok:
                raise ADOIOError(f"ReadKernelMemory failed at 0x{address + offset:X}")
            parts.append(buffer.raw[:length])
            offset += length
        return b"".join(parts)

    def read_pointer_chain(
        self,
        pid: int,
        base_address: int,
        offsets: list[int],
        value_type: str = "uint64",
        max_length: int = 256,
        mode: int = DEFAULT_MODE,
    ):
        """Resolve a pointer chain from base_address through offsets (8-byte
        pointers, x64) and read the final value as value_type.

        value_type: hex/int8/uint8/int16/uint16/int32/uint32/int64/uint64/
        float/double/string/utf16. Returns int, float, str, or bytes ("hex"
        returns the raw final bytes).
        """
        self._require_initialized()
        pid = self._check_pid(pid)
        addr = self._check_address(base_address)
        chain = [int(o) for o in offsets]
        for off in chain[:-1]:
            raw = self.read_memory(pid, addr, 8, mode)
            addr = self._check_address(int.from_bytes(raw, "little") + off)
        vt = str(value_type).strip()
        sizes = {
            "int8": (1, True), "uint8": (1, False),
            "int16": (2, True), "uint16": (2, False),
            "int32": (4, True), "uint32": (4, False),
            "int64": (8, True), "uint64": (8, False),
        }
        if vt in sizes:
            size, signed = sizes[vt]
            return int.from_bytes(self.read_memory(pid, addr, size, mode), "little", signed=signed)
        if vt == "float":
            return struct.unpack("<f", self.read_memory(pid, addr, 4, mode))[0]
        if vt == "double":
            return struct.unpack("<d", self.read_memory(pid, addr, 8, mode))[0]
        if vt in ("string", "utf8", "ascii"):
            raw = self.read_memory(pid, addr, max(1, int(max_length)), mode)
            return raw.split(b"\x00", 1)[0].decode("utf-8" if vt != "ascii" else "ascii", errors="replace")
        if vt == "utf16":
            raw = self.read_memory(pid, addr, max(1, int(max_length)) * 2, mode)
            end = len(raw)
            for i in range(0, len(raw) - 1, 2):
                if raw[i] == 0 and raw[i + 1] == 0:
                    end = i
                    break
            return raw[:end].decode("utf-16-le", errors="replace")
        # "hex" and anything else: raw final 8 bytes.
        return self.read_memory(pid, addr, 8, mode)

    def get_module_address(self, pid: int, module_name: str) -> int:
        """Return a process module base address, or raise if not found."""
        self._require_initialized()
        pid = self._check_pid(pid)
        if not module_name:
            raise ValueError("module_name must not be empty")
        address = int(self._invoke(self._get_module_address, pid, module_name.encode("utf-8")))
        if address == 0:
            raise ADOIOError(f"module not found: {module_name}")
        return address

    def get_main_module_base(self, pid: int) -> int:
        """Return the main module base address, or raise if unavailable."""
        self._require_initialized()
        pid = self._check_pid(pid)
        address = int(self._invoke(self._get_main_module_base, pid))
        if address == 0:
            raise ADOIOError(f"main module base unavailable for pid {pid}")
        return address


__all__ = ["ADOIO", "ADOIOError", "MEM_READ_BATCH_ITEM", "DEFAULT_MAX_TRANSFER", "DEFAULT_MODE"]
