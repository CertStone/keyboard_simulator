"""Tests for the USB HID Usage Table keymap."""

import pytest

from keyboard_simulator.backends.hid_keymap import (
    HID_BACKSPACE,
    HID_F1,
    HID_F9,
    HID_F10,
    HID_F11,
    HID_F24,
    HID_LEFT_ALT,
    HID_LEFT_CTRL,
    HID_LEFT_GUI,
    HID_LEFT_SHIFT,
    HID_RETURN,
    HID_RIGHT_CTRL,
    HID_RIGHT_GUI,
    HID_TAB,
    char_to_hid,
    is_modifier_usage,
    key_name_to_hid,
    modifier_usage_to_bit,
)


def test_all_printable_ascii_mapped() -> None:
    for code in range(32, 127):
        ch = chr(code)
        stroke = char_to_hid(ch)
        assert stroke is not None, f"ASCII char {ch!r} (0x{code:02X}) should be mapped"
        assert 0x04 <= stroke.usage <= 0x38


def test_letters_and_shift_modifiers() -> None:
    lower_a = char_to_hid("a")
    upper_a = char_to_hid("A")
    assert lower_a is not None and upper_a is not None
    assert lower_a.usage == 0x04 and lower_a.modifiers == ()
    assert upper_a.usage == 0x04 and upper_a.modifiers == (HID_LEFT_SHIFT,)

    at_sign = char_to_hid("@")
    assert at_sign is not None
    assert at_sign.usage == 0x1F and at_sign.modifiers == (HID_LEFT_SHIFT,)


def test_control_and_named_keys() -> None:
    assert char_to_hid("\n").usage == HID_RETURN  # type: ignore[union-attr]
    assert char_to_hid("\t").usage == HID_TAB  # type: ignore[union-attr]
    assert char_to_hid("\b").usage == HID_BACKSPACE  # type: ignore[union-attr]

    assert key_name_to_hid("f1").usage == HID_F1  # type: ignore[union-attr]
    assert key_name_to_hid("F9").usage == HID_F9  # type: ignore[union-attr]
    assert key_name_to_hid("f10").usage == HID_F10  # type: ignore[union-attr]
    assert key_name_to_hid("f11").usage == HID_F11  # type: ignore[union-attr]
    assert key_name_to_hid("f24").usage == HID_F24  # type: ignore[union-attr]
    assert key_name_to_hid("left_ctrl").usage == HID_LEFT_CTRL  # type: ignore[union-attr]
    assert key_name_to_hid("right_gui").usage == HID_RIGHT_GUI  # type: ignore[union-attr]
    assert key_name_to_hid("unknown_key_xyz") is None


def test_modifier_usage_bits() -> None:
    assert is_modifier_usage(HID_LEFT_CTRL)
    assert is_modifier_usage(HID_RIGHT_GUI)
    assert not is_modifier_usage(0x04)

    assert modifier_usage_to_bit(HID_LEFT_CTRL) == 0x01
    assert modifier_usage_to_bit(HID_LEFT_SHIFT) == 0x02
    assert modifier_usage_to_bit(HID_LEFT_ALT) == 0x04
    assert modifier_usage_to_bit(HID_LEFT_GUI) == 0x08
    assert modifier_usage_to_bit(HID_RIGHT_CTRL) == 0x10
    assert modifier_usage_to_bit(HID_RIGHT_GUI) == 0x80

    with pytest.raises(ValueError):
        modifier_usage_to_bit(0x04)


def test_non_ascii_returns_none() -> None:
    assert char_to_hid("中") is None
    assert char_to_hid("😀") is None
