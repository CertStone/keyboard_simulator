"""Unified GUI package for Keyboard Simulator (Standard & PRO profiles)."""

from .app import (
    PRO_PROFILE,
    STANDARD_PROFILE,
    App,
    GuiProfile,
    format_backend_status_line,
    run_gui,
)

__all__ = [
    "App",
    "GuiProfile",
    "PRO_PROFILE",
    "STANDARD_PROFILE",
    "format_backend_status_line",
    "run_gui",
]
