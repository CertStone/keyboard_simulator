"""Abstract provider interface for virtual HID keyboard devices."""

from __future__ import annotations

import abc
from dataclasses import dataclass


@dataclass(slots=True, frozen=True)
class ProviderAvailability:
    """Describes whether a virtual HID provider is usable in the current environment."""

    name: str
    available: bool
    reason: str


class VirtualHidProvider(metaclass=abc.ABCMeta):
    """Minimal interface every virtual HID keyboard provider must implement.

    Usage IDs follow the USB HID Usage Tables (Keyboard/Keypad Page 0x07),
    covering standard keys (0x04-0xDF) as well as modifier keys (0xE0-0xE7).
    """

    name: str = "virtual-hid-provider"
    display_name: str = "Virtual HID Provider"
    description: str = ""

    @classmethod
    @abc.abstractmethod
    def check_availability(cls) -> ProviderAvailability:
        """Probe whether this provider can be used right now without mutating system state."""

    @abc.abstractmethod
    def create(self) -> None:
        """Create and attach the virtual HID keyboard device and wait until ready."""

    @abc.abstractmethod
    def press(self, usage: int) -> None:
        """Press (hold down) a single HID usage ID (0x04-0xE7)."""

    @abc.abstractmethod
    def release(self, usage: int) -> None:
        """Release a previously pressed HID usage ID (0x04-0xE7)."""

    @abc.abstractmethod
    def release_all(self) -> None:
        """Release all currently pressed keys and modifiers to prevent stuck keys."""

    @abc.abstractmethod
    def destroy(self) -> None:
        """Detach and destroy the virtual HID keyboard device and release resources."""


__all__ = [
    "ProviderAvailability",
    "VirtualHidProvider",
]
