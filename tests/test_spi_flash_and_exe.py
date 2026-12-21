"""Tests for frozen-exe path handling, ROM signature analysis, official SPI flashing, and driver recovery."""

from __future__ import annotations

import hashlib
import json
import os
import re
import struct
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from nv_vbios_studio import flash_manager, paths, rom_signature
from nv_vbios_studio.diagnostics import (
    InMemoryRunOnceBackend,
    PostRebootDiagnostics,
    StaticEventLogProvider,
)
from nv_vbios_studio.gui.dialogs import SpiFlashConfirmationDialog
from nv_vbios_studio.gui.main_window import MainWindow
from nv_vbios_studio.i18n import TRANSLATIONS, set_language
from nv_vbios_studio.models import GpuAdapterInfo, PendingVerification
from nv_vbios_studio.registry_loader import InMemoryRegistryBackend, VbiosRegistryLoader
from nv_vbios_studio.rom_extractor import ExtractionResult

ROOT = Path(__file__).resolve().parent.parent
ORIG_ROM = ROOT / "orig_backup.rom"
EDITED_ROM = ROOT / "orig_backup-edited.rom"
HANGUL_RE = re.compile(r"[\uAC00-\uD7A3\u1100-\u11FF\u3130-\u318F]")


def _get_app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _make_gpu() -> GpuAdapterInfo:
    return GpuAdapterInfo(
        index=0,
        name="NVIDIA GeForce RTX 5070 Laptop GPU",
        pci_bus_id="00000000:01:00.0",
        vendor_id=0x10DE,
        device_id=0x2D18,
        subsystem_id=0x8E35103C,
        bus_id=1,
        vbios_version="98.06.2a.40.da",
        driver_version="621.47",
        driver_supported=True,
        pnp_instance_id=r"PCI\VEN_10DE&DEV_2D18&SUBSYS_8E35103C\4&0",
        pnp_status="OK",
        pnp_problem_code=0,
        driver_key_subpath=r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}\0002",
        driver_key_index="0002",
        power_default_limit_w=80.0,
        power_min_limit_w=5.0,
        power_max_limit_w=115.0,
        power_enforced_limit_w=90.0,
        fast_startup_enabled=True,
    )


def _make_minimal_rom(device: int = 0x2D18, *, indicator: int = 0x80) -> bytes:
    buf = bytearray(1024)
    buf[0:2] = b"\x55\xAA"
    buf[2] = 2
    pcir = 0x1C
    struct.pack_into("<H", buf, 0x18, pcir)
    buf[pcir : pcir + 4] = b"PCIR"
    struct.pack_into("<HH", buf, pcir + 4, 0x10DE, device)
    struct.pack_into("<H", buf, pcir + 0x0A, 0x18)
    struct.pack_into("<H", buf, pcir + 0x10, 2)
    buf[pcir + 0x14] = 0x00
    buf[pcir + 0x15] = indicator
    buf[-1] = (-sum(buf[:-1])) & 0xFF
    return bytes(buf)


