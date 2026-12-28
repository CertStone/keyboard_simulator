"""Unified Tkinter GUI supporting Standard and PRO (Virtual HID) profiles."""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import threading
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, cast

from ..backends import (
    AUTO_BACKEND,
    SENDINPUT_BACKEND,
    VIRTUAL_HID_BACKEND,
    BackendError,
    BackendStatus,
    UnicodeFallback,
    create_backend,
    list_backend_statuses,
)
from ..backends.providers.usbip_viiper import UsbipViiperProvider
from ..backends.providers.viiper_manager import (
    USBIP_WIN2_RELEASES_URL,
    VIIPER_VERSION,
    ViiperServerManager,
    default_viiper_path,
    download_viiper,
    find_viiper_binary,
)
from ..backends.sendinput import InputMethod
from ..config import ConfigError, FileConfig, TargetOS, TextConfig
from ..logging_config import disable_logging, setup_logging
from ..simulator import KeyboardSimulator, SimulatorHooks
from ..tasks import build_plan

logger = logging.getLogger(__name__)


@dataclass(slots=True, frozen=True)
class GuiProfile:
    """Branding and default backend configuration for a GUI build variant."""

    variant: str
    title: str
    default_backend: str = AUTO_BACKEND
    idle_hint: str = "状态: 空闲"
    default_auto_start_viiper: bool = False


STANDARD_PROFILE = GuiProfile(
    variant="gui",
    title="键盘模拟器 GUI",
    default_backend=SENDINPUT_BACKEND,
    idle_hint="状态: 空闲（标准零驱动模式，可随时切换硬件级虚拟键盘）",
    default_auto_start_viiper=False,
)

PRO_PROFILE = GuiProfile(
    variant="pro",
    title="键盘模拟器 PRO (虚拟 HID)",
    default_backend=AUTO_BACKEND,
    idle_hint="状态: 空闲（优先硬件级虚拟键盘，无驱动时自动回退标准模式）",
    default_auto_start_viiper=True,
)

STATUS_MAP = {
    "idle": "状态: 空闲",
    "countdown": "状态: {seconds_left} 秒后开始，请将光标切到目标窗口...",
    "running": "状态: 运行中... 请勿操作键鼠！",
    "paused": "状态: 已暂停（按 F11 恢复）",
    "completed": "状态: 任务完成",
    "stopped": "状态: 用户已停止",
    "aborting": "状态: 正在中止...",
    "error": "状态: 发生错误",
}

BACKEND_OPTIONS: List[Tuple[str, str]] = [
    (AUTO_BACKEND, "自动选择（推荐：优先硬件级，无驱动回退标准）"),
    (UsbipViiperProvider.name, "硬件级虚拟键盘（usbip-win2 + VIIPER）"),
    (SENDINPUT_BACKEND, "标准零驱动模式（SendInput）"),
]

UNICODE_FALLBACK_OPTIONS: List[Tuple[str, str]] = [
    (UnicodeFallback.SENDINPUT.value, "自动补发 (SendInput)"),
    (UnicodeFallback.SKIP.value, "跳过非 ASCII 字符"),
    (UnicodeFallback.ERROR.value, "遇到非 ASCII 报错"),
]

FILE_TARGET_TIPS: Dict[str, str] = {
    "linux": (
        "提示：请先在目标 Linux 窗口打开终端（Bash/Shell），将光标置于命令行后再开始；"
        "目标文件名建议仅用英文、数字、下划线和点。"
    ),
    "windows": (
        "提示：请先在目标 Windows 窗口打开命令提示符（CMD，请勿使用 PowerShell），"
        "将光标置于命令行后再开始；目标文件名建议仅用英文、数字、下划线和点。"
    ),
}

SETTINGS_FILENAME = "settings.json"


def backend_id_to_label(backend_id: str) -> str:
    """Convert an internal backend identifier to its user-friendly GUI label."""
    for bid, label in BACKEND_OPTIONS:
        if bid == backend_id:
            return label
    return backend_id


def label_to_backend_id(label: str) -> str:
    """Convert a GUI label back to its canonical backend identifier."""
    for bid, lbl in BACKEND_OPTIONS:
        if lbl == label or bid == label:
            return bid
    return label


def unicode_fallback_to_label(policy: str) -> str:
    for pid, label in UNICODE_FALLBACK_OPTIONS:
        if pid == policy:
            return label
    return policy


def label_to_unicode_fallback(label: str) -> str:
    for pid, lbl in UNICODE_FALLBACK_OPTIONS:
        if lbl == label or pid == label:
            return pid
    return UnicodeFallback.SENDINPUT.value


def load_ui_settings(app_dir: Path, variant: str) -> Dict[str, Any]:
    """Best-effort load of persisted GUI settings for a specific profile variant."""
    path = app_dir / SETTINGS_FILENAME
    try:
        if not path.is_file():
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get(variant), dict):
            return cast(Dict[str, Any], data[variant])
    except Exception as exc:
        logger.debug("Ignoring unreadable GUI settings %s: %s", path, exc)
    return {}


