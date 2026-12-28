"""Keyboard backends and registry."""

from .base import AbstractKeyboardBackend, BackendError
from .registry import (
    AUTO_BACKEND,
    SENDINPUT_BACKEND,
    VIRTUAL_HID_BACKEND,
    BackendEntry,
    BackendRegistry,
    BackendStatus,
    ResolvedBackend,
    build_default_registry,
    create_backend,
    default_registry,
    list_backend_names,
    list_backend_statuses,
)
from .sendinput import SendInputBackend
from .virtual_hid import UnicodeFallback, VirtualHidBackend

__all__ = [
    "AUTO_BACKEND",
    "SENDINPUT_BACKEND",
    "VIRTUAL_HID_BACKEND",
    "AbstractKeyboardBackend",
    "BackendEntry",
    "BackendError",
    "BackendRegistry",
    "BackendStatus",
    "ResolvedBackend",
    "SendInputBackend",
    "UnicodeFallback",
    "VirtualHidBackend",
    "build_default_registry",
    "create_backend",
    "default_registry",
    "list_backend_names",
    "list_backend_statuses",
]
