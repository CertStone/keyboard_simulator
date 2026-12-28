"""Tests for BackendRegistry, auto fallback, CLI parsing, and GUI helpers."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from keyboard_simulator import cli
from keyboard_simulator.backends.base import AbstractKeyboardBackend, BackendError
from keyboard_simulator.backends.providers.base import ProviderAvailability, VirtualHidProvider
from keyboard_simulator.backends.registry import (
    AUTO_BACKEND,
    SENDINPUT_BACKEND,
    VIRTUAL_HID_BACKEND,
    BackendEntry,
    BackendRegistry,
    BackendStatus,
)
from keyboard_simulator.backends.virtual_hid import VirtualHidBackend
from keyboard_simulator.gui.app import (
    backend_id_to_label,
    format_backend_status_line,
    label_to_backend_id,
    label_to_unicode_fallback,
    load_ui_settings,
    save_ui_settings,
    unicode_fallback_to_label,
)


class _DummyBackend(AbstractKeyboardBackend):
    def type_character(self, char: str, delay: float) -> None:
        return

    def press_return(self, delay: float) -> None:
        return


class _AvailableProvider(VirtualHidProvider):
    name = "mock-vhid-ok"
    display_name = "Mock VHID OK"

    @classmethod
    def check_availability(cls) -> ProviderAvailability:
        return ProviderAvailability(name=cls.name, available=True, reason="ready")

    def create(self) -> None:
        return

    def press(self, usage: int) -> None:
        return

    def release(self, usage: int) -> None:
        return

    def release_all(self) -> None:
        return

    def destroy(self) -> None:
        return


class _UnavailableProvider(VirtualHidProvider):
    name = "mock-vhid-down"
    display_name = "Mock VHID Down"

    @classmethod
    def check_availability(cls) -> ProviderAvailability:
        return ProviderAvailability(name=cls.name, available=False, reason="driver missing")

    def create(self) -> None:
        raise BackendError("driver missing")

    def press(self, usage: int) -> None:
        return

    def release(self, usage: int) -> None:
        return

    def release_all(self) -> None:
        return

    def destroy(self) -> None:
        return


def _make_registry(*providers: type[VirtualHidProvider]) -> BackendRegistry:
    reg = BackendRegistry()
    for p in providers:
        reg.register_virtual_hid_provider(p)
    reg.register(
        BackendEntry(
            name=SENDINPUT_BACKEND,
            display_name="SendInput",
            description="fallback",
            check_availability=lambda: (True, "ok"),
            factory=lambda **_: _DummyBackend(),
            is_virtual_hid=False,
        )
    )
    return reg


def test_auto_selects_virtual_hid_when_available() -> None:
    reg = _make_registry(_UnavailableProvider, _AvailableProvider)
    resolved = reg.create(AUTO_BACKEND)
    assert resolved.requested == AUTO_BACKEND
    assert resolved.selected == _AvailableProvider.name
    assert resolved.fallback_reason is None
    assert isinstance(resolved.backend, VirtualHidBackend)


def test_auto_falls_back_to_sendinput_when_virtual_hid_unavailable() -> None:
    reg = _make_registry(_UnavailableProvider)
    resolved = reg.create(AUTO_BACKEND)
    assert resolved.requested == AUTO_BACKEND
    assert resolved.selected == SENDINPUT_BACKEND
    assert resolved.fallback_reason is not None
    assert "driver missing" in resolved.fallback_reason
    assert isinstance(resolved.backend, _DummyBackend)


def test_explicit_virtual_hid_raises_when_unavailable() -> None:
    reg = _make_registry(_UnavailableProvider)
    with pytest.raises(BackendError, match="driver missing"):
        reg.create(VIRTUAL_HID_BACKEND)


def test_unknown_backend_raises() -> None:
    reg = _make_registry(_UnavailableProvider)
    with pytest.raises(BackendError, match="未知的后端"):
        reg.create("nonexistent")


def test_cli_parse_defaults_and_options() -> None:
    args = cli.parse_args(["--text", "hello"])
    assert args.backend == AUTO_BACKEND
    assert args.unicode_fallback == "sendinput"
    assert args.input_method == "auto"

    args2 = cli.parse_args(
        [
            "--text",
            "hello",
            "--backend",
            "usbip-viiper",
            "--unicode-fallback",
            "skip",
            "--viiper-addr",
            "127.0.0.1:4242",
        ]
    )
    assert args2.backend == "usbip-viiper"
    assert args2.unicode_fallback == "skip"
    assert args2.viiper_addr == "127.0.0.1:4242"


def test_cli_list_backends_runs(capsys: pytest.CaptureFixture[str]) -> None:
    cli.main(["--list-backends"])
    captured = capsys.readouterr()
    assert "virtual-hid" in captured.out
    assert "usbip-viiper" in captured.out
    assert "sendinput" in captured.out


def test_cli_auto_fallback_message(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    reg = _make_registry(_UnavailableProvider)
    monkeypatch.setattr(cli, "create_backend", reg.create)
    fake_sim = MagicMock()
    monkeypatch.setattr(cli, "KeyboardSimulator", lambda backend, hooks: fake_sim)

    cli.main(["--text", "abc", "--countdown", "0", "--delay", "0", "--backend", "auto"])
    out = capsys.readouterr().out
    assert "自动回退到 sendinput" in out
    assert "driver missing" in out
    fake_sim.run_plan.assert_called_once()


def test_gui_format_backend_status_line_fallback() -> None:
    statuses = [
        BackendStatus(
            name=VIRTUAL_HID_BACKEND,
            display_name="虚拟 HID",
            description="",
            available=False,
            reason="VIIPER 未启动",
            is_virtual_hid=True,
        ),
        BackendStatus(
            name=SENDINPUT_BACKEND,
            display_name="SendInput",
            description="",
            available=True,
            reason="Win32 SendInput 可用",
            is_virtual_hid=False,
        ),
    ]
    line = format_backend_status_line(AUTO_BACKEND, statuses)
    assert "virtual-hid 不可用" in line
    assert "VIIPER 未启动" in line
    assert "SendInput" in line


def test_cli_prints_countdown_and_status_without_log(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    reg = _make_registry(_UnavailableProvider)
    monkeypatch.setattr(cli, "create_backend", reg.create)
    # Avoid real 1-second sleep during test
    import keyboard_simulator.simulator as sim_mod

    monkeypatch.setattr(sim_mod.time, "sleep", lambda _s: None)

    cli.main(["--text", "ok", "--countdown", "1", "--delay", "0", "--backend", "auto"])
    out = capsys.readouterr().out
    assert "1 秒后开始" in out
    assert "模拟输入已完成" in out


def test_gui_friendly_labels_and_settings_isolation(tmp_path: Path) -> None:
    for bid in (AUTO_BACKEND, "usbip-viiper", SENDINPUT_BACKEND):
        assert label_to_backend_id(backend_id_to_label(bid)) == bid
    for policy in ("sendinput", "skip", "error"):
        assert label_to_unicode_fallback(unicode_fallback_to_label(policy)) == policy

    save_ui_settings(tmp_path, "gui", {"backend": SENDINPUT_BACKEND, "delay": "0.02"})
    save_ui_settings(tmp_path, "pro", {"backend": AUTO_BACKEND, "delay": "0.01"})

    assert load_ui_settings(tmp_path, "gui") == {"backend": SENDINPUT_BACKEND, "delay": "0.02"}
    assert load_ui_settings(tmp_path, "pro") == {"backend": AUTO_BACKEND, "delay": "0.01"}
    assert load_ui_settings(tmp_path, "missing") == {}
