"""Runtime path helpers supporting both source execution and PyInstaller one-file .exe."""

from __future__ import annotations

import contextlib
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any


def is_frozen() -> bool:
    """Return True when running inside a PyInstaller-frozen executable."""
    return bool(getattr(sys, "frozen", False))


def get_app_dir() -> Path:
    """Return the base directory beside the .exe (frozen) or repo root (source)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def _is_dir_writable(directory: Path) -> bool:
    """Probe whether a directory allows creating and deleting a temporary file."""
    try:
        if not directory.exists():
            return False
        with tempfile.NamedTemporaryFile(dir=directory, prefix=".nv_vbios_probe_", delete=True):
            return True
    except OSError:
        return False


def get_writable_data_dir() -> Path:
    """Return a writable directory for state/backups/recovery, falling back to user AppData."""
    app_dir = get_app_dir()
    if _is_dir_writable(app_dir):
        return app_dir
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        fallback = base / "NVIDIA_VBIOS_Studio"
    else:
        fallback = Path.home() / ".nvidia_vbios_studio"
    try:
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback
    except OSError:
        return app_dir


def needs_ascii_staging(path: Path | str) -> bool:
    """Return True if a path contains non-ASCII characters that legacy CLI tools may reject."""
    return not str(path).isascii()


@contextlib.contextmanager
def stage_input_for_nvflash(
    rom_path: Path | str | None,
    rom_bytes: bytes,
) -> Iterator[Path]:
    """Yield an ASCII-safe input ROM path for ``nvflash64``, staging to temp if needed."""
    cand = Path(rom_path) if rom_path is not None else None
    if cand is not None and cand.is_file() and not needs_ascii_staging(cand):
        yield cand
        return
    with tempfile.TemporaryDirectory(prefix="nv_vbios_in_") as tmpdir:
        staged = Path(tmpdir) / "candidate.rom"
        staged.write_bytes(rom_bytes)
        yield staged


@contextlib.contextmanager
def stage_output_for_nvflash(out_path: Path | str) -> Iterator[tuple[Path, Callable[[], None]]]:
    """Yield ``(effective_path, commit_fn)`` staging non-ASCII output paths through ASCII temp."""
    target = Path(out_path)
    if not needs_ascii_staging(target):
        yield target, lambda: None
        return
    with tempfile.TemporaryDirectory(prefix="nv_vbios_out_") as tmpdir:
        staged = Path(tmpdir) / "dump.rom"

        def _commit() -> None:
            if staged.is_file():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(staged, target)

        yield staged, _commit


def get_resource_dir() -> Path:
    """Return the read-only resource bundle directory (_MEIPASS when frozen)."""
    if is_frozen():
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass).resolve()
    return get_app_dir()


def build_self_launch_command(extra_args: Sequence[str] = ()) -> str:
    """Build a Windows command line that relaunches this app (frozen .exe or Python script)."""
    args = [str(a) for a in extra_args]
    if is_frozen():
        return subprocess.list2cmdline([sys.executable, *args])
    launcher = get_app_dir() / "run_vbios_studio.py"
    return subprocess.list2cmdline([sys.executable, str(launcher), *args])


def nvflash_subprocess_kwargs() -> dict[str, Any]:
    """Return subprocess kwargs giving ``nvflash64`` a hidden real console window.

    ``nvflash64.exe`` requires a non-NULL Win32 ``GetConsoleWindow()`` handle and
    aborts with ``PROGRAMMING ERROR: Cannot find console window`` (0xC0000409)
    when spawned with ``CREATE_NO_WINDOW`` from a GUI (``console=False``) executable.
    Using ``CREATE_NEW_CONSOLE`` with ``STARTF_USESHOWWINDOW`` + ``SW_HIDE`` allocates
    a real hidden console while keeping stdout/stderr pipe capture working.
    """
    if os.name != "nt":
        return {}
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0  # SW_HIDE
    return {
        "creationflags": subprocess.CREATE_NEW_CONSOLE,
        "startupinfo": si,
    }
