"""Read-only GPU, driver, PnP binding, and Windows environment probe."""

from __future__ import annotations

import ctypes
import json
import os
import re
import subprocess
import time
from typing import Any

import psutil

from .models import GpuAdapterInfo, TelemetrySample
from .rom_chain import PayloadError, classify_any_nvidia_family

DISPLAY_CLASS_GUID = "{4d36e968-e325-11ce-bfc1-08002be10318}"
DISPLAY_CLASS_ROOT = rf"SYSTEM\CurrentControlSet\Control\Class\{DISPLAY_CLASS_GUID}"
POWER_SESSION_KEY = r"SYSTEM\CurrentControlSet\Control\Session Manager\Power"
MIN_SUPPORTED_DRIVER = (616, 56)

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _run_readonly(cmd: list[str], timeout: float = 15.0) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
        creationflags=_CREATE_NO_WINDOW if os.name == "nt" else 0,
    )


def _parse_float(value: str | None) -> float | None:
    if value is None:
        return None
    s = value.strip()
    if not s or s.upper() in ("N/A", "[N/A]", "NOT SUPPORTED", "[NOT SUPPORTED]", "UNKNOWN", "ERR!"):
        return None
    m = re.search(r"[-+]?\d+(?:\.\d+)?", s)
    if not m:
        return None
    try:
        return float(m.group(0))
    except ValueError:
        return None


def _parse_pci_bus_id(bus_str: str | None) -> int | None:
    if not bus_str:
        return None
    parts = bus_str.strip().split(":")
    if len(parts) >= 2:
        try:
            return int(parts[-2], 16)
        except ValueError:
            return None
    return None


def _parse_pnp_ven_dev(instance_id: str) -> tuple[int, int] | None:
    m = re.search(r"VEN_([0-9A-Fa-f]{4})&DEV_([0-9A-Fa-f]{4})", instance_id)
    if not m:
        return None
    return int(m.group(1), 16), int(m.group(2), 16)


def is_admin() -> bool:
    """Return True if the current process has Windows administrator privileges."""
    if os.name != "nt":
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def get_boot_time() -> float:
    """Return the system boot timestamp in Unix epoch seconds."""
    return float(psutil.boot_time())


def get_battery_status() -> dict[str, Any]:
    """Return read-only AC/battery status via psutil without raising."""
    try:
        batt = psutil.sensors_battery()
    except Exception:
        return {"present": False, "percent": None, "power_plugged": None}
    if batt is None:
        return {"present": False, "percent": None, "power_plugged": None}
    pct = float(batt.percent) if batt.percent is not None else None
    plugged = bool(batt.power_plugged) if batt.power_plugged is not None else None
    return {"present": True, "percent": pct, "power_plugged": plugged}


def is_fast_startup_enabled() -> bool | None:
    """Read-only check of Windows Fast Startup (HiberbootEnabled)."""
    if os.name != "nt":
        return None
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, POWER_SESSION_KEY, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, "HiberbootEnabled")
            return bool(int(val))
    except FileNotFoundError:
        return False
    except OSError:
        return None


def parse_driver_version_tuple(driver_version: str) -> tuple[int, int] | None:
    """Parse an NVIDIA driver version string (e.g. '621.47') into (major, minor)."""
    m = re.search(r"(\d+)\.(\d+)", driver_version.strip())
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))


def parse_driver_version_supported(driver_version: str) -> bool:
    """Return True when the NVIDIA driver version is >= 616.56."""
    ver = parse_driver_version_tuple(driver_version)
    if ver is None:
        return False
    return ver >= MIN_SUPPORTED_DRIVER


