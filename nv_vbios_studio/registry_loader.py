"""Flashless Windows Registry VBIOS loader with strict hardware safety invariants.

CRITICAL HARDWARE INVARIANT:
  This loader NEVER writes ``EnableGpuFirmware = 0x11`` (or modifies it at all)
  during load. On NVIDIA drivers 616.56+ / 621.x, forcing 0x11 enables GSP
  firmware mode and causes display driver resets on GeForce/RTX cards.
  Default driver mode natively reads the ``vbios`` REG_BINARY override.
"""

from __future__ import annotations

import abc
import hashlib
import os
import re
import struct
from pathlib import Path
from typing import Any

from .gpu_probe import is_admin
from .i18n import tr

REG_BINARY = 3
REG_DWORD = 4
REG_SZ = 1
REG_QWORD = 11

VBIOS_VALUE_NAME = "vbios"
ENABLE_GPU_FW_NAME = "EnableGpuFirmware"
PREV_ENABLE_GPU_FW_NAME = "VixLoaderPreviousEnableGpuFirmware"
ROM_OVERRIDE_RE = re.compile(r"^romOverride[0-9A-Fa-f]{2}$")


def format_previous_fw_state(value_and_type: tuple[Any, int] | None) -> str:
    """Serialize an existing ``EnableGpuFirmware`` registry value losslessly to REG_SZ text.

    Formats:
      - ``"absent"`` when the value does not exist
      - ``"0xXXXXXXXX"`` for 4-byte REG_DWORD
      - ``"hex(t):aa,bb,..."`` for any other registry type/size (Windows .reg syntax)
    """
    if value_and_type is None:
        return "absent"
    value, reg_type = value_and_type
    if reg_type == REG_DWORD and isinstance(value, int):
        return f"0x{value & 0xFFFFFFFF:08X}"

    raw = _value_to_bytes(value, reg_type)
    hex_bytes = ",".join(f"{b:02x}" for b in raw)
    return f"hex({reg_type:x}):{hex_bytes}" if hex_bytes else f"hex({reg_type:x}):"


def parse_previous_fw_state(text: str) -> tuple[Any, int] | None:
    """Parse a serialized ``VixLoaderPreviousEnableGpuFirmware`` string back to ``(value, reg_type)``.

    Returns ``None`` when ``text`` represents an absent value.
    """
    s = text.strip()
    if not s or s.lower() == "absent":
        return None
    if re.fullmatch(r"0[xX][0-9a-fA-F]{1,8}", s):
        return int(s, 16) & 0xFFFFFFFF, REG_DWORD

    m = re.fullmatch(r"hex\(([0-9a-fA-F]+)\):(.*)", s)
    if m:
        reg_type = int(m.group(1), 16)
        payload = m.group(2).strip()
        if not payload:
            raw = b""
        else:
            raw = bytes(int(tok.strip(), 16) for tok in payload.split(",") if tok.strip())
        return _bytes_to_value(raw, reg_type), reg_type

    raise ValueError(tr("reg.invalid_prev_fw", text=text))


def _value_to_bytes(value: Any, reg_type: int) -> bytes:
    if isinstance(value, (bytes, bytearray)):
        return bytes(value)
    if reg_type == REG_DWORD and isinstance(value, int):
        return struct.pack("<I", value & 0xFFFFFFFF)
    if reg_type == REG_QWORD and isinstance(value, int):
        return struct.pack("<Q", value & 0xFFFFFFFFFFFFFFFF)
    if reg_type == REG_SZ and isinstance(value, str):
        return (value + "\x00").encode("utf-16-le")
    return bytes(value)


def _bytes_to_value(raw: bytes, reg_type: int) -> Any:
    if reg_type == REG_DWORD and len(raw) == 4:
        return int(struct.unpack("<I", raw)[0])
    if reg_type == REG_QWORD and len(raw) == 8:
        return int(struct.unpack("<Q", raw)[0])
    if reg_type == REG_SZ:
        return raw.decode("utf-16-le", errors="replace").rstrip("\x00")
    return raw


