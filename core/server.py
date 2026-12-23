"""
ADDriver V8.0 MCP Server (MCP Python SDK 2.x)
Usage: python -m ADDriveMCP.core.server
"""

import os

from mcp.server import MCPServer
from . import driver
from . import result
from . import tools_memory
from . import tools_diagnostics, tools_scan, tools_vad, tools_snapshot
from . import tools_vt
from . import tools_process_query
from . import tools_kernel

mcp = MCPServer("ADDriver V8.0")

# ---- Init ----
@mcp.tool()
def init_driver(route: int = 0) -> str:
    """Init AD driver (auto-reads config.txt for card key). Must be called once before using driver features.

    route: 0 = default route, 1 = overseas route (calls SetRoute(1) before VerifyCard).
    Overseas users MUST pass route=1, otherwise card verification fails.
    """
    try:
        ok, msg = driver.init_driver(route=route)
        if not ok:
            return result.fail(msg, code="driver_init_failed")
        return result.ok({"initialized": True}, message=msg)
    except Exception as exc:
        return result.exception(exc)

@mcp.tool()
def get_hwid() -> str:
    """Get hardware ID (no driver init needed)"""
    try:
        value = driver.call(driver.GetHWID)
        if not value:
            return result.fail("failed")
        return result.ok({"hwid": value.decode("utf-8", errors="replace")})
    except Exception as exc:
        return result.exception(exc)

# ---- Register tool modules ----
tools_memory.register(mcp)
tools_diagnostics.register(mcp)
tools_scan.register(mcp)
tools_vad.register(mcp)
tools_snapshot.register(mcp)
tools_vt.register(mcp)
tools_process_query.register(mcp)
tools_kernel.register(mcp)

# tools_process / tools_network / tools_input / tools_screen are intentionally
# NOT registered: they expose process injection, remote execution, input
# synthesis, and destructive file operations that this server does not want to
# publish as MCP tools.  Registering one of them here would make all of its
# tools callable by any connected client.

def main() -> None:
    """Run the server. Transport is chosen by the ADDRIVE_MCP_TRANSPORT
    environment variable: stdio (default), streamable-http, or sse.
    HTTP transports bind ADDRIVE_MCP_HOST (default 127.0.0.1, localhost
    only) on ADDRIVE_MCP_PORT (default 34567) and have NO authentication:
    only expose them inside a trusted network/VM setup.
    """
    transport = os.environ.get("ADDRIVE_MCP_TRANSPORT", "stdio").strip().lower()
    if transport in ("", "stdio"):
        mcp.run()
    elif transport in ("http", "streamable-http", "streamable_http"):
        mcp.run(
            transport="streamable-http",
            host=os.environ.get("ADDRIVE_MCP_HOST", "127.0.0.1"),
            port=int(os.environ.get("ADDRIVE_MCP_PORT", "34567")),
        )
    elif transport == "sse":
        mcp.run(
            transport="sse",
            host=os.environ.get("ADDRIVE_MCP_HOST", "127.0.0.1"),
            port=int(os.environ.get("ADDRIVE_MCP_PORT", "34567")),
        )
    else:
        raise ValueError(
            f"unknown ADDRIVE_MCP_TRANSPORT: {transport!r} (expected stdio, streamable-http, or sse)"
        )


if __name__ == "__main__":
    main()
