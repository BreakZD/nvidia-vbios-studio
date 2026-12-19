"""Tab widgets for NVIDIA VBIOS Studio."""

from __future__ import annotations

from .apply_tab import ApplyTab
from .dashboard_tab import DashboardTab
from .editor_tab import EditorTab
from .monitor_tab import MonitorTab
from .verify_tab import VerifyTab

__all__ = [
    "DashboardTab",
    "EditorTab",
    "ApplyTab",
    "VerifyTab",
    "MonitorTab",
]
