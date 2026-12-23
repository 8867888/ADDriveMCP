"""Read-only process lookup tools (Windows Toolhelp, no driver required).

Every memory tool takes a PID, so the first step of any workflow is
finding it. The driver's own GetProcessIdByName is limited to 15.5-char
process names and returns a space-separated string (see ADOIO.h), and
there is no process-enumeration export at all. These two tools therefore
use the plain Win32 Toolhelp snapshot API: they work without the vendor
DLL, without a card key, and without driver initialization.
"""

from __future__ import annotations

import ctypes
import os

from . import result

TH32CS_SNAPPROCESS = 0x00000002
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
MAX_LIST_LIMIT = 4096


class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", ctypes.c_ulong),
        ("cntUsage", ctypes.c_ulong),
        ("th32ProcessID", ctypes.c_ulong),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", ctypes.c_ulong),
        ("cntThreads", ctypes.c_ulong),
        ("th32ParentProcessID", ctypes.c_ulong),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", ctypes.c_ulong),
        ("szExeFile", ctypes.c_wchar * 260),
    ]


def _iter_processes() -> list[dict]:
    """Snapshot all processes via Toolhelp32. Windows only."""
    if os.name != "nt":
        raise OSError("process enumeration requires Windows")
    kernel32 = ctypes.WinDLL("kernel32", use_errno=True)
    kernel32.CreateToolhelp32Snapshot.argtypes = [ctypes.c_ulong, ctypes.c_ulong]
    kernel32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    kernel32.Process32FirstW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_PROCESSENTRY32W)]
    kernel32.Process32FirstW.restype = ctypes.c_int
    kernel32.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_PROCESSENTRY32W)]
    kernel32.Process32NextW.restype = ctypes.c_int
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.CloseHandle.restype = ctypes.c_int

    snapshot = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snapshot is None or snapshot == INVALID_HANDLE_VALUE:
        err = ctypes.get_errno()
        raise OSError(err, f"CreateToolhelp32Snapshot failed (Win32 error {err})")
    processes: list[dict] = []
    try:
        entry = _PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(entry)
        if kernel32.Process32FirstW(snapshot, ctypes.byref(entry)):
            while True:
                processes.append(
                    {
                        "pid": int(entry.th32ProcessID),
                        "parent_pid": int(entry.th32ParentProcessID),
                        "threads": int(entry.cntThreads),
                        "name": entry.szExeFile,
                    }
                )
                if not kernel32.Process32NextW(snapshot, ctypes.byref(entry)):
                    break
    finally:
        kernel32.CloseHandle(snapshot)
    processes.sort(key=lambda item: item["pid"])
    return processes


def _normalize_name(process_name: str) -> str:
    name = str(process_name).strip().replace("\\", "/").rsplit("/", 1)[-1]
    return name.casefold()


def _match_processes(processes: list[dict], process_name: str) -> list[dict]:
    """Exact process-name match (case-insensitive).

    Matches the full exe name ("notepad.exe") or, if the query has no
    ".exe" suffix, the exe name without its suffix ("notepad").
    """
    target = _normalize_name(process_name)
    if not target:
        return []
    matches = []
    for proc in processes:
        exe = str(proc.get("name", ""))
        exe_key = exe.casefold()
        stem = exe_key[:-4] if exe_key.endswith(".exe") else exe_key
        if exe_key == target or stem == target:
            matches.append(proc)
    return matches


def register(mcp):
    @mcp.tool()
    def find_process_id(process_name: str = "") -> str:
        """Find PIDs by process name (e.g. "notepad.exe" or "notepad").

        Uses the Windows Toolhelp API; no driver initialization needed.
        Returns every matching process (several processes can share a name).
        """
        try:
            if not str(process_name).strip():
                return result.fail("process_name is required", code="invalid_argument")
            processes = _iter_processes()
            matches = _match_processes(processes, process_name)
            if not matches:
                return result.fail(
                    f"process not found: {process_name}",
                    code="not_found",
                    data={"process_name": process_name, "processes_checked": len(processes)},
                )
            return result.ok(
                {"process_name": process_name, "count": len(matches), "matches": matches}
            )
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def list_processes(limit: int = 256, name_contains: str = "") -> str:
        """List running processes (pid, name, parent pid, thread count).

        Uses the Windows Toolhelp API; no driver initialization needed.
        Results are sorted by pid; `limit` caps the returned entries
        (1..4096) and `name_contains` optionally filters by substring.
        """
        try:
            if isinstance(limit, bool) or not isinstance(limit, int) or not (1 <= limit <= MAX_LIST_LIMIT):
                return result.fail(
                    f"limit must be an integer in 1..{MAX_LIST_LIMIT}",
                    code="invalid_argument",
                )
            processes = _iter_processes()
            needle = str(name_contains).strip().casefold()
            if needle:
                processes = [p for p in processes if needle in str(p["name"]).casefold()]
            return result.ok(
                {
                    "count": min(len(processes), limit),
                    "total": len(processes),
                    "truncated": len(processes) > limit,
                    "processes": processes[:limit],
                }
            )
        except Exception as exc:
            return result.exception(exc)
