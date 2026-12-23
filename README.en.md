# ADDriver V8.0 MCP Server

**English** | [中文版 (Chinese)](README.md)

**Windows kernel-driver memory MCP server**: process, physical and kernel memory read/write, pointer chains, pattern scanning, VAD, MSR reads, batch reads and VT/VMX-root operations exposed as 70 MCP tools for Claude Code, Cursor and OpenCode. Driver DLL included; card key `adqd.top` works directly.

## Quick start

```powershell
git clone https://github.com/8867888/addriver-mcp-server.git
cd addriver-mcp-server
python -m pip install .
```

Minimal MCP client config (stdio; replace the path with your checkout):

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

Then in your AI client: `init_driver(route=1)` (pass 1 overseas, omit in mainland China) → `find_process_id(process_name="notepad.exe")` → `read_memory_bytes(pid=<pid>, address="0x7FF600000000", size=64)`.

**Why this one**: Cheat Engine MCP bridges run in user mode and cannot read protected processes; this project talks to a kernel driver directly with PTE/MDL/PHYS read modes, VT/VMX-root access, kernel/MSR reads and batch reads — and it works out of the box (DLL bundled, card key works directly).

Docs: [Quickstart](docs/quickstart.md) · [Tools reference](docs/tools.md) · [Configuration](docs/configuration.md) · [中文说明](README.md)

## Requirements

- ADDriver: V8.0
- MCP Python SDK: `>=2.0,<3.0`
- Python: 3.10 or newer
- Transport: stdio (the default mode of `MCPServer.run()`)
- OS compatibility: Windows 10 version 1803 and newer, up to Windows 11 26H2 (x64)
- Secure Boot: supported — runs on systems with Secure Boot enabled
- Core isolation / Memory integrity (HVCI): **must be turned off**. Before use, open "Windows Security → Device security → Core isolation details" and turn off "Memory integrity", and keep it off; otherwise the driver may fail to load or work properly

## First use

Call `init_driver` before using driver features.

The driver DLL `ADOIOx64.dll` is included in this repository under `core/`: it is the vendor's closed-source proprietary component, is not covered by the MIT license, and using it and activating it with a card key is subject to the vendor's terms; the card key `adqd.top` works directly and must be written to `core/config.txt` (never commit that file). The MCP server still starts without the DLL, but calling driver tools returns DLL load/missing-export errors; use `ad_status` to inspect the DLL state. The currently known vendor build has this fingerprint: file `core/ADOIOx64.dll`, size 3986432 bytes, SHA256 `D390E26A426472ADFC8CCFDEC25242E2877ABE2470C33CB30C5C61195196B194`. After obtaining the DLL from the vendor, verify its size and hash first (`dll_size` / `dll_sha256` returned by `ad_status` should match); a mismatch means the wrong build — do not use it.

**Route selection (required overseas):** card verification has two routes, `0` = default (no `SetRoute` call needed) and `1` = overseas. Overseas, `SetRoute(1)` **must** be called before `VerifyCard`, otherwise verification fails. This project's `init_driver` tool takes a `route` parameter (default `0`): pass `route=1` overseas and the server calls `SetRoute(1)` automatically before verifying; any other value is rejected.

1. Copy `core/config.example.txt` to `core/config.txt` and write the card key into it, as a single line of plain text. **Use `adqd.top` as the card key — it works directly out of the box, no separate purchase needed.** (Or skip the copy: when `config.txt` is absent, initialization automatically falls back to the `config.example.txt` template.)
2. Call `init_driver` in your AI client (pass `route=1` overseas).
3. Initialization succeeded when the returned JSON has `ok=true`.

`core/config.txt` is excluded in `.gitignore` — never commit or share it. The file is read as UTF-8 with BOM automatically skipped, but do not add quotes or extra blank lines.

Tools you can try without initialization:

| Tool | Description |
|------|------|
| `ad_status` | MCP, DLL, export-map and config status |
| `driver_health` | Lightweight health check |
| `get_hwid` | Get the hardware ID (machine code) |

