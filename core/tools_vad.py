"""VAD query and enumeration tools."""

from __future__ import annotations

import ctypes

from . import driver
from . import result
from .tools_memory import _addr


class VAD_INFO(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("BaseAddress", ctypes.c_uint64),
        ("RegionSize", ctypes.c_uint64),
        ("Protection", ctypes.c_ulong),
        ("Type", ctypes.c_ulong),
        ("IsPrivate", ctypes.c_ulong),
        ("VadType", ctypes.c_ulong),
        ("MappedFile", ctypes.c_wchar * 260),
    ]


TYPE_NAMES = {
    0: "private",
    1: "mapped",
    2: "image",
}

PROTECTION_NAMES = {
    0x01: "PAGE_NOACCESS",
    0x02: "PAGE_READONLY",
    0x04: "PAGE_READWRITE",
    0x08: "PAGE_WRITECOPY",
    0x10: "PAGE_EXECUTE",
    0x20: "PAGE_EXECUTE_READ",
    0x40: "PAGE_EXECUTE_READWRITE",
    0x80: "PAGE_EXECUTE_WRITECOPY",
}


def _vad_to_dict(info: VAD_INFO) -> dict:
    protection = int(info.Protection)
    vad_type = int(info.Type)
    return {
        "base": f"0x{int(info.BaseAddress):X}",
        "base_int": int(info.BaseAddress),
        "size": int(info.RegionSize),
        "end": f"0x{int(info.BaseAddress + info.RegionSize):X}",
        "protection": protection,
        "protection_name": PROTECTION_NAMES.get(protection & 0xFF, f"0x{protection:X}"),
        "type": vad_type,
        "type_name": TYPE_NAMES.get(vad_type, str(vad_type)),
        "is_private": bool(info.IsPrivate),
        "vad_type": int(info.VadType),
        "mapped_file": info.MappedFile,
    }


def register(mcp):
    @mcp.tool()
    def query_vad(pid: int, address: str) -> str:
        """Query VAD information for a process address."""
        try:
            driver.require_initialized()
            addr = _addr(address)
            info = VAD_INFO()
            ok = driver.call(driver.QueryVad, pid, addr, ctypes.byref(info))
            if not ok:
                return result.fail("query vad failed", data={"pid": pid, "address": f"0x{addr:X}"})
            return result.ok({"pid": pid, "address": f"0x{addr:X}", "vad": _vad_to_dict(info)})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def enum_vad(pid: int, max_count: int = 512, include_mapped_file: bool = True) -> str:
        """Enumerate process VAD regions."""
        try:
            driver.require_initialized()
            max_count = min(max(1, max_count), 1800)
            arr_type = VAD_INFO * max_count
            arr = arr_type()
            count = driver.call(driver.EnumVad, pid, arr, max_count)
            count = int(count)
            if count < 0 or count > max_count:
                return result.fail("enum vad returned invalid count", data={"count": count, "capacity": max_count})
            items = [_vad_to_dict(arr[i]) for i in range(count)]
            if not include_mapped_file:
                for item in items:
                    item.pop("mapped_file", None)
            return result.ok({"pid": pid, "requested": max_count, "count": int(count), "regions": items})
        except Exception as exc:
            return result.exception(exc)
