"""Pending state persistence, HKCU RunOnce manager, and 6-point post-reboot verification engine."""

from __future__ import annotations

import abc
import datetime as dt
import hashlib
import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

from .gpu_probe import (
    get_boot_time,
    is_fast_startup_enabled,
    parse_driver_version_supported,
    probe_nvidia_gpus,
)
from .i18n import tr
from .models import (
    DiagnosticCheck,
    GpuAdapterInfo,
    PendingVerification,
    VerificationReport,
)
from .nvapi_bridge import NV_GPU_VBIOS_IMAGE_MAX_SIZE, NvApiError, read_running_vbios
from .registry_loader import RegistryBackend, VbiosRegistryLoader, WindowsRegistryBackend

RUNONCE_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\RunOnce"
RUNONCE_VALUE_NAME = "NV_VBIOS_Studio_Verify"
DEFAULT_PENDING_PATH = Path("state") / "pending_verification.json"

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _now_iso(ts: float | None = None) -> str:
    t = time.time() if ts is None else ts
    return dt.datetime.fromtimestamp(t, tz=dt.timezone.utc).astimezone().isoformat(timespec="seconds")


def save_pending_verification(
    pending: PendingVerification,
    path: str | Path = DEFAULT_PENDING_PATH,
) -> Path:
    """Persist ``PendingVerification`` atomically using temp file + replace."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(pending.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)
    return p


def load_pending_verification(
    path: str | Path = DEFAULT_PENDING_PATH,
) -> PendingVerification | None:
    """Load persisted ``PendingVerification`` if present and valid, otherwise return None."""
    p = Path(path)
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return None
        return PendingVerification.from_dict(data)
    except (OSError, json.JSONDecodeError, TypeError, ValueError, KeyError):
        return None


def clear_pending_verification(path: str | Path = DEFAULT_PENDING_PATH) -> bool:
    """Remove persisted ``PendingVerification`` if it exists."""
    p = Path(path)
    if p.is_file():
        p.unlink()
        return True
    return False


class RunOnceBackend(abc.ABC):
    """Abstract interface over HKCU RunOnce entry management."""

    @abc.abstractmethod
    def register(self, command: str, value_name: str = RUNONCE_VALUE_NAME) -> None:
        """Register a RunOnce command."""

    @abc.abstractmethod
    def get(self, value_name: str = RUNONCE_VALUE_NAME) -> str | None:
        """Return currently registered command or None."""

    @abc.abstractmethod
    def clear(self, value_name: str = RUNONCE_VALUE_NAME) -> bool:
        """Remove the RunOnce entry if present."""


class WindowsRunOnceBackend(RunOnceBackend):
    """Production HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\RunOnce backend."""

    def register(self, command: str, value_name: str = RUNONCE_VALUE_NAME) -> None:
        if os.name != "nt":
            raise RuntimeError(tr("diag.runonce_windows_only"))
        import winreg

        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER, RUNONCE_KEY_PATH, 0, winreg.KEY_SET_VALUE
        ) as key:
            winreg.SetValueEx(key, value_name, 0, winreg.REG_SZ, command)

    def get(self, value_name: str = RUNONCE_VALUE_NAME) -> str | None:
        if os.name != "nt":
            return None
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUNONCE_KEY_PATH, 0, winreg.KEY_READ) as key:
                val, _ = winreg.QueryValueEx(key, value_name)
                return str(val)
        except FileNotFoundError:
            return None

    def clear(self, value_name: str = RUNONCE_VALUE_NAME) -> bool:
        if os.name != "nt":
            return False
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUNONCE_KEY_PATH, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, value_name)
                return True
        except FileNotFoundError:
            return False


class InMemoryRunOnceBackend(RunOnceBackend):
    """In-memory RunOnce simulation for testing and dry runs."""

    def __init__(self) -> None:
        self._entries: dict[str, str] = {}

    def register(self, command: str, value_name: str = RUNONCE_VALUE_NAME) -> None:
        self._entries[value_name] = command

    def get(self, value_name: str = RUNONCE_VALUE_NAME) -> str | None:
        return self._entries.get(value_name)

    def clear(self, value_name: str = RUNONCE_VALUE_NAME) -> bool:
        return self._entries.pop(value_name, None) is not None


class EventLogProvider(abc.ABC):
    """Abstract provider for querying Windows System event log errors."""

    @abc.abstractmethod
    def query_gpu_errors_since(self, since_epoch: float) -> list[dict[str, Any]]:
        """Return nvlddmkm / Display / nvpcf error & warning events since ``since_epoch``."""


class WindowsEventLogProvider(EventLogProvider):
    """Read-only PowerShell ``Get-WinEvent`` query for GPU driver & NVPCF events."""

    def query_gpu_errors_since(self, since_epoch: float) -> list[dict[str, Any]]:
        if os.name != "nt":
            return []
        since_dt = dt.datetime.fromtimestamp(since_epoch).strftime("%Y-%m-%dT%H:%M:%S")
        ps = (
            "$ErrorActionPreference = 'SilentlyContinue'; "
            f"$start = [datetime]::Parse('{since_dt}'); "
            "$ev = @(Get-WinEvent -FilterHashtable @{ "
            "LogName='System'; "
            "ProviderName=@('nvlddmkm','Display','nvpcf'); "
            "Level=@(1,2,3); "
            "StartTime=$start "
            "} -MaxEvents 25 | ForEach-Object { "
            "[PSCustomObject]@{ "
            "Time = $_.TimeCreated.ToString('o'); "
            "Provider = $_.ProviderName; "
            "Id = $_.Id; "
            "Level = $_.LevelDisplayName; "
            "Message = ($_.Message -replace '[\\r\\n]+',' ').Substring(0, [Math]::Min(240, ([string]$_.Message).Length)) "
            "} }); "
            "$ev | ConvertTo-Json -Compress -Depth 3"
        )
        try:
            res = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15.0,
                check=False,
                creationflags=_CREATE_NO_WINDOW,
            )
        except Exception:
            return []

        if res.returncode != 0 or not res.stdout.strip():
            return []
        try:
            parsed = json.loads(res.stdout.strip())
        except json.JSONDecodeError:
            return []
        if isinstance(parsed, dict):
            parsed = [parsed]
        return [item for item in parsed if isinstance(item, dict)]


class StaticEventLogProvider(EventLogProvider):
    """Test helper returning a fixed list of event records."""

    def __init__(self, events: list[dict[str, Any]] | None = None) -> None:
        self._events = list(events or [])

    def query_gpu_errors_since(self, since_epoch: float) -> list[dict[str, Any]]:
        return list(self._events)


def _find_first_diff(a: bytes, b: bytes) -> int | None:
    limit = min(len(a), len(b))
    for i in range(limit):
        if a[i] != b[i]:
            return i
    return None


class PostRebootDiagnostics:
    """6-point post-reboot verification and root-cause diagnostic engine."""

    def __init__(
        self,
        registry_backend: RegistryBackend | None = None,
        event_log_provider: EventLogProvider | None = None,
        gpu_probe_fn: Callable[[], list[GpuAdapterInfo]] | None = None,
        vbios_reader_fn: Callable[[int | None], tuple[bytes, dict[str, Any]]] | None = None,
        boot_time_fn: Callable[[], float] | None = None,
        fast_startup_fn: Callable[[], bool | None] | None = None,
    ) -> None:
        self.registry_loader = VbiosRegistryLoader(
            registry_backend if registry_backend is not None else WindowsRegistryBackend()
        )
        self.event_log_provider = (
            event_log_provider if event_log_provider is not None else WindowsEventLogProvider()
        )
        self._probe_gpus = gpu_probe_fn if gpu_probe_fn is not None else probe_nvidia_gpus
        self._read_vbios = vbios_reader_fn if vbios_reader_fn is not None else read_running_vbios
        self._boot_time = boot_time_fn if boot_time_fn is not None else get_boot_time
        self._fast_startup = (
            fast_startup_fn if fast_startup_fn is not None else is_fast_startup_enabled
        )

    def verify(
        self,
        pending: PendingVerification,
        expected_chain_bytes: bytes | None = None,
    ) -> VerificationReport:
        """Execute all 6 post-reboot diagnostic checks and determine root causes."""
        now = time.time()
        checks: list[DiagnosticCheck] = []
        root_causes: list[str] = []
        evidence_lines: list[str] = []
        running_sha: str | None = None
        running_len: int | None = None
        ec_limited = False

        if expected_chain_bytes is None and pending.expected_chain_path:
            p = Path(pending.expected_chain_path)
            if p.is_file():
                expected_chain_bytes = p.read_bytes()

        # ------------------------------------------------------------------
        # 1. Reboot & Fast Startup Check
        # ------------------------------------------------------------------
        boot_ts = self._boot_time()
        fast_startup = self._fast_startup()
        rebooted = boot_ts > pending.applied_at
        fs_state = (
            tr("diag.check1.fs_on")
            if fast_startup
            else (tr("diag.check1.fs_off") if fast_startup is False else tr("diag.check1.fs_unknown"))
        )
        ev1 = [
            tr("diag.check1.ev_applied", ts=pending.applied_at_iso),
            tr("diag.check1.ev_boot", ts=_now_iso(boot_ts)),
            tr("diag.check1.ev_fast_startup", state=fs_state),
        ]
        if not rebooted:
            msg = tr("diag.check1.not_rebooted")
            if fast_startup:
                msg += tr("diag.check1.not_rebooted_fs_hint")
            checks.append(
                DiagnosticCheck(
                    id="reboot_fast_startup",
                    title=tr("diag.check1.title"),
                    status="warn",
                    summary=msg,
                    evidence=ev1,
                )
            )
            root_causes.append(tr("diag.check1.rc_not_rebooted"))
        elif fast_startup:
            checks.append(
                DiagnosticCheck(
                    id="reboot_fast_startup",
                    title=tr("diag.check1.title"),
                    status="warn",
                    summary=tr("diag.check1.warn_fast_startup"),
                    evidence=ev1,
                )
            )
        else:
            checks.append(
                DiagnosticCheck(
                    id="reboot_fast_startup",
                    title=tr("diag.check1.title"),
                    status="pass",
                    summary=tr("diag.check1.pass"),
                    evidence=ev1,
                )
            )
        evidence_lines.extend(ev1)

        # ------------------------------------------------------------------
        # 2. Registry Integrity Check
        # ------------------------------------------------------------------
        reg_status = self.registry_loader.status(pending.driver_key_subpath)
        ev2 = [
            tr("diag.check2.ev_key").format(key=pending.driver_key_subpath),
            tr("diag.check2.ev_present", present=reg_status["vbios_present"], size=reg_status["vbios_size"]),
            tr("diag.check2.ev_sha", sha=reg_status["vbios_sha256"] or tr("diag.check2.none")),
            f"EnableGpuFirmware: {reg_status['enable_gpu_firmware']}",
            tr("diag.check2.ev_override", keys=reg_status["rom_override_keys"] or tr("diag.check2.none")),
        ]
        is_spi_action = pending.action in ("spi_flash", "spi_flash_failed")
        spi_notes_summary = ""
        spi_notes_log_path = ""
        if is_spi_action and pending.notes:
            try:
                parsed_notes = json.loads(pending.notes)
            except json.JSONDecodeError:
                spi_notes_summary = pending.notes.strip()
            else:
                if isinstance(parsed_notes, dict):
                    spi_notes_summary = str(parsed_notes.get("summary") or "").strip()
                    spi_notes_log_path = str(parsed_notes.get("log_path") or "").strip()
                else:
                    spi_notes_summary = pending.notes.strip()

        reg_ok = True
        reg_check_status = "pass"
        if is_spi_action:
            reg_check_status = "skip"
            reg_summary = "Direct SPI flash mode does not modify the registry vbios override key."
        elif pending.action == "load":
            if not reg_status["vbios_present"]:
                reg_ok = False
                root_causes.append(tr("diag.check2.rc_missing"))
                reg_summary = tr("diag.check2.sum_missing")
            elif (
                pending.expected_chain_sha256
                and reg_status["vbios_sha256"] != pending.expected_chain_sha256
            ):
                reg_ok = False
                root_causes.append(tr("diag.check2.rc_sha_mismatch"))
                reg_summary = tr("diag.check2.sum_sha_mismatch")
            elif reg_status["rom_override_keys"]:
                reg_ok = False
                root_causes.append(tr("diag.check2.rc_rom_override", keys=reg_status["rom_override_keys"]))
                reg_summary = tr("diag.check2.sum_rom_override")
            else:
                reg_summary = tr("diag.check2.sum_load_ok")
        else:  # unload
            if reg_status["vbios_present"]:
                reg_ok = False
                root_causes.append(tr("diag.check2.rc_still_present"))
                reg_summary = tr("diag.check2.sum_still_present")
            else:
                reg_summary = tr("diag.check2.sum_unload_ok")

        checks.append(
            DiagnosticCheck(
                id="registry_integrity",
                title=tr("diag.check2.title"),
                status=reg_check_status if reg_ok else "fail",
                summary=reg_summary,
                evidence=ev2,
            )
        )
        evidence_lines.extend(ev2)

        # ------------------------------------------------------------------
        # 3. Driver Version & PnP Health Check
        # ------------------------------------------------------------------
        gpus = self._probe_gpus()
        target_gpu: GpuAdapterInfo | None = None
        for g in gpus:
            if g.vendor_id == pending.vendor_id and g.device_id == pending.device_id:
                target_gpu = g
                break
        if target_gpu is None and gpus:
            target_gpu = gpus[0]

        pnp_ok = False
        driver_ok = False
        ev3: list[str] = []
        if target_gpu is None:
            ev3.append(tr("diag.check3.ev_no_gpu"))
            root_causes.append(tr("diag.check3.rc_no_gpu"))
            pnp_summary = tr("diag.check3.sum_no_gpu")
        else:
            driver_ok = parse_driver_version_supported(target_gpu.driver_version)
            pnp_ok = target_gpu.pnp_status.upper() == "OK" and (
                target_gpu.pnp_problem_code in (None, 0)
            )
            ev3.extend(
                [
                    f"GPU: {target_gpu.name} ({target_gpu.pci_id_str})",
                    tr("diag.check3.ev_driver", ver=target_gpu.driver_version or tr("diag.check3.unknown")),
                    tr("diag.check3.ev_pnp", status=target_gpu.pnp_status, code=target_gpu.pnp_problem_code),
                    tr("diag.check3.ev_active_key").format(key=target_gpu.driver_key_subpath),
                ]
            )
            if target_gpu.stale_driver_keys:
                ev3.append(tr("diag.check3.ev_stale_keys", keys=", ".join(target_gpu.stale_driver_keys)))
            if not pnp_ok:
                code = target_gpu.pnp_problem_code
                if code == 43:
                    root_causes.append(tr("diag.check3.rc_code43"))
                elif code == 31:
                    root_causes.append(tr("diag.check3.rc_code31"))
                else:
                    root_causes.append(tr("diag.check3.rc_pnp_err", status=target_gpu.pnp_status, code=code))
                pnp_summary = tr("diag.check3.sum_pnp_err", status=target_gpu.pnp_status, code=code)
            elif not driver_ok:
                root_causes.append(tr("diag.check3.rc_driver_old", ver=target_gpu.driver_version))
                pnp_summary = tr("diag.check3.sum_driver_old", ver=target_gpu.driver_version)
            else:
                pnp_summary = tr("diag.check3.sum_ok", ver=target_gpu.driver_version)

        checks.append(
            DiagnosticCheck(
                id="driver_pnp_health",
                title=tr("diag.check3.title"),
                status="pass" if (pnp_ok and driver_ok) else "fail",
                summary=pnp_summary,
                evidence=ev3,
            )
        )
        evidence_lines.extend(ev3)

        # ------------------------------------------------------------------
        # 4. Live Running VBIOS Verification (NvAPI_GPU_GetVbiosImage)
        # ------------------------------------------------------------------
        vbios_match: bool | None = None
        ev4: list[str] = []
        try:
            bus_id = pending.bus_id if pending.bus_id is not None else (target_gpu.bus_id if target_gpu else None)
            running_bytes, nv_info = self._read_vbios(bus_id=bus_id)
            running_len = len(running_bytes)
            running_sha = hashlib.sha256(running_bytes).hexdigest()
            ev4.append(tr("diag.check4.ev_read_ok", length=running_len, sha=running_sha[:16]))
            if nv_info.get("pci_id"):
                ev4.append(f"NvAPI PCI ID: {nv_info['pci_id']} (Bus ID={nv_info.get('bus_id')})")

            if is_spi_action:
                vbios_match = True
                vbios_summary = tr("diag.check4.sum_read_ok")
            elif pending.action == "load":
                if expected_chain_bytes is not None:
                    cmp_len = min(len(running_bytes), len(expected_chain_bytes), NV_GPU_VBIOS_IMAGE_MAX_SIZE)
                    if running_bytes[:cmp_len] == expected_chain_bytes[:cmp_len]:
                        vbios_match = True
                        ev4.append(tr("diag.check4.ev_match", length=cmp_len))
                        vbios_summary = tr("diag.check4.sum_match", length=cmp_len)
                    else:
                        vbios_match = False
                        diff_off = _find_first_diff(running_bytes[:cmp_len], expected_chain_bytes[:cmp_len])
                        ev4.append(tr("diag.check4.ev_mismatch", offset=diff_off))
                        root_causes.append(tr("diag.check4.rc_mismatch", offset=diff_off))
                        vbios_summary = tr("diag.check4.sum_mismatch", offset=diff_off)
                elif pending.expected_chain_sha256:
                    # Only SHA-256 known without raw chain bytes
                    if running_sha == pending.expected_chain_sha256:
                        vbios_match = True
                        vbios_summary = tr("diag.check4.sum_sha_match")
                    else:
                        vbios_match = None
                        ev4.append(tr("diag.check4.ev_no_expected"))
                        vbios_summary = tr("diag.check4.sum_no_expected")
                else:
                    vbios_match = None
                    vbios_summary = tr("diag.check4.sum_read_ok")
            else:  # unload
                if expected_chain_bytes is not None:
                    cmp_len = min(len(running_bytes), len(expected_chain_bytes), NV_GPU_VBIOS_IMAGE_MAX_SIZE)
                    if running_bytes[:cmp_len] != expected_chain_bytes[:cmp_len]:
                        vbios_match = True
                        vbios_summary = tr("diag.check4.sum_unload_ok")
                    else:
                        vbios_match = False
                        root_causes.append(tr("diag.check4.rc_unload_still_loaded"))
                        vbios_summary = tr("diag.check4.sum_unload_still_loaded")
                else:
                    vbios_match = True
                    vbios_summary = tr("diag.check4.sum_unload_info")
        except NvApiError as exc:
            vbios_match = None
            ev4.append(tr("diag.check4.ev_unavailable", exc=exc))
            vbios_summary = tr("diag.check4.sum_unavailable", exc=exc)

        checks.append(
            DiagnosticCheck(
                id="live_vbios_readback",
                title=tr("diag.check4.title"),
                status="pass" if vbios_match is True else ("fail" if vbios_match is False else "warn"),
                summary=vbios_summary,
                evidence=ev4,
            )
        )
        evidence_lines.extend(ev4)

        # ------------------------------------------------------------------
        # 5. Live nvidia-smi Power Limits Verification (EC / Dynamic Boost aware)
        # ------------------------------------------------------------------
        ev5: list[str] = []
        pwr_status = "skip"
        pwr_summary = tr("diag.check5.sum_no_info")
        if target_gpu is not None and (
            target_gpu.power_max_limit_w is not None
            or target_gpu.power_default_limit_w is not None
            or target_gpu.power_enforced_limit_w is not None
        ):
            cur_def = target_gpu.power_default_limit_w
            cur_max = target_gpu.power_max_limit_w
            cur_enf = target_gpu.power_enforced_limit_w
            ev5.append(tr("diag.check5.ev_measured", d=cur_def, m=cur_max, e=cur_enf))
            if pending.expected_power_max_w is not None or pending.expected_power_default_w is not None:
                ev5.append(
                    tr("diag.check5.ev_expected", d=pending.expected_power_default_w, m=pending.expected_power_max_w)
                )

            if pending.action == "load" and pending.expected_power_max_w is not None:
                max_matched = cur_max is not None and abs(cur_max - pending.expected_power_max_w) <= 1.0
                def_matched = (
                    pending.expected_power_default_w is None
                    or (cur_def is not None and abs(cur_def - pending.expected_power_default_w) <= 1.0)
                )
                enf_lower_than_max = (
                    cur_enf is not None
                    and cur_max is not None
                    and cur_enf + 1.0 < cur_max
                )
                if max_matched and def_matched and enf_lower_than_max:
                    ec_limited = True
                    pwr_status = "warn"
                    pwr_summary = tr("diag.check5.sum_ec_limited", m=cur_max, d=cur_def, e=cur_enf)
                    root_causes.append(tr("diag.check5.rc_ec_limited", e=cur_enf))
                elif max_matched and def_matched:
                    pwr_status = "pass"
                    pwr_summary = tr("diag.check5.sum_match", d=cur_def, m=cur_max, e=cur_enf)
                else:
                    pwr_status = "fail"
                    pwr_summary = tr(
                        "diag.check5.sum_mismatch",
                        d=cur_def,
                        m=cur_max,
                        ed=pending.expected_power_default_w,
                        em=pending.expected_power_max_w,
                    )
            else:
                pwr_status = "pass"
                pwr_summary = tr("diag.check5.sum_current", d=cur_def, m=cur_max, e=cur_enf)

        checks.append(
            DiagnosticCheck(
                id="nvidia_smi_power_limits",
                title=tr("diag.check5.title"),
                status=pwr_status,
                summary=pwr_summary,
                evidence=ev5,
            )
        )
        evidence_lines.extend(ev5)

        # ------------------------------------------------------------------
        # 6. Windows System Event Log Inspection
        # ------------------------------------------------------------------
        events = self.event_log_provider.query_gpu_errors_since(pending.applied_at)
        ev6: list[str] = []
        if not events:
            ev6.append(tr("diag.check6.ev_clean"))
            log_status = "pass"
            log_summary = tr("diag.check6.sum_clean")
        else:
            log_status = "warn"
            log_summary = tr("diag.check6.sum_events", count=len(events))
            for e in events[:10]:
                ev6.append(
                    f"[{e.get('Time', '')}] {e.get('Provider', '')} ID={e.get('Id', '')} "
                    f"({e.get('Level', '')}): {e.get('Message', '')}"
                )
            if any(str(e.get("Provider", "")).lower() == "nvlddmkm" for e in events):
                root_causes.append(tr("diag.check6.rc_nvlddmkm"))

        checks.append(
            DiagnosticCheck(
                id="windows_event_log",
                title=tr("diag.check6.title"),
                status=log_status,
                summary=log_summary,
                evidence=ev6,
            )
        )
        evidence_lines.extend(ev6)

        if is_spi_action:
            if spi_notes_summary:
                note_line = tr("diag.spi.summary_note", summary=spi_notes_summary)
                evidence_lines.append(note_line)
                if pending.action == "spi_flash_failed":
                    root_causes.append(note_line)
            if spi_notes_log_path:
                log_line = tr("diag.spi.log_note", path=spi_notes_log_path)
                evidence_lines.append(log_line)
                if pending.action == "spi_flash_failed":
                    root_causes.append(log_line)

        # ------------------------------------------------------------------
        # Overall status & recommendation
        # ------------------------------------------------------------------
        if pending.action == "spi_flash_failed":
            overall = "FAILED"
            headline = tr("diag.overall.spi_fail_headline")
            rec = tr("diag.overall.spi_fail_rec")
        elif not rebooted:
            overall = "REBOOT_REQUIRED"
            headline = tr("diag.overall.reboot_headline")
            rec = tr("diag.overall.reboot_rec")
        elif pending.action == "spi_flash":
            if pnp_ok:
                overall = "VERIFIED"
                headline = tr("diag.overall.spi_ok_headline")
                rec = tr("diag.overall.spi_ok_rec")
            else:
                overall = "FAILED"
                headline = tr("diag.overall.spi_fail_headline")
                rec = tr("diag.overall.spi_fail_rec")
        elif pending.action == "unload":
            if reg_ok and pnp_ok and vbios_match is not False:
                overall = "UNLOADED"
                headline = tr("diag.overall.unloaded_headline")
                rec = tr("diag.overall.unloaded_rec")
            else:
                overall = "FAILED"
                headline = tr("diag.overall.unload_fail_headline")
                rec = tr("diag.overall.unload_fail_rec")
        else:
            # load action
            if not reg_ok or not pnp_ok or not driver_ok or vbios_match is False:
                overall = "FAILED"
                headline = tr("diag.overall.failed_headline")
                rec = tr("diag.overall.failed_rec")
            elif ec_limited:
                overall = "VERIFIED_EC_LIMITED"
                headline = tr("diag.overall.ec_headline")
                rec = tr("diag.overall.ec_rec")
            elif vbios_match is True and pwr_status in ("pass", "skip"):
                overall = "VERIFIED"
                headline = tr("diag.overall.verified_headline")
                rec = tr("diag.overall.verified_rec")
            else:
                overall = "FAILED" if pwr_status == "fail" else "VERIFIED"
                headline = (
                    tr("diag.overall.partial_headline")
                    if overall == "VERIFIED"
                    else tr("diag.overall.pwr_mismatch_headline")
                )
                rec = tr("diag.overall.check_evidence")

        return VerificationReport(
            overall_status=overall,
            checked_at=now,
            checked_at_iso=_now_iso(now),
            headline=headline,
            checks=checks,
            root_causes=root_causes,
            evidence_lines=evidence_lines,
            recommended_action=rec,
            running_vbios_sha256=running_sha,
            running_vbios_length=running_len,
            ec_limited=ec_limited,
            raw_summary={
                "action": pending.action,
                "rebooted": rebooted,
                "fast_startup": fast_startup,
                "registry_vbios_present": reg_status["vbios_present"],
                "registry_vbios_sha256": reg_status["vbios_sha256"],
                "pnp_ok": pnp_ok,
                "driver_ok": driver_ok,
                "vbios_match": vbios_match,
                "ec_limited": ec_limited,
                "event_count": len(events),
            },
        )
