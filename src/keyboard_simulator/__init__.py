"""Keyboard Simulator package."""

from importlib.metadata import PackageNotFoundError, version

from .backends import (
    AUTO_BACKEND,
    SENDINPUT_BACKEND,
    VIRTUAL_HID_BACKEND,
    AbstractKeyboardBackend,
    BackendError,
    BackendRegistry,
    BackendStatus,
    ResolvedBackend,
    SendInputBackend,
    UnicodeFallback,
    VirtualHidBackend,
    create_backend,
    default_registry,
    list_backend_names,
    list_backend_statuses,
)
from .config import Config, FileConfig, TextConfig, load
from .simulator import KeyboardSimulator, SimulatorHooks
from .tasks import SimulationPlan, TypingTask, build_plan

__all__ = [
    "__version__",
    "AUTO_BACKEND",
    "SENDINPUT_BACKEND",
    "VIRTUAL_HID_BACKEND",
    "AbstractKeyboardBackend",
    "BackendError",
    "BackendRegistry",
    "BackendStatus",
    "Config",
    "FileConfig",
    "KeyboardSimulator",
    "ResolvedBackend",
    "SendInputBackend",
    "SimulationPlan",
    "SimulatorHooks",
    "TextConfig",
    "TypingTask",
    "UnicodeFallback",
    "VirtualHidBackend",
    "build_plan",
    "create_backend",
    "default_registry",
    "list_backend_names",
    "list_backend_statuses",
    "load",
]

try:
    __version__ = version("keyboard-simulator")
except PackageNotFoundError:  # pragma: no cover - during local development
    __version__ = "3.0.0"
