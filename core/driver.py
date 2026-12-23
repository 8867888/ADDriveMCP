"""ADDriver DLL loader, export mapping, and ctypes declarations."""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import threading
from typing import Any


_dir = os.path.dirname(os.path.abspath(__file__))
_map_path = os.path.join(_dir, "exports_map.json")
_default_dll_name = "ADOIOx64.dll"

_initialized = False
_call_lock = threading.RLock()
_missing_exports: dict[str, str] = {}


class MissingExport:
    """Callable placeholder that lets the MCP server start with a clear error."""

    def __init__(self, logical_name: str, export_name: str):
        self.logical_name = logical_name
        self.export_name = export_name
        self.argtypes: Any = None
        self.restype: Any = None

    def __call__(self, *args: Any) -> Any:
        raise RuntimeError(
            f"DLL export missing: {self.logical_name} -> {self.export_name}"
        )


def _load_export_map() -> tuple[str, dict[str, str]]:
    if not os.path.exists(_map_path):
        return _default_dll_name, {}
    # utf-8-sig tolerates a BOM written by Notepad/PowerShell editors.
    with open(_map_path, "r", encoding="utf-8-sig") as f:
        data = json.load(f)
    dll_name = str(data.get("dll") or _default_dll_name)
    exports = data.get("exports") or {}
    if not isinstance(exports, dict):
        exports = {}
    return dll_name, {str(k): str(v) for k, v in exports.items() if v}


_dll_name, _exports = _load_export_map()
_dll_path = os.path.join(_dir, _dll_name)
try:
    dll = ctypes.WinDLL(_dll_path)
except OSError as e:
    _dll_load_error = str(e)
    _missing_exports["__dll_load__"] = _dll_path
    # Create a dummy so the server can start; all exports become MissingExport
    dll = type("_DummyDll", (), {"__getattr__": lambda self, name: None})()


def _bind(logical_name: str):
    export_name = _exports.get(logical_name, logical_name)
    try:
        func = getattr(dll, export_name)
        if func is None:
            raise AttributeError
        return func
    except AttributeError:
        _missing_exports[logical_name] = export_name
        return MissingExport(logical_name, export_name)


def call(fn, *args):
    """Serialize all DLL calls at the Python boundary."""
    with _call_lock:
        return fn(*args)


def is_initialized() -> bool:
    return _initialized


def require_initialized() -> None:
    """Raise a clear error instead of letting a raw DLL call fail obscurely."""
    if not _initialized:
        raise RuntimeError(
            "driver not initialized; call init_driver first (config.txt must contain the card key)"
        )


def get_export_name(logical_name: str) -> str:
    return _exports.get(logical_name, logical_name)


def _sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def get_dll_info() -> dict[str, Any]:
    info: dict[str, Any] = {
        "dll_name": _dll_name,
        "dll_path": _dll_path,
        "dll_exists": os.path.exists(_dll_path),
        "map_path": _map_path,
        "map_exists": os.path.exists(_map_path),
        "initialized": _initialized,
        "missing_exports": dict(_missing_exports),
    }
    if info["dll_exists"]:
        # Report size and hash so a swapped/tampered DLL is visible in ad_status.
        info["dll_size"] = os.path.getsize(_dll_path)
        try:
            info["dll_sha256"] = _sha256_file(_dll_path)
        except OSError as exc:
            info["dll_sha256_error"] = str(exc)
    return info


def _resolve_config_path() -> str:
    """config.txt if present, else the shipped config.example.txt template.

    The template contains a directly usable card key, so a fresh clone can
    initialize without any manual file copying; writing your own key into
    config.txt always takes precedence when the file exists.
    """
    config_path = os.path.join(_dir, "config.txt")
    if os.path.exists(config_path):
        return config_path
    example_path = os.path.join(_dir, "config.example.txt")
    return example_path if os.path.exists(example_path) else config_path


