# AGENTS.md

## Project

ADDriveMCP: ADDriver V8.0 MCP Server (Python, MCP Python SDK 2.x, stdio/HTTP). It exposes Windows kernel-driver memory operations — process/physical/kernel memory read/write, pointer chains, pattern scanning, VAD, snapshots, MSR reads, batch reads, VT/VMX-root access — as 70 MCP tools for AI assistants. The vendor DLL `core/ADOIOx64.dll` is included in the repo; a card key (`adqd.top` works directly) activates it via `init_driver`.

## Public API boundaries

- MCP tools are registered in `core/server.py` from: `tools_memory`, `tools_diagnostics`, `tools_scan`, `tools_vad`, `tools_snapshot`, `tools_vt`, `tools_process_query`, `tools_kernel` (plus `init_driver`/`get_hwid` in `server.py` itself).
- `core/driver.py` binds DLL exports by logical name via `core/exports_map.json` (107 exports). All bindings include destructive ones (kernel writes, process termination) — driver-level only, not MCP tools.
- `core/adoio.py` is the standalone-script wrapper (`ADOIO` class).
- NOT public API: `core/tools_process.py`, `core/tools_network.py`, `core/tools_input.py`, `core/tools_screen.py` are implemented but intentionally **not registered** in `server.py`. Do not document them as available tools and do not register them without an explicit security review.

## Commands

- Install deps: `python -m pip install -r requirements.txt`
- Install as package: `python -m pip install .`
- Test: `python -m unittest discover -s tests` (stdlib only; no driver/card needed, DLL-dependent test skips when the DLL is absent)
- Compile check: `python -m compileall -q core tests`
- Run (stdio): `python -m ADDriveMCP.core.server` from the parent directory, or `start.bat` / `launcher.py` from any folder name
- Run (HTTP): set `ADDRIVE_MCP_TRANSPORT=streamable-http` (default port 34567, localhost)

## Rules

- Never commit `core/config.txt` (holds a real card key; it is gitignored). Initialization falls back to `core/config.example.txt` on fresh clones.
- Overseas card verification: `route=1` must call `SetRoute(1)` **before** `VerifyCard` (`init_driver(route=1)` handles this).
- System requirement: Windows 10 1803–Windows 11 26H2 (x64), Secure Boot supported, **core isolation (HVCI) must be off**.
- Write tools modify real memory: only use with explicit authorization in a test environment. Prefer read tools by default.
- Addresses are hex strings by default (`dec:` prefix = decimal); JSON numbers are decimal.
- Docs under `docs/` are canonical English documentation; `README.md` (Chinese) and `README.en.md` must stay in sync on version, tool counts, and install commands.
- The Python wrapper code is MIT licensed; `ADOIOx64.dll` is proprietary vendor software (included for use with this wrapper, card key required), not covered by the MIT license.
