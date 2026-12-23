#pragma once
//ADDriver V8.0
//adqd.top
//使用内存共享通信 1MB限制
#ifndef _WINDEF_
typedef int BOOL;
typedef long LONG;
typedef unsigned long ULONG;
typedef unsigned __int64 ULONG64;
typedef void* PVOID;
typedef wchar_t WCHAR;
#define WINAPI __stdcall
#endif

#ifdef __cplusplus
extern "C" {
#endif

//取机器码
const char* WINAPI GetHWID(void);
//初始化驱动 最先调用一次 返回=200成功
int WINAPI VerifyCard(const char* CardKey);
//设置VerifyCard路线 0=默认 1=海外 在初始化驱动前调用 不调用默认0 
void WINAPI SetRoute(int Route);

//Mode: 0=PTE 1=SAFE(MDL) 2=PHYS
BOOL WINAPI ReadMemory(ULONG PID, ULONG64 Address, PVOID Buffer, ULONG Size, ULONG Mode);
BOOL WINAPI WriteMemory(ULONG PID, ULONG64 Address, PVOID Buffer, ULONG Size, ULONG Mode);
//批量离散读: 一次 IPC 提交多条读请求, 返回成功条数
//Items[i].Status 写回每项结果 (1=成功 0=失败); 读取失败的条目 Buffer 清零
//无效条目 (Buffer 为空 / Size 为 0 / Size 超 MAX_DATA_SIZE) 直接判失败, 不发送
//Count 可大于 4096, 内部按 1MB 共享缓冲/条目上限自动分批
#pragma pack(push, 1)
typedef struct _MEM_READ_BATCH_ITEM {
    ULONG64 Address;    // 目标虚拟地址
    PVOID   Buffer;     // 输出缓冲区
    ULONG   Size;       // 读取字节数
    ULONG   Status;     // 返回: 1=成功, 0=失败
} MEM_READ_BATCH_ITEM, *PMEM_READ_BATCH_ITEM;
#pragma pack(pop)
#ifdef __cplusplus
static_assert(sizeof(MEM_READ_BATCH_ITEM) == sizeof(void*) + 16, "MEM_READ_BATCH_ITEM layout mismatch");
#endif
ULONG WINAPI ReadMemoryBatch(ULONG PID, PMEM_READ_BATCH_ITEM Items, ULONG Count, ULONG Mode);
//Rw物理内存
BOOL WINAPI ReadPhysicalMemory(ULONG64 PhysicalAddress, PVOID Buffer, ULONG Size);
BOOL WINAPI WritePhysicalMemory(ULONG64 PhysicalAddress, PVOID Buffer, ULONG Size);

/*
ReadMsrEx / WriteMsrEx  : 指定核心 (组0, Core=0~63; 经绑核)
MsrIndex: MSR编号; 返回: 1=成功 0=失败; 读成功时 *pValue 有效
*/
BOOL WINAPI ReadMsr(ULONG MsrIndex, ULONG64* pValue);
BOOL WINAPI ReadMsrEx(ULONG Core, ULONG MsrIndex, ULONG64* pValue);
BOOL WINAPI WriteMsr(ULONG MsrIndex, ULONG64 Value);
BOOL WINAPI WriteMsrEx(ULONG Core, ULONG MsrIndex, ULONG64 Value);

//取内核模块基址 (按驱动名,不区分大小写)
ULONG64 WINAPI GetKernelModuleBase(const char* DriverName);

//KernelAddress>=0xFFFF800000000000
BOOL WINAPI ReadKernelMemory(ULONG64 KernelAddress, PVOID Buffer, ULONG Size);
BOOL WINAPI WriteKernelMemory(ULONG64 KernelAddress, PVOID Buffer, ULONG Size);

//申请内存   HighAddress: 0普通 1高地址
ULONG64 WINAPI AllocMemory(ULONG PID, ULONG64 Size, ULONG Protect, ULONG HighAddress);
//释放内存
BOOL WINAPI FreeMemory(ULONG PID, ULONG64 Address);
//取模块基址
ULONG64 WINAPI GetModuleAddress(ULONG PID, const char* ModuleName);
//取主进程基址
ULONG64 WINAPI GetMainModuleBase(ULONG PID);
//返回解密CR3
ULONG64 WINAPI DecryptCr3(ULONG PID);
//取函数地址
ULONG64 WINAPI GetRemoteProcAddress(ULONG PID, ULONG64 ModuleBase, const char* FuncName);
//取函数地址Ex
ULONG64 WINAPI GetProcAddressEx(ULONG PID, const char* ModuleName, const char* FuncName);
/*
Pattern: 特征码 支持"48 8B ? ? 90" "488B????90"
Results: 结果数组
MaxResults: 最大结果数
StartAddress: 起始地址, 0=主模块基址
EndAddress: 结束地址, 0=自动计算模块大小
返回结果数
*/
ULONG WINAPI PatternScan(ULONG PID, const char* Pattern, ULONG64* Results, ULONG MaxResults, ULONG64 StartAddress, ULONG64 EndAddress, LONG RipOffset);
//Mouse: 0相对 1绝对
BOOL WINAPI MoveMouse(int X, int Y, ULONG Mouse);
//Button: 1左 2右 3中 5下侧 6上侧, Flags: 0按下 1抬起 2点击
BOOL WINAPI ClicMouse(ULONG Button, ULONG Flags);
//Delta: 滚轮增量 正上负下
BOOL WINAPI MouseWheel(int Delta);
//VirtualKey: 虚拟键码, Flags: 0按下 1释放
BOOL WINAPI ClicKeyBoard(ULONG VirtualKey, ULONG Flags);

#pragma pack(push, 1)
typedef struct _VAD_INFO {
    ULONG64 BaseAddress;
    ULONG64 RegionSize;
    ULONG   Protection;
    ULONG   Type;
    ULONG   IsPrivate;
    ULONG   VadType;
    WCHAR   MappedFile[260];
} VAD_INFO, *PVAD_INFO;
#pragma pack(pop)

#define VAD_INFO_TYPE_PRIVATE  0
#define VAD_INFO_TYPE_MAPPED   1
#define VAD_INFO_TYPE_IMAGE    2
//枚举进程VAD
ULONG WINAPI EnumVad(ULONG PID, PVAD_INFO VadArray, ULONG MaxCount);
//查询VAD
BOOL WINAPI QueryVad(ULONG PID, ULONG64 Address, PVAD_INFO Info);
//修改VAD保护(PAGE_XXX)，失败返回0
ULONG WINAPI ProtectVad(ULONG PID, ULONG64 Address, ULONG NewProtection);
//远程CALL
BOOL WINAPI RemoteExecute(ULONG PID, ULONG64 Address);
BOOL WINAPI RemoteCreateThread(ULONG PID, ULONG64 Address, ULONG64 Param, ULONG Mode);

/*
远程CALLS 1=成功
Mode: 0=同步 1=异步
FloatArgs: 浮点参数标记 如13表示第1和第3个参数为浮点数
TimeoutMs: 0=同步等待
*/
ULONG64 WINAPI RemoteCallS(ULONG PID, ULONG64 FuncAddr,
    ULONG64 Arg1, ULONG64 Arg2, ULONG64 Arg3, ULONG64 Arg4,
    ULONG64 Arg5, ULONG64 Arg6, ULONG64 Arg7, ULONG64 Arg8,
    ULONG Mode, ULONG FloatArgs, ULONG TimeoutMs, ULONG64* ReturnValue);

//ID取名 FullPath: 0进程名 1完整路径
const char* WINAPI GetProcessName(ULONG PID, BOOL FullPath);  
//名取ID 如同名返回 PID PID PID(需手动处理成整数型   限制进程名14字符-建议直接用系统api
const char* WINAPI GetProcessIdByName(const char* ProcessName);  
//枚举线程 返回线程 TID TID TID TID(需手动处理成整数型
const char* WINAPI EnumThreads(ULONG PID);  
//挂起线程
int WINAPI SuspendThreadEx(ULONG TID);
//恢复线程
int WINAPI ResumeThreadEx(ULONG TID);
//结束线程 内核线程
int WINAPI TerminateThreadEx(ULONG TID);  
//取线程入口地址
ULONG64 WINAPI GetThreadStartAddress(ULONG TID);
//取线程状态
int WINAPI GetThreadState(ULONG TID);
//删除文件/文件夹 Path: 绝对文件/文件夹路径
BOOL WINAPI ForceDelete(const char* Path);  

//内存注入 1=成功
ULONG WINAPI InjectDllByData(ULONG PID, const void* DllData, ULONG DllSize);

//APC内存注入 1=成功
ULONG WINAPI ApcInjectDllMemory(ULONG PID, const void* DllData, ULONG DllSize);
//APC路径注入 加壳用这个 1=成功
ULONG WINAPI ApcInjectDllByPath(ULONG PID, const char* DllPath);

//隐藏进程 UnlinkEx:1=断链 退出进程前必须调用还原
ULONG WINAPI HideProcess(ULONG PID, ULONG UnlinkEx);
//还原隐藏进程
ULONG WINAPI UnhideProcess(ULONG PID);
//保护进程
ULONG WINAPI ProtectProcess(ULONG PID);
//还原保护进程
ULONG WINAPI UnprotectProcess(ULONG PID);
//提权到SYSTEM
ULONG WINAPI ElevateProcess(ULONG PID);
//结束进程
ULONG WINAPI TerminateProcessByPid(ULONG PID);
//进程签名(Level: 8=Microsoft级, 0=解除限制)
ULONG WINAPI SetProcessSignatureLevel(ULONG PID, ULONG Level);
//进程反调试
ULONG WINAPI AntiDebugProcess(ULONG PID);
//进程剥离 全系统SeDebugPrivilege, 返回剥离数
ULONG WINAPI StripSeDebugPrivilege(ULONG ExcludePid);
//模块隐藏: 断链+VAD摘除
ULONG WINAPI HideModule(ULONG PID, ULONG64 DllBase);

//EXE内存加载 1=成功
ULONG WINAPI LoadExeMemory(ULONG PID, const void* ExeData, ULONG ExeSize);

//反截图 1=启用 0=取消
ULONG WINAPI AntiScreenshot(ULONG64 hWnd, ULONG Enable);

//窗口保护  Hwnd,Enable填0取消所有保护
//必须在 GUI 进程上下文中调用
ULONG WINAPI ProtectWindow(ULONG64 Hwnd, ULONG Enable);

//硬盘序列号修改 Action: 1=启用 0=禁用 2=查询状态
ULONG WINAPI SpoofDiskSerial(ULONG Action);

//模块转储 FixPE: 1=修复PE头 0=原始dump
int WINAPI DumpModule(ULONG PID, const char* ModuleName, const char* OutputPath, ULONG FixPE, ULONG Mode);
//内核驱动转储 FixPE: 1=修复PE头 0=原始dump
int WINAPI DumpKernelModule(const char* DriverName, const char* OutputPath, ULONG FixPE);

//连接服务器 (IP或域名, 内部自动DNS解析)
int WINAPI DrvWsConnect(const char* IP, int Port, const char* Path);
//发送数据帧 IsBinary: 0=文本帧 1=二进制帧
int WINAPI DrvWsSend(const void* Data, int Size, int IsBinary);
//断开连接
void WINAPI DrvWsDisconnect(void);
//查询连接状态 1=已连接 0=未连接
int WINAPI DrvWsStatus(void);

//驱动HTTP GET请求
//IP: 服务器IP或域名
//Path: URL路径 (如 "/" 或 "/?key=abc")
//OutBuf/BufSize: 响应body缓冲, OutLen: 实际body长度
//返回: 1=成功, 0=失败
int WINAPI DrvHttpGet(const char* IP, int Port, const char* Path,
    void* OutBuf, int BufSize, int* OutLen);
//驱动HTTP POST请求
//PostData/PostSize: POST body数据
//OutBuf/BufSize: 响应body缓冲, OutLen: 实际body长度
//返回: 1=成功, 0=失败
int WINAPI DrvHttpPost(const char* IP, int Port, const char* Path,
    const void* PostData, int PostSize,
    void* OutBuf, int BufSize, int* OutLen);

int WINAPI DrvHttpGetEx(const char* IP, int Port, const char* Path,
    const char* Headers,
    void* OutBuf, int BufSize, int* OutLen,
    char* RespHeaders, int HdrBufSize, int* HdrLen);

int WINAPI DrvHttpPostEx(const char* IP, int Port, const char* Path,
    const char* Headers,
    const void* PostData, int PostSize,
    void* OutBuf, int BufSize, int* OutLen,
    char* RespHeaders, int HdrBufSize, int* HdrLen);

//取物理屏幕宽度
int WINAPI GetPhysicalScreenWidth(void);
//取物理屏幕高度
int WINAPI GetPhysicalScreenHeight(void);
//取物理鼠标X坐标
int WINAPI GetPhysicalMouseX(void);
//取物理鼠标Y坐标
int WINAPI GetPhysicalMouseY(void);
//窗口句柄取进程PID
ULONG WINAPI HwndToPid(ULONG64 Hwnd);
//鼠标光标所在窗口HWND
ULONG64 WINAPI GetCursorHwnd();
//鼠标光标所在窗口PID
ULONG WINAPI GetCursorWindowPid();


//VT开启 返回1成功 0失败 StealthMode: 1=模拟VT关闭 0=正常模式
unsigned long WINAPI VtInit(int StealthMode);
//VT关闭 返回1成功 0失败
unsigned long WINAPI VtShutdown(void);
//VT状态 返回虚拟化CPU核心数 0=未激活
unsigned long WINAPI VtStatus(void);

typedef struct _VT_HOOK_LOG_ENTRY {
    unsigned __int64 timestamp;
    unsigned __int64 guest_rip;
    unsigned __int64 guest_cr3;
    unsigned __int64 guest_phys;
    unsigned long   access_type;
    unsigned long   hook_index;
} VT_HOOK_LOG_ENTRY, *PVT_HOOK_LOG_ENTRY;

#define VT_HOOK_LOG_ENTRY_SIZE  40UL
#define VT_HOOK_ACCESS_READ     0x01UL
#define VT_HOOK_ACCESS_WRITE    0x02UL
#define VT_HOOK_ACCESS_EXECUTE  0x04UL

typedef char VT_HOOK_LOG_ENTRY_SIZE_CHECK[
    sizeof(VT_HOOK_LOG_ENTRY) == VT_HOOK_LOG_ENTRY_SIZE ? 1 : -1];

//EPT Hook (用户态VA)
//PatchBytes: 替换字节(最大16) PatchSize: 字节数 LogEnabled: 1=记录命中
//HookMode: 0=MTF 1=延迟恢复 2=仅执行重定向
unsigned long WINAPI VtEptHook(ULONG PID, ULONG64 VA,
    PVOID PatchBytes, ULONG PatchSize, ULONG LogEnabled, ULONG HookMode);
//EPT Hook (内核VA)
unsigned long WINAPI VtEptHookKernel(ULONG64 KVA,
    PVOID PatchBytes, ULONG PatchSize, ULONG LogEnabled, ULONG HookMode);
//移除EPT Hook
unsigned long WINAPI VtEptUnhook(ULONG PID, ULONG64 VA);
//读取Hook命中日志 返回条目数
unsigned long WINAPI VtHookLog(PVT_HOOK_LOG_ENTRY OutEntries, ULONG MaxEntries);

//VT读进程内存
int WINAPI VtReadMemory(ULONG PID, ULONG64 VA, PVOID Buffer, ULONG Size);
//VT写进程内存
int WINAPI VtWriteMemory(ULONG PID, ULONG64 VA, PVOID Buffer, ULONG Size);
//VT写进程内存(保护感知): 目标页只读或COW共享时失败, 不穿透页保护
int WINAPI VtWriteMemoryChecked(ULONG PID, ULONG64 VA, PVOID Buffer, ULONG Size);

//VT读物理内存
int WINAPI VtReadPhysicalMemory(ULONG64 PhysicalAddress, PVOID Buffer, ULONG Size);
//VT写物理内存
int WINAPI VtWritePhysicalMemory(ULONG64 PhysicalAddress, PVOID Buffer, ULONG Size);

//内存隐藏
unsigned long WINAPI VtMemHide(ULONG PID, ULONG64 VA);
//取消内存隐藏
unsigned long WINAPI VtMemUnhide(ULONG PID, ULONG64 VA);

//VAD隐藏
unsigned long WINAPI VtVadHide(ULONG PID, ULONG64 VA);
//VAD取消隐藏
unsigned long WINAPI VtVadUnhide(ULONG PID, ULONG64 VA);

//Per-Process EPT注册
unsigned long WINAPI VtPpeptRegister(ULONG PID);
//Per-Process EPT注销
unsigned long WINAPI VtPpeptUnregister(ULONG PID);
//Per-Process EPT Hook页面
unsigned long WINAPI VtPpeptHook(ULONG PID, ULONG64 VA,
    PVOID PatchBytes, ULONG PatchSize);

//SSDT Hook (via EPT int3)
unsigned long WINAPI VtSsdtHook(ULONG SyscallIndex);
//SSDT Unhook
unsigned long WINAPI VtSsdtUnhook(ULONG SyscallIndex);

//Syscall Hook (MSR_LSTAR) Enable: 1=启用 0=禁用
unsigned long WINAPI VtSyscallHook(ULONG Enable);

//IDT Hook Vector: 中断向量号
unsigned long WINAPI VtIdtHook(ULONG Vector);
//IDT Unhook
unsigned long WINAPI VtIdtUnhook(ULONG Vector);

//枚举模块vt 返回模块数
unsigned long WINAPI VtEnumModules(ULONG PID, PVOID OutBuf, ULONG BufSize);

//DLL注入vt 返回stub地址
ULONG64 WINAPI VtInjectDll(ULONG PID, PVOID DllData, ULONG DllSize);
//DLL卸载vt
ULONG64 WINAPI VtUnloadDll(ULONG PID, ULONG64 ImageBase, ULONG64 EntryPoint, ULONG64 PdataVa);
//Shellcode执行vt 返回执行地址
ULONG64 WINAPI VtExecShellcode(ULONG PID, PVOID Shellcode, ULONG Size);

//申请内存vt 返回分配地址
ULONG64 WINAPI VtAllocMemory(ULONG PID, ULONG64 Size, ULONG Protect);
//释放内存vt
BOOL WINAPI VtFreeMemory(ULONG PID, ULONG64 Address);
//取模块基址vt
ULONG64 WINAPI VtGetModuleBase(ULONG PID, const char* ModuleName);
//远程执行vt
BOOL WINAPI VtRemoteExecute(ULONG PID, ULONG64 Address);

#ifdef __cplusplus
}
#endif