def init_driver(route: int = 0) -> tuple[bool, str]:
    """Read card key from config.txt (falling back to config.example.txt) and init driver.

    route selects the VerifyCard route (see ADOIO.h SetRoute): 0 is the
    default route (no SetRoute call needed), 1 is the overseas route and
    requires SetRoute(1) to be called *before* VerifyCard. Overseas users
    must pass route=1 or card verification will fail.
    """
    global _initialized
    if isinstance(route, bool) or route not in (0, 1):
        return False, f"invalid route: {route!r} (expected 0=default, 1=overseas)"
    config_path = _resolve_config_path()
    if not os.path.exists(config_path):
        return False, f"config.txt not found: {config_path}"
    # utf-8-sig keeps a BOM from becoming part of the card key.
    with open(config_path, "r", encoding="utf-8-sig") as f:
        card_key = f.read().strip()
    if not card_key:
        return False, "config.txt is empty"
    if route == 1:
        call(SetRoute, 1)
    ret = call(VerifyCard, card_key.encode("utf-8"))
    if ret == 200:
        _initialized = True
        return True, f"driver init ok (200), route={route}"
    return False, f"driver init failed ret={ret}, route={route}"


# ============================================================
# Init
# ============================================================
GetHWID = _bind("GetHWID")
GetHWID.argtypes = []
GetHWID.restype = ctypes.c_char_p

VerifyCard = _bind("VerifyCard")
VerifyCard.argtypes = [ctypes.c_char_p]
VerifyCard.restype = ctypes.c_int

# ============================================================
# Memory R/W
# ============================================================
ReadMemory = _bind("ReadMemory")
ReadMemory.argtypes = [
    ctypes.c_ulong,
    ctypes.c_uint64,
    ctypes.c_void_p,
    ctypes.c_ulong,
    ctypes.c_ulong,
]
ReadMemory.restype = ctypes.c_int

WriteMemory = _bind("WriteMemory")
WriteMemory.argtypes = [
    ctypes.c_ulong,
    ctypes.c_uint64,
    ctypes.c_void_p,
    ctypes.c_ulong,
    ctypes.c_ulong,
]
WriteMemory.restype = ctypes.c_int

ReadPhysicalMemory = _bind("ReadPhysicalMemory")
ReadPhysicalMemory.argtypes = [ctypes.c_uint64, ctypes.c_void_p, ctypes.c_ulong]
ReadPhysicalMemory.restype = ctypes.c_int

WritePhysicalMemory = _bind("WritePhysicalMemory")
WritePhysicalMemory.argtypes = [ctypes.c_uint64, ctypes.c_void_p, ctypes.c_ulong]
WritePhysicalMemory.restype = ctypes.c_int

AllocMemory = _bind("AllocMemory")
AllocMemory.argtypes = [ctypes.c_ulong, ctypes.c_uint64, ctypes.c_ulong, ctypes.c_ulong]
AllocMemory.restype = ctypes.c_uint64

FreeMemory = _bind("FreeMemory")
FreeMemory.argtypes = [ctypes.c_ulong, ctypes.c_uint64]
FreeMemory.restype = ctypes.c_int

# ============================================================
# Module & Process
# ============================================================
GetModuleAddress = _bind("GetModuleAddress")
GetModuleAddress.argtypes = [ctypes.c_ulong, ctypes.c_char_p]
GetModuleAddress.restype = ctypes.c_uint64

GetMainModuleBase = _bind("GetMainModuleBase")
GetMainModuleBase.argtypes = [ctypes.c_ulong]
GetMainModuleBase.restype = ctypes.c_uint64

DecryptCr3 = _bind("DecryptCr3")
DecryptCr3.argtypes = [ctypes.c_ulong]
DecryptCr3.restype = ctypes.c_uint64

# ============================================================
# Process Operations
# ============================================================
ForceDelete = _bind("ForceDelete")
ForceDelete.argtypes = [ctypes.c_char_p]
ForceDelete.restype = ctypes.c_int

HideProcess = _bind("HideProcess")
HideProcess.argtypes = [ctypes.c_ulong, ctypes.c_ulong]
HideProcess.restype = ctypes.c_ulong

UnhideProcess = _bind("UnhideProcess")
UnhideProcess.argtypes = [ctypes.c_ulong]
UnhideProcess.restype = ctypes.c_ulong

ProtectProcess = _bind("ProtectProcess")
ProtectProcess.argtypes = [ctypes.c_ulong]
ProtectProcess.restype = ctypes.c_ulong

