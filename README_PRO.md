# 键盘模拟器 - PRO / 硬件级虚拟 HID 模式指南

PRO 版（以及标准版/CLI 中的 `virtual-hid` / `usbip-viiper` 后端）通过在宿主机新增一把**虚拟 USB HID 键盘**来产生不带 `LLKHF_INJECTED` 标志的硬件级按键，适用于会忽略 `SendInput` 注入事件的虚拟机、远程桌面、KVM 或高防护软件环境。

与旧版键盘类过滤驱动方案不同，虚拟 HID 方案**往系统新增一个虚拟设备**，而**不挂接在任何物理键盘的驱动栈上**，不会影响物理键盘的热插拔与休眠唤醒。

> 若你此前使用过旧版键盘过滤驱动，请先参考 [README.md](./README.md) 中的“迁移与卸载”章节完成卸载并重启。

---

## 1. 技术方案评估与对比

| 评估维度 | **方案 A：`usbip-win2` + `VIIPER`（默认实现）** | **方案 B：`WinUHid`（预留扩展接口）** |
| :--- | :--- | :--- |
| **驱动签名状态** | `usbip-win2` 已获 **WHLK 微软认证**（x64）/ 证明签名（ARM64），支持 Secure Boot，**无需开启测试模式** | 官方构建仅**测试签名**，需 `bcdedit /set testsigning on` + 重启，或自行购买 EV 证书向微软申请签名 |
| **是否触碰物理输入设备栈** | **否**。不挂接 `kbdclass`/`mouclass`。伴随驱动 `usbip2_filter` 仅对 `usbip2_ude` 虚拟主机控制器上的 Hub 创建过滤对象，运行时不附加到物理 USB Hub | **否**。UMDF 2.0 驱动运行在微软内置 `Vhf.sys` 上，仅创建虚拟 HID 设备 |
| **键盘支持完整性** | 完整 USB HID 键盘（256-bit NKRO、Usage ID `0x04`–`0xE7`、全修饰键、F1–F24、扩展导航键、LED 状态反馈） | 完整（基于自定义 HID Report Descriptor） |
| **Python 集成方式** | 纯标准库 `socket` + `json` 调用 VIIPER TCP API（默认 `127.0.0.1:3242`），**零第三方依赖** | `ctypes` 调用 `WinUHid.dll` C ABI |
| **管理员权限要求** | 仅安装/卸载 `usbip-win2` MSI 时需要；**运行时无需管理员权限** | 安装驱动及运行时创建设备**均需管理员权限** |
| **安装与卸载代价** | MSI 标准安装/卸载；安装卸载时 PnP 会短暂重启 USB 3.0 Hub，建议重启电脑；`viiper.exe` 为免安装单文件 | 需开启测试模式并重启 + 安装驱动；卸载需 `pnputil` 清理并关闭测试模式 |
| **打包与分发** | `KeyboardSimulatorPro-win64.zip` 将独立进程 `bin/viiper.exe` 与 GPL-3.0 声明伴随分发，不链接任何原生库 | 需分发 `WinUHid.dll` 及独立驱动安装包 |
| **许可证** | `usbip-win2`：BSD-2-Clause；`VIIPER` 服务端：GPL-3.0，客户端 TCP 协议：MIT（通过独立进程 TCP 通信，保持本项目 MIT 许可） | MIT |

**结论**：`usbip-win2` + `VIIPER`（独立进程 TCP API 模式）是唯一同时满足“免测试模式 / WHLK 签名 / 不挂接物理键盘栈 / 运行时免管理员 / 保持 MIT 许可”的方案，因此作为默认虚拟 HID Provider 实现（`usbip-viiper`）；`WinUHid` 在 `src/keyboard_simulator/backends/providers/winuhid.py` 中保留 Provider 接口与环境探测逻辑，供有自签证书能力的场景扩展。

---

## 2. 安装与使用（`usbip-win2` + `VIIPER`）

### 第一步：安装 `usbip-win2` 驱动（一次性）