class RegistryBackend(abc.ABC):
    """Abstract interface over an HKLM display-class registry subkey."""

    @abc.abstractmethod
    def get_value(self, subpath: str, name: str) -> tuple[Any, int] | None:
        """Return ``(value, reg_type)`` or ``None`` if absent."""

    @abc.abstractmethod
    def set_value(self, subpath: str, name: str, value: Any, reg_type: int) -> None:
        """Write a registry value."""

    @abc.abstractmethod
    def delete_value(self, subpath: str, name: str) -> bool:
        """Delete a registry value if present. Return True if removed."""

    @abc.abstractmethod
    def list_values(self, subpath: str) -> dict[str, tuple[Any, int]]:
        """List all values under ``subpath``."""

    @abc.abstractmethod
    def flush(self, subpath: str) -> None:
        """Flush buffered registry writes to persistent storage."""


class WindowsRegistryBackend(RegistryBackend):
    """Production HKLM backend using Python's built-in ``winreg`` module."""

    def _check_admin_write(self) -> None:
        if os.name != "nt":
            raise PermissionError(tr("reg.windows_only"))
        if not is_admin():
            raise PermissionError(tr("reg.admin_required"))

    def get_value(self, subpath: str, name: str) -> tuple[Any, int] | None:
        if os.name != "nt":
            return None
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, subpath, 0, winreg.KEY_READ) as key:
                val, rtype = winreg.QueryValueEx(key, name)
                return val, int(rtype)
        except FileNotFoundError:
            return None

    def set_value(self, subpath: str, name: str, value: Any, reg_type: int) -> None:
        self._check_admin_write()
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, subpath, 0, winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE
        ) as key:
            winreg.SetValueEx(key, name, 0, reg_type, value)

    def delete_value(self, subpath: str, name: str) -> bool:
        self._check_admin_write()
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE, subpath, 0, winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE
            ) as key:
                winreg.DeleteValue(key, name)
                return True
        except FileNotFoundError:
            return False

    def list_values(self, subpath: str) -> dict[str, tuple[Any, int]]:
        if os.name != "nt":
            return {}
        import winreg

        out: dict[str, tuple[Any, int]] = {}
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, subpath, 0, winreg.KEY_READ) as key:
                idx = 0
                while True:
                    try:
                        name, val, rtype = winreg.EnumValue(key, idx)
                        out[name] = (val, int(rtype))
                        idx += 1
                    except OSError:
                        break
        except FileNotFoundError:
            return {}
        return out

    def flush(self, subpath: str) -> None:
        self._check_admin_write()
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, subpath, 0, winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE
        ) as key:
            winreg.FlushKey(key)


class InMemoryRegistryBackend(RegistryBackend):
    """Full-fidelity in-memory HKLM simulation for unit testing and dry runs."""

    def __init__(self, initial: dict[str, dict[str, tuple[Any, int]]] | None = None) -> None:
        self._store: dict[str, dict[str, tuple[Any, int]]] = {}
        self.flush_count: int = 0
        self.write_log: list[tuple[str, str, str]] = []
        if initial:
            for k, vals in initial.items():
                self._store[k.lower()] = {
                    vn: (bytes(vv) if isinstance(vv, (bytes, bytearray)) else vv, vt)
                    for vn, (vv, vt) in vals.items()
                }

    def get_value(self, subpath: str, name: str) -> tuple[Any, int] | None:
        bucket = self._store.get(subpath.lower())
        if not bucket:
            return None
        for vn, vt in bucket.items():
            if vn.lower() == name.lower():
                val, rtype = vt
                return (bytes(val) if isinstance(val, (bytes, bytearray)) else val), rtype
        return None

    def set_value(self, subpath: str, name: str, value: Any, reg_type: int) -> None:
        bucket = self._store.setdefault(subpath.lower(), {})
        for existing in list(bucket.keys()):
            if existing.lower() == name.lower() and existing != name:
                del bucket[existing]
        stored_val = bytes(value) if isinstance(value, (bytes, bytearray)) else value
        bucket[name] = (stored_val, int(reg_type))
        self.write_log.append(("set", subpath, name))

    def delete_value(self, subpath: str, name: str) -> bool:
        bucket = self._store.get(subpath.lower())
        if not bucket:
            return False
        for existing in list(bucket.keys()):
            if existing.lower() == name.lower():
                del bucket[existing]
                self.write_log.append(("delete", subpath, name))
                return True
        return False

    def list_values(self, subpath: str) -> dict[str, tuple[Any, int]]:
        bucket = self._store.get(subpath.lower(), {})
        return {
            vn: ((bytes(vv) if isinstance(vv, (bytes, bytearray)) else vv), vt)
            for vn, (vv, vt) in bucket.items()
        }

    def flush(self, subpath: str) -> None:
        self.flush_count += 1
        self.write_log.append(("flush", subpath, ""))