static __inline unsigned char ReadByte(ULONG PID, ULONG64 Address, ULONG Mode) {
    unsigned char val = 0;
    ReadMemory(PID, Address, &val, 1, Mode);
    return val;
}
static __inline BOOL WriteByte(ULONG PID, ULONG64 Address, unsigned char val, ULONG Mode) {
    return WriteMemory(PID, Address, &val, 1, Mode);
}
static __inline short ReadShort(ULONG PID, ULONG64 Address, ULONG Mode) {
    short val = 0;
    ReadMemory(PID, Address, &val, 2, Mode);
    return val;
}
static __inline BOOL WriteShort(ULONG PID, ULONG64 Address, short val, ULONG Mode) {
    return WriteMemory(PID, Address, &val, 2, Mode);
}
static __inline int ReadInt(ULONG PID, ULONG64 Address, ULONG Mode) {
    int val = 0;
    ReadMemory(PID, Address, &val, 4, Mode);
    return val;
}
static __inline BOOL WriteInt(ULONG PID, ULONG64 Address, int val, ULONG Mode) {
    return WriteMemory(PID, Address, &val, 4, Mode);
}
static __inline ULONG64 ReadInt64(ULONG PID, ULONG64 Address, ULONG Mode) {
    ULONG64 val = 0;
    ReadMemory(PID, Address, &val, 8, Mode);
    return val;
}
static __inline BOOL WriteInt64(ULONG PID, ULONG64 Address, ULONG64 val, ULONG Mode) {
    return WriteMemory(PID, Address, &val, 8, Mode);
}
static __inline float ReadFloat(ULONG PID, ULONG64 Address, ULONG Mode) {
    float val = 0.0f;
    ReadMemory(PID, Address, &val, 4, Mode);
    return val;
}
static __inline BOOL WriteFloat(ULONG PID, ULONG64 Address, float val, ULONG Mode) {
    return WriteMemory(PID, Address, &val, 4, Mode);
}
static __inline double ReadDouble(ULONG PID, ULONG64 Address, ULONG Mode) {
    double val = 0.0;
    ReadMemory(PID, Address, &val, 8, Mode);
    return val;
}
static __inline BOOL WriteDouble(ULONG PID, ULONG64 Address, double val, ULONG Mode) {
    return WriteMemory(PID, Address, &val, 8, Mode);
}
static __inline BOOL ReadString(ULONG PID, ULONG64 Address, char* Buffer, ULONG Length, ULONG Mode) {
    return ReadMemory(PID, Address, Buffer, Length, Mode);
}
static __inline BOOL WriteString(ULONG PID, ULONG64 Address, const char* val, ULONG Length, ULONG Mode) {
    return WriteMemory(PID, Address, (PVOID)val, Length + 1, Mode);
}
