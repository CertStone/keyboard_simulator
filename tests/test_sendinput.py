"""Tests for the upgraded SendInputBackend (scancode + Unicode)."""

from __future__ import annotations

from typing import List, Tuple

import pytest

from keyboard_simulator.backends.base import BackendError
from keyboard_simulator.backends.sendinput import (
    KEYEVENTF_KEYUP,
    KEYEVENTF_SCANCODE,
    KEYEVENTF_UNICODE,
    SCANCODE_ENTER,
    SCANCODE_LEFT_SHIFT,
    US_ASCII_SCANCODE_MAP,
    SendInputBackend,
)


class FakeUser32:
    """Mock Win32 user32.SendInput recording every dispatched KEYBDINPUT."""

    def __init__(self, *, fail_after: int = -1) -> None:
        self.events: List[Tuple[int, int, int]] = []  # (wVk, wScan, dwFlags)
        self.fail_after = fail_after
        self._call_count = 0

    def SendInput(self, n_inputs, input_array, cb_size) -> int:
        self._call_count += 1
        if self.fail_after >= 0 and self._call_count > self.fail_after:
            return 0
        for idx in range(n_inputs):
            ki = input_array[idx].union.ki
            self.events.append((ki.wVk, ki.wScan, ki.dwFlags))
        return n_inputs


def test_all_printable_ascii_in_scancode_map() -> None:
    for code in range(32, 127):
        assert chr(code) in US_ASCII_SCANCODE_MAP
    for ctrl in ("\n", "\t", "\b"):
        assert ctrl in US_ASCII_SCANCODE_MAP


def test_sendinput_auto_uses_scancode_for_ascii_and_unicode_for_cjk() -> None:
    fake = FakeUser32()
    backend = SendInputBackend(input_method="auto", user32=fake)

    with backend:
        backend.type_character("a", delay=0.0)
        backend.type_character("A", delay=0.0)
        backend.type_character("\n", delay=0.0)
        backend.type_character("中", delay=0.0)

    assert fake.events == [
        # 'a' -> scancode 0x1E down/up
        (0, 0x1E, KEYEVENTF_SCANCODE),
        (0, 0x1E, KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP),
        # 'A' -> LeftShift down, 0x1E down/up, LeftShift up
        (0, SCANCODE_LEFT_SHIFT, KEYEVENTF_SCANCODE),
        (0, 0x1E, KEYEVENTF_SCANCODE),
        (0, 0x1E, KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP),
        (0, SCANCODE_LEFT_SHIFT, KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP),
        # '\n' -> Enter scancode down/up
        (0, SCANCODE_ENTER, KEYEVENTF_SCANCODE),
        (0, SCANCODE_ENTER, KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP),
        # '中' -> Unicode down/up
        (0, ord("中"), KEYEVENTF_UNICODE),
        (0, ord("中"), KEYEVENTF_UNICODE | KEYEVENTF_KEYUP),
    ]


def test_sendinput_unicode_mode_handles_surrogate_pairs() -> None:
    fake = FakeUser32()
    backend = SendInputBackend(input_method="unicode", user32=fake)

    with backend:
        backend.type_character("😀", delay=0.0)

    # U+1F600 encodes as two UTF-16 code units -> 4 events (down/up x 2)
    assert len(fake.events) == 4
    assert all(flags & KEYEVENTF_UNICODE for _, _, flags in fake.events)


def test_sendinput_releases_shift_on_failure() -> None:
    # Succeed on Shift down (call 1), fail on main key down (call 2),
    # allow cleanup release_all to run if needed.
    class FailSecondCallUser32(FakeUser32):
        def SendInput(self, n_inputs, input_array, cb_size) -> int:
            self._call_count += 1
            if self._call_count == 2:
                return 0
            for idx in range(n_inputs):
                ki = input_array[idx].union.ki
                self.events.append((ki.wVk, ki.wScan, ki.dwFlags))
            return n_inputs

    fake = FailSecondCallUser32()
    backend = SendInputBackend(input_method="auto", user32=fake)

    with pytest.raises(BackendError, match="SendInput 调用失败"):
        backend.type_character("A", delay=0.0)

    assert fake.events[0] == (0, SCANCODE_LEFT_SHIFT, KEYEVENTF_SCANCODE)
    assert fake.events[-1] == (0, SCANCODE_LEFT_SHIFT, KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP)