class TestFrozenPaths:
    def test_source_mode_paths(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(sys, "frozen", False, raising=False)
        assert paths.is_frozen() is False
        assert paths.get_app_dir() == ROOT
        cmd = paths.build_self_launch_command(["--post-reboot-verify"])
        assert "run_vbios_studio.py" in cmd
        assert "--post-reboot-verify" in cmd

    def test_frozen_mode_paths(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        fake_exe = tmp_path / "app" / "NVIDIA_VBIOS_Studio.exe"
        fake_meipass = tmp_path / "_MEI123"
        monkeypatch.setattr(sys, "frozen", True, raising=False)
        monkeypatch.setattr(sys, "executable", str(fake_exe))
        monkeypatch.setattr(sys, "_MEIPASS", str(fake_meipass), raising=False)
        assert paths.is_frozen() is True
        assert paths.get_app_dir() == fake_exe.resolve().parent
        assert paths.get_resource_dir() == fake_meipass.resolve()
        cmd = paths.build_self_launch_command(["--post-reboot-verify"])
        assert "NVIDIA_VBIOS_Studio.exe" in cmd
        assert "run_vbios_studio.py" not in cmd
        assert "--post-reboot-verify" in cmd


class TestRomSignatureAnalysis:
    def test_orig_backup_is_likely_official_and_flashable(self) -> None:
        if not ORIG_ROM.is_file():
            pytest.skip("Local reference ROM orig_backup.rom is not included")
        raw = ORIG_ROM.read_bytes()
        res = rom_signature.analyze_rom_signature(raw, rom_path=ORIG_ROM)
        assert res.status == "likely_official_unverified"
        assert res.can_spi_flash is True
        assert res.recommended_mode == "spi_or_flashless"
        assert res.has_nvfw_header is True
        assert res.has_cert_markers is True
        assert res.sidecar_marked_modified is False

    def test_edited_rom_sidecar_blocks_spi_flash(self) -> None:
        if not EDITED_ROM.is_file():
            pytest.skip("Local reference ROM orig_backup-edited.rom is not included")
        raw = EDITED_ROM.read_bytes()
        res = rom_signature.analyze_rom_signature(raw, rom_path=EDITED_ROM)
        assert res.status == "modified_unsigned"
        assert res.can_spi_flash is False
        assert res.recommended_mode == "flashless_only"
        assert res.sidecar_marked_modified is True

    def test_incomplete_shadow_copy_blocked(self) -> None:
        truncated = _make_minimal_rom(indicator=0x00)
        res = rom_signature.analyze_rom_signature(truncated)
        assert res.status == "incomplete_shadow"
        assert res.can_spi_flash is False
        assert res.recommended_mode == "blocked"

    def test_nvflash_version_verified_and_rejected(self, tmp_path: Path) -> None:
        if not ORIG_ROM.is_file():
            pytest.skip("Local reference ROM orig_backup.rom is not included")
        raw = ORIG_ROM.read_bytes()
        fake_exe = tmp_path / "nvflash64.exe"
        fake_exe.write_bytes(b"MZ")

        def runner_ok(cmd: list[str]) -> subprocess.CompletedProcess[str]:
            assert "--version" in cmd
            return subprocess.CompletedProcess(cmd, 0, stdout="Version: 98.06.2A.80.75\nCertificate OK", stderr="")

        def runner_bad(cmd: list[str]) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(cmd, 1, stdout="ERROR: Invalid firmware signature (BIOS Cert Failed)", stderr="")

        ok_res = rom_signature.analyze_rom_signature(raw, rom_path=ORIG_ROM, nvflash_exe=fake_exe, runner=runner_ok)
        assert ok_res.status == "verified_official"
        assert ok_res.nvflash_verified is True
        assert ok_res.can_spi_flash is True

        bad_res = rom_signature.analyze_rom_signature(raw, rom_path=ORIG_ROM, nvflash_exe=fake_exe, runner=runner_bad)
        assert bad_res.status == "modified_unsigned"
        assert bad_res.nvflash_verified is False
        assert bad_res.can_spi_flash is False


class TestFlashManagerAndRecovery:
    def test_official_command_has_zero_bypass_flags(self, tmp_path: Path) -> None:
        fw = tmp_path / "fw.rom"
        cmd = flash_manager.build_nvflash_official_command(Path("nvflash64.exe"), 0, fw)
        assert cmd == ["nvflash64.exe", "--index=0", "--auto", str(fw)]
        assert "-6" not in cmd
        flags_only = [c.lower() for c in cmd[:-1]]
        for forbidden in ("-4", "-5", "--protectoff", "--overrideid", "--override"):
            assert forbidden not in flags_only

        cmd_sub = flash_manager.build_nvflash_official_command(
            Path("nvflash64.exe"), 0, fw, allow_subsys_override=True
        )
        assert cmd_sub == ["nvflash64.exe", "--index=0", "-6", "--auto", str(fw)]
        flags_sub = [c.lower() for c in cmd_sub[:-1]]
        for forbidden in ("-4", "-5", "--protectoff", "--overrideid", "--override"):
            assert forbidden not in flags_sub

    @pytest.mark.parametrize(
        ("rc", "output", "expected_ok", "expected_code"),
        [
            (0, "Update successful.\nA reboot is required.", True, "update_ok"),
            (
                0,
                "WARNING: Firmware image PCI Subsystem ID (103C.8D40)\n"
                "  does not match adapter PCI Subsystem ID (103C.8E35).\n"
                "Overriding the PCI Subsystem ID mismatch.\n"
                "Firmware update successful.",
                True,
                "update_ok",
            ),
            (
                1,
                "Overriding the PCI Subsystem ID mismatch.\nProgress: 97%\nERROR: Invalid firmware signature",
                False,
                "signature_mismatch",
            ),
            (1, "Progress: 97%\nERROR: Invalid firmware signature", False, "signature_mismatch"),
            (1, "ERROR: PCI Subsystem ID mismatch", False, "pci_mismatch"),
            (1, "ERROR: EEPROM is write protected", False, "eeprom_protected"),
            (1, "ERROR: Failed to unload display driver", False, "driver_unload"),
            (2, "Unknown fatal error", False, "generic_error"),
        ],
    )
    def test_parse_nvflash_output(self, rc: int, output: str, expected_ok: bool, expected_code: str) -> None:
        ok, code, summary = flash_manager.parse_nvflash_output(output, rc)
        assert ok is expected_ok
        assert code == expected_code
        assert len(summary) > 0

    def test_recover_display_driver_invokes_pnputil_when_unresponsive(self) -> None:
        calls: list[list[str]] = []
        probe_results = iter([[], [], [_make_gpu()]])

        def fake_runner(cmd: list[str]) -> subprocess.CompletedProcess[str]:
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, stdout="OK", stderr="")

        rec = flash_manager.recover_display_driver(
            r"PCI\VEN_10DE&DEV_2D18&SUBSYS_8E35103C\4&0",
            dry_run=False,
            runner=fake_runner,
            probe_fn=lambda: next(probe_results, [_make_gpu()]),
            poll_timeout_s=2.0,
        )
        assert rec.recovered is True
        assert rec.needs_reboot is False
        assert any("/enable-device" in c for c in calls)
        assert any("/restart-device" in c for c in calls)

    def test_execute_official_spi_flash_refuses_unsigned_rom(self, tmp_path: Path) -> None:
        sig = rom_signature.SignatureAnalysis(
            status="modified_unsigned",
            can_spi_flash=False,
            recommended_mode="flashless_only",
            has_nvfw_header=True,
            has_cert_markers=True,
            sidecar_marked_modified=True,
            nvflash_checked=False,
            nvflash_verified=False,
            nvflash_summary="",
            reasons=["modified"],
        )
        res = flash_manager.execute_official_spi_flash(
            _make_gpu(),
            tmp_path / "edited.rom",
            b"\x00" * 512,
            sig,
            tmp_path / "nvflash64.exe",
            backups_dir=tmp_path / "backups",
            state_dir=tmp_path / "state",
            dry_run=True,
        )
        assert res.ok is False
        assert res.error_code == "cannot_flash"

    def test_execute_official_spi_flash_aborts_if_backup_fails(self, tmp_path: Path) -> None:
        rom_path = tmp_path / "official.rom"
        rom_bytes = _make_minimal_rom()
        rom_path.write_bytes(rom_bytes)
        fake_exe = tmp_path / "nvflash64.exe"
        fake_exe.write_bytes(b"MZ")
        flash_called = False

        sig = rom_signature.SignatureAnalysis(
            status="verified_official",
            can_spi_flash=True,
            recommended_mode="spi_or_flashless",
            has_nvfw_header=True,
            has_cert_markers=True,
            sidecar_marked_modified=False,
            nvflash_checked=True,
            nvflash_verified=True,
            nvflash_summary="OK",
            reasons=[],
        )

        def fail_backup(gpu, backups_dir, exe):
            return ExtractionResult(
                ok=False,
                method="nvflash",
                output_path=None,
                sha256_path=None,
                meta_path=None,
                size=0,
                sha256="",
                pci_id="10de:2d18",
                family="GB20x",
                generation_label="Blackwell",
                vbios_version=None,
                chain_complete=False,
                truncation_warning=None,
                message="simulated backup failure",
            )

        def should_not_run(cmd, line_cb):
            nonlocal flash_called
            flash_called = True
            return 0

        with patch.object(flash_manager, "is_admin", return_value=True):
            res = flash_manager.execute_official_spi_flash(
                _make_gpu(),
                rom_path,
                rom_bytes,
                sig,
                fake_exe,
                backups_dir=tmp_path / "backups",
                state_dir=tmp_path / "state",
                dry_run=False,
                backup_fn=fail_backup,
                flash_runner=should_not_run,
            )

        assert res.ok is False
        assert res.error_code == "backup_failed"
        assert flash_called is False

    def test_execute_official_spi_flash_dry_run_logs_and_runonce(self, tmp_path: Path) -> None:
        rom_path = tmp_path / "official.rom"
        rom_bytes = _make_minimal_rom()
        rom_path.write_bytes(rom_bytes)
        fake_exe = tmp_path / "nvflash64.exe"
        fake_exe.write_bytes(b"MZ")
        runonce = InMemoryRunOnceBackend()
        events: list[str] = []

        sig = rom_signature.SignatureAnalysis(
            status="verified_official",
            can_spi_flash=True,
            recommended_mode="spi_or_flashless",
            has_nvfw_header=True,
            has_cert_markers=True,
            sidecar_marked_modified=False,
            nvflash_checked=True,
            nvflash_verified=True,
            nvflash_summary="OK",
            reasons=[],
        )

        res = flash_manager.execute_official_spi_flash(
            _make_gpu(),
            rom_path,
            rom_bytes,
            sig,
            fake_exe,
            backups_dir=tmp_path / "backups",
            state_dir=tmp_path / "state",
            runonce_backend=runonce,
            runonce_cmd="NVIDIA_VBIOS_Studio.exe --post-reboot-verify",
            dry_run=True,
            quiesce_callback=lambda: events.append("quiesce"),
            resume_callback=lambda: events.append("resume"),
        )
        assert res.ok is True
        assert res.dry_run is True
        assert events == ["quiesce", "resume"]
        assert res.log_path and Path(res.log_path).is_file()
        assert res.pending_state_path and Path(res.pending_state_path).is_file()
        assert res.runonce_registered is True
        assert runonce.get() == "NVIDIA_VBIOS_Studio.exe --post-reboot-verify"

    def test_diagnostics_handles_spi_flash_and_failed(self) -> None:
        gpu = _make_gpu()
        diag = PostRebootDiagnostics(
            registry_backend=InMemoryRegistryBackend(),
            event_log_provider=StaticEventLogProvider([]),
            gpu_probe_fn=lambda: [gpu],
            vbios_reader_fn=lambda bus_id=None: (b"\x55\xAA" * 256, {"vbios_sha256": "abc"}),
            boot_time_fn=lambda: 2000.0,
            fast_startup_fn=lambda: False,
        )

        p_ok = PendingVerification(
            action="spi_flash",
            applied_at=1000.0,
            applied_at_iso="2026-12-20T00:00:00Z",
            driver_key_subpath=gpu.driver_key_subpath,
            vendor_id=0x10DE,
            device_id=0x2D18,
            bus_id=1,
            gpu_name=gpu.name,
            driver_version="621.47",
            expected_chain_sha256=None,
            expected_chain_size=None,
        )
        r_ok = diag.verify(p_ok)
        assert r_ok.overall_status == "VERIFIED"

        p_fail = PendingVerification(
            action="spi_flash_failed",
            applied_at=1000.0,
            applied_at_iso="2026-12-20T00:00:00Z",
            driver_key_subpath=gpu.driver_key_subpath,
            vendor_id=0x10DE,
            device_id=0x2D18,
            bus_id=1,
            gpu_name=gpu.name,
            driver_version="621.47",
            expected_chain_sha256=None,
            expected_chain_size=None,
            notes=json.dumps({"summary": "Signature rejected at 97%", "log_path": "state/flash_transaction.log"}),
        )
        r_fail = diag.verify(p_fail)
        assert r_fail.overall_status == "FAILED"
        assert any("flash_transaction.log" in rc for rc in r_fail.root_causes)


class TestSpiGuiAndI18n:
    def test_i18n_parity_maintained(self) -> None:
        assert set(TRANSLATIONS["en"]) == set(TRANSLATIONS["ko"])
        assert not [k for k, v in TRANSLATIONS["en"].items() if HANGUL_RE.search(v)]

    def test_apply_tab_disables_spi_for_edited_and_enables_for_official(self, tmp_path: Path) -> None:
        if not ORIG_ROM.is_file() or not EDITED_ROM.is_file():
            pytest.skip("Local reference ROMs not included")
        _get_app()
        win = MainWindow(
            dry_run=True,
            auto_probe=False,
            settings_path=tmp_path / "settings.json",
            loader=VbiosRegistryLoader(InMemoryRegistryBackend()),
            runonce=InMemoryRunOnceBackend(),
        )
        try:
            win.apply_tab.update_state(_make_gpu(), {})
            win.apply_tab.set_target_rom(str(EDITED_ROM), EDITED_ROM.read_bytes())
            assert win.apply_tab.mode_spi_radio.isEnabled() is False
            assert win.apply_tab.mode_flashless_radio.isChecked() is True

            win.apply_tab.set_target_rom(str(ORIG_ROM), ORIG_ROM.read_bytes())
            assert win.apply_tab.mode_spi_radio.isEnabled() is True
            win.apply_tab.mode_spi_radio.setChecked(True)
            assert not win.apply_tab.spi_flash_btn.isHidden()
        finally:
            win.close()

    @pytest.mark.parametrize("lang", ["en", "ko"])
    def test_spi_confirmation_dialog_gate(self, lang: str) -> None:
        _get_app()
        set_language(lang)
        dlg = SpiFlashConfirmationDialog(
            gpu_name="RTX 5070 Laptop GPU",
            pci_id="10de:2d18",
            nvflash_path=r"C:\tools\nvflash64.exe",
            rom_path=r"C:\roms\official.rom",
            signature_status_label="Verified Official Signed",
            signature_tone="green",
            command_preview="nvflash64.exe --index=0 --auto official.rom",
            locking_procs=["msiafterburner.exe"],
            dry_run=True,
        )
        try:
            assert dlg.confirm_btn.isEnabled() is False
            assert not dlg.locking_banner.isHidden()
            for cb in dlg._checks:
                cb.setChecked(True)
            assert dlg.confirm_btn.isEnabled() is True
            dlg._checks[0].setChecked(False)
            assert dlg.confirm_btn.isEnabled() is False
            if lang == "ko":
                assert HANGUL_RE.search(dlg.windowTitle())
            else:
                assert not HANGUL_RE.search(dlg.windowTitle())
        finally:
            dlg.close()


class TestAppIcon:
    def test_multi_resolution_ico_contains_all_7_sizes(self) -> None:
        ico_path = ROOT / "nv_vbios_studio" / "assets" / "app_icon.ico"
        png_path = ROOT / "nv_vbios_studio" / "assets" / "app_icon.png"
        assert ico_path.is_file()
        assert png_path.is_file()
        raw = ico_path.read_bytes()
        reserved, img_type, count = struct.unpack_from("<HHH", raw, 0)
        assert (reserved, img_type, count) == (0, 1, 7)
        sizes = []
        for i in range(count):
            w, h = struct.unpack_from("<BB", raw, 6 + i * 16)
            sizes.append((256 if w == 0 else w, 256 if h == 0 else h))
        assert sizes == [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]

    def test_gui_loads_non_null_window_icon(self, tmp_path: Path) -> None:
        from nv_vbios_studio.gui.theme import get_app_icon

        _get_app()
        assert not get_app_icon().isNull()
        win = MainWindow(
            dry_run=True,
            auto_probe=False,
            settings_path=tmp_path / "settings.json",
            loader=VbiosRegistryLoader(InMemoryRegistryBackend()),
            runonce=InMemoryRunOnceBackend(),
        )
        try:
            assert not win.windowIcon().isNull()
        finally:
            win.close()


class TestNvflashConsoleAndQtLabels:
    def test_nvflash_subprocess_kwargs_allocates_hidden_console(self) -> None:
        kwargs = paths.nvflash_subprocess_kwargs()
        if os.name == "nt":
            assert kwargs["creationflags"] == subprocess.CREATE_NEW_CONSOLE
            assert not (kwargs["creationflags"] & subprocess.CREATE_NO_WINDOW)
            si = kwargs["startupinfo"]
            assert si.dwFlags & subprocess.STARTF_USESHOWWINDOW
            assert si.wShowWindow == 0
        else:
            assert kwargs == {}

    @pytest.mark.skipif(os.name != "nt", reason="Windows console handle check")
    def test_hidden_console_gives_nonzero_hwnd_from_consoleless_parent(self, tmp_path: Path) -> None:
        out_file = tmp_path / "hwnd.txt"
        parent_script = f"""
import ctypes, subprocess, sys
from pathlib import Path
from nv_vbios_studio.paths import nvflash_subprocess_kwargs
ctypes.windll.kernel32.FreeConsole()
r = subprocess.run(
    [sys.executable, "-c", "import ctypes; print(ctypes.windll.kernel32.GetConsoleWindow())"],
    stdin=subprocess.DEVNULL,
    capture_output=True,
    text=True,
    **nvflash_subprocess_kwargs(),
)
Path({str(out_file)!r}).write_text(f"{{r.returncode}}|{{r.stdout.strip()}}", encoding="utf-8")
"""
        env = dict(os.environ)
        env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
        res = subprocess.run([sys.executable, "-c", parent_script], env=env, timeout=15, check=False)
        assert res.returncode == 0
        rc_str, hwnd_str = out_file.read_text(encoding="utf-8").split("|", 1)
        assert int(rc_str) == 0
        assert int(hwnd_str) != 0

    def test_qt_escape_amp(self) -> None:
        from nv_vbios_studio.gui.theme import qt_escape_amp

        assert qt_escape_amp("1. Dashboard & Backup") == "1. Dashboard && Backup"
        assert qt_escape_amp("Plain Text") == "Plain Text"
