# ADDriver V8.0 MCP Server

**中文** | [English](README.en.md)

**Windows 内核驱动内存读写 MCP 服务器**：把进程/物理/内核内存读写、指针链、特征码扫描、VAD、MSR、批量读取和 VT/VMX-root 操作以 70 个 MCP 工具提供给 Claude Code、Cursor、OpenCode 等 AI 助手。驱动 DLL 已内置，卡密 `adqd.top` 直接可用。

## 快速开始

```powershell
git clone https://github.com/8867888/addriver-mcp-server.git
cd addriver-mcp-server
python -m pip install .
```

最小 MCP 客户端配置（stdio，路径换成你的实际目录）：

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

在 AI 对话里依次调用：`init_driver(route=1)`（海外传 1，国内不传即可）→ `find_process_id(process_name="notepad.exe")` → `read_memory_bytes(pid=<pid>, address="0x7FF600000000", size=64)`。

**为什么选它**：同类 Cheat Engine MCP 需要用户态 CE 且读不到受保护进程；本项目直连内核驱动，支持 PTE/MDL/物理三种读取模式、VT/VMX-root 层读写、内核/MSR 读取和批量读取，且开箱即用（DLL 内置 + 卡密直用）。

详细文档：[快速开始](docs/quickstart.md) · [工具参考](docs/tools.md) · [配置说明](docs/configuration.md) · [English README](README.en.md)

> **English summary:** ADDriveMCP is a Python-based Model Context Protocol (MCP) server that exposes Windows kernel-driver memory operations to AI assistants (such as Claude Code, Cursor, and OpenCode) as 70 MCP tools: process and physical memory read/write (PTE, MDL/SAFE, and physical modes), pointer-chain resolution, pattern (AOB) scanning, VAD enumeration, memory snapshots and diffing, module base lookup, kernel/MSR reads, batch reads, and VT/VMX-root hypervisor-level memory access. The proprietary ADOIO driver DLL is included in `core/`; a vendor card key is still required to activate it (use `adqd.top`, which works directly).

## 版本要求

- ADDriver：V8.0
- MCP Python SDK：`>=2.0,<3.0`
- Python：3.10 或更高版本
- 传输方式：stdio（`MCPServer.run()` 默认模式）
- 操作系统兼容性：Windows 10 1803 及更高版本至 Windows 11 26H2（x64）
- 安全启动（Secure Boot）：支持，可在启用安全启动的系统上运行
- 内核隔离（Memory Integrity / HVCI）：**必须关闭**。使用前请到「Windows 安全中心 → 设备安全性 → 内核隔离详细信息」中关闭「内存完整性」，保持关闭状态，否则驱动可能无法正常加载或工作

## 首次使用

使用驱动功能前建议先调用 `init_driver`。

驱动 DLL `ADOIOx64.dll` 已随仓库包含在 `core/` 目录中：它是厂商的闭源专有组件，不在 MIT 许可证覆盖范围内，其使用和卡密激活须遵守厂商条款；卡密直接填 `adqd.top` 并写入 `core/config.txt`（不要提交到仓库）。缺少 DLL 时 MCP Server 仍可启动，但调用驱动工具会返回 DLL 加载/导出缺失错误，可用 `ad_status` 查看 DLL 状态。当前已知厂商构建的 DLL 指纹为：文件 `core/ADOIOx64.dll`，大小 3986432 字节，SHA256 `D390E26A426472ADFC8CCFDEC25242E2877ABE2470C33CB30C5C61195196B194`。从厂商拿到 DLL 后请先核对大小和哈希（`ad_status` 返回的 `dll_size` / `dll_sha256` 应与此一致），不一致说明版本不对，请勿继续使用。

**路线设置（海外必填）**：驱动验证有两条路线，`0`=默认路线（不调用 `SetRoute` 即为此路线），`1`=海外路线。海外环境验证前**必须先调用 `SetRoute(1)` 再调用 `VerifyCard`**，否则验证失败。本项目的 `init_driver` 工具带 `route` 参数（默认 `0`）：海外使用时传 `route=1`，服务端会在验证前自动调用 `SetRoute(1)`；传入 0/1 之外的值会被直接拒绝。

