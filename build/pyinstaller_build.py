"""Helper script to build GUI and PRO executables (and optional VIIPER bundle) with PyInstaller."""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = PROJECT_ROOT / "src"
DIST_DIR = PROJECT_ROOT / "dist"
WORK_DIR = PROJECT_ROOT / "build" / "pyinstaller"
CACHE_DIR = PROJECT_ROOT / "build" / "cache"

os.chdir(PROJECT_ROOT)

if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

try:
    from PyInstaller.utils.hooks import collect_submodules
except ImportError:
    print(
        "PyInstaller is not installed or not found. "
        "Please run 'pip install pyinstaller' or 'pip install .[build]'",
        file=sys.stderr,
    )
    sys.exit(1)

from keyboard_simulator.backends.providers.viiper_manager import (  # noqa: E402
    VIIPER_SOURCE_URL,
    VIIPER_VERSION,
    download_viiper,
    get_viiper_asset,
)


VARIANT_CONFIG = {
    "gui": {
        "script": PROJECT_ROOT / "keyboard_simulator_gui.py",
        "name": "KeyboardSimulatorGUI",
        "description": "标准版 GUI (默认 SendInput，可切换虚拟 HID)",
        "hidden_imports": ["tkinterdnd2", "keyboard"],
        "datas": [],
    },
    "pro": {
        "script": PROJECT_ROOT / "keyboard_simulator_pro.py",
        "name": "KeyboardSimulatorPro",
        "description": (
            "PRO 版 GUI (默认 auto：优先虚拟 HID / usbip-win2 + VIIPER，无驱动自动回退 SendInput)"
        ),
        "hidden_imports": ["tkinterdnd2", "keyboard"],
        "datas": [],
    },
}


def _generate_spec_file(variant: str) -> Path:
    """Generate a PyInstaller .spec file for the given build variant."""
    config = VARIANT_CONFIG[variant]
    spec_file_path = WORK_DIR / f"{config['name']}.spec"

    hidden_imports = set(config["hidden_imports"])
    ks_submodules = collect_submodules("keyboard_simulator")
    print(f"Discovered keyboard_simulator submodules: {ks_submodules}")
    hidden_imports.update(ks_submodules)
    hidden_imports.update(collect_submodules("tkinterdnd2"))

    pathex = [str(SRC_DIR)]
    datas_formatted = [f"({src!r}, {dest!r})" for src, dest in config["datas"]]
    script_path_repr = repr(str(config["script"]))

    spec_content = f"""
# -*- mode: python ; coding: utf-8 -*-

import sys
sys.setrecursionlimit(5000)

block_cipher = None

a = Analysis(
    [{script_path_repr}],
    pathex={pathex!r},
    binaries=[],
    datas=[{", ".join(datas_formatted)}],
    hiddenimports={sorted(list(hidden_imports))!r},
    hookspath=[],
    hooksconfig={{}},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='{config["name"]}',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=None,
)
"""
    spec_file_path.parent.mkdir(parents=True, exist_ok=True)
    spec_file_path.write_text(spec_content, encoding="utf-8")
    print(f"Generated spec file: {spec_file_path}")
    return spec_file_path


def _ensure_pyinstaller_available() -> None:
    """Check if PyInstaller is installed."""
    if shutil.which("pyinstaller") is None:
        raise SystemExit(
            "PyInstaller not detected. Please run `pip install pyinstaller` "
            "or install with `.[build]` dependencies."
        )


def _build_variant(variant: str) -> Path:
    """Build a single variant using its generated .spec file and return output EXE path."""
    config = VARIANT_CONFIG[variant]
    script_path = config["script"]
    if not script_path.exists():
        raise FileNotFoundError(f"Entry script not found: {script_path}")

    DIST_DIR.mkdir(parents=True, exist_ok=True)
    WORK_DIR.mkdir(parents=True, exist_ok=True)

    spec_file = _generate_spec_file(variant)
    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--distpath",
        str(DIST_DIR),
        "--workpath",
        str(WORK_DIR),
        str(spec_file),
    ]

    print("Executing PyInstaller command:\n" + " ".join(f'"{c}"' for c in command))

    env = os.environ.copy()
    env["PYTHONPATH"] = str(SRC_DIR) + os.pathsep + env.get("PYTHONPATH", "")

    subprocess.run(command, check=True, env=env, shell=False)
    exe_suffix = ".exe" if sys.platform == "win32" else ""
    return DIST_DIR / f"{config['name']}{exe_suffix}"


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def _ensure_cached_viiper() -> tuple[Path, Path]:
    """Download (or reuse verified cache of) pinned VIIPER binary & GPL-3.0 license."""
    asset = get_viiper_asset(sys_platform="win32", machine="amd64")
    cached_bin = CACHE_DIR / VIIPER_VERSION / asset.filename
    license_dir = CACHE_DIR / VIIPER_VERSION / "THIRD_PARTY_LICENSES"

    if not cached_bin.is_file() or _file_sha256(cached_bin) != asset.sha256.lower():
        print(f"Downloading verified VIIPER {VIIPER_VERSION} ({asset.filename})...")
        download_viiper(
            app_dir=CACHE_DIR / VIIPER_VERSION,
            target_path=cached_bin,
            asset=asset,
            fetch_license=True,
        )
    else:
        print(f"Reusing cached VIIPER {VIIPER_VERSION}: {cached_bin}")
        if not (license_dir / "VIIPER-SOURCE.txt").is_file():
            download_viiper(
                app_dir=CACHE_DIR / VIIPER_VERSION,
                target_path=cached_bin,
                asset=asset,
                fetch_license=True,
            )

    return cached_bin, license_dir


