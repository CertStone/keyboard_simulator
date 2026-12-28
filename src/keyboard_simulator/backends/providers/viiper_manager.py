"""Managed VIIPER binary discovery, verified download, and subprocess lifecycle.

Default download/search location is inside the application directory
(`<exe_dir>/bin/viiper.exe` when frozen via PyInstaller, or `<project_root>/bin/viiper.exe`
when running from source), keeping the distribution completely portable.
"""

from __future__ import annotations

import atexit
from collections import deque
import hashlib
import logging
import os
import platform
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Deque, Dict, Optional, Tuple

from ..base import BackendError
from .usbip_viiper import (
    DEFAULT_VIIPER_HOST,
    DEFAULT_VIIPER_PORT,
    UsbipViiperProvider,
    _detect_usbip_cli,
    resolve_viiper_address,
)

logger = logging.getLogger(__name__)

VIIPER_VERSION = "v0.10.3"
DEFAULT_VIIPER_USB_PORT = 3241
USBIP_WIN2_RELEASES_URL = "https://github.com/vadimgrn/usbip-win2/releases/latest"
VIIPER_LICENSE_URL = f"https://raw.githubusercontent.com/Alia5/VIIPER/{VIIPER_VERSION}/LICENSE.txt"
VIIPER_SOURCE_URL = f"https://github.com/Alia5/VIIPER/archive/refs/tags/{VIIPER_VERSION}.tar.gz"


@dataclass(slots=True, frozen=True)
class ViiperAsset:
    """Release asset metadata with pinned SHA-256 checksum."""

    filename: str
    url: str
    sha256: str


# Pinned official release assets from https://github.com/Alia5/VIIPER/releases/tag/v0.10.3
VIIPER_ASSETS: Dict[Tuple[str, str], ViiperAsset] = {
    ("win32", "amd64"): ViiperAsset(
        filename="viiper-windows-amd64.exe",
        url=f"https://github.com/Alia5/VIIPER/releases/download/{VIIPER_VERSION}/viiper-windows-amd64.exe",
        sha256="f5ef497871cfd6ceee7819964a6759a73eb7c7de2b4ce6ac471974d5b2b96f81",
    ),
    ("win32", "arm64"): ViiperAsset(
        filename="viiper-windows-arm64.exe",
        url=f"https://github.com/Alia5/VIIPER/releases/download/{VIIPER_VERSION}/viiper-windows-arm64.exe",
        sha256="ef332462091a14e4a567692c1935b904f7d54c156c30b28114b656a41238df1e",
    ),
    ("linux", "amd64"): ViiperAsset(
        filename="viiper-linux-amd64",
        url=f"https://github.com/Alia5/VIIPER/releases/download/{VIIPER_VERSION}/viiper-linux-amd64",
        sha256="b4852a8fb11a6ad04584294c7dd549352c129fa2d199e49befdb25872e01c64a",
    ),
    ("linux", "arm64"): ViiperAsset(
        filename="viiper-linux-arm64",
        url=f"https://github.com/Alia5/VIIPER/releases/download/{VIIPER_VERSION}/viiper-linux-arm64",
        sha256="5ad8490f7a4a433128b8c07d7ef5400083a177d2533f4ada58ed83c3c3297244",
    ),
}

ProgressCallback = Callable[[int, Optional[int]], None]


def _normalize_arch(machine: Optional[str] = None) -> str:
    raw = (machine or platform.machine()).strip().lower()
    if raw in ("amd64", "x86_64", "x64"):
        return "amd64"
    if raw in ("arm64", "aarch64"):
        return "arm64"
    return raw


def get_viiper_asset(
    *, sys_platform: Optional[str] = None, machine: Optional[str] = None
) -> ViiperAsset:
    """Return the pinned VIIPER release asset for the current OS and architecture."""
    plat = sys_platform or sys.platform
    if plat.startswith("linux"):
        plat = "linux"
    arch = _normalize_arch(machine)
    asset = VIIPER_ASSETS.get((plat, arch))
    if asset is None:
        raise BackendError(f"暂不支持为当前平台自动下载 VIIPER: platform={plat}, arch={arch}")
    return asset