def save_ui_settings(app_dir: Path, variant: str, profile_settings: Dict[str, Any]) -> None:
    """Best-effort save of GUI settings into `<app_dir>/settings.json`."""
    path = app_dir / SETTINGS_FILENAME
    try:
        existing: Dict[str, Any] = {}
        if path.is_file():
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                existing = loaded
        existing[variant] = profile_settings
        path.write_text(json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as exc:
        logger.debug("Could not persist GUI settings to %s: %s", path, exc)


def format_backend_status_line(
    selected_backend: str, statuses: List[BackendStatus]
) -> str:
    """Format a concise one-line status summary for the selected backend."""
    by_name: Dict[str, BackendStatus] = {item.name: item for item in statuses}

    if selected_backend == AUTO_BACKEND:
        vhid = by_name.get(VIRTUAL_HID_BACKEND)
        sendinput = by_name.get(SENDINPUT_BACKEND)
        if vhid and vhid.available:
            return f"硬件级模式已就绪 (auto -> 虚拟 HID): {vhid.reason}"
        vhid_reason = vhid.reason if vhid else "未检测到虚拟 HID provider"
        if sendinput and sendinput.available:
            return f"virtual-hid 不可用 ({vhid_reason}) -> 将自动回退到标准模式 (SendInput)"
        si_reason = sendinput.reason if sendinput else "SendInput 不可用"
        return f"当前无可用后端: virtual-hid({vhid_reason}); sendinput({si_reason})"

    status = by_name.get(selected_backend)
    if status is None:
        return f"未知后端: {selected_backend}"
    prefix = "已就绪" if status.available else "不可用"
    return f"[{prefix}] {status.display_name}: {status.reason}"


def configure_runtime_logging(argv: Optional[List[str]] = None) -> bool:
    """Enable file/console logging when running from source or with --log.

    Returns True if logging was enabled.
    """
    args = argv if argv is not None else sys.argv
    if Path("pyproject.toml").exists() or "--log" in args:
        setup_logging()
        return True
    disable_logging()
    return False


def _open_directory_in_explorer(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        os.startfile(str(directory))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(directory)])
    else:
        subprocess.Popen(["xdg-open", str(directory)])


def _load_tk_dependencies():
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    from tkinterdnd2 import DND_FILES, TkinterDnD

    return tk, ttk, messagebox, filedialog, TkinterDnD, DND_FILES


def _load_keyboard_module():
    try:
        import keyboard

        return keyboard
    except Exception as exc:  # pragma: no cover - optional on headless/non-Win
        logger.warning("Unable to import keyboard module for global hotkeys: %s", exc)
        return None