UnprotectProcess = _bind("UnprotectProcess")
UnprotectProcess.argtypes = [ctypes.c_ulong]
UnprotectProcess.restype = ctypes.c_ulong

ElevateProcess = _bind("ElevateProcess")
ElevateProcess.argtypes = [ctypes.c_ulong]
ElevateProcess.restype = ctypes.c_ulong

LoadExeMemory = _bind("LoadExeMemory")
LoadExeMemory.argtypes = [ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong]
LoadExeMemory.restype = ctypes.c_ulong

AntiScreenshot = _bind("AntiScreenshot")
AntiScreenshot.argtypes = [ctypes.c_uint64, ctypes.c_ulong]
AntiScreenshot.restype = ctypes.c_ulong

SpoofDiskSerial = _bind("SpoofDiskSerial")
SpoofDiskSerial.argtypes = [ctypes.c_ulong]
SpoofDiskSerial.restype = ctypes.c_ulong

GetRemoteProcAddress = _bind("GetRemoteProcAddress")
GetRemoteProcAddress.argtypes = [ctypes.c_ulong, ctypes.c_uint64, ctypes.c_char_p]
GetRemoteProcAddress.restype = ctypes.c_uint64

GetProcAddressEx = _bind("GetProcAddressEx")
GetProcAddressEx.argtypes = [ctypes.c_ulong, ctypes.c_char_p, ctypes.c_char_p]
GetProcAddressEx.restype = ctypes.c_uint64

GetProcessName = _bind("GetProcessName")
GetProcessName.argtypes = [ctypes.c_ulong, ctypes.c_int]
GetProcessName.restype = ctypes.c_char_p

GetProcessIdByName = _bind("GetProcessIdByName")
GetProcessIdByName.argtypes = [ctypes.c_char_p]
GetProcessIdByName.restype = ctypes.c_char_p

EnumThreads = _bind("EnumThreads")
EnumThreads.argtypes = [ctypes.c_ulong]
EnumThreads.restype = ctypes.c_char_p

GetThreadStartAddress = _bind("GetThreadStartAddress")
GetThreadStartAddress.argtypes = [ctypes.c_ulong]
GetThreadStartAddress.restype = ctypes.c_uint64

GetThreadState = _bind("GetThreadState")
GetThreadState.argtypes = [ctypes.c_ulong]
GetThreadState.restype = ctypes.c_int

# ============================================================
# Scanning & VAD
# ============================================================
PatternScan = _bind("PatternScan")
PatternScan.argtypes = [
    ctypes.c_ulong,
    ctypes.c_void_p,
    ctypes.POINTER(ctypes.c_uint64),
    ctypes.c_ulong,
    ctypes.c_uint64,
    ctypes.c_uint64,
    ctypes.c_long,
]
PatternScan.restype = ctypes.c_ulong

EnumVad = _bind("EnumVad")
EnumVad.argtypes = [ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong]
EnumVad.restype = ctypes.c_ulong

QueryVad = _bind("QueryVad")
QueryVad.argtypes = [ctypes.c_ulong, ctypes.c_uint64, ctypes.c_void_p]
QueryVad.restype = ctypes.c_int

ProtectVad = _bind("ProtectVad")
ProtectVad.argtypes = [ctypes.c_ulong, ctypes.c_uint64, ctypes.c_ulong]
ProtectVad.restype = ctypes.c_ulong

# ============================================================
# Injection & Remote Call
# ============================================================
InjectDllByData = _bind("InjectDllByData")
InjectDllByData.argtypes = [ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong]
InjectDllByData.restype = ctypes.c_ulong

ApcInjectDllByPath = _bind("ApcInjectDllByPath")
ApcInjectDllByPath.argtypes = [ctypes.c_ulong, ctypes.c_char_p]
ApcInjectDllByPath.restype = ctypes.c_ulong

ApcInjectDllMemory = _bind("ApcInjectDllMemory")
ApcInjectDllMemory.argtypes = [ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong]
ApcInjectDllMemory.restype = ctypes.c_ulong

HideModule = _bind("HideModule")
HideModule.argtypes = [ctypes.c_ulong, ctypes.c_uint64]
HideModule.restype = ctypes.c_ulong

