"""Tests for VIIPER binary discovery, SHA-256 verified download, and subprocess manager."""

from __future__ import annotations

import hashlib
import io
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from keyboard_simulator.backends.base import BackendError
from keyboard_simulator.backends.providers import viiper_manager as vm


def test_get_app_dir_when_frozen(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake_exe = tmp_path / "KeyboardSimulatorPro.exe"
    fake_exe.write_bytes(b"")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(fake_exe))

    assert vm.get_app_dir() == tmp_path.resolve()
    assert vm.default_viiper_path() == (tmp_path / "bin" / vm.viiper_executable_name()).resolve()


def test_find_viiper_binary_priority(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("VIIPER_BIN", raising=False)
    monkeypatch.setattr(vm.shutil, "which", lambda _name: None)

    exe_name = vm.viiper_executable_name()
    root_bin = tmp_path / exe_name
    sub_bin = tmp_path / "bin" / exe_name
    sub_bin.parent.mkdir(parents=True)

    # Nothing exists yet
    assert vm.find_viiper_binary(app_dir=tmp_path) is None

    # Root-level exe found
    root_bin.write_bytes(b"root")
    assert vm.find_viiper_binary(app_dir=tmp_path) == root_bin.resolve()

    # bin/ takes priority over root
    sub_bin.write_bytes(b"bin")
    assert vm.find_viiper_binary(app_dir=tmp_path) == sub_bin.resolve()

    # VIIPER_BIN takes highest priority
    custom_bin = tmp_path / "custom_viiper.exe"
    custom_bin.write_bytes(b"custom")
    monkeypatch.setenv("VIIPER_BIN", str(custom_bin))
    assert vm.find_viiper_binary(app_dir=tmp_path) == custom_bin.resolve()


class _FakeHTTPResponse:
    def __init__(self, payload: bytes) -> None:
        self._buf = io.BytesIO(payload)
        self.headers = {"Content-Length": str(len(payload))}

    def read(self, size: int = -1) -> bytes:
        return self._buf.read(size)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def test_download_viiper_verifies_sha256_and_saves_to_app_dir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    payload = b"fake-viiper-binary-content"
    digest = hashlib.sha256(payload).hexdigest()
    asset = vm.ViiperAsset(
        filename="viiper.exe",
        url="https://example.test/viiper.exe",
        sha256=digest,
    )

    monkeypatch.setattr(
        vm.urllib.request,
        "urlopen",
        lambda req, timeout=60.0: _FakeHTTPResponse(payload),
    )

    progress_events = []
    saved = vm.download_viiper(
        app_dir=tmp_path,
        asset=asset,
        progress_callback=lambda done, total: progress_events.append((done, total)),
        fetch_license=False,
    )

    assert saved == (tmp_path / "bin" / vm.viiper_executable_name()).resolve()
    assert saved.read_bytes() == payload
    assert progress_events[-1] == (len(payload), len(payload))


def test_download_viiper_rejects_bad_checksum(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    payload = b"corrupted-binary"
    asset = vm.ViiperAsset(
        filename="viiper.exe",
        url="https://example.test/viiper.exe",
        sha256="0" * 64,
    )
    monkeypatch.setattr(
        vm.urllib.request,
        "urlopen",
        lambda req, timeout=60.0: _FakeHTTPResponse(payload),
    )

    with pytest.raises(BackendError, match="SHA-256"):
        vm.download_viiper(app_dir=tmp_path, asset=asset, fetch_license=False)

    dest = tmp_path / "bin" / vm.viiper_executable_name()
    assert not dest.exists()
    assert not dest.with_name(dest.name + ".part").exists()


def test_viiper_server_manager_command_and_lifecycle(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake_exe = tmp_path / "bin" / vm.viiper_executable_name()
    fake_exe.parent.mkdir(parents=True)
    fake_exe.write_bytes(b"")

    mgr = vm.ViiperServerManager(app_dir=tmp_path, host="127.0.0.1", api_port=4242, usb_port=4241)
    cmd = mgr.build_command(fake_exe)
    assert cmd == [
        str(fake_exe),
        "server",
        "--usb.addr=127.0.0.1:4241",
        "--api.addr=127.0.0.1:4242",
        "--no-tray",
    ]

    # Simulate server becoming reachable after Popen starts
    reach_calls = {"n": 0}

    def fake_reachable(timeout: float = 0.3) -> bool:
        reach_calls["n"] += 1
        return reach_calls["n"] >= 2

    fake_proc = MagicMock()
    fake_proc.poll.return_value = None
    fake_proc.pid = 12345
    fake_proc.stderr = io.BytesIO(b"")

    monkeypatch.setattr(mgr, "is_server_reachable", fake_reachable)
    monkeypatch.setattr(vm.subprocess, "Popen", MagicMock(return_value=fake_proc))

    msg = mgr.start(wait_timeout=1.0)
    assert "已启动" in msg
    assert mgr.is_managed_running is True

    stopped = mgr.stop()
    assert stopped is True
    fake_proc.terminate.assert_called_once()
    assert mgr.is_managed_running is False


def test_viiper_server_manager_captures_stderr_on_crash(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake_exe = tmp_path / "bin" / vm.viiper_executable_name()
    fake_exe.parent.mkdir(parents=True)
    fake_exe.write_bytes(b"")

    mgr = vm.ViiperServerManager(app_dir=tmp_path)
    monkeypatch.setattr(mgr, "is_server_reachable", lambda timeout=0.3: False)

    fake_proc = MagicMock()
    fake_proc.poll.return_value = 1
    fake_proc.returncode = 1
    fake_proc.stderr = io.BytesIO(b"bind: address already in use\n")
    monkeypatch.setattr(vm.subprocess, "Popen", MagicMock(return_value=fake_proc))

    with pytest.raises(BackendError, match="address already in use"):
        mgr.start(wait_timeout=1.0)


def test_viiper_server_manager_skips_spawn_if_already_running(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    mgr = vm.ViiperServerManager(app_dir=tmp_path)
    monkeypatch.setattr(mgr, "is_server_reachable", lambda timeout=0.3: True)
    popen_mock = MagicMock()
    monkeypatch.setattr(vm.subprocess, "Popen", popen_mock)

    msg = mgr.start()
    assert "已在运行" in msg
    popen_mock.assert_not_called()
    assert mgr.stop() is False
