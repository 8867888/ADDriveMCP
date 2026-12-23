# Quickstart

Get from `git clone` to your first driver-backed tool call in a few minutes.

## Prerequisites

- Windows 10 1803 or newer, up to Windows 11 26H2 (x64)
- Python 3.10 or newer
- Secure Boot can stay **enabled** (supported)
- Core isolation / Memory integrity (HVCI) must be **off**: Windows Security → Device security → Core isolation details → Memory integrity = Off
- The vendor driver DLL is included in this repository (`core/ADOIOx64.dll`). The card key `adqd.top` works directly — no separate purchase needed.

## Install

```powershell
git clone https://github.com/8867888/addriver-mcp-server.git
cd addriver-mcp-server
python -m pip install .
```

or install only the runtime dependency and use the launcher script:

```powershell
python -m pip install -r requirements.txt
.\start.bat
```

ZIP downloads also work: extract anywhere and run `start.bat` (any folder name is fine).

## Configure your MCP client

Generic stdio configuration (adapt the path to your checkout):

```json
{
  "mcpServers": {
    "ADDriver": {
      "command": "cmd.exe",
      "args": ["/c", "C:\\path\\to\\addriver-mcp-server\\start.bat"]
    }
  }
}
```

## First calls

Ask your AI assistant to run these, in order:

1. `init_driver(route=1)` — overseas users must pass `route=1` (it calls `SetRoute(1)` before `VerifyCard`). No config file setup is needed on a fresh clone: initialization falls back to `core/config.example.txt`, whose card key works directly. To use your own key, copy `core/config.example.txt` to `core/config.txt` and replace the content (never commit `config.txt`).
2. `find_process_id(process_name="notepad.exe")` — returns the PID(s); this tool needs no driver initialization.
3. `read_memory_bytes(pid=<pid>, address="0x7FF600000000", size=64)` — read 64 bytes (addresses are hex strings by default).
4. `driver_health` / `ad_status` — verify DLL loading, export mapping (107 exports) and card status at any time.

## Next

- [Tools reference](tools.md) — every tool category with examples
- [Configuration](configuration.md) — routes, HTTP transport, snapshots, time budgets
