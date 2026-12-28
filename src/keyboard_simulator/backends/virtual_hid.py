"""Virtual HID keyboard backend facade."""

from __future__ import annotations

import logging
import time
from enum import Enum
from typing import Dict, Literal, Optional, Union

from .base import AbstractKeyboardBackend, BackendError
from .hid_keymap import HID_RETURN, HidKeyStroke, char_to_hid, key_name_to_hid
from .providers.base import VirtualHidProvider

logger = logging.getLogger(__name__)


class UnicodeFallback(str, Enum):
    """Policy for characters that cannot be represented by a US HID keyboard."""

    SENDINPUT = "sendinput"
    SKIP = "skip"
    ERROR = "error"


UnicodeFallbackLike = Union[UnicodeFallback, Literal["sendinput", "skip", "error"]]


class VirtualHidBackend(AbstractKeyboardBackend):
    """Keyboard backend facade delegating physical key events to a VirtualHidProvider.

    - Maps ASCII characters (US keyboard layout) to HID Usage IDs (0x04-0xE7).
    - Handles non-ASCII characters via configurable `unicode_fallback`:
      - `sendinput` (default): delegates to SendInput Unicode mode and warns in logs
        that those characters will carry the `LLKHF_INJECTED` flag.
      - `skip`: skips unsupported characters with a warning log.
      - `error`: raises `BackendError`.
    - Guarantees `provider.release_all()` on both normal `stop()` and error paths.
    """

    def __init__(
        self,
        provider: VirtualHidProvider,
        *,
        unicode_fallback: UnicodeFallbackLike = UnicodeFallback.SENDINPUT,
        fallback_backend: Optional[AbstractKeyboardBackend] = None,
    ) -> None:
        super().__init__()
        self.provider = provider
        self.unicode_fallback = UnicodeFallback(unicode_fallback)
        self._fallback_backend = fallback_backend
        self._started = False
        self._warned_unicode_fallback = False
        self._recent_emitted_usages: Dict[int, float] = {}

    def start(self) -> None:
        if self._started:
            return
        self._warned_unicode_fallback = False
        self._recent_emitted_usages.clear()
        self.provider.create()
        self._started = True

    def stop(self) -> None:
        if not self._started:
            return
        try:
            try:
                self.provider.release_all()
            finally:
                self.provider.destroy()
        finally:
            self._started = False
            if self._fallback_backend is not None:
                try:
                    self._fallback_backend.stop()
                except Exception as exc:
                    logger.debug("Fallback backend stop ignored error: %s", exc)

    def release_all(self) -> None:
        """Explicitly release all held keys on the virtual HID device."""
        self.provider.release_all()

    def _get_fallback_backend(self) -> AbstractKeyboardBackend:
        if self._fallback_backend is None:
            from .sendinput import SendInputBackend

            self._fallback_backend = SendInputBackend(input_method="unicode")
            self._fallback_backend.start()
        return self._fallback_backend

    def _record_emitted(self, usage: int) -> None:
        self._recent_emitted_usages[usage] = time.monotonic()

    def was_recently_emitted(self, key_name: str, window_seconds: float = 0.15) -> bool:
        """Check whether a named key (e.g., 'f9', 'f10', 'f11') was just sent by this backend.

        Useful for preventing global keyboard hooks from self-triggering when a
        virtual HID keyboard emits keys (which do not carry LLKHF_INJECTED).
        """
        stroke = key_name_to_hid(key_name)
        if stroke is None:
            return False
        ts = self._recent_emitted_usages.get(stroke.usage)
        if ts is None:
            return False
        return (time.monotonic() - ts) <= window_seconds

    def _send_stroke(self, stroke: HidKeyStroke, delay: float) -> None:
        hold_delay = max(delay, 0.0)
        mod_delay = hold_delay / 2.0 if hold_delay > 0 else 0.0
        try:
            for mod in stroke.modifiers:
                self._record_emitted(mod)
                self.provider.press(mod)
                if mod_delay > 0:
                    time.sleep(mod_delay)

            self._record_emitted(stroke.usage)
            self.provider.press(stroke.usage)
            if hold_delay > 0:
                time.sleep(hold_delay)
            self.provider.release(stroke.usage)

            for mod in reversed(stroke.modifiers):
                if mod_delay > 0:
                    time.sleep(mod_delay)
                self.provider.release(mod)

            if hold_delay > 0:
                time.sleep(hold_delay)
        except Exception:
            try:
                self.provider.release_all()
            except Exception as release_exc:
                logger.error("Failed to release_all after error: %s", release_exc)
            raise

    def press_key(self, key_name: str, delay: float = 0.01) -> None:
        """Press and release a named key (e.g., 'enter', 'f9', 'left', 'delete')."""
        stroke = key_name_to_hid(key_name)
        if stroke is None:
            raise BackendError(f"未知的 HID 按键名称: {key_name!r}")
        self._send_stroke(stroke, delay)

    def press_return(self, delay: float = 0.01) -> None:
        self._send_stroke(HidKeyStroke(usage=HID_RETURN), delay)

    def _handle_non_ascii(self, char: str, delay: float) -> None:
        if self.unicode_fallback is UnicodeFallback.ERROR:
            raise BackendError(
                f"虚拟 HID 键盘无法直接输入字符 {char!r}（当前策略 unicode_fallback=error）。"
            )
        if self.unicode_fallback is UnicodeFallback.SKIP:
            logger.warning("虚拟 HID 键盘跳过不支持的字符: %r", char)
            return

        # UnicodeFallback.SENDINPUT
        if not self._warned_unicode_fallback:
            logger.warning(
                "检测到虚拟 HID 键盘无法直接输入的非 ASCII 字符（首个字符: %r），"
                "将回退到 SendInput Unicode 模式发送；请注意这些字符会带有 LLKHF_INJECTED 标志。",
                char,
            )
            self._warned_unicode_fallback = True
        else:
            logger.debug(
                "非 ASCII 字符 %r 通过 SendInput Unicode 回退发送（带 LLKHF_INJECTED 标志）。",
                char,
            )
        fallback = self._get_fallback_backend()
        fallback.type_character(char, delay)

    def type_character(self, char: str, delay: float = 0.01) -> None:
        if not char:
            return
        if char == "\r":
            # Ignore CR to avoid double Enter on CRLF payloads
            return
        if char == "\n":
            self.press_return(delay)
            return

        stroke = char_to_hid(char)
        if stroke is None:
            self._handle_non_ascii(char, delay)
            return
        self._send_stroke(stroke, delay)


__all__ = [
    "UnicodeFallback",
    "UnicodeFallbackLike",
    "VirtualHidBackend",
]
