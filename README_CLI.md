# 键盘模拟器 - 命令行界面 (CLI)

命令行界面 (CLI) 为开发者和自动化脚本提供无界面的键盘模拟能力，支持后端自动探测、倒计时实时提示与优雅回退。

## 1. 功能概览

- **多种输入模式**：直接通过 `--text` 输入文本、通过 `--file` 传输文件，或通过 `--config` 加载 JSON 配置文件。
- **后端注册表与自动回退**：支持 `--backend auto|virtual-hid|usbip-viiper|winuhid|sendinput`，默认 `auto`（优先虚拟 HID，无驱动时自动回退到 `sendinput` 并提示原因）。
- **内置 VIIPER 托管**：支持 `--download-viiper` 自动下载校验并保存至程序目录 `bin/`，以及 `--start-viiper` 在任务运行期间自动启停本地 VIIPER 服务。
- **后端诊断**：`--list-backends` 一键检测当前环境下所有后端的可用状态与详细原因。
- **非 ASCII 回退策略**：`--unicode-fallback sendinput|skip|error` 控制虚拟 HID 遇到非 ASCII 字符时的行为。
- **日志系统**：默认直接在终端打印倒计时和状态进度；加 `--log` 与 `--log-level` 可同时输出详细文件日志。

## 2. 安装

```powershell
# 激活虚拟环境（可选）
.\.venv\Scripts\Activate.ps1

# 以可编辑模式安装
pip install -e .
```

## 3. 使用方法

### 查看可用后端状态

```powershell
keyboard-simulator --list-backends
```

### 基本用法

**模拟输入文本（默认 `--backend auto`）：**

```powershell
keyboard-simulator --text "Hello, World!"
```

**传输文件到 Linux 目标机（目标窗口需停留在 Bash / Shell 命令行）：**

```powershell
keyboard-simulator --file "C:\path\to\a.txt" --output "remote_a.txt"
```

**传输文件到 Windows 目标机（目标窗口需停留在 CMD 命令提示符，请勿用 PowerShell）：**

```powershell
keyboard-simulator --file "C:\path\to\script.bat" --target-os windows --output "script.bat"
```

### 使用 JSON 配置文件（`--config`）

文本模式示例 (`text_task.json`)：

```json
{
  "mode": "text",
  "text_to_type": "echo hello\n",
  "delay_between_keystrokes": 0.01,
  "countdown_before_start": 5
}
```

文件传输模式示例 (`file_task.json`)，其中 `file_path` 支持相对配置文件所在目录的路径：

```json
{
  "mode": "file",
  "file_path": "./payload.sh",
  "target_os": "linux",
  "output_filename": "payload.sh",
  "delay_between_keystrokes": 0.01,
  "countdown_before_start": 5
}
```

运行配置文件：

```powershell
keyboard-simulator --config .\text_task.json
```

### 虚拟 HID 与 VIIPER 快捷命令

**自动下载官方校验版 VIIPER 到 `<程序目录>/bin/viiper.exe`：**

```powershell
keyboard-simulator --download-viiper
```

**运行前自动拉起本地 VIIPER，结束后自动关闭（需先安装 `usbip-win2` 驱动）：**

```powershell
keyboard-simulator --text "Hello, VM!" --backend auto --start-viiper
```

**显式指定 `usbip-viiper` 与自定义地址：**

```powershell
keyboard-simulator --text "Hello, VM!" --backend usbip-viiper --viiper-addr 127.0.0.1:3242
```

**配置虚拟 HID 遇到非 ASCII 字符时的处理策略：**

```powershell
# 默认 sendinput：非 ASCII 自动回退 SendInput Unicode 并在日志中提示带 LLKHF_INJECTED 标志
keyboard-simulator --text "Hello 世界" --backend virtual-hid --unicode-fallback sendinput

# skip：跳过非 ASCII 字符
keyboard-simulator --text "Hello 世界" --backend virtual-hid --unicode-fallback skip

# error：遇到非 ASCII 字符立即报错并清理设备
keyboard-simulator --text "Hello 世界" --backend virtual-hid --unicode-fallback error
```

### SendInput 与日志选项

**显式使用零驱动 SendInput 后端：**

```powershell
# 默认 --input-method auto（ASCII 使用硬件扫描码，非 ASCII 自动 Unicode）
keyboard-simulator --text "Hello 世界" --backend sendinput

# 强制纯 Unicode 模式（目标机非美式键盘布局时可选）
keyboard-simulator --text "Hello 世界" --backend sendinput --input-method unicode
```

**调整按键延迟、倒计时并启用文件日志：**

```powershell
keyboard-simulator --text "debug session" --delay 0.02 --countdown 3 --log --log-level DEBUG
```

日志文件保存在 `logs/keyboard_simulator.log`。

### 所有可用参数

可通过 `keyboard-simulator --help` 查看完整选项：

- `--config FILE`：加载 JSON 配置文件。
- `--text TEXT`：直接指定要模拟输入的文本。
- `--file FILE`：要传输的本地文件路径。
- `--target-os {windows,linux}`：文件传输目标操作系统（默认 `linux`）。
- `--output FILENAME`：目标系统保存的文件名（默认与本地文件名一致，建议仅含英文、数字、下划线和点）。
- `--delay SECONDS`：按键间隔（秒，默认 `0.01`；单字符含按下与抬起，实际耗时约 2~3 倍）。
- `--countdown SECONDS`：启动前倒计时（秒，默认 `5`）。
- `--backend {auto,virtual-hid,usbip-viiper,winuhid,sendinput}`：选择键盘模拟后端（默认 `auto`）。
- `--unicode-fallback {sendinput,skip,error}`：虚拟 HID 遇到非 ASCII 字符的策略（默认 `sendinput`）。
- `--input-method {auto,scancode,unicode}`：SendInput 输入模式（默认 `auto`）。
- `--viiper-addr HOST:PORT`：自定义 VIIPER TCP API 地址（默认 `127.0.0.1:3242` 或环境变量 `VIIPER_ADDR`）。
- `--start-viiper`：运行前自动拉起本地 `viiper.exe`（仅监听 `127.0.0.1`），任务结束后自动关闭。
- `--download-viiper`：下载锁定版本的官方 `viiper.exe` 到程序目录 `bin/` 并校验 SHA-256。
- `--list-backends`：列出所有后端可用状态与原因后退出。
- `--log`：启用文件和控制台详细日志。
- `--log-level {DEBUG,INFO,WARNING,ERROR,CRITICAL}`：日志级别（默认 `INFO`）。
