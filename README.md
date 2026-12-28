# 键盘模拟器

把本机文本或小文件以“像人一样敲键盘”的方式输入到另一台设备或受限环境中，适用于无法直接复制粘贴的场景（VMware / VirtualBox / Hyper-V / QEMU 虚拟机、VNC / RDP 远程桌面、KVM 物理机控制台等）。

---

## 1. 我该下载哪个版本？

前往 **[最新发布页面](https://github.com/CertStone/keyboard_simulator/releases/latest)**，按你的场景二选一即可：

| 使用场景 | 推荐下载 | 是否需要装驱动 |
| :--- | :--- | :---: |
| **绝大多数场景**（普通窗口、常规远程桌面 / 虚拟机） | **`KeyboardSimulatorGUI.exe`**（单文件开箱即用） | **不需要** |
| **目标窗口拒收模拟按键**（光标在输入框但完全打不出字） | **`KeyboardSimulatorPro-win64.zip`**（便携包，已内置 `bin/viiper.exe`） | 仅首次安装一次 `usbip-win2` 驱动 |

> **说明**：
> - `KeyboardSimulatorPro.exe`（单文件 PRO 版）与 `KeyboardSimulatorPro-win64.zip` 功能一致，区别只是未预装 `bin/viiper.exe`，首次点击界面按钮会自动下载到程序目录下的 `bin/` 文件夹。
> - **默认零驱动兜底**：即使运行 PRO 版或命令行默认模式，只要未安装硬件级驱动，都会自动回退到标准零驱动模式正常工作，不会闪退。

---

## 2. 三步快速上手

### 方式 A：自动输入文本
1. 打开程序，停留在 **「文本输入模式」**，粘贴要输入的文本（会保留原始缩进与换行）。
2. 点 **「开始模拟 (F9)」**，在 5 秒倒计时内把鼠标光标点进目标输入框。
3. 等待输入完成；途中可随时按 **`F11` 暂停/恢复**，或按 **`F10` 强制停止**。

### 方式 B：通过敲键盘传输小文件
文件传输模式会把本地文件自动编码为 Base64，并向目标窗口敲入一行行还原命令来重建文件（支持任意文本或小体积二进制文件）：

1. 切换到 **「文件传输模式」**，拖入或选择本地文件；如果本地文件名包含中文或空格，可在 **「目标文件名」** 框中改成纯英文名（如 `payload.sh`）。
2. 选择目标系统，并在目标机器上提前打开对应窗口：
   - **Linux**：打开终端（Bash / Shell），将光标放在命令行提示符处。
   - **Windows**：打开 **命令提示符（CMD，请勿使用 PowerShell）**，将光标放在命令行提示符处。
3. 点击 **「开始模拟 (F9)」** 并将焦点切到目标命令行即可。

---

## 3. 什么时候需要“硬件级虚拟键盘”？

- **标准零驱动模式（`SendInput`）**：使用 Windows 原生模拟按键接口，零安装、支持中文，但少数严格客户端或受保护环境能识别出“这是软件注入的按键”（带 `LLKHF_INJECTED` 标志）并忽略。
- **硬件级虚拟键盘（虚拟 HID：`usbip-win2` + `VIIPER`）**：往 Windows 新增一把独立的**虚拟 USB 键盘**，发出的按键不带软件注入标志，目标软件会把它当作真实硬件键盘；并且**不挂接在任何物理键盘的驱动栈上**，不会影响你本机物理键盘的热插拔与休眠唤醒。

### 两步启用硬件级模式（可选）

仅当标准模式在你的目标环境里打不出字时才需要配置：

1. **安装一次驱动**：前往 [vadimgrn/usbip-win2 Releases](https://github.com/vadimgrn/usbip-win2/releases/latest) 下载 MSI 安装包（支持 Windows 10 1903+ / Windows 11，微软 WHLK 签名，**无需开启测试模式**），以管理员身份安装后**重启电脑**。
   - 界面内也提供 **「驱动安装指南」** 按钮可直接查看说明并跳转下载页。
   - 卸载方法：直接在 Windows **设置 → 应用** 中卸载 `usbip-win2` 并重启。
2. **一键启动虚拟键盘服务**：
   - 使用 `KeyboardSimulatorPro-win64.zip` 解压运行后，界面已自动识别同目录 `bin/viiper.exe`，点击 **「一键启动 VIIPER」**（或保持勾选「开始前自动启动本地 VIIPER」）即可无黑框启动，仅监听本机 `127.0.0.1`、不弹防火墙，关闭软件时自动退出。
   - 使用单文件 `.exe` 时，点击 **「下载并启动 VIIPER」** 会自动下载经 SHA-256 校验的官方版本到 `<exe目录>/bin/viiper.exe`。

详细的底层原理、协议细节、`WinUHid` 评估对比与手动清理卸载步骤，请参阅 **[README_PRO.md](./README_PRO.md)**。

---

## 4. 从 Interception 迁移（卸载旧驱动指南）

> 本项目自 `3.0.0` 起已**彻底移除**对 Interception 驱动的依赖。旧版 Interception 作为键盘/鼠标类上层过滤驱动挂接在所有物理输入设备栈上，其免费版存在 10 个设备槽位在拔插或睡眠唤醒后不释放的缺陷，可能导致物理键盘彻底失灵。

如果你此前曾安装过 Interception 驱动，请按以下**官方步骤**安全卸载：

1. 前往 [oblitum/Interception Releases](https://github.com/oblitum/Interception/releases) 下载 `Interception.zip` 并解压。
2. 以**管理员身份**打开 CMD 或 PowerShell，进入解压目录下的 `command line installer` 子目录：
   ```cmd
   cd <解压路径>\command line installer
   install-interception.exe /uninstall
   ```
3. 看到卸载成功提示后，**立即重启电脑**使卸载生效。

> ⚠️ **重要警告**：**切勿手动修改注册表中的 `UpperFilters`**！手工误删或改坏键盘/鼠标类的 `UpperFilters` 键值可能导致系统重启后所有物理键盘和鼠标均无法工作。请务必只使用官方 `install-interception.exe /uninstall` 卸载并重启。

---

## 5. 常见问题与注意事项

- **符号错乱 / 打出奇怪字符**：硬件级虚拟键盘和标准模式默认发送的是**物理键位扫描码**，请确保目标机器使用**美式（US）兼容键盘布局**并**关闭中文输入法（IME）**。如果在非美式键盘布局下仅需使用标准模式，可在界面将“标准模式编码”切换为 **纯 Unicode**。
- **需要输入中文或 Emoji**：USB 键盘协议本身不支持直接发中文。硬件级模式默认提供 **「非 ASCII 策略：自动补发 (SendInput)」**，会自动把中文交由标准 Unicode 接口补发（并在日志中提示这些字符带有 `LLKHF_INJECTED` 标志）；如目标环境严格禁止任何软件注入事件，可改为 **跳过** 或 **报错**。
- **目标窗口是管理员权限（如管理员终端 / 部分虚拟机）**：标准模式若以普通权限运行会被 Windows UIPI 拦截，此时请**以管理员身份运行本软件**，或改用硬件级虚拟键盘模式。
- **实际打字速度比设置的延迟略慢**：单次敲键包含“按下保持 + 抬起间隔”（带 Shift 的大写/符号还包含修饰键间隔），因此单字符实际耗时约为所设延迟的 2~3 倍；文件传输建议控制在数十 KB 以内。
- **排查问题与配置保存**：GUI 会自动将常用设置保存在同目录 `settings.json`；遇到问题可点击窗口右下角 **「开启调试日志」**，日志会写入同目录 `logs/keyboard_simulator.log`。
- **热键防自触发**：全局热键使用 `F9` / `F10` / `F11`。后端内置了近期发送键位抑制窗口以防虚拟键盘自触发热键，但请避免在自动化脚本中主动发送这三个功能键。

---

## 6. 开发者源码运行与打包

```powershell
git clone https://github.com/CertStone/keyboard_simulator.git
cd keyboard_simulator
pip install -e ".[dev]"

# 检测当前环境可用后端与原因
keyboard-simulator --list-backends

# 运行测试与代码检查
pytest
ruff check .
```

打包独立可执行文件（加 `--bundle-viiper` 同时生成内置 `bin/viiper.exe` 的便携版 PRO ZIP 包）：

```powershell
pip install -e ".[build]"
python build/pyinstaller_build.py all --bundle-viiper
```

更多文档：
- 硬件级虚拟 HID 详解与方案对比：**[README_PRO.md](./README_PRO.md)**
- 命令行工具（CLI）与 JSON 配置指南：**[README_CLI.md](./README_CLI.md)**
- 技术架构说明：**[docs/ARCHITECTURE.md](./docs/ARCHITECTURE.md)**
- 贡献指南：**[CONTRIBUTING.md](./CONTRIBUTING.md)** ｜ 更新日志：**[CHANGELOG.md](./CHANGELOG.md)**

---

## 📄 许可

本项目采用 [MIT License](./LICENSE)。便携包中伴随分发的独立程序 `bin/viiper.exe` 采用 GPL-3.0 许可，许可证及源码地址见包内 `THIRD_PARTY_LICENSES/` 目录。
