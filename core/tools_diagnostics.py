"""MCP and driver diagnostics."""

from __future__ import annotations

import os
import platform
import threading
from importlib.metadata import PackageNotFoundError, version

from . import driver
from . import result


def _mcp_sdk_version() -> str:
    try:
        return version("mcp")
    except PackageNotFoundError:
        return "not installed"


def _config_info() -> dict:
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.txt")
    exists = os.path.exists(path)
    size = os.path.getsize(path) if exists else 0
    return {"path": path, "exists": exists, "size": size, "empty": exists and size == 0}


def register(mcp):
    @mcp.tool()
    def ad_status() -> str:
        """Return MCP, DLL, config, and export binding status."""
        try:
            return result.ok(
                {
                    "addriver_version": "8.0",
                    "mcp_sdk": {
                        "installed": _mcp_sdk_version(),
                        "required": ">=2.0,<3.0",
                    },
                    "python": platform.python_version(),
                    "platform": platform.platform(),
                    "architecture": platform.architecture()[0],
                    "config": _config_info(),
                    "driver": driver.get_dll_info(),
                }
            )
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def driver_health() -> str:
        """Run a lightweight driver health check using GetHWID."""
        try:
            info = driver.get_dll_info()
            health = {"dll": info, "config": _config_info(), "get_hwid_ok": False, "hwid_length": 0}
            try:
                hwid = driver.call(driver.GetHWID)
                if hwid:
                    decoded = hwid.decode("utf-8", errors="replace")
                    health["get_hwid_ok"] = True
                    health["hwid_length"] = len(decoded)
            except Exception as exc:
                health["get_hwid_error"] = str(exc)
            return result.ok(health)
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def shutdown_server(delay_ms: int = 200) -> str:
        """Shutdown this MCP server process after returning the response."""
        try:
            delay = max(0, delay_ms) / 1000.0

            def _exit_later():
                os._exit(0)

            threading.Timer(delay, _exit_later).start()
            return result.ok({"delay_ms": delay_ms}, message="server shutdown scheduled")
        except Exception as exc:
            return result.exception(exc)