## Response format

Every tool uniformly returns a JSON string:

```json
{
  "ok": true,
  "code": 0,
  "message": "ok",
  "data": {}
}
```

On failure:

```json
{
  "ok": false,
  "code": "error",
  "message": "failed reason",
  "data": {}
}
```

Calling a driver tool before initialization returns `ok=false` with `message` set to `driver not initialized; call init_driver first`.

### Input conventions

- Addresses, offsets and handles are parsed as **hexadecimal** by default: `"140000000"` is equivalent to `"0x140000000"`. Add a `dec:` prefix for decimal, e.g. `"dec:4096"`.
- JSON numbers (int) are used as plain decimal integers: the number `4096` means decimal 4096 and is not re-parsed as hex text; booleans are rejected.
- Offsets support negative values: `"-0x18"`, `"-0x18,0x10"` (the minus sign goes before `0x`).
- `mode` follows `ADOIO.h`: `0=PTE`, `1=SAFE (MDL)`, `2=PHYS`; negative values are rejected, other non-negative values are passed through to the DLL unchanged.

### Response size limits

- Tools that return data as HEX (`read_memory_bytes`, `hexdump_memory`, `read_physical_memory`, `vt_read_physical_memory`) render at most 1MB of raw data per call; beyond that they return `"truncated": true` and `hex_bytes_rendered`, while `read` still reports the actual number of bytes read.
- These read tools cap a single `size` at 16MB to avoid allocating excessive memory in one call.
- `safe_read_region` caps `size` at 16MB and the number of pages at 65536 (increase `page_size` if it is too small); with `include_data=true` the `size` cap is 1MB. `read_memory_multi` accepts at most 256 addresses per call.
- When a float read encounters NaN / Infinity, `value` is output as `null` (JSON has no such literals); the raw bytes remain available in `bytes` / `value_hex`.
- `read_memory_bytes`, `read_physical_memory`, `safe_read_region` and `read_memory_multi` accept `time_budget_ms` (milliseconds, 0 = unlimited): driver calls are synchronous and cannot be cancelled mid-flight, so the budget is checked between chunks/segments; on expiry the partial result is returned with `budget_exceeded=true` (`pattern_scan` over an explicit range runs in 8MB segments and returns `scanned_to` as the resume address).

## Installation

In the `ADDriveMCP` directory (the level containing `requirements.txt`), run:

```powershell
python -m pip install -r requirements.txt
```

MCP 2.x uses the public entry point `from mcp.server import MCPServer`. This project is not compatible with MCP Python SDK 1.x.

Without the dependency installed, every startup path fails at `from mcp.server import MCPServer` with `ModuleNotFoundError: No module named 'mcp'`.

## Running the server

All three modes are equivalent (modes 1 and 3 require the folder to be named `ADDriveMCP`; mode 2 works with any folder name, e.g. a GitHub ZIP extraction named `ADDriveMCP-main`):

```powershell
# Mode 1: run the module from the parent directory of ADDriveMCP (folder must be named ADDriveMCP)
cd <parent directory of ADDriveMCP>
python -m ADDriveMCP.core.server

# Mode 2: run the launcher script (launcher.py aliases its own folder as the ADDriveMCP package)
<project path>\ADDriveMCP\start.bat

# Mode 3: install as a Python package, then run from anywhere (run in the repository root)
python -m pip install .
python -m ADDriveMCP.core.server
```

## MCP client configuration

```json
{
  "mcpServers": {
    "ADDriver": {
      "command": "cmd.exe",
      "args": ["/c", "<project path>\\ADDriveMCP\\start.bat"]
    }
  }
}
```

### HTTP transport (optional)

The default transport is stdio. For remote or VM-crossing setups, switch to Streamable HTTP or SSE via environment variables:

```powershell
$env:ADDRIVE_MCP_TRANSPORT = "streamable-http"   # or "sse"
$env:ADDRIVE_MCP_HOST = "127.0.0.1"               # localhost only by default
$env:ADDRIVE_MCP_PORT = "34567"
python -m ADDriveMCP.core.server                 # or run start.bat
```

The endpoint is `http://127.0.0.1:34567/mcp` (SSE: `/sse`). The default port is 34567; if it is taken on your machine, override it with the `ADDRIVE_MCP_PORT` environment variable. The HTTP transports have no authentication and bind localhost by default; only expose them inside a trusted network/tunnel, never directly to the public internet.

## Tools overview

70 tools in total.

### Diagnostics

| Tool | Description |
|------|------|
| `ad_status` | Python, platform, config, DLL, export-map and missing-export status |
| `driver_health` | Lightweight health check via `GetHWID` |
| `shutdown_server` | Shut down the MCP server after a delay, to release the DLL lock |
| `init_driver` | Read `config.txt` and initialize the driver; `route=1` uses the overseas route (`SetRoute(1)` before verification) |
| `get_hwid` | Get the hardware ID |

### Process lookup

These two tools use the Windows Toolhelp API and need no driver initialization or card key:

| Tool | Description |
|------|------|
| `find_process_id` | Find PIDs by process name (e.g. `"notepad.exe"` or `"notepad"`); returns every same-name process |
| `list_processes` | List processes (pid/name/parent pid/thread count, sorted by pid); `limit` caps the entries (1..4096), `name_contains` filters by name substring |

### Memory read/write

| Tool | Description |
|------|------|
| `read_memory_bytes` | Read process memory, automatically chunked at 1MB; `mode`: 0=PTE, 1=SAFE, 2=PHYS |
| `write_memory_bytes` | Write process memory, automatically chunked at 1MB; `hex_data` accepts `'90 90'` or `'9090'` |
| `read_memory_multi` | Batch-read multiple addresses |
| `read_pointer_chain` | Resolve a multi-level pointer chain and read the end value (pointers read as 8 bytes, for x64 targets); `value_type` supports hex/int8/uint8/int16/uint16/int32/uint32/int64/uint64/float/double/string/utf16 |
| `resolve_address` | Resolve a multi-level pointer chain to the final address only, without reading memory |
| `hexdump_memory` | Address / HEX / ASCII three-column display |
| `safe_read_region` | Page-by-page read; bad pages are skipped and marked |

### Modules

| Tool | Description |
|------|------|
| `get_module_address` | Get the base address of a module |
| `get_main_module_base` | Get the main module base address |

### Primitive types

| Tool | Description |
|------|------|
| `read_u8` / `write_u8` | Unsigned 8-bit read/write |
| `read_u16` / `write_u16` | Unsigned 16-bit read/write |
| `read_u32` / `write_u32` | Unsigned 32-bit read/write |
| `read_u64` / `write_u64` | Unsigned 64-bit read/write |
| `read_i8` | Signed 8-bit read |
| `read_i16` | Signed 16-bit read |
| `read_i32` / `write_i32` | Signed 32-bit read/write |
| `read_i64` / `write_i64` | Signed 64-bit read/write |
| `write_i8` / `write_i16` | Signed 8/16-bit write |
| `read_memory_int` / `write_memory_int` | 4-byte signed integer read/write |
| `read_memory_int64` / `write_memory_int64` | 8-byte unsigned integer read/write (kept unsigned for pointer compatibility) |
| `read_memory_float` / `write_memory_float` | float read/write |
| `read_double` / `write_double` | double read/write |

### Strings

| Tool | Description |
|------|------|
| `read_memory_string` | UTF-8 string read, legacy-compatible entry; parameter is `length` (maximum bytes), other string tools use `max_bytes` / `max_chars` |
| `read_ascii_string` | ASCII string read |
| `read_utf8_string` | UTF-8 string read |
| `read_utf16_string` | UTF-16LE string read |

### Physical memory