1. 把 `core/config.example.txt` 复制为 `core/config.txt`，写入卡密，纯文本一行。**卡密直接填 `adqd.top` 即可直接使用，无需另行购买。**（不复制也可以：`config.txt` 不存在时初始化会自动使用 `config.example.txt` 模板。）
2. 在 AI 对话中调用 `init_driver`（海外传 `route=1`）。
3. 返回 JSON 中 `ok=true` 表示初始化成功。

`core/config.txt` 已在 `.gitignore` 中排除，不要提交或分享。文件按 UTF-8 读取并自动跳过 BOM，但不要加引号或多余空行。

无需初始化即可尝试使用的工具：

| 工具 | 说明 |
|------|------|
| `ad_status` | 查看 MCP、DLL、映射、配置状态 |
| `driver_health` | 轻量健康检查 |
| `get_hwid` | 获取机器码 |

## 返回格式

所有工具统一返回 JSON 字符串：

```json
{
  "ok": true,
  "code": 0,
  "message": "ok",
  "data": {}
}
```

失败时：

```json
{
  "ok": false,
  "code": "error",
  "message": "failed reason",
  "data": {}
}
```

未初始化的驱动调用会返回 `ok=false`，`message` 为 `driver not initialized; call init_driver first`。

### 输入约定

- 地址、偏移、句柄默认按**十六进制**解析：`"140000000"` 等价于 `"0x140000000"`。需要十进制时加 `dec:` 前缀，例如 `"dec:4096"`。
- JSON 数字（int）按十进制原样使用：传入数字 `4096` 就是十进制 4096，不会再被当成十六进制文本重解析；布尔值会被拒绝。
- 偏移支持负数：`"-0x18"`、`"-0x18,0x10"`，负号在 `0x` 之前。
- `mode` 按 `ADOIO.h` 为 `0=PTE 1=SAFE(MDL) 2=PHYS`；负值会被拒绝，其它非负值原样传给 DLL。

### 响应大小

- 以 HEX 返回数据的工具（`read_memory_bytes`、`hexdump_memory`、`read_physical_memory`、`vt_read_physical_memory`）单次最多渲染 1MB 原始数据，超出时返回 `"truncated": true` 和 `hex_bytes_rendered`，`read` 仍表示实际读取字节数。
- 上述读取工具单次 `size` 上限为 16MB，避免一次调用申请过多内存。
- `safe_read_region` 的 `size` 上限为 16MB，分段数上限 65536（`page_size` 太小时请调大）；`include_data=true` 时 `size` 上限为 1MB。`read_memory_multi` 单次最多 256 个地址。
- 浮点读取遇到 NaN / Infinity 时，`value` 输出为 `null`（JSON 不支持这两个字面量），原始字节仍在 `bytes` / `value_hex` 中。
- `read_memory_bytes`、`read_physical_memory`、`safe_read_region`、`read_memory_multi` 可传 `time_budget_ms`（毫秒，0=不限）：驱动调用是同步执行的、无法中途取消，预算会在每个分块/分段之间检查；超时返回已完成部分并带 `budget_exceeded=true`（`pattern_scan` 显式范围按 8MB 分段执行，超时返回已扫部分和 `scanned_to` 断点地址）。

## 安装

在 `ADDriveMCP` 目录（包含 `requirements.txt` 的那一层）执行：

```powershell
python -m pip install -r requirements.txt
```

MCP 2.x 使用公开入口 `from mcp.server import MCPServer`。本项目不兼容 MCP Python SDK 1.x。

依赖未安装时，任何启动入口都会在 `from mcp.server import MCPServer` 处报 `ModuleNotFoundError: No module named 'mcp'`。

## 启动

三种方式等价（方式一/三要求文件夹名是 `ADDriveMCP`，方式二对文件夹名无要求）：

```powershell
# 方式一：在 ADDriveMCP 的父目录跑模块（文件夹名必须为 ADDriveMCP）
cd <ADDriveMCP 的父目录>
python -m ADDriveMCP.core.server

# 方式二：运行启动脚本（launcher.py 会把当前文件夹别名注册为 ADDriveMCP 包，ZIP 解压出的 ADDriveMCP-main 等任意文件夹名都能跑）
<项目路径>\ADDriveMCP\start.bat

# 方式三：安装为 Python 包后从任意目录启动（在仓库根目录执行）
python -m pip install .
python -m ADDriveMCP.core.server
```


## MCP 客户端配置