class VbiosRegistryLoader:
    """Manages flashless ``vbios`` registry overrides safely."""

    def __init__(self, backend: RegistryBackend | None = None) -> None:
        self.backend: RegistryBackend = backend if backend is not None else WindowsRegistryBackend()

    def status(self, driver_key_subpath: str) -> dict[str, Any]:
        """Inspect current registry override status under ``driver_key_subpath`` (read-only)."""
        all_vals = self.backend.list_values(driver_key_subpath)
        ci_vals = {k.lower(): (k, v) for k, v in all_vals.items()}

        vbios_entry = ci_vals.get(VBIOS_VALUE_NAME.lower())
        vbios_present = vbios_entry is not None
        vbios_bytes = vbios_entry[1][0] if (vbios_entry and isinstance(vbios_entry[1][0], (bytes, bytearray))) else None
        vbios_size = len(vbios_bytes) if vbios_bytes is not None else None
        vbios_sha256 = hashlib.sha256(vbios_bytes).hexdigest() if vbios_bytes is not None else None

        fw_entry = ci_vals.get(ENABLE_GPU_FW_NAME.lower())
        enable_gpu_fw = format_previous_fw_state(fw_entry[1] if fw_entry else None)

        prev_entry = ci_vals.get(PREV_ENABLE_GPU_FW_NAME.lower())
        prev_fw = str(prev_entry[1][0]) if prev_entry else None

        rom_override_keys = sorted(k for k in all_vals if ROM_OVERRIDE_RE.match(k))

        return {
            "driver_key_subpath": driver_key_subpath,
            "vbios_present": vbios_present,
            "vbios_size": vbios_size,
            "vbios_sha256": vbios_sha256,
            "enable_gpu_firmware": enable_gpu_fw,
            "enable_gpu_firmware_raw": fw_entry[1] if fw_entry else None,
            "previous_enable_gpu_firmware": prev_fw,
            "rom_override_keys": rom_override_keys,
        }

    def load(self, driver_key_subpath: str, chain_bytes: bytes) -> dict[str, Any]:
        """Install a flashless ``vbios`` REG_BINARY override safely.

        Steps:
          1. If ``VixLoaderPreviousEnableGpuFirmware`` is absent, record current
             ``EnableGpuFirmware`` state into it (REG_SZ).
          2. NEVER touch ``EnableGpuFirmware`` (avoids GSP reset on 616.56+/621.x).
          3. Remove any conflicting ``romOverride00..FF`` values.
          4. Write ``vbios`` (REG_BINARY) and flush.
          5. Read back ``vbios`` and verify SHA-256 matches ``chain_bytes``;
             attempt rollback on mismatch.
        """
        if not chain_bytes:
            raise ValueError(tr("reg.empty_chain"))

        expected_sha = hashlib.sha256(chain_bytes).hexdigest()

        # Backup prior state ONLY on first load (preserve original state across consecutive edits)
        existing_prev = self.backend.get_value(driver_key_subpath, PREV_ENABLE_GPU_FW_NAME)
        if existing_prev is None:
            current_fw = self.backend.get_value(driver_key_subpath, ENABLE_GPU_FW_NAME)
            prev_str = format_previous_fw_state(current_fw)
            self.backend.set_value(driver_key_subpath, PREV_ENABLE_GPU_FW_NAME, prev_str, REG_SZ)
        else:
            prev_str = str(existing_prev[0])

        # Capture previous vbios bytes for rollback if readback verification fails
        prior_vbios = self.backend.get_value(driver_key_subpath, VBIOS_VALUE_NAME)

        # Remove conflicting romOverride00..FF entries
        removed_overrides: list[str] = []
        for k in list(self.backend.list_values(driver_key_subpath).keys()):
            if ROM_OVERRIDE_RE.match(k):
                if self.backend.delete_value(driver_key_subpath, k):
                    removed_overrides.append(k)

        # CRITICAL INVARIANT: Do NOT touch EnableGpuFirmware!

        # Write vbios REG_BINARY and flush
        self.backend.set_value(driver_key_subpath, VBIOS_VALUE_NAME, bytes(chain_bytes), REG_BINARY)
        self.backend.flush(driver_key_subpath)

        # Readback SHA-256 verification
        rb = self.backend.get_value(driver_key_subpath, VBIOS_VALUE_NAME)
        rb_bytes = bytes(rb[0]) if (rb is not None and isinstance(rb[0], (bytes, bytearray))) else b""
        rb_sha = hashlib.sha256(rb_bytes).hexdigest()

        if rb is None or rb[1] != REG_BINARY or rb_sha != expected_sha:
            # Rollback best-effort
            try:
                if prior_vbios is None:
                    self.backend.delete_value(driver_key_subpath, VBIOS_VALUE_NAME)
                else:
                    self.backend.set_value(
                        driver_key_subpath, VBIOS_VALUE_NAME, prior_vbios[0], prior_vbios[1]
                    )
                if existing_prev is None:
                    self.backend.delete_value(driver_key_subpath, PREV_ENABLE_GPU_FW_NAME)
                self.backend.flush(driver_key_subpath)
            except Exception:
                pass
            raise RuntimeError(
                tr("reg.readback_mismatch", expected=expected_sha[:16], actual=rb_sha[:16])
            )

        return {
            "driver_key_subpath": driver_key_subpath,
            "chain_size": len(chain_bytes),
            "chain_sha256": expected_sha,
            "previous_enable_gpu_firmware": prev_str,
            "removed_rom_override_keys": removed_overrides,
            "readback_verified": True,
        }

    def unload(self, driver_key_subpath: str) -> dict[str, Any]:
        """Remove flashless ``vbios`` override and restore prior ``EnableGpuFirmware`` state."""
        deleted_vbios = self.backend.delete_value(driver_key_subpath, VBIOS_VALUE_NAME)

        removed_overrides: list[str] = []
        for k in list(self.backend.list_values(driver_key_subpath).keys()):
            if ROM_OVERRIDE_RE.match(k):
                if self.backend.delete_value(driver_key_subpath, k):
                    removed_overrides.append(k)

        prev_entry = self.backend.get_value(driver_key_subpath, PREV_ENABLE_GPU_FW_NAME)
        restored_state = "unchanged"
        if prev_entry is not None:
            prev_text = str(prev_entry[0])
            parsed = parse_previous_fw_state(prev_text)
            if parsed is None:
                self.backend.delete_value(driver_key_subpath, ENABLE_GPU_FW_NAME)
                restored_state = "deleted (was absent)"
            else:
                self.backend.set_value(driver_key_subpath, ENABLE_GPU_FW_NAME, parsed[0], parsed[1])
                restored_state = f"restored ({prev_text})"
            self.backend.delete_value(driver_key_subpath, PREV_ENABLE_GPU_FW_NAME)

        self.backend.flush(driver_key_subpath)

        return {
            "driver_key_subpath": driver_key_subpath,
            "deleted_vbios": deleted_vbios,
            "removed_rom_override_keys": removed_overrides,
            "enable_gpu_firmware_action": restored_state,
        }