| Tool | Description |
|------|------|
| `read_physical_memory` | Read physical memory, automatically chunked |
| `write_physical_memory` | Write physical memory, automatically chunked |
| `ReadPhysicalMemory` | Export-style alias of `read_physical_memory` |
| `WritePhysicalMemory` | Export-style alias of `write_physical_memory` |

### Kernel and MSR

| Tool | Description |
|------|------|
| `read_msr` | Read an MSR (`msr_index` as hex string; `core=-1` = current core, `0..63` = pinned core) |
| `get_kernel_module_base` | Kernel module base by driver name (case-insensitive) |
| `read_kernel_memory` | Read kernel memory (address must be ≥ `0xFFFF800000000000`, automatically chunked) |
| `read_memory_batch` | Batch read: submit many addresses at once (each item reads `size` bytes; up to 4096 items / 16MB, per-item status; batched internally in groups of 256 and accepts `time_budget_ms`) |

Write-kernel-memory, write-MSR, terminate-process, process-signature-level, anti-debug and SeDebugPrivilege-stripping exports are bound in `driver.py` for script use only and are deliberately not registered as MCP tools.

### VT / VMX-root

VT tools require a successful `vt_init` first. `vt_read_physical_memory` and `vt_write_physical_memory` only use the Ring-1 VMX-root path; when VT is not active they fail directly and never fall back to the Ring-0 physical memory interface.

| Tool | Description |
|------|------|
| `vt_status` | Whether VT is active and the number of virtualization cores (0 = inactive) |
| `vt_init` | Initialize VT; `stealth_mode=1` simulates VT being off, returns 1 on success |
| `vt_shutdown` | Shut down VT |
| `vt_read_memory` | Read process virtual memory through VMX-root |
| `vt_write_memory` | Write process virtual memory through VMX-root |
| `vt_read_physical_memory` | Read physical memory through VMX-root, automatically chunked to the shared-memory limit, no Ring-0 fallback |
| `vt_write_physical_memory` | Write physical memory through VMX-root, automatically chunked to the shared-memory limit, no Ring-0 fallback |
| `vt_get_module_base` | Get a module base through VT |
| `vt_enum_modules` | Enumerate process modules through VT, returning a raw hex buffer; `entry_size` is the size of each module record (default 64, the structure is not defined in `ADOIO.h`); `truncated=true` when the buffer is too small |
| `vt_free_memory` | Free memory allocated through VT |
| `vt_alloc_memory` | Allocate process memory via `VtAllocMemory`, `PAGE_READWRITE` by default; use together with `vt_free_memory` |

### Scanning and VAD

| Tool | Description |
|------|------|
| `pattern_scan` | Pattern scan with `?` wildcards and RIP-relative offsets. Always bound `start_address` / `end_address`; a single scan is capped at 512MB and rejected beyond that. Oversized ranges can hang the driver for a long time — scan per module or in small regions |
| `query_vad` | Query the VAD for an address |
| `enum_vad` | Enumerate the process VAD regions |

### Memory snapshots

| Tool | Description |
|------|------|
| `snapshot_memory` | Save a memory region as a snapshot persisted to the `.snapshots/` directory (survives restarts); `name` is just a label, the tool always returns an independent `snapshot_id` |
| `compare_memory` | Diff current memory against a snapshot; `snapshot_id` accepts an id or a unique `name`; `diffs_truncated` reports whether the diff list was truncated |
| `list_memory_snapshots` | List snapshots (including on-disk persisted ones, restored after restarts; directory overridable via `ADDRIVE_SNAPSHOT_DIR`) |
| `delete_memory_snapshot` | Delete a snapshot (by id or unique name) |

### Python ADOIO low-level wrapper

The project provides `core/adoio.py`, which loads `core/ADOIOx64.dll` via `ctypes` and calls the low-level memory interfaces according to `core/exports_map.json`, for use by standalone Python analysis scripts.

This wrapper only provides stable low-level capabilities; it does not perform custom decryption or complex data interpretation.

Provided interfaces:

| Python API | Description |
|------|------|
| `ADOIO.initialize(card_key, route=0)` | Initialize the driver via `VerifyCard`; `route=1` calls `SetRoute(1)` first (overseas); the return value must be 200 |
| `ADOIO.read_memory(pid, address, size, mode=0)` | Read process virtual memory, returns raw `bytes` |
| `ADOIO.write_memory(pid, address, data, mode=0)` | Write `bytes`, `bytearray` or `memoryview` |
| `ADOIO.read_physical_memory(address, size)` | Read physical memory, returns raw `bytes` |
| `ADOIO.write_physical_memory(address, data)` | Write physical memory |
| `ADOIO.read_memory_batch(pid, addresses, size=8, mode=0)` | Batch-read multiple addresses; per-item `bytes` or `None` |
| `ADOIO.pattern_scan(pid, pattern, max_results=32, start_address=0, end_address=0, rip_offset=0)` | Pattern scan (pattern is hex text, e.g. `"48 8B ?? 90"`) |
| `ADOIO.read_msr(msr_index, core=None)` | Read an MSR (`core` 0..63 pins to a core) |
| `ADOIO.get_kernel_module_base(driver_name)` | Kernel module base; returns 0 when not found |
| `ADOIO.read_kernel_memory(address, size)` | Read kernel memory, returns raw `bytes` |
| `ADOIO.read_pointer_chain(pid, base_address, offsets, value_type="uint64")` | Resolve a pointer chain and return the final value by type (int/float/str/bytes) |
| `ADOIO.get_module_address(pid, module_name)` | Get a process module base address |
| `ADOIO.get_main_module_base(pid)` | Get the main module base |
| `ADOIO.close()` | End the current Python session state; the DLL has no separate close export |

Large process/physical reads and writes are chunked automatically, with a default chunk size of `0x100000 - 64`. `mode` is defined by the DLL: `0=PTE`, `1=SAFE/MDL`, `2=PHYS`.

`ADOIO` serializes DLL calls with a lock internally, so one instance can be shared across threads. Passing empty data to `write_memory` / `write_physical_memory` raises `ValueError` instead of silently returning 0.

#### Fallback strategy when a PTE read fails

When reading process virtual memory with `mode=0` (the PTE path) fails, retry the same PID, address and length with `mode=1` (the SAFE/MDL path). Typical causes: the target virtual page is not resident in physical memory, was paged out to the pagefile or sits on the standby list, hit a `PAGE_GUARD`/protected page, or the page is being actively paged in/out or changing protection.

Recommended order:

```text
Read with mode=0
    ↓ on failure
Keep the failing address and error information
    ↓
Retry the same range with mode=1
    ↓
Check the mode=1 result; never assume it succeeded
```

`mode=1` is a fallback read path, not an absolute guarantee for every unresolvable page. If the fallback also fails, report a clear failure state instead of mistaking empty or partial data for valid decrypted input. Large-range reads and repeated fallbacks increase driver latency, so read in small chunks or page-sized regions.

#### Standalone script example

```python
from core.adoio import ADOIO

with ADOIO() as io:
    io.initialize("adqd.top")  # card key, works directly
    raw = io.read_memory(pid=1234, address=0x140000000, size=256)
    print(raw.hex(" "))
```

#### Division of responsibilities for AI analysis scripts

`ADOIO` only returns raw memory bytes. The AI or upper-layer script is responsible for multi-region reads, pointer arithmetic, custom address derivation, XOR/AES/RC4 decryption, decompression, encoding conversion, structure parsing and checksum verification for the specific target.

Recommended flow: read raw data → save the raw HEX → parse header and length → continue reading → decrypt/decompress → parse and verify the result. Never guess when the algorithm or key is unknown; preserve the raw data and the failed steps.

#### Safety limits

