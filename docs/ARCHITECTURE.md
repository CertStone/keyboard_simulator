# 项目架构概览

本文档概述 `keyboard_simulator` 的模块拆分、虚拟 HID 抽象层、后端注册表机制、VIIPER 托管管理以及构建与测试策略。

## 1. 设计目标

- **关注点分离**：配置解析 (`config.py`)、任务规划 (`tasks.py`)、执行编排 (`simulator.py`)、输入后端 (`backends/`) 与图形界面 (`gui/`) 彼此解耦。
- **零驱动默认体验 + 硬件级虚拟 HID 可选扩展**：
  - 未安装任何虚拟 HID 驱动时，通过 `BackendRegistry` 的 `auto` 策略自动回退至零驱动 `SendInputBackend`。
  - 安装 `usbip-win2` + `VIIPER` 后，通过新增虚拟 USB HID 键盘产生不带 `LLKHF_INJECTED` 标志的硬件级输入，**绝不挂接物理键盘类过滤驱动**。
- **可扩展 Provider 模型**：`VirtualHidBackend` 作为统一外观层，具体驱动/协议适配由最小接口 `VirtualHidProvider` 承担。
- **一套 GUI 代码**：标准版 GUI 与 PRO 版 GUI 共享同一套 `keyboard_simulator.gui.app` 实现，仅通过 `GuiProfile` 区分默认后端、自动启动策略和窗口标题；常用配置持久化到便携式 `settings.json`。
- **跨平台安全导入**：所有 Windows API 调用均延迟至运行时检查，非 Windows 平台上 `import` 及单元测试不报错。

## 2. 包结构

```text
keyboard_simulator/
├── src/keyboard_simulator/
│   ├── __init__.py                   # 包入口，导出核心 API 与注册表工具
│   ├── config.py                     # 数据模型 (TextConfig, FileConfig) 及 JSON 解析
│   ├── encoding.py                   # 文件 Base64 编码与 Linux/Windows 还原脚本
│   ├── tasks.py                      # 任务规划 (build_plan -> SimulationPlan)
│   ├── simulator.py                  # 核心编排器 (KeyboardSimulator, SimulatorHooks)
│   ├── cli.py                        # 命令行入口 (argparse + 后端注册表 + VIIPER 托管)
│   ├── logging_config.py             # 统一日志配置
│   ├── gui/
│   │   ├── __init__.py
│   │   └── app.py                    # 统一 Tkinter GUI（支持 STANDARD / PRO 配置档）
│   └── backends/
│       ├── __init__.py
│       ├── base.py                   # AbstractKeyboardBackend 抽象基类与 BackendError
│       ├── hid_keymap.py             # USB HID Usage Table (0x04-0xE7) 美式布局映射表
│       ├── sendinput.py              # Win32 SendInput 后端 (ASCII 扫描码 + 非 ASCII Unicode)
│       ├── virtual_hid.py            # VirtualHidBackend 外观层 (生命周期/防卡键/Unicode 回退)
│       ├── registry.py               # BackendRegistry 与 auto 自动选择/回退逻辑
│       └── providers/
│           ├── __init__.py
│           ├── base.py               # VirtualHidProvider 最小接口
│           ├── usbip_viiper.py       # 默认 Provider: usbip-win2 + VIIPER TCP API
│           ├── viiper_manager.py     # VIIPER 查找、SHA-256 校验下载与子进程生命周期管理
│           └── winuhid.py            # 预留 Provider: WinUHid (UMDF + Vhf.sys)
│
├── keyboard_simulator_gui.py         # 标准版 GUI 轻入口 (STANDARD_PROFILE)
├── keyboard_simulator_pro.py         # PRO 版 GUI 轻入口 (PRO_PROFILE)
├── build/
│   └── pyinstaller_build.py          # PyInstaller 打包脚本（支持 --bundle-viiper 便携包）
├── tests/                            # 单元测试 (pytest)
│   ├── test_config.py
│   ├── test_encoding.py
│   ├── test_hid_keymap.py
│   ├── test_registry_and_cli.py
│   ├── test_sendinput.py
│   ├── test_simulator.py
│   ├── test_tasks.py
│   ├── test_viiper_manager.py
│   └── test_virtual_hid.py
└── .github/workflows/release.yml     # CI 质量检查与自动发布
```

## 3. 核心数据流

1. **入口层（CLI / 统一 GUI）**：收集文本或文件输入、目标文件名、延迟、倒计时、输入方式与非 ASCII 回退策略。
2. **配置与规划**：构建 `TextConfig` 或 `FileConfig`，经 `tasks.build_plan()` 生成 `SimulationPlan`。
3. **可选 VIIPER 自动启动 (`ViiperServerManager`)**：在用户点击「一键启动 VIIPER」、勾选自动启动或 CLI 传入 `--start-viiper` 时，从 `<exe目录>/bin/viiper.exe` 或 `PATH` 启动绑定 `127.0.0.1` 的独立子进程，并后台排空 stderr 用于失败诊断，退出时通过 `atexit` 与窗口关闭钩子自动回收。
4. **后端解析 (`BackendRegistry.create`)**：
   - `auto`：按优先级探测虚拟 HID Provider（默认 `usbip-viiper` → `winuhid`）；在 Windows 本机回环地址下同时校验 VIIPER `ping` 与 `usbip-win2` 驱动存在性，避免“服务存活但缺驱动”导致的假就绪。若有可用 Provider 则返回对应 `VirtualHidBackend`，否则回退到 `SendInputBackend` 并返回可读 `fallback_reason`。
   - `virtual-hid`：选择第一个可用的虚拟 HID Provider，若全部不可用则抛出带详细原因的 `BackendError`。
   - `<provider>` / `sendinput`：显式实例化对应后端。
