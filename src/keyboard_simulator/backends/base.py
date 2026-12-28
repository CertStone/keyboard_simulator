"""Keyboard backend interface."""

from __future__ import annotations

import abc
from contextlib import AbstractContextManager


class AbstractKeyboardBackend(AbstractContextManager, metaclass=abc.ABCMeta):
    """Interface for sending keyboard events."""

    def __enter__(self):  # pragma: no cover - default implementation
        self.start()
        return self

    def __exit__(self, exc_type, exc, tb):  # pragma: no cover - default implementation
        self.stop()
        return False

    def start(self) -> None:
        """Perform backend specific startup logic."""

    def stop(self) -> None:
        """Perform backend specific teardown logic."""

    @abc.abstractmethod
    def type_character(self, char: str, delay: float) -> None:
        """Type a single character."""

    @abc.abstractmethod
    def press_return(self, delay: float) -> None:
        """Send a newline/enter key event."""

    def release_all(self) -> None:
        """Release any held keys or modifiers if supported by the backend."""

    def was_recently_emitted(self, key_name: str, window_seconds: float = 0.15) -> bool:
        """Return True if this backend just emitted `key_name` (for hotkey self-trigger guards)."""
        return False

    def flush(self) -> None:
        """Ensure all buffered events are dispatched."""


class BackendError(RuntimeError):
    """Raised when the backend cannot complete an operation."""


__all__ = [
    "AbstractKeyboardBackend",
    "BackendError",
]