RemoteCallS = _bind("RemoteCallS")
RemoteCallS.argtypes = [
    ctypes.c_ulong,
    ctypes.c_uint64,
    ctypes.c_uint64,
    ctypes.c_uint64,
    ctypes.c_uint64,
    ctypes.c_uint64,
    ctypes.c_uint64,
    ctypes.c_uint64,
    ctypes.c_uint64,
    ctypes.c_uint64,
    ctypes.c_ulong,
    ctypes.c_ulong,
    ctypes.c_ulong,
    ctypes.POINTER(ctypes.c_uint64),
]
RemoteCallS.restype = ctypes.c_uint64

# ============================================================
# Module Dump
# ============================================================
DumpModule = _bind("DumpModule")
DumpModule.argtypes = [
    ctypes.c_ulong,
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.c_ulong,
    ctypes.c_ulong,
]
DumpModule.restype = ctypes.c_int

DumpKernelModule = _bind("DumpKernelModule")
DumpKernelModule.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_ulong]
DumpKernelModule.restype = ctypes.c_int

# ============================================================
# Mouse & Keyboard
# ============================================================
MoveMouse = _bind("MoveMouse")
MoveMouse.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
MoveMouse.restype = ctypes.c_int

ClicMouse = _bind("ClicMouse")
ClicMouse.argtypes = [ctypes.c_ulong, ctypes.c_ulong]
ClicMouse.restype = ctypes.c_int

MouseWheel = _bind("MouseWheel")
MouseWheel.argtypes = [ctypes.c_int]
MouseWheel.restype = ctypes.c_int

ClicKeyBoard = _bind("ClicKeyBoard")
ClicKeyBoard.argtypes = [ctypes.c_ulong, ctypes.c_ulong]
ClicKeyBoard.restype = ctypes.c_int

# ============================================================
# Screen
# ============================================================
GetPhysicalScreenWidth = _bind("GetPhysicalScreenWidth")
GetPhysicalScreenWidth.argtypes = []
GetPhysicalScreenWidth.restype = ctypes.c_int

GetPhysicalScreenHeight = _bind("GetPhysicalScreenHeight")
GetPhysicalScreenHeight.argtypes = []
GetPhysicalScreenHeight.restype = ctypes.c_int

GetPhysicalMouseX = _bind("GetPhysicalMouseX")
GetPhysicalMouseX.argtypes = []
GetPhysicalMouseX.restype = ctypes.c_int

GetPhysicalMouseY = _bind("GetPhysicalMouseY")
GetPhysicalMouseY.argtypes = []
GetPhysicalMouseY.restype = ctypes.c_int

# ============================================================
# Window operations
# ============================================================
HwndToPid = _bind("HwndToPid")
HwndToPid.argtypes = [ctypes.c_uint64]
HwndToPid.restype = ctypes.c_ulong

GetCursorHwnd = _bind("GetCursorHwnd")
GetCursorHwnd.argtypes = []
GetCursorHwnd.restype = ctypes.c_uint64

GetCursorWindowPid = _bind("GetCursorWindowPid")
GetCursorWindowPid.argtypes = []
GetCursorWindowPid.restype = ctypes.c_ulong

# ============================================================
# Thread Operations
# ============================================================
SuspendThreadEx = _bind("SuspendThreadEx")
SuspendThreadEx.argtypes = [ctypes.c_ulong]
SuspendThreadEx.restype = ctypes.c_int

ResumeThreadEx = _bind("ResumeThreadEx")
ResumeThreadEx.argtypes = [ctypes.c_ulong]
ResumeThreadEx.restype = ctypes.c_int

TerminateThreadEx = _bind("TerminateThreadEx")
TerminateThreadEx.argtypes = [ctypes.c_ulong]
TerminateThreadEx.restype = ctypes.c_int

# ============================================================
# Remote Execution
# ============================================================
RemoteExecute = _bind("RemoteExecute")
RemoteExecute.argtypes = [ctypes.c_ulong, ctypes.c_uint64]
RemoteExecute.restype = ctypes.c_int

RemoteCreateThread = _bind("RemoteCreateThread")
RemoteCreateThread.argtypes = [ctypes.c_ulong, ctypes.c_uint64, ctypes.c_uint64, ctypes.c_ulong]
RemoteCreateThread.restype = ctypes.c_int