def generate_emergency_recovery(
    driver_key_subpath: str,
    prev_fw_state: str | None,
    output_dir: str | Path,
) -> tuple[Path, Path]:
    """Generate Safe-Mode emergency recovery ``.reg`` and ``.bat`` files.

    Restores ``EnableGpuFirmware`` exactly to ``prev_fw_state`` (or deletes it
    if ``"absent"``), removes ``vbios`` and ``VixLoaderPreviousEnableGpuFirmware``.
    """
    cleaned_subpath = driver_key_subpath.strip("\\ ")
    if not cleaned_subpath:
        raise ValueError(tr("reg.empty_key_recovery"))

    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    reg_path = out / "emergency_unload_vbios.reg"
    bat_path = out / "emergency_unload_vbios.bat"

    full_key = rf"HKEY_LOCAL_MACHINE\{cleaned_subpath}"
    lines = [
        "Windows Registry Editor Version 5.00",
        "",
        f"[{full_key}]",
        f'"{VBIOS_VALUE_NAME}"=-',
        f'"{PREV_ENABLE_GPU_FW_NAME}"=-',
    ]

    if prev_fw_state is not None:
        s = prev_fw_state.strip()
        if not s or s.lower() == "absent":
            lines.append(f'"{ENABLE_GPU_FW_NAME}"=-')
        elif re.fullmatch(r"0[xX][0-9a-fA-F]{1,8}", s):
            val = int(s, 16) & 0xFFFFFFFF
            lines.append(f'"{ENABLE_GPU_FW_NAME}"=dword:{val:08x}')
        elif s.startswith("hex("):
            lines.append(f'"{ENABLE_GPU_FW_NAME}"={s}')
        else:
            lines.append(f'; Unknown previous EnableGpuFirmware state: {s}')

    lines.append("")
    # Write raw UTF-16-LE with BOM and exact single CRLF (\r\n) endings
    reg_content = "\r\n".join(lines)
    reg_path.write_bytes(reg_content.encode("utf-16"))

    bat_lines = [
        "@echo off",
        "setlocal",
        "echo [NVIDIA VBIOS Studio] Emergency VBIOS Override Removal (Safe Mode)",
        "echo.",
        "net session >nul 2>&1",
        "if %errorLevel% neq 0 (",
        "    echo [ERROR] Please run this script as Administrator.",
        "    echo Right-click emergency_unload_vbios.bat and select 'Run as administrator'.",
        "    pause",
        "    exit /b 1",
        ")",
        'set "REG_FILE=%~dp0emergency_unload_vbios.reg"',
        'if not exist "%REG_FILE%" (',
        '    echo [ERROR] Missing "%REG_FILE%"',
        "    pause",
        "    exit /b 1",
        ")",
        f'echo Target key: {full_key}',
        'reg import "%REG_FILE%"',
        "if %errorLevel% neq 0 (",
        "    echo [ERROR] reg import failed.",
        "    pause",
        "    exit /b 1",
        ")",
        "echo.",
        "echo [OK] VBIOS registry override removed successfully.",
        "echo Please use 'Restart' (NOT Shutdown) so Windows reloads the hardware VBIOS.",
        "echo (Windows Fast Startup skips driver re-initialization on regular Shutdown.)",
        "pause",
        "",
    ]
    # Write ASCII with exact single CRLF (\r\n) endings for safe Safe Mode cmd.exe execution
    bat_path.write_bytes("\r\n".join(bat_lines).encode("ascii"))

    return reg_path, bat_path
