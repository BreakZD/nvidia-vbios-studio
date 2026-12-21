"""Elevation, safe reboot scheduling, and runtime power limit helpers."""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from pathlib import Path
from typing import Sequence

from .gpu_probe import is_admin as _is_admin
from .i18n import tr
from .paths import is_frozen

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def is_admin() -> bool:
    """Return True if the current process is running with Administrator privileges."""
    return _is_admin()


def relaunch_as_admin(args: Sequence[str] | None = None) -> bool:
    """Relaunch the current Python script/executable with UAC elevation.

    Returns True if ShellExecuteW returned > 32 (launch initiated).
    """
    if os.name != "nt":
        return False
    cmd_args = list(args) if args is not None else sys.argv[1:]
    if is_frozen():
        exe = sys.executable
        params = subprocess.list2cmdline(cmd_args)
    else:
        exe = sys.executable
        entry = Path(sys.argv[0])
        if entry.name == "__main__.py":
            params = subprocess.list2cmdline(["-m", "nv_vbios_studio", *cmd_args])
        else:
            params = subprocess.list2cmdline([os.path.abspath(sys.argv[0]), *cmd_args])

    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, os.getcwd(), 1)
    return int(rc) > 32


def schedule_reboot(
    delay_seconds: int = 5,
    reason: str = "NVIDIA VBIOS Studio: Applying flashless VBIOS override",
    dry_run: bool = False,
) -> tuple[bool, str]:
    """Schedule a clean Windows restart (never hibernate/fast-shutdown).

    When ``dry_run=True``, returns the exact command without executing it.
    """
    delay = max(0, min(int(delay_seconds), 600))
    cmd = ["shutdown", "/r", "/t", str(delay), "/c", reason]
    if dry_run:
        return True, tr("reboot.dry_run_cmd", cmd=" ".join(cmd))
    if os.name != "nt":
        return False, tr("reboot.schedule_windows_only")

    res = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=10.0,
        check=False,
        creationflags=_CREATE_NO_WINDOW,
    )
    if res.returncode == 0:
        return True, tr("reboot.scheduled", delay=delay)
    err = (res.stderr or res.stdout or "").strip()
    return False, tr("reboot.schedule_failed", code=res.returncode, err=err)


def cancel_reboot(dry_run: bool = False) -> tuple[bool, str]:
    """Cancel a pending Windows shutdown/restart (``shutdown /a``)."""
    cmd = ["shutdown", "/a"]
    if dry_run:
        return True, tr("reboot.dry_run_cmd", cmd=" ".join(cmd))
    if os.name != "nt":
        return False, tr("reboot.cancel_windows_only")

    res = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=10.0,
        check=False,
        creationflags=_CREATE_NO_WINDOW,
    )
    if res.returncode == 0:
        return True, tr("reboot.cancelled")
    err = (res.stderr or res.stdout or "").strip()
    return False, tr("reboot.cancel_failed", code=res.returncode, err=err)


def set_runtime_power_limit(watts: float, gpu_index: int = 0) -> tuple[bool, str]:
    """Apply a runtime power limit using ``nvidia-smi -i <idx> -pl <W>``."""
    if watts <= 0:
        return False, tr("reboot.invalid_power", watts=watts)
    cmd = ["nvidia-smi", "-i", str(int(gpu_index)), "-pl", f"{watts:.1f}"]
    res = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=10.0,
        check=False,
        creationflags=_CREATE_NO_WINDOW,
    )
    out = ((res.stdout or "") + "\n" + (res.stderr or "")).strip()
    if res.returncode == 0:
        return True, out or tr("reboot.power_set_ok", watts=watts)
    return False, out or tr("reboot.power_set_failed", code=res.returncode)