# ============================================================
# Window Protection
# ============================================================
ProtectWindow = _bind("ProtectWindow")
ProtectWindow.argtypes = [ctypes.c_uint64, ctypes.c_ulong]
ProtectWindow.restype = ctypes.c_ulong

# ============================================================
# WebSocket
# ============================================================
DrvWsConnect = _bind("DrvWsConnect")
DrvWsConnect.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p]
DrvWsConnect.restype = ctypes.c_int

DrvWsSend = _bind("DrvWsSend")
DrvWsSend.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
DrvWsSend.restype = ctypes.c_int

DrvWsDisconnect = _bind("DrvWsDisconnect")
DrvWsDisconnect.argtypes = []
DrvWsDisconnect.restype = None

DrvWsStatus = _bind("DrvWsStatus")
DrvWsStatus.argtypes = []
DrvWsStatus.restype = ctypes.c_int

# ============================================================
# HTTP
# ============================================================
DrvHttpGet = _bind("DrvHttpGet")
DrvHttpGet.argtypes = [
    ctypes.c_char_p,
    ctypes.c_int,
    ctypes.c_char_p,
    ctypes.c_void_p,
    ctypes.c_int,
    ctypes.POINTER(ctypes.c_int),
]
DrvHttpGet.restype = ctypes.c_int

DrvHttpPost = _bind("DrvHttpPost")
DrvHttpPost.argtypes = [
    ctypes.c_char_p,
    ctypes.c_int,
    ctypes.c_char_p,
    ctypes.c_void_p,
    ctypes.c_int,
    ctypes.c_void_p,
    ctypes.c_int,
    ctypes.POINTER(ctypes.c_int),
]
DrvHttpPost.restype = ctypes.c_int

DrvHttpPostEx = _bind("DrvHttpPostEx")
DrvHttpPostEx.argtypes = [
    ctypes.c_char_p,
    ctypes.c_int,
    ctypes.c_char_p,
    ctypes.c_char_p,
    ctypes.c_void_p,
    ctypes.c_int,
    ctypes.c_void_p,
    ctypes.c_int,
    ctypes.POINTER(ctypes.c_int),
    ctypes.c_void_p,
    ctypes.c_int,
    ctypes.POINTER(ctypes.c_int),
]
DrvHttpPostEx.restype = ctypes.c_int

DrvHttpGetEx = _bind("DrvHttpGetEx")
DrvHttpGetEx.argtypes = [
    ctypes.c_char_p,
    ctypes.c_int,
    ctypes.c_char_p,
    ctypes.c_char_p,
    ctypes.c_void_p,
    ctypes.c_int,
    ctypes.POINTER(ctypes.c_int),
    ctypes.c_void_p,
    ctypes.c_int,
    ctypes.POINTER(ctypes.c_int),
]
DrvHttpGetEx.restype = ctypes.c_int

# ============================================================
# VT (Virtualization Technology)
# ============================================================
VtInit = _bind("VtInit")
VtInit.argtypes = [ctypes.c_int]
VtInit.restype = ctypes.c_ulong

VtShutdown = _bind("VtShutdown")
VtShutdown.argtypes = []
VtShutdown.restype = ctypes.c_ulong

VtStatus = _bind("VtStatus")
VtStatus.argtypes = []
VtStatus.restype = ctypes.c_ulong

VtEptHook = _bind("VtEptHook")
VtEptHook.argtypes = [
    ctypes.c_ulong,
    ctypes.c_uint64,
    ctypes.c_void_p,
    ctypes.c_ulong,
    ctypes.c_ulong,
    ctypes.c_ulong,
]
VtEptHook.restype = ctypes.c_ulong

VtEptHookKernel = _bind("VtEptHookKernel")
VtEptHookKernel.argtypes = [
    ctypes.c_uint64,
    ctypes.c_void_p,
    ctypes.c_ulong,
    ctypes.c_ulong,
    ctypes.c_ulong,
]
VtEptHookKernel.restype = ctypes.c_ulong

VtEptUnhook = _bind("VtEptUnhook")
VtEptUnhook.argtypes = [ctypes.c_ulong, ctypes.c_uint64]
VtEptUnhook.restype = ctypes.c_ulong

VtHookLog = _bind("VtHookLog")
VtHookLog.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
VtHookLog.restype = ctypes.c_ulong