def _query_nvidia_smi_gpus() -> list[dict[str, Any]]:
    fields = [
        "index",
        "name",
        "pci.bus_id",
        "pci.device_id",
        "pci.sub_device_id",
        "driver_version",
        "vbios_version",
        "power.draw",
        "power.default_limit",
        "power.min_limit",
        "power.max_limit",
        "enforced.power.limit",
        "temperature.gpu",
        "memory.total",
    ]
    res = _run_readonly(
        ["nvidia-smi", f"--query-gpu={','.join(fields)}", "--format=csv,noheader,nounits"]
    )
    if res.returncode != 0:
        return []

    rows: list[dict[str, Any]] = []
    for line in res.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < len(fields):
            continue
        raw = dict(zip(fields, parts))
        # Parse pci.device_id like "0x2D1810DE" (dev<<16 | ven)
        ven_id = 0x10DE
        dev_id = 0
        dev_str = raw.get("pci.device_id", "")
        try:
            combined = int(dev_str, 16)
            ven_id = combined & 0xFFFF
            dev_id = (combined >> 16) & 0xFFFF
        except ValueError:
            pass
        sub_id: int | None = None
        try:
            sub_id = int(raw.get("pci.sub_device_id", ""), 16)
        except ValueError:
            sub_id = None

        rows.append(
            {
                "index": int(_parse_float(raw["index"]) or 0),
                "name": raw["name"],
                "pci_bus_id": raw["pci.bus_id"],
                "bus_id": _parse_pci_bus_id(raw["pci.bus_id"]),
                "vendor_id": ven_id,
                "device_id": dev_id,
                "subsystem_id": sub_id,
                "driver_version": raw["driver_version"],
                "vbios_version": raw["vbios_version"],
                "power_draw_w": _parse_float(raw["power.draw"]),
                "power_default_limit_w": _parse_float(raw["power.default_limit"]),
                "power_min_limit_w": _parse_float(raw["power.min_limit"]),
                "power_max_limit_w": _parse_float(raw["power.max_limit"]),
                "power_enforced_limit_w": _parse_float(raw["enforced.power.limit"]),
                "temperature_c": _parse_float(raw["temperature.gpu"]),
                "memory_total_mb": _parse_float(raw["memory.total"]),
            }
        )
    return rows


def query_power_limits_fallback(gpu_index: int = 0) -> dict[str, float | None]:
    """Read power limits via `nvidia-smi -i <idx> -q -d POWER` for robust parsing."""
    res = _run_readonly(["nvidia-smi", "-i", str(gpu_index), "-q", "-d", "POWER"])
    out: dict[str, float | None] = {
        "power_draw_w": None,
        "power_default_limit_w": None,
        "power_min_limit_w": None,
        "power_max_limit_w": None,
        "power_enforced_limit_w": None,
    }
    if res.returncode != 0:
        return out
    patterns = {
        "power_draw_w": r"Power Draw\s*:\s*([0-9.]+)\s*W",
        "power_default_limit_w": r"Default Power Limit\s*:\s*([0-9.]+)\s*W",
        "power_min_limit_w": r"Min Power Limit\s*:\s*([0-9.]+)\s*W",
        "power_max_limit_w": r"Max Power Limit\s*:\s*([0-9.]+)\s*W",
        "power_enforced_limit_w": r"Enforced Power Limit\s*:\s*([0-9.]+)\s*W",
    }
    for key, pat in patterns.items():
        m = re.search(pat, res.stdout)
        if m:
            out[key] = _parse_float(m.group(1))
    return out


def query_pnp_display_devices() -> list[dict[str, Any]]:
    """Query Windows PnP display adapters and their exact DEVPKEY_Device_Driver bindings."""
    if os.name != "nt":
        return []

    ps_script = (
        "$ErrorActionPreference = 'SilentlyContinue'; "
        "$items = @(Get-PnpDevice -Class Display | ForEach-Object { "
        "$drv = (Get-PnpDeviceProperty -InstanceId $_.InstanceId -KeyName 'DEVPKEY_Device_Driver').Data; "
        "$prob = (Get-PnpDeviceProperty -InstanceId $_.InstanceId -KeyName 'DEVPKEY_Device_ProblemCode').Data; "
        "[PSCustomObject]@{ "
        "InstanceId = $_.InstanceId; "
        "FriendlyName = $_.FriendlyName; "
        "Status = [string]$_.Status; "
        "Present = [bool]$_.Present; "
        "Driver = [string]$drv; "
        "ProblemCode = $prob "
        "} }); "
        "$items | ConvertTo-Json -Compress -Depth 3"
    )
    res = _run_readonly(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script], timeout=20.0)
    if res.returncode != 0 or not res.stdout.strip():
        return []
    try:
        parsed = json.loads(res.stdout.strip())
    except json.JSONDecodeError:
        return []
    if isinstance(parsed, dict):
        parsed = [parsed]
    return [p for p in parsed if isinstance(p, dict)]


