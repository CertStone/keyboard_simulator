"""Tests for VirtualHidBackend and UsbipViiperProvider."""

from __future__ import annotations

import json
import logging
import socket
import threading
from typing import List, Optional, Tuple
from unittest.mock import MagicMock

import pytest

from keyboard_simulator.backends.base import BackendError
from keyboard_simulator.backends.hid_keymap import HID_LEFT_SHIFT, HID_RETURN
from keyboard_simulator.backends.providers.base import ProviderAvailability, VirtualHidProvider
from keyboard_simulator.backends.providers.usbip_viiper import UsbipViiperProvider
from keyboard_simulator.backends.virtual_hid import UnicodeFallback, VirtualHidBackend
from keyboard_simulator.simulator import KeyboardSimulator
from keyboard_simulator.tasks import SimulationPlan, TypingTask


class FakeHidProvider(VirtualHidProvider):
    """In-memory fake provider recording all lifecycle and key operations."""

    name = "fake-hid"
    display_name = "Fake HID"

    def __init__(self, *, fail_on_press_usage: Optional[int] = None) -> None:
        self.events: List[Tuple[str, Optional[int]]] = []
        self.fail_on_press_usage = fail_on_press_usage

    @classmethod
    def check_availability(cls) -> ProviderAvailability:
        return ProviderAvailability(name=cls.name, available=True, reason="fake ok")

    def create(self) -> None:
        self.events.append(("create", None))

    def press(self, usage: int) -> None:
        self.events.append(("press", usage))
        if self.fail_on_press_usage is not None and usage == self.fail_on_press_usage:
            raise BackendError("simulated press failure")

    def release(self, usage: int) -> None:
        self.events.append(("release", usage))

    def release_all(self) -> None:
        self.events.append(("release_all", None))

    def destroy(self) -> None:
        self.events.append(("destroy", None))


def test_virtual_hid_types_ascii_and_modifiers() -> None:
    provider = FakeHidProvider()
    backend = VirtualHidBackend(provider)

    with backend:
        backend.type_character("a", delay=0.0)
        backend.type_character("A", delay=0.0)
        backend.type_character("\r", delay=0.0)
        backend.type_character("\n", delay=0.0)

    assert provider.events == [
        ("create", None),
        ("press", 0x04),
        ("release", 0x04),
        ("press", HID_LEFT_SHIFT),
        ("press", 0x04),
        ("release", 0x04),
        ("release", HID_LEFT_SHIFT),
        ("press", HID_RETURN),
        ("release", HID_RETURN),
        ("release_all", None),
        ("destroy", None),
    ]


def test_virtual_hid_unicode_fallback_sendinput(caplog: pytest.LogCaptureFixture) -> None:
    provider = FakeHidProvider()
    fallback = MagicMock()
    backend = VirtualHidBackend(
        provider,
        unicode_fallback=UnicodeFallback.SENDINPUT,
        fallback_backend=fallback,
    )

    with caplog.at_level(logging.WARNING), backend:
        backend.type_character("中", delay=0.0)
        backend.type_character("文", delay=0.0)

    fallback.type_character.assert_any_call("中", 0.0)
    fallback.type_character.assert_any_call("文", 0.0)
    assert fallback.type_character.call_count == 2
    assert any("LLKHF_INJECTED" in record.message for record in caplog.records)


def test_virtual_hid_unicode_fallback_skip() -> None:
    provider = FakeHidProvider()
    fallback = MagicMock()
    backend = VirtualHidBackend(
        provider,
        unicode_fallback=UnicodeFallback.SKIP,
        fallback_backend=fallback,
    )

    with backend:
        backend.type_character("中", delay=0.0)
        backend.type_character("x", delay=0.0)

    fallback.type_character.assert_not_called()
    assert ("press", 0x1B) in provider.events
    assert ("release", 0x1B) in provider.events


def test_virtual_hid_unicode_fallback_error() -> None:
    provider = FakeHidProvider()
    backend = VirtualHidBackend(provider, unicode_fallback=UnicodeFallback.ERROR)

    with pytest.raises(BackendError, match="unicode_fallback=error"):
        with backend:
            backend.type_character("中", delay=0.0)

    # Even when an error is raised, stop() must release_all and destroy
    assert ("release_all", None) in provider.events
    assert provider.events[-1] == ("destroy", None)


def test_virtual_hid_releases_all_on_press_exception() -> None:
    # Fail on 'A' (0x04) AFTER Shift (0xE1) has been pressed
    provider = FakeHidProvider(fail_on_press_usage=0x04)
    backend = VirtualHidBackend(provider)

    with pytest.raises(BackendError, match="simulated press failure"):
        with backend:
            backend.type_character("A", delay=0.0)

    # Expect release_all during exception handler AND during stop() before destroy()
    assert provider.events.count(("release_all", None)) >= 1
    release_all_idx = provider.events.index(("release_all", None))
    destroy_idx = provider.events.index(("destroy", None))
    assert release_all_idx < destroy_idx


def test_virtual_hid_self_trigger_hotkey_guard() -> None:
    provider = FakeHidProvider()
    backend = VirtualHidBackend(provider)
    with backend:
        assert not backend.was_recently_emitted("f10")
        backend.press_key("f10", delay=0.0)
        assert backend.was_recently_emitted("f10", window_seconds=5.0)
        assert not backend.was_recently_emitted("f11", window_seconds=5.0)


