"""Lightweight runtime internationalization (English default, selectable Korean)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Callable

DEFAULT_LANG: str = "en"
SUPPORTED_LANGS: tuple[str, ...] = ("en", "ko")
LANG_LABELS: dict[str, str] = {
    "en": "English",
    "ko": "한국어",
}

from .paths import get_writable_data_dir

_DEFAULT_SETTINGS_PATH: Path = get_writable_data_dir() / "state" / "settings.json"

_current_lang: str = DEFAULT_LANG
_listeners: list[Callable[[str], None]] = []

TRANSLATIONS: dict[str, dict[str, str]] = {
    "en": {
        # ------------------------------------------------------------------
        # ROM chain / payload validation
        # ------------------------------------------------------------------
        "rom_chain.unsupported_vendor": "Unsupported vendor ID: 0x{vendor:04X} (only NVIDIA 0x10DE is supported).",
        "rom_chain.ga100_blocked": "GA100 datacenter GPUs (0x{device:04X}) do not support flashless VBIOS override.",
        "rom_chain.unsupported_device": (
            "Unsupported NVIDIA GPU device ID: 0x{vendor:04X}:0x{device:04X}. "
            "Supported architectures: TU10x/TU11x, GA10x (excluding GA100), AD10x, GB20x."
        ),
        "rom_chain.offset_out_of_range": "Image offset 0x{offset:X} is out of file bounds (0x{size:X}).",
        "rom_chain.invalid_signature": "Invalid image signature at offset 0x{offset:X}: {sig} (expected 55aa or 564e).",
        "rom_chain.pcir_ptr_out_of_range": "PCIR/NPDS pointer (0x{rel:X}) at offset 0x{offset:X} is out of file bounds.",
        "rom_chain.pcir_sig_missing": "PCIR signature not found at offset 0x{pcir:X}: {sig!r}",
        "rom_chain.npds_sig_missing": "NPDS signature not found at offset 0x{pcir:X}: {sig!r}",
        "rom_chain.invalid_pcir_len": "Invalid PCIR length (0x{pcir_len:X}) at offset 0x{pcir:X}.",
        "rom_chain.zero_blocks": "Image block length at offset 0x{offset:X} is 0.",
        "rom_chain.no_legacy_image": (
            "No legacy VBIOS image (code_type=0x00) matching PCI ID 0x{vendor:04X}:0x{device:04X} "
            "with a valid checksum was found."
        ),
        "rom_chain.multiple_legacy_images": (
            "Found {count} matching legacy VBIOS images, which is ambiguous ({offsets}). "
            "Only a single image chain is supported."
        ),
        "rom_chain.cycle_detected": "Circular reference detected in image chain (offset 0x{offset:X}).",
        "rom_chain.image_truncated": "Image end (0x{end:X}) at offset 0x{offset:X} exceeds file size (0x{size:X}).",
        "rom_chain.gsp_limit_exceeded": (
            "Loadable chain size for {family} ({size:,} bytes) exceeds the "
            "GSP buffer limit ({limit:,} bytes, 512 KiB)."
        ),
        "rom_chain.chain_start_nonzero": "Extracted chain start offset is not 0 (0x{offset:X}).",
        "rom_chain.chain_end_mismatch": "Extracted chain end offset (0x{end:X}) does not match payload size (0x{size:X}).",

        # ------------------------------------------------------------------
        # GB20x Object Directory v3 editor
        # ------------------------------------------------------------------
        "editor.diff_length_mismatch": "The two VBIOS buffers being compared have different lengths.",
        "editor.dir_not_found": (
            "GB20x v3 object directory not found. "
            "Supported format: gb20x-object-directory-v3 (Blackwell RTX 50 series VBIOS)."
        ),
        "editor.cat.power_policy": "Power Policy (Object 19)",
        "editor.cat.ocp": "Current/OCP (Object 19)",
        "editor.cat.thermal_policy": "Thermal Policy (Object 27)",
        "editor.field.power_max_w.label": "Board Power Ceiling (TGP Ceiling)",
        "editor.field.power_max_w.desc": (
            "Maximum VBIOS TGP ceiling. On laptops, EC/Dynamic Boost may still cap the enforced limit."
        ),
        "editor.field.power_default_w.label": "Boot Default Board Power (Boot Default TGP)",
        "editor.field.power_default_w.desc": (
            "Default TGP applied when the driver loads. Typically adjusted together with the power ceiling."
        ),
        "editor.field.power_min_w.label": "Board Power Floor (TGP Floor)",
        "editor.field.power_min_w.desc": "Minimum lower bound of the board power policy.",
        "editor.field.notebook_base_tgp_w.label": "Notebook Base TGP (Base TGP)",
        "editor.field.notebook_base_tgp_w.desc": (
            "Baseline TGP to which Dynamic Boost adds extra power. Keep between default and ceiling."
        ),
        "editor.field.notebook_base_tgp_w.warn": "Always consider your laptop VRM, cooling, and AC adapter limits.",
        "editor.field.runtime_power_limit_unlock.label": "Runtime Power Limit Unlock Flag (nvidia-smi -pl)",
        "editor.field.runtime_power_limit_unlock.desc": (
            "Notebook power table header byte 22 state (0xff=locked/0, 0x02=unlocked/1). "
            "Read-only until hardware-verified."
        ),
        "editor.field.nvvdd_output_ocp_rated_ma.label": "NVVDD Output OCP Rated Current (Row 13)",
        "editor.field.nvvdd_output_ocp_rated_ma.desc": "Rated NVVDD output over-current protection limit. Read-only for safety.",
        "editor.field.nvvdd_output_ocp_max_ma.label": "NVVDD Output OCP Max Current (Row 13)",
        "editor.field.nvvdd_output_ocp_max_ma.desc": "Maximum NVVDD output over-current protection limit. Read-only for safety.",
        "editor.field.max_operating_temp_c.label": "Max Operating Temperature (Thermal Policy Entry 0)",
        "editor.field.max_operating_temp_c.desc": (
            "Updates all three temperature words (1/32 °C) in thermal policy entry 0. "
            "Lowering below stock is recommended for safety."
        ),
        "editor.field.max_operating_temp_c.entry2_warn": (
            "This image also has entry 2 ({t0:.0f}/{t1:.0f}/{t2:.0f} °C), "
            "which may throttle first even if entry 0 is raised."
        ),
        "editor.err.no_fields": "No fields specified to modify.",
        "editor.err.invalid_power": "Power value must be a finite positive number: {value}",
        "editor.err.power_uint32_range": "Power value is outside uint32 mW encoding range: {value}W ({mw} mW)",
        "editor.err.power_table_missing": "Object 19 power policy table not found.",
        "editor.err.field_absent": "Field '{key}' does not exist in this VBIOS layout.",
        "editor.err.thermal_table_missing": "Object 27 thermal policy table not found.",
        "editor.err.temp_range": "Max operating temperature must be between 40 and 105 °C: {temp}",
        "editor.warn.temp_raised": (
            "max_operating_temp_c was set higher ({new:.1f} °C) than the original value ({old:.1f} °C)."
        ),
        "editor.err.unsupported_or_ro": "Unsupported or read-only field: {key}",
        "editor.err.min_gt_default": "power_min_w ({pmin:.1f}W) cannot exceed power_default_w ({pdef:.1f}W).",
        "editor.err.default_gt_max": "power_default_w ({pdef:.1f}W) cannot exceed power_max_w ({pmax:.1f}W).",
        "editor.err.base_out_of_range": (
            "notebook_base_tgp_w ({pbase:.1f}W) is outside default ({pdef:.1f}W) to max ({pmax:.1f}W)."
        ),
        "editor.err.integrity_failed": "Post-repair integrity verification failed: {integrity}",
        "editor.err.sidecar_format": "Invalid sidecar JSON format (top-level object must be a dict).",
        "editor.err.sidecar_schema": "Unsupported sidecar schema_version: {ver!r} (expected 1).",

        # ------------------------------------------------------------------
        # NvAPI bridge
        # ------------------------------------------------------------------
        "nvapi.windows_only": "NvAPI is only available on Windows.",
        "nvapi.dll_missing": "nvapi64.dll not found: {path}",
        "nvapi.dll_load_failed": "Failed to load nvapi64.dll ({path}): {exc}",
        "nvapi.query_missing": "nvapi_QueryInterface export not found in nvapi64.dll.",
        "nvapi.init_missing": "Unable to resolve NvAPI_Initialize interface.",
        "nvapi.init_failed": "NvAPI_Initialize failed (status={status}: {msg})",
        "nvapi.no_impl": "NVAPI_NO_IMPLEMENTATION (not supported by this driver/GPU)",
        "nvapi.enum_failed": "Failed to enumerate physical GPUs (status={status}: {msg})",
        "nvapi.enum_missing": "NvAPI physical GPU enumeration interface not found.",
        "nvapi.no_gpu": "No physical NVIDIA GPU found via NvAPI.",
        "nvapi.bus_not_found": "No GPU found for Bus ID {bus_id} (discovered: {found}).",
        "nvapi.get_vbios_missing": "NvAPI_GPU_GetVbiosImage (0xFC13EE11) is not exposed by this driver.",
        "nvapi.get_vbios_failed": "NvAPI_GPU_GetVbiosImage failed (status={status}: {msg})",

        # ------------------------------------------------------------------
        # Registry loader
        # ------------------------------------------------------------------
        "reg.invalid_prev_fw": "Unknown previous EnableGpuFirmware state format: {text!r}",
        "reg.windows_only": "Registry writes are only supported on Windows.",
        "reg.admin_required": "Administrator privileges are required to modify the registry. Please relaunch as Administrator.",
        "reg.empty_chain": "VBIOS chain bytes to load are empty.",
        "reg.readback_mismatch": (
            "vbios registry readback verification failed! Expected SHA-256={expected}..., "
            "actual={actual}... Rollback was attempted."
        ),
        "reg.empty_key_recovery": "Failed to generate emergency recovery files: active driver registry key path is empty.",

        # ------------------------------------------------------------------
        # Reboot manager & runtime PL
        # ------------------------------------------------------------------
        "reboot.dry_run_cmd": "[DRY-RUN] Command to execute: {cmd}",
        "reboot.schedule_windows_only": "Scheduling a reboot is only supported on Windows.",
        "reboot.scheduled": "Windows restart scheduled in {delay} seconds.",
        "reboot.schedule_failed": "Failed to schedule reboot (code={code}): {err}",
        "reboot.cancel_windows_only": "Cancelling a reboot is only supported on Windows.",
        "reboot.cancelled": "Scheduled reboot cancelled.",
        "reboot.cancel_failed": "Failed to cancel reboot (code={code}): {err}",
        "reboot.invalid_power": "Invalid power limit value: {watts}W",
        "reboot.power_set_ok": "Set runtime power limit to {watts:.1f}W.",
        "reboot.power_set_failed": "nvidia-smi -pl failed (code={code})",

        # ------------------------------------------------------------------
        # Diagnostics engine
        # ------------------------------------------------------------------
        "diag.runonce_windows_only": "RunOnce registration is only supported on Windows.",
        "diag.check1.title": "1. Reboot & Fast Startup Check",
        "diag.check1.ev_applied": "Applied at: {ts}",
        "diag.check1.ev_boot": "Last boot time: {ts}",
        "diag.check1.ev_fast_startup": "Fast Startup (HiberbootEnabled): {state}",
        "diag.check1.fs_on": "Enabled (True)",
        "diag.check1.fs_off": "Disabled (False)",
        "diag.check1.fs_unknown": "Unknown",
        "diag.check1.not_rebooted": "Windows has not been restarted since applying the override.",
        "diag.check1.not_rebooted_fs_hint": " (Fast Startup is enabled — use 'Restart', not 'Shut down' and power on.)",
        "diag.check1.rc_not_rebooted": "The system has not rebooted yet, so the driver has not read the new vbios registry value.",
        "diag.check1.warn_fast_startup": (
            "Reboot detected, but Fast Startup is enabled. A regular shutdown/power-on may skip loading the override."
        ),
        "diag.check1.pass": "Clean reboot completed after apply and Fast Startup is disabled.",

        "diag.check2.title": "2. Registry Integrity Check",
        "diag.check2.ev_key": "Registry key: HKLM\\{key}",
        "diag.check2.ev_present": "vbios present: {present} (size={size})",
        "diag.check2.ev_sha": "vbios SHA-256: {sha}",
        "diag.check2.none": "none",
        "diag.check2.ev_override": "Residual romOverride keys: {keys}",
        "diag.check2.rc_missing": "The vbios binary value is missing from the registry (deleted or wrong subkey).",
        "diag.check2.sum_missing": "vbios registry value does not exist.",
        "diag.check2.rc_sha_mismatch": "Registry vbios SHA-256 does not match the value written during apply.",
        "diag.check2.sum_sha_mismatch": "vbios SHA-256 mismatch detected.",
        "diag.check2.rc_rom_override": "Conflicting romOverride keys remain: {keys}",
        "diag.check2.sum_rom_override": "Conflicting romOverride keys are present.",
        "diag.check2.sum_load_ok": "Registry vbios value exists and SHA-256 matches.",
        "diag.check2.rc_still_present": "vbios registry value is still present after unload request.",
        "diag.check2.sum_still_present": "vbios value has not been removed yet.",
        "diag.check2.sum_unload_ok": "vbios registry value has been cleanly removed.",

        "diag.check3.title": "3. Driver Version & PnP Health Check",
        "diag.check3.ev_no_gpu": "No active NVIDIA GPU detected.",
        "diag.check3.rc_no_gpu": "GPU device not detected by PnP/nvidia-smi (possible Code 43 or driver crash).",
        "diag.check3.sum_no_gpu": "NVIDIA GPU not found.",
        "diag.check3.ev_driver": "Driver version: {ver} (minimum supported: >= 616.56)",
        "diag.check3.unknown": "Unknown",
        "diag.check3.ev_pnp": "PnP status: {status} (ProblemCode={code})",
        "diag.check3.ev_active_key": "Active driver key: {key}",
        "diag.check3.ev_stale_keys": "Ignored stale keys: {keys}",
        "diag.check3.rc_code43": "Driver reported Code 43. The driver may have rejected the modified VBIOS chain.",
        "diag.check3.rc_code31": "Driver reported Code 31. Unload the override immediately and restart.",
        "diag.check3.rc_pnp_err": "Abnormal PnP device status (Status={status}, ProblemCode={code}).",
        "diag.check3.sum_pnp_err": "PnP device error (Status={status}, Code={code})",
        "diag.check3.rc_driver_old": "Current driver ({ver}) is older than the minimum supported version (616.56+).",
        "diag.check3.sum_driver_old": "Unsupported driver version ({ver} < 616.56)",
        "diag.check3.sum_ok": "Driver {ver} OK / PnP Status=OK",

        "diag.check4.title": "4. Live Running VBIOS Memory Check (NvAPI)",
        "diag.check4.ev_read_ok": "NvAPI readback OK: {length:,} bytes, SHA-256={sha}...",
        "diag.check4.ev_match": "Byte-for-byte match: first {length:,} bytes are 100% identical.",
        "diag.check4.sum_match": "Running VBIOS matches the modified chain ({length:,} bytes).",
        "diag.check4.ev_mismatch": "Byte mismatch! First differing offset: 0x{offset:X} ({offset})",
        "diag.check4.rc_mismatch": (
            "Running GPU memory VBIOS differs from registry vbios (offset 0x{offset:X}). "
            "The driver may have ignored the override or a full restart did not occur."
        ),
        "diag.check4.sum_mismatch": "Running VBIOS differs from expected chain (first diff: 0x{offset:X}).",
        "diag.check4.sum_sha_match": "Running VBIOS SHA-256 matches the expected value.",
        "diag.check4.ev_no_expected": "Expected chain bytes unavailable; skipped 0xFA000 truncated byte comparison.",
        "diag.check4.sum_no_expected": "NvAPI read succeeded, but expected chain file is missing for byte comparison.",
        "diag.check4.sum_read_ok": "Read running VBIOS via NvAPI.",
        "diag.check4.sum_unload_ok": "Override removed; hardware stock VBIOS is running.",
        "diag.check4.rc_unload_still_loaded": "Modified VBIOS is still loaded in memory after unload (restart required).",
        "diag.check4.sum_unload_still_loaded": "Modified VBIOS is still running.",
        "diag.check4.sum_unload_info": "NvAPI read completed (hardware VBIOS state).",
        "diag.check4.ev_unavailable": "NvAPI read unavailable: {exc}",
        "diag.check4.sum_unavailable": "NvAPI VBIOS read failed: {exc}",

        "diag.check5.title": "5. Live Power Limits Check (nvidia-smi / EC Limit)",
        "diag.check5.sum_no_info": "No power limit data available to compare.",
        "diag.check5.ev_measured": "Measured limits: Default={d}W, Max={m}W, Enforced={e}W",
        "diag.check5.ev_expected": "Expected limits: Default={d}W, Max={m}W",
        "diag.check5.sum_ec_limited": (
            "VBIOS limits applied (Max={m}W, Default={d}W), "
            "but laptop EC/Dynamic Boost is capping Enforced limit at {e}W."
        ),
        "diag.check5.rc_ec_limited": (
            "VBIOS override succeeded, but the laptop EC/NVPCF (Dynamic Boost) is capping "
            "the Enforced power limit at {e}W. Check OEM performance mode (Turbo/Performance) and AC adapter."
        ),
        "diag.check5.sum_match": "Expected power limits applied (Default={d}W, Max={m}W, Enforced={e}W).",
        "diag.check5.sum_mismatch": (
            "Measured power limits (Default={d}W, Max={m}W) differ from expected (Default={ed}W, Max={em}W)."
        ),
        "diag.check5.sum_current": "Current power limits: Default={d}W, Max={m}W, Enforced={e}W",

        "diag.check6.title": "6. Windows System Event Log Check (nvlddmkm/Display/nvpcf)",
        "diag.check6.ev_clean": "No nvlddmkm / Display / nvpcf errors or warnings found since apply.",
        "diag.check6.sum_clean": "GPU driver and NVPCF event logs are clean.",
        "diag.check6.sum_events": "Detected {count} nvlddmkm/Display/nvpcf event(s) since apply.",
        "diag.check6.rc_nvlddmkm": "nvlddmkm error events were detected. Check for driver resets (TDR).",

        "diag.overall.reboot_headline": "Restart Required",
        "diag.overall.reboot_rec": "Use Windows 'Restart' (avoid Shut down + power on while Fast Startup is enabled).",
        "diag.overall.unloaded_headline": "Override Removed (Stock VBIOS Active)",
        "diag.overall.unloaded_rec": "The GPU has cleanly returned to its stock hardware VBIOS.",
        "diag.overall.unload_fail_headline": "Unload Verification Failed",
        "diag.overall.unload_fail_rec": (
            "Inspect remaining registry values, run emergency_unload_vbios.bat, and restart Windows."
        ),
        "diag.overall.failed_headline": "VBIOS Override Verification Failed",
        "diag.overall.failed_rec": (
            "Review the root causes below. If issues persist, run 'Restore Stock (Unload)' or "
            "emergency_unload_vbios.bat and restart Windows."
        ),
        "diag.overall.ec_headline": "VBIOS Applied (Laptop EC/Dynamic Boost Limit Detected)",
        "diag.overall.ec_rec": (
            "The flashless VBIOS override is active. To raise the enforced limit, check OEM performance mode "
            "(Turbo/Performance), AC adapter connection, or adjust Base TGP / Default TGP."
        ),
        "diag.overall.verified_headline": "VBIOS Override Verified",
        "diag.overall.verified_rec": "All core verification checks passed. Monitor behavior under load in Live Monitor.",
        "diag.overall.partial_headline": "VBIOS Override Partially Verified",
        "diag.overall.pwr_mismatch_headline": "VBIOS Power Limit Mismatch",
        "diag.overall.check_evidence": "Review the detailed diagnostic evidence lines.",

        # ------------------------------------------------------------------
        # CLI (__main__.py)
        # ------------------------------------------------------------------
        "cli.desc": "NVIDIA VBIOS Studio — Flashless VBIOS editor, loader & verifier",
        "cli.help.status": "Print read-only GPU, registry key, and NvAPI status without launching the GUI.",
        "cli.help.verify": "Open directly to the Post-Reboot Verify tab and show the verification dialog.",
        "cli.help.dry_run": "Run in simulation mode (no real registry, RunOnce, or reboot actions).",
        "cli.help.lang": "Interface language: en (default) or ko.",
        "cli.header": "=== NVIDIA VBIOS Studio Status (Read-Only) ===",
        "cli.meta": "Version: v{ver} | Fast Startup (HiberbootEnabled): {fs}",
        "cli.gpu_hdr": "\n[GPU #{idx}] {name} ({pci}, Family: {family})",
        "cli.driver_line": "  Driver: {ver} (supported={sup}, PnP={pnp}, Problem={code})",
        "cli.active_key": "  Active registry key: HKLM\\{key}",
        "cli.stale_keys": "  Stale/ghost keys (DO NOT WRITE): {keys}",
        "cli.override_line": "  Override: vbios_present={present} (size={size}) | EnableGpuFirmware={fw} (preserved)",
        "cli.power_line": "  Power limits: Default={d}W, Min={mn}W, Max={mx}W, Enforced={enf}W",
        "cli.nvapi_fail": "  NvAPI Readback: FAILED ({err})",
        "cli.admin_line": "  Administrator: {is_admin}",
        "cli.help.gpu": "Target GPU index (default: 0).",
        "cli.help.extract_rom": "Extract the target GPU VBIOS ROM (read-only) to this path and exit.",
        "cli.help.extract_method": "Extraction strategy: auto (default), nvapi, or nvflash.",
        "cli.help.nvflash_path": "Optional path to nvflash64.exe / nvflash.exe for read-only --save extraction.",
        "cli.extract_no_gpu": "No NVIDIA GPU detected (requested index {index}).",
        "cli.extract_ok": "[OK] Extracted ROM via {method}: {path} ({size:,} bytes, SHA-256={sha})",
        "cli.extract_fail": "[ERROR] ROM extraction failed: {msg}",

        # ------------------------------------------------------------------
        # Universal GPU compatibility & extraction
        # ------------------------------------------------------------------
        "rom_chain.legacy_load_unsupported": (
            "{family} ({gen}, 0x{vendor:04X}:0x{device:04X}) supports ROM extraction and inspection, "
            "but flashless Windows registry VBIOS override requires RTX 20-series (Turing) or newer."
        ),
        "rom_chain.future_requires_optin": (
            "{family} ({gen}, 0x{vendor:04X}:0x{device:04X}) is a next-gen NVIDIA GPU. "
            "Extraction and inspection are supported; flashless override requires explicit experimental opt-in."
        ),
        "rom_chain.datacenter_blocked": (
            "{family} ({gen}, 0x{device:04X}) datacenter GPU is blocked from flashless VBIOS override "
            "due to incompatible GSP firmware."
        ),
        "compat.tier.verified": "Verified Support",
        "compat.tier.experimental_future": "Experimental (RTX 60+)",
        "compat.tier.legacy_unsupported": "Extract/Inspect Only",
        "compat.tier.blocked_datacenter": "Blocked (Datacenter)",
        "compat.gen.GM20x": "Maxwell (GTX 900 Series)",
        "compat.gen.GP10x": "Pascal (GTX 10 Series)",
        "compat.gen.GV10x": "Volta",
        "compat.gen.TU10x": "Turing (GTX 16 / RTX 20)",
        "compat.gen.GA100": "Ampere Datacenter (GA100)",
        "compat.gen.GA10x": "Ampere (RTX 30 Series)",
        "compat.gen.AD10x": "Ada Lovelace (RTX 40 Series)",
        "compat.gen.GH100_GB100": "Hopper / Blackwell Datacenter",
        "compat.gen.GB20x": "Blackwell (RTX 50 Series)",
        "compat.gen.FUTURE_NV": "Next-Gen NVIDIA (RTX 60+ / Future)",
        "compat.gen.NVIDIA_OTHER": "Legacy / Other NVIDIA",
        "extract.nvflash_missing": (
            "nvflash64.exe / nvflash.exe was not found. Configure its path in Dashboard or use built-in NvAPI extraction."
        ),
        "extract.nvflash_failed": "nvflash64 read-only --save failed (exit={code}): {detail}",
        "extract.nvflash_empty": "nvflash64 finished, but the output ROM file is missing or empty: {path}",
        "extract.nvflash_ok": "Full SPI ROM extracted (read-only nvflash64 --save): {size:,} bytes.",
        "extract.nvapi_ok_complete": "VBIOS extracted via NvAPI: {size:,} bytes (complete chain).",
        "extract.nvapi_ok_partial": (
            "VBIOS extracted via NvAPI: {size:,} bytes (partial driver shadow copy). "
            "Use 'Extract Full SPI ROM (nvflash64 --save)' for a complete flash dump."
        ),
        "extract.truncation_no_end": (
            "Image chain did not reach a last-image marker (0x80/NPDE); "
            "the driver returned a truncated shadow copy ({size:,} bytes)."
        ),
        "extract.truncation_limit": (
            "Extracted size ({size:,} bytes) equals the NvAPI buffer limit ({limit:,} bytes) "
            "and may be truncated."
        ),
        "extract.method_nvflash": "SPI Full",
        "extract.method_nvapi": "NvAPI",
        "extract.method_nvapi_partial": "NvAPI (Partial)",

        # ------------------------------------------------------------------
        # GUI universal compatibility additions
        # ------------------------------------------------------------------
        "gui.dashboard.gpu_select_lbl": "Target GPU:",
        "gui.dashboard.compat_card": "GPU Generation & Feature Compatibility (GTX 10 → RTX 60+)",
        "gui.dashboard.compat_extract": "ROM Extract",
        "gui.dashboard.compat_inspect": "ROM Inspect",
        "gui.dashboard.compat_edit": "Native Edit",
        "gui.dashboard.compat_load": "Flashless Load",
        "gui.dashboard.compat_yes": "Supported",
        "gui.dashboard.compat_ro": "Read-Only Inspector",
        "gui.dashboard.compat_exp": "Experimental (Opt-In)",
        "gui.dashboard.compat_no": "Unsupported",
        "gui.dashboard.compat_blocked": "Blocked",
        "gui.dashboard.extract_nvapi_btn": "Extract VBIOS (NvAPI — Built-in)",
        "gui.dashboard.extract_spi_btn": "Extract Full SPI ROM (nvflash64 --save)",
        "gui.dashboard.nvflash_path_lbl": "nvflash64 path:",
        "gui.dashboard.nvflash_not_found": "Not detected — click Browse to select nvflash64.exe",
        "gui.dashboard.nvflash_browse_btn": "Browse...",
        "gui.dashboard.nvflash_browse_title": "Select nvflash64.exe / nvflash.exe (Read-Only --save)",
        "gui.dashboard.nvflash_filter": "Executable (*.exe);;All Files (*.*)",
        "gui.dashboard.nvflash_saved": "nvflash64 path configured: {path}",
        "gui.dashboard.extract_fail_title": "ROM Extraction Failed",
        "gui.dashboard.kind_spi": "SPI Full",
        "gui.dashboard.kind_nvapi_partial": "NvAPI (Partial)",
        "gui.dashboard.partial_tip": "Partial driver shadow copy. Use nvflash64 --save for a complete SPI dump.",
        "gui.editor.universal_banner_title": "Universal Read-Only ROM Inspector Mode",
        "gui.editor.universal_banner_body": (
            "Detected {family} ({gen}, PCI {pci}) — native GB20x v3 editing does not apply to this ROM format. "
            "All PCIR/NPDS/NPDE images, BIT VBIOS version, build date, and checksums are displayed below. "
            "You can still send an externally edited ROM to the Safe Apply tab."
        ),
        "gui.editor.universal_card": "Universal ROM Info (GTX 10 → RTX 60+)",
        "gui.editor.universal_images_card": "PCIR / NPDS / NPDE Image Chain & Checksums",
        "gui.editor.uni_hdr_idx": "#",
        "gui.editor.uni_hdr_offset": "Offset",
        "gui.editor.uni_hdr_size": "Size (B)",
        "gui.editor.uni_hdr_sig": "Sig / Type",
        "gui.editor.uni_hdr_pci": "PCI ID",
        "gui.editor.uni_hdr_code": "Code Type",
        "gui.editor.uni_hdr_last": "Last / NPDE",
        "gui.editor.uni_hdr_csum": "Checksum",
        "gui.editor.uni_kv_gen": "Architecture / Family",
        "gui.editor.uni_kv_bit": "BIT Version / Build Date",
        "gui.editor.uni_kv_chain": "Chain Completeness",
        "gui.editor.uni_chain_ok": "Complete (ends at 0x{end:X})",
        "gui.editor.uni_chain_partial": "Incomplete / Partial ({reason})",
        "gui.apply.future_optin_chk": (
            "Enable experimental next-gen GPU override (RTX 60+ / FUTURE_NV — verify with NvAPI after restart)"
        ),
        "gui.apply.pf_chain_future_warn": (
            "Next-gen GPU ({family}, {gen}) detected. Check experimental opt-in above to validate and allow loading."
        ),
        "gui.apply.pf_chain_legacy_info": (
            "{family} ({gen}): ROM extraction and inspection are supported, "
            "but Windows registry VBIOS override requires RTX 20-series (Turing) or newer."
        ),

        # ------------------------------------------------------------------
        # ROM Signature & Integrity Analysis
        # ------------------------------------------------------------------
        "sig.status.verified_official": "Verified Official Signed",
        "sig.status.likely_official_unverified": "Official Structure (Verify with nvflash64)",
        "sig.status.modified_unsigned": "Modified / Unsigned",
        "sig.status.incomplete_shadow": "Incomplete / Shadow Copy",
        "sig.status.invalid_rom": "Invalid / Corrupted ROM",
        "sig.reason.incomplete_chain": "Image chain is incomplete or truncated. Use nvflash64 --save for a full SPI backup.",
        "sig.reason.checksum_invalid": "One or more PCIR/NPDS/NPDE image checksums are non-zero.",
        "sig.reason.gb20x_invalid": "GB20x v3 object directory SHA-384 or checksum integrity check failed.",
        "sig.reason.sidecar_modified": "Matching .rom.json sidecar marks this ROM as modified with unverified/regenerated signature.",
        "sig.reason.nvfw_present": "NVFW firmware container header detected.",
        "sig.reason.cert_markers_present": "NVIDIA BIOS certificate structure markers detected.",
        "sig.reason.cert_markers_missing": "No NVIDIA BIOS certificate markers found; SPI flashing is unsafe.",
        "sig.reason.nvflash_verified": "Read-only nvflash64 --version check passed with no signature errors.",
        "sig.reason.nvflash_sig_fail": "nvflash64 --version reported a signature or certificate failure.",
        "sig.reason.nvflash_other_fail": "nvflash64 --version returned exit={code}; inspect summary before flashing.",
        "sig.reason.no_nvflash_yet": "Configure nvflash64.exe to run final cryptographic header verification before SPI flash.",

        # ------------------------------------------------------------------
        # Official Signed-ROM Direct SPI Flash & Driver Recovery
        # ------------------------------------------------------------------
        "flash.err.cannot_flash": "Direct SPI flash refused: ROM signature status is '{status}' (only official signed ROMs allowed).",
        "flash.err.nvflash_missing": "nvflash64.exe / nvflash.exe not found. Configure its path in Dashboard first.",
        "flash.err.admin_required": "Administrator privileges are required for direct SPI flashing.",
        "flash.err.backup_failed": "Mandatory pre-flash SPI backup failed — aborting BEFORE any write: {detail}",
        "flash.err.rom_write_missing": "Target ROM path does not exist: {path}",
        "flash.err.subprocess_failed": "Failed to execute nvflash64: {exc}",
        "flash.ok.summary": "Official SPI flash completed cleanly (restart recommended).",
        "flash.ok.dry_run": "[DRY-RUN] Simulated official SPI flash succeeded (no hardware write performed).",
        "flash.fail.signature_mismatch": "Signature/certificate rejected by GPU/nvflash64 (typical 97% stop). Flashless Registry Override is required for modified ROMs.",
        "flash.fail.pci_mismatch": (
            "PCI Device ID or Subsystem ID mismatch reported by nvflash64. "
            "If your GPU chip matches and only the Subsystem ID differs on an official signed ROM, "
            "enable the '-6 Allow Subsystem ID Override' checkbox in Apply Mode and retry."
        ),
        "flash.fail.eeprom_protected": "EEPROM is write-protected or busy; no flash changes applied.",
        "flash.fail.driver_unload": "Display driver could not be cleanly unloaded/restarted during flash.",
        "flash.fail.generic": "nvflash64 failed with exit code {code}. Check flash_transaction.log for details.",
        "flash.log.header": "=== NVIDIA VBIOS Studio Official SPI Flash Log ({ts}) ===",
        "flash.log.backup_ok": "[PRE-BACKUP OK] {path} ({size:,} B, SHA-256={sha})",
        "flash.log.quiesce": "[QUIESCE] Paused live GPU telemetry and unloaded NvAPI handles.",
        "flash.log.locking_procs": "[WARNING] GPU-locking processes detected: {procs}",
        "flash.log.cmd": "[CMD] {cmd}",
        "flash.log.dry_run_note": "[DRY-RUN] Skipping real nvflash64 execution and PnP driver recovery.",
        "flash.recovery.healthy": "GPU display driver is healthy (PnP=OK and nvidia-smi responding).",
        "flash.recovery.dry_run": "[DRY-RUN] Would run pnputil /enable-device and /restart-device if GPU driver were unresponsive.",
        "flash.recovery.no_pnp_id": "No PnP Instance ID available for automatic driver recovery; restart Windows manually.",
        "flash.recovery.recovered": "Display driver recovered automatically after PnP enable/restart.",
        "flash.recovery.needs_reboot": "Display driver could not be recovered live. Please restart Windows (full Restart, not Fast Startup shutdown).",
        "flash.recovery.step_enable": "pnputil /enable-device \"{pnp}\" -> exit={code}",
        "flash.recovery.step_restart": "pnputil /restart-device \"{pnp}\" -> exit={code}",

        # ------------------------------------------------------------------
        # Post-reboot diagnostics for official SPI flash
        # ------------------------------------------------------------------
        "diag.overall.spi_ok_headline": "Official SPI Flash Completed & Verified",
        "diag.overall.spi_ok_rec": "The official signed VBIOS is active. Check live power limits and thermals in Live Monitor.",
        "diag.overall.spi_fail_headline": "Official SPI Flash Failed (See Transaction Log)",
        "diag.overall.spi_fail_rec": "Inspect state/flash_transaction.log and the root causes below. Your pre-flash SPI backup is preserved under backups/.",
        "diag.spi.log_note": "Transaction log: {path}",
        "diag.spi.summary_note": "Last flash result: {summary}",

        # ------------------------------------------------------------------
        # GUI: ROM Signature Card, Apply Mode Selector, SPI Flash Dialog
        # ------------------------------------------------------------------
        "gui.apply.sig_card": "ROM Signature & Integrity Analysis",
        "gui.apply.sig_mode_lbl": "Recommended Mode:",
        "gui.apply.sig_rec_both": "Official SPI Flash or Flashless Override",
        "gui.apply.sig_rec_flashless": "Flashless Registry Override Only (Modified/Unsigned)",
        "gui.apply.sig_rec_blocked": "Blocked (Incomplete or Corrupted ROM)",
        "gui.apply.sig_verify_btn": "Verify with nvflash64 (--version)",
        "gui.apply.sig_no_nvflash_msg": "nvflash64.exe is not configured. Select it on the Dashboard tab first.",
        "gui.apply.sig_no_rom_msg": "Load a ROM file first before verifying its signature.",
        "gui.apply.mode_card": "Apply Mode",
        "gui.apply.mode_flashless": "Flashless Registry Override (Safe — 0% Brick Risk, Modified & Official ROMs)",
        "gui.apply.mode_spi": "Official Signed-ROM Direct SPI Flash (nvflash64 — Official Signed ROMs Only)",
        "gui.apply.mode_spi_disabled_reason": "Disabled: {reason}",
        "gui.apply.spi_run_btn": "Flash Official Signed ROM (nvflash64)",
        "gui.apply.spi_locking_warn": "Detected running GPU-monitoring/OC tools: {procs}. Close them before flashing to avoid driver hangs.",
        "gui.apply.spi_running": "Flashing official ROM (software-rendered UI stays responsive if driver blanks)...",
        "gui.apply.spi_done_ok": "Official SPI flash finished! Review log and restart if prompted.",
        "gui.apply.spi_done_fail": "Official SPI flash failed: {summary}",
        "gui.apply.spi_no_nvflash_title": "nvflash64 Required",
        "gui.apply.spi_no_nvflash_msg": "Please configure nvflash64.exe on the Dashboard tab before using Official SPI Flash.",
        "gui.apply.spi_blocked_title": "SPI Flash Blocked",
        "gui.apply.spi_fail_title": "Official SPI Flash Failed",
        "gui.apply.spi_blocked_msg": "This ROM is not an intact officially signed NVIDIA VBIOS ({status}).\nUse 'Flashless Registry Override' instead for modified ROMs.",
        "gui.dialog.spi.window_title": "Confirm Official Signed-ROM SPI Flash — NVIDIA VBIOS Studio",
        "gui.dialog.spi.title": "Direct SPI Flash Confirmation (nvflash64 Official Mode)",
        "gui.dialog.spi.card": "SPI Flash Target Summary",
        "gui.dialog.spi.kv_gpu": "Target GPU",
        "gui.dialog.spi.kv_nvflash": "nvflash64 Binary",
        "gui.dialog.spi.kv_rom": "Target ROM",
        "gui.dialog.spi.kv_sig": "Signature Status",
        "gui.dialog.spi.kv_cmd": "Command (No Bypass)",
        "gui.dialog.spi.driver_title": "Driver Unresponsiveness Mitigation (4-Layer Protection)",
        "gui.dialog.spi.driver_body": (
            "1. This GUI runs on CPU software rendering so it stays responsive if the display blanks.\n"
            "2. Live telemetry will pause and NvAPI handles will be released before flashing.\n"
            "3. A mandatory full SPI backup (--save) runs first; flashing aborts if backup fails.\n"
            "4. If the driver hangs, automatic pnputil recovery runs. Log file:\n"
            "    state/flash_transaction.log"
        ),
        "gui.dialog.spi.locking_title": "Warning: GPU-Locking Applications Running",
        "gui.dialog.spi.locking_body": "Close these tools before continuing to prevent driver deadlocks: {procs}",
        "gui.dialog.spi.chk_card": "Mandatory Safety Checklist (Check all 4 items to enable Flash)",
        "gui.dialog.spi.chk1": "1. I am flashing an intact, officially signed NVIDIA VBIOS matching this GPU.",
        "gui.dialog.spi.chk2": "2. AC power is connected and I will NOT power off the PC during flashing.",
        "gui.dialog.spi.chk3": "3. I understand the screen may temporarily go black while the driver resets.",
        "gui.dialog.spi.chk4": "4. I closed GPU OC/monitoring tools and understand post-flash restart may be needed.",
        "gui.dialog.spi.auto_reboot": "Start restart countdown automatically when flash completes (recommended)",
        "gui.dialog.spi.confirm_btn": "Backup & Flash Official ROM",

        # ------------------------------------------------------------------
        # GUI Common
        # ------------------------------------------------------------------
        "gui.common.unknown": "Unknown",
        "gui.common.undetected": "Not detected",
        "gui.common.unavailable": "Unavailable",
        "gui.common.none": "None",
        "gui.common.waiting": "Pending",
        "gui.common.checking": "Checking...",
        "gui.common.cancel": "Cancel",
        "gui.common.close": "Close",
        "gui.common.load": "Load",
        "gui.common.yes": "Yes",
        "gui.common.no_none": "No (absent)",
        "gui.common.bytes": "bytes",
        "gui.common.na": "N/A",
        "gui.common.dry_run": "DRY-RUN",
        "gui.common.dry_run_sim": "DRY-RUN Simulation",
        "gui.common.rom_filter": "VBIOS ROM Files (*.rom *.bin);;All Files (*.*)",
        "gui.common.rom_save_filter": "VBIOS ROM Files (*.rom);;All Files (*.*)",
        "gui.common.json_filter": "JSON Files (*.json);;All Files (*.*)",
        "gui.common.file_not_found_title": "File Not Found",
        "gui.common.file_not_found_msg": "File not found:\n{path}",
        "gui.common.read_failed_title": "Read Failed",
        "gui.common.save_failed_title": "Save Failed",
        "gui.common.admin_required_title": "Administrator Required",
        "gui.common.unclassified": "Unclassified",
        "gui.common.memory_buffer": "(memory buffer)",
        "gui.common.ver_not_detected": "Version string not detected",

        # ------------------------------------------------------------------
        # GUI Status Meta
        # ------------------------------------------------------------------
        "gui.status.overall.VERIFIED": "Verified (VERIFIED)",
        "gui.status.overall.VERIFIED_EC_LIMITED": "Applied · EC Limited (VERIFIED_EC_LIMITED)",
        "gui.status.overall.REBOOT_REQUIRED": "Reboot Required (REBOOT_REQUIRED)",
        "gui.status.overall.UNLOADED": "Restored (UNLOADED)",
        "gui.status.overall.FAILED": "Verification Failed (FAILED)",
        "gui.status.check.pass": "Pass",
        "gui.status.check.warn": "Warn",
        "gui.status.check.fail": "Fail",
        "gui.status.check.skip": "Skip",
        "gui.status.preflight.pass": "Pass",
        "gui.status.preflight.warn": "Warn",
        "gui.status.preflight.fail": "Block",

        # ------------------------------------------------------------------
        # GUI Main Window & Header
        # ------------------------------------------------------------------
        "gui.window.title": "NVIDIA VBIOS Studio v{ver}",
        "gui.window.title_dry_run": "NVIDIA VBIOS Studio v{ver} [DRY-RUN]",
        "gui.window.app_title": "NVIDIA VBIOS Studio v{ver}",
        "gui.window.app_subtitle": "Flashless Registry VBIOS Editor · Safe Apply · Post-Reboot Verifier",
        "gui.window.lang_tooltip": "Switch interface language immediately without restart",
        "gui.window.hdr_gpu_waiting": "Waiting for GPU probe...",
        "gui.window.hdr_gpu_none": "No NVIDIA GPU Detected",
        "gui.window.hdr_driver_init": "Driver -",
        "gui.window.hdr_driver_none": "No Driver",
        "gui.window.hdr_driver_val": "Driver {ver}",
        "gui.window.hdr_key_init": "Key -",
        "gui.window.hdr_key_none": "No Key",
        "gui.window.hdr_key_unknown": "Key Unknown",
        "gui.window.hdr_key_active": "Active {reg_key}",
        "gui.window.hdr_override_init": "Not Applied",
        "gui.window.hdr_override_on": "Override Applied",
        "gui.window.hdr_override_off": "Stock State",
        "gui.window.status_ready": "Ready — NVIDIA VBIOS Studio v{ver}",
        "gui.window.status_ready_dry_run": "Ready — NVIDIA VBIOS Studio v{ver} [DRY-RUN]",
        "gui.window.status_probe_err": "GPU probe error: {err}",
        "gui.window.status_detected": "Detected: {name} ({pci}) | Driver {drv} | Active key {reg_key}",
        "gui.window.status_no_gpu": "No active NVIDIA GPU detected.",
        "gui.window.status_sent_apply": "Sent edited ROM to Safe Apply tab: {label}",

        "gui.tab.dashboard": "1. Dashboard & Backup",
        "gui.tab.editor": "2. VBIOS Editor",
        "gui.tab.apply": "3. Safe Apply & Rollback",
        "gui.tab.verify": "4. Post-Reboot Verify",
        "gui.tab.monitor": "5. Live Monitor",

        # ------------------------------------------------------------------
        # GUI Dialogs
        # ------------------------------------------------------------------
        "gui.dialog.apply.window_title": "Confirm Safe Apply — NVIDIA VBIOS Studio",
        "gui.dialog.apply.title": "Confirm Registry VBIOS Override",
        "gui.dialog.apply.default_action": "Apply (Load)",
        "gui.dialog.apply.summary_card": "Target Summary",
        "gui.dialog.apply.kv_gpu": "Target GPU",
        "gui.dialog.apply.kv_driver": "Driver Version",
        "gui.dialog.apply.driver_note": "{ver}  (EnableGpuFirmware untouched — default mode preserved)",
        "gui.dialog.apply.kv_active_key": "Active Registry Key",
        "gui.dialog.apply.kv_stale_keys": "Ignored Stale/Ghost Keys",
        "gui.dialog.apply.stale_note": "{keys}  (Do NOT write — automatically excluded)",
        "gui.dialog.apply.kv_action": "Action Type",
        "gui.dialog.apply.kv_chain": "Chain Range / Size",
        "gui.dialog.apply.chain_val": "{range}  /  {size:,} bytes",
        "gui.dialog.apply.kv_sha": "Chain SHA-256",
        "gui.dialog.apply.kv_power": "Power Limits (Before → After)",
        "gui.dialog.apply.ver_warn_title": "⚠ VBIOS Version Mismatch Warning",
        "gui.dialog.apply.ver_warn_msg": (
            "The running GPU VBIOS version ({live}) differs from the loaded ROM version ({rom}).\n"
            "Applying a backup from another device/subsystem may cause driver initialization failure (Code 43). "
            "Verify this backup was extracted from the current GPU before continuing."
        ),
        "gui.dialog.apply.fs_warn_title": "⚠ Windows Fast Startup Warning",
        "gui.dialog.apply.fs_warn_msg": (
            "Windows Fast Startup (HiberbootEnabled=1) is enabled.\n"
            "A regular 'Shut down' + power on does not reinitialize the driver, so overrides will NOT apply or unload.\n"
            "You MUST use 'Restart'."
        ),
        "gui.dialog.apply.info_title": "Driver Compatibility & Reboot Notice",
        "gui.dialog.apply.info_msg": (
            "Applying or unloading takes effect when the driver reloads, so a Windows 'Restart' is required. "
            "This tool NEVER sets EnableGpuFirmware=0x11 and preserves the existing value."
        ),
        "gui.dialog.apply.recovery_title": "Emergency Recovery Path",
        "gui.dialog.apply.recovery_msg": (
            "Before writing to the registry, recovery/emergency_unload_vbios.reg and .bat are generated automatically.\n"
            "If boot issues or Code 43 occur, boot into Windows Safe Mode, run the .bat file as Administrator, and restart."
        ),
        "gui.dialog.apply.checks_card": "Mandatory Safety Checks (check all 4 items to enable Apply)",
        "gui.dialog.apply.chk1": "1. I have safely stored a backup of the original stock VBIOS.",
        "gui.dialog.apply.chk2": "2. I understand the display driver will reinitialize with the new VBIOS on restart.",
        "gui.dialog.apply.chk3": "3. I accept responsibility for laptop thermals, VRM, and AC adapter limits.",
        "gui.dialog.apply.chk4": "4. I know how to use the Safe Mode emergency recovery files (.reg / .bat).",
        "gui.dialog.apply.auto_reboot": "Automatically start reboot countdown after applying (recommended)",
        "gui.dialog.apply.confirm_btn": "Confirm & Run Safe Apply",

        "gui.dialog.unload.window_title": "Confirm Stock VBIOS Restore (Unload)",
        "gui.dialog.unload.title": "Restore Stock VBIOS (Unload Registry Override)",
        "gui.dialog.unload.card": "Unload Target",
        "gui.dialog.unload.kv_gpu": "Target GPU",
        "gui.dialog.unload.kv_key": "Active Registry Key",
        "gui.dialog.unload.kv_action": "Operation",
        "gui.dialog.unload.action_desc": "Remove vbios & romOverride* + restore previous EnableGpuFirmware state",
        "gui.dialog.unload.not_present_info": (
            "Note: No vbios override value was detected on the active registry key (stock state). "
            "You can still clean up any residual romOverride* keys and run verification."
        ),
        "gui.dialog.unload.fs_warn": (
            "Fast Startup is enabled. You MUST use 'Restart' after unloading for changes to take effect."
        ),
        "gui.dialog.unload.confirm_chk": "I confirm removing the VBIOS override from the target registry key above.",
        "gui.dialog.unload.auto_reboot": "Automatically start reboot countdown after unloading (recommended)",
        "gui.dialog.unload.ok_btn": "Unload Override",

        "gui.dialog.reboot.window_title": "Reboot Countdown — NVIDIA VBIOS Studio",
        "gui.dialog.reboot.title": "Waiting to Restart Windows",
        "gui.dialog.reboot.dry_run_badge": "DRY-RUN (no real reboot)",
        "gui.dialog.reboot.desc": (
            "A Windows 'Restart' is required for the driver to load the updated VBIOS override.\n"
            "Save your open work. You can cancel at any time using the button below."
        ),
        "gui.dialog.reboot.countdown": "Restarting in {sec} second(s)...",
        "gui.dialog.reboot.progress_fmt": "%v s left",
        "gui.dialog.reboot.executing": "Issuing restart command...",
        "gui.dialog.reboot.cancel_btn": "Cancel Reboot",
        "gui.dialog.reboot.now_btn": "Restart Now",
        "gui.dialog.reboot.cancelled_dry_run": "Reboot cancelled — {msg}",
        "gui.dialog.reboot.cancelled_user": "User cancelled the reboot countdown.",
        "gui.dialog.reboot.closed_user": "User closed the reboot countdown dialog.",

        "gui.dialog.report.window_title": "Post-Reboot VBIOS Verification Report — NVIDIA VBIOS Studio",
        "gui.dialog.report.banner_title": "Overall Verdict: {label}",
        "gui.dialog.report.banner_msg": "{headline}\nRecommended Action: {rec}",
        "gui.dialog.report.rc_card": "Root Cause Summary",
        "gui.dialog.report.col_check": "Check",
        "gui.dialog.report.col_status": "Status",
        "gui.dialog.report.col_summary": "Summary",
        "gui.dialog.report.rollback_btn": "1-Click Restore Stock",
        "gui.dialog.report.details_btn": "View Details",

        # ------------------------------------------------------------------
        # GUI Tab 1: Dashboard & Backup
        # ------------------------------------------------------------------
        "gui.dashboard.fs_banner_title": "⚠ Fast Startup Warning",
        "gui.dashboard.fs_banner_msg": (
            "Windows Fast Startup (HiberbootEnabled=1) is enabled. A normal 'Shut down' does not reload the driver, "
            "so you MUST use 'Restart' when applying or unloading VBIOS overrides."
        ),
        "gui.dashboard.stale_banner_title": "Stale/Previous Device Registry Keys Detected (Do NOT Write)",
        "gui.dashboard.stale_banner_body": (
            "The following registry keys belong to inactive/previous (Unknown) devices and will NEVER be written to:\n"
            "{lines}\n"
            "Current active target key: HKLM\\{active}"
        ),
        "gui.dashboard.stale_banner_line": "• HKLM\\{reg_key}  (inactive/previous device — do NOT write)",
        "gui.dashboard.gpu_card": "Active GPU Information",
        "gui.dashboard.gpu_searching": "Probing GPU information...",
        "gui.dashboard.gpu_not_found": "No active NVIDIA GPU found",
        "gui.dashboard.driver_checking": "Checking driver",
        "gui.dashboard.driver_supported": "{ver} Supported (>=616.56)",
        "gui.dashboard.driver_unsupported": "{ver} Unsupported (<616.56)",
        "gui.dashboard.kv_pci": "PCI ID / Bus / Family",
        "gui.dashboard.kv_subsys": "Subsystem ID",
        "gui.dashboard.kv_vbios": "Running VBIOS Version",
        "gui.dashboard.kv_driver": "Driver Version",
        "gui.dashboard.kv_active_key": "Active Registry Key",
        "gui.dashboard.kv_stale_keys": "Stale / Ghost Keys",
        "gui.dashboard.active_key_pill": "Active {reg_key}",
        "gui.dashboard.active_key_missing": "No Active Key",
        "gui.dashboard.active_key_fail": "DEVPKEY_Device_Driver lookup failed",
        "gui.dashboard.stale_item": "{reg_key} (inactive/previous — do NOT write)",
        "gui.dashboard.stale_none": "No inactive keys detected",
        "gui.dashboard.sys_card": "System & Override Status",
        "gui.dashboard.kv_override": "Registry Override",
        "gui.dashboard.kv_fw": "EnableGpuFirmware",
        "gui.dashboard.kv_fast_startup": "Windows Fast Startup",
        "gui.dashboard.kv_admin": "Privilege Level",
        "gui.dashboard.fw_detail": "EnableGpuFirmware=0x11 is NEVER used (default mode)",
        "gui.dashboard.fw_preserved": "Preserved ({state})",
        "gui.dashboard.override_on": "Applied ({size:,} B)",
        "gui.dashboard.override_off": "Not Applied (Stock)",
        "gui.dashboard.fs_on": "Enabled (Restart required)",
        "gui.dashboard.fs_off": "Disabled (Recommended)",
        "gui.dashboard.admin_yes": "Administrator",
        "gui.dashboard.admin_no": "Standard User (Read-Only)",
        "gui.dashboard.refresh_btn": "Refresh Status",
        "gui.dashboard.elevate_btn": "Relaunch as Administrator",
        "gui.dashboard.kpi_default": "Default Power",
        "gui.dashboard.kpi_min": "Min Power",
        "gui.dashboard.kpi_max": "Max Power",
        "gui.dashboard.kpi_enforced": "Enforced Limit",
        "gui.dashboard.kpi_temp": "Temperature",
        "gui.dashboard.act_card": "Backup & ROM File Actions",
        "gui.dashboard.extract_btn": "Extract Running GPU VBIOS (NvAPI)",
        "gui.dashboard.open_rom_btn": "Open ROM File",
        "gui.dashboard.open_orig_btn": "Open Workspace orig_backup.rom",
        "gui.dashboard.extract_note": (
            "Tip: Built-in NvAPI quickly reads the running VBIOS from GPU memory (some drivers truncate it). "
            "For a complete SPI flash dump suitable for editing or archival, use 'Extract Full SPI ROM (nvflash64 --save)'."
        ),
        "gui.dashboard.vault_card": "Backup Vault (Originals Protected — backups/ & Workspace References)",
        "gui.dashboard.col_kind": "Type",
        "gui.dashboard.col_file": "Filename",
        "gui.dashboard.col_size": "Size (bytes)",
        "gui.dashboard.col_sha": "SHA-256",
        "gui.dashboard.col_ver": "Embedded VBIOS Version",
        "gui.dashboard.col_action": "Action",
        "gui.dashboard.kind_orig": "Workspace Original",
        "gui.dashboard.kind_edited": "Existing Edited",
        "gui.dashboard.kind_nvapi": "NvAPI Backup",
        "gui.dashboard.ver_mismatch_tip": "Differs from running GPU VBIOS ({live})!",
        "gui.dashboard.vault_refresh_btn": "Refresh List",
        "gui.dashboard.nvapi_fail_title": "NvAPI VBIOS Extraction Failed",
        "gui.dashboard.backup_saved_title": "VBIOS Backup Saved",
        "gui.dashboard.backup_saved_msg": (
            "Successfully saved the VBIOS backup image.\n\n"
            "File: {path}\n"
            "Size: {size:,} bytes\n"
            "Embedded Version: {ver}\n"
            "SHA-256: {sha}\n\n"
            "Note: Keep this original backup safe before making any modifications."
        ),
        "gui.dashboard.status_backup_ok": "VBIOS backup saved: {name} ({size:,} B, SHA-256 {sha}...)",
        "gui.dashboard.open_rom_title": "Select VBIOS ROM File",
        "gui.dashboard.status_rom_loaded": "Loaded ROM: {name} ({size:,} B)",
        "gui.dashboard.status_elevated": "Launched as Administrator. Closing this window...",
        "gui.dashboard.elevate_cancel_title": "Elevation Cancelled",
        "gui.dashboard.elevate_cancel_msg": "Administrator relaunch was cancelled or failed.",

        # ------------------------------------------------------------------
        # GUI Tab 2: VBIOS Editor
        # ------------------------------------------------------------------
        "gui.editor.file_card": "ROM File & Integrity Info",
        "gui.editor.open_btn": "Open ROM",
        "gui.editor.open_edited_btn": "Open Edited Reference (orig_backup-edited.rom)",
        "gui.editor.open_sidecar_btn": "Open Sidecar JSON",
        "gui.editor.no_file": "No ROM file loaded.",
        "gui.editor.kv_file": "File / Size",
        "gui.editor.kv_sha": "SHA-256",
        "gui.editor.kv_format": "Format / PCI ID",
        "gui.editor.kv_ver": "Embedded VBIOS Version",
        "gui.editor.badge_obj_init": "Object SHA-384: -",
        "gui.editor.badge_dir_init": "Directory SHA-384: -",
        "gui.editor.badge_csum_init": "PCIR/NPDS Checksum: -",
        "gui.editor.badge_obj_na": "Object SHA-384: Unsupported",
        "gui.editor.badge_dir_na": "Directory SHA-384: Unsupported",
        "gui.editor.badge_csum_na": "PCIR/NPDS Checksum: Unsupported",
        "gui.editor.badge_obj_ok": "{count} Objects SHA-384 OK",
        "gui.editor.badge_obj_bad": "Object SHA-384 Error: {bad}",
        "gui.editor.badge_dir_ok": "Directory SHA-384 OK",
        "gui.editor.badge_dir_bad": "Directory SHA-384 Error",
        "gui.editor.badge_csum_ok": "PCIR/NPDS Checksum OK",
        "gui.editor.badge_csum_bad": "PCIR/NPDS Checksum Error",
        "gui.editor.sidecar_none": "Sidecar JSON: Not linked",
        "gui.editor.sidecar_auto": "Sidecar JSON auto-linked: {name}",
        "gui.editor.sidecar_manual": "Sidecar linked: {name}  (format={fmt}, changed_bytes={chg}, pci={pci})",
        "gui.editor.sidecar_fail": "Sidecar load failed: {err}",
        "gui.editor.ver_warn_title": "⚠ VBIOS Version Mismatch vs Running GPU",
        "gui.editor.ver_warn_msg": (
            "Loaded ROM version ({rom}) differs from the running GPU VBIOS version ({live}).\n"
            "It may be a backup from another device or subsystem — proceed carefully before applying."
        ),
        "gui.editor.oem_warn_title": "⚠ OEM Safety Limit Warning (+20W Exceeded)",
        "gui.editor.oem_warn_msg": (
            "Max power limit (power_max_w) increased by {diff:+.1f} W over stock (exceeds +20 W).\n"
            "Exceeding laptop VRM, cooling, and AC adapter ratings increases thermal, throttling, and hardware risk."
        ),
        "gui.editor.edit_card": "Editable Parameters",
        "gui.editor.form_placeholder": "Load a ROM file to display editable power and thermal policy fields.",
        "gui.editor.unsupported_msg": "This ROM is not a supported GB20x v3 image for native editing. You can still inspect its chain in the Apply tab.",
        "gui.editor.unsupported_fmt": "Unsupported / Error: {err}",
        "gui.editor.orig_lbl": "Stock: {val:.1f} {unit}",
        "gui.editor.caution_tip": "\nCaution: {warn}",
        "gui.editor.ro_card": "Read-Only Info / Protected Fields",
        "gui.editor.ro_col_field": "Field",
        "gui.editor.ro_col_val": "Current Value",
        "gui.editor.ro_col_desc": "Description",
        "gui.editor.diff_card": "Live Diff Preview (Before → After)",
        "gui.editor.diff_col_field": "Field",
        "gui.editor.diff_col_before": "Stock (Before)",
        "gui.editor.diff_col_after": "Edited (After)",
        "gui.editor.diff_col_delta": "Delta",
        "gui.editor.diff_col_unit": "Unit",
        "gui.editor.reset_btn": "Reset Changes",
        "gui.editor.save_btn": "Save Modified ROM (.rom + .json)",
        "gui.editor.send_apply_btn": "Send to Safe Apply Tab →",
        "gui.editor.open_rom_title": "Open VBIOS ROM to Edit",
        "gui.editor.status_loaded": "Editor loaded: {name} ({fmt})",
        "gui.editor.status_reset": "Reset all pending edits back to stock values.",
        "gui.editor.err_load_first": "Please load a ROM file first.",
        "gui.editor.err_protected": "'{name}' is a protected workspace reference file.\nPlease save under a different filename.",
        "gui.editor.err_protected_title": "Protected Filename",
        "gui.editor.err_validate_title": "Edit Validation Failed",
        "gui.editor.save_rom_title": "Save Modified VBIOS ROM",
        "gui.editor.save_ok_title": "Save Complete",
        "gui.editor.save_ok_msg": "Saved modified ROM and sidecar JSON.\n\nROM: {rom}\nJSON: {json}\nSHA-256: {sha}",
        "gui.editor.status_saved": "Saved: {rom} + {json}",
        "gui.editor.edited_suffix": "{name} (edited)",
        "gui.editor.open_sidecar_title": "Open Sidecar JSON",
        "gui.editor.sidecar_fail_title": "Sidecar Load Failed",
        "gui.editor.sidecar_summary_title": "Sidecar JSON Summary",

        # ------------------------------------------------------------------
        # GUI Tab 3: Safe Apply & Rollback
        # ------------------------------------------------------------------
        "gui.apply.dry_run_title": "DRY-RUN Safe Mode Active",
        "gui.apply.dry_run_msg": (
            "Running in DRY-RUN simulation mode. No real HKLM registry writes, RunOnce entries, or Windows restarts will occur."
        ),
        "gui.apply.target_card": "Target ROM & PCIR/NPDE Image Chain",
        "gui.apply.pick_rom_btn": "Select ROM to Apply",
        "gui.apply.pick_edited_btn": "Load orig_backup-edited.rom",
        "gui.apply.no_target": "No ROM selected (send from Editor or select a file)",
        "gui.apply.kv_target": "Target ROM",
        "gui.apply.kv_ver": "Embedded / Running VBIOS",
        "gui.apply.kv_chain": "PCIR/NPDE Chain Range",
        "gui.apply.kv_sha": "Chain SHA-256",
        "gui.apply.kv_fw_policy": "Firmware Mode Policy",
        "gui.apply.fw_policy_text": "Uses driver 616.56+ default mode — EnableGpuFirmware=0x11 is NEVER set (existing value preserved)",
        "gui.apply.chain_val": "0x{start:X} .. 0x{end:X}  ({length:,} bytes, Family: {family})",
        "gui.apply.chain_fail": "Extraction failed: {err}",
        "gui.apply.ver_pair": "ROM: {rom}  |  Running GPU: {live}",
        "gui.apply.ver_not_detected": "Not detected",
        "gui.apply.pf_card": "7-Point Pre-Flight Safety Checks",
        "gui.apply.pf1_title": "1. Administrator Privileges",
        "gui.apply.pf2_title": "2. Supported Driver Version (>= 616.56)",
        "gui.apply.pf3_title": "3. Active GPU Registry Key Mapping",
        "gui.apply.pf4_title": "4. PCI ID & PCIR/NPDE Chain Check",
        "gui.apply.pf5_title": "5. GB20x Integrity (SHA-384 / Checksums)",
        "gui.apply.pf6_title": "6. Running VBIOS Version Match",
        "gui.apply.pf7_title": "7. Windows Fast Startup",
        "gui.apply.pf_admin_ok": "Running with Administrator privileges.",
        "gui.apply.pf_admin_warn": "Running as standard user.{note}",
        "gui.apply.pf_admin_note_dry": " (simulation allowed in DRY-RUN)",
        "gui.apply.pf_admin_note_real": " (Administrator required for real apply)",
        "gui.apply.pf_admin_rec": "Use 'Relaunch as Administrator' on the Dashboard tab.",
        "gui.apply.pf_drv_none": "Unable to read active GPU information.",
        "gui.apply.pf_drv_ok": "NVIDIA driver {ver} (>= 616.56 supported, EnableGpuFirmware untouched).",
        "gui.apply.pf_drv_fail": "Driver {ver} is older than 616.56 and unsupported.",
        "gui.apply.pf_key_ok": "HKLM\\{reg_key}{stale}",
        "gui.apply.pf_key_stale": " | Ignored stale keys: {keys}",
        "gui.apply.pf_key_fail": "Unable to determine DEVPKEY_Device_Driver key for active PnP device.",
        "gui.apply.pf_chain_none": "No target ROM selected yet.",
        "gui.apply.pf_chain_ok": "Valid single legacy image & chain (0x{start:X}..0x{end:X}, {length:,} B, {family}).",
        "gui.apply.pf_chain_fail": "Failed to extract a valid PCIR/NPDE chain.",
        "gui.apply.pf_integ_none": "No ROM selected.",
        "gui.apply.pf_integ_ok": "{count} objects SHA-384, directory SHA-384, and PCIR/NPDS checksums passed.",
        "gui.apply.pf_integ_fail": "Integrity error: bad_objects={bad}, dir_sha={dir_ok}",
        "gui.apply.pf_integ_warn": "Not a GB20x v3 layout or cannot verify: {err}",
        "gui.apply.pf_ver_none": "No ROM selected.",
        "gui.apply.pf_ver_cant": "Unable to auto-compare version strings (ROM={rom}, Live={live}).",
        "gui.apply.pf_ver_ok": "Running VBIOS ({live}) matches embedded ROM version ({rom}).",
        "gui.apply.pf_ver_warn": "Warning: ROM version ({rom}) ≠ running GPU VBIOS ({live})! May be from another device/subsystem.",
        "gui.apply.pf_fs_on": "Fast Startup (HiberbootEnabled=1) enabled — do NOT shut down; always use 'Restart'.",
        "gui.apply.pf_fs_off": "Fast Startup disabled (recommended).",
        "gui.apply.pf_fs_unknown": "Unable to determine Fast Startup state.",
        "gui.apply.admin_hint_write": "Note: Relaunch as Administrator to perform real registry writes (apply/unload).",
        "gui.apply.admin_hint_block": "Note: Resolve all 'Block' checks above to enable Safe Apply.",
        "gui.apply.act_card": "Apply / Restore / Emergency Recovery Files",
        "gui.apply.apply_btn": "Safe Apply (Registry Override + Reboot)",
        "gui.apply.unload_btn": "Restore Stock VBIOS",
        "gui.apply.recovery_btn": "Generate Safe Mode Recovery (.reg / .bat · Flashless Only)",
        "gui.apply.log_card": "Execution Console",
        "gui.apply.clear_log_btn": "Clear Log",
        "gui.apply.log_placeholder": "Pre-flight validation and apply/restore logs will appear here.",
        "gui.apply.pick_rom_title": "Select VBIOS ROM to Apply",
        "gui.apply.log_rom_loaded": "Loaded target ROM: {label} ({size:,} bytes)",
        "gui.apply.cannot_apply_title": "Cannot Apply",
        "gui.apply.cannot_apply_msg": "Active GPU info and a valid ROM chain are required.",
        "gui.apply.after_pwr_rom_policy": "Per internal ROM policy",
        "gui.apply.log_apply_cancelled": "User cancelled in the apply confirmation dialog.",
        "gui.apply.log_recovery_created": "Emergency recovery files created: {reg}, {bat}",
        "gui.apply.log_pending_saved": "Saved pending verification state: {path}",
        "gui.apply.log_runonce": "RunOnce registered{tag}: {cmd}",
        "gui.apply.log_apply_ok": "Registry apply succeeded{tag}: HKLM\\{reg_key}, size={size:,} B, SHA-256={sha}..., readback={rb}",
        "gui.apply.log_removed_override": "Removed conflicting romOverride keys: {keys}",
        "gui.apply.log_apply_err": "[ERROR] Apply failed: {exc}",
        "gui.apply.apply_fail_title": "Safe Apply Failed",
        "gui.apply.status_applied": "Registry override applied",
        "gui.apply.status_applied_reboot": "Registry override applied — restart required",
        "gui.apply.apply_done_title": "Apply Complete",
        "gui.apply.apply_done_msg": (
            "Registry override apply completed.\n"
            "You MUST use Windows 'Restart' for changes to take effect.\n"
            "(With Fast Startup enabled, Shut down + power on will NOT apply the override.)"
        ),
        "gui.apply.cannot_unload_title": "Cannot Restore",
        "gui.apply.cannot_unload_msg": "Unable to determine active GPU registry key.",
        "gui.apply.unload_admin_msg": "Administrator privileges are required to unload the registry override.",
        "gui.apply.log_unload_cancelled": "User cancelled stock restore (unload).",
        "gui.apply.log_unload_ok": "Override unloaded{tag}: vbios deleted={deleted}, EnableGpuFirmware action={fw_act}",
        "gui.apply.log_unload_pending": "Saved pending_verification.json and registered RunOnce for unload check.",
        "gui.apply.log_unload_err": "[ERROR] Unload failed: {exc}",
        "gui.apply.unload_fail_title": "Stock Restore Failed",
        "gui.apply.status_unloaded": "Stock restore (Unload) complete — restart required",
        "gui.apply.cannot_gen_title": "Cannot Generate",
        "gui.apply.gen_fail_title": "Failed to Generate Recovery Files",
        "gui.apply.log_recovery_manual": "Generated Safe Mode recovery files: {reg} / {bat}",
        "gui.apply.gen_ok_title": "Emergency Recovery Files Created",
        "gui.apply.gen_ok_msg": (
            "Safe Mode emergency recovery scripts were generated:\n\n"
            "• {reg}\n"
            "• {bat}\n\n"
            "If issues occur, boot into Safe Mode, right-click the .bat file → 'Run as administrator', and restart.\n"
            "Open the recovery folder now?"
        ),

        # ------------------------------------------------------------------
        # GUI Tab 4: Post-Reboot Verify
        # ------------------------------------------------------------------
        "gui.verify.overall_init_title": "Overall Verdict: Pending",
        "gui.verify.overall_init_msg": "Verification has not been run yet. Click 'Verify Now' to run diagnostics.",
        "gui.verify.verify_btn": "Verify Now",
        "gui.verify.rollback_btn": "Restore Stock (1-Click Rollback)",
        "gui.verify.export_btn": "Export Diagnostic Report JSON",
        "gui.verify.card1_title": "1. Reboot & Fast Startup Check",
        "gui.verify.card2_title": "2. Registry Override Integrity",
        "gui.verify.card3_title": "3. Driver Version & PnP Health",
        "gui.verify.card4_title": "4. Live Running VBIOS Compare (NvAPI)",
        "gui.verify.card5_title": "5. Live Power Limits (nvidia-smi / EC)",
        "gui.verify.card6_title": "6. Windows System Event Log",
        "gui.verify.card_waiting": "Awaiting verification",
        "gui.verify.card_empty": "No data",
        "gui.verify.pwr_card": "Power Limit Comparison (Before / Expected / After)",
        "gui.verify.pwr_col_item": "Metric",
        "gui.verify.pwr_col_before": "Before",
        "gui.verify.pwr_col_expected": "Expected",
        "gui.verify.pwr_col_after": "Current (After)",
        "gui.verify.rc_card": "Root Cause Analysis & Recommended Action",
        "gui.verify.rc_placeholder": "Root causes and recommended actions will appear after running verification.",
        "gui.verify.rc_hdr_causes": "[Detected Root Causes]",
        "gui.verify.rc_hdr_action": "[Recommended Action]",
        "gui.verify.ev_card": "Detailed Diagnostic Evidence / Event Logs",
        "gui.verify.no_pending_title": "No Pending Verification Record",
        "gui.verify.no_pending_msg": "No state/pending_verification.json found and no active GPU info is available.",
        "gui.verify.readonly_snapshot": "(read-only status check)",
        "gui.verify.diag_err_title": "Diagnostic Execution Error",
        "gui.verify.status_done": "Verification complete: {status} — {headline}",
        "gui.verify.export_title": "Save Diagnostic Report JSON",
        "gui.verify.status_exported": "Diagnostic report saved: {path}",

        # ------------------------------------------------------------------
        # GUI Tab 5: Live Monitor
        # ------------------------------------------------------------------
        "gui.monitor.start_btn": "Start Monitoring",
        "gui.monitor.pause_btn": "Pause Monitoring",
        "gui.monitor.clear_btn": "Clear Charts",
        "gui.monitor.state_paused": "Status: Paused (1s interval)",
        "gui.monitor.state_running": "Status: Collecting live data (1s interval)",
        "gui.monitor.throttle_fmt": "Throttle: {val}",
        "gui.monitor.kpi_pwr": "Power Draw",
        "gui.monitor.kpi_tmp": "Temperature",
        "gui.monitor.kpi_gr": "Core Clock",
        "gui.monitor.kpi_mem": "Memory Clock",
        "gui.monitor.kpi_util": "GPU / VRAM",
        "gui.monitor.kpi_ps": "P-State",
        "gui.monitor.plot_pwr_title": "Power Draw (W) vs Enforced / Max Limits",
        "gui.monitor.plot_temp_title": "GPU Temperature (°C)",
        "gui.monitor.plot_clk_title": "Core / Memory Clocks (MHz)",
        "gui.monitor.plot_x_label": "Samples (last 120s)",
        "gui.monitor.curve_pwr": "Power Draw",
        "gui.monitor.curve_enf": "Enforced",
        "gui.monitor.curve_max": "Max Limit",
        "gui.monitor.curve_temp": "Temp",
        "gui.monitor.curve_gr": "Core Clock",
        "gui.monitor.curve_mem": "Memory Clock",
        "gui.monitor.pl_card": "Runtime Power Limit Control (nvidia-smi -pl)",
        "gui.monitor.pl_target_lbl": "Target Power Limit:",
        "gui.monitor.pl_apply_btn": "Apply Power Limit",
        "gui.monitor.pl_range_waiting": "Allowed range: waiting for GPU info",
        "gui.monitor.pl_range_none": "Allowed range: GPU not detected",
        "gui.monitor.pl_range_fmt": "Allowed range: {lo:.1f} W – {hi:.1f} W (Current Enforced: {enf})",
        "gui.monitor.pl_note": (
            "Note: Changing the runtime power limit requires Administrator privileges and resets on reboot. "
            "On laptops, nvidia-smi -pl may be unsupported or capped by VBIOS/EC policy."
        ),
        "gui.monitor.pl_dry_run_msg": "[DRY-RUN] Not executed: nvidia-smi -i {idx} -pl {watts:.1f}",
        "gui.monitor.pl_admin_msg": "Administrator privileges are required to change the runtime power limit (nvidia-smi -pl).",
        "gui.monitor.pl_status_ok": "Power limit set to {watts:.1f}W",
        "gui.monitor.pl_ok_title": "Power Limit Applied",
        "gui.monitor.pl_fail_title": "Power Limit Failed",

        # Edge-case hardening & compact dialog keys
        "flash.err.low_battery": "SPI flash blocked: Battery is at {pct:.0f}% and AC power is unplugged (minimum 20% required, AC adapter strongly recommended).",
        "flash.err.pci_mismatch": "SPI flash blocked: ROM PCI ID ({rom_pci}) does not match active GPU PCI ID ({gpu_pci}).",
        "flash.err.rom_changed_on_disk": "SPI flash aborted: The ROM file on disk changed after it was loaded into the app. Please reload and re-verify.",
        "flash.err.flash_in_progress": "Another SPI flash operation is already in progress. Please wait for it to finish.",
        "flash.err.timeout": "nvflash64 timed out after {secs}s. DO NOT power off your PC if a flash write may still be active — check logs and reboot cleanly only after confirming disk activity has stopped.",
        "flash.log.battery_warn": "WARNING: Running on battery ({pct:.0f}%). Connect AC power before flashing.",
        "flash.log.staged_ascii": "Path contains non-ASCII characters; staged temporary ASCII copy at {path}.",
        "gui.common.rom_empty": "The selected ROM file is empty (0 bytes).",
        "gui.common.rom_too_large": "The selected ROM file exceeds the 16 MiB safety limit ({size:,} bytes).",
        "gui.common.rom_not_file": "The selected path is not a regular file: {path}",
        "gui.common.power_ac": "AC Power Connected",
        "gui.common.power_desktop": "AC Power (Desktop)",
        "gui.common.power_battery": "Battery {pct:.0f}% (Unplugged)",
        "gui.common.power_battery_low": "Battery {pct:.0f}% — Low! Plug in AC",
        "gui.dashboard.kv_power": "Power Source",
        "gui.apply.mode_spi_pci_mismatch": "ROM PCI ID ({rom_pci}) does not match active GPU ({gpu_pci}).",
        "gui.apply.spi_low_battery_title": "Battery Too Low",
        "gui.apply.spi_battery_warn": "Laptop is on battery power ({pct:.0f}%). Connecting the AC adapter is strongly recommended before flashing.",
        "gui.apply.spi_subsys_warn": "ROM Subsystem ID ({rom_sub}) differs from active GPU ({gpu_sub}). Confirm this official ROM is intended for your exact board.",
        "gui.dialog.apply.compact_note": "EnableGpuFirmware is preserved untouched. Never force 0x11 on drivers >= 616.56.",
        "gui.dialog.spi.battery_title": "Battery Power Warning",
        "gui.dialog.spi.subsys_title": "Subsystem ID Notice",
        "gui.window.flash_close_block_title": "Flash In Progress",
        "gui.window.flash_close_block_msg": "An official SPI flash operation is currently running. Closing the window now could interrupt driver recovery. Please wait until it finishes.",
        "gui.monitor.state_offline": "GPU offline / sleep — retrying telemetry...",
        "gui.apply.spi_subsys_override_chk": "Allow Subsystem ID mismatch (-6, official signed ROM for same GPU chip)",
        "gui.apply.spi_subsys_mismatch_hint": "Detected Subsystem ID difference: ROM {rom_sub} → GPU {gpu_sub}. Check -6 only if this official ROM matches your GPU cooling & power design.",
        "gui.apply.spi_subsys_active_badge": "-6 Subsystem Override",
        "gui.dialog.spi.kv_cmd_subsys": "Command (with -6)",
        "gui.dialog.spi.subsys_active_body": "'-6' Subsystem ID override is enabled (ROM {rom_sub} → GPU {gpu_sub}). Only proceed if this official signed ROM is confirmed compatible with your GPU model and cooling/power design.",
        "gui.dialog.spi.kv_subsys": "Subsystem ID",
        "gui.dialog.spi.next_card": "What Happens Next",
        "gui.dialog.spi.next_body": (
            "• Step 1: Full SPI backup (--save) is written to backups/\n"
            "• Step 2: Official nvflash64 flashes the verified ROM\n"
            "• Step 3: Driver health is verified, then restart if needed"
        ),
        "gui.dialog.apply.next_card": "What Happens Next",
        "gui.dialog.apply.next_body": (
            "• Step 1: Safe Mode recovery (.reg / .bat) is saved first\n"
            "• Step 2: Chain is written to the active HKLM registry key\n"
            "• Step 3: Restart Windows for automatic 6-point verification"
        ),
        "gui.editor.diff_empty": "No changes yet — adjust any parameter above to preview before → after diffs.",
        "gui.monitor.throttle_none": "None (0x0)",
        "tip.apply.spi_subsys_chk": "Adds the official nvflash64 '-6' flag to allow flashing a signed ROM\nwith a different Subsystem ID onto the exact same GPU chip.\nModified/unsigned ROMs and different GPU models remain strictly blocked.",
        "tip.dlg.spi_cmd": "Exact nvflash64 command to run.\nNo signature-bypass flags (-4/-5/--protectoff/--overrideid) are ever added.",

        # New localized labels replacing hardcoded strings
        "gui.verify.pwr_row_default": "Default Power Limit (W)",
        "gui.verify.pwr_row_max": "Max Power Limit (W)",
        "gui.verify.pwr_row_enforced": "Enforced Power Limit (W)",
        "gui.apply.power_pair": "Default {d} / Max {m}",
        "gui.editor.readonly_tag": "{fam} (read-only)",

        # Beginner-friendly 1-second hover tooltips
        "tip.hdr.gpu": "The currently selected NVIDIA graphics card.\nIts PCI ID (e.g. 10de:2d18) uniquely identifies the GPU model.",
        "tip.hdr.driver": "Installed NVIDIA display driver version.\nFlashless VBIOS override requires driver 616.56 or newer.",
        "tip.hdr.regkey": "Active Windows registry folder for your current GPU.\nStale or ghost entries from old hardware are automatically ignored.",
        "tip.hdr.override": "Shows whether a flashless VBIOS override is currently saved\nin Windows Registry for this GPU.",
        "tip.tab.dashboard": "Step 1: Check your GPU status, verify Windows settings,\nand back up your original VBIOS ROM safely.",
        "tip.tab.editor": "Step 2: Edit power and thermal limits on RTX 50 (GB20x) ROMs,\nor inspect any GTX 10 to RTX 60+ ROM read-only.",
        "tip.tab.apply": "Step 3: Run safety checks and apply a ROM via Flashless\nRegistry Override (safe) or Official Signed SPI Flash.",
        "tip.tab.verify": "Step 4: After restarting Windows, verify that the override\nloaded properly and check why if anything was blocked.",
        "tip.tab.monitor": "Step 5: Watch live GPU power, temperature, and clocks\nto confirm how your settings behave in real time.",
        "tip.dash.gpu_select": "Choose which NVIDIA GPU to inspect or modify.\nUseful on laptops with hybrid graphics or multi-GPU PCs.",
        "tip.dash.pci": "Unique hardware identifier (Vendor:Device), bus address,\nand GPU architecture family (e.g. GB20x = RTX 50 series).",
        "tip.dash.subsys": "Board/laptop manufacturer ID (OEM Subsystem ID).\nHelps confirm whether a ROM belongs to your exact laptop model.",
        "tip.dash.vbios": "Version of the VBIOS firmware currently running on your GPU.",
        "tip.dash.driver": "NVIDIA driver version and Windows Device Manager health.\nStatus=OK with Problem=0 means the GPU is working normally.",
        "tip.dash.active_key": "The exact registry path where Windows stores settings\nfor the GPU that is currently plugged in and active.",
        "tip.dash.stale_keys": "Old registry entries left behind by previous GPUs or driver\nupdates. This app NEVER writes to stale keys.",
        "tip.dash.override": "Indicates if a custom VBIOS binary is staged in the registry.\nIt only takes effect after a Windows 'Restart'.",
        "tip.dash.fw": "GSP firmware registry setting.\nThis app leaves your existing value untouched (never forces 0x11).",
        "tip.dash.fast_startup": "Windows Fast Startup hibernates drivers instead of reloading them.\nWhen enabled, always use 'Restart' rather than 'Shut down'.",
        "tip.dash.admin": "Administrator rights are required to write to the registry,\nrun nvflash64, or change power limits with nvidia-smi.",
        "tip.dash.power": "Shows AC adapter or battery charge status.\nFlashing on battery below 20% is blocked to prevent bricking.",
        "tip.dash.refresh": "Re-scan your GPU, driver status, registry keys, and power state.",
        "tip.dash.elevate": "Opens this app with Administrator permission (UAC prompt)\nand automatically closes this standard-user window.",
        "tip.dash.compat_extract": "Whether this GPU supports saving its VBIOS ROM to a file.",
        "tip.dash.compat_inspect": "Whether this app can read and show the ROM's structure\nand checksums (supported from GTX 10 through RTX 60+).",
        "tip.dash.compat_edit": "Native power/temperature editing is currently supported for\nRTX 50 (GB20x) v3 ROMs. Other GPUs open read-only.",
        "tip.dash.compat_load": "Whether Flashless Windows Registry Override is supported\nfor this GPU generation (RTX 20 Turing or newer).",
        "tip.dash.kpi_default": "The baseline power limit the GPU targets when Windows boots.",
        "tip.dash.kpi_min": "The lowest power limit allowed by the VBIOS power policy.",
        "tip.dash.kpi_max": "The highest power ceiling written in the VBIOS.\nOn laptops, firmware/EC may still enforce a lower limit.",
        "tip.dash.kpi_enforced": "The actual power cap currently enforced by the GPU driver\nand laptop Embedded Controller (EC) right now.",
        "tip.dash.kpi_temp": "Current GPU core temperature in degrees Celsius.",
        "tip.dash.extract_nvapi": "Quick built-in backup using NVIDIA's NvAPI (no extra tool).\nNote: Some drivers return a partial shadow copy.",
        "tip.dash.extract_spi": "Recommended full backup using your nvflash64.exe (--save).\nStrictly read-only — it never modifies your GPU.",
        "tip.dash.open_rom": "Open a saved .rom or .bin VBIOS file to inspect or edit it.",
        "tip.dash.nvflash": "Select where your nvflash64.exe is located.\nUsed for full read-only backups and official signed-ROM flashing.",
        "tip.dash.vault": "Lists your protected workspace ROMs and backups in backups/.\nClick 'Load' to open any entry in the Editor tab.",
        "tip.edit.open": "Load a VBIOS ROM file from disk.\nOriginal files are never overwritten directly.",
        "tip.edit.sidecar": "Load a .rom.json change summary generated by this app\nto see exactly which values were modified.",
        "tip.edit.obj_sha": "SHA-384 integrity check for every internal GB20x object.\nAll checks must be OK before applying.",
        "tip.edit.dir_sha": "SHA-384 integrity check for the GB20x directory table.\nAutomatically recalculated when you save edits.",
        "tip.edit.csum": "8-bit ROM checksum for each PCIR/NPDS image header.\nMust equal 0x00 for the GPU driver to accept the ROM.",
        "tip.edit.ro_card": "Protected hardware fields shown for reference only.\nEditing these is locked to prevent unsafe configurations.",
        "tip.edit.diff_card": "Live preview comparing stock values against your changes\nbefore you save or send the ROM to Safe Apply.",
        "tip.edit.reset": "Undo all pending edits and restore the loaded ROM's stock values.",
        "tip.edit.save": "Save your edited ROM along with a .json change log.\nProtected original reference filenames cannot be overwritten.",
        "tip.edit.send_apply": "Send this ROM straight to the Safe Apply tab to run\nsafety checks and apply it without writing to disk first.",
        "tip.apply.target": "The ROM file or edited buffer currently staged for checks.",
        "tip.apply.chain": "The loadable PCIR/NPDE image slice extracted from the full ROM.\nOnly this valid slice is stored for registry override.",
        "tip.apply.fw_policy": "Drivers 616.56+ natively load registry VBIOS overrides.\nForcing EnableGpuFirmware=0x11 can crash GSP mode, so it is blocked.",
        "tip.apply.sig_badge": "Shows whether the ROM carries an intact official NVIDIA signature.\nModified ROMs can only use Flashless Registry Override.",
        "tip.apply.sig_verify": "Runs read-only 'nvflash64 --version' to check the ROM header\nand signature without writing anything to your GPU.",
        "tip.apply.mode_flashless": "Recommended safe mode: stores the ROM in Windows Registry\nand loads it in RAM. Zero brick risk; works for edited ROMs.",
        "tip.apply.mode_spi": "Writes an intact OFFICIAL signed ROM directly to GPU flash\nusing nvflash64 --auto. Blocked for modified/unsigned ROMs.",
        "tip.apply.pf1": "Checks if the app is running as Administrator.",
        "tip.apply.pf2": "Checks if the NVIDIA driver is 616.56 or newer.",
        "tip.apply.pf3": "Confirms the exact active registry key for your GPU\nand verifies old ghost keys are excluded.",
        "tip.apply.pf4": "Validates the ROM PCI ID matches your GPU and confirms\nthe PCIR/NPDE image chain is complete.",
        "tip.apply.pf5": "Checks GB20x v3 object SHA-384 hashes and image checksums.",
        "tip.apply.pf6": "Warns if the ROM version differs from the currently running VBIOS.\nMismatching backups can cause driver Code 43 errors.",
        "tip.apply.pf7": "Checks Windows Fast Startup. When enabled, a normal 'Shut down'\nskips driver reload — always choose 'Restart'.",
        "tip.apply.apply_btn": "Opens the zero-scroll confirmation checklist, creates recovery\nfiles, writes the registry override, and prompts for Restart.",
        "tip.apply.spi_btn": "Opens the SPI flash checklist, backs up your current SPI ROM\nfirst, and runs official nvflash64 --auto with driver protection.",
        "tip.apply.unload_btn": "Removes the registry override so your GPU returns to its\noriginal hardware VBIOS after restarting Windows.",
        "tip.apply.recovery_btn": "Creates Safe Mode recovery files (.reg and .bat) in recovery/.\nRun the .bat in Safe Mode if the screen fails to initialize.",
        "tip.apply.console": "Displays real-time safety checks, nvflash64 output,\nand transaction log messages.",
        "tip.verify.run": "Re-runs all 6 verification checks against the live GPU\nand registry right now.",
        "tip.verify.rollback": "Immediately removes the registry override and prompts to\nrestart back to your stock hardware VBIOS.",
        "tip.verify.export": "Saves the full diagnostic report as a JSON file\nfor troubleshooting or sharing.",
        "tip.verify.card1": "Confirms Windows completed a full Restart after apply\nand notes whether Fast Startup is enabled.",
        "tip.verify.card2": "Verifies the registry vbios entry matches the exact SHA-256\nhash written during Safe Apply.",
        "tip.verify.card3": "Checks the NVIDIA driver version and Windows PnP status\n(detects errors such as Code 43 or Code 31).",
        "tip.verify.card4": "Reads the live VBIOS from GPU memory via NvAPI and compares\nit byte-for-byte with your expected ROM chain.",
        "tip.verify.card5": "Compares expected vs live power limits to detect if\nlaptop EC/Dynamic Boost is capping power.",
        "tip.verify.card6": "Scans Windows Event Logs for GPU driver resets (nvlddmkm,\nDisplay, or nvpcf warnings/errors) after applying.",
        "tip.verify.pwr_table": "Side-by-side comparison of power limits before applying,\nexpected from your ROM, and currently active.",
        "tip.verify.rc": "Plain-language summary of any detected issue and the\nrecommended next step.",
        "tip.verify.ev": "Detailed raw evidence lines from registry, NvAPI,\nnvidia-smi, and Windows Event Logs.",
        "tip.mon.toggle": "Start or pause live 1-second GPU telemetry updates.\nAutomatically pauses when you switch to another tab.",
        "tip.mon.clear": "Clears all recorded chart data and resets KPI readouts.",
        "tip.mon.throttle": "Shows why the GPU may be slowing down right now\n(0x0 = no throttling; non-zero = power/thermal/idle limit).",
        "tip.mon.kpi_pwr": "Live GPU power draw in Watts.",
        "tip.mon.kpi_tmp": "Live GPU core temperature in degrees Celsius.",
        "tip.mon.kpi_gr": "Live GPU core clock frequency in MHz.",
        "tip.mon.kpi_mem": "Live video memory (VRAM) clock frequency in MHz.",
        "tip.mon.kpi_util": "Current GPU core / memory controller utilization (%).",
        "tip.mon.kpi_ps": "Current GPU power state (P0 = max performance, P8 = idle).",
        "tip.mon.plot_pwr": "Plots live power draw against your Enforced and Max limits.",
        "tip.mon.plot_temp": "Plots GPU core temperature over the last 120 seconds.",
        "tip.mon.plot_clk": "Plots GPU core and memory clock speeds over the last 120 seconds.",
        "tip.mon.pl_control": "Temporarily adjusts the GPU power limit via nvidia-smi -pl.\nRequires Admin rights and resets after reboot.",
        "tip.dlg.auto_reboot": "When checked, a cancellable 15-second restart countdown opens\nautomatically once the operation succeeds.",
        "tip.dlg.confirm_apply": "Check all 4 safety boxes on the right to enable this button.",
        "tip.dlg.confirm_spi": "Check all 4 safety boxes on the right to enable backup & flash.",
    },
    "ko": {
        # ------------------------------------------------------------------
        # ROM chain / payload validation
        # ------------------------------------------------------------------
        "rom_chain.unsupported_vendor": "지원되지 않는 벤더 ID입니다: 0x{vendor:04X} (NVIDIA 0x10DE만 지원됩니다).",
        "rom_chain.ga100_blocked": "GA100 데이터센터 GPU(0x{device:04X})는 플래시리스 VBIOS 오버라이드가 지원되지 않습니다.",
        "rom_chain.unsupported_device": (
            "지원 범위를 벗어난 NVIDIA GPU 디바이스 ID입니다: 0x{vendor:04X}:0x{device:04X}. "
            "지원 아키텍처: TU10x/TU11x, GA10x(GA100 제외), AD10x, GB20x."
        ),
        "rom_chain.offset_out_of_range": "이미지 오프셋 0x{offset:X}이 파일 범위(0x{size:X})를 벗어났습니다.",
        "rom_chain.invalid_signature": "오프셋 0x{offset:X}의 이미지 시그니처가 유효하지 않습니다: {sig} (기대값: 55aa 또는 564e).",
        "rom_chain.pcir_ptr_out_of_range": "오프셋 0x{offset:X}의 PCIR/NPDS 포인터(0x{rel:X})가 파일 범위를 벗어났습니다.",
        "rom_chain.pcir_sig_missing": "오프셋 0x{pcir:X}에서 PCIR 시그니처를 찾을 수 없습니다: {sig!r}",
        "rom_chain.npds_sig_missing": "오프셋 0x{pcir:X}에서 NPDS 시그니처를 찾을 수 없습니다: {sig!r}",
        "rom_chain.invalid_pcir_len": "오프셋 0x{pcir:X}의 PCIR 길이(0x{pcir_len:X})가 유효하지 않습니다.",
        "rom_chain.zero_blocks": "오프셋 0x{offset:X}의 이미지 블록 길이가 0입니다.",
        "rom_chain.no_legacy_image": (
            "PCI ID 0x{vendor:04X}:0x{device:04X}와 일치하고 체크섬이 유효한 "
            "레거시 VBIOS 이미지(code_type=0x00)를 찾을 수 없습니다."
        ),
        "rom_chain.multiple_legacy_images": (
            "일치하는 레거시 VBIOS 이미지가 {count}개 발견되어 모호합니다({offsets}). "
            "단일 이미지 체인만 지원됩니다."
        ),
        "rom_chain.cycle_detected": "이미지 체인에서 순환 참조가 감지되었습니다(오프셋 0x{offset:X}).",
        "rom_chain.image_truncated": "오프셋 0x{offset:X}의 이미지 끝(0x{end:X})이 파일 크기(0x{size:X})를 초과합니다.",
        "rom_chain.gsp_limit_exceeded": (
            "{family} 계열의 로드 가능 체인 크기({size:,} 바이트)가 "
            "GSP 버퍼 한도({limit:,} 바이트, 512 KiB)를 초과합니다."
        ),
        "rom_chain.chain_start_nonzero": "추출된 체인의 시작 오프셋이 0이 아닙니다(0x{offset:X}).",
        "rom_chain.chain_end_mismatch": "추출된 체인의 끝 오프셋(0x{end:X})이 페이로드 크기(0x{size:X})와 일치하지 않습니다.",

        # ------------------------------------------------------------------
        # GB20x Object Directory v3 editor
        # ------------------------------------------------------------------
        "editor.diff_length_mismatch": "비교할 두 VBIOS 버퍼의 길이가 일치하지 않습니다.",
        "editor.dir_not_found": (
            "GB20x v3 오브젝트 디렉터리를 찾을 수 없습니다. "
            "지원 포맷: gb20x-object-directory-v3 (Blackwell RTX 50 시리즈 VBIOS)."
        ),
        "editor.cat.power_policy": "전력 정책 (Object 19)",
        "editor.cat.ocp": "전류/OCP (Object 19)",
        "editor.cat.thermal_policy": "열 정책 (Object 27)",
        "editor.field.power_max_w.label": "최대 보드 전력 한도 (TGP Ceiling)",
        "editor.field.power_max_w.desc": (
            "VBIOS TGP 최대 상한값입니다. 노트북에서는 EC/Dynamic Boost에 의해 실제 실행 한도가 제한될 수 있습니다."
        ),
        "editor.field.power_default_w.label": "부팅 기본 전력 (Boot Default TGP)",
        "editor.field.power_default_w.desc": (
            "드라이버 로드 시 적용되는 기본 TGP 값입니다. 최대 한도와 함께 조정할 때 사용합니다."
        ),
        "editor.field.power_min_w.label": "최소 보드 전력 (TGP Floor)",
        "editor.field.power_min_w.desc": "전력 정책의 최소 하한값입니다.",
        "editor.field.notebook_base_tgp_w.label": "노트북 기본 TGP (Base TGP)",
        "editor.field.notebook_base_tgp_w.desc": (
            "Dynamic Boost가 추가 부스트를 더하는 기준 Base TGP입니다. 기본값과 상한값 사이로 유지해야 합니다."
        ),
        "editor.field.notebook_base_tgp_w.warn": "실제 노트북 VRM/쿨링/어댑터 용량을 반드시 고려하세요.",
        "editor.field.runtime_power_limit_unlock.label": "런타임 전력 제한 해제 플래그 (nvidia-smi -pl)",
        "editor.field.runtime_power_limit_unlock.desc": (
            "노트북 파워 테이블 헤더 byte 22 상태(0xff=잠금/0, 0x02=해제/1). 실기 검증 미완료로 읽기 전용으로 표시합니다."
        ),
        "editor.field.nvvdd_output_ocp_rated_ma.label": "NVVDD 출력 OCP 정격 전류 (Row 13)",
        "editor.field.nvvdd_output_ocp_rated_ma.desc": "NVVDD 출력 과전류 보호 정격값입니다. 안전을 위해 읽기 전용으로 표시합니다.",
        "editor.field.nvvdd_output_ocp_max_ma.label": "NVVDD 출력 OCP 최대 전류 (Row 13)",
        "editor.field.nvvdd_output_ocp_max_ma.desc": "NVVDD 출력 과전류 보호 상한값입니다. 안전을 위해 읽기 전용으로 표시합니다.",
        "editor.field.max_operating_temp_c.label": "최대 동작 온도 (Thermal Policy Entry 0)",
        "editor.field.max_operating_temp_c.desc": (
            "열 정책 entry 0의 세 온도 워드(1/32 °C)를 함께 수정합니다. 안전상 출고값 이하로만 낮추는 것을 권장합니다."
        ),
        "editor.field.max_operating_temp_c.entry2_warn": (
            "이 이미지에는 entry 2({t0:.0f}/{t1:.0f}/{t2:.0f} °C)도 존재하므로 "
            "높여도 먼저 제한이 걸릴 수 있습니다."
        ),
        "editor.err.no_fields": "변경할 필드가 지정되지 않았습니다.",
        "editor.err.invalid_power": "전력 값은 유한한 양수여야 합니다: {value}",
        "editor.err.power_uint32_range": "전력 값이 uint32 mW 인코딩 범위를 벗어났습니다: {value}W ({mw} mW)",
        "editor.err.power_table_missing": "Object 19 전력 정책 테이블을 찾을 수 없습니다.",
        "editor.err.field_absent": "현재 VBIOS 레이아웃에서는 '{key}' 필드가 존재하지 않습니다.",
        "editor.err.thermal_table_missing": "Object 27 열 정책 테이블을 찾을 수 없습니다.",
        "editor.err.temp_range": "최대 동작 온도는 40~105 °C 범위여야 합니다: {temp}",
        "editor.warn.temp_raised": (
            "max_operating_temp_c가 기존 값({old:.1f} °C)보다 높게 설정되었습니다({new:.1f} °C)."
        ),
        "editor.err.unsupported_or_ro": "지원되지 않거나 읽기 전용인 필드입니다: {key}",
        "editor.err.min_gt_default": "power_min_w({pmin:.1f}W)는 power_default_w({pdef:.1f}W)보다 클 수 없습니다.",
        "editor.err.default_gt_max": "power_default_w({pdef:.1f}W)는 power_max_w({pmax:.1f}W)보다 클 수 없습니다.",
        "editor.err.base_out_of_range": (
            "notebook_base_tgp_w({pbase:.1f}W)가 기본값({pdef:.1f}W)~최대값({pmax:.1f}W) 범위를 벗어났습니다."
        ),
        "editor.err.integrity_failed": "무결성 복구 후 검증에 실패했습니다: {integrity}",
        "editor.err.sidecar_format": "사이드카 JSON 형식이 올바르지 않습니다(최상위 dict 필요).",
        "editor.err.sidecar_schema": "지원되지 않는 사이드카 schema_version입니다: {ver!r} (기대값: 1).",

        # ------------------------------------------------------------------
        # NvAPI bridge
        # ------------------------------------------------------------------
        "nvapi.windows_only": "NvAPI는 Windows 환경에서만 사용할 수 있습니다.",
        "nvapi.dll_missing": "nvapi64.dll을 찾을 수 없습니다: {path}",
        "nvapi.dll_load_failed": "nvapi64.dll 로드에 실패했습니다({path}): {exc}",
        "nvapi.query_missing": "nvapi64.dll에서 nvapi_QueryInterface 익스포트를 찾을 수 없습니다.",
        "nvapi.init_missing": "NvAPI_Initialize 인터페이스를 해석할 수 없습니다.",
        "nvapi.init_failed": "NvAPI_Initialize 실패 (status={status}: {msg})",
        "nvapi.no_impl": "NVAPI_NO_IMPLEMENTATION (현재 드라이버/GPU에서 지원되지 않음)",
        "nvapi.enum_failed": "물리 GPU 열거 실패 (status={status}: {msg})",
        "nvapi.enum_missing": "NvAPI 물리 GPU 열거 인터페이스를 찾을 수 없습니다.",
        "nvapi.no_gpu": "NvAPI에서 물리 NVIDIA GPU를 찾을 수 없습니다.",
        "nvapi.bus_not_found": "지정한 Bus ID({bus_id})에 해당하는 GPU를 찾을 수 없습니다(검색됨: {found}).",
        "nvapi.get_vbios_missing": "NvAPI_GPU_GetVbiosImage(0xFC13EE11) 인터페이스가 현재 드라이버에서 제공되지 않습니다.",
        "nvapi.get_vbios_failed": "NvAPI_GPU_GetVbiosImage 호출 실패 (status={status}: {msg})",

        # ------------------------------------------------------------------
        # Registry loader
        # ------------------------------------------------------------------
        "reg.invalid_prev_fw": "알 수 없는 이전 EnableGpuFirmware 상태 형식입니다: {text!r}",
        "reg.windows_only": "Windows 환경에서만 레지스트리 쓰기가 가능합니다.",
        "reg.admin_required": "레지스트리 수정에는 관리자 권한이 필요합니다. 앱을 관리자 권한으로 다시 실행하세요.",
        "reg.empty_chain": "로드할 VBIOS 체인 바이트가 비어 있습니다.",
        "reg.readback_mismatch": (
            "vbios 레지스트리 재읽기 검증 실패! 기대 SHA-256={expected}..., "
            "실제={actual}... 롤백을 시도했습니다."
        ),
        "reg.empty_key_recovery": "긴급 복구 파일 생성 실패: 활성 드라이버 레지스트리 키 경로가 비어 있습니다.",

        # ------------------------------------------------------------------
        # Reboot manager & runtime PL
        # ------------------------------------------------------------------
        "reboot.dry_run_cmd": "[DRY-RUN] 실행 예정 명령: {cmd}",
        "reboot.schedule_windows_only": "Windows 환경에서만 재부팅 예약이 지원됩니다.",
        "reboot.scheduled": "{delay}초 후 Windows 다시 시작이 예약되었습니다.",
        "reboot.schedule_failed": "재부팅 예약 실패 (code={code}): {err}",
        "reboot.cancel_windows_only": "Windows 환경에서만 재부팅 취소가 지원됩니다.",
        "reboot.cancelled": "예약된 재부팅이 취소되었습니다.",
        "reboot.cancel_failed": "재부팅 취소 실패 (code={code}): {err}",
        "reboot.invalid_power": "유효하지 않은 전력 한도 값입니다: {watts}W",
        "reboot.power_set_ok": "런타임 전력 한도를 {watts:.1f}W로 설정했습니다.",
        "reboot.power_set_failed": "nvidia-smi -pl 실패 (code={code})",

        # ------------------------------------------------------------------
        # Diagnostics engine
        # ------------------------------------------------------------------
        "diag.runonce_windows_only": "RunOnce 등록은 Windows에서만 지원됩니다.",
        "diag.check1.title": "1. 재부팅 및 빠른 시작(Fast Startup) 확인",
        "diag.check1.ev_applied": "적용 시각: {ts}",
        "diag.check1.ev_boot": "최근 부팅 시각: {ts}",
        "diag.check1.ev_fast_startup": "빠른 시작(HiberbootEnabled): {state}",
        "diag.check1.fs_on": "켜짐(True)",
        "diag.check1.fs_off": "꺼짐(False)",
        "diag.check1.fs_unknown": "확인 불가",
        "diag.check1.not_rebooted": "적용 이후 아직 Windows가 재부팅되지 않았습니다.",
        "diag.check1.not_rebooted_fs_hint": " (빠른 시작이 켜져 있어 '시스템 종료 후 전원 켜기' 대신 반드시 '다시 시작'을 사용하세요.)",
        "diag.check1.rc_not_rebooted": "아직 재부팅되지 않아 드라이버가 새 vbios 레지스트리 값을 읽지 않았습니다.",
        "diag.check1.warn_fast_startup": "재부팅이 확인되었지만 빠른 시작이 켜져 있습니다. 종료 후 부팅 시 오버라이드가 누락될 수 있습니다.",
        "diag.check1.pass": "적용 이후 정상 재부팅이 완료되었고 빠른 시작도 꺼져 있습니다.",

        "diag.check2.title": "2. 레지스트리 무결성 확인",
        "diag.check2.ev_key": "레지스트리 키: HKLM\\{key}",
        "diag.check2.ev_present": "vbios 존재 여부: {present} (size={size})",
        "diag.check2.ev_sha": "vbios SHA-256: {sha}",
        "diag.check2.none": "없음",
        "diag.check2.ev_override": "romOverride 잔여 키: {keys}",
        "diag.check2.rc_missing": "레지스트리에 vbios 바이너리 값이 없습니다(삭제됨 또는 잘못된 하위 키).",
        "diag.check2.sum_missing": "vbios 레지스트리 값이 존재하지 않습니다.",
        "diag.check2.rc_sha_mismatch": "레지스트리의 vbios SHA-256이 적용 당시 기대값과 일치하지 않습니다.",
        "diag.check2.sum_sha_mismatch": "vbios SHA-256 불일치가 감지되었습니다.",
        "diag.check2.rc_rom_override": "충돌 가능한 romOverride 키가 남아 있습니다: {keys}",
        "diag.check2.sum_rom_override": "충돌하는 romOverride 키가 존재합니다.",
        "diag.check2.sum_load_ok": "레지스트리 vbios 값이 정상 존재하며 SHA-256이 일치합니다.",
        "diag.check2.rc_still_present": "언로드 요청 후에도 vbios 레지스트리 값이 여전히 남아 있습니다.",
        "diag.check2.sum_still_present": "vbios 값이 아직 제거되지 않았습니다.",
        "diag.check2.sum_unload_ok": "vbios 레지스트리 값이 정상 제거되었습니다.",

        "diag.check3.title": "3. 드라이버 버전 및 PnP 상태 확인",
        "diag.check3.ev_no_gpu": "활성 NVIDIA GPU가 검색되지 않았습니다.",
        "diag.check3.rc_no_gpu": "GPU 장치가 PnP/nvidia-smi에서 감지되지 않습니다(Code 43/드라이버 충돌 가능).",
        "diag.check3.sum_no_gpu": "NVIDIA GPU를 찾을 수 없습니다.",
        "diag.check3.ev_driver": "드라이버 버전: {ver} (지원 기준: >= 616.56)",
        "diag.check3.unknown": "알 수 없음",
        "diag.check3.ev_pnp": "PnP 상태: {status} (ProblemCode={code})",
        "diag.check3.ev_active_key": "활성 드라이버 키: {key}",
        "diag.check3.ev_stale_keys": "무시된 비활성 키: {keys}",
        "diag.check3.rc_code43": "드라이버 Code 43 오류가 발생했습니다. 수정된 VBIOS 체인을 드라이버가 거부했을 수 있습니다.",
        "diag.check3.rc_code31": "드라이버 Code 31 오류가 발생했습니다. 즉시 언로드 후 재부팅하세요.",
        "diag.check3.rc_pnp_err": "PnP 장치 상태가 비정상입니다(Status={status}, ProblemCode={code}).",
        "diag.check3.sum_pnp_err": "PnP 장치 상태 오류 (Status={status}, Code={code})",
        "diag.check3.rc_driver_old": "현재 드라이버({ver})는 플래시리스 오버라이드 지원 기준(616.56+) 미만입니다.",
        "diag.check3.sum_driver_old": "드라이버 버전 미지원 ({ver} < 616.56)",
        "diag.check3.sum_ok": "드라이버 {ver} 정상 / PnP Status=OK",

        "diag.check4.title": "4. 실행 중인 VBIOS 메모리 검증 (NvAPI)",
        "diag.check4.ev_read_ok": "NvAPI 읽기 성공: {length:,} 바이트, SHA-256={sha}...",
        "diag.check4.ev_match": "바이트 단위 비교 일치: 처음 {length:,} 바이트 100% 동일",
        "diag.check4.sum_match": "실행 중인 VBIOS가 수정된 체인과 완벽히 일치합니다({length:,} 바이트).",
        "diag.check4.ev_mismatch": "바이트 불일치! 최초 차이 오프셋: 0x{offset:X} ({offset})",
        "diag.check4.rc_mismatch": (
            "실행 중인 GPU 메모리 VBIOS가 레지스트리 vbios와 다릅니다(오프셋 0x{offset:X}). "
            "드라이버가 오버라이드를 무시했거나 재부팅이 완전히 수행되지 않았습니다."
        ),
        "diag.check4.sum_mismatch": "실행 중인 VBIOS가 기대 체인과 불일치합니다(최초 차이: 0x{offset:X}).",
        "diag.check4.sum_sha_match": "실행 중인 VBIOS SHA-256이 기대값과 일치합니다.",
        "diag.check4.ev_no_expected": "기대 체인 원본 바이트가 없어 0xFA000 절단 비교를 수행할 수 없습니다.",
        "diag.check4.sum_no_expected": "NvAPI 읽기는 성공했으나 바이트 비교용 기대 체인 파일이 없습니다.",
        "diag.check4.sum_read_ok": "NvAPI로 실행 중인 VBIOS를 읽었습니다.",
        "diag.check4.sum_unload_ok": "수정된 VBIOS 오버라이드가 해제되어 하드웨어 순정 VBIOS가 실행 중입니다.",
        "diag.check4.rc_unload_still_loaded": "언로드 후에도 수정된 VBIOS가 여전히 메모리에 로드되어 있습니다(재부팅 필요).",
        "diag.check4.sum_unload_still_loaded": "수정된 VBIOS가 여전히 실행 중입니다.",
        "diag.check4.sum_unload_info": "NvAPI 읽기 완료 (하드웨어 VBIOS 상태).",
        "diag.check4.ev_unavailable": "NvAPI 읽기 불가: {exc}",
        "diag.check4.sum_unavailable": "NvAPI VBIOS 읽기 실패: {exc}",

        "diag.check5.title": "5. 실시간 전력 한도 검증 (nvidia-smi / EC 제한 분석)",
        "diag.check5.sum_no_info": "비교할 전력 한도 정보가 없습니다.",
        "diag.check5.ev_measured": "실측 전력 한도: Default={d}W, Max={m}W, Enforced={e}W",
        "diag.check5.ev_expected": "기대 전력 한도: Default={d}W, Max={m}W",
        "diag.check5.sum_ec_limited": (
            "VBIOS 한도는 반영되었으나(Max={m}W, Default={d}W), "
            "노트북 EC/Dynamic Boost가 실제 Enforced 한도를 {e}W로 제한 중입니다."
        ),
        "diag.check5.rc_ec_limited": (
            "VBIOS 오버라이드는 성공했지만 노트북 EC/NVPCF(Dynamic Boost)가 "
            "실제 전력 한도(Enforced)를 {e}W로 캡핑하고 있습니다. "
            "OEM 성능 모드(Turbo/Performance) 전환 또는 어댑터 연결을 확인하세요."
        ),
        "diag.check5.sum_match": "기대 전력 한도가 모두 반영되었습니다 (Default={d}W, Max={m}W, Enforced={e}W).",
        "diag.check5.sum_mismatch": (
            "실측 전력 한도(Default={d}W, Max={m}W)가 기대값(Default={ed}W, Max={em}W)과 다릅니다."
        ),
        "diag.check5.sum_current": "현재 전력 한도: Default={d}W, Max={m}W, Enforced={e}W",

        "diag.check6.title": "6. Windows 시스템 이벤트 로그 검사 (nvlddmkm/Display/nvpcf)",
        "diag.check6.ev_clean": "적용 이후 nvlddmkm / Display / nvpcf 오류·경고 이벤트가 발견되지 않았습니다.",
        "diag.check6.sum_clean": "GPU 드라이버 및 NVPCF 이벤트 로그가 깨끗합니다.",
        "diag.check6.sum_events": "적용 이후 nvlddmkm/Display/nvpcf 이벤트 {count}건이 감지되었습니다.",
        "diag.check6.rc_nvlddmkm": "nvlddmkm 오류 이벤트가 감지되었습니다. 드라이버 리셋 여부를 확인하세요.",

        "diag.overall.reboot_headline": "재부팅이 필요합니다",
        "diag.overall.reboot_rec": "Windows '다시 시작'을 실행하세요(빠른 시작 우회를 위해 시스템 종료 후 켜기 금지).",
        "diag.overall.unloaded_headline": "오버라이드 해제 완료 (순정 VBIOS 복귀)",
        "diag.overall.unloaded_rec": "정상적으로 하드웨어 순정 VBIOS로 복귀했습니다.",
        "diag.overall.unload_fail_headline": "오버라이드 해제 확인 실패",
        "diag.overall.unload_fail_rec": "남은 레지스트리 값을 확인하고 비상 복구 스크립트(emergency_unload_vbios.bat)를 실행 후 재부팅하세요.",
        "diag.overall.failed_headline": "VBIOS 오버라이드 검증 실패",
        "diag.overall.failed_rec": (
            "원인 분석 항목을 확인하고, 문제가 지속되면 '순정 복구(언로드)' 또는 "
            "emergency_unload_vbios.bat 실행 후 재부팅하세요."
        ),
        "diag.overall.ec_headline": "VBIOS 적용 성공 (노트북 EC/Dynamic Boost 제한 감지)",
        "diag.overall.ec_rec": (
            "플래시리스 VBIOS 오버라이드는 정상 적용되었습니다. 실제 전력 한도를 높이려면 "
            "OEM 성능 모드(Turbo/성능) 및 전원 어댑터 연결을 확인하거나 Base TGP/Default TGP 조합을 점검하세요."
        ),
        "diag.overall.verified_headline": "VBIOS 오버라이드 검증 통과",
        "diag.overall.verified_rec": "모든 핵심 검증 항목을 통과했습니다. 실시간 모니터링으로 부하 시 동작을 확인하세요.",
        "diag.overall.partial_headline": "VBIOS 오버라이드 부분 확인",
        "diag.overall.pwr_mismatch_headline": "VBIOS 전력 한도 불일치",
        "diag.overall.check_evidence": "세부 진단 증거 라인을 확인해 주세요.",

        # ------------------------------------------------------------------
        # CLI (__main__.py)
        # ------------------------------------------------------------------
        "cli.desc": "NVIDIA VBIOS Studio — 플래시리스 VBIOS 편집/적용/검증 도구",
        "cli.help.status": "GUI 없이 현재 GPU, 레지스트리 키, NvAPI 상태를 읽기 전용으로 출력합니다.",
        "cli.help.verify": "재부팅 후 검증 탭으로 바로 진입하고 검증 리포트 팝업을 표시합니다.",
        "cli.help.dry_run": "실제 레지스트리/RunOnce/재부팅을 수행하지 않는 시뮬레이션 모드로 실행합니다.",
        "cli.help.lang": "인터페이스 언어: en (기본값) 또는 ko.",
        "cli.header": "=== NVIDIA VBIOS Studio 상태 점검 (읽기 전용) ===",
        "cli.meta": "버전: v{ver} | 빠른 시작(HiberbootEnabled): {fs}",
        "cli.gpu_hdr": "\n[GPU #{idx}] {name} ({pci}, 계열: {family})",
        "cli.driver_line": "  드라이버: {ver} (지원={sup}, PnP={pnp}, Problem={code})",
        "cli.active_key": "  활성 레지스트리 키: HKLM\\{key}",
        "cli.stale_keys": "  비활성/유령 키(쓰기 금지): {keys}",
        "cli.override_line": "  오버라이드: vbios_present={present} (size={size}) | EnableGpuFirmware={fw} (보존)",
        "cli.power_line": "  전력 한도: Default={d}W, Min={mn}W, Max={mx}W, Enforced={enf}W",
        "cli.nvapi_fail": "  NvAPI Readback: 실패 ({err})",
        "cli.admin_line": "  관리자 권한: {is_admin}",
        "cli.help.gpu": "대상 GPU 인덱스 (기본값: 0).",
        "cli.help.extract_rom": "대상 GPU VBIOS ROM을 지정 경로로 읽기 전용 추출하고 종료합니다.",
        "cli.help.extract_method": "추출 방식: auto (기본값), nvapi, 또는 nvflash.",
        "cli.help.nvflash_path": "읽기 전용 --save 추출에 사용할 nvflash64.exe / nvflash.exe 경로 (선택).",
        "cli.extract_no_gpu": "NVIDIA GPU가 감지되지 않았습니다 (요청 인덱스 {index}).",
        "cli.extract_ok": "[OK] {method} 방식으로 ROM 추출 완료: {path} ({size:,} 바이트, SHA-256={sha})",
        "cli.extract_fail": "[ERROR] ROM 추출 실패: {msg}",

        # ------------------------------------------------------------------
        # Universal GPU compatibility & extraction
        # ------------------------------------------------------------------
        "rom_chain.legacy_load_unsupported": (
            "{family} ({gen}, 0x{vendor:04X}:0x{device:04X})는 ROM 추출 및 검사를 지원하지만, "
            "플래시리스 Windows 레지스트리 VBIOS 오버라이드는 RTX 20 시리즈(Turing) 이상에서만 지원됩니다."
        ),
        "rom_chain.future_requires_optin": (
            "{family} ({gen}, 0x{vendor:04X}:0x{device:04X})는 차세대 NVIDIA GPU입니다. "
            "추출 및 검사는 지원되며, 플래시리스 오버라이드는 실험적 옵션 동의가 필요합니다."
        ),
        "rom_chain.datacenter_blocked": (
            "{family} ({gen}, 0x{device:04X}) 데이터센터 GPU는 GSP 펌웨어 비호환으로 "
            "플래시리스 VBIOS 오버라이드가 차단됩니다."
        ),
        "compat.tier.verified": "정식 지원",
        "compat.tier.experimental_future": "실험적 (RTX 60+)",
        "compat.tier.legacy_unsupported": "추출/검사 전용",
        "compat.tier.blocked_datacenter": "차단 (데이터센터)",
        "compat.gen.GM20x": "Maxwell (GTX 900 시리즈)",
        "compat.gen.GP10x": "Pascal (GTX 10 시리즈)",
        "compat.gen.GV10x": "Volta",
        "compat.gen.TU10x": "Turing (GTX 16 / RTX 20)",
        "compat.gen.GA100": "Ampere 데이터센터 (GA100)",
        "compat.gen.GA10x": "Ampere (RTX 30 시리즈)",
        "compat.gen.AD10x": "Ada Lovelace (RTX 40 시리즈)",
        "compat.gen.GH100_GB100": "Hopper / Blackwell 데이터센터",
        "compat.gen.GB20x": "Blackwell (RTX 50 시리즈)",
        "compat.gen.FUTURE_NV": "차세대 NVIDIA (RTX 60+ / 미래 세대)",
        "compat.gen.NVIDIA_OTHER": "구형 / 기타 NVIDIA",
        "extract.nvflash_missing": (
            "nvflash64.exe / nvflash.exe를 찾을 수 없습니다. 대시보드에서 경로를 지정하거나 내장 NvAPI 추출을 사용하세요."
        ),
        "extract.nvflash_failed": "nvflash64 읽기 전용 --save 실패 (exit={code}): {detail}",
        "extract.nvflash_empty": "nvflash64가 종료되었으나 출력 ROM 파일이 없거나 비어 있습니다: {path}",
        "extract.nvflash_ok": "전체 SPI ROM 추출 완료 (읽기 전용 nvflash64 --save): {size:,} 바이트.",
        "extract.nvapi_ok_complete": "NvAPI VBIOS 추출 완료: {size:,} 바이트 (완전한 체인).",
        "extract.nvapi_ok_partial": (
            "NvAPI VBIOS 추출 완료: {size:,} 바이트 (부분 드라이버 섀도 카피). "
            "전체 플래시 백업이 필요하면 '전체 SPI ROM 추출 (nvflash64 --save)'을 사용하세요."
        ),
        "extract.truncation_no_end": (
            "이미지 체인이 마지막 마커(0x80/NPDE)에 도달하지 못했습니다. "
            "드라이버가 절단된 섀도 카피({size:,} 바이트)를 반환했습니다."
        ),
        "extract.truncation_limit": (
            "추출 크기({size:,} 바이트)가 NvAPI 버퍼 상한({limit:,} 바이트)과 같아 절단되었을 수 있습니다."
        ),
        "extract.method_nvflash": "SPI 전체",
        "extract.method_nvapi": "NvAPI",
        "extract.method_nvapi_partial": "NvAPI (부분)",

        # ------------------------------------------------------------------
        # GUI universal compatibility additions
        # ------------------------------------------------------------------
        "gui.dashboard.gpu_select_lbl": "대상 GPU:",
        "gui.dashboard.compat_card": "GPU 세대 및 기능 호환성 (GTX 10 → RTX 60+)",
        "gui.dashboard.compat_extract": "ROM 추출",
        "gui.dashboard.compat_inspect": "ROM 검사",
        "gui.dashboard.compat_edit": "내장 편집",
        "gui.dashboard.compat_load": "플래시리스 로드",
        "gui.dashboard.compat_yes": "지원됨",
        "gui.dashboard.compat_ro": "읽기 전용 검사기",
        "gui.dashboard.compat_exp": "실험적 (옵션 동의)",
        "gui.dashboard.compat_no": "미지원",
        "gui.dashboard.compat_blocked": "차단됨",
        "gui.dashboard.extract_nvapi_btn": "VBIOS 추출 (NvAPI — 내장)",
        "gui.dashboard.extract_spi_btn": "전체 SPI ROM 추출 (nvflash64 --save)",
        "gui.dashboard.nvflash_path_lbl": "nvflash64 경로:",
        "gui.dashboard.nvflash_not_found": "미감지 — 찾아보기로 nvflash64.exe 선택",
        "gui.dashboard.nvflash_browse_btn": "찾아보기...",
        "gui.dashboard.nvflash_browse_title": "nvflash64.exe / nvflash.exe 선택 (읽기 전용 --save)",
        "gui.dashboard.nvflash_filter": "실행 파일 (*.exe);;모든 파일 (*.*)",
        "gui.dashboard.nvflash_saved": "nvflash64 경로 설정됨: {path}",
        "gui.dashboard.extract_fail_title": "ROM 추출 실패",
        "gui.dashboard.kind_spi": "SPI 전체",
        "gui.dashboard.kind_nvapi_partial": "NvAPI (부분)",
        "gui.dashboard.partial_tip": "부분 드라이버 섀도 카피입니다. 완전한 SPI 백업은 nvflash64 --save를 사용하세요.",
        "gui.editor.universal_banner_title": "범용 읽기 전용 ROM 검사기 모드",
        "gui.editor.universal_banner_body": (
            "{family} ({gen}, PCI {pci}) 감지됨 — 이 ROM 포맷에는 GB20x v3 내장 편집이 적용되지 않습니다. "
            "모든 PCIR/NPDS/NPDE 이미지, BIT VBIOS 버전, 빌드 날짜 및 체크섬을 아래에 표시합니다. "
            "외부에서 수정된 ROM을 안전 적용 탭으로 전달하는 것은 여전히 가능합니다."
        ),
        "gui.editor.universal_card": "범용 ROM 정보 (GTX 10 → RTX 60+)",
        "gui.editor.universal_images_card": "PCIR / NPDS / NPDE 이미지 체인 및 체크섬",
        "gui.editor.uni_hdr_idx": "#",
        "gui.editor.uni_hdr_offset": "오프셋",
        "gui.editor.uni_hdr_size": "크기 (B)",
        "gui.editor.uni_hdr_sig": "시그니처 / 타입",
        "gui.editor.uni_hdr_pci": "PCI ID",
        "gui.editor.uni_hdr_code": "코드 타입",
        "gui.editor.uni_hdr_last": "마지막 / NPDE",
        "gui.editor.uni_hdr_csum": "체크섬",
        "gui.editor.uni_kv_gen": "아키텍처 / 계열",
        "gui.editor.uni_kv_bit": "BIT 버전 / 빌드 날짜",
        "gui.editor.uni_kv_chain": "체인 완전성",
        "gui.editor.uni_chain_ok": "완전함 (끝: 0x{end:X})",
        "gui.editor.uni_chain_partial": "불완전 / 부분 ({reason})",
        "gui.apply.future_optin_chk": (
            "차세대 GPU 실험적 오버라이드 허용 (RTX 60+ / FUTURE_NV — 재부팅 후 NvAPI 검증 필수)"
        ),
        "gui.apply.pf_chain_future_warn": (
            "차세대 GPU({family}, {gen})가 감지되었습니다. 체인 검증 및 로드를 허용하려면 위 실험적 옵션을 체크하세요."
        ),
        "gui.apply.pf_chain_legacy_info": (
            "{family} ({gen}): ROM 추출 및 검사는 지원되지만, "
            "Windows 레지스트리 VBIOS 오버라이드는 RTX 20 시리즈(Turing) 이상이 필요합니다."
        ),

        # ------------------------------------------------------------------
        # ROM Signature & Integrity Analysis
        # ------------------------------------------------------------------
        "sig.status.verified_official": "공식 서명 확인됨",
        "sig.status.likely_official_unverified": "공식 구조 확인 (nvflash64 최종 검증 권장)",
        "sig.status.modified_unsigned": "수정됨 / 미서명",
        "sig.status.incomplete_shadow": "불완전 / 섀도 카피",
        "sig.status.invalid_rom": "손상된 / 유효하지 않은 ROM",
        "sig.reason.incomplete_chain": "이미지 체인이 불완전하거나 절단되어 있습니다. nvflash64 --save로 전체 SPI 백업을 추출하세요.",
        "sig.reason.checksum_invalid": "하나 이상의 PCIR/NPDS/NPDE 이미지 체크섬이 0이 아닙니다.",
        "sig.reason.gb20x_invalid": "GB20x v3 오브젝트 디렉터리 SHA-384 또는 체크섬 무결성 검사에 실패했습니다.",
        "sig.reason.sidecar_modified": "일치하는 .rom.json 사이드카에 수정 내역 및 미검증/미재생성 서명이 기록되어 있습니다.",
        "sig.reason.nvfw_present": "NVFW 펌웨어 컨테이너 헤더가 감지되었습니다.",
        "sig.reason.cert_markers_present": "NVIDIA BIOS 인증서 구조 마커가 감지되었습니다.",
        "sig.reason.cert_markers_missing": "NVIDIA BIOS 인증서 마커가 없어 직접 SPI 플래싱이 안전하지 않습니다.",
        "sig.reason.nvflash_verified": "읽기 전용 nvflash64 --version 검사에서 서명 오류가 없음을 확인했습니다.",
        "sig.reason.nvflash_sig_fail": "nvflash64 --version 검사에서 서명 또는 인증서 오류가 감지되었습니다.",
        "sig.reason.nvflash_other_fail": "nvflash64 --version 종료 코드={code}; 플래싱 전 요약 내용을 확인하세요.",
        "sig.reason.no_nvflash_yet": "SPI 플래싱 전 최종 암호화 헤더 검증을 위해 nvflash64.exe 경로를 지정하세요.",

        # ------------------------------------------------------------------
        # Official Signed-ROM Direct SPI Flash & Driver Recovery
        # ------------------------------------------------------------------
        "flash.err.cannot_flash": "직접 SPI 플래싱 차단됨: ROM 서명 상태가 '{status}'입니다 (공식 서명 ROM만 허용).",
        "flash.err.nvflash_missing": "nvflash64.exe / nvflash.exe를 찾을 수 없습니다. 대시보드에서 경로를 먼저 지정하세요.",
        "flash.err.admin_required": "직접 SPI 플래싱에는 관리자 권한이 필요합니다.",
        "flash.err.backup_failed": "플래싱 전 필수 SPI 백업 실패 — 쓰기 전에 중단했습니다: {detail}",
        "flash.err.rom_write_missing": "대상 ROM 파일이 존재하지 않습니다: {path}",
        "flash.err.subprocess_failed": "nvflash64 실행 실패: {exc}",
        "flash.ok.summary": "공식 SPI 플래싱이 정상 완료되었습니다 (다시 시작 권장).",
        "flash.ok.dry_run": "[DRY-RUN] 공식 SPI 플래싱 시뮬레이션 성공 (실제 하드웨어 쓰기 없음).",
        "flash.fail.signature_mismatch": "GPU/nvflash64가 서명·인증서 불일치로 거부했습니다 (전형적인 97% 중단). 수정된 ROM은 플래시리스 레지스트리 오버라이드를 사용하세요.",
        "flash.fail.pci_mismatch": (
            "nvflash64가 PCI 디바이스 ID 또는 보드/서브시스템 ID 불일치를 보고했습니다. "
            "같은 GPU 칩의 공식 서명 ROM인데 Subsystem ID만 다르다면, 적용 방식에서 "
            "'-6 Subsystem ID 불일치 허용' 체크박스를 켜고 다시 시도하세요."
        ),
        "flash.fail.eeprom_protected": "EEPROM이 쓰기 보호 상태이거나 사용 중입니다. 변경된 내용이 없습니다.",
        "flash.fail.driver_unload": "플래싱 중 디스플레이 드라이버를 정상 해제/재시작하지 못했습니다.",
        "flash.fail.generic": "nvflash64가 종료 코드 {code}로 실패했습니다. flash_transaction.log를 확인하세요.",
        "flash.log.header": "=== NVIDIA VBIOS Studio 공식 SPI 플래싱 로그 ({ts}) ===",
        "flash.log.backup_ok": "[사전 백업 완료] {path} ({size:,} B, SHA-256={sha})",
        "flash.log.quiesce": "[장치 정리] 실시간 GPU 텔레메트리를 일시정지하고 NvAPI 핸들을 해제했습니다.",
        "flash.log.locking_procs": "[경고] GPU를 점유하는 프로세스 감지됨: {procs}",
        "flash.log.cmd": "[명령] {cmd}",
        "flash.log.dry_run_note": "[DRY-RUN] 실제 nvflash64 실행 및 PnP 드라이버 복구를 건너뜁니다.",
        "flash.recovery.healthy": "GPU 디스플레이 드라이버가 정상입니다 (PnP=OK, nvidia-smi 응답 정상).",
        "flash.recovery.dry_run": "[DRY-RUN] 드라이버 무응답 시 pnputil /enable-device 및 /restart-device를 실행합니다.",
        "flash.recovery.no_pnp_id": "자동 드라이버 복구용 PnP 인스턴스 ID가 없습니다. Windows를 수동으로 다시 시작하세요.",
        "flash.recovery.recovered": "PnP 활성화/재시작으로 디스플레이 드라이버가 자동 복구되었습니다.",
        "flash.recovery.needs_reboot": "드라이버를 실시간으로 복구하지 못했습니다. Windows를 '다시 시작'하세요(빠른 시작 종료 금지).",
        "flash.recovery.step_enable": "pnputil /enable-device \"{pnp}\" -> exit={code}",
        "flash.recovery.step_restart": "pnputil /restart-device \"{pnp}\" -> exit={code}",

        # ------------------------------------------------------------------
        # Post-reboot diagnostics for official SPI flash
        # ------------------------------------------------------------------
        "diag.overall.spi_ok_headline": "공식 SPI 플래싱 완료 및 검증됨",
        "diag.overall.spi_ok_rec": "공식 서명 VBIOS가 적용되었습니다. 실시간 모니터링에서 전력 한도와 온도를 확인하세요.",
        "diag.overall.spi_fail_headline": "공식 SPI 플래싱 실패 (트랜잭션 로그 확인)",
        "diag.overall.spi_fail_rec": "state/flash_transaction.log와 아래 원인 분석을 확인하세요. 사전 SPI 백업은 backups/에 안전하게 보관되어 있습니다.",
        "diag.spi.log_note": "트랜잭션 로그: {path}",
        "diag.spi.summary_note": "최근 플래싱 결과: {summary}",

        # ------------------------------------------------------------------
        # GUI: ROM Signature Card, Apply Mode Selector, SPI Flash Dialog
        # ------------------------------------------------------------------
        "gui.apply.sig_card": "ROM 서명 및 무결성 분석",
        "gui.apply.sig_mode_lbl": "권장 적용 방식:",
        "gui.apply.sig_rec_both": "공식 SPI 플래싱 또는 플래시리스 오버라이드",
        "gui.apply.sig_rec_flashless": "플래시리스 레지스트리 오버라이드 전용 (수정됨/미서명)",
        "gui.apply.sig_rec_blocked": "차단됨 (불완전하거나 손상된 ROM)",
        "gui.apply.sig_verify_btn": "nvflash64로 서명 확인 (--version)",
        "gui.apply.sig_no_nvflash_msg": "nvflash64.exe 경로가 설정되지 않았습니다. 대시보드 탭에서 먼저 지정하세요.",
        "gui.apply.sig_no_rom_msg": "서명을 확인하기 전에 ROM 파일을 먼저 불러오세요.",
        "gui.apply.mode_card": "적용 방식 선택",
        "gui.apply.mode_flashless": "플래시리스 레지스트리 오버라이드 (안전 — 벽돌 위험 0%, 수정/공식 ROM 모두 가능)",
        "gui.apply.mode_spi": "공식 서명 ROM 직접 SPI 플래싱 (nvflash64 — 공식 서명 ROM 전용)",
        "gui.apply.mode_spi_disabled_reason": "비활성: {reason}",
        "gui.apply.spi_run_btn": "공식 서명 ROM 덮어쓰기 (nvflash64)",
        "gui.apply.spi_locking_warn": "GPU 점유 모니터링/OC 도구가 실행 중입니다: {procs}. 드라이버 멈춤 방지를 위해 종료 후 진행하세요.",
        "gui.apply.spi_running": "공식 ROM 플래싱 중 (드라이버 화면이 꺼져도 CPU 소프트웨어 렌더링 UI는 유지됩니다)...",
        "gui.apply.spi_done_ok": "공식 SPI 플래싱이 완료되었습니다! 로그 확인 후 필요 시 다시 시작하세요.",
        "gui.apply.spi_done_fail": "공식 SPI 플래싱 실패: {summary}",
        "gui.apply.spi_no_nvflash_title": "nvflash64 필요",
        "gui.apply.spi_no_nvflash_msg": "공식 SPI 플래싱을 사용하려면 대시보드 탭에서 nvflash64.exe 경로를 먼저 지정하세요.",
        "gui.apply.spi_blocked_title": "SPI 플래싱 차단됨",
        "gui.apply.spi_fail_title": "공식 SPI 플래싱 실패",
        "gui.apply.spi_blocked_msg": "이 ROM은 온전한 공식 서명 NVIDIA VBIOS가 아닙니다 ({status}).\n수정된 ROM은 '플래시리스 레지스트리 오버라이드'를 사용하세요.",
        "gui.dialog.spi.window_title": "공식 서명 ROM 직접 SPI 플래싱 확인 — NVIDIA VBIOS Studio",
        "gui.dialog.spi.title": "직접 SPI 플래싱 확인 (nvflash64 공식 모드)",
        "gui.dialog.spi.card": "SPI 플래싱 대상 요약",
        "gui.dialog.spi.kv_gpu": "대상 GPU",
        "gui.dialog.spi.kv_nvflash": "nvflash64 실행 파일",
        "gui.dialog.spi.kv_rom": "대상 ROM",
        "gui.dialog.spi.kv_sig": "서명 상태",
        "gui.dialog.spi.kv_cmd": "실행 명령 (서명 우회 없음)",
        "gui.dialog.spi.driver_title": "드라이버 무응답 방지 및 자동 복구 (4중 보호)",
        "gui.dialog.spi.driver_body": (
            "1. GUI가 CPU 소프트웨어 렌더링으로 동작해 화면이 깜빡이거나 꺼져도 멈추지 않습니다.\n"
            "2. 플래싱 전 실시간 텔레메트리를 중지하고 NvAPI 핸들을 모두 해제합니다.\n"
            "3. 먼저 필수 전체 SPI 백업(--save)을 수행하며 실패 시 쓰기 전에 즉시 중단합니다.\n"
            "4. 드라이버가 무응답 상태가 되면 pnputil 자동 복구를 수행합니다. 로그 파일:\n"
            "    state/flash_transaction.log"
        ),
        "gui.dialog.spi.locking_title": "경고: GPU 점유 프로그램 실행 중",
        "gui.dialog.spi.locking_body": "드라이버 교착 상태 방지를 위해 아래 프로그램을 종료한 뒤 진행하세요: {procs}",
        "gui.dialog.spi.chk_card": "필수 안전 확인 (4개 항목 모두 체크해야 플래싱 버튼 활성화)",
        "gui.dialog.spi.chk1": "1. 이 GPU와 일치하는 온전한 공식 서명 NVIDIA VBIOS임을 확인했습니다.",
        "gui.dialog.spi.chk2": "2. AC 어댑터가 연결되어 있으며 플래싱 중 전원을 끄지 않겠습니다.",
        "gui.dialog.spi.chk3": "3. 드라이버 재초기화 과정에서 화면이 일시적으로 검게 변할 수 있음을 이해했습니다.",
        "gui.dialog.spi.chk4": "4. GPU 모니터링/OC 도구를 종료했으며 완료 후 다시 시작이 필요할 수 있음을 이해했습니다.",
        "gui.dialog.spi.auto_reboot": "플래싱 완료 후 자동으로 다시 시작 카운트다운 시작 (권장)",
        "gui.dialog.spi.confirm_btn": "사전 백업 및 공식 ROM 플래싱",

        # ------------------------------------------------------------------
        # GUI Common
        # ------------------------------------------------------------------
        "gui.common.unknown": "미확인",
        "gui.common.undetected": "미감지",
        "gui.common.unavailable": "확인 불가",
        "gui.common.none": "없음",
        "gui.common.waiting": "대기",
        "gui.common.checking": "확인 중",
        "gui.common.cancel": "취소",
        "gui.common.close": "닫기",
        "gui.common.load": "불러오기",
        "gui.common.yes": "예",
        "gui.common.no_none": "아니오(없음)",
        "gui.common.bytes": "바이트",
        "gui.common.na": "N/A",
        "gui.common.dry_run": "DRY-RUN",
        "gui.common.dry_run_sim": "DRY-RUN 시뮬레이션",
        "gui.common.rom_filter": "VBIOS ROM 파일 (*.rom *.bin);;모든 파일 (*.*)",
        "gui.common.rom_save_filter": "VBIOS ROM 파일 (*.rom);;모든 파일 (*.*)",
        "gui.common.json_filter": "JSON 파일 (*.json);;모든 파일 (*.*)",
        "gui.common.file_not_found_title": "파일 없음",
        "gui.common.file_not_found_msg": "파일을 찾을 수 없습니다:\n{path}",
        "gui.common.read_failed_title": "읽기 실패",
        "gui.common.save_failed_title": "저장 실패",
        "gui.common.admin_required_title": "관리자 권한 필요",
        "gui.common.unclassified": "미분류",
        "gui.common.memory_buffer": "(메모리 버퍼)",
        "gui.common.ver_not_detected": "버전 문자열 미감지",

        # ------------------------------------------------------------------
        # GUI Status Meta
        # ------------------------------------------------------------------
        "gui.status.overall.VERIFIED": "검증 통과 (VERIFIED)",
        "gui.status.overall.VERIFIED_EC_LIMITED": "적용 성공 · EC 제한 (VERIFIED_EC_LIMITED)",
        "gui.status.overall.REBOOT_REQUIRED": "재부팅 필요 (REBOOT_REQUIRED)",
        "gui.status.overall.UNLOADED": "복구 완료 (UNLOADED)",
        "gui.status.overall.FAILED": "검증 실패 (FAILED)",
        "gui.status.check.pass": "통과",
        "gui.status.check.warn": "주의",
        "gui.status.check.fail": "실패",
        "gui.status.check.skip": "건너뜀",
        "gui.status.preflight.pass": "통과",
        "gui.status.preflight.warn": "주의",
        "gui.status.preflight.fail": "차단",

        # ------------------------------------------------------------------
        # GUI Main Window & Header
        # ------------------------------------------------------------------
        "gui.window.title": "NVIDIA VBIOS Studio v{ver}",
        "gui.window.title_dry_run": "NVIDIA VBIOS Studio v{ver} [DRY-RUN]",
        "gui.window.app_title": "NVIDIA VBIOS Studio v{ver}",
        "gui.window.app_subtitle": "플래시리스 레지스트리 VBIOS 편집 · 안전 적용 · 재부팅 검증 도구",
        "gui.window.lang_tooltip": "재시작 없이 즉시 인터페이스 언어를 전환합니다",
        "gui.window.hdr_gpu_waiting": "GPU 확인 대기 중",
        "gui.window.hdr_gpu_none": "NVIDIA GPU 미감지",
        "gui.window.hdr_driver_init": "드라이버 -",
        "gui.window.hdr_driver_none": "드라이버 없음",
        "gui.window.hdr_driver_val": "드라이버 {ver}",
        "gui.window.hdr_key_init": "키 -",
        "gui.window.hdr_key_none": "키 없음",
        "gui.window.hdr_key_unknown": "키 미확인",
        "gui.window.hdr_key_active": "활성 {reg_key}",
        "gui.window.hdr_override_init": "미적용",
        "gui.window.hdr_override_on": "오버라이드 적용됨",
        "gui.window.hdr_override_off": "순정 상태",
        "gui.window.status_ready": "준비됨 — NVIDIA VBIOS Studio v{ver}",
        "gui.window.status_ready_dry_run": "준비됨 — NVIDIA VBIOS Studio v{ver} [DRY-RUN]",
        "gui.window.status_probe_err": "GPU 검색 오류: {err}",
        "gui.window.status_detected": "감지됨: {name} ({pci}) | 드라이버 {drv} | 활성 키 {reg_key}",
        "gui.window.status_no_gpu": "활성 NVIDIA GPU를 감지하지 못했습니다.",
        "gui.window.status_sent_apply": "편집된 ROM을 안전 적용 탭으로 전달했습니다: {label}",

        "gui.tab.dashboard": "1. 대시보드 & 백업",
        "gui.tab.editor": "2. VBIOS 편집기",
        "gui.tab.apply": "3. 안전 적용 & 복구",
        "gui.tab.verify": "4. 재부팅 후 진단",
        "gui.tab.monitor": "5. 실시간 모니터링",

        # ------------------------------------------------------------------
        # GUI Dialogs
        # ------------------------------------------------------------------
        "gui.dialog.apply.window_title": "안전 적용 확인 — NVIDIA VBIOS Studio",
        "gui.dialog.apply.title": "레지스트리 VBIOS 오버라이드 적용 확인",
        "gui.dialog.apply.default_action": "레지스트리 적용",
        "gui.dialog.apply.summary_card": "적용 대상 요약",
        "gui.dialog.apply.kv_gpu": "대상 GPU",
        "gui.dialog.apply.kv_driver": "드라이버 버전",
        "gui.dialog.apply.driver_note": "{ver}  (EnableGpuFirmware 변경 안 함 — 기본 모드 유지)",
        "gui.dialog.apply.kv_active_key": "활성 레지스트리 키",
        "gui.dialog.apply.kv_stale_keys": "무시된 비활성/유령 키",
        "gui.dialog.apply.stale_note": "{keys}  (쓰기 금지 — 자동 배제됨)",
        "gui.dialog.apply.kv_action": "작업 유형",
        "gui.dialog.apply.kv_chain": "체인 범위 / 크기",
        "gui.dialog.apply.chain_val": "{range}  /  {size:,} 바이트",
        "gui.dialog.apply.kv_sha": "체인 SHA-256",
        "gui.dialog.apply.kv_power": "전력 한도 (Before → After)",
        "gui.dialog.apply.ver_warn_title": "⚠ VBIOS 버전 불일치 경고",
        "gui.dialog.apply.ver_warn_msg": (
            "현재 실행 중인 GPU VBIOS 버전({live})과 불러온 ROM 파일 내장 버전({rom})이 다릅니다.\n"
            "이전 장치/다른 서브시스템의 백업본을 적용하면 드라이버 초기화 오류(Code 43)가 발생할 수 있습니다. "
            "적용 전 현재 GPU에서 직접 추출한 백업본인지 반드시 확인하세요."
        ),
        "gui.dialog.apply.fs_warn_title": "⚠ Windows 빠른 시작(Fast Startup) 주의",
        "gui.dialog.apply.fs_warn_msg": (
            "Windows '빠른 시작 켜기(HiberbootEnabled=1)'가 활성화되어 있습니다.\n"
            "일반 '시스템 종료 후 전원 켜기'는 드라이버를 재초기화하지 않아 오버라이드가 적용/복구되지 않습니다.\n"
            "반드시 '다시 시작(Restart)'을 사용하세요."
        ),
        "gui.dialog.apply.info_title": "드라이버 호환성 및 재부팅 안내",
        "gui.dialog.apply.info_msg": (
            "적용 및 복구는 드라이버 재로드 시 반영되므로 반드시 Windows '다시 시작(Restart)'이 필요합니다. "
            "이 도구는 EnableGpuFirmware=0x11을 절대 설정하지 않으며 기존 값을 그대로 보존합니다."
        ),
        "gui.dialog.apply.recovery_title": "긴급 복구 경로",
        "gui.dialog.apply.recovery_msg": (
            "적용 직전 자동으로 recovery/emergency_unload_vbios.reg 및 .bat 긴급 복구 파일이 생성됩니다.\n"
            "부팅 이상이나 Code 43 발생 시 Windows 안전모드에서 해당 .bat 파일을 관리자 권한으로 실행 후 다시 시작하세요."
        ),
        "gui.dialog.apply.checks_card": "필수 안전 확인 (4개 항목 모두 체크해야 적용 버튼이 활성화됩니다)",
        "gui.dialog.apply.chk1": "1. 원본 VBIOS 백업을 안전하게 보관했습니다.",
        "gui.dialog.apply.chk2": "2. 재부팅 시 디스플레이 드라이버가 새 VBIOS로 재초기화됨을 이해했습니다.",
        "gui.dialog.apply.chk3": "3. 노트북 발열·전원부(VRM)·어댑터 용량 한계에 대한 책임을 이해했습니다.",
        "gui.dialog.apply.chk4": "4. 문제 발생 시 안전모드 긴급 복구 방법(.reg / .bat)을 확인했습니다.",
        "gui.dialog.apply.auto_reboot": "적용 완료 후 자동으로 재부팅 카운트다운 시작 (권장)",
        "gui.dialog.apply.confirm_btn": "확인 및 안전 적용 실행",

        "gui.dialog.unload.window_title": "원본 VBIOS 복구(Unload) 확인",
        "gui.dialog.unload.title": "원본 VBIOS 복구 (레지스트리 오버라이드 해제)",
        "gui.dialog.unload.card": "해제 대상",
        "gui.dialog.unload.kv_gpu": "대상 GPU",
        "gui.dialog.unload.kv_key": "활성 레지스트리 키",
        "gui.dialog.unload.kv_action": "수행 작업",
        "gui.dialog.unload.action_desc": "vbios 및 romOverride* 제거 + 이전 EnableGpuFirmware 상태 복원",
        "gui.dialog.unload.not_present_info": (
            "참고: 현재 활성 레지스트리 키에 vbios 오버라이드 값이 감지되지 않았습니다(순정 상태). "
            "그래도 잔여 romOverride* 키 정리 및 복구 확인 절차를 진행할 수 있습니다."
        ),
        "gui.dialog.unload.fs_warn": (
            "빠른 시작(Fast Startup)이 켜져 있으므로 복구 적용 시에도 반드시 '다시 시작(Restart)'을 해야 합니다."
        ),
        "gui.dialog.unload.confirm_chk": "위 대상 레지스트리 키에서 VBIOS 오버라이드를 제거함을 확인했습니다.",
        "gui.dialog.unload.auto_reboot": "복구 완료 후 자동으로 재부팅 카운트다운 시작 (권장)",
        "gui.dialog.unload.ok_btn": "오버라이드 해제 실행",

        "gui.dialog.reboot.window_title": "재부팅 카운트다운 — NVIDIA VBIOS Studio",
        "gui.dialog.reboot.title": "Windows 다시 시작 대기 중",
        "gui.dialog.reboot.dry_run_badge": "DRY-RUN (실제 재부팅 안 함)",
        "gui.dialog.reboot.desc": (
            "변경된 VBIOS 오버라이드를 드라이버에 반영하려면 Windows '다시 시작(Restart)'이 필요합니다.\n"
            "열려 있는 작업을 저장하세요. 언제든지 아래 버튼으로 취소할 수 있습니다."
        ),
        "gui.dialog.reboot.countdown": "{sec}초 후 다시 시작합니다...",
        "gui.dialog.reboot.progress_fmt": "%v초 남음",
        "gui.dialog.reboot.executing": "다시 시작 명령 실행 중...",
        "gui.dialog.reboot.cancel_btn": "재부팅 취소 (Cancel)",
        "gui.dialog.reboot.now_btn": "지금 즉시 재부팅",
        "gui.dialog.reboot.cancelled_dry_run": "재부팅 취소됨 — {msg}",
        "gui.dialog.reboot.cancelled_user": "사용자가 재부팅 카운트다운을 취소했습니다.",
        "gui.dialog.reboot.closed_user": "사용자가 재부팅 카운트다운 창을 닫았습니다.",

        "gui.dialog.report.window_title": "재부팅 후 VBIOS 검증 리포트 — NVIDIA VBIOS Studio",
        "gui.dialog.report.banner_title": "종합 판정: {label}",
        "gui.dialog.report.banner_msg": "{headline}\n권장 조치: {rec}",
        "gui.dialog.report.rc_card": "원인 분석 요약",
        "gui.dialog.report.col_check": "검증 항목",
        "gui.dialog.report.col_status": "상태",
        "gui.dialog.report.col_summary": "요약",
        "gui.dialog.report.rollback_btn": "1-클릭 원본 복구",
        "gui.dialog.report.details_btn": "자세히 보기",

        # ------------------------------------------------------------------
        # GUI Tab 1: Dashboard & Backup
        # ------------------------------------------------------------------
        "gui.dashboard.fs_banner_title": "⚠ 빠른 시작(Fast Startup) 경고",
        "gui.dashboard.fs_banner_msg": (
            "Windows '빠른 시작(HiberbootEnabled=1)'이 켜져 있습니다. 일반 '시스템 종료'는 드라이버를 재로드하지 않으므로 "
            "VBIOS 적용 및 복구 시 반드시 '다시 시작(Restart)'을 사용하세요."
        ),
        "gui.dashboard.stale_banner_title": "비활성/이전 장치 레지스트리 키 감지됨 (쓰기 금지)",
        "gui.dashboard.stale_banner_body": (
            "다음 레지스트리 키는 비활성/이전(Unknown) 장치로 판정되어 절대 쓰기 대상으로 선택되지 않습니다:\n"
            "{lines}\n"
            "현재 실제 쓰기 대상 활성 키: HKLM\\{active}"
        ),
        "gui.dashboard.stale_banner_line": "• HKLM\\{reg_key}  (비활성/이전 장치 — 쓰기 금지)",
        "gui.dashboard.gpu_card": "활성 GPU 정보",
        "gui.dashboard.gpu_searching": "GPU 정보 검색 중...",
        "gui.dashboard.gpu_not_found": "활성 NVIDIA GPU를 찾을 수 없습니다",
        "gui.dashboard.driver_checking": "드라이버 확인 중",
        "gui.dashboard.driver_supported": "{ver} 지원됨 (>=616.56)",
        "gui.dashboard.driver_unsupported": "{ver} 미지원 (<616.56)",
        "gui.dashboard.kv_pci": "PCI ID / Bus / 계열",
        "gui.dashboard.kv_subsys": "Subsystem ID",
        "gui.dashboard.kv_vbios": "실행 중 VBIOS 버전",
        "gui.dashboard.kv_driver": "드라이버 버전",
        "gui.dashboard.kv_active_key": "활성 레지스트리 키",
        "gui.dashboard.kv_stale_keys": "비활성/유령 키",
        "gui.dashboard.active_key_pill": "활성 {reg_key}",
        "gui.dashboard.active_key_missing": "활성 키 없음",
        "gui.dashboard.active_key_fail": "DEVPKEY_Device_Driver 확인 실패",
        "gui.dashboard.stale_item": "{reg_key} (비활성/이전 장치 — 쓰기 금지)",
        "gui.dashboard.stale_none": "감지된 비활성 키 없음",
        "gui.dashboard.sys_card": "시스템 및 오버라이드 상태",
        "gui.dashboard.kv_override": "레지스트리 오버라이드",
        "gui.dashboard.kv_fw": "EnableGpuFirmware",
        "gui.dashboard.kv_fast_startup": "Windows 빠른 시작",
        "gui.dashboard.kv_admin": "실행 권한",
        "gui.dashboard.fw_detail": "EnableGpuFirmware=0x11 사용 안 함 (기본 모드)",
        "gui.dashboard.fw_preserved": "보존됨 ({state})",
        "gui.dashboard.override_on": "적용됨 ({size:,} B)",
        "gui.dashboard.override_off": "미적용 (순정)",
        "gui.dashboard.fs_on": "켜짐 (다시 시작 필수)",
        "gui.dashboard.fs_off": "꺼짐 (권장)",
        "gui.dashboard.admin_yes": "관리자 권한",
        "gui.dashboard.admin_no": "일반 사용자 (읽기 전용)",
        "gui.dashboard.refresh_btn": "상태 새로고침",
        "gui.dashboard.elevate_btn": "관리자 권한으로 다시 실행",
        "gui.dashboard.kpi_default": "기본 전력 (Default)",
        "gui.dashboard.kpi_min": "최소 전력 (Min)",
        "gui.dashboard.kpi_max": "최대 전력 (Max)",
        "gui.dashboard.kpi_enforced": "실제 제한 (Enforced)",
        "gui.dashboard.kpi_temp": "현재 온도",
        "gui.dashboard.act_card": "백업 및 ROM 파일 작업",
        "gui.dashboard.extract_btn": "현재 GPU VBIOS 추출 백업 (NvAPI)",
        "gui.dashboard.open_rom_btn": "ROM 파일 불러오기",
        "gui.dashboard.open_orig_btn": "워크스페이스 orig_backup.rom 열기",
        "gui.dashboard.extract_note": (
            "안내: 내장 NvAPI는 GPU 메모리의 실행 중 VBIOS를 빠르게 읽습니다(일부 드라이버에서는 앞부분만 잘려 나올 수 있음). "
            "편집·보관용 전체 SPI 백업은 '전체 SPI ROM 추출 (nvflash64 --save)'을 권장합니다."
        ),
        "gui.dashboard.vault_card": "백업 저장소 (원본 보호됨 — backups/ 및 워크스페이스 참조 파일)",
        "gui.dashboard.col_kind": "구분",
        "gui.dashboard.col_file": "파일명",
        "gui.dashboard.col_size": "크기 (bytes)",
        "gui.dashboard.col_sha": "SHA-256",
        "gui.dashboard.col_ver": "내장 VBIOS 버전",
        "gui.dashboard.col_action": "작업",
        "gui.dashboard.kind_orig": "워크스페이스 원본",
        "gui.dashboard.kind_edited": "기존 수정본",
        "gui.dashboard.kind_nvapi": "NvAPI 백업",
        "gui.dashboard.ver_mismatch_tip": "실행 중인 GPU VBIOS({live})와 버전이 다릅니다!",
        "gui.dashboard.vault_refresh_btn": "목록 새로고침",
        "gui.dashboard.nvapi_fail_title": "NvAPI VBIOS 추출 실패",
        "gui.dashboard.backup_saved_title": "VBIOS 백업 저장 완료",
        "gui.dashboard.backup_saved_msg": (
            "VBIOS 백업 이미지를 안전하게 저장했습니다.\n\n"
            "파일: {path}\n"
            "크기: {size:,} 바이트\n"
            "내장 버전: {ver}\n"
            "SHA-256: {sha}\n\n"
            "※ 수정 작업을 진행하기 전에 이 원본 백업을 안전한 곳에 보관하세요."
        ),
        "gui.dashboard.status_backup_ok": "VBIOS 백업 완료: {name} ({size:,} B, SHA-256 {sha}...)",
        "gui.dashboard.open_rom_title": "VBIOS ROM 파일 선택",
        "gui.dashboard.status_rom_loaded": "ROM 불러옴: {name} ({size:,} B)",
        "gui.dashboard.status_elevated": "관리자 권한으로 새 창을 실행했습니다. 현재 창을 자동으로 종료합니다...",
        "gui.dashboard.elevate_cancel_title": "권한 상승 취소됨",
        "gui.dashboard.elevate_cancel_msg": "관리자 권한 재실행이 취소되었거나 실패했습니다.",

        # ------------------------------------------------------------------
        # GUI Tab 2: VBIOS Editor
        # ------------------------------------------------------------------
        "gui.editor.file_card": "ROM 파일 및 무결성 정보",
        "gui.editor.open_btn": "ROM 열기",
        "gui.editor.open_edited_btn": "기존 수정본 열기 (orig_backup-edited.rom)",
        "gui.editor.open_sidecar_btn": "사이드카 JSON 열기",
        "gui.editor.no_file": "불러온 ROM 파일이 없습니다.",
        "gui.editor.kv_file": "파일 / 크기",
        "gui.editor.kv_sha": "SHA-256",
        "gui.editor.kv_format": "감지된 포맷 / PCI ID",
        "gui.editor.kv_ver": "내장 VBIOS 버전",
        "gui.editor.badge_obj_init": "오브젝트 SHA-384: -",
        "gui.editor.badge_dir_init": "디렉터리 SHA-384: -",
        "gui.editor.badge_csum_init": "PCIR/NPDS 체크섬: -",
        "gui.editor.badge_obj_na": "오브젝트 SHA-384: 미지원",
        "gui.editor.badge_dir_na": "디렉터리 SHA-384: 미지원",
        "gui.editor.badge_csum_na": "PCIR/NPDS 체크섬: 미지원",
        "gui.editor.badge_obj_ok": "{count} 오브젝트 SHA-384 정상",
        "gui.editor.badge_obj_bad": "오브젝트 SHA-384 오류: {bad}",
        "gui.editor.badge_dir_ok": "디렉터리 SHA-384 정상",
        "gui.editor.badge_dir_bad": "디렉터리 SHA-384 오류",
        "gui.editor.badge_csum_ok": "PCIR/NPDS 체크섬 정상",
        "gui.editor.badge_csum_bad": "PCIR/NPDS 체크섬 오류",
        "gui.editor.sidecar_none": "사이드카 JSON: 연결 없음",
        "gui.editor.sidecar_auto": "사이드카 JSON 자동 연결됨: {name}",
        "gui.editor.sidecar_manual": "사이드카 연결됨: {name}  (format={fmt}, changed_bytes={chg}, pci={pci})",
        "gui.editor.sidecar_fail": "사이드카 로드 실패: {err}",
        "gui.editor.ver_warn_title": "⚠ 실행 중 GPU와 VBIOS 버전 불일치",
        "gui.editor.ver_warn_msg": (
            "불러온 ROM 버전({rom})과 현재 실행 중인 GPU VBIOS 버전({live})이 다릅니다.\n"
            "이전 장치/다른 서브시스템 백업본일 수 있으므로 적용 전 주의하세요."
        ),
        "gui.editor.oem_warn_title": "⚠ OEM 안전 한계 경고 (+20W 초과 상승)",
        "gui.editor.oem_warn_msg": (
            "최대 전력 한도(power_max_w)가 원본 대비 {diff:+.1f} W 상승했습니다 (+20 W 초과).\n"
            "노트북 VRM(전원부), 방열 설계, 어댑터 정격 용량을 초과하여 발열/쓰로틀링/손상 위험이 커질 수 있습니다."
        ),
        "gui.editor.edit_card": "편집 가능한 파라미터",
        "gui.editor.form_placeholder": "ROM 파일을 불러오면 편집 가능한 전력/열 정책 필드가 표시됩니다.",
        "gui.editor.unsupported_msg": "현재 ROM은 자체 편집이 지원되는 GB20x v3 형식이 아닙니다. 적용 탭에서 체인 검증은 가능합니다.",
        "gui.editor.unsupported_fmt": "미지원/오류: {err}",
        "gui.editor.orig_lbl": "원본: {val:.1f} {unit}",
        "gui.editor.caution_tip": "\n주의: {warn}",
        "gui.editor.ro_card": "읽기 전용 정보 / 보호 필드",
        "gui.editor.ro_col_field": "필드",
        "gui.editor.ro_col_val": "현재 값",
        "gui.editor.ro_col_desc": "설명",
        "gui.editor.diff_card": "실시간 변경 비교 (Before → After)",
        "gui.editor.diff_col_field": "필드",
        "gui.editor.diff_col_before": "원본 (Before)",
        "gui.editor.diff_col_after": "변경 (After)",
        "gui.editor.diff_col_delta": "변화량 (Delta)",
        "gui.editor.diff_col_unit": "단위",
        "gui.editor.reset_btn": "변경사항 초기화",
        "gui.editor.save_btn": "수정된 ROM 저장 (.rom + .json)",
        "gui.editor.send_apply_btn": "바로 안전 적용 탭으로 보내기 →",
        "gui.editor.open_rom_title": "편집할 VBIOS ROM 열기",
        "gui.editor.status_loaded": "편집기 로드 완료: {name} ({fmt})",
        "gui.editor.status_reset": "편집 변경사항을 원본 값으로 초기화했습니다.",
        "gui.editor.err_load_first": "먼저 ROM 파일을 불러오세요.",
        "gui.editor.err_protected": "'{name}'은(는) 워크스페이스 원본/기존 수정본 보호 파일입니다.\n다른 파일 이름으로 저장해 주세요.",
        "gui.editor.err_protected_title": "보호된 파일명",
        "gui.editor.err_validate_title": "수정 검증 실패",
        "gui.editor.save_rom_title": "수정된 VBIOS ROM 저장",
        "gui.editor.save_ok_title": "저장 완료",
        "gui.editor.save_ok_msg": "수정된 ROM 및 사이드카 JSON이 저장되었습니다.\n\nROM: {rom}\nJSON: {json}\nSHA-256: {sha}",
        "gui.editor.status_saved": "저장 완료: {rom} + {json}",
        "gui.editor.edited_suffix": "{name} (수정됨)",
        "gui.editor.open_sidecar_title": "사이드카 JSON 열기",
        "gui.editor.sidecar_fail_title": "사이드카 로드 실패",
        "gui.editor.sidecar_summary_title": "사이드카 JSON 요약",

        # ------------------------------------------------------------------
        # GUI Tab 3: Safe Apply & Rollback
        # ------------------------------------------------------------------
        "gui.apply.dry_run_title": "DRY-RUN 안전 모드 활성",
        "gui.apply.dry_run_msg": (
            "현재 DRY-RUN 시뮬레이션 모드로 실행 중입니다. 실제 HKLM 레지스트리, RunOnce, Windows 재부팅은 실행되지 않습니다."
        ),
        "gui.apply.target_card": "적용 대상 ROM 및 PCIR/NPDE 이미지 체인",
        "gui.apply.pick_rom_btn": "적용할 ROM 파일 선택",
        "gui.apply.pick_edited_btn": "orig_backup-edited.rom 불러오기",
        "gui.apply.no_target": "선택된 ROM 없음 (편집기에서 보내거나 파일을 선택하세요)",
        "gui.apply.kv_target": "대상 ROM",
        "gui.apply.kv_ver": "내장 / 실행 VBIOS 버전",
        "gui.apply.kv_chain": "PCIR/NPDE 체인 범위",
        "gui.apply.kv_sha": "체인 SHA-256",
        "gui.apply.kv_fw_policy": "펌웨어 모드 정책",
        "gui.apply.fw_policy_text": "드라이버 616.56+ 기본 모드 사용 — EnableGpuFirmware=0x11 절대 설정 안 함 (기존 값 보존)",
        "gui.apply.chain_val": "0x{start:X} .. 0x{end:X}  ({length:,} 바이트, 계열: {family})",
        "gui.apply.chain_fail": "추출 실패: {err}",
        "gui.apply.ver_pair": "ROM: {rom}  |  실행 중 GPU: {live}",
        "gui.apply.ver_not_detected": "미감지",
        "gui.apply.pf_card": "7단계 사전 안전 검증 (Pre-Flight Checks)",
        "gui.apply.pf1_title": "1. 관리자 권한 확인",
        "gui.apply.pf2_title": "2. 지원 드라이버 버전 (>= 616.56)",
        "gui.apply.pf3_title": "3. 활성 GPU 레지스트리 키 매핑",
        "gui.apply.pf4_title": "4. PCI ID & PCIR/NPDE 체인 검증",
        "gui.apply.pf5_title": "5. GB20x 무결성(SHA-384/체크섬)",
        "gui.apply.pf6_title": "6. 실시간 VBIOS 버전 일치 확인",
        "gui.apply.pf7_title": "7. Windows 빠른 시작(Fast Startup)",
        "gui.apply.pf_admin_ok": "관리자 권한으로 실행 중입니다.",
        "gui.apply.pf_admin_warn": "현재 일반 사용자 권한입니다.{note}",
        "gui.apply.pf_admin_note_dry": " (DRY-RUN에서는 시뮬레이션 허용)",
        "gui.apply.pf_admin_note_real": " (실제 적용 시 관리자 권한 필요)",
        "gui.apply.pf_admin_rec": "대시보드 탭의 '관리자 권한으로 다시 실행' 버튼을 사용하세요.",
        "gui.apply.pf_drv_none": "활성 GPU 정보를 읽을 수 없습니다.",
        "gui.apply.pf_drv_ok": "NVIDIA 드라이버 {ver} (>= 616.56 지원됨, EnableGpuFirmware 미수정).",
        "gui.apply.pf_drv_fail": "드라이버 {ver}은(는) 616.56 미만으로 지원되지 않습니다.",
        "gui.apply.pf_key_ok": "HKLM\\{reg_key}{stale}",
        "gui.apply.pf_key_stale": " | 무시된 비활성 키: {keys}",
        "gui.apply.pf_key_fail": "활성 PnP 장치의 DEVPKEY_Device_Driver 키를 확인할 수 없습니다.",
        "gui.apply.pf_chain_none": "아직 적용할 ROM 파일이 선택되지 않았습니다.",
        "gui.apply.pf_chain_ok": "단일 레거시 이미지 및 체인 유효 (0x{start:X}..0x{end:X}, {length:,} B, {family}).",
        "gui.apply.pf_chain_fail": "유효한 PCIR/NPDE 체인을 추출하지 못했습니다.",
        "gui.apply.pf_integ_none": "ROM 파일 미선택.",
        "gui.apply.pf_integ_ok": "{count}개 오브젝트 SHA-384, 디렉터리 SHA-384 및 PCIR/NPDS 체크섬 통과.",
        "gui.apply.pf_integ_fail": "무결성 오류 감지: bad_objects={bad}, dir_sha={dir_ok}",
        "gui.apply.pf_integ_warn": "GB20x v3 구조가 아니거나 확인 불가: {err}",
        "gui.apply.pf_ver_none": "ROM 파일 미선택.",
        "gui.apply.pf_ver_cant": "버전 문자열 자동 비교 불가 (ROM={rom}, Live={live}).",
        "gui.apply.pf_ver_ok": "실시간 VBIOS({live})와 ROM 내장 버전({rom})이 일치합니다.",
        "gui.apply.pf_ver_warn": "주의: ROM 버전({rom}) ≠ 실시간 GPU VBIOS({live})! 다른 장치/서브시스템 백업일 수 있습니다.",
        "gui.apply.pf_fs_on": "빠른 시작(HiberbootEnabled=1) 켜짐 — 일반 종료 금지, 반드시 '다시 시작(Restart)'을 사용하세요.",
        "gui.apply.pf_fs_off": "빠른 시작 꺼짐 (권장 설정).",
        "gui.apply.pf_fs_unknown": "빠른 시작 설정을 확인할 수 없습니다.",
        "gui.apply.admin_hint_write": "※ 실제 레지스트리 쓰기(적용/복구)를 실행하려면 관리자 권한으로 다시 실행해야 합니다.",
        "gui.apply.admin_hint_block": "※ '차단' 항목을 해결해야 안전 적용 버튼이 활성화됩니다.",
        "gui.apply.act_card": "적용 / 복구 / 긴급 복구 파일",
        "gui.apply.apply_btn": "안전 적용 (레지스트리 오버라이드 + 재부팅)",
        "gui.apply.unload_btn": "순정 VBIOS 복구",
        "gui.apply.recovery_btn": "안전모드 복구 파일 (.reg/.bat · 플래시리스 전용)",
        "gui.apply.log_card": "실행 로그 (Execution Console)",
        "gui.apply.clear_log_btn": "로그 지우기",
        "gui.apply.log_placeholder": "사전 검증 및 적용/복구 작업 로그가 여기에 표시됩니다.",
        "gui.apply.pick_rom_title": "적용할 VBIOS ROM 선택",
        "gui.apply.log_rom_loaded": "적용 대상 ROM 로드됨: {label} ({size:,} 바이트)",
        "gui.apply.cannot_apply_title": "적용 불가",
        "gui.apply.cannot_apply_msg": "활성 GPU 정보와 유효한 ROM 체인이 필요합니다.",
        "gui.apply.after_pwr_rom_policy": "ROM 내부 정책 기준",
        "gui.apply.log_apply_cancelled": "사용자가 적용 확인 창에서 취소했습니다.",
        "gui.apply.log_recovery_created": "긴급 복구 파일 생성 완료: {reg}, {bat}",
        "gui.apply.log_pending_saved": "검증 기대 상태 저장: {path}",
        "gui.apply.log_runonce": "RunOnce 등록 완료{tag}: {cmd}",
        "gui.apply.log_apply_ok": "레지스트리 적용 성공{tag}: HKLM\\{reg_key}, size={size:,} B, SHA-256={sha}..., readback={rb}",
        "gui.apply.log_removed_override": "충돌 romOverride 키 제거됨: {keys}",
        "gui.apply.log_apply_err": "[오류] 적용 실패: {exc}",
        "gui.apply.apply_fail_title": "안전 적용 실패",
        "gui.apply.status_applied": "레지스트리 오버라이드 적용 완료",
        "gui.apply.status_applied_reboot": "레지스트리 오버라이드 적용 완료 — 다시 시작 필요",
        "gui.apply.apply_done_title": "적용 완료",
        "gui.apply.apply_done_msg": (
            "레지스트리 오버라이드 적용이 완료되었습니다.\n"
            "반영을 위해 반드시 Windows '다시 시작(Restart)'을 실행해 주세요.\n"
            "(빠른 시작이 켜져 있으면 일반 종료 후 켜기는 적용되지 않습니다.)"
        ),
        "gui.apply.cannot_unload_title": "복구 불가",
        "gui.apply.cannot_unload_msg": "활성 GPU 레지스트리 키를 확인할 수 없습니다.",
        "gui.apply.unload_admin_msg": "레지스트리 오버라이드 해제에는 관리자 권한이 필요합니다.",
        "gui.apply.log_unload_cancelled": "사용자가 원본 복구(Unload)를 취소했습니다.",
        "gui.apply.log_unload_ok": "오버라이드 해제 완료{tag}: vbios 삭제={deleted}, EnableGpuFirmware 처리={fw_act}",
        "gui.apply.log_unload_pending": "복구 확인용 pending_verification.json 및 RunOnce 등록 완료.",
        "gui.apply.log_unload_err": "[오류] 언로드 실패: {exc}",
        "gui.apply.unload_fail_title": "원본 복구 실패",
        "gui.apply.status_unloaded": "원본 복구(Unload) 완료 — 다시 시작 필요",
        "gui.apply.cannot_gen_title": "생성 불가",
        "gui.apply.gen_fail_title": "긴급 복구 파일 생성 실패",
        "gui.apply.log_recovery_manual": "안전모드 긴급 복구 파일 생성: {reg} / {bat}",
        "gui.apply.gen_ok_title": "긴급 복구 파일 생성 완료",
        "gui.apply.gen_ok_msg": (
            "안전모드 긴급 복구 스크립트가 생성되었습니다:\n\n"
            "• {reg}\n"
            "• {bat}\n\n"
            "문제 발생 시 안전모드에서 .bat 파일을 우클릭 → '관리자 권한으로 실행' 후 다시 시작하세요.\n"
            "폴더를 지금 열겠습니까?"
        ),

        # ------------------------------------------------------------------
        # GUI Tab 4: Post-Reboot Verify
        # ------------------------------------------------------------------
        "gui.verify.overall_init_title": "종합 판정: 대기 중",
        "gui.verify.overall_init_msg": "아직 검증이 실행되지 않았습니다. '지금 다시 검증 (Verify)' 버튼을 클릭하세요.",
        "gui.verify.verify_btn": "지금 다시 검증 (Verify)",
        "gui.verify.rollback_btn": "원본 복구 (1-Click Rollback)",
        "gui.verify.export_btn": "진단 리포트 JSON 내보내기",
        "gui.verify.card1_title": "1. 재부팅 및 빠른 시작 확인",
        "gui.verify.card2_title": "2. 레지스트리 오버라이드 무결성",
        "gui.verify.card3_title": "3. 드라이버 버전 및 PnP 상태",
        "gui.verify.card4_title": "4. 실시간 실행 VBIOS 비교 (NvAPI)",
        "gui.verify.card5_title": "5. 실시간 전력 제한 (nvidia-smi / EC)",
        "gui.verify.card6_title": "6. Windows 시스템 이벤트 로그",
        "gui.verify.card_waiting": "검증 대기 중",
        "gui.verify.card_empty": "항목 없음",
        "gui.verify.pwr_card": "적용 전 / 기대 / 실측 전력 한도 비교",
        "gui.verify.pwr_col_item": "항목",
        "gui.verify.pwr_col_before": "적용 전 (Before)",
        "gui.verify.pwr_col_expected": "기대값 (Expected)",
        "gui.verify.pwr_col_after": "현재 실측 (After)",
        "gui.verify.rc_card": "원인 분석 및 권장 조치",
        "gui.verify.rc_placeholder": "검증 실행 후 원인 분석 및 권장 조치가 표시됩니다.",
        "gui.verify.rc_hdr_causes": "[감지된 원인]",
        "gui.verify.rc_hdr_action": "[권장 조치]",
        "gui.verify.ev_card": "상세 진단 증거 / 이벤트 로그",
        "gui.verify.no_pending_title": "검증 대기 기록 없음",
        "gui.verify.no_pending_msg": "state/pending_verification.json 기록이 없고 활성 GPU 정보도 없습니다.",
        "gui.verify.readonly_snapshot": "(읽기 전용 현황 점검)",
        "gui.verify.diag_err_title": "진단 실행 오류",
        "gui.verify.status_done": "진단 완료: {status} — {headline}",
        "gui.verify.export_title": "진단 리포트 JSON 저장",
        "gui.verify.status_exported": "진단 리포트 저장됨: {path}",

        # ------------------------------------------------------------------
        # GUI Tab 5: Live Monitor
        # ------------------------------------------------------------------
        "gui.monitor.start_btn": "모니터링 시작",
        "gui.monitor.pause_btn": "모니터링 일시정지",
        "gui.monitor.clear_btn": "그래프 초기화",
        "gui.monitor.state_paused": "상태: 일시정지 (1초 주기)",
        "gui.monitor.state_running": "상태: 실시간 수집 중 (1초 주기)",
        "gui.monitor.throttle_fmt": "스로틀링: {val}",
        "gui.monitor.kpi_pwr": "소비 전력",
        "gui.monitor.kpi_tmp": "온도",
        "gui.monitor.kpi_gr": "코어 클럭",
        "gui.monitor.kpi_mem": "메모리 클럭",
        "gui.monitor.kpi_util": "GPU / VRAM",
        "gui.monitor.kpi_ps": "P-State",
        "gui.monitor.plot_pwr_title": "소비 전력 (W) vs 실제 제한 / 최대 한도",
        "gui.monitor.plot_temp_title": "GPU 온도 (°C)",
        "gui.monitor.plot_clk_title": "코어 / 메모리 클럭 (MHz)",
        "gui.monitor.plot_x_label": "샘플 (최근 120초)",
        "gui.monitor.curve_pwr": "소비 전력",
        "gui.monitor.curve_enf": "실제 제한 (Enforced)",
        "gui.monitor.curve_max": "최대 한도 (Max)",
        "gui.monitor.curve_temp": "온도",
        "gui.monitor.curve_gr": "코어 클럭",
        "gui.monitor.curve_mem": "메모리 클럭",
        "gui.monitor.pl_card": "런타임 전력 한도 조절 (nvidia-smi -pl)",
        "gui.monitor.pl_target_lbl": "목표 전력 한도:",
        "gui.monitor.pl_apply_btn": "전력 한도 적용",
        "gui.monitor.pl_range_waiting": "허용 범위: GPU 정보 확인 대기",
        "gui.monitor.pl_range_none": "허용 범위: GPU 미감지",
        "gui.monitor.pl_range_fmt": "허용 범위: {lo:.1f} W ~ {hi:.1f} W (현재 Enforced: {enf})",
        "gui.monitor.pl_note": (
            "안내: 런타임 전력 한도 변경은 관리자 권한이 필요하며 재부팅 시 기본값으로 초기화됩니다. "
            "노트북 GPU에서는 VBIOS/EC 정책에 따라 nvidia-smi -pl이 지원되지 않거나 제한될 수 있습니다."
        ),
        "gui.monitor.pl_dry_run_msg": "[DRY-RUN] 실제 실행하지 않음: nvidia-smi -i {idx} -pl {watts:.1f}",
        "gui.monitor.pl_admin_msg": "런타임 전력 한도(nvidia-smi -pl) 변경은 관리자 권한이 필요합니다.",
        "gui.monitor.pl_status_ok": "전력 한도 설정 성공: {watts:.1f}W",
        "gui.monitor.pl_ok_title": "전력 한도 적용 완료",
        "gui.monitor.pl_fail_title": "전력 한도 적용 실패",

        # Edge-case hardening & compact dialog keys
        "flash.err.low_battery": "SPI 플래시 차단: 배터리 잔량이 {pct:.0f}%이며 전원이 연결되어 있지 않습니다(최소 20% 필요, AC 어댑터 연결 강력 권장).",
        "flash.err.pci_mismatch": "SPI 플래시 차단: ROM PCI ID({rom_pci})가 현재 GPU PCI ID({gpu_pci})와 일치하지 않습니다.",
        "flash.err.rom_changed_on_disk": "SPI 플래시 중단: 앱에 로드한 이후 디스크의 ROM 파일이 변경되었습니다. 다시 로드해 검증하세요.",
        "flash.err.flash_in_progress": "다른 SPI 플래시 작업이 이미 진행 중입니다. 완료될 때까지 기다려 주세요.",
        "flash.err.timeout": "nvflash64 실행이 {secs}초 동안 응답하지 않아 중단되었습니다. EEPROM 쓰기 중일 수 있으므로 PC 전원을 끄지 마시고 로그를 확인하세요.",
        "flash.log.battery_warn": "경고: 배터리 전원({pct:.0f}%)으로 동작 중입니다. 플래싱 전 AC 어댑터를 연결하세요.",
        "flash.log.staged_ascii": "경로에 비-ASCII 문자가 포함되어 임시 ASCII 경로({path})로 스테이징했습니다.",
        "gui.common.rom_empty": "선택한 ROM 파일이 비어 있습니다(0바이트).",
        "gui.common.rom_too_large": "선택한 ROM 파일이 안전 한도(16 MiB)를 초과합니다({size:,}바이트).",
        "gui.common.rom_not_file": "선택한 경로가 일반 파일이 아닙니다: {path}",
        "gui.common.power_ac": "AC 전원 연결됨",
        "gui.common.power_desktop": "AC 전원 (데스크톱)",
        "gui.common.power_battery": "배터리 {pct:.0f}% (미연결)",
        "gui.common.power_battery_low": "배터리 {pct:.0f}% — 부족! AC 연결 필요",
        "gui.dashboard.kv_power": "전원 상태",
        "gui.apply.mode_spi_pci_mismatch": "ROM PCI ID({rom_pci})가 현재 GPU({gpu_pci})와 다릅니다.",
        "gui.apply.spi_low_battery_title": "배터리 잔량 부족",
        "gui.apply.spi_battery_warn": "배터리 전원({pct:.0f}%) 상태입니다. 플래싱 전 AC 어댑터 연결을 강력 권장합니다.",
        "gui.apply.spi_subsys_warn": "ROM Subsystem ID({rom_sub})가 현재 GPU({gpu_sub})와 다릅니다. 동일한 보드용 정식 ROM인지 확인하세요.",
        "gui.dialog.apply.compact_note": "EnableGpuFirmware 값은 변경하지 않고 보존합니다. 드라이버 616.56 이상에서 0x11을 강제하지 않습니다.",
        "gui.dialog.spi.battery_title": "배터리 전원 경고",
        "gui.dialog.spi.subsys_title": "Subsystem ID 안내",
        "gui.window.flash_close_block_title": "플래시 진행 중",
        "gui.window.flash_close_block_msg": "정식 SPI 플래시 작업이 진행 중입니다. 지금 창을 닫으면 드라이버 복구가 중단될 수 있습니다. 완료될 때까지 기다려 주세요.",
        "gui.monitor.state_offline": "GPU 오프라인/절전 상태 — 텔레메트리 재시도 중...",
        "gui.apply.spi_subsys_override_chk": "Subsystem ID 불일치 허용 (-6, 동일 GPU 칩의 공식 서명 ROM 전용)",
        "gui.apply.spi_subsys_mismatch_hint": "Subsystem ID 불일치 감지: ROM {rom_sub} → GPU {gpu_sub}. 전원·냉각 설계가 호환되는 공식 ROM일 때만 -6 옵션을 체크하세요.",
        "gui.apply.spi_subsys_active_badge": "-6 Subsystem 허용",
        "gui.dialog.spi.kv_cmd_subsys": "실행 명령 (-6 포함)",
        "gui.dialog.spi.subsys_active_body": "'-6' Subsystem ID 불일치 허용 옵션이 켜져 있습니다 (ROM {rom_sub} → GPU {gpu_sub}). 동일 GPU 모델 및 전원/냉각 설계와 호환되는 공식 서명 ROM인지 확인하세요.",
        "gui.dialog.spi.kv_subsys": "Subsystem ID",
        "gui.dialog.spi.next_card": "실행 후 진행 단계",
        "gui.dialog.spi.next_body": (
            "• 1단계: backups/ 폴더에 전체 SPI 백업(--save) 저장\n"
            "• 2단계: 공식 nvflash64로 검증된 서명 ROM 플래싱\n"
            "• 3단계: 드라이버 정상 상태 확인 후 필요 시 다시 시작"
        ),
        "gui.dialog.apply.next_card": "적용 후 진행 단계",
        "gui.dialog.apply.next_body": (
            "• 1단계: 안전모드 긴급 복구 파일(.reg/.bat) 선 생성\n"
            "• 2단계: 활성 HKLM 레지스트리 키에 체인 기록\n"
            "• 3단계: 다시 시작 후 6단계 자동 검증 실행"
        ),
        "gui.editor.diff_empty": "변경 사항이 없습니다 — 위 항목을 조정하면 원본 → 변경 비교가 표시됩니다.",
        "gui.monitor.throttle_none": "없음 (0x0)",
        "tip.apply.spi_subsys_chk": "동일한 GPU 칩에 Subsystem ID만 다른 공식 서명 ROM을 덮어쓸 수 있도록\nnvflash64의 '-6' 옵션을 추가합니다.\n수정/미서명 ROM이나 다른 GPU 모델은 여전히 안전하게 차단됩니다.",
        "tip.dlg.spi_cmd": "실제로 실행될 nvflash64 명령어입니다.\n서명 우회 옵션(-4/-5/--protectoff/--overrideid)은 절대 포함되지 않습니다.",

        # New localized labels replacing hardcoded strings
        "gui.verify.pwr_row_default": "기본 전력 한도 (W)",
        "gui.verify.pwr_row_max": "최대 전력 한도 (W)",
        "gui.verify.pwr_row_enforced": "실제 제한 전력 (W)",
        "gui.apply.power_pair": "기본 {d} / 최대 {m}",
        "gui.editor.readonly_tag": "{fam} (읽기 전용)",

        # Beginner-friendly 1-second hover tooltips
        "tip.hdr.gpu": "현재 선택된 NVIDIA 그래픽카드입니다.\nPCI ID(예: 10de:2d18)는 GPU 모델을 고유하게 구분합니다.",
        "tip.hdr.driver": "현재 설치된 NVIDIA 그래픽 드라이버 버전입니다.\n플래시리스 VBIOS 적용은 616.56 이상이 필요합니다.",
        "tip.hdr.regkey": "현재 GPU가 실제로 사용하는 Windows 레지스트리 경로입니다.\n예전 그래픽카드나 유령 항목은 자동으로 무시합니다.",
        "tip.hdr.override": "이 GPU에 플래시리스 VBIOS 오버라이드가\n레지스트리에 저장되어 있는지 표시합니다.",
        "tip.tab.dashboard": "1단계: GPU 상태와 Windows 설정을 확인하고,\n원본 VBIOS ROM을 안전하게 백업합니다.",
        "tip.tab.editor": "2단계: RTX 50(GB20x) ROM의 전력/온도 한도를 수정하거나,\nGTX 10~RTX 60+ 모든 세대의 ROM 구조를 확인합니다.",
        "tip.tab.apply": "3단계: 안전 점검을 실행한 뒤 플래시리스 오버라이드(안전) 또는\n공식 서명 ROM 직접 플래싱으로 적용합니다.",
        "tip.tab.verify": "4단계: 재부팅 후 수정 사항이 제대로 반영됐는지 확인하고,\n문제가 생겼다면 원인과 해결 방법을 안내합니다.",
        "tip.tab.monitor": "5단계: GPU 소비 전력, 온도, 클럭을 실시간 그래프로\n확인하여 설정이 잘 동작하는지 점검합니다.",
        "tip.dash.gpu_select": "점검하거나 수정할 NVIDIA GPU를 선택합니다.\n내장+외장 그래픽 노트북이나 멀티 GPU 환경에서 유용합니다.",
        "tip.dash.pci": "GPU 고유 번호(벤더:디바이스), 버스 주소, 아키텍처 계열입니다.\n(예: GB20x = RTX 50 시리즈)",
        "tip.dash.subsys": "노트북·그래픽카드 제조사 구분 ID(Subsystem ID)입니다.\n내 모델에 맞는 ROM인지 확인할 때 참고합니다.",
        "tip.dash.vbios": "현재 GPU에서 실제로 동작 중인 VBIOS 펌웨어 버전입니다.",
        "tip.dash.driver": "NVIDIA 드라이버 버전과 장치 관리자 상태입니다.\nStatus=OK, Problem=0이면 정상 작동 중입니다.",
        "tip.dash.active_key": "현재 연결되어 작동 중인 GPU의 실제 레지스트리 경로입니다.\n수정은 반드시 이 활성 키에만 이루어집니다.",
        "tip.dash.stale_keys": "이전 장치나 드라이버 업데이트로 남은 비활성 레지스트리 키입니다.\n이 프로그램은 비활성 키를 절대 수정하지 않습니다.",
        "tip.dash.override": "레지스트리에 오버라이드 VBIOS가 등록되어 있는지 보여줍니다.\n적용·해제는 Windows '다시 시작' 후에 반영됩니다.",
        "tip.dash.fw": "GSP 펌웨어 관련 레지스트리 값입니다.\n안전을 위해 기존 값을 절대 변경하지 않고 그대로 보존합니다.",
        "tip.dash.fast_startup": "Windows '빠른 시작'이 켜져 있으면 종료 후 켜기 시 드라이버를\n새로 읽지 않습니다. 적용/복구 시 반드시 '다시 시작'을 사용하세요.",
        "tip.dash.admin": "레지스트리 수정, nvflash64 실행, 전력 한도 변경에는\n관리자 권한이 필요합니다.",
        "tip.dash.power": "AC 어댑터 연결 여부와 배터리 잔량입니다.\n배터리 20% 미만(미연결)일 때는 벽돌 방지를 위해 플래싱을 차단합니다.",
        "tip.dash.refresh": "GPU 정보, 드라이버 상태, 레지스트리 키, 전원 상태를 다시 조회합니다.",
        "tip.dash.elevate": "관리자 권한(UAC 승인)으로 새 창을 실행하고,\n현재 일반 권한 창은 자동으로 닫습니다.",
        "tip.dash.compat_extract": "이 GPU에서 VBIOS ROM을 파일로 추출할 수 있는지 표시합니다.",
        "tip.dash.compat_inspect": "ROM의 구조와 체크섬을 읽어 보여줄 수 있는지 표시합니다.\n(GTX 10 ~ RTX 60+ 전 세대 지원)",
        "tip.dash.compat_edit": "전력·온도 직접 편집은 현재 RTX 50(GB20x) v3 ROM을 지원합니다.\n다른 세대는 읽기 전용 검사기로 열립니다.",
        "tip.dash.compat_load": "이 GPU 세대가 Windows 플래시리스 레지스트리 오버라이드를\n지원하는지 표시합니다(RTX 20 Turing 이상 필요).",
        "tip.dash.kpi_default": "부팅 시 GPU가 기본적으로 사용하는 전력 한도(W)입니다.",
        "tip.dash.kpi_min": "VBIOS에 설정된 최소 전력 하한값(W)입니다.",
        "tip.dash.kpi_max": "VBIOS에 기록된 최대 전력 상한값(W)입니다.\n노트북은 제조사 EC 제한 때문에 실제 한도가 더 낮을 수 있습니다.",
        "tip.dash.kpi_enforced": "현재 드라이버와 노트북 제어기(EC)가 실제로 허용하는\n최대 전력 한도(W)입니다.",
        "tip.dash.kpi_temp": "현재 GPU 코어 온도(°C)입니다.",
        "tip.dash.extract_nvapi": "별도 도구 없이 NVIDIA 내장 기능(NvAPI)으로 빠르게 백업합니다.\n일부 드라이버에서는 앞부분만 잘려 저장될 수 있습니다.",
        "tip.dash.extract_spi": "nvflash64.exe(--save)로 전체 SPI ROM을 완전히 백업합니다(권장).\n읽기 전용으로만 동작하며 GPU를 건드리지 않습니다.",
        "tip.dash.open_rom": "저장된 .rom 또는 .bin VBIOS 파일을 열어 검사하거나 편집합니다.",
        "tip.dash.nvflash": "nvflash64.exe 파일 위치를 지정합니다.\n전체 읽기 전용 백업과 공식 서명 ROM 플래싱에 사용됩니다.",
        "tip.dash.vault": "backups/ 폴더와 보호된 원본 파일 목록입니다.\n'불러오기'를 누르면 편집기 탭으로 열립니다.",
        "tip.edit.open": "컴퓨터에 저장된 VBIOS ROM 파일을 불러옵니다.\n원본 파일은 직접 덮어쓰지 않아 안전합니다.",
        "tip.edit.sidecar": "이 프로그램이 생성한 .rom.json 기록 파일을 열어\n어느 값이 어떻게 바뀌었는지 확인합니다.",
        "tip.edit.obj_sha": "GB20x 내부 오브젝트 각각의 SHA-384 무결성 검사 결과입니다.\n적용 전 모두 정상(OK)이어야 합니다.",
        "tip.edit.dir_sha": "GB20x 디렉터리 테이블의 SHA-384 무결성 검사 결과입니다.\n저장할 때 자동으로 다시 계산됩니다.",
        "tip.edit.csum": "PCIR/NPDS 이미지 헤더의 8비트 체크섬입니다.\n드라이버가 정상 인식하려면 0x00(정상)이어야 합니다.",
        "tip.edit.ro_card": "안전을 위해 수정이 잠겨 있는 보호 필드입니다.\n현재 값 참고용으로만 표시됩니다.",
        "tip.edit.diff_card": "저장하거나 적용하기 전에 원본과 수정값을\n실시간으로 비교해 보여줍니다.",
        "tip.edit.reset": "수정 중인 값을 모두 취소하고 원본 값으로 되돌립니다.",
        "tip.edit.save": "수정한 ROM과 변경 기록(.json)을 함께 저장합니다.\n보호된 원본 파일명으로는 덮어쓸 수 없습니다.",
        "tip.edit.send_apply": "파일로 저장하지 않고도 현재 수정 내용을 바로\n'안전 적용' 탭으로 보내 점검 및 적용합니다.",
        "tip.apply.target": "현재 점검 및 적용 대상으로 선택된 ROM 파일 또는 수정본입니다.",
        "tip.apply.chain": "전체 ROM에서 드라이버가 실제로 읽는 PCIR/NPDE 구간입니다.\n플래시리스 적용 시 이 구간만 레지스트리에 저장됩니다.",
        "tip.apply.fw_policy": "616.56 이상 드라이버는 기본 모드에서 오버라이드를 읽습니다.\nEnableGpuFirmware=0x11 강제는 충돌 위험이 있어 사용하지 않습니다.",
        "tip.apply.sig_badge": "이 ROM이 온전한 NVIDIA 공식 서명 파일인지 표시합니다.\n수정된 ROM은 플래시리스 방식만 사용할 수 있습니다.",
        "tip.apply.sig_verify": "읽기 전용 'nvflash64 --version'으로 헤더와 서명을 점검합니다.\nGPU에 아무것도 쓰지 않으므로 안전합니다.",
        "tip.apply.mode_flashless": "권장 안전 방식: Windows 레지스트리에 넣어 메모리에서만\n적용합니다. 벽돌 위험이 없고 수정된 ROM도 사용할 수 있습니다.",
        "tip.apply.mode_spi": "온전한 공식 서명 ROM만 nvflash64 --auto로 칩에 직접 기록합니다.\n수정/미서명 ROM은 자동으로 차단됩니다.",
        "tip.apply.pf1": "관리자 권한으로 실행 중인지 확인합니다.",
        "tip.apply.pf2": "NVIDIA 드라이버가 616.56 이상인지 확인합니다.",
        "tip.apply.pf3": "현재 활성 GPU 레지스트리 키를 정확히 찾았고\n비활성 유령 키가 제외되었는지 확인합니다.",
        "tip.apply.pf4": "ROM의 PCI ID가 내 GPU와 일치하는지,\nPCIR/NPDE 이미지 체인이 온전한지 확인합니다.",
        "tip.apply.pf5": "GB20x v3 오브젝트 SHA-384와 체크섬 무결성을 확인합니다.",
        "tip.apply.pf6": "불러온 ROM 버전과 현재 실행 중인 VBIOS 버전을 비교합니다.\n다른 기종의 백업을 쓰면 Code 43 오류가 날 수 있습니다.",
        "tip.apply.pf7": "Windows 빠른 시작 상태를 확인합니다.\n켜져 있으면 일반 종료 대신 반드시 '다시 시작'을 선택하세요.",
        "tip.apply.apply_btn": "스크롤 없는 확인 창을 열고, 복구 파일 생성 →\n레지스트리 적용 → 재부팅 안내 순서로 진행합니다.",
        "tip.apply.spi_btn": "SPI 플래싱 확인 창을 열고, 사전 전체 백업 후\n공식 nvflash64 --auto를 드라이버 보호와 함께 실행합니다.",
        "tip.apply.unload_btn": "레지스트리 오버라이드를 삭제하여 재부팅 후\n원래 그래픽카드 순정 VBIOS로 돌아갑니다.",
        "tip.apply.recovery_btn": "부팅 문제에 대비해 안전모드 복구 파일(.reg/.bat)을 만듭니다.\n문제 시 안전모드에서 .bat 파일을 관리자 권한으로 실행하세요.",
        "tip.apply.console": "사전 점검 결과, nvflash64 출력, 작업 로그가\n실시간으로 기록되는 영역입니다.",
        "tip.verify.run": "현재 GPU와 레지스트리 상태를 기준으로\n6가지 검증 항목을 지금 다시 실행합니다.",
        "tip.verify.rollback": "레지스트리 오버라이드를 즉시 제거하고\n순정 VBIOS로 복귀하기 위한 재부팅을 안내합니다.",
        "tip.verify.export": "진단 결과 전체를 JSON 파일로 저장합니다.\n문제 분석이나 공유 시 활용할 수 있습니다.",
        "tip.verify.card1": "적용 후 정상 '다시 시작'이 되었는지,\n빠른 시작이 켜져 있는지 확인합니다.",
        "tip.verify.card2": "레지스트리의 vbios 값이 적용 당시 SHA-256과\n정확히 일치하는지 확인합니다.",
        "tip.verify.card3": "드라이버 버전과 장치 관리자 상태(PnP)를 검사하여\nCode 43 / Code 31 오류 여부를 확인합니다.",
        "tip.verify.card4": "NvAPI로 메모리의 실제 VBIOS를 읽어\n적용한 체인과 바이트 단위로 비교합니다.",
        "tip.verify.card5": "기대 전력 한도와 실측 한도를 비교해\n노트북 EC/Dynamic Boost 제한 여부를 판단합니다.",
        "tip.verify.card6": "적용 이후 Windows 이벤트 로그에 드라이버 리셋\n(nvlddmkm / Display / nvpcf) 오류가 있었는지 확인합니다.",
        "tip.verify.pwr_table": "적용 전, ROM 기대값, 현재 실측 전력 한도를\n한눈에 비교하는 표입니다.",
        "tip.verify.rc": "감지된 문제 원인과 초보자도 따라 할 수 있는\n권장 조치를 쉬운 말로 안내합니다.",
        "tip.verify.ev": "레지스트리, NvAPI, nvidia-smi, 이벤트 로그에서\n수집한 상세 진단 근거 데이터입니다.",
        "tip.mon.toggle": "1초 간격 실시간 GPU 모니터링을 시작하거나 일시정지합니다.\n다른 탭으로 이동하면 자동으로 일시정지됩니다.",
        "tip.mon.clear": "차트에 쌓인 기록과 상단 수치 표시를 초기화합니다.",
        "tip.mon.throttle": "현재 GPU 성능이 제한되는 이유를 나타냅니다.\n(0x0 = 정상/제한 없음, 다른 값 = 전력·온도·유휴 제한)",
        "tip.mon.kpi_pwr": "현재 GPU 실시간 소비 전력(W)입니다.",
        "tip.mon.kpi_tmp": "현재 GPU 코어 온도(°C)입니다.",
        "tip.mon.kpi_gr": "현재 GPU 코어 동작 클럭(MHz)입니다.",
        "tip.mon.kpi_mem": "현재 비디오 메모리(VRAM) 동작 클럭(MHz)입니다.",
        "tip.mon.kpi_util": "현재 GPU 코어 / 메모리 컨트롤러 사용률(%)입니다.",
        "tip.mon.kpi_ps": "현재 GPU 전력 단계입니다(P0=최고 성능, P8=유휴 절전).",
        "tip.mon.plot_pwr": "실시간 소비 전력과 Enforced/Max 한도를 함께 그립니다.",
        "tip.mon.plot_temp": "최근 120초 동안의 GPU 온도 변화를 보여줍니다.",
        "tip.mon.plot_clk": "최근 120초 동안의 코어·메모리 클럭 변화를 보여줍니다.",
        "tip.mon.pl_control": "nvidia-smi -pl로 전력 한도를 임시 변경합니다.\n관리자 권한이 필요하며 재부팅하면 기본값으로 돌아갑니다.",
        "tip.dlg.auto_reboot": "체크하면 작업 완료 후 언제든 취소할 수 있는\n15초 재부팅 카운트다운이 자동으로 시작됩니다.",
        "tip.dlg.confirm_apply": "오른쪽 안전 확인 4개 항목을 모두 체크해야 활성화됩니다.",
        "tip.dlg.confirm_spi": "오른쪽 안전 확인 4개 항목을 모두 체크해야 활성화됩니다.",
    },
}


def get_language() -> str:
    """Return active language code ('en' or 'ko')."""
    return _current_lang


def _resolve_settings_path(settings_path: Path | None) -> Path:
    return settings_path if settings_path is not None else _DEFAULT_SETTINGS_PATH


def load_setting(key: str, default: object = None, settings_path: Path | None = None) -> object:
    """Read an arbitrary key from settings.json without raising."""
    path = _resolve_settings_path(settings_path)
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and key in data:
                return data[key]
    except (OSError, json.JSONDecodeError, ValueError):
        pass
    return default


def save_setting(key: str, value: object, settings_path: Path | None = None) -> None:
    """Atomically persist an arbitrary key into settings.json without raising on read-only paths."""
    path = _resolve_settings_path(settings_path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload: dict[str, object] = {}
        if path.exists():
            try:
                existing = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(existing, dict):
                    payload.update(existing)
            except (OSError, json.JSONDecodeError, ValueError):
                pass
        if value is None:
            payload.pop(key, None)
        else:
            payload[key] = value
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


def load_saved_language(settings_path: Path | None = None) -> str:
    """Load persisted language preference, falling back to DEFAULT_LANG ('en')."""
    lang = load_setting("language", DEFAULT_LANG, settings_path=settings_path)
    if isinstance(lang, str) and lang in SUPPORTED_LANGS:
        return lang
    return DEFAULT_LANG


def _save_language(lang: str, settings_path: Path | None = None) -> None:
    save_setting("language", lang, settings_path=settings_path)


def register_language_listener(callback: Callable[[str], None]) -> None:
    """Register a callback invoked whenever the active language changes."""
    if callback not in _listeners:
        _listeners.append(callback)


def unregister_language_listener(callback: Callable[[str], None]) -> None:
    """Unregister a previously registered language listener."""
    try:
        _listeners.remove(callback)
    except ValueError:
        pass


def set_language(
    lang: str,
    *,
    persist: bool = False,
    settings_path: Path | None = None,
) -> str:
    """Set active language ('en' or 'ko'), optionally persisting to settings.json."""
    global _current_lang
    norm = str(lang).strip().lower()
    if norm not in SUPPORTED_LANGS:
        raise ValueError(f"Unsupported language code: {lang!r} (expected one of {SUPPORTED_LANGS})")
    changed = norm != _current_lang
    _current_lang = norm
    if persist:
        _save_language(norm, settings_path=settings_path)
    if changed:
        for cb in list(_listeners):
            cb(norm)
    return _current_lang


def tr_lang(lang: str, key: str, /, **kwargs: object) -> str:
    """Translate `key` using explicit `lang`, falling back to English then `key`."""
    table = TRANSLATIONS.get(lang) or TRANSLATIONS[DEFAULT_LANG]
    template = table.get(key)
    if template is None:
        template = TRANSLATIONS[DEFAULT_LANG].get(key, key)
    if kwargs:
        return template.format(**kwargs)
    return template


def tr(key: str, /, **kwargs: object) -> str:
    """Translate `key` using the currently active language."""
    return tr_lang(_current_lang, key, **kwargs)