def _package_pro_bundle(pro_exe: Path) -> Path:
    """Assemble `dist/KeyboardSimulatorPro-win64/` and `.zip` with companion `bin/viiper.exe`."""
    viiper_bin, license_dir = _ensure_cached_viiper()

    bundle_name = "KeyboardSimulatorPro-win64"
    bundle_dir = DIST_DIR / bundle_name
    if bundle_dir.exists():
        shutil.rmtree(bundle_dir)

    (bundle_dir / "bin").mkdir(parents=True, exist_ok=True)
    (bundle_dir / "THIRD_PARTY_LICENSES").mkdir(parents=True, exist_ok=True)

    shutil.copy2(pro_exe, bundle_dir / pro_exe.name)
    shutil.copy2(viiper_bin, bundle_dir / "bin" / "viiper.exe")

    for lic_file in license_dir.glob("*"):
        if lic_file.is_file():
            shutil.copy2(lic_file, bundle_dir / "THIRD_PARTY_LICENSES" / lic_file.name)

    if (PROJECT_ROOT / "LICENSE").is_file():
        shutil.copy2(PROJECT_ROOT / "LICENSE", bundle_dir / "LICENSE.txt")

    (bundle_dir / "README_QUICKSTART.txt").write_text(
        (
            "Keyboard Simulator PRO (Win64 Portable Bundle)\n"
            "==============================================\n\n"
            "1. 双击运行 KeyboardSimulatorPro.exe（未装驱动时自动回退标准模式，可直接使用）。\n"
            "2. 如目标软件拒收模拟按键，需启用硬件级虚拟键盘（不带 LLKHF_INJECTED 标志）：\n"
            "   a) 首次安装微软 WHLK 签名的 usbip-win2 驱动并重启电脑"
            "（界面内也可点「驱动安装指南」）：\n"
            "      https://github.com/vadimgrn/usbip-win2/releases/latest\n"
            "   b) 回到程序点击「一键启动 VIIPER」"
            "（已内置 bin\\viiper.exe，也支持开始前自动启动）。\n"
            "3. 文件传输模式提示：Linux 目标机请先打开终端，"
            "Windows 目标机请先打开命令提示符 (CMD)。\n\n"
            f"第三方组件说明：bin\\viiper.exe 为 VIIPER {VIIPER_VERSION}（GPL-3.0 独立进程），\n"
            "许可证与对应源码地址见 THIRD_PARTY_LICENSES\\ 目录。\n"
            f"VIIPER 对应源码: {VIIPER_SOURCE_URL}\n"
        ),
        encoding="utf-8",
    )

    zip_path = DIST_DIR / f"{bundle_name}.zip"
    if zip_path.exists():
        zip_path.unlink()

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for file_path in sorted(bundle_dir.rglob("*")):
            if file_path.is_file():
                arcname = Path(bundle_name) / file_path.relative_to(bundle_dir)
                zf.write(file_path, arcname=arcname.as_posix())

    print(f"Created PRO bundle directory: {bundle_dir}")
    print(f"Created PRO bundle archive:   {zip_path}")
    return zip_path


def main() -> None:
    """Parse arguments and run the PyInstaller build."""
    parser = argparse.ArgumentParser(
        description="Build standalone executables for keyboard_simulator using PyInstaller.",
    )
    parser.add_argument(
        "variant",
        choices=["gui", "pro", "all"],
        help="Select the build variant: gui, pro, or all.",
    )
    parser.add_argument(
        "--bundle-viiper",
        action="store_true",
        help=(
            f"Also package KeyboardSimulatorPro-win64.zip with companion bin/viiper.exe "
            f"({VIIPER_VERSION}) and GPL-3.0 license notices."
        ),
    )
    args = parser.parse_args()

    _ensure_pyinstaller_available()

    targets = list(VARIANT_CONFIG.keys()) if args.variant == "all" else [args.variant]
    built: dict[str, Path] = {}
    for variant in targets:
        print(f"\n==> Building {variant.upper()} - {VARIANT_CONFIG[variant]['description']}")
        built[variant] = _build_variant(variant)
        print(f"Build complete for {variant.upper()}. Output is in: {DIST_DIR}")

    if args.bundle_viiper and "pro" in built:
        print("\n==> Packaging PRO portable ZIP bundle with companion VIIPER...")
        _package_pro_bundle(built["pro"])


if __name__ == "__main__":
    main()
