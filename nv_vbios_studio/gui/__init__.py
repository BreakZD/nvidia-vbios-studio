"""PySide6 + pyqtgraph dark-theme GUI package for NVIDIA VBIOS Studio."""

from __future__ import annotations

__all__ = ["MainWindow", "APP_QSS", "COLORS"]

from .theme import APP_QSS, COLORS


def __getattr__(name: str):
    if name == "MainWindow":
        from .main_window import MainWindow

        return MainWindow
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
