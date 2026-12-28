"""Backend registry with automatic virtual-HID -> SendInput fallback."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from .base import AbstractKeyboardBackend, BackendError
from .providers.base import ProviderAvailability, VirtualHidProvider
from .providers.usbip_viiper import UsbipViiperProvider
from .providers.winuhid import WinUHidProvider
from .sendinput import InputMethod, SendInputBackend
from .virtual_hid import UnicodeFallback, UnicodeFallbackLike, VirtualHidBackend

logger = logging.getLogger(__name__)

AUTO_BACKEND = "auto"
VIRTUAL_HID_BACKEND = "virtual-hid"
SENDINPUT_BACKEND = "sendinput"


@dataclass(slots=True, frozen=True)
class BackendStatus:
    """Availability report for a registered backend."""

    name: str
    display_name: str
    description: str
    available: bool
    reason: str
    is_virtual_hid: bool = False


@dataclass(slots=True)
class BackendEntry:
    """Registration metadata for a backend."""

    name: str
    display_name: str
    description: str
    check_availability: Callable[[], Tuple[bool, str]]
    factory: Callable[..., AbstractKeyboardBackend]
    is_virtual_hid: bool = False


@dataclass(slots=True, frozen=True)
class ResolvedBackend:
    """Result of resolving a requested backend name (including 'auto')."""

    requested: str
    selected: str
    backend: AbstractKeyboardBackend
    fallback_reason: Optional[str] = None


class BackendRegistry:
    """Registry managing keyboard backends and virtual HID providers."""

    def __init__(self) -> None:
        self._entries: Dict[str, BackendEntry] = {}
        self._provider_priority: List[str] = []

    def register(self, entry: BackendEntry) -> None:
        key = entry.name.strip().lower()
        self._entries[key] = entry
        if entry.is_virtual_hid and key not in self._provider_priority:
            self._provider_priority.append(key)

    def register_virtual_hid_provider(
        self,
        provider_cls: type[VirtualHidProvider],
        *,
        factory: Optional[Callable[..., VirtualHidProvider]] = None,
    ) -> None:
        """Register a VirtualHidProvider class as a selectable backend."""
        build_provider = factory or (lambda **kw: provider_cls(**kw))

        def _check() -> Tuple[bool, str]:
            avail: ProviderAvailability = provider_cls.check_availability()
            return avail.available, avail.reason

        def _create(
            *,
            unicode_fallback: UnicodeFallbackLike = UnicodeFallback.SENDINPUT,
            fallback_backend: Optional[AbstractKeyboardBackend] = None,
            **provider_kwargs: Any,
        ) -> AbstractKeyboardBackend:
            provider = build_provider(**provider_kwargs)
            return VirtualHidBackend(
                provider,
                unicode_fallback=unicode_fallback,
                fallback_backend=fallback_backend,
            )

        self.register(
            BackendEntry(
                name=provider_cls.name,
                display_name=provider_cls.display_name,
                description=provider_cls.description,
                check_availability=_check,
                factory=_create,
                is_virtual_hid=True,
            )
        )

    def names(self, *, include_meta: bool = True) -> List[str]:
        """Return valid backend names for CLI/GUI selection."""
        result: List[str] = []
        if include_meta:
            result.extend([AUTO_BACKEND, VIRTUAL_HID_BACKEND])
        for name in self._provider_priority:
            if name not in result:
                result.append(name)
        for name in self._entries:
            if name not in result:
                result.append(name)
        return result

    def get_provider_statuses(
        self, *, viiper_addr: Optional[str] = None
    ) -> List[BackendStatus]:
        statuses: List[BackendStatus] = []
        for name in self._provider_priority:
            entry = self._entries[name]
            available, reason = self._probe_entry(entry, viiper_addr=viiper_addr)
            statuses.append(
                BackendStatus(
                    name=entry.name,
                    display_name=entry.display_name,
                    description=entry.description,
                    available=available,
                    reason=reason,
                    is_virtual_hid=True,
                )
            )
        return statuses

    def _probe_entry(
        self, entry: BackendEntry, *, viiper_addr: Optional[str] = None
    ) -> Tuple[bool, str]:
        if entry.name == UsbipViiperProvider.name and viiper_addr:
            avail = UsbipViiperProvider.check_availability(addr=viiper_addr)
            return avail.available, avail.reason
        return entry.check_availability()

    def check_virtual_hid_availability(
        self, *, viiper_addr: Optional[str] = None
    ) -> Tuple[bool, Optional[str], str]:
        """Check virtual HID providers in priority order.

        Returns `(available, winning_provider_name, human_readable_reason)`.
        """
        reasons: List[str] = []
        for name in self._provider_priority:
            entry = self._entries[name]
            available, reason = self._probe_entry(entry, viiper_addr=viiper_addr)
            if available:
                return True, name, f"将使用 {name}: {reason}"
            reasons.append(f"{name}: {reason}")
        if not reasons:
            return False, None, "未注册任何虚拟 HID provider。"
        return False, None, "；".join(reasons)

    def list_statuses(self, *, viiper_addr: Optional[str] = None) -> List[BackendStatus]:
        """Return availability status for 'virtual-hid', each provider, and 'sendinput'."""
        vhid_avail, _, vhid_reason = self.check_virtual_hid_availability(viiper_addr=viiper_addr)
        statuses: List[BackendStatus] = [
            BackendStatus(
                name=VIRTUAL_HID_BACKEND,
                display_name="虚拟 HID (自动选择 Provider)",
                description="产生不带 LLKHF_INJECTED 标志的硬件级按键，不挂接物理键盘过滤驱动。",
                available=vhid_avail,
                reason=vhid_reason,
                is_virtual_hid=True,
            )
        ]
        statuses.extend(self.get_provider_statuses(viiper_addr=viiper_addr))
        for entry in self._entries.values():
            if entry.is_virtual_hid:
                continue
            available, reason = entry.check_availability()
            statuses.append(
                BackendStatus(
                    name=entry.name,
                    display_name=entry.display_name,
                    description=entry.description,
                    available=available,
                    reason=reason,
                    is_virtual_hid=False,
                )
            )
        return statuses

    def create(
        self,
        name: str = AUTO_BACKEND,
        *,
        unicode_fallback: UnicodeFallbackLike = UnicodeFallback.SENDINPUT,
        input_method: InputMethod = "auto",
        viiper_addr: Optional[str] = None,
        fallback_backend: Optional[AbstractKeyboardBackend] = None,
    ) -> ResolvedBackend:
        """Resolve and instantiate a backend ('auto', 'virtual-hid', provider, or 'sendinput')."""
        normalized = name.strip().lower()

        if normalized == AUTO_BACKEND:
            vhid_avail, winning_provider, vhid_reason = self.check_virtual_hid_availability(
                viiper_addr=viiper_addr
            )
            if vhid_avail and winning_provider is not None:
                logger.info("auto 模式选中虚拟 HID 后端: %s", winning_provider)
                resolved = self.create(
                    winning_provider,
                    unicode_fallback=unicode_fallback,
                    input_method=input_method,
                    viiper_addr=viiper_addr,
                    fallback_backend=fallback_backend,
                )
                return ResolvedBackend(
                    requested=AUTO_BACKEND,
                    selected=resolved.selected,
                    backend=resolved.backend,
                    fallback_reason=None,
                )

            logger.info("virtual-hid 不可用（%s），自动回退到 sendinput 后端。", vhid_reason)
            sendinput = self._create_sendinput(input_method=input_method)
            return ResolvedBackend(
                requested=AUTO_BACKEND,
                selected=SENDINPUT_BACKEND,
                backend=sendinput,
                fallback_reason=vhid_reason,
            )

        if normalized == VIRTUAL_HID_BACKEND:
            vhid_avail, winning_provider, vhid_reason = self.check_virtual_hid_availability(
                viiper_addr=viiper_addr
            )
            if not vhid_avail or winning_provider is None:
                raise BackendError(f"虚拟 HID 后端当前不可用: {vhid_reason}")
            resolved = self.create(
                winning_provider,
                unicode_fallback=unicode_fallback,
                input_method=input_method,
                viiper_addr=viiper_addr,
                fallback_backend=fallback_backend,
            )
            return ResolvedBackend(
                requested=VIRTUAL_HID_BACKEND,
                selected=resolved.selected,
                backend=resolved.backend,
                fallback_reason=None,
            )

        if normalized == SENDINPUT_BACKEND:
            return ResolvedBackend(
                requested=SENDINPUT_BACKEND,
                selected=SENDINPUT_BACKEND,
                backend=self._create_sendinput(input_method=input_method),
            )

        entry = self._entries.get(normalized)
        if entry is None:
            valid = ", ".join(self.names())
            raise BackendError(f"未知的后端: {name!r}（可选: {valid}）")

        if entry.is_virtual_hid:
            extra_kwargs: Dict[str, Any] = {}
            if normalized == UsbipViiperProvider.name and viiper_addr:
                extra_kwargs["addr"] = viiper_addr
            backend = entry.factory(
                unicode_fallback=unicode_fallback,
                fallback_backend=fallback_backend,
                **extra_kwargs,
            )
            return ResolvedBackend(requested=normalized, selected=normalized, backend=backend)

        return ResolvedBackend(
            requested=normalized,
            selected=normalized,
            backend=entry.factory(input_method=input_method),
        )

    def _create_sendinput(self, *, input_method: InputMethod = "auto") -> AbstractKeyboardBackend:
        entry = self._entries.get(SENDINPUT_BACKEND)
        if entry is None:
            raise BackendError("未注册 sendinput 后端")
        return entry.factory(input_method=input_method)


def build_default_registry() -> BackendRegistry:
    """Construct a registry populated with all built-in backends and providers."""
    reg = BackendRegistry()
    reg.register_virtual_hid_provider(UsbipViiperProvider)
    reg.register_virtual_hid_provider(WinUHidProvider)
    reg.register(
        BackendEntry(
            name=SENDINPUT_BACKEND,
            display_name="SendInput (标准/零驱动)",
            description=(
                "使用 Windows 原生 SendInput API，无需安装任何驱动。"
                "ASCII 使用硬件扫描码，非 ASCII 自动 Unicode，事件带有 LLKHF_INJECTED 标志。"
            ),
            check_availability=SendInputBackend.check_availability,
            factory=lambda input_method="auto", **_: SendInputBackend(input_method=input_method),
            is_virtual_hid=False,
        )
    )
    return reg


default_registry = build_default_registry()


def list_backend_names(*, include_meta: bool = True) -> List[str]:
    return default_registry.names(include_meta=include_meta)


def list_backend_statuses(*, viiper_addr: Optional[str] = None) -> List[BackendStatus]:
    return default_registry.list_statuses(viiper_addr=viiper_addr)


def create_backend(
    name: str = AUTO_BACKEND,
    *,
    unicode_fallback: UnicodeFallbackLike = UnicodeFallback.SENDINPUT,
    input_method: InputMethod = "auto",
    viiper_addr: Optional[str] = None,
    fallback_backend: Optional[AbstractKeyboardBackend] = None,
) -> ResolvedBackend:
    return default_registry.create(
        name,
        unicode_fallback=unicode_fallback,
        input_method=input_method,
        viiper_addr=viiper_addr,
        fallback_backend=fallback_backend,
    )


__all__ = [
    "AUTO_BACKEND",
    "SENDINPUT_BACKEND",
    "VIRTUAL_HID_BACKEND",
    "BackendEntry",
    "BackendRegistry",
    "BackendStatus",
    "ResolvedBackend",
    "build_default_registry",
    "create_backend",
    "default_registry",
    "list_backend_names",
    "list_backend_statuses",
]
