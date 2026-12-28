"""Entry point for the PRO (Virtual HID) GUI build of Keyboard Simulator."""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
SRC_DIR = PROJECT_ROOT / "src"
if SRC_DIR.exists() and str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from keyboard_simulator.gui import PRO_PROFILE, App, run_gui  # noqa: E402

__all__ = ["App", "PRO_PROFILE", "run_gui"]

if __name__ == "__main__":  # pragma: no cover
    run_gui(PRO_PROFILE)