1. 从 [vadimgrn/usbip-win2 Releases](https://github.com/vadimgrn/usbip-win2/releases/latest) 下载 MSI 安装包（要求 Windows 10 1903+ 或 Windows 11 x64 / ARM64；界面内点 **「驱动安装指南」** 也可一键跳转）。
2. 以管理员身份运行安装程序；安装过程中 USB 3.0 Hub 会短暂重连一次，安装完成后**重启电脑**。
3. 安装完成后 `usbip.exe` 通常位于 `C:\Program Files\USBip\usbip.exe`（本软件会自动识别该路径与系统 `PATH`）。

### 第二步：一键启动 `VIIPER` 服务

1. **便携包开箱即用**：下载并解压 `KeyboardSimulatorPro-win64.zip`，同目录已附带 `bin/viiper.exe` 与 `THIRD_PARTY_LICENSES/`。运行 `KeyboardSimulatorPro.exe` 后，点击 **「一键启动 VIIPER」** 即可；也可保持勾选 **「开始前自动启动本地 VIIPER」**，点击开始模拟时自动拉起。
2. **单文件 / 源码自动下载**：若程序目录 `<exe目录>/bin/` 与 `PATH` 中均未找到 `viiper.exe`，点击界面 **「下载并启动 VIIPER」**（或 CLI 执行 `keyboard-simulator --download-viiper`）会自动下载锁定版本的官方 `viiper.exe` 并校验 SHA-256，保存到 `<程序目录>/bin/viiper.exe`。
   - 若将程序放在 `C:\Program Files` 等受 UAC 保护的只读目录导致无法写入，请移至桌面或非系统盘目录。
3. 托管启动默认参数为 `--usb.addr=127.0.0.1:3241 --api.addr=127.0.0.1:3242 --no-tray`：仅监听本机回环（不弹防火墙、不暴露局域网）、无额外托盘图标、退出本程序时自动回收子进程；如启动失败会附带捕获的错误输出以便排查。
4. 如你已自行手动运行了 `viiper.exe server`，本程序会直接复用现有服务，不会重复拉起。

### 第三步：运行键盘模拟器

- **打包版**：双击 `KeyboardSimulatorPro.exe`（默认自动选择模式：驱动与 VIIPER 就绪时走硬件级虚拟键盘，未就绪时自动回退标准 `SendInput` 并清晰提示原因）。
- **源码 GUI**（`usbip-viiper` 仅使用 Python 标准库，安装主包即可，`[virtual-hid]` 为可选扩展占位）：
  ```powershell
  pip install -e .
  python .\keyboard_simulator_pro.py
  ```
- **命令行 CLI**：
  ```powershell
  # 一键启动本地 VIIPER 并以自动模式运行（任务结束后自动关闭 VIIPER）
  keyboard-simulator --text "Hello from Virtual HID!" --backend auto --start-viiper

  # 强制指定 usbip-viiper，并自定义 VIIPER 地址
  keyboard-simulator --text "Hello!" --backend usbip-viiper --viiper-addr 127.0.0.1:3242

  # 控制非 ASCII 字符回退策略（sendinput | skip | error）
  keyboard-simulator --text "Hello 世界" --backend virtual-hid --unicode-fallback sendinput
  ```
- 也支持通过环境变量配置 VIIPER 地址：`VIIPER_ADDR=127.0.0.1:3242`（或分别设置 `VIIPER_HOST`、`VIIPER_PORT`），以及通过 `VIIPER_BIN` 指定自定义 `viiper.exe` 路径。

---

## 3. 卸载指南

### 卸载 `VIIPER`

1. 停止正在运行的 `viiper.exe` 进程（若由本程序托管启动，关闭本程序即可自动停止）。
2. 直接删除程序目录下的 `bin/viiper.exe`（以及可选的 `%APPDATA%\VIIPER\` 目录）。

### 卸载 `usbip-win2`

1. 打开 Windows **设置 → 应用 → 已安装的应用**，卸载 `usbip-win2`，卸载过程中 USB 设备会短暂重连，完成后**重启电脑**。
2. 如因异常中断需要手动清理（管理员命令提示符）：
   ```cmd
   pnputil.exe /remove-device /deviceid ROOT\USBIP_WIN2\UDE /subtree
   for /f %P in ('findstr /M /L /Q:u "usbip2_filter usbip2_ude" C:\WINDOWS\INF\oem*.inf') do pnputil.exe /delete-driver %~nxP /uninstall /force
   ```
   然后重启电脑。

---

## 4. 局限与注意事项

- **驱动缺失保护**：当目标为本机回环地址时，即使已单独启动 `viiper.exe`，若本机未检测到 `usbip-win2` 驱动，状态检测仍会如实标记为不可用并回退到 `SendInput`，避免倒计时结束后才报错。
- **物理键位与键盘布局**：虚拟 HID 键盘发送的是 USB HID Usage ID（物理键位），目标设备必须使用**美式（US）兼容键盘布局**且关闭 IME，否则符号映射可能错位。
- **非 ASCII 字符**：HID 协议无法直接输入 Unicode 字符。默认 `--unicode-fallback sendinput` 会将非 ASCII 字符回退给 `SendInput` Unicode 模式并在日志中警告该字符带有 `LLKHF_INJECTED` 标志；如目标环境严格禁止任何 injected 事件，可改用 `--unicode-fallback skip` 或 `error`。
- **防卡键保障**：模拟器在正常结束、用户 `F10` 强制停止以及任何异常中断路径上，都会先向虚拟键盘发送 `release_all()`（清空修饰键与普通键位图）再销毁虚拟设备，避免目标机出现卡键。
- **按键耗时说明**：单次按键包含按下保持与抬起间隔（含修饰键时额外包含修饰键切换间隔），因此实际单字符耗时约为设定 `--delay` 的 2~3 倍。
- **热键行为**：GUI 统一使用 `keyboard` 全局钩子监听 `F9`/`F10`/`F11`。因为虚拟 HID 按键不带 `LLKHF_INJECTED` 标记，后端内置了近期发送键位抑制窗口以防自触发；同时常规文本与文件 Base64 脚本本身不含功能键，物理键盘上的 `F9`/`F10`/`F11` 可随时控制开始/暂停/停止。
