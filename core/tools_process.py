"""Process, module, window, injection, remote call, and dump tools."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import hashlib
import os
import re
from datetime import datetime, timezone

from . import driver
from . import result
from .tools_memory import _addr


TH32CS_SNAPPROCESS = 0x00000002
TH32CS_SNAPTHREAD = 0x00000004
TH32CS_SNAPMODULE = 0x00000008
TH32CS_SNAPMODULE32 = 0x00000010
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
MAX_PATH = 260
MAX_MODULE_NAME32 = 255

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * MAX_PATH),
    ]


class MODULEENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("th32ModuleID", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("GlblcntUsage", wintypes.DWORD),
        ("ProccntUsage", wintypes.DWORD),
        ("modBaseAddr", ctypes.POINTER(ctypes.c_byte)),
        ("modBaseSize", wintypes.DWORD),
        ("hModule", wintypes.HMODULE),
        ("szModule", wintypes.WCHAR * (MAX_MODULE_NAME32 + 1)),
        ("szExePath", wintypes.WCHAR * MAX_PATH),
    ]


class THREADENTRY32(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ThreadID", wintypes.DWORD),
        ("th32OwnerProcessID", wintypes.DWORD),
        ("tpBasePri", wintypes.LONG),
        ("tpDeltaPri", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
    ]


kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
kernel32.Process32FirstW.restype = wintypes.BOOL
kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
kernel32.Process32NextW.restype = wintypes.BOOL
kernel32.Module32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MODULEENTRY32W)]
kernel32.Module32FirstW.restype = wintypes.BOOL
kernel32.Module32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MODULEENTRY32W)]
kernel32.Module32NextW.restype = wintypes.BOOL
kernel32.Thread32First.argtypes = [wintypes.HANDLE, ctypes.POINTER(THREADENTRY32)]
kernel32.Thread32First.restype = wintypes.BOOL
kernel32.Thread32Next.argtypes = [wintypes.HANDLE, ctypes.POINTER(THREADENTRY32)]
kernel32.Thread32Next.restype = wintypes.BOOL
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.GetProcessTimes.argtypes = [
    wintypes.HANDLE,
    ctypes.POINTER(wintypes.FILETIME),
    ctypes.POINTER(wintypes.FILETIME),
    ctypes.POINTER(wintypes.FILETIME),
    ctypes.POINTER(wintypes.FILETIME),
]
kernel32.GetProcessTimes.restype = wintypes.BOOL
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL

WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowW.restype = wintypes.HWND
user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
user32.EnumWindows.restype = wintypes.BOOL
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL


def _format_last_error(prefix: str) -> str:
    err = ctypes.get_last_error()
    return f"{prefix}: {ctypes.FormatError(err)}" if err else prefix


def _filetime_to_int(value: wintypes.FILETIME) -> int:
    return (value.dwHighDateTime << 32) | value.dwLowDateTime


def _filetime_to_iso(value: int | None) -> str | None:
    if value is None:
        return None
    unix_seconds = (value - 116444736000000000) / 10000000
    return datetime.fromtimestamp(unix_seconds, tz=timezone.utc).isoformat()


def _get_process_creation_time(pid: int) -> int | None:
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    try:
        creation = wintypes.FILETIME()
        exit_time = wintypes.FILETIME()
        kernel_time = wintypes.FILETIME()
        user_time = wintypes.FILETIME()
        if not kernel32.GetProcessTimes(
            handle,
            ctypes.byref(creation),
            ctypes.byref(exit_time),
            ctypes.byref(kernel_time),
            ctypes.byref(user_time),
        ):
            return None
        return _filetime_to_int(creation)
    finally:
        kernel32.CloseHandle(handle)


def _decode_driver_string(value: bytes | None) -> str:
    if not value:
        return ""
    try:
        return value.decode("utf-8")
    except UnicodeDecodeError:
        return value.decode("mbcs", errors="replace")


def _get_window_text(hwnd) -> str:
    buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, buf, len(buf))
    return buf.value


def _get_window_class(hwnd) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, len(buf))
    return buf.value


def _snapshot_processes() -> tuple[bool, list[dict], str]:
    snapshot = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snapshot in (None, INVALID_HANDLE_VALUE):
        return False, [], _format_last_error("CreateToolhelp32Snapshot failed")
    items = []
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        if not kernel32.Process32FirstW(snapshot, ctypes.byref(entry)):
            return False, [], _format_last_error("Process32FirstW failed")
        while True:
            creation = _get_process_creation_time(entry.th32ProcessID)
            items.append(
                {
                    "pid": int(entry.th32ProcessID),
                    "parent_pid": int(entry.th32ParentProcessID),
                    "name": entry.szExeFile,
                    "threads": int(entry.cntThreads),
                    "priority": int(entry.pcPriClassBase),
                    "creation_time": creation,
                    "creation_time_utc": _filetime_to_iso(creation),
                }
            )
            if not kernel32.Process32NextW(snapshot, ctypes.byref(entry)):
                break
    finally:
        kernel32.CloseHandle(snapshot)
    return True, items, "ok"


def _list_modules(pid: int) -> tuple[bool, list[dict], str]:
    snapshot = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPMODULE | TH32CS_SNAPMODULE32, pid)
    if snapshot in (None, INVALID_HANDLE_VALUE):
        return False, [], _format_last_error("CreateToolhelp32Snapshot module failed")
    items = []
    try:
        entry = MODULEENTRY32W()
        entry.dwSize = ctypes.sizeof(MODULEENTRY32W)
        if not kernel32.Module32FirstW(snapshot, ctypes.byref(entry)):
            return False, [], _format_last_error("Module32FirstW failed")
        while True:
            base = ctypes.cast(entry.modBaseAddr, ctypes.c_void_p).value or 0
            items.append(
                {
                    "name": entry.szModule,
                    "path": entry.szExePath,
                    "base": f"0x{base:X}",
                    "base_int": base,
                    "size": int(entry.modBaseSize),
                }
            )
            if not kernel32.Module32NextW(snapshot, ctypes.byref(entry)):
                break
    finally:
        kernel32.CloseHandle(snapshot)
    return True, items, "ok"


def _enum_threads_toolhelp(pid: int) -> tuple[bool, list[dict], str]:
    snapshot = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0)
    if snapshot in (None, INVALID_HANDLE_VALUE):
        return False, [], _format_last_error("CreateToolhelp32Snapshot thread failed")
    items = []
    try:
        entry = THREADENTRY32()
        entry.dwSize = ctypes.sizeof(THREADENTRY32)
        if not kernel32.Thread32First(snapshot, ctypes.byref(entry)):
            return False, [], _format_last_error("Thread32First failed")
        while True:
            if entry.th32OwnerProcessID == pid:
                items.append(
                    {
                        "tid": int(entry.th32ThreadID),
                        "owner_pid": int(entry.th32OwnerProcessID),
                        "base_priority": int(entry.tpBasePri),
                        "delta_priority": int(entry.tpDeltaPri),
                    }
                )
            if not kernel32.Thread32Next(snapshot, ctypes.byref(entry)):
                break
    finally:
        kernel32.CloseHandle(snapshot)
    return True, items, "ok"


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _sanitize_filename(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", text).strip("._") or "item"


def _module_default_output(pid: int, module_name: str, output_dir: str) -> str:
    base_dir = output_dir or os.path.join(os.path.dirname(os.path.abspath(__file__)), "dumps")
    target_dir = os.path.join(base_dir, str(pid))
    os.makedirs(target_dir, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return os.path.join(target_dir, f"{_sanitize_filename(module_name)}_{stamp}.bin")


def register(mcp):
    @mcp.tool()
    def get_process_id(process_name: str) -> str:
        """Get earliest-created PID by process name. No driver required."""
        try:
            ok, processes, message = _snapshot_processes()
            if not ok:
                return result.fail(message)
            target = process_name.casefold()
            matches = [p for p in processes if p["name"].casefold() == target]
            if not matches:
                return result.fail("not found", data={"process_name": process_name})
            matches.sort(key=lambda p: (p["creation_time"] is None, p["creation_time"] or 0, p["pid"]))
            return result.ok({"process_name": process_name, "pid": matches[0]["pid"], "matches": matches})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def list_processes(filter: str = "") -> str:
        """List running processes. Optional case-insensitive name filter."""
        try:
            ok, processes, message = _snapshot_processes()
            if not ok:
                return result.fail(message)
            if filter:
                needle = filter.casefold()
                processes = [p for p in processes if needle in p["name"].casefold() or needle in str(p["pid"])]
            return result.ok({"count": len(processes), "processes": processes})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def find_process_by_window(title: str = "", class_name: str = "") -> str:
        """Find PID by window title or class name. Uses Windows API and supports fuzzy match."""
        try:
            if not title and not class_name:
                return result.fail("provide at least title or class_name")

            hwnd = user32.FindWindowW(class_name or None, title or None)
            if hwnd:
                pid = wintypes.DWORD(0)
                tid = user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                return result.ok({"pid": pid.value, "tid": tid, "hwnd": f"0x{int(hwnd):X}"})

            title_lower = title.casefold()
            class_lower = class_name.casefold()
            matches = []

            def enum_cb(h, _):
                wt = _get_window_text(h)
                wc = _get_window_class(h)
                if title and title_lower not in wt.casefold():
                    return True
                if class_name and class_lower not in wc.casefold():
                    return True
                pid = wintypes.DWORD(0)
                tid = user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
                if pid.value:
                    matches.append(
                        {
                            "hwnd": f"0x{int(h):X}",
                            "pid": pid.value,
                            "tid": tid,
                            "title": wt,
                            "class": wc,
                            "visible": bool(user32.IsWindowVisible(h)),
                        }
                    )
                return True

            if not user32.EnumWindows(WNDENUMPROC(enum_cb), 0):
                return result.fail(_format_last_error("EnumWindows failed"))
            if not matches:
                return result.fail("window not found", data={"title": title, "class_name": class_name})
            return result.ok({"pid": matches[0]["pid"], "matches": matches})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def list_windows(filter: str = "", visible_only: bool = False) -> str:
        """List top-level windows with hwnd, pid, title, and class."""
        try:
            needle = filter.casefold()
            windows = []

            def enum_cb(h, _):
                title = _get_window_text(h)
                cls = _get_window_class(h)
                visible = bool(user32.IsWindowVisible(h))
                if visible_only and not visible:
                    return True
                if needle and needle not in title.casefold() and needle not in cls.casefold():
                    return True
                pid = wintypes.DWORD(0)
                tid = user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
                windows.append(
                    {
                        "hwnd": f"0x{int(h):X}",
                        "hwnd_int": int(h),
                        "pid": pid.value,
                        "tid": tid,
                        "title": title,
                        "class": cls,
                        "visible": visible,
                    }
                )
                return True

            if not user32.EnumWindows(WNDENUMPROC(enum_cb), 0):
                return result.fail(_format_last_error("EnumWindows failed"))
            return result.ok({"count": len(windows), "windows": windows})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def get_process_name(pid: int, full_path: bool = False) -> str:
        """Get process name by PID through AD driver. full_path=True returns full exe path."""
        try:
            value = _decode_driver_string(driver.call(driver.GetProcessName, pid, 1 if full_path else 0))
            if not value:
                return result.fail("not found", data={"pid": pid})
            return result.ok({"pid": pid, "name": value, "full_path": full_path})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def list_modules(pid: int, filter: str = "") -> str:
        """List process modules with base, size, name, and path."""
        try:
            ok, modules, message = _list_modules(pid)
            if not ok:
                return result.fail(message, data={"pid": pid})
            if filter:
                needle = filter.casefold()
                modules = [m for m in modules if needle in m["name"].casefold() or needle in m["path"].casefold()]
            return result.ok({"pid": pid, "count": len(modules), "modules": modules})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def resolve_export(pid: int, module_name: str, func_name: str) -> str:
        """Resolve exported function address by module name and function name."""
        try:
            addr = driver.call(driver.GetProcAddressEx, pid, module_name.encode("utf-8"), func_name.encode("utf-8"))
            if addr == 0:
                return result.fail("export not found", data={"pid": pid, "module": module_name, "function": func_name})
            return result.ok({"pid": pid, "module": module_name, "function": func_name, "address": f"0x{addr:X}", "address_int": addr})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def resolve_export_by_base(pid: int, module_base: str, func_name: str) -> str:
        """Resolve exported function address by module base and function name."""
        try:
            base = _addr(module_base)
            addr = driver.call(driver.GetRemoteProcAddress, pid, base, func_name.encode("utf-8"))
            if addr == 0:
                return result.fail("export not found", data={"pid": pid, "module_base": f"0x{base:X}", "function": func_name})
            return result.ok({"pid": pid, "module_base": f"0x{base:X}", "function": func_name, "address": f"0x{addr:X}", "address_int": addr})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def enum_threads(pid: int) -> str:
        """Enumerate thread IDs for a process through AD driver."""
        try:
            text = _decode_driver_string(driver.call(driver.EnumThreads, pid))
            tids = [int(x) for x in text.split() if x.strip().isdigit()]
            if tids:
                return result.ok({"pid": pid, "count": len(tids), "threads": tids, "source": "driver"})
            ok, threads, message = _enum_threads_toolhelp(pid)
            if not ok:
                return result.fail(message, data={"pid": pid, "driver_text": text})
            return result.ok({"pid": pid, "count": len(threads), "threads": [x["tid"] for x in threads], "thread_info": threads, "source": "toolhelp_fallback"})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def get_thread_info(tid: int) -> str:
        """Get thread start address and state through AD driver."""
        try:
            start = driver.call(driver.GetThreadStartAddress, tid)
            state = driver.call(driver.GetThreadState, tid)
            if start == 0 and state < 0:
                return result.fail("thread not found", data={"tid": tid})
            return result.ok({"tid": tid, "start_address": f"0x{start:X}", "start_address_int": start, "state": state})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def inject_dll_by_path(pid: int, dll_path: str) -> str:
        """APC inject DLL by file path. DLL return: 0=success, nonzero=NTSTATUS/error code."""
        try:
            if not os.path.exists(dll_path):
                return result.fail("file not found", data={"dll_path": dll_path})
            ret = driver.call(driver.ApcInjectDllByPath, pid, dll_path.encode("utf-8"))
            if ret != 0:
                return result.fail("inject failed", code=ret, data={"pid": pid, "dll_path": dll_path})
            return result.ok({"pid": pid, "dll_path": dll_path})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def inject_dll_by_data(pid: int, dll_path: str) -> str:
        """Memory inject DLL from file data. DLL return: 0=success, nonzero=INJECT_ERR_xxx."""
        try:
            if not os.path.exists(dll_path):
                return result.fail("file not found", data={"dll_path": dll_path})
            with open(dll_path, "rb") as f:
                data = f.read()
            buf = ctypes.create_string_buffer(data, len(data))
            ret = driver.call(driver.InjectDllByData, pid, buf, len(data))
            if ret != 0:
                return result.fail("inject failed", code=ret, data={"pid": pid, "dll_path": dll_path, "size": len(data)})
            return result.ok({"pid": pid, "dll_path": dll_path, "size": len(data)})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def hide_module(pid: int, dll_base: str) -> str:
        """Hide module by base address."""
        try:
            base = _addr(dll_base)
            ret = driver.call(driver.HideModule, pid, base)
            if ret != 1:
                return result.fail("hide module failed", code=ret, data={"pid": pid, "dll_base": f"0x{base:X}"})
            return result.ok({"pid": pid, "dll_base": f"0x{base:X}"})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def remote_call(
        pid: int,
        func_addr: str,
        arg1: int = 0,
        arg2: int = 0,
        arg3: int = 0,
        arg4: int = 0,
        arg5: int = 0,
        arg6: int = 0,
        arg7: int = 0,
        arg8: int = 0,
        mode: int = 0,
        float_args: int = 0,
        timeout_ms: int = 5000,
    ) -> str:
        """Remote call function. mode: 0=sync 1=async. float_args is bitmask."""
        try:
            addr = _addr(func_addr)
            ret_val = ctypes.c_uint64(0)
            call_result = driver.call(
                driver.RemoteCallS,
                pid,
                addr,
                arg1,
                arg2,
                arg3,
                arg4,
                arg5,
                arg6,
                arg7,
                arg8,
                mode,
                float_args,
                timeout_ms,
                ctypes.byref(ret_val),
            )
            payload = {"pid": pid, "function": f"0x{addr:X}", "result": f"0x{call_result:X}", "return_value": f"0x{ret_val.value:X}", "return_value_int": ret_val.value}
            if call_result != 0:
                return result.fail("remote call failed", code=call_result, data=payload)
            return result.ok(payload)
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def dump_module(pid: int, module_name: str, output_path: str, fix_pe: bool = True, mode: int = 0) -> str:
        """Dump process module to file."""
        try:
            parent = os.path.dirname(os.path.abspath(output_path))
            if parent:
                os.makedirs(parent, exist_ok=True)
            ret = driver.call(
                driver.DumpModule,
                pid,
                module_name.encode("utf-8"),
                output_path.encode("utf-8"),
                1 if fix_pe else 0,
                mode,
            )
            payload = {"pid": pid, "module": module_name, "output_path": output_path, "fix_pe": fix_pe, "mode": mode}
            if os.path.exists(output_path):
                payload.update({"size": os.path.getsize(output_path), "sha256": _sha256_file(output_path)})
            if ret != 1:
                return result.fail("dump failed", code=ret, data=payload)
            return result.ok(payload)
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def dump_module_ex(pid: int, module_name: str, output_dir: str = "", fix_pe: bool = True, mode: int = 0) -> str:
        """Dump process module using an automatic output path and return metadata."""
        try:
            output_path = _module_default_output(pid, module_name, output_dir)
            ret = driver.call(
                driver.DumpModule,
                pid,
                module_name.encode("utf-8"),
                output_path.encode("utf-8"),
                1 if fix_pe else 0,
                mode,
            )
            payload = {"pid": pid, "module": module_name, "output_path": output_path, "fix_pe": fix_pe, "mode": mode}
            if os.path.exists(output_path):
                payload.update({"size": os.path.getsize(output_path), "sha256": _sha256_file(output_path)})
            if ret != 1:
                return result.fail("dump failed", code=ret, data=payload)
            return result.ok(payload)
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def dump_kernel_module(driver_name: str, output_path: str, fix_pe: bool = True) -> str:
        """Dump kernel driver to file."""
        try:
            parent = os.path.dirname(os.path.abspath(output_path))
            if parent:
                os.makedirs(parent, exist_ok=True)
            ret = driver.call(driver.DumpKernelModule, driver_name.encode("utf-8"), output_path.encode("utf-8"), 1 if fix_pe else 0)
            payload = {"driver_name": driver_name, "output_path": output_path, "fix_pe": fix_pe}
            if os.path.exists(output_path):
                payload.update({"size": os.path.getsize(output_path), "sha256": _sha256_file(output_path)})
            if ret != 1:
                return result.fail("dump failed", code=ret, data=payload)
            return result.ok(payload)
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def force_delete(path: str) -> str:
        """Force delete a file or directory (kernel-level). Requires absolute path."""
        try:
            ok = driver.call(driver.ForceDelete, path.encode("utf-8"))
            if not ok:
                return result.fail("force delete failed", data={"path": path})
            return result.ok({"path": path})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def suspend_thread(tid: int) -> str:
        """Suspend a thread by TID (kernel-level)."""
        try:
            ret = driver.call(driver.SuspendThreadEx, tid)
            if ret < 0:
                return result.fail("suspend thread failed", code=ret, data={"tid": tid})
            return result.ok({"tid": tid, "previous_suspend_count": ret})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def resume_thread(tid: int) -> str:
        """Resume a thread by TID (kernel-level)."""
        try:
            ret = driver.call(driver.ResumeThreadEx, tid)
            if ret < 0:
                return result.fail("resume thread failed", code=ret, data={"tid": tid})
            return result.ok({"tid": tid, "previous_suspend_count": ret})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def terminate_thread(tid: int) -> str:
        """Terminate a thread by TID (kernel-level)."""
        try:
            ret = driver.call(driver.TerminateThreadEx, tid)
            if ret < 0:
                return result.fail("terminate thread failed", code=ret, data={"tid": tid})
            return result.ok({"tid": tid})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def hide_process(pid: int, unlink_ex: bool = False) -> str:
        """Hide a process (kernel-level). unlink_ex=1 for deep unlink; must unhide before exit."""
        try:
            ret = driver.call(driver.HideProcess, pid, 1 if unlink_ex else 0)
            if ret != 1:
                return result.fail("hide process failed", code=ret, data={"pid": pid})
            return result.ok({"pid": pid, "unlink_ex": unlink_ex})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def unhide_process(pid: int) -> str:
        """Restore a hidden process."""
        try:
            ret = driver.call(driver.UnhideProcess, pid)
            if ret != 1:
                return result.fail("unhide process failed", code=ret, data={"pid": pid})
            return result.ok({"pid": pid})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def protect_process(pid: int) -> str:
        """Protect a process (kernel-level anti-kill)."""
        try:
            ret = driver.call(driver.ProtectProcess, pid)
            if ret != 1:
                return result.fail("protect process failed", code=ret, data={"pid": pid})
            return result.ok({"pid": pid})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def unprotect_process(pid: int) -> str:
        """Remove process protection."""
        try:
            ret = driver.call(driver.UnprotectProcess, pid)
            if ret != 1:
                return result.fail("unprotect process failed", code=ret, data={"pid": pid})
            return result.ok({"pid": pid})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def elevate_process(pid: int) -> str:
        """Elevate a process to SYSTEM token."""
        try:
            ret = driver.call(driver.ElevateProcess, pid)
            if ret != 1:
                return result.fail("elevate process failed", code=ret, data={"pid": pid})
            return result.ok({"pid": pid})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def load_exe_memory(pid: int, exe_path: str) -> str:
        """Load an EXE into process memory and execute it."""
        try:
            with open(exe_path, "rb") as f:
                exe_data = f.read()
            buf = ctypes.create_string_buffer(exe_data, len(exe_data))
            ret = driver.call(driver.LoadExeMemory, pid, buf, len(exe_data))
            if ret != 0:
                return result.fail("load exe failed", code=ret, data={"pid": pid, "exe_path": exe_path, "size": len(exe_data)})
            return result.ok({"pid": pid, "exe_path": exe_path, "size": len(exe_data)})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def anti_screenshot(hwnd: str, enable: bool = True) -> str:
        """Enable or disable anti-screenshot protection for a window. hwnd: window handle. Use hwnd=0 to disable all."""
        try:
            hwnd_int = _addr(hwnd)
            ret = driver.call(driver.AntiScreenshot, hwnd_int, 1 if enable else 0)
            if ret != 1:
                return result.fail("anti screenshot failed", code=ret, data={"hwnd": f"0x{hwnd_int:X}", "enable": enable})
            return result.ok({"hwnd": f"0x{hwnd_int:X}", "enable": enable})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def spoof_disk_serial(action: int = 2) -> str:
        """Manage disk serial number spoofing. action: 0=disable, 1=enable, 2=query status."""
        try:
            if action not in (0, 1, 2):
                return result.fail("action must be 0, 1, or 2", data={"action": action})
            ret = int(driver.call(driver.SpoofDiskSerial, action))
            if action == 2:
                return result.ok({"action": action, "status": ret})
            if ret == 0:
                return result.fail("spoof disk serial failed", code=ret, data={"action": action})
            return result.ok({"action": action, "result": ret})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def remote_execute(pid: int, address: str) -> str:
        """Execute code at remote address via thread hijack."""
        try:
            addr = _addr(address)
            ok = driver.call(driver.RemoteExecute, pid, addr)
            if not ok:
                return result.fail("remote execute failed", data={"pid": pid, "address": f"0x{addr:X}"})
            return result.ok({"pid": pid, "address": f"0x{addr:X}"})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def remote_create_thread(pid: int, address: str, param: int = 0, mode: int = 0) -> str:
        """Create a remote thread at address. mode: 0=default."""
        try:
            addr = _addr(address)
            ok = driver.call(driver.RemoteCreateThread, pid, addr, param, mode)
            if not ok:
                return result.fail("remote create thread failed", data={"pid": pid, "address": f"0x{addr:X}"})
            return result.ok({"pid": pid, "address": f"0x{addr:X}", "param": param, "mode": mode})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def protect_window(hwnd: str, enable: bool = True) -> str:
        """Enable or disable window protection. hwnd: window handle (use 0 to disable all). Must call from GUI thread context."""
        try:
            hwnd_int = _addr(hwnd)
            ret = driver.call(driver.ProtectWindow, hwnd_int, 1 if enable else 0)
            if ret != 1:
                return result.fail("protect window failed", code=ret, data={"hwnd": f"0x{hwnd_int:X}", "enable": enable})
            return result.ok({"hwnd": f"0x{hwnd_int:X}", "enable": enable})
        except Exception as exc:
            return result.exception(exc)
