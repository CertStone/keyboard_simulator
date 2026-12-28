# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [3.0.0] - 2026-12-28
### Added
- Backend registry (`keyboard_simulator.backends.registry`) supporting `--backend auto|virtual-hid|usbip-viiper|winuhid|sendinput` and `--list-backends` diagnostics, with automatic fallback to `sendinput` when no virtual HID provider is available.
- Virtual HID facade (`VirtualHidBackend`) and minimal `VirtualHidProvider` interface (`create`, `press`, `release`, `release_all`, `destroy`) with guaranteed `release_all()` anti-stuck-key cleanup on stop and error paths.
- Default virtual HID provider (`UsbipViiperProvider`) communicating with `usbip-win2` + `VIIPER` over pure stdlib TCP sockets (WHLK-signed driver, no physical keyboard filter stack, no Windows Test Mode or runtime admin privileges required).
- Secondary/experimental `WinUHidProvider` scaffold and availability probe.
- Full USB HID Usage Table (`0x04`–`0xE7`) US-layout keymap (`hid_keymap.py`) and configurable `--unicode-fallback sendinput|skip|error` policy (default `sendinput` with `LLKHF_INJECTED` warning log).
- Unified GUI implementation (`src/keyboard_simulator/gui/app.py`) with friendly Chinese backend labels, context-aware control states, driver installation guide, one-click/auto-start VIIPER management (downloaded to `<exe_dir>/bin/viiper.exe` with SHA-256 verification and stderr crash capture), editable target filename in file-transfer mode, portable `settings.json` persistence, high-DPI safe sizing, built-in debug log button, and hotkey self-trigger guard.
- Direct console countdown and status output in CLI even when `--log` is not enabled.
- Portable PRO bundle packaging (`python build/pyinstaller_build.py all --bundle-viiper` -> `KeyboardSimulatorPro-win64.zip` with companion `bin/viiper.exe` and `THIRD_PARTY_LICENSES/`).
- Comprehensive unit test suite covering HID keymap, `VirtualHidBackend`, `UsbipViiperProvider` loopback TCP protocol, upgraded `SendInputBackend`, registry auto-fallback, and CLI/GUI helpers.

### Changed
- Upgraded `SendInputBackend` to send hardware scancodes (`KEYEVENTF_SCANCODE`) for ASCII characters and automatically use `KEYEVENTF_UNICODE` (including surrogate pairs) for non-ASCII characters, with proper delay, Enter handling, and Shift cleanup.
- Unified `keyboard_simulator_gui.py` and `keyboard_simulator_pro.py` into thin entrypoints over the shared `keyboard_simulator.gui` module and updated `build/pyinstaller_build.py`.
- Replaced the `pro` optional extra with `virtual-hid` in `pyproject.toml`, dropped unused `pywin32` dependency, and bumped package version to `3.0.0`.
- Refreshed `README.md` (including the legacy filter driver migration/uninstall guide), `README_PRO.md`, `README_CLI.md`, `docs/ARCHITECTURE.md`, and `CONTRIBUTING.md`.

### Removed
- Legacy keyboard class filter driver backend, its optional dependency, its dedicated hotkey loop, and its PyInstaller hidden imports.

## [2.1.0] - 2025-09-27
### Added
- `build/pyinstaller_build.py` 脚本，可一键调用 PyInstaller 打包 GUI/PRO 可执行程序。
- README 新增 PyInstaller 打包指南，说明依赖安装与构建命令。
- `.github/workflows/release.yml` 自动化发布流程，支持基于标签的自动构建与发布。

### Changed
- 构建选项切换到 PyInstaller，默认清理临时目录并自动收集 GUI/PRO 所需依赖。

## [2.0.0] - 2025-09-26
### Added
- Modular `src/keyboard_simulator` package with configuration, encoding, tasks, and simulator orchestration modules.
- New command-line interface with argparse, backend selection, and reusable configuration loader.
- Shared SendInput backend supporting Unicode and scancode modes.
- Legacy kernel filter backend wrapper with defensive guards (removed in `3.0.0`).
- Comprehensive unit tests for config parsing, encoding, and task planning.
- Project metadata (`pyproject.toml`), MIT license, and contributor guidelines.
- Refreshed documentation and architecture overview.

### Changed
- GUI 和 PRO 工具均复用新的核心逻辑，移除重复的编码/倒计时实现。
- README 全面改版，覆盖 CLI/GUI/PRO 场景与开发流程。

### Removed
- Legacy monolithic logic embedded in `keyboard_simulator.py`.

## [1.0.0] - 2025-09-25
### Added
- keyboard_simulator.py
- keyboard_simulator_gui.py
- keyboard_simulator_pro.py
- 使用几个独立的脚本文件分别作为 CLI、标准 GUI 和专业版 GUI 的入口。
- 简单的README，涵盖基本使用和 PRO 版安装步骤。
