# Configuration

## Card key and routes

- The card key **`adqd.top` works directly** out of the box.
- Fresh clones need no setup: when `core/config.txt` is absent, initialization automatically falls back to `core/config.example.txt`.
- To use your own key, copy `config.example.txt` to `config.txt` (single line, UTF-8) and replace the content. **Never commit `config.txt`.**
- Two verification routes exist: `0` = default, `1` = overseas. Overseas, `SetRoute(1)` must be called **before** `VerifyCard`. The `init_driver` tool does this for you: pass `route=1` overseas. Values other than 0/1 are rejected.

## Verify the driver DLL

The vendor DLL ships in `core/ADOIOx64.dll` (3986432 bytes, SHA256 `D390E26A426472ADFC8CCFDEC25242E2877ABE2470C33CB30C5C61195196B194`). `ad_status` reports `dll_size` / `dll_sha256`; a mismatch means the wrong build — do not use it.

## System requirements

- Windows 10 1803 or newer, up to Windows 11 26H2 (x64)
- Python 3.10 or newer, MCP Python SDK `mcp>=2.0,<3.0`
- Secure Boot: supported (can remain enabled)
- Core isolation / Memory integrity (HVCI): **must be off** — Windows Security → Device security → Core isolation details → Memory integrity = Off. The driver may fail to load or work otherwise.

## Transports

Default is stdio. Environment variables select other transports:

| Variable | Values | Default |
|---|---|---|
| `ADDRIVE_MCP_TRANSPORT` | `stdio`, `streamable-http`, `sse` | `stdio` |
| `ADDRIVE_MCP_HOST` | bind address | `127.0.0.1` |
| `ADDRIVE_MCP_PORT` | TCP port | `34567` |

```powershell
$env:ADDRIVE_MCP_TRANSPORT = "streamable-http"
$env:ADDRIVE_MCP_PORT = "34567"
python -m ADDriveMCP.core.server
```

Endpoint: `http://127.0.0.1:34567/mcp` (SSE: `/sse`). HTTP transports have **no authentication** and bind localhost by default — only expose them inside a trusted network.

## Snapshots

Snapshots persist under `.snapshots/` next to the package and are restored after restarts. Override with `ADDRIVE_SNAPSHOT_DIR`. The directory is git-ignored; each snapshot is a `.bin` payload plus a `.json` metadata file (up to 32 snapshots, 16MB each).

## Input conventions

- Addresses/offsets/handles are hex strings by default (`"140000000"` = `0x140000000`); use the `dec:` prefix for decimal. JSON numbers are used as plain decimal integers.
- Read `mode`: `0`=PTE, `1`=SAFE/MDL, `2`=PHYS.
- Long operations accept `time_budget_ms`: budgets are checked between chunks/segments (synchronous driver calls cannot be cancelled mid-flight) and partial results are returned with `budget_exceeded=true`.