class App:
    """Unified GUI application hosting both Standard and PRO profiles."""

    def __init__(
        self,
        profile: GuiProfile = STANDARD_PROFILE,
        *,
        logging_enabled: bool = False,
    ) -> None:
        tk, ttk, messagebox, filedialog, TkinterDnD, DND_FILES = _load_tk_dependencies()
        self._tk = tk
        self._ttk = ttk
        self._messagebox = messagebox
        self._filedialog = filedialog
        self._dnd_files = DND_FILES
        self._keyboard = _load_keyboard_module()

        self.profile = profile
        self._logging_enabled = logging_enabled
        self.viiper_manager = ViiperServerManager()
        saved = load_ui_settings(self.viiper_manager.app_dir, profile.variant)

        self.root = TkinterDnD.Tk()
        self.root.title(profile.title)
        self.root.minsize(660, 620)
        self.root.resizable(True, True)

        self.is_running = False
        self.is_paused = False
        self._viiper_busy = False

        initial_backend = str(saved.get("backend", profile.default_backend))
        if initial_backend not in {bid for bid, _ in BACKEND_OPTIONS}:
            initial_backend = profile.default_backend
        initial_unicode = str(saved.get("unicode_fallback", UnicodeFallback.SENDINPUT.value))
        if initial_unicode not in {pid for pid, _ in UNICODE_FALLBACK_OPTIONS}:
            initial_unicode = UnicodeFallback.SENDINPUT.value
        initial_input_method = str(saved.get("input_method", "auto"))
        if initial_input_method not in {"auto", "unicode"}:
            initial_input_method = "auto"
        initial_target_os = str(saved.get("target_os", "linux"))
        if initial_target_os not in {"linux", "windows"}:
            initial_target_os = "linux"
        initial_auto_start = bool(
            saved.get("auto_start_viiper", profile.default_auto_start_viiper)
        )
        self._initial_delay = str(saved.get("delay", "0.01"))
        self._initial_countdown = str(saved.get("countdown", "5"))

        self.file_path = tk.StringVar()
        self.output_filename = tk.StringVar()
        self.target_os = tk.StringVar(value=initial_target_os)
        self.file_tip_var = tk.StringVar(value=FILE_TARGET_TIPS[initial_target_os])

        # Canonical backend & unicode fallback vars (kept synced with friendly combobox labels)
        self.backend_var = tk.StringVar(value=initial_backend)
        self.backend_label_var = tk.StringVar(value=backend_id_to_label(initial_backend))
        self.unicode_fallback = tk.StringVar(value=initial_unicode)
        self.unicode_fallback_label_var = tk.StringVar(
            value=unicode_fallback_to_label(initial_unicode)
        )
        self.input_method = tk.StringVar(value=initial_input_method)
        self.auto_start_viiper = tk.BooleanVar(value=initial_auto_start)

        self.backend_status_var = tk.StringVar(value="正在检测可用后端...")
        self.viiper_status_var = tk.StringVar(value="")
        self.status_var = tk.StringVar(value=profile.idle_hint)

        self.simulator: Optional[KeyboardSimulator] = None
        self.simulation_thread: Optional[threading.Thread] = None
        self._backend_statuses: List[BackendStatus] = []
        self._sendinput_radios: List[Any] = []

        logger.info("Initializing unified GUI application (profile=%s).", profile.variant)
        self._create_widgets()
        self._fit_window_to_content()
        self._refresh_backend_statuses()
        self._setup_hotkeys()
        self.root.protocol("WM_DELETE_WINDOW", self._on_closing)
        logger.info("GUI initialized successfully.")

    def mainloop(self) -> None:
        self.root.mainloop()

    # --- UI construction ---
    def _create_widgets(self) -> None:
        tk = self._tk
        ttk = self._ttk

        main_frame = ttk.Frame(self.root, padding="10")
        main_frame.pack(fill=tk.BOTH, expand=True)

        self.notebook = ttk.Notebook(main_frame)
        self.notebook.pack(fill=tk.BOTH, expand=True, pady=(0, 6))
        text_frame = ttk.Frame(self.notebook, padding="10")
        file_frame = ttk.Frame(self.notebook, padding="10")
        self.notebook.add(text_frame, text="文本输入模式")
        self.notebook.add(file_frame, text="文件传输模式")

        # Tab 1: Text input
        ttk.Label(
            text_frame,
            text="在此输入或粘贴要自动键入的文本（保留原始缩进与换行）:",
        ).pack(anchor="w")
        self.text_widget = tk.Text(text_frame, wrap="word", height=8, width=65)
        self.text_widget.pack(fill=tk.BOTH, expand=True, pady=(5, 0))

        # Tab 2: File transfer
        file_input_frame = ttk.Frame(file_frame)
        file_input_frame.pack(fill=tk.X, pady=(2, 6))
        ttk.Label(file_input_frame, text="本地文件:").pack(side=tk.LEFT, padx=(0, 6))
        self.file_path_entry = ttk.Entry(file_input_frame, textvariable=self.file_path)
        self.file_path_entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.select_file_button = ttk.Button(
            file_input_frame, text="选择文件...", command=self._select_file
        )
        self.select_file_button.pack(side=tk.LEFT, padx=(6, 0))

        output_name_frame = ttk.Frame(file_frame)
        output_name_frame.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(output_name_frame, text="目标文件名:").pack(side=tk.LEFT, padx=(0, 6))
        self.output_filename_entry = ttk.Entry(
            output_name_frame, textvariable=self.output_filename
        )
        self.output_filename_entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Label(
            output_name_frame,
            text="（可选改名，建议仅用英文/数字/下划线）",
            foreground="#666666",
        ).pack(side=tk.LEFT, padx=(6, 0))

        self.drop_target_label = ttk.Label(
            file_frame,
            text="\n请将文件拖拽至此\n或使用上方按钮选择文件\n",
            relief="solid",
            borderwidth=1,
            anchor="center",
        )
        self.drop_target_label.pack(fill=tk.BOTH, expand=True, pady=4)
        self.drop_target_label.drop_target_register(self._dnd_files)  # type: ignore[attr-defined]
        self.drop_target_label.dnd_bind("<<Drop>>", self._on_drop)  # type: ignore[attr-defined]

        os_frame = ttk.Frame(file_frame)
        os_frame.pack(fill=tk.X, pady=(4, 2))
        ttk.Label(os_frame, text="目标系统:").pack(side=tk.LEFT, padx=(0, 10))
        ttk.Radiobutton(
            os_frame,
            text="Linux (终端 / Bash)",
            variable=self.target_os,
            value="linux",
            command=self._on_target_os_changed,
        ).pack(side=tk.LEFT)
        ttk.Radiobutton(
            os_frame,
            text="Windows (命令提示符 CMD)",
            variable=self.target_os,
            value="windows",
            command=self._on_target_os_changed,
        ).pack(side=tk.LEFT, padx=12)

        self.file_tip_label = ttk.Label(
            file_frame,
            textvariable=self.file_tip_var,
            wraplength=610,
            justify="left",
            foreground="#555555",
        )
        self.file_tip_label.pack(fill=tk.X, pady=(2, 0))

        # Section: Backend & virtual HID driver status
        backend_frame = ttk.LabelFrame(main_frame, text="输入方式与硬件级虚拟键盘", padding="10")
        backend_frame.pack(fill=tk.X, pady=(4, 4))

        row0 = ttk.Frame(backend_frame)
        row0.pack(fill=tk.X)
        ttk.Label(row0, text="输入方式:").pack(side=tk.LEFT, padx=(0, 6))
        self.backend_combo = ttk.Combobox(
            row0,
            textvariable=self.backend_label_var,
            values=[label for _, label in BACKEND_OPTIONS],
            state="readonly",
            width=40,
        )
        self.backend_combo.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.backend_combo.bind("<<ComboboxSelected>>", self._on_backend_selected)

        self.refresh_backend_button = ttk.Button(
            row0, text="刷新检测", command=self._refresh_backend_statuses
        )
        self.refresh_backend_button.pack(side=tk.LEFT, padx=(8, 0))

        row1 = ttk.Frame(backend_frame)
        row1.pack(fill=tk.X, pady=(6, 0))
        self.viiper_action_button = ttk.Button(
            row1,
            text="一键启动 VIIPER",
            command=self._on_viiper_action,
            width=18,
        )
        self.viiper_action_button.pack(side=tk.LEFT)

        self.driver_guide_button = ttk.Button(
            row1,
            text="驱动安装指南",
            command=self._show_driver_guide,
            width=13,
        )
        self.driver_guide_button.pack(side=tk.LEFT, padx=(6, 8))

        self.viiper_status_label = ttk.Label(
            row1,
            textvariable=self.viiper_status_var,
            wraplength=390,
            justify="left",
            foreground="#444444",
        )
        self.viiper_status_label.pack(side=tk.LEFT, fill=tk.X, expand=True)

        row2 = ttk.Frame(backend_frame)
        row2.pack(fill=tk.X, pady=(6, 0))
        self.auto_start_viiper_check = ttk.Checkbutton(
            row2,
            text="开始前自动启动本地 VIIPER（已装驱动时）",
            variable=self.auto_start_viiper,
        )
        self.auto_start_viiper_check.pack(side=tk.LEFT)

        ttk.Label(row2, text="非 ASCII 策略:").pack(side=tk.LEFT, padx=(14, 4))
        self.unicode_fallback_combo = ttk.Combobox(
            row2,
            textvariable=self.unicode_fallback_label_var,
            values=[label for _, label in UNICODE_FALLBACK_OPTIONS],
            state="readonly",
            width=19,
        )
        self.unicode_fallback_combo.pack(side=tk.LEFT)
        self.unicode_fallback_combo.bind(
            "<<ComboboxSelected>>", self._on_unicode_fallback_selected
        )

        self.backend_status_label = ttk.Label(
            backend_frame,
            textvariable=self.backend_status_var,
            wraplength=630,
            justify="left",
            foreground="#333333",
        )
        self.backend_status_label.pack(fill=tk.X, pady=(6, 0))

        # Section: Timing & SendInput settings
        settings_frame = ttk.LabelFrame(main_frame, text="通用设置", padding="10")
        settings_frame.pack(fill=tk.X, pady=(4, 6))

        ttk.Label(settings_frame, text="按键延迟(秒):").grid(
            row=0, column=0, sticky="w", padx=5, pady=4
        )
        self.delay_spinbox = ttk.Spinbox(
            settings_frame, from_=0.0, to=1.0, increment=0.01, format="%.2f", width=8
        )
        self.delay_spinbox.set(self._initial_delay)
        self.delay_spinbox.grid(row=0, column=1, sticky="w", padx=5, pady=4)

        ttk.Label(settings_frame, text="启动倒计时(秒):").grid(
            row=0, column=2, sticky="w", padx=15, pady=4
        )
        self.countdown_spinbox = ttk.Spinbox(settings_frame, from_=0, to=60, width=8)
        self.countdown_spinbox.set(self._initial_countdown)
        self.countdown_spinbox.grid(row=0, column=3, sticky="w", padx=5, pady=4)

        ttk.Label(settings_frame, text="标准模式编码:").grid(
            row=1, column=0, sticky="w", padx=5, pady=4
        )
        method_frame = ttk.Frame(settings_frame)
        method_frame.grid(row=1, column=1, columnspan=3, sticky="w")
        rb_auto = ttk.Radiobutton(
            method_frame,
            text="自动 (ASCII 扫描码 + 中文 Unicode，推荐)",
            variable=self.input_method,
            value="auto",
        )
        rb_auto.pack(side=tk.LEFT, padx=4)
        rb_unicode = ttk.Radiobutton(
            method_frame,
            text="纯 Unicode（非美式键盘布局可选）",
            variable=self.input_method,
            value="unicode",
        )
        rb_unicode.pack(side=tk.LEFT, padx=8)
        self._sendinput_radios = [rb_auto, rb_unicode]

        # Section: Controls
        control_frame = ttk.Frame(main_frame)
        control_frame.pack(fill=tk.X, pady=(4, 6))

        self.start_button = ttk.Button(
            control_frame, text="开始模拟 (F9)", command=self._start_simulation
        )
        self.start_button.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=5)

        self.pause_button = ttk.Button(
            control_frame, text="暂停 (F11)", command=self._toggle_pause, state="disabled"
        )
        self.pause_button.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=5, padx=10)

        self.stop_button = ttk.Button(
            control_frame, text="强制停止 (F10)", command=self._force_stop, state="disabled"
        )
        self.stop_button.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=5)

        # Status bar + log helper
        status_bar = ttk.Frame(main_frame, relief=tk.SUNKEN, padding="5")
        status_bar.pack(fill=tk.X, side=tk.BOTTOM, pady=(4, 0))
        self.status_label = ttk.Label(
            status_bar, textvariable=self.status_var, anchor="w"
        )
        self.status_label.pack(side=tk.LEFT, fill=tk.X, expand=True)

        self.log_button = ttk.Button(
            status_bar,
            text="打开日志" if self._logging_enabled else "开启调试日志",
            command=self._on_log_button,
            width=12,
        )
        self.log_button.pack(side=tk.RIGHT, padx=(6, 0))

    def _fit_window_to_content(self) -> None:
        """Fit initial window height cleanly across standard and high-DPI displays."""
        self.root.update_idletasks()
        req_w = max(700, self.root.winfo_reqwidth() + 16)
        req_h = max(680, self.root.winfo_reqheight() + 16)
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        width = min(req_w, max(660, screen_w - 80))
        height = min(req_h, max(620, screen_h - 100))
        self.root.geometry(f"{width}x{height}")

    # --- UI event handlers ---
    def _on_target_os_changed(self) -> None:
        self.file_tip_var.set(FILE_TARGET_TIPS.get(self.target_os.get(), ""))

    def _on_backend_selected(self, _event=None) -> None:
        self.backend_var.set(label_to_backend_id(self.backend_label_var.get()))
        self._update_backend_banner()
        self._sync_option_states()

    def _on_unicode_fallback_selected(self, _event=None) -> None:
        self.unicode_fallback.set(
            label_to_unicode_fallback(self.unicode_fallback_label_var.get())
        )
        self._sync_option_states()

    def _on_log_button(self) -> None:
        log_dir = self.viiper_manager.app_dir / "logs"
        if not self._logging_enabled:
            try:
                setup_logging(log_level="DEBUG", log_dir=log_dir)
                self._logging_enabled = True
                self.log_button.config(text="打开日志")
                self._messagebox.showinfo(
                    "调试日志已开启",
                    f"已开启 DEBUG 调试日志，保存位置：\n{log_dir / 'keyboard_simulator.log'}",
                )
            except OSError as exc:
                self._messagebox.showerror("开启日志失败", f"无法创建日志目录 {log_dir}:\n{exc}")
            return

        try:
            _open_directory_in_explorer(log_dir)
        except Exception as exc:
            self._messagebox.showerror("打开日志目录失败", f"日志目录: {log_dir}\n{exc}")

    def _show_driver_guide(self) -> None:
        has_driver = self.viiper_manager.has_usbip_driver_cli() or sys.platform != "win32"
        driver_line = (
            "当前状态：已检测到 usbip-win2 驱动。"
            if has_driver
            else "当前状态：本机尚未检测到 usbip-win2 驱动。"
        )
        msg = (
            "硬件级虚拟键盘模式（usbip-win2 + VIIPER）说明：\n\n"
            "• 绝大多数场景直接使用「标准零驱动模式」即可，无需安装驱动。\n"
            "• 仅当目标软件/虚拟机拒收模拟按键时，才需要启用硬件级模式。\n\n"
            f"{driver_line}\n\n"
            "两步启用方法（免费、WHLK 微软签名、无需开启测试模式）：\n"
            "1. 安装 usbip-win2 驱动（Win10 1903+ / Win11）并重启电脑；\n"
            "   （不会挂接在物理键盘驱动栈上，卸载可直接通过 Windows 设置 → 应用）\n"
            "2. 回到本软件点击「一键启动 VIIPER」。\n\n"
            "是否现在在浏览器中打开 usbip-win2 官方下载页面？"
        )
        if self._messagebox.askyesno("硬件级虚拟键盘驱动指南", msg):
            webbrowser.open(USBIP_WIN2_RELEASES_URL)

    # --- Backend probing & VIIPER management ---
    def _refresh_backend_statuses(self) -> None:
        self._backend_statuses = list_backend_statuses()
        self._update_backend_banner()
        self._update_viiper_controls()
        self._sync_option_states()

    def _update_backend_banner(self) -> None:
        summary = format_backend_status_line(self.backend_var.get(), self._backend_statuses)
        self.backend_status_var.set(summary)

    def _sync_option_states(self) -> None:
        """Disable controls that do not apply to the currently selected backend."""
        selected = self.backend_var.get()
        is_sendinput_only = selected == SENDINPUT_BACKEND
        is_vhid_only = selected == UsbipViiperProvider.name

        if self.is_running:
            self.unicode_fallback_combo.config(state="disabled")
            self.auto_start_viiper_check.config(state="disabled")
            for rb in self._sendinput_radios:
                rb.config(state="disabled")
            return

        self.unicode_fallback_combo.config(
            state="disabled" if is_sendinput_only else "readonly"
        )
        self.auto_start_viiper_check.config(
            state="disabled" if is_sendinput_only else "normal"
        )
        sendinput_state = "disabled" if is_vhid_only else "normal"
        for rb in self._sendinput_radios:
            rb.config(state=sendinput_state)

    def _update_viiper_controls(self) -> None:
        if self._viiper_busy:
            self.viiper_action_button.config(state="disabled")
            return

        has_driver = self.viiper_manager.has_usbip_driver_cli() or sys.platform != "win32"
        usbip_warn = "" if has_driver else "（缺少 usbip-win2 驱动，请先点击右侧指南安装）"

        if self.viiper_manager.is_managed_running:
            self.viiper_action_button.config(
                text="停止 VIIPER",
                state="disabled" if self.is_running else "normal",
            )
            self.viiper_status_var.set(
                f"本程序已启动 VIIPER ({self.viiper_manager.api_addr}){usbip_warn}"
            )
            return

        if self.viiper_manager.is_server_reachable():
            self.viiper_action_button.config(text="VIIPER 已运行", state="disabled")
            self.viiper_status_var.set(
                f"已检测到外部 VIIPER 服务 ({self.viiper_manager.api_addr}){usbip_warn}"
            )
            return

        binary = find_viiper_binary(self.viiper_manager.app_dir)
        if binary is not None:
            self.viiper_action_button.config(
                text="一键启动 VIIPER",
                state="disabled" if self.is_running else "normal",
            )
            self.viiper_status_var.set(f"本地已就绪: {binary.name}{usbip_warn}")
        else:
            target = default_viiper_path(self.viiper_manager.app_dir)
            self.viiper_action_button.config(
                text="下载并启动 VIIPER",
                state="disabled" if self.is_running else "normal",
            )
            self.viiper_status_var.set(
                f"未找到 viiper.exe，点击可下载 {VIIPER_VERSION} 到 {target.parent}{usbip_warn}"
            )

    def _on_viiper_action(self) -> None:
        if self._viiper_busy or self.is_running:
            return

        if self.viiper_manager.is_managed_running:
            self.viiper_manager.stop()
            self._refresh_backend_statuses()
            return

        if sys.platform == "win32" and not self.viiper_manager.has_usbip_driver_cli():
            choice = self._messagebox.askyesnocancel(
                "尚未检测到 usbip-win2 驱动",
                "硬件级虚拟键盘需要先安装 usbip-win2 驱动并重启电脑，"
                "否则仅启动 VIIPER 无法生效。\n\n"
                "• 点「是」：打开 usbip-win2 官方下载页面（推荐）\n"
                "• 点「否」：仍继续下载/启动 VIIPER 服务\n"
                "• 点「取消」：返回",
            )
            if choice is None:
                return
            if choice is True:
                webbrowser.open(USBIP_WIN2_RELEASES_URL)
                return

        self._viiper_busy = True
        self.viiper_action_button.config(state="disabled")

        def worker() -> None:
            try:
                binary = find_viiper_binary(self.viiper_manager.app_dir)
                if binary is None:
                    self.root.after(
                        0,
                        self.viiper_status_var.set,
                        f"正在下载 VIIPER {VIIPER_VERSION} 到程序目录...",
                    )

                    def on_progress(downloaded: int, total: Optional[int]) -> None:
                        if total and total > 0:
                            pct = int(downloaded * 100 / total)
                            msg = (
                                f"正在下载 VIIPER {VIIPER_VERSION}: "
                                f"{pct}% ({downloaded / 1048576:.1f}/{total / 1048576:.1f} MB)"
                            )
                        else:
                            msg = f"正在下载 VIIPER {VIIPER_VERSION}: {downloaded / 1048576:.1f} MB"
                        self.root.after(0, self.viiper_status_var.set, msg)

                    binary = download_viiper(
                        app_dir=self.viiper_manager.app_dir,
                        progress_callback=on_progress,
                    )

                self.root.after(0, self.viiper_status_var.set, "正在启动 VIIPER 服务...")
                self.viiper_manager.start(binary=binary)
            except Exception as exc:
                logger.error("Failed to start/download VIIPER: %s", exc, exc_info=True)
                self.root.after(
                    0,
                    self._messagebox.showerror,
                    "VIIPER 启动失败",
                    str(exc),
                )
            finally:

                def finish() -> None:
                    self._viiper_busy = False
                    self._refresh_backend_statuses()

                self.root.after(0, finish)

        threading.Thread(target=worker, daemon=True).start()

    # --- Hotkeys & file interactions ---
    def _setup_hotkeys(self) -> None:
        if self._keyboard is None:
            return
        try:
            self._keyboard.add_hotkey("F9", lambda: self.root.after(0, self._on_hotkey, "f9"))
            self._keyboard.add_hotkey("F10", lambda: self.root.after(0, self._on_hotkey, "f10"))
            self._keyboard.add_hotkey("F11", lambda: self.root.after(0, self._on_hotkey, "f11"))
            logger.info("Global hotkeys (F9, F10, F11) registered successfully.")
        except Exception as exc:
            logger.warning("Failed to register global hotkeys: %s", exc, exc_info=True)
            self._messagebox.showwarning(
                "热键警告", "设置全局热键失败。\n\n如果热键无效，请尝试以管理员身份运行。"
            )

    def _on_hotkey(self, key_name: str) -> None:
        # Guard against self-triggering when virtual HID emits non-injected key events
        if self.simulator is not None and self.simulator.backend.was_recently_emitted(key_name):
            logger.debug("Ignored self-emitted virtual HID hotkey: %s", key_name)
            return
        if key_name == "f9":
            self._start_simulation()
        elif key_name == "f10":
            self._force_stop()
        elif key_name == "f11":
            self._toggle_pause()

    def _apply_selected_file(self, path: Path) -> None:
        self.file_path.set(str(path))
        self.output_filename.set(path.name)
        self.drop_target_label.config(text=f"已选择文件:\n{path.name}")

    def _select_file(self) -> None:
        logger.debug("Opening file selection dialog.")
        filepath = self._filedialog.askopenfilename(
            title="选择文件",
            filetypes=(("所有文件", "*.*"), ("文本文档", "*.txt")),
        )
        if filepath:
            path = Path(filepath)
            logger.info("File selected via dialog: %s", path)
            self._apply_selected_file(path)

    def _on_drop(self, event) -> None:
        path_str = event.data.strip()
        if path_str.startswith("{") and path_str.endswith("}"):
            path_str = path_str[1:-1]

        try:
            path = Path(path_str)
            logger.info("File dropped onto window: %s", path)
            if path.exists():
                self._apply_selected_file(path)
            else:
                logger.error("Dropped file path does not exist: %s", path_str)
                self._messagebox.showerror("错误", f"文件路径无效: {path_str}")
        except Exception as exc:
            logger.error("Error processing dropped file path: %s", exc, exc_info=True)
            self._messagebox.showerror("错误", f"处理路径时出错: {path_str}\n{exc}")

    # --- Simulation lifecycle ---
    def _build_config_from_ui(self):
        delay = float(self.delay_spinbox.get())
        countdown = int(self.countdown_spinbox.get())
        if delay < 0 or countdown < 0:
            raise ValueError("倒计时与延迟必须为非负数")

        if self.notebook.index("current") == 0:
            # Use end-1c to remove Tkinter's trailing sentinel newline while keeping
            # leading indentation and intentional trailing newlines intact.
            text = self.text_widget.get("1.0", "end-1c")
            if not text.strip():
                raise ValueError("请输入要自动键入的文本内容")
            return TextConfig(
                text_to_type=text,
                delay_between_keystrokes=delay,
                countdown_before_start=countdown,
            )

        file_path_raw = self.file_path.get().strip()
        if not file_path_raw:
            raise ValueError("请先选择要传输的本地文件")
        file_path = Path(file_path_raw)
        if not file_path.is_file():
            raise ValueError("请选择有效的文件路径")
        target_name = self.output_filename.get().strip() or file_path.name
        return FileConfig(
            file_path=file_path,
            target_os=cast(TargetOS, self.target_os.get()),
            output_filename=target_name,
            delay_between_keystrokes=delay,
            countdown_before_start=countdown,
        )

    def _should_auto_start_viiper(self) -> bool:
        selected = self.backend_var.get()
        if selected not in (AUTO_BACKEND, VIRTUAL_HID_BACKEND, UsbipViiperProvider.name):
            return False
        if not self.auto_start_viiper.get():
            return False
        if sys.platform == "win32" and not self.viiper_manager.has_usbip_driver_cli():
            return False
        if self.viiper_manager.is_server_reachable():
            return False
        return find_viiper_binary(self.viiper_manager.app_dir) is not None

    def _start_simulation(self) -> None:
        if self.is_running or self._viiper_busy:
            logger.warning("Attempted to start simulation while busy or running.")
            return

        try:
            logger.info("Building configuration from UI.")
            config = self._build_config_from_ui()
            plan = build_plan(config)
        except (ValueError, ConfigError) as exc:
            logger.error("Configuration error: %s", exc, exc_info=True)
            self._messagebox.showerror("配置错误", str(exc))
            return
        except Exception as exc:  # pragma: no cover - unexpected
            logger.critical("Failed to build plan: %s", exc, exc_info=True)
            self._messagebox.showerror("错误", f"构建任务失败:\n{exc}")
            return

        selected_backend = self.backend_var.get()
        unicode_policy = cast(UnicodeFallback, self.unicode_fallback.get())
        input_method = cast(InputMethod, self.input_method.get())
        need_auto_viiper = self._should_auto_start_viiper()

        self.is_running = True
        self.is_paused = False
        self._update_controls(running=True)

        def runner() -> None:
            try:
                if need_auto_viiper:
                    self.root.after(0, self.status_var.set, "状态: 正在自动启动本地 VIIPER...")
                    try:
                        self.viiper_manager.start()
                        self.root.after(0, self._update_viiper_controls)
                    except BackendError as start_exc:
                        if selected_backend != AUTO_BACKEND:
                            raise
                        logger.warning(
                            "Auto-start VIIPER failed in auto mode; falling back: %s", start_exc
                        )

                resolved = create_backend(
                    selected_backend,
                    unicode_fallback=unicode_policy,
                    input_method=input_method,
                )
            except (BackendError, ValueError) as exc:
                logger.error("Backend error: %s", exc, exc_info=True)
                self.root.after(0, self._messagebox.showerror, "后端不可用", str(exc))
                self.root.after(0, self._on_status, "error")
                self.root.after(0, self._refresh_backend_statuses)
                return
            except Exception as exc:  # pragma: no cover - unexpected
                logger.critical("Unexpected backend setup error: %s", exc, exc_info=True)
                self.root.after(0, self._messagebox.showerror, "错误", f"初始化后端失败:\n{exc}")
                self.root.after(0, self._on_status, "error")
                return

            if resolved.fallback_reason:
                banner = (
                    f"virtual-hid 不可用 ({resolved.fallback_reason}) -> "
                    f"本次使用标准模式 ({resolved.selected})"
                )
            else:
                banner = f"当前执行方式: {backend_id_to_label(resolved.selected)}"
            self.root.after(0, self.backend_status_var.set, banner)

            hooks = SimulatorHooks(
                on_countdown=lambda left: self.root.after(0, self._on_countdown, left),
                on_status=lambda st: self.root.after(0, self._on_status, st),
            )
            sim = KeyboardSimulator(resolved.backend, hooks)
            self.simulator = sim
            logger.info("Starting simulation with backend=%s.", resolved.selected)

            try:
                sim.run_plan(plan)
            except Exception as exc:  # pragma: no cover - runtime failure
                logger.critical("Runtime error during simulation: %s", exc, exc_info=True)
                self.root.after(
                    0, self._messagebox.showerror, "运行时错误", f"发生错误:\n{exc}"
                )
                self.root.after(0, self._on_status, "error")

        self.simulation_thread = threading.Thread(target=runner, daemon=True)
        self.simulation_thread.start()

    def _force_stop(self) -> None:
        if not self.is_running or self.simulator is None:
            return
        logger.info("Force stop requested by user.")
        self._on_status("aborting")
        self.simulator.stop()

        if self.simulation_thread and self.simulation_thread.is_alive():
            self.simulation_thread.join(timeout=1.5)

        self.is_running = False
        self.is_paused = False
        self._update_controls(running=False)
        if self.status_var.get() == STATUS_MAP["aborting"]:
            self._on_status("stopped")

    def _toggle_pause(self) -> None:
        if not self.is_running or self.simulator is None:
            return
        self.is_paused = not self.is_paused
        if self.is_paused:
            logger.info("Simulation paused.")
            self.simulator.pause()
            self.pause_button.config(text="恢复 (F11)")
        else:
            logger.info("Simulation resumed.")
            self.simulator.resume()
            self.pause_button.config(text="暂停 (F11)")

    # --- Status updates ---
    def _on_countdown(self, seconds_left: int) -> None:
        logger.debug("Countdown: %d seconds left.", seconds_left)
        self.status_var.set(STATUS_MAP["countdown"].format(seconds_left=seconds_left))

    def _on_status(self, status: str) -> None:
        logger.info("Simulation status updated: %s", status)
        self.status_var.set(STATUS_MAP.get(status, f"状态: {status}"))
        if status in {"completed", "stopped", "error"}:
            self.is_running = False
            self.is_paused = False
            self.pause_button.config(text="暂停 (F11)")
            self._update_controls(running=False)

    def _update_controls(self, *, running: bool) -> None:
        self.start_button.config(state="disabled" if running else "normal")
        self.pause_button.config(state="normal" if running else "disabled")
        self.stop_button.config(state="normal" if running else "disabled")
        self.backend_combo.config(state="disabled" if running else "readonly")
        self.refresh_backend_button.config(state="disabled" if running else "normal")
        self._update_viiper_controls()
        self._sync_option_states()

    def _save_current_settings(self) -> None:
        save_ui_settings(
            self.viiper_manager.app_dir,
            self.profile.variant,
            {
                "backend": self.backend_var.get(),
                "unicode_fallback": self.unicode_fallback.get(),
                "input_method": self.input_method.get(),
                "target_os": self.target_os.get(),
                "delay": self.delay_spinbox.get(),
                "countdown": self.countdown_spinbox.get(),
                "auto_start_viiper": bool(self.auto_start_viiper.get()),
            },
        )

    # --- Shutdown ---
    def _on_closing(self) -> None:
        logger.info("Close window requested.")
        if self.is_running:
            if not self._messagebox.askyesno("退出", "模拟任务正在运行，确定要退出吗？"):
                return
            if self.simulator:
                self.simulator.stop()
        self._save_current_settings()
        if self._keyboard is not None:
            try:
                self._keyboard.unhook_all_hotkeys()
            except Exception:
                pass
        self.viiper_manager.stop()
        self.root.destroy()