def _driver_prop_to_subpath(driver_prop: str) -> tuple[str, str]:
    """Convert DEVPKEY_Device_Driver (e.g. '{guid}\\0002') into registry subpath & index."""
    cleaned = driver_prop.strip().strip("\\")
    if "\\" in cleaned:
        idx = cleaned.rsplit("\\", 1)[-1]
        subpath = rf"SYSTEM\CurrentControlSet\Control\Class\{cleaned}"
    else:
        idx = cleaned
        subpath = rf"{DISPLAY_CLASS_ROOT}\{idx}"
    return subpath, idx


def probe_nvidia_gpus() -> list[GpuAdapterInfo]:
    """Perform a complete read-only probe of all active NVIDIA GPUs and their registry bindings.

    Always selects the display class registry subkey using ``DEVPKEY_Device_Driver``
    from active PnP devices (``Status == 'OK'``). Stale/non-OK keys (e.g. ``0000``
    Unknown) are recorded separately in ``stale_driver_keys`` and never targeted.
    """
    smi_gpus = _query_nvidia_smi_gpus()
    pnp_devices = query_pnp_display_devices()
    fast_startup = is_fast_startup_enabled()
    admin = is_admin()

    # Separate active OK NVIDIA PnP devices from stale/non-OK entries
    active_pnp: list[dict[str, Any]] = []
    stale_keys: list[str] = []
    for dev in pnp_devices:
        inst = str(dev.get("InstanceId", ""))
        ven_dev = _parse_pnp_ven_dev(inst)
        if ven_dev is None or ven_dev[0] != 0x10DE:
            continue
        drv = str(dev.get("Driver", "") or "").strip()
        status = str(dev.get("Status", "")).strip()
        if status.upper() == "OK" and drv:
            active_pnp.append({**dev, "_ven_dev": ven_dev})
        elif drv:
            subpath, _ = _driver_prop_to_subpath(drv)
            stale_keys.append(subpath)

    results: list[GpuAdapterInfo] = []
    if smi_gpus:
        for sg in smi_gpus:
            # Fill missing power limits from `-q -d POWER`
            if sg["power_enforced_limit_w"] is None or sg["power_default_limit_w"] is None:
                fb = query_power_limits_fallback(sg["index"])
                for k, v in fb.items():
                    if sg[k] is None and v is not None:
                        sg[k] = v

            matched_pnp: dict[str, Any] | None = None
            for pdev in active_pnp:
                pven, pdev_id = pdev["_ven_dev"]
                if pven == sg["vendor_id"] and pdev_id == sg["device_id"]:
                    matched_pnp = pdev
                    break
            if matched_pnp is None and len(active_pnp) == 1:
                matched_pnp = active_pnp[0]

            if matched_pnp is not None:
                subpath, idx_str = _driver_prop_to_subpath(str(matched_pnp.get("Driver", "")))
                pnp_inst = str(matched_pnp.get("InstanceId", ""))
                pnp_status = str(matched_pnp.get("Status", ""))
                prob_raw = matched_pnp.get("ProblemCode")
                pnp_prob = int(prob_raw) if isinstance(prob_raw, (int, float)) else None
            else:
                subpath = ""
                idx_str = ""
                pnp_inst = ""
                pnp_status = "Unknown"
                pnp_prob = None

            fam: str | None = None
            try:
                fam = classify_any_nvidia_family(sg["vendor_id"], sg["device_id"])
            except PayloadError:
                fam = None

            results.append(
                GpuAdapterInfo(
                    index=sg["index"],
                    name=sg["name"],
                    vendor_id=sg["vendor_id"],
                    device_id=sg["device_id"],
                    subsystem_id=sg["subsystem_id"],
                    bus_id=sg["bus_id"],
                    pci_bus_id=sg["pci_bus_id"],
                    driver_version=sg["driver_version"],
                    driver_supported=parse_driver_version_supported(sg["driver_version"]),
                    vbios_version=sg["vbios_version"],
                    pnp_instance_id=pnp_inst,
                    pnp_status=pnp_status,
                    pnp_problem_code=pnp_prob,
                    driver_key_subpath=subpath,
                    driver_key_index=idx_str,
                    stale_driver_keys=list(dict.fromkeys(stale_keys)),
                    power_draw_w=sg["power_draw_w"],
                    power_default_limit_w=sg["power_default_limit_w"],
                    power_min_limit_w=sg["power_min_limit_w"],
                    power_max_limit_w=sg["power_max_limit_w"],
                    power_enforced_limit_w=sg["power_enforced_limit_w"],
                    temperature_c=sg["temperature_c"],
                    memory_total_mb=sg["memory_total_mb"],
                    fast_startup_enabled=fast_startup,
                    is_admin=admin,
                    family=fam,
                )
            )
    else:
        # Fallback when nvidia-smi fails (e.g. driver Code 43 / Code 31)
        for i, pdev in enumerate(active_pnp or [d for d in pnp_devices if (_parse_pnp_ven_dev(str(d.get("InstanceId", ""))) or (0, 0))[0] == 0x10DE]):
            ven_dev = _parse_pnp_ven_dev(str(pdev.get("InstanceId", ""))) or (0x10DE, 0)
            drv = str(pdev.get("Driver", "") or "")
            subpath, idx_str = _driver_prop_to_subpath(drv) if drv else ("", "")
            prob_raw = pdev.get("ProblemCode")
            pnp_prob = int(prob_raw) if isinstance(prob_raw, (int, float)) else None
            fam = None
            try:
                fam = classify_any_nvidia_family(ven_dev[0], ven_dev[1])
            except PayloadError:
                pass
            results.append(
                GpuAdapterInfo(
                    index=i,
                    name=str(pdev.get("FriendlyName", "NVIDIA GPU")),
                    vendor_id=ven_dev[0],
                    device_id=ven_dev[1],
                    subsystem_id=None,
                    bus_id=None,
                    pci_bus_id=None,
                    driver_version="",
                    driver_supported=False,
                    vbios_version="",
                    pnp_instance_id=str(pdev.get("InstanceId", "")),
                    pnp_status=str(pdev.get("Status", "Unknown")),
                    pnp_problem_code=pnp_prob,
                    driver_key_subpath=subpath,
                    driver_key_index=idx_str,
                    stale_driver_keys=list(dict.fromkeys(stale_keys)),
                    fast_startup_enabled=fast_startup,
                    is_admin=admin,
                    family=fam,
                )
            )

    return results