```json
{
  "mcpServers": {
    "ADDriver": {
      "command": "cmd.exe",
      "args": ["/c", "<项目路径>\\ADDriveMCP\\start.bat"]
    }
  }
}
```

### HTTP 传输（可选）

默认是 stdio 传输。需要远程/虚拟机内外通信时，可用环境变量切换为 Streamable HTTP 或 SSE：

```powershell
$env:ADDRIVE_MCP_TRANSPORT = "streamable-http"   # 或 "sse"
$env:ADDRIVE_MCP_HOST = "127.0.0.1"               # 默认只绑本机
$env:ADDRIVE_MCP_PORT = "34567"
python -m ADDriveMCP.core.server                 # 或运行 start.bat
```

端点为 `http://127.0.0.1:34567/mcp`（SSE 为 `/sse`）。端口默认值是 34567，如本机被占用可用 `ADDRIVE_MCP_PORT` 环境变量改成其他端口。HTTP 传输没有身份认证，默认只绑本机地址；确实需要跨机使用时请自行放在可信网络/隧道内，不要直接暴露到公网。

## 工具概览

共 70 个工具。

### 诊断

| 工具 | 说明 |
|------|------|
| `ad_status` | 查看 Python、平台、配置、DLL、映射和缺失导出 |
| `driver_health` | 通过 `GetHWID` 做轻量健康检查 |
| `shutdown_server` | 延迟关闭 MCP server，方便释放 DLL 锁 |
| `init_driver` | 读取 `config.txt` 并初始化驱动；`route=1` 走海外路线（验证前自动 `SetRoute(1)`） |
| `get_hwid` | 获取机器码 |

### 进程查询

以下两个工具走 Windows 系统 API（Toolhelp），无需初始化驱动、无需卡密：

| 工具 | 说明 |
|------|------|
| `find_process_id` | 按进程名查 PID（如 `"notepad.exe"` 或 `"notepad"`），同名多进程全部返回 |
| `list_processes` | 列出进程（PID/名称/父 PID/线程数，按 PID 排序），`limit` 限制条数（1..4096），`name_contains` 可按名称子串过滤 |

### 内存读写

| 工具 | 说明 |
|------|------|
| `read_memory_bytes` | 读取进程内存，自动 1MB 分块；`mode`：0=PTE 1=SAFE 2=PHYS |
| `write_memory_bytes` | 写入进程内存，自动 1MB 分块；`hex_data` 支持 `'90 90'` 或 `'9090'` |
| `read_memory_multi` | 批量读取多个地址 |
| `read_pointer_chain` | 多级指针链解析并读取末端值（按 8 字节读指针，面向 x64 目标），`value_type` 支持 hex/int8/uint8/int16/uint16/int32/uint32/int64/uint64/float/double/string/utf16 |
| `resolve_address` | 只解析多级指针链得到最终地址，不读取内存 |
| `hexdump_memory` | 地址、HEX、ASCII 三列显示 |
| `safe_read_region` | 按页读取，坏页跳过并标记 |

### 模块

| 工具 | 说明 |
|------|------|
| `get_module_address` | 获取指定模块基址 |
| `get_main_module_base` | 获取主模块基址 |

### 基础类型

| 工具 | 说明 |
|------|------|
| `read_u8` / `write_u8` | 无符号 8 位读写 |
| `read_u16` / `write_u16` | 无符号 16 位读写 |
| `read_u32` / `write_u32` | 无符号 32 位读写 |
| `read_u64` / `write_u64` | 无符号 64 位读写 |
| `read_i8` | 有符号 8 位读取 |
| `read_i16` | 有符号 16 位读取 |
| `read_i32` / `write_i32` | 有符号 32 位读写 |
| `read_i64` / `write_i64` | 有符号 64 位读写 |
| `write_i8` / `write_i16` | 有符号 8/16 位写入 |
| `read_memory_int` / `write_memory_int` | 4 字节有符号整数读写 |
| `read_memory_int64` / `write_memory_int64` | 8 字节无符号整数读写，为兼容指针保持无符号 |
| `read_memory_float` / `write_memory_float` | float 读写 |
| `read_double` / `write_double` | double 读写 |

### 字符串