def run_gui(profile: GuiProfile = STANDARD_PROFILE) -> None:
    """Launch the unified GUI application with the selected profile."""
    logging_enabled = configure_runtime_logging()
    try:
        logger.info("Launching GUI profile: %s", profile.variant)
        app = App(profile=profile, logging_enabled=logging_enabled)
        app.mainloop()
        logger.info("GUI exited cleanly.")
    except Exception as exc:  # pragma: no cover - top-level guard
        logger.critical("Unhandled top-level GUI error: %s", exc, exc_info=True)
        try:
            from tkinter import messagebox

            messagebox.showerror("严重错误", f"应用程序遇到无法恢复的错误:\n{exc}")
        except Exception:
            raise


__all__ = [
    "App",
    "BACKEND_OPTIONS",
    "FILE_TARGET_TIPS",
    "GuiProfile",
    "PRO_PROFILE",
    "SETTINGS_FILENAME",
    "STANDARD_PROFILE",
    "STATUS_MAP",
    "UNICODE_FALLBACK_OPTIONS",
    "backend_id_to_label",
    "configure_runtime_logging",
    "format_backend_status_line",
    "label_to_backend_id",
    "label_to_unicode_fallback",
    "load_ui_settings",
    "run_gui",
    "save_ui_settings",
    "unicode_fallback_to_label",
]