VtReadMemory = _bind("VtReadMemory")
VtReadMemory.argtypes = [ctypes.c_ulong, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_ulong]
VtReadMemory.restype = ctypes.c_int

VtWriteMemory = _bind("VtWriteMemory")
VtWriteMemory.argtypes = [ctypes.c_ulong, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_ulong]
VtWriteMemory.restype = ctypes.c_int

VtReadPhysicalMemory = _bind("VtReadPhysicalMemory")
VtReadPhysicalMemory.argtypes = [ctypes.c_uint64, ctypes.c_void_p, ctypes.c_ulong]
VtReadPhysicalMemory.restype = ctypes.c_int

VtWritePhysicalMemory = _bind("VtWritePhysicalMemory")
VtWritePhysicalMemory.argtypes = [ctypes.c_uint64, ctypes.c_void_p, ctypes.c_ulong]
VtWritePhysicalMemory.restype = ctypes.c_int

VtMemHide = _bind("VtMemHide")
VtMemHide.argtypes = [ctypes.c_ulong, ctypes.c_uint64]
VtMemHide.restype = ctypes.c_ulong

VtMemUnhide = _bind("VtMemUnhide")
VtMemUnhide.argtypes = [ctypes.c_ulong, ctypes.c_uint64]
VtMemUnhide.restype = ctypes.c_ulong

VtVadHide = _bind("VtVadHide")
VtVadHide.argtypes = [ctypes.c_ulong, ctypes.c_uint64]
VtVadHide.restype = ctypes.c_ulong

VtVadUnhide = _bind("VtVadUnhide")
VtVadUnhide.argtypes = [ctypes.c_ulong, ctypes.c_uint64]
VtVadUnhide.restype = ctypes.c_ulong

VtPpeptRegister = _bind("VtPpeptRegister")
VtPpeptRegister.argtypes = [ctypes.c_ulong]
VtPpeptRegister.restype = ctypes.c_ulong

VtPpeptUnregister = _bind("VtPpeptUnregister")
VtPpeptUnregister.argtypes = [ctypes.c_ulong]
VtPpeptUnregister.restype = ctypes.c_ulong

VtPpeptHook = _bind("VtPpeptHook")
VtPpeptHook.argtypes = [ctypes.c_ulong, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_ulong]
VtPpeptHook.restype = ctypes.c_ulong

VtSsdtHook = _bind("VtSsdtHook")
VtSsdtHook.argtypes = [ctypes.c_ulong]
VtSsdtHook.restype = ctypes.c_ulong

VtSsdtUnhook = _bind("VtSsdtUnhook")
VtSsdtUnhook.argtypes = [ctypes.c_ulong]
VtSsdtUnhook.restype = ctypes.c_ulong

VtSyscallHook = _bind("VtSyscallHook")
VtSyscallHook.argtypes = [ctypes.c_ulong]
VtSyscallHook.restype = ctypes.c_ulong

VtIdtHook = _bind("VtIdtHook")
VtIdtHook.argtypes = [ctypes.c_ulong]
VtIdtHook.restype = ctypes.c_ulong

VtIdtUnhook = _bind("VtIdtUnhook")
VtIdtUnhook.argtypes = [ctypes.c_ulong]
VtIdtUnhook.restype = ctypes.c_ulong

VtEnumModules = _bind("VtEnumModules")
VtEnumModules.argtypes = [ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong]
VtEnumModules.restype = ctypes.c_ulong

VtInjectDll = _bind("VtInjectDll")
VtInjectDll.argtypes = [ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong]
VtInjectDll.restype = ctypes.c_uint64

VtUnloadDll = _bind("VtUnloadDll")
VtUnloadDll.argtypes = [ctypes.c_ulong, ctypes.c_uint64, ctypes.c_uint64, ctypes.c_uint64]
VtUnloadDll.restype = ctypes.c_uint64

VtExecShellcode = _bind("VtExecShellcode")
VtExecShellcode.argtypes = [ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong]
VtExecShellcode.restype = ctypes.c_uint64

VtAllocMemory = _bind("VtAllocMemory")
VtAllocMemory.argtypes = [ctypes.c_ulong, ctypes.c_uint64, ctypes.c_ulong]
VtAllocMemory.restype = ctypes.c_uint64

