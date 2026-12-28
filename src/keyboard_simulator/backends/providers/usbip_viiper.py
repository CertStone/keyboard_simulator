"""usbip-win2 + VIIPER virtual HID keyboard provider.

Communicates with a standalone VIIPER server over its lightweight TCP API
(default 127.0.0.1:3242). Because communication happens strictly over TCP
sockets (using Python's standard library), this provider introduces zero
third-party Python dependencies and remains cleanly MIT-licensed.

Protocol reference (Alia5/VIIPER):
- Management commands: `<path>[ <payload>]\\x00` -> single JSON line, server closes socket.
  - `ping\\x00` -> `{"server": "VIIPER", "version": "..."}`
  - `bus/list\\x00` -> `{"buses": [1, ...]}`
  - `bus/create\\x00` -> `{"busId": 1}`
  - `bus/{id}/add {"type":"keyboard"}\\x00` -> `{"busId": 1, "devId": "1", ...}`
  - `bus/{id}/remove {devId}\\x00` -> `{"busId": 1, "devId": "1"}`
  - `bus/remove {busId}\\x00` -> `{"busId": 1}`
- Device stream:
  - Handshake: `bus/{busId}/{devId}\\x00`
  - Client -> Device binary packet: `[modifiers: u8][count: u8][keys: u8 * count]`
  - Device -> Client LED feedback: `[leds: u8]` (drained non-blockingly)
"""

from __future__ import annotations

import json
import logging
import os
import select
import shutil
import socket
import sys
import time
from pathlib import Path
from typing import Any, Optional, Set, Tuple

from ..base import BackendError
from ..hid_keymap import is_modifier_usage, modifier_usage_to_bit
from .base import ProviderAvailability, VirtualHidProvider

logger = logging.getLogger(__name__)

DEFAULT_VIIPER_HOST = "127.0.0.1"
DEFAULT_VIIPER_PORT = 3242
DEFAULT_TIMEOUT = 3.0
DEFAULT_READY_DELAY = 0.25


def resolve_viiper_address(
    host: Optional[str] = None,
    port: Optional[int] = None,
    addr: Optional[str] = None,
) -> Tuple[str, int]:
    """Resolve VIIPER API (host, port) from arguments or environment variables."""
    raw_addr = addr or os.environ.get("VIIPER_ADDR")
    if raw_addr:
        if ":" in raw_addr:
            h, p = raw_addr.rsplit(":", 1)
            try:
                return h.strip() or DEFAULT_VIIPER_HOST, int(p.strip())
            except ValueError as exc:
                raise BackendError(f"无效的 VIIPER 地址: {raw_addr}") from exc
        return raw_addr.strip(), port or DEFAULT_VIIPER_PORT

    resolved_host = host or os.environ.get("VIIPER_HOST") or DEFAULT_VIIPER_HOST
    env_port = os.environ.get("VIIPER_PORT")
    if port is not None:
        resolved_port = port
    elif env_port:
        try:
            resolved_port = int(env_port)
        except ValueError as exc:
            raise BackendError(f"无效的 VIIPER_PORT 环境变量: {env_port}") from exc
    else:
        resolved_port = DEFAULT_VIIPER_PORT
    return resolved_host, resolved_port


def _is_loopback_host(host: str) -> bool:
    """Return True if host refers to the local machine."""
    normalized = host.strip().lower().strip("[]")
    return normalized in {"127.0.0.1", "localhost", "::1"} or normalized.startswith("127.")


def _detect_usbip_cli() -> bool:
    """Best-effort detection of usbip-win2 / usbip CLI presence for diagnostics."""
    if shutil.which("usbip") or shutil.which("usbip.exe"):
        return True
    if sys.platform == "win32":
        candidates = [
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "USBip" / "usbip.exe",
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
            / "USBip"
            / "usbip.exe",
        ]
        return any(path.exists() for path in candidates)
    return False


