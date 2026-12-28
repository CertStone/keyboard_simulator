"""USB HID Keyboard/Keypad Usage Table (Page 0x07) mapping for US layout.

Reference: USB HID Usage Tables v1.5, Section 10 (Keyboard/Keypad Page 0x07).
HID keyboards transmit physical key positions (Usage IDs), so the target host
should use a US-compatible keyboard layout for accurate symbol reproduction.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional, Tuple

# Modifier HID Usage IDs (0xE0 - 0xE7)
HID_LEFT_CTRL = 0xE0
HID_LEFT_SHIFT = 0xE1
HID_LEFT_ALT = 0xE2
HID_LEFT_GUI = 0xE3
HID_RIGHT_CTRL = 0xE4
HID_RIGHT_SHIFT = 0xE5
HID_RIGHT_ALT = 0xE6
HID_RIGHT_GUI = 0xE7

# Modifier bitmask positions in standard USB HID keyboard reports
MODIFIER_USAGE_TO_BIT: Dict[int, int] = {
    HID_LEFT_CTRL: 0x01,
    HID_LEFT_SHIFT: 0x02,
    HID_LEFT_ALT: 0x04,
    HID_LEFT_GUI: 0x08,
    HID_RIGHT_CTRL: 0x10,
    HID_RIGHT_SHIFT: 0x20,
    HID_RIGHT_ALT: 0x40,
    HID_RIGHT_GUI: 0x80,
}

# Common non-character HID Usage IDs (0x28 - 0x73, plus modifiers 0xE0 - 0xE7)
HID_RETURN = 0x28
HID_ESCAPE = 0x29
HID_BACKSPACE = 0x2A
HID_TAB = 0x2B
HID_SPACE = 0x2C
HID_CAPS_LOCK = 0x39

HID_F1 = 0x3A
HID_F2 = 0x3B
HID_F3 = 0x3C
HID_F4 = 0x3D
HID_F5 = 0x3E
HID_F6 = 0x3F
HID_F7 = 0x40
HID_F8 = 0x41
HID_F9 = 0x42
HID_F10 = 0x43
HID_F11 = 0x44
HID_F12 = 0x45

HID_PRINT_SCREEN = 0x46
HID_SCROLL_LOCK = 0x47
HID_PAUSE = 0x48
HID_INSERT = 0x49
HID_HOME = 0x4A
HID_PAGE_UP = 0x4B
HID_DELETE = 0x4C
HID_END = 0x4D
HID_PAGE_DOWN = 0x4E
HID_RIGHT_ARROW = 0x4F
HID_LEFT_ARROW = 0x50
HID_DOWN_ARROW = 0x51
HID_UP_ARROW = 0x52
HID_NUM_LOCK = 0x53
HID_APPLICATION = 0x65

# Extended function keys F13 - F24
HID_F13 = 0x68
HID_F14 = 0x69
HID_F15 = 0x6A
HID_F16 = 0x6B
HID_F17 = 0x6C
HID_F18 = 0x6D
HID_F19 = 0x6E
HID_F20 = 0x6F
HID_F21 = 0x70
HID_F22 = 0x71
HID_F23 = 0x72
HID_F24 = 0x73

# Named key lookup (lowercase)
NAMED_KEY_USAGES: Dict[str, int] = {
    "enter": HID_RETURN,
    "return": HID_RETURN,
    "esc": HID_ESCAPE,
    "escape": HID_ESCAPE,
    "backspace": HID_BACKSPACE,
    "tab": HID_TAB,
    "space": HID_SPACE,
    "caps_lock": HID_CAPS_LOCK,
    "f1": HID_F1,
    "f2": HID_F2,
    "f3": HID_F3,
    "f4": HID_F4,
    "f5": HID_F5,
    "f6": HID_F6,
    "f7": HID_F7,
    "f8": HID_F8,
    "f9": HID_F9,
    "f10": HID_F10,
    "f11": HID_F11,
    "f12": HID_F12,
    "f13": HID_F13,
    "f14": HID_F14,
    "f15": HID_F15,
    "f16": HID_F16,
    "f17": HID_F17,
    "f18": HID_F18,
    "f19": HID_F19,
    "f20": HID_F20,
    "f21": HID_F21,
    "f22": HID_F22,
    "f23": HID_F23,
    "f24": HID_F24,
    "print_screen": HID_PRINT_SCREEN,
    "scroll_lock": HID_SCROLL_LOCK,
    "pause": HID_PAUSE,
    "insert": HID_INSERT,
    "home": HID_HOME,
    "page_up": HID_PAGE_UP,
    "delete": HID_DELETE,
    "end": HID_END,
    "page_down": HID_PAGE_DOWN,
    "right": HID_RIGHT_ARROW,
    "left": HID_LEFT_ARROW,
    "down": HID_DOWN_ARROW,
    "up": HID_UP_ARROW,
    "num_lock": HID_NUM_LOCK,
    "menu": HID_APPLICATION,
    "application": HID_APPLICATION,
    "ctrl": HID_LEFT_CTRL,
    "left_ctrl": HID_LEFT_CTRL,
    "shift": HID_LEFT_SHIFT,
    "left_shift": HID_LEFT_SHIFT,
    "alt": HID_LEFT_ALT,
    "left_alt": HID_LEFT_ALT,
    "gui": HID_LEFT_GUI,
    "win": HID_LEFT_GUI,
    "left_gui": HID_LEFT_GUI,
    "right_ctrl": HID_RIGHT_CTRL,
    "right_shift": HID_RIGHT_SHIFT,
    "right_alt": HID_RIGHT_ALT,
    "right_gui": HID_RIGHT_GUI,
}


@dataclass(slots=True, frozen=True)
class HidKeyStroke:
    """Represents a physical HID keystroke consisting of optional modifiers and a usage ID."""

    usage: int
    modifiers: Tuple[int, ...] = ()


def is_modifier_usage(usage: int) -> bool:
    """Return True if the HID usage ID represents a modifier key (0xE0 - 0xE7)."""
    return usage in MODIFIER_USAGE_TO_BIT


def modifier_usage_to_bit(usage: int) -> int:
    """Convert a modifier HID usage ID (0xE0 - 0xE7) to its HID report bitmask."""
    try:
        return MODIFIER_USAGE_TO_BIT[usage]
    except KeyError as exc:
        raise ValueError(f"HID usage 0x{usage:02X} is not a modifier key") from exc


def _build_us_ascii_map() -> Dict[str, HidKeyStroke]:
    table: Dict[str, HidKeyStroke] = {}

    # Letters a-z (0x04 - 0x1D) and A-Z with Left Shift
    for offset in range(26):
        usage = 0x04 + offset
        lower_ch = chr(ord("a") + offset)
        upper_ch = chr(ord("A") + offset)
        table[lower_ch] = HidKeyStroke(usage=usage)
        table[upper_ch] = HidKeyStroke(usage=usage, modifiers=(HID_LEFT_SHIFT,))

    # Digits 1-9 (0x1E - 0x26) and 0 (0x27) with US shifted symbols
    digit_pairs = [
        ("1", "!", 0x1E),
        ("2", "@", 0x1F),
        ("3", "#", 0x20),
        ("4", "$", 0x21),
        ("5", "%", 0x22),
        ("6", "^", 0x23),
        ("7", "&", 0x24),
        ("8", "*", 0x25),
        ("9", "(", 0x26),
        ("0", ")", 0x27),
    ]
    for unshifted, shifted, usage in digit_pairs:
        table[unshifted] = HidKeyStroke(usage=usage)
        table[shifted] = HidKeyStroke(usage=usage, modifiers=(HID_LEFT_SHIFT,))

    # Whitespace and control characters
    table["\n"] = HidKeyStroke(usage=HID_RETURN)
    table["\b"] = HidKeyStroke(usage=HID_BACKSPACE)
    table["\t"] = HidKeyStroke(usage=HID_TAB)
    table[" "] = HidKeyStroke(usage=HID_SPACE)

    # Punctuation / symbol keys (0x2D - 0x38)
    symbol_pairs = [
        ("-", "_", 0x2D),
        ("=", "+", 0x2E),
        ("[", "{", 0x2F),
        ("]", "}", 0x30),
        ("\\", "|", 0x31),
        (";", ":", 0x33),
        ("'", '"', 0x34),
        ("`", "~", 0x35),
        (",", "<", 0x36),
        (".", ">", 0x37),
        ("/", "?", 0x38),
    ]
    for unshifted, shifted, usage in symbol_pairs:
        table[unshifted] = HidKeyStroke(usage=usage)
        table[shifted] = HidKeyStroke(usage=usage, modifiers=(HID_LEFT_SHIFT,))

    return table


US_ASCII_HID_MAP: Dict[str, HidKeyStroke] = _build_us_ascii_map()


def char_to_hid(char: str) -> Optional[HidKeyStroke]:
    """Map a single character to its US-layout HID keystroke, or None if unmapped."""
    return US_ASCII_HID_MAP.get(char)


def key_name_to_hid(name: str) -> Optional[HidKeyStroke]:
    """Map a key name (e.g., 'enter', 'f9', 'left_ctrl') to a HidKeyStroke."""
    normalized = name.strip().lower()
    if len(normalized) == 1 and normalized in US_ASCII_HID_MAP:
        return US_ASCII_HID_MAP[normalized]
    usage = NAMED_KEY_USAGES.get(normalized)
    if usage is None:
        return None
    return HidKeyStroke(usage=usage)


__all__ = [
    "HID_LEFT_CTRL",
    "HID_LEFT_SHIFT",
    "HID_LEFT_ALT",
    "HID_LEFT_GUI",
    "HID_RIGHT_CTRL",
    "HID_RIGHT_SHIFT",
    "HID_RIGHT_ALT",
    "HID_RIGHT_GUI",
    "HID_RETURN",
    "HID_ESCAPE",
    "HID_BACKSPACE",
    "HID_TAB",
    "HID_SPACE",
    "HID_CAPS_LOCK",
    "HID_F1",
    "HID_F2",
    "HID_F3",
    "HID_F4",
    "HID_F5",
    "HID_F6",
    "HID_F7",
    "HID_F8",
    "HID_F9",
    "HID_F10",
    "HID_F11",
    "HID_F12",
    "HID_F13",
    "HID_F24",
    "HID_PRINT_SCREEN",
    "HID_SCROLL_LOCK",
    "HID_PAUSE",
    "HID_INSERT",
    "HID_HOME",
    "HID_PAGE_UP",
    "HID_DELETE",
    "HID_END",
    "HID_PAGE_DOWN",
    "HID_RIGHT_ARROW",
    "HID_LEFT_ARROW",
    "HID_DOWN_ARROW",
    "HID_UP_ARROW",
    "HID_NUM_LOCK",
    "HID_APPLICATION",
    "MODIFIER_USAGE_TO_BIT",
    "NAMED_KEY_USAGES",
    "US_ASCII_HID_MAP",
    "HidKeyStroke",
    "is_modifier_usage",
    "modifier_usage_to_bit",
    "char_to_hid",
    "key_name_to_hid",
]