| 工具 | 说明 |
|------|------|
| `read_memory_string` | UTF-8 字符串读取，兼容旧入口；参数为 `length`（最大字节数），其余字符串工具使用 `max_bytes` / `max_chars` |
| `read_ascii_string` | ASCII 字符串读取 |
| `read_utf8_string` | UTF-8 字符串读取 |
| `read_utf16_string` | UTF-16LE 字符串读取 |

### 物理内存

| 工具 | 说明 |
|------|------|
| `read_physical_memory` | 读取物理内存，自动分块 |
| `write_physical_memory` | 写入物理内存，自动分块 |
| `ReadPhysicalMemory` | `read_physical_memory` 的导出名风格别名 |
| `WritePhysicalMemory` | `write_physical_memory` 的导出名风格别名 |

### 内核与 MSR

| 工具 | 说明 |
|------|------|
| `read_msr` | 读取 MSR（`msr_index` 十六进制字符串；`core=-1` 当前核心，`0..63` 绑核读取） |
| `get_kernel_module_base` | 按驱动名取内核模块基址（不区分大小写） |
| `read_kernel_memory` | 读取内核内存（地址必须 ≥ `0xFFFF800000000000`，自动分块） |
| `read_memory_batch` | 批量读取：一次提交多个地址（每项读 `size` 字节，上限 4096 项/16MB，按项返回状态；内部按 256 项分批并可带 `time_budget_ms`） |

写内核内存、写 MSR、终止进程、设置进程签名等级、反调试、剥离 SeDebugPrivilege 等破坏性导出只在 `driver.py` 层绑定（供本地脚本使用），默认不注册为 MCP 工具。

### VT / VMX-root

VT 工具要求先成功调用 `vt_init`。其中 `vt_read_physical_memory` 和 `vt_write_physical_memory` 只走 R-1 VMX-root 路径；VT 未激活时直接失败，不会回退到 Ring-0 物理内存接口。

| 工具 | 说明 |
|------|------|
| `vt_status` | 查询 VT 是否激活及虚拟化核心数（0=未激活） |
| `vt_init` | 初始化 VT；`stealth_mode=1` 模拟 VT 关闭，成功返回 1 |
| `vt_shutdown` | 关闭 VT |
| `vt_read_memory` | 通过 VMX-root 读取进程虚拟内存 |
| `vt_write_memory` | 通过 VMX-root 写入进程虚拟内存 |
| `vt_read_physical_memory` | 通过 VMX-root 读取物理内存，按共享内存上限自动分块，无 R0 回退 |
| `vt_write_physical_memory` | 通过 VMX-root 写入物理内存，按共享内存上限自动分块，无 R0 回退 |
| `vt_get_module_base` | 通过 VT 获取模块基址 |
| `vt_enum_modules` | 通过 VT 枚举进程模块，返回原始 hex 缓冲；`entry_size` 指定每条模块记录的字节数（默认 64，`ADOIO.h` 未定义该结构），缓冲不足时 `truncated=true` |
| `vt_free_memory` | 释放通过 VT 分配的内存 |
| `vt_alloc_memory` | 通过 `VtAllocMemory` 申请进程内存，默认 `PAGE_READWRITE`，与 `vt_free_memory` 成对使用 |

### 扫描与 VAD

| 工具 | 说明 |
|------|------|
| `pattern_scan` | 特征码扫描，支持 `?` 通配符和 RIP 偏移。请务必限制 `start_address` / `end_address` 的范围；单次范围上限 512MB，超过会直接拒绝。范围过大可能导致驱动长时间卡死，建议按模块或小区域分段扫描。 |
| `query_vad` | 查询指定地址 VAD |
| `enum_vad` | 枚举进程 VAD 区域 |

### 内存快照

| 工具 | 说明 |
|------|------|
| `snapshot_memory` | 保存一段内存快照并持久化到 `.snapshots/` 目录（重启不丢失）；`name` 只是标签，工具总会返回独立的 `snapshot_id` |
| `compare_memory` | 对比当前内存和快照差异；`snapshot_id` 可传 id 或唯一的 `name`，`diffs_truncated` 表示差异列表是否被截断 |
| `list_memory_snapshots` | 列出快照（包含磁盘上持久化的，重启后自动恢复；目录可用环境变量 `ADDRIVE_SNAPSHOT_DIR` 覆盖） |
| `delete_memory_snapshot` | 删除快照（id 或唯一 name） |

### Python ADOIO 底层封装