def get_app_dir() -> Path:
    """Return the executable directory when frozen, or project root / cwd in source mode."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent

    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "pyproject.toml").exists():
            return parent
    return Path.cwd().resolve()


def viiper_executable_name(*, sys_platform: Optional[str] = None) -> str:
    plat = sys_platform or sys.platform
    return "viiper.exe" if plat == "win32" else "viiper"


def default_viiper_path(app_dir: Optional[Path] = None) -> Path:
    """Return `<app_dir>/bin/viiper.exe` (or `viiper` on Linux)."""
    base = (app_dir or get_app_dir()).resolve()
    return base / "bin" / viiper_executable_name()


def find_viiper_binary(app_dir: Optional[Path] = None) -> Optional[Path]:
    """Locate an existing VIIPER binary in priority order.

    1. `VIIPER_BIN` environment variable
    2. `<app_dir>/bin/viiper(.exe)`
    3. `<app_dir>/viiper(.exe)`
    4. System `PATH`
    """
    env_bin = os.environ.get("VIIPER_BIN")
    if env_bin:
        candidate = Path(env_bin).expanduser()
        if candidate.is_file():
            return candidate.resolve()

    base = (app_dir or get_app_dir()).resolve()
    exe_name = viiper_executable_name()
    for candidate in (base / "bin" / exe_name, base / exe_name):
        if candidate.is_file():
            return candidate.resolve()

    for name in (exe_name, "viiper"):
        found = shutil.which(name)
        if found:
            return Path(found).resolve()
    return None


def _write_license_notice(app_dir: Path, *, timeout: float = 15.0) -> None:
    """Best-effort companion GPL-3.0 license & source notice alongside downloaded VIIPER."""
    lic_dir = app_dir / "THIRD_PARTY_LICENSES"
    try:
        lic_dir.mkdir(parents=True, exist_ok=True)
        notice_file = lic_dir / "VIIPER-SOURCE.txt"
        notice_file.write_text(
            (
                f"VIIPER {VIIPER_VERSION}\n"
                "Copyright (C) 2025-2026 Peter Repukat (Alia5)\n"
                "License: GNU General Public License v3.0 (GPL-3.0)\n"
                f"Upstream Repository: https://github.com/Alia5/VIIPER\n"
                f"Corresponding Source ({VIIPER_VERSION}): {VIIPER_SOURCE_URL}\n"
            ),
            encoding="utf-8",
        )
        lic_file = lic_dir / "VIIPER-LICENSE.txt"
        if not lic_file.exists():
            req = urllib.request.Request(VIIPER_LICENSE_URL, headers={"User-Agent": "ksim/3.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                lic_file.write_bytes(resp.read())
    except Exception as exc:
        logger.debug("Skipping VIIPER license download: %s", exc)


def download_viiper(
    *,
    app_dir: Optional[Path] = None,
    target_path: Optional[Path] = None,
    progress_callback: Optional[ProgressCallback] = None,
    timeout: float = 60.0,
    asset: Optional[ViiperAsset] = None,
    fetch_license: bool = True,
) -> Path:
    """Download the pinned VIIPER release binary into `<app_dir>/bin/` with SHA-256 verification."""
    resolved_app_dir = (app_dir or get_app_dir()).resolve()
    dest = (target_path or default_viiper_path(resolved_app_dir)).resolve()
    resolved_asset = asset or get_viiper_asset()

    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise BackendError(
            f"无法在程序目录创建下载目录 {dest.parent}（可能是受保护目录导致无写入权限，"
            f"请将程序移至桌面或非系统盘目录，或以管理员身份运行）: {exc}"
        ) from exc

    tmp_path = dest.with_name(dest.name + ".part")
    hasher = hashlib.sha256()
    downloaded = 0

    try:
        req = urllib.request.Request(
            resolved_asset.url,
            headers={"User-Agent": "keyboard-simulator/3.0.0"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            content_length = resp.headers.get("Content-Length")
            total = int(content_length) if content_length and content_length.isdigit() else None
            with tmp_path.open("wb") as fh:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    fh.write(chunk)
                    hasher.update(chunk)
                    downloaded += len(chunk)
                    if progress_callback is not None:
                        progress_callback(downloaded, total)
    except Exception as exc:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise BackendError(f"下载 VIIPER ({resolved_asset.url}) 失败: {exc}") from exc

    actual_sha256 = hasher.hexdigest().lower()
    expected_sha256 = resolved_asset.sha256.lower()
    if actual_sha256 != expected_sha256:
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise BackendError(
            f"VIIPER SHA-256 校验失败: 期望 {expected_sha256}，实际 {actual_sha256}"
        )

    try:
        os.replace(tmp_path, dest)
        if sys.platform != "win32":
            dest.chmod(0o755)
    except OSError as exc:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise BackendError(f"保存 VIIPER 到 {dest} 失败: {exc}") from exc

    if fetch_license:
        _write_license_notice(resolved_app_dir)

    logger.info("Downloaded and verified VIIPER %s -> %s", VIIPER_VERSION, dest)
    return dest


def _build_child_env() -> Dict[str, str]:
    env = os.environ.copy()
    if sys.platform == "win32":
        usbip_dirs = [
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "USBip",
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "USBip",
        ]
        existing_path = env.get("PATH", "")
        parts = existing_path.split(os.pathsep) if existing_path else []
        for candidate in usbip_dirs:
            if candidate.is_dir() and str(candidate) not in parts:
                parts.insert(0, str(candidate))
        env["PATH"] = os.pathsep.join(parts)
    return env


class ViiperServerManager:
    """Starts and stops a local `viiper server` child process bound to loopback."""

    def __init__(
        self,
        *,
        app_dir: Optional[Path] = None,
        host: str = DEFAULT_VIIPER_HOST,
        api_port: int = DEFAULT_VIIPER_PORT,
        usb_port: int = DEFAULT_VIIPER_USB_PORT,
        addr: Optional[str] = None,
    ) -> None:
        self.app_dir = (app_dir or get_app_dir()).resolve()
        self.host, self.api_port = resolve_viiper_address(host=host, port=api_port, addr=addr)
        self.usb_port = usb_port
        self._process: Optional[subprocess.Popen] = None
        self._stderr_lines: Deque[str] = deque(maxlen=20)
        self._atexit_registered = False

    @property
    def api_addr(self) -> str:
        return f"{self.host}:{self.api_port}"

    @property
    def is_managed_running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def is_server_reachable(self, *, timeout: float = 0.3) -> bool:
        reachable, _ = UsbipViiperProvider.ping_server(
            self.host, self.api_port, timeout=timeout
        )
        return reachable

    def _start_stderr_drain(self, proc: subprocess.Popen) -> None:
        stream = getattr(proc, "stderr", None)
        if stream is None:
            return

        def _drain() -> None:
            try:
                for raw in iter(stream.readline, b""):
                    if not raw:
                        break
                    text = (
                        raw.decode("utf-8", errors="replace").strip()
                        if isinstance(raw, (bytes, bytearray))
                        else str(raw).strip()
                    )
                    if text:
                        self._stderr_lines.append(text)
            except Exception:
                pass
            finally:
                try:
                    stream.close()
                except Exception:
                    pass

        threading.Thread(target=_drain, daemon=True, name="viiper-stderr-drain").start()

    def recent_stderr(self) -> str:
        return "\n".join(self._stderr_lines).strip()

    def has_usbip_driver_cli(self) -> bool:
        return _detect_usbip_cli()

    def build_command(self, binary: Path) -> list[str]:
        return [
            str(binary),
            "server",
            f"--usb.addr={self.host}:{self.usb_port}",
            f"--api.addr={self.host}:{self.api_port}",
            "--no-tray",
        ]

    def start(self, *, binary: Optional[Path] = None, wait_timeout: float = 6.0) -> str:
        """Start VIIPER server on loopback if not already running; wait until ping succeeds."""
        if self.is_server_reachable():
            return f"VIIPER 服务已在运行 ({self.api_addr})"

        exe = binary or find_viiper_binary(self.app_dir)
        if exe is None:
            raise BackendError(
                f"未找到 {viiper_executable_name()}"
                f"（已检查程序目录 {self.app_dir / 'bin'} 与 PATH）。"
            )

        cmd = self.build_command(exe)
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        logger.info("Starting managed VIIPER server: %s", " ".join(cmd))
        self._stderr_lines.clear()
        try:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                env=_build_child_env(),
                creationflags=creationflags,
            )
        except OSError as exc:
            raise BackendError(f"启动 VIIPER 失败 ({exe}): {exc}") from exc

        self._process = proc
        self._start_stderr_drain(proc)
        if not self._atexit_registered:
            atexit.register(self.stop)
            self._atexit_registered = True

        deadline = time.monotonic() + max(wait_timeout, 0.2)
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                code = proc.returncode
                self._process = None
                time.sleep(0.05)
                stderr_tail = self.recent_stderr()
                detail = f"\nVIIPER 输出:\n{stderr_tail}" if stderr_tail else ""
                raise BackendError(
                    f"VIIPER 进程启动后意外退出（退出码 {code}），"
                    f"请检查端口 {self.api_port}/{self.usb_port} 是否被占用或被安全软件拦截。"
                    f"{detail}"
                )
            if self.is_server_reachable(timeout=0.25):
                logger.info("Managed VIIPER server is ready on %s", self.api_addr)
                return f"VIIPER 服务已启动 ({self.api_addr})"
            time.sleep(0.15)

        stderr_tail = self.recent_stderr()
        self.stop()
        detail = f"\nVIIPER 输出:\n{stderr_tail}" if stderr_tail else ""
        raise BackendError(f"等待 VIIPER 服务就绪超时 ({self.api_addr}){detail}")

    def stop(self) -> bool:
        """Stop the VIIPER child process if it was started by this manager."""
        proc = self._process
        self._process = None
        if proc is None:
            return False
        if proc.poll() is not None:
            return False

        logger.info("Stopping managed VIIPER server (pid=%s).", proc.pid)
        try:
            proc.terminate()
            proc.wait(timeout=3.0)
        except subprocess.TimeoutExpired:
            logger.warning("VIIPER did not exit gracefully; killing pid=%s.", proc.pid)
            try:
                proc.kill()
                proc.wait(timeout=2.0)
            except Exception:
                pass
        except Exception as exc:
            logger.debug("Error stopping VIIPER process: %s", exc)
        return True


__all__ = [
    "DEFAULT_VIIPER_USB_PORT",
    "USBIP_WIN2_RELEASES_URL",
    "VIIPER_ASSETS",
    "VIIPER_LICENSE_URL",
    "VIIPER_SOURCE_URL",
    "VIIPER_VERSION",
    "ViiperAsset",
    "ViiperServerManager",
    "default_viiper_path",
    "download_viiper",
    "find_viiper_binary",
    "get_app_dir",
    "get_viiper_asset",
    "viiper_executable_name",
]
