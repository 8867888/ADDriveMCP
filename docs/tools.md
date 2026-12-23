# Tools reference

70 MCP tools in total. Every tool returns a unified JSON string:
`{"ok": bool, "code": ..., "message": ..., "data": {...}}`.

## Process lookup (no driver needed)

`find_process_id(process_name)` finds PIDs by process name via the Windows Toolhelp API; `list_processes(limit, name_contains)` lists processes sorted by PID.

```text
find_process_id(process_name="notepad.exe")
list_processes(limit=50, name_contains="chrome")
```

## Memory read/write

- `read_memory_bytes` / `write_memory_bytes` — chunked at 1MB; `mode` 0=PTE, 1=SAFE/MDL, 2=PHYS
- `read_memory_multi` — batch-read up to 256 addresses
- `read_pointer_chain` / `resolve_address` — multi-level pointer chains (x64, 8-byte pointers), typed final values (int/float/double/string/utf16)
- `hexdump_memory`, `safe_read_region` — hexdump display; page-wise reads that skip and mark bad pages
- Typed accessors: `read_u8`..`read_u64`, `read_i8`..`read_i64`, writes, `read_memory_float`, `read_double`, string readers (ASCII/UTF-8/UTF-16)

Long reads accept `time_budget_ms`: the budget is checked between chunks and a partial result is returned with `budget_exceeded=true` instead of blocking until the client times out.

```text
read_pointer_chain(pid=1234, base_address="140000000", offsets="0x10,-0x8,0x20", value_type="uint64")
read_memory_bytes(pid=1234, address="140001000", size=1048576, time_budget_ms=5000)
```

## Modules, scanning, VAD, snapshots

- `get_module_address`, `get_main_module_base`
- `pattern_scan` — hex pattern text with `?` wildcards, e.g. `"48 8B ?? 90"`; explicit ranges scan in 8MB segments and honor `time_budget_ms`, returning `scanned_to` as the resume address
- `query_vad`, `enum_vad`
- `snapshot_memory` persists to `.snapshots/` on disk (survives restarts), then `compare_memory` diffs current memory against it, `list_memory_snapshots`, `delete_memory_snapshot`

```text
pattern_scan(pid=1234, pattern="48 8B ?? 90", start_address="140000000", end_address="140100000", time_budget_ms=10000)
snapshot_memory(pid=1234, address="140001000", size=4096, name="before")
compare_memory(snapshot_id="before")
```

## Physical memory

`read_physical_memory` / `write_physical_memory` (plus export-style aliases `ReadPhysicalMemory` / `WritePhysicalMemory`), automatically chunked, hex rendering capped at 1MB per response.

## Kernel and MSR

- `read_msr(msr_index, core=-1)` — read an MSR by hex index; `core` 0..63 pins to a core
- `get_kernel_module_base(driver_name)` — kernel module base by name
- `read_kernel_memory(address, size)` — kernel-space reads (`address >= 0xFFFF800000000000`)
- `read_memory_batch(pid, addresses, size, mode, time_budget_ms)` — many addresses in one driver call, per-item status

```text
read_memory_batch(pid=1234, addresses=["140000000", "140000100"], size=8)
read_msr(msr_index="0x1AD")
get_kernel_module_base(driver_name="ntoskrnl.exe")
```

Write-kernel-memory, write-MSR, terminate-process and similar destructive exports are bound in `core/driver.py` for scripts but deliberately not registered as MCP tools.

## VT / VMX-root

Requires `vt_init` first: `vt_status`, `vt_shutdown`, `vt_read_memory`, `vt_write_memory`, `vt_read_physical_memory`, `vt_write_physical_memory` (VMX-root only, no Ring-0 fallback), `vt_get_module_base`, `vt_enum_modules`, `vt_alloc_memory`, `vt_free_memory`.

## Diagnostics

`ad_status` (SDK version, DLL size/SHA256, export binding status, config state), `driver_health`, `get_hwid`, `init_driver(route)`, `shutdown_server`.

## Python wrapper (`core/adoio.py`)

Standalone scripts can use `ADOIO` directly: `initialize(card_key, route=0)`, `read_memory`, `write_memory`, `read_physical_memory`, `write_physical_memory`, `read_memory_batch`, `pattern_scan`, `read_msr`, `get_kernel_module_base`, `read_kernel_memory`, `read_pointer_chain`, `get_module_address`, `get_main_module_base`.