项目提供 `core/adoio.py`，通过 `ctypes` 加载 `core/ADOIOx64.dll`，并依据 `core/exports_map.json` 调用底层内存接口，供独立 Python 分析脚本使用。

该封装只负责稳定的底层能力，不负责自定义解密或复杂数据解释。

提供的接口：

| Python 接口 | 说明 |
|------|------|
| `ADOIO.initialize(card_key, route=0)` | 调用 `VerifyCard` 初始化驱动；`route=1` 时先调 `SetRoute(1)`（海外），返回值必须为 200 |
| `ADOIO.read_memory(pid, address, size, mode=0)` | 读取进程虚拟内存，返回原始 `bytes` |
| `ADOIO.write_memory(pid, address, data, mode=0)` | 写入 `bytes`、`bytearray` 或 `memoryview` |
| `ADOIO.read_physical_memory(address, size)` | 读取物理内存，返回原始 `bytes` |
| `ADOIO.write_physical_memory(address, data)` | 写入物理内存 |
| `ADOIO.read_memory_batch(pid, addresses, size=8, mode=0)` | 批量读取多个地址，逐项返回 `bytes` 或 `None` |
| `ADOIO.pattern_scan(pid, pattern, max_results=32, start_address=0, end_address=0, rip_offset=0)` | 特征码扫描（图案为十六进制文本，如 `"48 8B ?? 90"`） |
| `ADOIO.read_msr(msr_index, core=None)` | 读取 MSR（`core` 为 0..63 时绑核） |
| `ADOIO.get_kernel_module_base(driver_name)` | 取内核模块基址，未找到返回 0 |
| `ADOIO.read_kernel_memory(address, size)` | 读取内核内存，返回原始 `bytes` |
| `ADOIO.read_pointer_chain(pid, base_address, offsets, value_type="uint64")` | 指针链解析并按类型返回末端值（int/float/str/bytes） |
| `ADOIO.get_module_address(pid, module_name)` | 获取进程模块基址 |
| `ADOIO.get_main_module_base(pid)` | 获取主模块基址 |
| `ADOIO.close()` | 结束当前 Python 会话状态；DLL 没有单独的关闭导出 |

大块进程和物理内存读写会自动分块，默认单块大小为 `0x100000 - 64`。`mode` 由 DLL 定义：`0=PTE`、`1=SAFE/MDL`、`2=PHYS`。

`ADOIO` 内部用锁串行化 DLL 调用，可以跨线程共享一个实例；`write_memory` / `write_physical_memory` 传空数据会抛 `ValueError`，不再静默返回 0。

#### PTE 读取失败时的回退策略

当使用 `mode=0`（PTE 路径）读取进程虚拟内存失败时，可以对同一 PID、地址和长度再次使用 `mode=1`（SAFE/MDL 路径）读取。典型原因包括：目标虚拟页当前不在常驻物理内存中、页面已换出到 pagefile 或处于 standby list、命中 `PAGE_GUARD`/保护页，或者目标页正在周期性换页、修改保护属性。

推荐顺序：

```text
先用 mode=0 读取
    ↓ 失败
保留失败地址和错误信息
    ↓
再用 mode=1 读取同一范围
    ↓
检查 mode=1 的返回结果，不要默认认为一定成功
```

`mode=1` 是备用读取路径，不是对所有不可解析页面的绝对保证。若回退仍失败，应返回明确的失败状态，避免把空数据或部分数据误判为有效解密输入。大范围读取和重复回退可能增加驱动耗时，因此应按小块或页面范围执行。

#### 独立脚本示例

```python
from core.adoio import ADOIO

with ADOIO() as io:
    io.initialize("adqd.top")  # card key, works directly
    raw = io.read_memory(pid=1234, address=0x140000000, size=256)
    print(raw.hex(" "))
```

#### AI 分析脚本的职责边界

`ADOIO` 只返回原始内存数据。AI 或上层脚本负责根据具体目标实现多段读取、指针计算、自定义地址推导、XOR/AES/RC4 解密、解压、编码转换、结构体解析和校验验证。

推荐流程：读取原始数据 → 保存原始 HEX → 解析头部和长度 → 继续读取 → 解密/解压 → 解析并验证结果。未知算法或密钥不明确时不得凭空猜测，应保留原始数据和失败步骤。

#### 安全限制