VtFreeMemory = _bind("VtFreeMemory")
VtFreeMemory.argtypes = [ctypes.c_ulong, ctypes.c_uint64]
VtFreeMemory.restype = ctypes.c_int

VtGetModuleBase = _bind("VtGetModuleBase")
VtGetModuleBase.argtypes = [ctypes.c_ulong, ctypes.c_char_p]
VtGetModuleBase.restype = ctypes.c_uint64

VtRemoteExecute = _bind("VtRemoteExecute")
VtRemoteExecute.argtypes = [ctypes.c_ulong, ctypes.c_uint64]
VtRemoteExecute.restype = ctypes.c_int

# ============================================================
# Route / MSR / Kernel memory (ID95-ID107, signatures from ADOIO.h)
# ============================================================
SetRoute = _bind("SetRoute")
SetRoute.argtypes = [ctypes.c_int]
SetRoute.restype = None

ReadMsr = _bind("ReadMsr")
ReadMsr.argtypes = [ctypes.c_ulong, ctypes.POINTER(ctypes.c_uint64)]
ReadMsr.restype = ctypes.c_int

ReadMsrEx = _bind("ReadMsrEx")
ReadMsrEx.argtypes = [ctypes.c_ulong, ctypes.c_ulong, ctypes.POINTER(ctypes.c_uint64)]
ReadMsrEx.restype = ctypes.c_int

WriteMsr = _bind("WriteMsr")
WriteMsr.argtypes = [ctypes.c_ulong, ctypes.c_uint64]
WriteMsr.restype = ctypes.c_int

WriteMsrEx = _bind("WriteMsrEx")
WriteMsrEx.argtypes = [ctypes.c_ulong, ctypes.c_ulong, ctypes.c_uint64]
WriteMsrEx.restype = ctypes.c_int

GetKernelModuleBase = _bind("GetKernelModuleBase")
GetKernelModuleBase.argtypes = [ctypes.c_char_p]
GetKernelModuleBase.restype = ctypes.c_uint64

ReadKernelMemory = _bind("ReadKernelMemory")
ReadKernelMemory.argtypes = [ctypes.c_uint64, ctypes.c_void_p, ctypes.c_ulong]
ReadKernelMemory.restype = ctypes.c_int

WriteKernelMemory = _bind("WriteKernelMemory")
WriteKernelMemory.argtypes = [ctypes.c_uint64, ctypes.c_void_p, ctypes.c_ulong]
WriteKernelMemory.restype = ctypes.c_int

TerminateProcessByPid = _bind("TerminateProcessByPid")
TerminateProcessByPid.argtypes = [ctypes.c_ulong]
TerminateProcessByPid.restype = ctypes.c_ulong

SetProcessSignatureLevel = _bind("SetProcessSignatureLevel")
SetProcessSignatureLevel.argtypes = [ctypes.c_ulong, ctypes.c_ulong]
SetProcessSignatureLevel.restype = ctypes.c_ulong

AntiDebugProcess = _bind("AntiDebugProcess")
AntiDebugProcess.argtypes = [ctypes.c_ulong]
AntiDebugProcess.restype = ctypes.c_ulong

StripSeDebugPrivilege = _bind("StripSeDebugPrivilege")
StripSeDebugPrivilege.argtypes = [ctypes.c_ulong]
StripSeDebugPrivilege.restype = ctypes.c_ulong

# MEM_READ_BATCH_ITEM is a packed struct in ADOIO.h:
#   ULONG64 Address; PVOID Buffer; ULONG Size; ULONG Status;  (24 bytes on x64)
class MEM_READ_BATCH_ITEM(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("Address", ctypes.c_uint64),
        ("Buffer", ctypes.c_void_p),
        ("Size", ctypes.c_ulong),
        ("Status", ctypes.c_ulong),
    ]


ReadMemoryBatch = _bind("ReadMemoryBatch")
ReadMemoryBatch.argtypes = [
    ctypes.c_ulong,
    ctypes.POINTER(MEM_READ_BATCH_ITEM),
    ctypes.c_ulong,
    ctypes.c_ulong,
]
ReadMemoryBatch.restype = ctypes.c_ulong
