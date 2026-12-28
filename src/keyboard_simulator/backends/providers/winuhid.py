"""WinUHid (UMDF + Vhf.sys) virtual HID provider adapter scaffold.

WinUHid (https://github.com/cgutman/WinUHid, MIT) exposes a C ABI via
`WinUHid.dll` over Windows UMDF + inbox `Vhf.sys` without filtering physical
input stacks. However, official prebuilt drivers are test-signed (requiring
Windows Test Mode or self-signing/EV attestation) and creating devices requires
administrator privileges. Therefore `usbip-viiper` is the default provider,
while this module reserves the provider contract and environment probing.
"""

from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path
from typing import Optional

from ..base import BackendError
from .base import ProviderAvailability, VirtualHidProvider


def _find_winuhid_dll(dll_path: Optional[str] = None) -> Optional[Path]:
    explicit = dll_path or os.environ.get("WINUHID_DLL")
    if explicit:
        candidate = Path(explicit)
        return candidate if candidate.exists() else None
    for candidate in (Path("WinUHid.dll"), Path.cwd() / "WinUHid.dll"):
        if candidate.exists():
            return candidate
    return None


def _is_windows_admin() -> bool:
    if sys.platform != "win32":
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())  # type: ignore[attr-defined]
    except Exception:
        return False


class WinUHidProvider(VirtualHidProvider):
    """Secondary/experimental provider adapter for cgutman/WinUHid."""

    name = "winuhid"
    display_name = "虚拟 HID (WinUHid - 实验性)"
    description = (
        "基于 UMDF + Vhf.sys (MIT)，不触碰物理输入栈；但官方构建为测试签名且创建设备需管理员权限，"
        "当前保留为可选扩展接口，默认推荐使用 usbip-viiper。"
    )

    def __init__(self, *, dll_path: Optional[str] = None) -> None:
        self.dll_path = dll_path

    @classmethod
    def check_availability(cls, *, dll_path: Optional[str] = None) -> ProviderAvailability:
        if sys.platform != "win32":
            return ProviderAvailability(
                name=cls.name,
                available=False,
                reason="WinUHid 仅支持 Windows 10/11。",
            )
        found = _find_winuhid_dll(dll_path)
        if found is None:
            return ProviderAvailability(
                name=cls.name,
                available=False,
                reason=(
                    "未检测到 WinUHid.dll（且 WinUHid 驱动需要测试签名或自行签名）。"
                    "推荐使用默认 usbip-viiper 方案。"
                ),
            )
        if not _is_windows_admin():
            return ProviderAvailability(
                name=cls.name,
                available=False,
                reason="WinUHid 创建虚拟 HID 设备需要管理员权限。",
            )
        return ProviderAvailability(
            name=cls.name,
            available=False,
            reason=(
                f"已发现 {found}，但 WinUHid provider 当前仅作为预留接口，"
                "请使用默认 usbip-viiper 或在后续版本中启用。"
            ),
        )

    def create(self) -> None:
        status = self.check_availability(dll_path=self.dll_path)
        raise BackendError(f"WinUHid provider 不可用: {status.reason}")

    def press(self, usage: int) -> None:  # pragma: no cover - scaffold
        raise BackendError("WinUHid provider 尚未激活")

    def release(self, usage: int) -> None:  # pragma: no cover - scaffold
        raise BackendError("WinUHid provider 尚未激活")

    def release_all(self) -> None:  # pragma: no cover - scaffold
        return

    def destroy(self) -> None:  # pragma: no cover - scaffold
        return


__all__ = ["WinUHidProvider"]