- `write_memory` and `write_physical_memory` modify real memory; prefer read interfaces by default, and only write with explicit authorization in a test environment.
- Never write card keys, secrets or complete sensitive memory into logs or commits.
- Keep read and scan ranges small to avoid blocking the driver for a long time.
- Do not use `eval`/`exec` or auto-execute unknown data.
- `ad_status` returns the DLL's `dll_size` and `dll_sha256`, making a swapped/replaced binary visible.

## Unregistered modules

The following files are implemented but **not** registered in `core/server.py`, so they do not appear in the MCP tool list:

| File | Contents |
|------|------|
| `core/tools_process.py` | Process/module/window enumeration, DLL injection, remote calls, process hiding/elevation, dumping |
| `core/tools_network.py` | Driver-level WebSocket and HTTP |
| `core/tools_input.py` | Mouse/keyboard synthesis |
| `core/tools_screen.py` | Screen and mouse coordinates |

These are high-privilege capabilities (injection, SYSTEM elevation, driver-level networking, input synthesis). If you need them, call the corresponding `register(mcp)` in `server.py` yourself and confirm the caller is authorized.

## Tests

The regression tests only depend on the standard library and need no driver session or card key. In the `ADDriveMCP` directory:

```powershell
python -m unittest discover -s tests
```

Coverage: address parsing, HEX parsing, chunked read/write failure points, response truncation, non-finite float handling in JSON, snapshot diffing, and export-map completeness.

## Repository layout

```text
ADDriveMCP/
├── start.bat              Launcher script (py -3 or python running launcher.py)
├── launcher.py            Folder-name-independent launcher (aliases its folder as the ADDriveMCP package)
├── pyproject.toml         Packaging config (pip install .; includes the driver DLL)
├── README.md              Chinese documentation
├── README.en.md           English documentation
├── llms.txt               AI/search entry index with links to docs
├── AGENTS.md              Project rules and commands for coding agents
├── context7.json          Context7 indexing configuration
├── .devin/wiki.json       DeepWiki documentation outline
├── docs/                  Structured English docs (index / quickstart / tools / configuration)
├── LICENSE                MIT (covers the Python wrapper code only; driver DLL excluded)
├── requirements.txt       mcp>=2.0,<3.0
├── ADOIO.h                Driver interface header shared with the client
├── .gitignore             Excludes config.txt, *.zip, .snapshots/, __pycache__ etc.
├── __init__.py
├── .github/workflows/tests.yml CI (compile + unit tests on Windows)
├── tests/
│   └── test_core.py       Standard-library unittest regression tests
└── core/
    ├── __init__.py
    ├── server.py          MCPServer entry point, registers 8 tool modules (stdio/HTTP transports)
    ├── driver.py          Driver adaptation and ctypes calls
    ├── adoio.py           Slim ADOIOx64.dll wrapper for standalone scripts
    ├── result.py          Unified JSON responses (ok / fail / exception)
    ├── exports_map.json   DLL export mapping (107 exports)
    ├── tools_diagnostics.py
    ├── tools_memory.py
    ├── tools_scan.py
    ├── tools_vad.py
    ├── tools_snapshot.py
    ├── tools_vt.py
    ├── tools_process_query.py Registered (read-only process lookup via Toolhelp)
    ├── tools_kernel.py    Registered (MSR / kernel memory / batch reads)
    ├── tools_process.py   Implemented, not registered
    ├── tools_network.py   Implemented, not registered
    ├── tools_input.py     Implemented, not registered
    ├── tools_screen.py    Implemented, not registered
    ├── ADOIOx64.dll       Vendor driver DLL (proprietary, included in the repo; card key adqd.top works directly, see fingerprint above)
    ├── config.example.txt Card-key template
    └── config.txt         Local card key (excluded by .gitignore, never committed)
```

## License

The Python MCP wrapper code in this repository is licensed under the MIT License (see `LICENSE`).

The driver itself, `ADOIOx64.dll`, is the vendor's closed-source proprietary component. It is included in this repository for use with this wrapper but is not covered by the MIT license above; the card key `adqd.top` works directly, and activating, updating and redistributing the driver are subject to the vendor's terms.