- `write_memory` 和 `write_physical_memory` 会修改真实内存，默认应优先使用读取接口；写入必须有明确授权并在测试环境执行。
- 不要把卡密、密钥或完整敏感内存写入日志或提交到仓库。
- 读取和扫描范围应尽量小，避免驱动长时间阻塞。
- 不要使用 `eval`、`exec` 或自动执行未知数据。
- `ad_status` 会返回 DLL 的 `dll_size` 和 `dll_sha256`，便于发现被替换的二进制。

## 未注册的模块

以下文件已实现但**没有**在 `core/server.py` 中注册，因此不会出现在 MCP 工具列表里：

| 文件 | 内容 |
|------|------|
| `core/tools_process.py` | 进程/模块/窗口枚举、DLL 注入、远程调用、进程隐藏/提权、转储 |
| `core/tools_network.py` | 驱动层 WebSocket 与 HTTP |
| `core/tools_input.py` | 鼠标键盘模拟 |
| `core/tools_screen.py` | 屏幕与鼠标坐标 |

它们是高权限能力（注入、SYSTEM 提权、驱动层网络、输入模拟）。需要时自行在 `server.py` 里调用对应的 `register(mcp)`，并确认调用方已被授权。

## 测试

回归测试只依赖标准库，不需要驱动会话或卡密。在 `ADDriveMCP` 目录执行：

```powershell
python -m unittest discover -s tests
```

覆盖地址解析、HEX 解析、分块读写的失败点、响应截断、JSON 中非有限浮点的处理、快照 diff 和导出映射完整性检查。

## 文件结构

```text
ADDriveMCP/
├── start.bat              启动脚本（py -3 或 python 运行 launcher.py）
├── launcher.py            文件夹名无关的启动器（把当前目录别名为 ADDriveMCP 包）
├── pyproject.toml         打包配置（pip install . 安装为包，含驱动 DLL）
├── README.md              中文文档
├── README.en.md           English documentation
├── llms.txt               面向AI/搜索引擎的摘要与文档入口
├── AGENTS.md              给编程 Agent 的项目规则与命令
├── context7.json          Context7 索引配置
├── .devin/wiki.json       DeepWiki 文档目录配置
├── docs/                  英文结构化文档（index / quickstart / tools / configuration）
├── LICENSE                MIT（仅覆盖Python封装代码，驱动DLL除外）
├── requirements.txt       mcp>=2.0,<3.0
├── ADOIO.h                与 Client 共享的驱动接口头
├── .gitignore             排除 config.txt、*.zip、.snapshots/、__pycache__ 等
├── __init__.py
├── .github/workflows/tests.yml CI（Windows 上跑编译+单元测试）
├── tests/
│   └── test_core.py       标准库 unittest 回归测试
└── core/
    ├── __init__.py
    ├── server.py          MCPServer 入口，注册 8 个工具模块（stdio/HTTP 传输可选）
    ├── driver.py          驱动适配与 ctypes 调用
    ├── adoio.py           独立脚本使用的精简 ADOIOx64.dll 封装
    ├── result.py          统一 JSON 返回（ok / fail / exception）
    ├── exports_map.json   DLL 导出映射（107 个导出）
    ├── tools_diagnostics.py
    ├── tools_memory.py
    ├── tools_scan.py
    ├── tools_vad.py
    ├── tools_snapshot.py
    ├── tools_vt.py
    ├── tools_process_query.py 已注册（只读进程查询，Toolhelp）
    ├── tools_kernel.py    已注册（MSR/内核内存/批量读取）
    ├── tools_process.py   已实现，未注册
    ├── tools_network.py   已实现，未注册
    ├── tools_input.py     已实现，未注册
    ├── tools_screen.py    已实现，未注册
    ├── ADOIOx64.dll       厂商驱动 DLL（闭源专有，随仓库包含；卡密直接填 adqd.top，上方有指纹）
    ├── config.example.txt 卡密模板
    └── config.txt         本地卡密（已被 .gitignore 排除，已忽略不入库）
```

## 许可证

本仓库的 Python MCP 封装代码采用 MIT 许可证（见 `LICENSE`）。

驱动本体 `ADOIOx64.dll` 是厂商的闭源专有组件，已包含在本仓库中供配套使用，但不受上述 MIT 许可证覆盖；卡密直接填 `adqd.top` 即可使用，其激活、更新和再分发须遵守厂商条款。
