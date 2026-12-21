"""Driver-safe official signed-ROM direct SPI flashing and automatic PnP recovery."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import psutil

from .diagnostics import InMemoryRunOnceBackend, RunOnceBackend, save_pending_verification
from .gpu_probe import (
    get_battery_status,
    get_boot_time,
    is_admin,
    is_fast_startup_enabled,
    probe_nvidia_gpus,
)
from .i18n import tr
from .models import GpuAdapterInfo, PendingVerification
from .paths import (
    build_self_launch_command,
    needs_ascii_staging,
    nvflash_subprocess_kwargs,
    stage_input_for_nvflash,
)
from .rom_chain import inspect_rom_universal
from .rom_extractor import ExtractionResult, extract_via_nvflash
from .rom_signature import SignatureAnalysis

_FLASH_LOCK = threading.Lock()
SPI_WATCHDOG_TIMEOUT_S = 180.0
MIN_BATTERY_PCT_FOR_FLASH = 20.0

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

KNOWN_GPU_LOCKING_PROCS: tuple[str, ...] = (
    "msiafterburner.exe",
    "rtss.exe",
    "gpu-z.exe",
    "hwinfo64.exe",
    "hwinfo32.exe",
    "fancontrol.exe",
    "precisionx_x64.exe",
    "evgaprecision.exe",
)

_SUCCESS_KEYWORDS: tuple[str, ...] = (
    "firmware update successful",
    "update successful",
    "image update successful",
)
_SIGNATURE_FAIL_KEYWORDS: tuple[str, ...] = (
    "signature mismatch",
    "invalid signature",
    "certificate check failed",
    "certificate mismatch",
    "signature error",
    "invalid firmware",
    "firmware image verification failed",
    "unsigned",
    "97%",
)
_PCI_MISMATCH_KEYWORDS: tuple[str, ...] = (
    "pci device id mismatch",
    "board id mismatch",
    "subsystem id mismatch",
    "device id mismatch",
    "adapter mismatch",
    "id mismatch",
)
_EEPROM_KEYWORDS: tuple[str, ...] = (
    "write protect",
    "write-protect",
    "eeprom",
    "flash chip busy",
    "device is busy",
    "protected",
)
_DRIVER_UNLOAD_KEYWORDS: tuple[str, ...] = (
    "driver unload",
    "failed to unload",
    "failed to restart driver",
    "display driver",
    "gpu reset failed",
)
_GENERIC_FAIL_KEYWORDS: tuple[str, ...] = (
    "error:",
    "failed",
    "aborting",
    "cannot open",
    "not supported",
)

SubprocessRunner = Callable[[list[str]], subprocess.CompletedProcess[str]]


def _now_iso(ts: float | None = None) -> str:
    t = time.time() if ts is None else ts
    return dt.datetime.fromtimestamp(t, tz=dt.timezone.utc).astimezone().isoformat(timespec="seconds")


def detect_gpu_locking_processes() -> list[str]:
    """Return sorted unique names of running tools known to hold GPU driver handles."""
    target = set(KNOWN_GPU_LOCKING_PROCS)
    found: set[str] = set()
    try:
        for proc in psutil.process_iter(["name"]):
            try:
                name = proc.info.get("name")
                if not name:
                    continue
                low = str(name).lower()
                if low in target:
                    found.add(str(name))
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue
    except OSError:
        return []
    return sorted(found, key=str.lower)


def build_nvflash_official_command(
    nvflash_exe: Path,
    gpu_index: int,
    rom_path: Path,
    *,
    allow_subsys_override: bool = False,
) -> list[str]:
    """Build the official nvflash64 command (optional ``-6`` Subsystem ID override only)."""
    idx = int(gpu_index)
    if idx < 0:
        raise ValueError(f"GPU index must be non-negative: {idx}")
    cmd = [str(nvflash_exe), f"--index={idx}"]
    if allow_subsys_override:
        cmd.append("-6")
    cmd.extend(["--auto", str(rom_path)])
    return cmd


def parse_nvflash_output(output: str, returncode: int) -> tuple[bool, str, str]:
    """Classify nvflash64 output into ``(ok, error_code, localized_summary)``."""
    raw_text = output or ""
    low_full = raw_text.lower()
    # Filter out informational -6 override lines so "Overriding the PCI Subsystem ID mismatch."
    # is never misclassified as a fatal mismatch error.
    filtered = "\n".join(
        ln for ln in raw_text.splitlines() if "overriding" not in ln.lower()
    ).lower()

    if returncode == 0 and any(kw in low_full for kw in _SUCCESS_KEYWORDS) and "error:" not in filtered:
        return True, "update_ok", tr("flash.ok.summary")
    if any(kw in filtered for kw in _SIGNATURE_FAIL_KEYWORDS):
        return False, "signature_mismatch", tr("flash.fail.signature_mismatch")
    if any(kw in filtered for kw in _PCI_MISMATCH_KEYWORDS):
        return False, "pci_mismatch", tr("flash.fail.pci_mismatch")
    if any(kw in filtered for kw in _EEPROM_KEYWORDS):
        return False, "eeprom_protected", tr("flash.fail.eeprom_protected")
    if any(kw in filtered for kw in _DRIVER_UNLOAD_KEYWORDS):
        return False, "driver_unload", tr("flash.fail.driver_unload")
    if returncode == 0 and not any(kw in filtered for kw in _GENERIC_FAIL_KEYWORDS):
        return True, "update_ok", tr("flash.ok.summary")
    return False, "generic_error", tr("flash.fail.generic", code=returncode)


@dataclass(slots=True)
class DriverRecoveryResult:
    """Outcome of attempting automatic PnP display-driver recovery after a failed flash."""

    recovered: bool
    needs_reboot: bool
    steps: list[str] = field(default_factory=list)
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class SpiFlashResult:
    """Outcome and audit artifacts of an official signed-ROM SPI flash transaction."""

    ok: bool
    dry_run: bool
    error_code: str
    summary: str
    log_path: str | None = None
    backup_path: str | None = None
    recovery: DriverRecoveryResult | None = None
    needs_reboot: bool = False
    output_lines: list[str] = field(default_factory=list)
    pending_state_path: str | None = None
    runonce_registered: bool = False

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["recovery"] = self.recovery.to_dict() if self.recovery is not None else None
        return data


def _default_pnputil_runner(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30.0,
        check=False,
        creationflags=_CREATE_NO_WINDOW if os.name == "nt" else 0,
    )


def _check_driver_healthy(probe_fn: Callable[[], Any]) -> bool:
    try:
        result = probe_fn()
    except Exception:
        return False
    if isinstance(result, bool):
        return result
    if isinstance(result, (list, tuple)):
        return any(
            getattr(g, "pnp_status", "").upper() == "OK"
            and getattr(g, "pnp_problem_code", None) in (None, 0)
            for g in result
        )
    return bool(result)


def recover_display_driver(
    pnp_instance_id: str,
    *,
    dry_run: bool = False,
    runner: SubprocessRunner | None = None,
    probe_fn: Callable[[], Any] | None = None,
    poll_timeout_s: float = 15.0,
) -> DriverRecoveryResult:
    """Verify display-driver health and attempt safe ``pnputil`` enable/restart if hung."""
    if dry_run:
        return DriverRecoveryResult(
            recovered=True,
            needs_reboot=False,
            steps=[],
            message=tr("flash.recovery.dry_run"),
        )

    probe = probe_fn if probe_fn is not None else probe_nvidia_gpus
    if _check_driver_healthy(probe):
        return DriverRecoveryResult(
            recovered=True,
            needs_reboot=False,
            steps=[],
            message=tr("flash.recovery.healthy"),
        )

    pnp_id = (pnp_instance_id or "").strip()
    if not pnp_id:
        return DriverRecoveryResult(
            recovered=False,
            needs_reboot=True,
            steps=[],
            message=tr("flash.recovery.no_pnp_id"),
        )

    if runner is None and os.name != "nt":
        return DriverRecoveryResult(
            recovered=False,
            needs_reboot=True,
            steps=[],
            message=tr("flash.recovery.needs_reboot"),
        )

    run_fn = runner if runner is not None else _default_pnputil_runner
    steps: list[str] = []

    try:
        res_enable = run_fn(["pnputil", "/enable-device", pnp_id])
        steps.append(tr("flash.recovery.step_enable", pnp=pnp_id, code=res_enable.returncode))
    except (OSError, subprocess.SubprocessError) as exc:
        steps.append(tr("flash.recovery.step_enable", pnp=pnp_id, code=f"err:{exc}"))

    if _check_driver_healthy(probe):
        return DriverRecoveryResult(
            recovered=True,
            needs_reboot=False,
            steps=steps,
            message=tr("flash.recovery.recovered"),
        )

    try:
        res_restart = run_fn(["pnputil", "/restart-device", pnp_id])
        steps.append(tr("flash.recovery.step_restart", pnp=pnp_id, code=res_restart.returncode))
    except (OSError, subprocess.SubprocessError) as exc:
        steps.append(tr("flash.recovery.step_restart", pnp=pnp_id, code=f"err:{exc}"))

    deadline = time.monotonic() + max(0.0, float(poll_timeout_s))
    while True:
        if _check_driver_healthy(probe):
            return DriverRecoveryResult(
                recovered=True,
                needs_reboot=False,
                steps=steps,
                message=tr("flash.recovery.recovered"),
            )
        if time.monotonic() >= deadline:
            break
        time.sleep(min(0.5, max(0.05, deadline - time.monotonic())))

    return DriverRecoveryResult(
        recovered=False,
        needs_reboot=True,
        steps=steps,
        message=tr("flash.recovery.needs_reboot"),
    )


def execute_official_spi_flash(
    gpu: GpuAdapterInfo,
    rom_path: Path | str,
    rom_bytes: bytes,
    signature: SignatureAnalysis,
    nvflash_exe: Path | str,
    *,
    backups_dir: Path | str,
    state_dir: Path | str,
    runonce_backend: RunOnceBackend | None = None,
    runonce_cmd: str | None = None,
    dry_run: bool = False,
    quiesce_callback: Callable[[], None] | None = None,
    resume_callback: Callable[[], None] | None = None,
    line_callback: Callable[[str], None] | None = None,
    backup_fn: Callable[[GpuAdapterInfo, Path, Path], ExtractionResult] | None = None,
    flash_runner: SubprocessRunner | None = None,
    recovery_runner: SubprocessRunner | None = None,
    probe_fn: Callable[[], Any] | None = None,
    battery_status: dict[str, Any] | None = None,
    watchdog_timeout_s: float = SPI_WATCHDOG_TIMEOUT_S,
    allow_subsys_override: bool = False,
) -> SpiFlashResult:
    """Execute a driver-safe official signed-ROM SPI flash with mandatory backup and logging."""
    state_path = Path(state_dir)
    state_path.mkdir(parents=True, exist_ok=True)
    log_path = state_path / "flash_transaction.log"
    pending_path = state_path / "pending_verification.json"

    if not _FLASH_LOCK.acquire(blocking=False):
        return SpiFlashResult(
            ok=False,
            dry_run=dry_run,
            error_code="flash_in_progress",
            summary=tr("flash.err.flash_in_progress"),
            log_path=str(log_path),
            output_lines=[],
        )

    try:
        return _execute_official_spi_flash_locked(
            gpu,
            rom_path,
            rom_bytes,
            signature,
            nvflash_exe,
            backups_dir=backups_dir,
            state_dir=state_path,
            log_path=log_path,
            pending_path=pending_path,
            runonce_backend=runonce_backend,
            runonce_cmd=runonce_cmd,
            dry_run=dry_run,
            quiesce_callback=quiesce_callback,
            resume_callback=resume_callback,
            line_callback=line_callback,
            backup_fn=backup_fn,
            flash_runner=flash_runner,
            recovery_runner=recovery_runner,
            probe_fn=probe_fn,
            battery_status=battery_status,
            watchdog_timeout_s=watchdog_timeout_s,
            allow_subsys_override=allow_subsys_override,
        )
    finally:
        _FLASH_LOCK.release()


def _execute_official_spi_flash_locked(
    gpu: GpuAdapterInfo,
    rom_path: Path | str,
    rom_bytes: bytes,
    signature: SignatureAnalysis,
    nvflash_exe: Path | str,
    *,
    backups_dir: Path | str,
    state_dir: Path,
    log_path: Path,
    pending_path: Path,
    runonce_backend: RunOnceBackend | None = None,
    runonce_cmd: str | None = None,
    dry_run: bool = False,
    quiesce_callback: Callable[[], None] | None = None,
    resume_callback: Callable[[], None] | None = None,
    line_callback: Callable[[str], None] | None = None,
    backup_fn: Callable[[GpuAdapterInfo, Path, Path], ExtractionResult] | None = None,
    flash_runner: SubprocessRunner | None = None,
    recovery_runner: SubprocessRunner | None = None,
    probe_fn: Callable[[], Any] | None = None,
    battery_status: dict[str, Any] | None = None,
    watchdog_timeout_s: float = SPI_WATCHDOG_TIMEOUT_S,
    allow_subsys_override: bool = False,
) -> SpiFlashResult:
    output_lines: list[str] = []
    backup_path_str: str | None = None
    recovery: DriverRecoveryResult | None = None
    pending_state_str: str | None = None
    runonce_registered = False

    with log_path.open("a", encoding="utf-8", errors="replace") as log_file:
        def _log(msg: str) -> None:
            output_lines.append(msg)
            log_file.write(msg + "\n")
            log_file.flush()
            if line_callback is not None:
                try:
                    line_callback(msg)
                except Exception:
                    pass

        _log(tr("flash.log.header", ts=_now_iso()))

        # 1. Enforce official signed-ROM gate
        if not signature.can_spi_flash:
            summary = tr("flash.err.cannot_flash", status=signature.status)
            _log(summary)
            return SpiFlashResult(
                ok=False,
                dry_run=dry_run,
                error_code="cannot_flash",
                summary=summary,
                log_path=str(log_path),
                output_lines=output_lines,
            )

        # 1b. Hard-block PCI Vendor/Device ID mismatch
        rom_ven = signature.rom_vendor_id
        rom_dev = signature.rom_device_id
        if rom_ven is None or rom_dev is None:
            try:
                insp = inspect_rom_universal(rom_bytes)
                if insp.get("vendor_id") is not None and insp.get("device_id") is not None:
                    rom_ven = int(insp["vendor_id"])
                    rom_dev = int(insp["device_id"])
            except Exception:
                pass
        if (
            rom_ven is not None
            and rom_dev is not None
            and (rom_ven != gpu.vendor_id or rom_dev != gpu.device_id)
        ):
            summary = tr(
                "flash.err.pci_mismatch",
                rom_pci=f"{rom_ven:04x}:{rom_dev:04x}",
                gpu_pci=f"{gpu.vendor_id:04x}:{gpu.device_id:04x}",
            )
            _log(summary)
            return SpiFlashResult(
                ok=False,
                dry_run=dry_run,
                error_code="pci_mismatch",
                summary=summary,
                log_path=str(log_path),
                output_lines=output_lines,
            )

        # 1c. Battery safety guard (hard-block < 20% unplugged on real runs or explicit status)
        batt = battery_status if battery_status is not None else (get_battery_status() if not dry_run else None)
        if isinstance(batt, dict) and batt.get("present") and batt.get("power_plugged") is False:
            pct = batt.get("percent")
            if pct is not None and float(pct) < MIN_BATTERY_PCT_FOR_FLASH:
                summary = tr("flash.err.low_battery", pct=float(pct))
                _log(summary)
                return SpiFlashResult(
                    ok=False,
                    dry_run=dry_run,
                    error_code="low_battery",
                    summary=summary,
                    log_path=str(log_path),
                    output_lines=output_lines,
                )
            if pct is not None:
                _log(tr("flash.log.battery_warn", pct=float(pct)))

        exe_path = Path(nvflash_exe)
        target_rom = Path(rom_path)

        if not dry_run and flash_runner is None and not exe_path.is_file():
            summary = tr("flash.err.nvflash_missing")
            _log(summary)
            return SpiFlashResult(
                ok=False,
                dry_run=False,
                error_code="nvflash_missing",
                summary=summary,
                log_path=str(log_path),
                output_lines=output_lines,
            )

        if not dry_run and flash_runner is None:
            if not target_rom.is_file():
                summary = tr("flash.err.rom_write_missing", path=str(target_rom))
                _log(summary)
                return SpiFlashResult(
                    ok=False,
                    dry_run=False,
                    error_code="rom_missing",
                    summary=summary,
                    log_path=str(log_path),
                    output_lines=output_lines,
                )
            try:
                disk_sha = hashlib.sha256(target_rom.read_bytes()).hexdigest()
                mem_sha = hashlib.sha256(rom_bytes).hexdigest()
            except OSError as exc:
                summary = tr("flash.err.rom_write_missing", path=f"{target_rom} ({exc})")
                _log(summary)
                return SpiFlashResult(
                    ok=False,
                    dry_run=False,
                    error_code="rom_missing",
                    summary=summary,
                    log_path=str(log_path),
                    output_lines=output_lines,
                )
            if disk_sha != mem_sha:
                summary = tr("flash.err.rom_changed_on_disk")
                _log(summary)
                return SpiFlashResult(
                    ok=False,
                    dry_run=False,
                    error_code="rom_changed_on_disk",
                    summary=summary,
                    log_path=str(log_path),
                    output_lines=output_lines,
                )

        # 2. Warn about GPU-locking processes
        locking_procs = detect_gpu_locking_processes()
        if locking_procs:
            _log(tr("flash.log.locking_procs", procs=", ".join(locking_procs)))

        # 3. Require admin and mandatory pre-flash SPI backup on real runs
        if not dry_run:
            if not is_admin():
                summary = tr("flash.err.admin_required")
                _log(summary)
                return SpiFlashResult(
                    ok=False,
                    dry_run=False,
                    error_code="admin_required",
                    summary=summary,
                    log_path=str(log_path),
                    output_lines=output_lines,
                )

            do_backup = backup_fn if backup_fn is not None else extract_via_nvflash
            backup_res = do_backup(gpu, Path(backups_dir), exe_path)
            if not backup_res.ok:
                summary = tr("flash.err.backup_failed", detail=backup_res.message)
                _log(summary)
                return SpiFlashResult(
                    ok=False,
                    dry_run=False,
                    error_code="backup_failed",
                    summary=summary,
                    log_path=str(log_path),
                    output_lines=output_lines,
                )
            backup_path_str = str(backup_res.output_path) if backup_res.output_path is not None else None
            _log(
                tr(
                    "flash.log.backup_ok",
                    path=backup_path_str or "",
                    size=backup_res.size,
                    sha=backup_res.sha256[:16],
                )
            )

        cmd = build_nvflash_official_command(
            exe_path,
            gpu.index,
            target_rom,
            allow_subsys_override=allow_subsys_override,
        )
        _log(tr("flash.log.cmd", cmd=subprocess.list2cmdline(cmd)))

        ok = False
        error_code = "generic_error"
        summary = ""

        if quiesce_callback is not None:
            quiesce_callback()
            _log(tr("flash.log.quiesce"))

        try:
            if dry_run:
                _log(tr("flash.log.dry_run_note"))
                ok = True
                error_code = "dry_run_ok"
                summary = tr("flash.ok.dry_run")
                _log(summary)
            elif flash_runner is not None:
                try:
                    proc = flash_runner(cmd)
                except (OSError, subprocess.SubprocessError) as exc:
                    ok = False
                    error_code = "subprocess_failed"
                    summary = tr("flash.err.subprocess_failed", exc=exc)
                    _log(summary)
                else:
                    combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
                    for line in combined.splitlines():
                        _log(line)
                    ok, error_code, summary = parse_nvflash_output(combined, proc.returncode)
                    _log(summary)
            else:
                collected: list[str] = []
                timed_out = threading.Event()
                try:
                    with stage_input_for_nvflash(target_rom, rom_bytes) as effective_rom:
                        if effective_rom != target_rom or needs_ascii_staging(target_rom):
                            _log(tr("flash.log.staged_ascii", path=str(effective_rom)))
                        effective_cmd = build_nvflash_official_command(
                            exe_path,
                            gpu.index,
                            effective_rom,
                            allow_subsys_override=allow_subsys_override,
                        )
                        proc_obj = subprocess.Popen(
                            effective_cmd,
                            stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT,
                            text=True,
                            encoding="utf-8",
                            errors="replace",
                            bufsize=1,
                            **nvflash_subprocess_kwargs(),
                        )

                        def _on_timeout() -> None:
                            timed_out.set()
                            try:
                                proc_obj.terminate()
                            except OSError:
                                pass

                        watchdog = threading.Timer(max(1.0, float(watchdog_timeout_s)), _on_timeout)
                        watchdog.daemon = True
                        watchdog.start()
                        try:
                            if proc_obj.stdout is not None:
                                for raw_line in proc_obj.stdout:
                                    line = raw_line.rstrip("\r\n")
                                    collected.append(line)
                                    _log(line)
                            rc = proc_obj.wait()
                        finally:
                            watchdog.cancel()
                except (OSError, subprocess.SubprocessError) as exc:
                    ok = False
                    error_code = "subprocess_failed"
                    summary = tr("flash.err.subprocess_failed", exc=exc)
                    _log(summary)
                else:
                    if timed_out.is_set():
                        ok = False
                        error_code = "timeout"
                        summary = tr("flash.err.timeout", secs=int(watchdog_timeout_s))
                        _log(summary)
                    else:
                        ok, error_code, summary = parse_nvflash_output("\n".join(collected), rc)
                        _log(summary)

            if not ok and not dry_run:
                recovery = recover_display_driver(
                    gpu.pnp_instance_id,
                    dry_run=False,
                    runner=recovery_runner,
                    probe_fn=probe_fn,
                )
                for step in recovery.steps:
                    _log(f"[RECOVERY] {step}")
                _log(f"[RECOVERY] {recovery.message}")
        finally:
            if resume_callback is not None:
                try:
                    resume_callback()
                except Exception:
                    pass

    # Persist pending post-reboot verification state atomically
    applied_at = time.time()
    raw_sha = hashlib.sha256(rom_bytes).hexdigest() if rom_bytes else None
    notes_payload = json.dumps(
        {
            "error_code": error_code,
            "summary": summary,
            "log_path": str(log_path),
            "backup_path": backup_path_str,
            "dry_run": dry_run,
        },
        ensure_ascii=False,
    )
    pending = PendingVerification(
        action="spi_flash" if ok else "spi_flash_failed",
        applied_at=applied_at,
        applied_at_iso=_now_iso(applied_at),
        driver_key_subpath=gpu.driver_key_subpath,
        vendor_id=gpu.vendor_id,
        device_id=gpu.device_id,
        bus_id=gpu.bus_id,
        gpu_name=gpu.name,
        driver_version=gpu.driver_version,
        expected_chain_sha256=raw_sha,
        expected_chain_size=len(rom_bytes) if rom_bytes else None,
        source_rom_path=backup_path_str,
        edited_rom_path=str(target_rom),
        baseline_power_default_w=gpu.power_default_limit_w,
        baseline_power_max_w=gpu.power_max_limit_w,
        baseline_power_enforced_w=gpu.power_enforced_limit_w,
        fast_startup_enabled=is_fast_startup_enabled(),
        boot_time_at_apply=get_boot_time(),
        notes=notes_payload,
    )
    saved_pending = save_pending_verification(pending, pending_path)
    pending_state_str = str(saved_pending)

    if runonce_backend is not None and (not dry_run or isinstance(runonce_backend, InMemoryRunOnceBackend)):
        cmd_to_reg = runonce_cmd or build_self_launch_command(["--post-reboot-verify"])
        runonce_backend.register(cmd_to_reg)
        runonce_registered = True

    needs_reboot = (not dry_run) and (ok or bool(recovery is not None and recovery.needs_reboot))
    return SpiFlashResult(
        ok=ok,
        dry_run=dry_run,
        error_code=error_code,
        summary=summary,
        log_path=str(log_path),
        backup_path=backup_path_str,
        recovery=recovery,
        needs_reboot=needs_reboot,
        output_lines=output_lines,
        pending_state_path=pending_state_str,
        runonce_registered=runonce_registered,
    )