class UsbipViiperProvider(VirtualHidProvider):
    """Virtual HID keyboard provider backed by usbip-win2 + VIIPER TCP API."""

    name = "usbip-viiper"
    display_name = "虚拟 HID (usbip-win2 + VIIPER)"
    description = (
        "通过 WHLK 签名的 usbip-win2 驱动与用户态 VIIPER 服务创建真实 USB HID 键盘，"
        "不挂接物理键盘过滤驱动，无需测试模式或运行时管理员权限。"
    )

    def __init__(
        self,
        *,
        host: Optional[str] = None,
        port: Optional[int] = None,
        addr: Optional[str] = None,
        timeout: float = DEFAULT_TIMEOUT,
        ready_delay: float = DEFAULT_READY_DELAY,
    ) -> None:
        self.host, self.port = resolve_viiper_address(host=host, port=port, addr=addr)
        self.timeout = timeout
        self.ready_delay = ready_delay

        self._bus_id: Optional[int] = None
        self._dev_id: Optional[str] = None
        self._owned_bus: bool = False
        self._stream_sock: Optional[socket.socket] = None
        self._modifiers: int = 0
        self._pressed_keys: Set[int] = set()

    @classmethod
    def ping_server(
        cls,
        host: str = DEFAULT_VIIPER_HOST,
        port: int = DEFAULT_VIIPER_PORT,
        *,
        timeout: float = 0.5,
    ) -> Tuple[bool, str]:
        """Ping a VIIPER server without checking local driver installation.

        Returns `(reachable, version_or_error)`.
        """
        try:
            resp = cls._api_request_static(host, port, "ping", timeout=timeout)
        except (OSError, BackendError) as exc:
            return False, str(exc)
        version = resp.get("version", "unknown") if isinstance(resp, dict) else "unknown"
        return True, str(version)

    @classmethod
    def check_availability(
        cls,
        *,
        host: Optional[str] = None,
        port: Optional[int] = None,
        addr: Optional[str] = None,
        timeout: float = 0.5,
    ) -> ProviderAvailability:
        try:
            resolved_host, resolved_port = resolve_viiper_address(
                host=host, port=port, addr=addr
            )
        except BackendError as exc:
            return ProviderAvailability(name=cls.name, available=False, reason=str(exc))

        local_missing_driver = (
            sys.platform == "win32"
            and _is_loopback_host(resolved_host)
            and not _detect_usbip_cli()
        )

        try:
            resp = cls._api_request_static(resolved_host, resolved_port, "ping", timeout=timeout)
        except OSError:
            from .viiper_manager import find_viiper_binary

            hints = []
            if local_missing_driver:
                hints.append("未检测到 usbip-win2 驱动 (usbip.exe)")
            local_viiper = find_viiper_binary()
            if local_viiper is None:
                hints.append("未检测到 viiper（可在 GUI 中一键下载并启动）")
            else:
                hints.append(f"已检测到本地 {local_viiper.name} 但尚未启动")
            hint_suffix = f"（{'；'.join(hints)}）" if hints else ""
            return ProviderAvailability(
                name=cls.name,
                available=False,
                reason=(
                    f"无法连接 VIIPER 服务 {resolved_host}:{resolved_port}{hint_suffix}。"
                    "请先安装 usbip-win2 驱动并启动 VIIPER 服务。"
                ),
            )
        except BackendError as exc:
            return ProviderAvailability(name=cls.name, available=False, reason=str(exc))

        version = resp.get("version", "unknown") if isinstance(resp, dict) else "unknown"
        if local_missing_driver:
            return ProviderAvailability(
                name=cls.name,
                available=False,
                reason=(
                    f"VIIPER 服务已运行 ({resolved_host}:{resolved_port}, v{version})，"
                    "但本机未检测到 usbip-win2 驱动（usbip.exe）。"
                    "请先安装 usbip-win2 驱动并重启电脑。"
                ),
            )

        return ProviderAvailability(
            name=cls.name,
            available=True,
            reason=f"VIIPER 服务已就绪 ({resolved_host}:{resolved_port}, v{version})",
        )

    @staticmethod
    def _api_request_static(
        host: str,
        port: int,
        path: str,
        payload: Optional[str] = None,
        *,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> Any:
        raw_req = f"{path} {payload}\x00" if payload else f"{path}\x00"
        with socket.create_connection((host, port), timeout=timeout) as conn:
            conn.settimeout(timeout)
            try:
                conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except OSError:
                pass
            conn.sendall(raw_req.encode("utf-8"))
            chunks = []
            while True:
                chunk = conn.recv(4096)
                if not chunk:
                    break
                chunks.append(chunk)
        raw_resp = b"".join(chunks).decode("utf-8", errors="replace").strip()
        if not raw_resp:
            return {}
        try:
            data = json.loads(raw_resp)
        except json.JSONDecodeError as exc:
            raise BackendError(f"VIIPER API 返回了非 JSON 响应: {raw_resp!r}") from exc

        if isinstance(data, dict) and "status" in data and data.get("status", 0) >= 400:
            title = data.get("title", "API Error")
            detail = data.get("detail", "")
            raise BackendError(f"VIIPER API 错误 ({data['status']} {title}): {detail}")
        return data

    def _api_request(self, path: str, payload: Optional[str] = None) -> Any:
        try:
            return self._api_request_static(
                self.host, self.port, path, payload, timeout=self.timeout
            )
        except BackendError:
            raise
        except OSError as exc:
            raise BackendError(
                f"与 VIIPER 服务 ({self.host}:{self.port}) 通信失败: {exc}"
            ) from exc

    def _drain_feedback(self) -> None:
        """Drain any pending 1-byte LED feedback packets so the receive buffer stays clear."""
        sock = self._stream_sock
        if sock is None:
            return
        try:
            while True:
                readable, _, _ = select.select([sock], [], [], 0.0)
                if not readable:
                    break
                data = sock.recv(64)
                if not data:
                    break
        except (OSError, ValueError):
            pass

    def _send_state(self) -> None:
        if self._stream_sock is None:
            raise BackendError("VIIPER 虚拟键盘设备尚未创建或已关闭")
        self._drain_feedback()
        keys = sorted(self._pressed_keys)
        if len(keys) > 255:
            keys = keys[:255]
        packet = bytes([self._modifiers & 0xFF, len(keys), *keys])
        try:
            self._stream_sock.sendall(packet)
        except OSError as exc:
            raise BackendError(f"向 VIIPER 虚拟键盘发送按键状态失败: {exc}") from exc

    def create(self) -> None:
        if self._stream_sock is not None:
            return

        self._modifiers = 0
        self._pressed_keys.clear()
        self._owned_bus = False
        self._bus_id = None
        self._dev_id = None

        try:
            bus_list = self._api_request("bus/list")
            buses = bus_list.get("buses") if isinstance(bus_list, dict) else None
            if buses:
                self._bus_id = int(buses[0])
                self._owned_bus = False
                logger.debug("Reusing existing VIIPER bus: %d", self._bus_id)
            else:
                created = self._api_request("bus/create")
                if not isinstance(created, dict) or "busId" not in created:
                    raise BackendError(f"创建 VIIPER 虚拟总线失败: {created!r}")
                self._bus_id = int(created["busId"])
                self._owned_bus = True
                logger.info("Created VIIPER virtual USB bus: %d", self._bus_id)

            dev_payload = json.dumps({"type": "keyboard"})
            dev_resp = self._api_request(f"bus/{self._bus_id}/add", dev_payload)
            if not isinstance(dev_resp, dict) or "devId" not in dev_resp:
                raise BackendError(f"添加 VIIPER 虚拟键盘失败: {dev_resp!r}")
            self._dev_id = str(dev_resp["devId"])
            logger.info("Added VIIPER virtual keyboard: bus=%d, dev=%s", self._bus_id, self._dev_id)

            sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
            sock.settimeout(self.timeout)
            try:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except OSError:
                pass
            handshake = f"bus/{self._bus_id}/{self._dev_id}\x00".encode("utf-8")
            sock.sendall(handshake)
            self._stream_sock = sock

            if self.ready_delay > 0:
                time.sleep(self.ready_delay)

            # Send neutral initial report to verify stream connectivity
            self._send_state()
        except BackendError as exc:
            self.destroy()
            if (
                sys.platform == "win32"
                and _is_loopback_host(self.host)
                and not _detect_usbip_cli()
            ):
                raise BackendError(
                    f"{exc}（提示：本机未检测到 usbip-win2 驱动，请先安装 usbip-win2 并重启电脑）"
                ) from exc
            raise
        except Exception:
            self.destroy()
            raise

    def press(self, usage: int) -> None:
        if not (0x01 <= usage <= 0xFF):
            raise BackendError(f"无效的 HID Usage ID: 0x{usage:02X}")
        if is_modifier_usage(usage):
            self._modifiers |= modifier_usage_to_bit(usage)
        else:
            self._pressed_keys.add(usage)
        self._send_state()

    def release(self, usage: int) -> None:
        if not (0x01 <= usage <= 0xFF):
            raise BackendError(f"无效的 HID Usage ID: 0x{usage:02X}")
        if is_modifier_usage(usage):
            self._modifiers &= ~modifier_usage_to_bit(usage)
        else:
            self._pressed_keys.discard(usage)
        self._send_state()

    def release_all(self) -> None:
        self._modifiers = 0
        self._pressed_keys.clear()
        if self._stream_sock is not None:
            self._send_state()

    def destroy(self) -> None:
        if self._stream_sock is not None:
            try:
                self.release_all()
            except Exception as exc:
                logger.warning("Failed to release keys before closing VIIPER stream: %s", exc)
            try:
                self._stream_sock.close()
            except OSError:
                pass
            self._stream_sock = None

        if self._bus_id is not None and self._dev_id is not None:
            try:
                self._api_request(f"bus/{self._bus_id}/remove", self._dev_id)
                logger.info(
                    "Removed VIIPER virtual keyboard: bus=%d, dev=%s",
                    self._bus_id,
                    self._dev_id,
                )
            except Exception as exc:
                logger.warning("Failed to remove VIIPER keyboard device: %s", exc)
            self._dev_id = None

        if self._bus_id is not None and self._owned_bus:
            try:
                self._api_request("bus/remove", str(self._bus_id))
                logger.info("Removed VIIPER virtual bus: %d", self._bus_id)
            except Exception as exc:
                logger.warning("Failed to remove VIIPER virtual bus: %s", exc)
            self._owned_bus = False

        self._bus_id = None
        self._modifiers = 0
        self._pressed_keys.clear()


__all__ = [
    "DEFAULT_VIIPER_HOST",
    "DEFAULT_VIIPER_PORT",
    "UsbipViiperProvider",
    "resolve_viiper_address",
]