5. **执行编排 (`KeyboardSimulator.run_plan`)**：
   - 执行倒计时，支持 `pause()` / `resume()` / `stop()`。
   - 在 `with self.backend:` 上下文中逐字符调用 `backend.type_character(char, delay)`。
   - 无论正常完成、用户中止还是运行时异常，退出上下文时必定触发 `backend.stop()`。

## 4. 关键抽象与设计决策

### 4.1 `VirtualHidProvider` 最小接口

定义在 `backends/providers/base.py`，任何虚拟 HID 实现只需提供：

- `check_availability() -> ProviderAvailability`：只读环境探测，不修改系统状态。
- `create()`：创建并等待虚拟 HID 键盘就绪。
- `press(usage: int)`：按下单个 USB HID Usage ID（普通键 `0x04`–`0xDF` 或修饰键 `0xE0`–`0xE7`）。
- `release(usage: int)`：释放单个 HID Usage ID。
- `release_all()`：释放全部按键与修饰键，防止目标机卡键。
- `destroy()`：销毁虚拟设备并释放资源。

### 4.2 默认 Provider：`usbip-viiper` 与 `viiper_manager`

- 架构：`usbip-win2`（WHLK 认证 / BSD-2 内核 USB/IP 虚拟主机驱动）+ `VIIPER`（用户态独立进程，暴露 TCP 管理接口与二进制设备流）。
- 通信协议：纯 Python 标准库 `socket` + `json`，通过 `ping\0`、`bus/list\0`、`bus/create\0`、`bus/{id}/add {"type":"keyboard"}\0` 管理设备，随后在 `bus/{id}/{devId}\0` 流上发送 `[modifiers:u8][count:u8][keys:u8*count]` 二进制按键状态帧并异步排空 LED 反馈字节。
- 便携管理与许可证隔离：`viiper_manager.py` 支持从 `VIIPER_BIN` → `<app_dir>/bin/viiper.exe` → `<app_dir>/viiper.exe` → `PATH` 查找二进制，或按锁定版本的 SHA-256 校验下载到 `<app_dir>/bin/viiper.exe`。通过独立进程 TCP 通信与伴随聚合分发（附带 `THIRD_PARTY_LICENSES/`），避免链接 GPL-3.0 共享库，保持本项目 MIT 许可。

### 4.3 `VirtualHidBackend` 外观层

- **物理键位映射**：通过 `hid_keymap.py` 将美式布局 ASCII 字符及控制键映射为 `HidKeyStroke(usage, modifiers)`；文档明确要求目标机使用 US 兼容键盘布局。
- **非 ASCII 回退**：通过 `UnicodeFallback`（`sendinput` / `skip` / `error`）处理非 ASCII 字符；默认 `sendinput` 延迟初始化 `SendInputBackend(input_method="unicode")` 并在日志中明确提示这些字符将带有 `LLKHF_INJECTED` 标志。
- **防卡键保障**：`press`/`release` 任一环节抛错时立即调用 `provider.release_all()`，`stop()` 中使用 `try...finally` 保证先 `release_all()` 再 `destroy()`。
- **热键防自触发**：记录近期发送的 HID Usage ID 时间戳，供 GUI 的 `keyboard` 全局热键回调检查 `was_recently_emitted("f9"|"f10"|"f11")`，避免虚拟 HID 产生的无 injected 标记按键误触自身热键。

### 4.4 `SendInputBackend` 改进

- 默认 `input_method="auto"`：对美式布局 ASCII 字符、回车、制表符和退格发送 PS/2 Set 1 硬件扫描码（`KEYEVENTF_SCANCODE`，必要时组合 Left Shift `0x2A`），显著提升在虚拟机与远程桌面中的兼容性；非 ASCII 字符（含 UTF-16 代理对）自动回退至 `KEYEVENTF_UNICODE`。
- 严格遵循 `delay` 间隔并在中途异常时自动释放已按下的 Shift 键；遇到 Win32 错误码 `5`（UIPI 权限拦截）时附带中文提权/切换虚拟 HID 提示。

## 5. 测试与发布策略

- **单元测试**：
  - 使用 `FakeHidProvider`、本地回环 `_FakeViiperServer` 和 `FakeUser32` 完整覆盖 HID 映射、修饰键、异常防卡键、`UsbipViiperProvider` TCP 线协议与驱动缺失检测、`ViiperServerManager` 校验下载与子进程管理、`SendInputBackend` 扫描码/Unicode 路径、`BackendRegistry` 的 `auto` 自动回退以及 CLI/GUI 辅助逻辑。
  - 所有测试均不依赖真实驱动或管理员权限，可在 Windows 与非 Windows CI 环境中稳定执行。
- **打包与发布**：
  - `build/pyinstaller_build.py` 分别以 `keyboard_simulator_gui.py` 与 `keyboard_simulator_pro.py` 为入口打包 `KeyboardSimulatorGUI.exe` 与 `KeyboardSimulatorPro.exe`。
  - 附加 `--bundle-viiper` 参数时，额外生成便携包 `dist/KeyboardSimulatorPro-win64.zip`，内置 `KeyboardSimulatorPro.exe`、经 SHA-256 校验的独立进程 `bin/viiper.exe`、`README_QUICKSTART.txt` 以及 `THIRD_PARTY_LICENSES/`（GPL-3.0 许可证与源码地址）。
  - `.github/workflows/release.yml` 在打包前自动执行 `ruff check .` 和 `pytest`，并将单文件 EXE 与便携 ZIP 一并上传至 GitHub Release。