def test_simulator_with_virtual_hid_backend() -> None:
    provider = FakeHidProvider()
    backend = VirtualHidBackend(provider)
    simulator = KeyboardSimulator(backend)
    plan = SimulationPlan(
        delay_between_keystrokes=0.0,
        countdown_before_start=0,
        tasks=[TypingTask(description="test", payload="Hi")],
    )
    simulator.run_plan(plan)

    assert provider.events[0] == ("create", None)
    assert provider.events[-2] == ("release_all", None)
    assert provider.events[-1] == ("destroy", None)


class _FakeViiperServer:
    """Minimal loopback TCP server speaking the Alia5/VIIPER management + stream protocol."""

    def __init__(self) -> None:
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(8)
        self._sock.settimeout(0.2)
        self.host, self.port = self._sock.getsockname()
        self.commands: List[str] = []
        self.stream_packets: List[bytes] = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=2.0)
        self._sock.close()

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self._handle_conn, args=(conn,), daemon=True).start()

    def _handle_conn(self, conn: socket.socket) -> None:
        with conn:
            conn.settimeout(2.0)
            buf = bytearray()
            while b"\x00" not in buf:
                chunk = conn.recv(1024)
                if not chunk:
                    return
                buf.extend(chunk)
            null_idx = buf.index(0)
            req = bytes(buf[:null_idx]).decode("utf-8")
            remainder = bytes(buf[null_idx + 1 :])
            self.commands.append(req)

            if req == "ping":
                conn.sendall((json.dumps({"server": "VIIPER", "version": "0.9.0"}) + "\n").encode())
            elif req == "bus/list":
                conn.sendall((json.dumps({"buses": []}) + "\n").encode())
            elif req == "bus/create":
                conn.sendall((json.dumps({"busId": 1}) + "\n").encode())
            elif req.startswith("bus/1/add "):
                resp = {
                    "busId": 1,
                    "devId": "1",
                    "vid": "0x2e8a",
                    "pid": "0x0010",
                    "type": "keyboard",
                }
                conn.sendall((json.dumps(resp) + "\n").encode())
            elif req.startswith("bus/1/remove "):
                conn.sendall((json.dumps({"busId": 1, "devId": "1"}) + "\n").encode())
            elif req.startswith("bus/remove "):
                conn.sendall((json.dumps({"busId": 1}) + "\n").encode())
            elif req == "bus/1/1":
                # Stream connection: read binary packets `[mods:u8][count:u8][keys:u8*count]`
                stream_buf = bytearray(remainder)
                # Send a 1-byte LED feedback packet to test feedback draining
                conn.sendall(b"\x02")
                while not self._stop.is_set():
                    while len(stream_buf) < 2:
                        try:
                            more = conn.recv(1024)
                        except socket.timeout:
                            if self._stop.is_set():
                                return
                            continue
                        if not more:
                            return
                        stream_buf.extend(more)
                    key_count = stream_buf[1]
                    while len(stream_buf) < 2 + key_count:
                        more = conn.recv(1024)
                        if not more:
                            return
                        stream_buf.extend(more)
                    pkt = bytes(stream_buf[: 2 + key_count])
                    del stream_buf[: 2 + key_count]
                    self.stream_packets.append(pkt)


def test_usbip_viiper_provider_end_to_end_protocol(monkeypatch: pytest.MonkeyPatch) -> None:
    from keyboard_simulator.backends.providers import usbip_viiper as uv

    monkeypatch.setattr(uv, "_detect_usbip_cli", lambda: True)
    server = _FakeViiperServer()
    server.start()
    try:
        addr = f"{server.host}:{server.port}"
        avail = UsbipViiperProvider.check_availability(addr=addr, timeout=1.0)
        assert avail.available is True
        assert "v0.9.0" in avail.reason

        provider = UsbipViiperProvider(addr=addr, timeout=1.0, ready_delay=0.0)
        backend = VirtualHidBackend(provider)
        with backend:
            backend.type_character("A", delay=0.0)

        # Wait briefly for server handler thread to finish reading teardown commands
        assert "bus/list" in server.commands
        assert "bus/create" in server.commands
        assert any(cmd.startswith("bus/1/add ") for cmd in server.commands)
        assert "bus/1/1" in server.commands
        assert "bus/1/remove 1" in server.commands
        assert "bus/remove 1" in server.commands

        # Verify exact binary wire packets:
        # 1) initial neutral, 2) LeftShift down, 3) LeftShift + 'a'(0x04),
        # 4) LeftShift only ('a' up), 5) neutral (LeftShift up), 6) release_all on stop
        assert server.stream_packets[:5] == [
            b"\x00\x00",
            b"\x02\x00",
            b"\x02\x01\x04",
            b"\x02\x00",
            b"\x00\x00",
        ]
    finally:
        server.stop()


def test_usbip_viiper_unavailable_when_local_driver_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sys
    from keyboard_simulator.backends.providers import usbip_viiper as uv

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(uv, "_detect_usbip_cli", lambda: False)

    server = _FakeViiperServer()
    server.start()
    try:
        addr = f"{server.host}:{server.port}"
        reachable, ver = UsbipViiperProvider.ping_server(server.host, server.port, timeout=1.0)
        assert reachable is True
        assert ver == "0.9.0"

        avail = UsbipViiperProvider.check_availability(addr=addr, timeout=1.0)
        assert avail.available is False
        assert "usbip-win2" in avail.reason
    finally:
        server.stop()


def test_usbip_viiper_unavailable_when_server_unreachable() -> None:
    # Bind and immediately close a port so nothing is listening on it
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        unused_port = s.getsockname()[1]

    avail = UsbipViiperProvider.check_availability(
        addr=f"127.0.0.1:{unused_port}", timeout=0.2
    )
    assert avail.available is False
    assert "VIIPER" in avail.reason