def poll_telemetry(gpu_index: int = 0) -> TelemetrySample:
    """Poll a single live monitoring sample from nvidia-smi (read-only)."""
    fields = [
        "power.draw",
        "power.default_limit",
        "power.max_limit",
        "enforced.power.limit",
        "temperature.gpu",
        "clocks.gr",
        "clocks.mem",
        "utilization.gpu",
        "utilization.memory",
        "clocks_throttle_reasons.active",
        "pstate",
    ]
    now = time.time()
    try:
        res = _run_readonly(
            [
                "nvidia-smi",
                "-i",
                str(gpu_index),
                f"--query-gpu={','.join(fields)}",
                "--format=csv,noheader,nounits",
            ],
            timeout=5.0,
        )
    except (OSError, subprocess.SubprocessError):
        return TelemetrySample(timestamp=now)
    if res.returncode != 0 or not res.stdout.strip():
        return TelemetrySample(timestamp=now)
    parts = [p.strip() for p in res.stdout.splitlines()[0].split(",")]
    if len(parts) < len(fields):
        return TelemetrySample(timestamp=now)
    raw = dict(zip(fields, parts))
    return TelemetrySample(
        timestamp=now,
        power_draw_w=_parse_float(raw["power.draw"]),
        power_default_limit_w=_parse_float(raw["power.default_limit"]),
        power_max_limit_w=_parse_float(raw["power.max_limit"]),
        power_enforced_limit_w=_parse_float(raw["enforced.power.limit"]),
        temperature_c=_parse_float(raw["temperature.gpu"]),
        gpu_clock_mhz=_parse_float(raw["clocks.gr"]),
        mem_clock_mhz=_parse_float(raw["clocks.mem"]),
        gpu_util_pct=_parse_float(raw["utilization.gpu"]),
        mem_util_pct=_parse_float(raw["utilization.memory"]),
        throttle_reasons=raw["clocks_throttle_reasons.active"],
        pstate=raw["pstate"],
    )
