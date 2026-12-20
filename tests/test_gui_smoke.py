"""Offscreen GUI smoke tests and UX/safety regression suite for NVIDIA VBIOS Studio.

Strictly isolated: uses InMemoryRegistryBackend, InMemoryRunOnceBackend,
StaticEventLogProvider, dry_run=True, and pytest tmp_path. Never mutates
the real Windows Registry, RunOnce, reboot state, or protected ROM files.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from nv_vbios_studio.diagnostics import (
    InMemoryRunOnceBackend,
    PostRebootDiagnostics,
    StaticEventLogProvider,
)
from nv_vbios_studio.gui.dialogs import (
    ApplyConfirmationDialog,
    PostRebootReportDialog,
    RebootCountdownDialog,
    UnloadConfirmationDialog,
)
from nv_vbios_studio.gui.main_window import MainWindow
from nv_vbios_studio.gui.tabs.apply_tab import ApplyTab
from nv_vbios_studio.gui.tabs.editor_tab import EditorTab
from nv_vbios_studio.gui.tabs.monitor_tab import MonitorTab
from nv_vbios_studio.gui.tabs.verify_tab import VerifyTab
from nv_vbios_studio.models import (
    DiagnosticCheck,
    GpuAdapterInfo,
    PendingVerification,
    TelemetrySample,
    VerificationReport,
)
from nv_vbios_studio.registry_loader import (
    ENABLE_GPU_FW_NAME,
    PREV_ENABLE_GPU_FW_NAME,
    REG_BINARY,
    REG_DWORD,
    VBIOS_VALUE_NAME,
    InMemoryRegistryBackend,
    VbiosRegistryLoader,
    generate_emergency_recovery,
)

WORKSPACE_ROOT = Path(__file__).resolve().parent.parent
ORIG_ROM_PATH = WORKSPACE_ROOT / "orig_backup.rom"
GOLDEN_EDITED_SHA256 = "8d535f8ac9d59530dbf14d432cfc2cdb0975fd24601829967cd0d7b4f4463c63"

ACTIVE_KEY = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}\0002"
STALE_KEY = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}\0000"


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _make_simulated_gpu(
    *,
    vbios_version: str = "98.06.2a.40.da",
    fast_startup: bool = True,
    is_admin: bool = False,
    pnp_status: str = "OK",
    problem_code: int = 0,
    power_default_w: float = 80.0,
    power_max_w: float = 115.0,
    power_enforced_w: float = 90.9,
) -> GpuAdapterInfo:
    return GpuAdapterInfo(
        index=0,
        name="NVIDIA GeForce RTX 5070 Laptop GPU",
        vendor_id=0x10DE,
        device_id=0x2D18,
        subsystem_id=0x8E35103C,
        bus_id=1,
        pci_bus_id="00000000:01:00.0",
        driver_version="621.47",
        driver_supported=True,
        vbios_version=vbios_version,
        pnp_instance_id=r"PCI\VEN_10DE&DEV_2D18&SUBSYS_8E35103C&REV_A1\TEST",
        pnp_status=pnp_status,
        pnp_problem_code=problem_code,
        driver_key_subpath=ACTIVE_KEY,
        driver_key_index="0002",
        stale_driver_keys=[STALE_KEY],
        power_draw_w=42.5,
        power_default_limit_w=power_default_w,
        power_min_limit_w=5.0,
        power_max_limit_w=power_max_w,
        power_enforced_limit_w=power_enforced_w,
        temperature_c=61.0,
        memory_total_mb=8151.0,
        fast_startup_enabled=fast_startup,
        is_admin=is_admin,
        family="GB20x",
    )


def _make_sample_report(overall_status: str) -> VerificationReport:
    checks = [
        DiagnosticCheck("reboot_fast_startup", "1. 재부팅 및 빠른 시작 확인", "pass", "정상 재부팅 완료", ["fast_startup=False"]),
        DiagnosticCheck("registry_integrity", "2. 레지스트리 무결성 확인", "pass", "vbios SHA-256 일치", ["size=916480"]),
        DiagnosticCheck("driver_pnp_health", "3. 드라이버 버전 및 PnP 상태 확인", "pass", "드라이버 621.47 OK", ["PnP=OK"]),
        DiagnosticCheck("live_vbios_readback", "4. 실행 중인 VBIOS 메모리 검증 (NvAPI)", "pass", "바이트 비교 일치", ["len=465664"]),
        DiagnosticCheck(
            "nvidia_smi_power_limits",
            "5. 실시간 전력 한도 검증",
            "warn" if overall_status == "VERIFIED_EC_LIMITED" else "pass",
            "EC 제한 감지" if overall_status == "VERIFIED_EC_LIMITED" else "한도 정상",
            ["Enforced=90.9W"],
        ),
        DiagnosticCheck("windows_event_log", "6. Windows 시스템 이벤트 로그 검사", "pass", "오류 이벤트 없음", []),
    ]
    if overall_status == "FAILED":
        checks[2] = DiagnosticCheck("driver_pnp_health", "3. 드라이버 버전 및 PnP 상태 확인", "fail", "Code 43 감지", ["Problem=43"])
    elif overall_status == "REBOOT_REQUIRED":
        checks[0] = DiagnosticCheck("reboot_fast_startup", "1. 재부팅 및 빠른 시작 확인", "warn", "아직 재부팅되지 않음", [])
    elif overall_status == "UNLOADED":
        checks[1] = DiagnosticCheck("registry_integrity", "2. 레지스트리 무결성 확인", "pass", "vbios 정상 제거", [])

    return VerificationReport(
        overall_status=overall_status,
        checked_at=1700000000.0,
        checked_at_iso="2026-12-19T15:00:00+09:00",
        headline=f"{overall_status} 테스트 헤드라인",
        checks=checks,
        root_causes=["테스트 원인 1"] if overall_status in ("FAILED", "VERIFIED_EC_LIMITED") else [],
        evidence_lines=["evidence line 1", "evidence line 2"],
        recommended_action=f"{overall_status} 권장 조치",
        running_vbios_sha256="a" * 64,
        running_vbios_length=465664,
        ec_limited=(overall_status == "VERIFIED_EC_LIMITED"),
    )


def _make_window(tmp_path: Path, reg_backend: InMemoryRegistryBackend | None = None):
    backend = reg_backend if reg_backend is not None else InMemoryRegistryBackend()
    loader = VbiosRegistryLoader(backend)
    runonce = InMemoryRunOnceBackend()
    diag = PostRebootDiagnostics(
        registry_backend=backend,
        event_log_provider=StaticEventLogProvider([]),
        gpu_probe_fn=lambda: [_make_simulated_gpu()],
        vbios_reader_fn=lambda bus_id=None: (b"\x00" * 1024, {"pci_id": "10de:2d18", "bus_id": bus_id}),
        boot_time_fn=lambda: 2000.0,
        fast_startup_fn=lambda: False,
    )
    win = MainWindow(
        loader=loader,
        runonce=runonce,
        diagnostics=diag,
        dry_run=True,
        workspace_root=tmp_path,
        auto_probe=False,
    )
    gpu = _make_simulated_gpu()
    reg_status = loader.status(gpu.driver_key_subpath)
    win._gpu = gpu
    win._reg_status = reg_status
    win._update_header_pills()
    win.dashboard_tab.update_state(gpu, reg_status)
    win.editor_tab.set_gpu_info(gpu)
    win.apply_tab.update_state(gpu, reg_status)
    win.verify_tab.update_gpu_info(gpu)
    win.monitor_tab.update_gpu_info(gpu)
    return win, backend, loader, runonce


def test_main_window_tabs_and_clean_close(qapp: QApplication, tmp_path: Path) -> None:
    win, _, _, _ = _make_window(tmp_path)
    try:
        expected_titles = [
            "1. Dashboard & Backup",
            "2. VBIOS Editor",
            "3. Safe Apply & Rollback",
            "4. Post-Reboot Verify",
            "5. Live Monitor",
        ]
        assert win.tabs.count() == 5
        actual_titles = [win.tabs.tabText(i).replace("&&", "&") for i in range(win.tabs.count())]
        assert actual_titles == expected_titles
        assert "[DRY-RUN]" in win.windowTitle()

        for idx in range(5):
            win.tabs.setCurrentIndex(idx)
            qapp.processEvents()
            assert win.tabs.currentIndex() == idx

        # Dashboard shows active key and stale key warning
        assert "0002" in win.dashboard_tab.active_key_full.text()
        assert not win.dashboard_tab.stale_key_banner.isHidden()
        assert not win.dashboard_tab.fast_startup_banner.isHidden()
        assert win.tabs.currentIndex() == 4
    finally:
        win.close()
        qapp.processEvents()

    assert not win.monitor_tab._timer.isActive()
    assert win.monitor_tab._paused is True
    assert win._closed is True


def test_editor_golden_edit_oem_warning_and_apply_handoff(qapp: QApplication, tmp_path: Path) -> None:
    if not ORIG_ROM_PATH.is_file():
        pytest.skip("Local reference ROM orig_backup.rom is not included in the repository")
    win, _, _, _ = _make_window(tmp_path)
    try:
        editor: EditorTab = win.editor_tab
        editor.load_rom_file(ORIG_ROM_PATH)
        qapp.processEvents()

        # Integrity badges show OK
        assert "OK" in editor.badge_obj_sha.text()
        assert "105" in editor.badge_obj_sha.text()
        assert "OK" in editor.badge_dir_sha.text()
        assert "OK" in editor.badge_csum.text()

        # Version mismatch banner visible (orig 98.06.2a.80.75 vs simulated live 98.06.2a.40.da)
        assert not editor.ver_warn_banner.isHidden()
        assert "98.06.2a.80.75" in editor.ver_warn_lbl.text()
        assert "98.06.2a.40.da" in editor.ver_warn_lbl.text()

        # Edit power_max_w -> 115 (+25W > +20W), power_default_w -> 80 (+30W)
        editor._controls["power_max_w"].setValue(115.0)
        editor._controls["power_default_w"].setValue(80.0)
        qapp.processEvents()

        # OEM +20W warning appears
        assert not editor.oem_warn_banner.isHidden()
        assert "+25.0 W" in editor.oem_warn_lbl.text()

        # Diff table has 2 rows
        assert editor.diff_table.rowCount() == 2
        diff_texts = [editor.diff_table.item(r, 2).text() for r in range(2)]
        assert "80.0" in diff_texts
        assert "115.0" in diff_texts

        # Reset changes clears diff and hides OEM warning
        editor._on_reset()
        qapp.processEvents()
        assert editor.diff_table.rowCount() == 0
        assert editor.oem_warn_banner.isHidden()
        assert editor._controls["power_max_w"].value() == pytest.approx(90.0)
        assert editor._controls["power_default_w"].value() == pytest.approx(50.0)

        # Re-apply edits & save to tmp_path, verify golden SHA-256
        editor._controls["power_max_w"].setValue(115.0)
        editor._controls["power_default_w"].setValue(80.0)
        out_rom = tmp_path / "smoke-edited.rom"
        ok, sidecar_path, sha = editor.save_rom_to_path(out_rom)
        assert ok is True
        assert out_rom.is_file()
        assert sidecar_path is not None and sidecar_path.is_file()
        file_sha = hashlib.sha256(out_rom.read_bytes()).hexdigest()
        assert sha == GOLDEN_EDITED_SHA256
        assert file_sha == GOLDEN_EDITED_SHA256

        # Protected filenames blocked cleanly
        assert editor.is_protected_save_path(tmp_path / "orig_backup.rom") is True
        assert editor.is_protected_save_path(tmp_path / "orig_backup-edited.rom") is True
        assert editor.is_protected_save_path(tmp_path / "orig_backup-edited.rom.json") is True
        ok_p, _, msg_p = editor.save_rom_to_path(tmp_path / "orig_backup.rom")
        assert ok_p is False
        assert "protected" in msg_p.lower()

        # Send to Apply tab
        editor._on_send_to_apply()
        qapp.processEvents()
        assert win.tabs.currentIndex() == MainWindow.TAB_APPLY

        apply_tab: ApplyTab = win.apply_tab
        assert "0x35800" in apply_tab.chain_range_lbl.text()
        assert "0x115400" in apply_tab.chain_range_lbl.text()
        assert "916,480" in apply_tab.chain_range_lbl.text()

        # All 7 pre-flight checks populated
        assert len(apply_tab._preflight_results) == 7
        by_key = {c.key: c for c in apply_tab._preflight_results}
        assert by_key["admin"].status == "warn"
        assert by_key["driver"].status == "pass"
        assert by_key["reg_key"].status == "pass"
        assert "0000" in by_key["reg_key"].detail
        assert by_key["chain"].status == "pass"
        assert by_key["integrity"].status == "pass"
        assert by_key["vbios_ver"].status == "warn"
        assert "98.06.2a.80.75" in by_key["vbios_ver"].detail
        assert "98.06.2a.40.da" in by_key["vbios_ver"].detail
        assert by_key["fast_startup"].status == "warn"
        assert apply_tab.apply_btn.isEnabled() is True
    finally:
        win.close()


def test_editor_memory_buffer_resets_sidecar_label(qapp: QApplication, tmp_path: Path) -> None:
    editor = EditorTab(tmp_path)
    try:
        editor.sidecar_lbl.setText("Sidecar JSON auto-linked: old.json")
        editor.load_rom_bytes("", b"\x00" * 64)
        assert editor.sidecar_lbl.text() == "Sidecar JSON: Not linked"
    finally:
        editor.close()


def test_apply_and_unload_confirmation_dialogs(qapp: QApplication) -> None:
    dlg = ApplyConfirmationDialog(
        action_label="Apply (Load)",
        gpu_name="NVIDIA GeForce RTX 5070 Laptop GPU",
        pci_id="10de:2d18",
        driver_version="621.47",
        active_reg_key=ACTIVE_KEY,
        stale_reg_keys=[STALE_KEY],
        chain_range="0x35800 .. 0x115400",
        chain_size=916480,
        chain_sha256="a" * 64,
        before_power="Default 80.0W / Max 115.0W",
        after_power="Default 80.0W / Max 115.0W",
        live_vbios_version="98.06.2a.40.da",
        rom_vbios_version="98.06.2a.80.75",
        fast_startup_enabled=True,
        dry_run=True,
    )
    try:
        assert len(dlg._checks) == 4
        assert dlg.confirm_btn.isEnabled() is False

        # Checking 1, 2, 3 still disabled
        for i in range(3):
            dlg._checks[i].setChecked(True)
            assert dlg.confirm_btn.isEnabled() is False

        # Checking 4th enables
        dlg._checks[3].setChecked(True)
        assert dlg.confirm_btn.isEnabled() is True

        # Unchecking any single checkbox re-disables
        for i in range(4):
            dlg._checks[i].setChecked(False)
            assert dlg.confirm_btn.isEnabled() is False
            dlg._checks[i].setChecked(True)
            assert dlg.confirm_btn.isEnabled() is True
    finally:
        dlg.close()

    # Unload confirmation dialog starts disabled until checked
    u_dlg = UnloadConfirmationDialog(
        gpu_name="NVIDIA GeForce RTX 5070 Laptop GPU",
        active_reg_key=ACTIVE_KEY,
        fast_startup_enabled=True,
        vbios_present=False,
        dry_run=True,
    )
    try:
        assert u_dlg.ok_btn.isEnabled() is False
        u_dlg.confirm_chk.setChecked(True)
        assert u_dlg.ok_btn.isEnabled() is True
        u_dlg.confirm_chk.setChecked(False)
        assert u_dlg.ok_btn.isEnabled() is False
    finally:
        u_dlg.close()


def test_apply_and_unload_end_to_end_dry_run(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    backend = InMemoryRegistryBackend(
        initial={ACTIVE_KEY: {ENABLE_GPU_FW_NAME: (0x01, REG_DWORD)}}
    )
    win, backend, loader, runonce = _make_window(tmp_path, reg_backend=backend)
    try:
        # Edge case: clicking Apply with no ROM loaded warns cleanly
        warn_calls: list[str] = []
        monkeypatch.setattr(
            QMessageBox, "warning", lambda parent, title, text, *a, **kw: warn_calls.append(title)
        )
        monkeypatch.setattr(
            QMessageBox, "information", lambda parent, title, text, *a, **kw: None
        )
        win.apply_tab._on_apply()
        assert "Cannot Apply" in warn_calls

        # Load & edit via EditorTab and send to ApplyTab
        if not ORIG_ROM_PATH.is_file():
            pytest.skip("Local reference ROM orig_backup.rom is not included in the repository")
        win.editor_tab.load_rom_file(ORIG_ROM_PATH)
        win.editor_tab._controls["power_max_w"].setValue(115.0)
        win.editor_tab._controls["power_default_w"].setValue(80.0)
        win.editor_tab._on_send_to_apply()
        expected_chain_sha = hashlib.sha256(win.apply_tab._chain.data).hexdigest()

        # Auto-accept ApplyConfirmationDialog with all 4 boxes checked & auto_reboot=False
        def fake_apply_exec(self: ApplyConfirmationDialog) -> int:
            for cb in self._checks:
                cb.setChecked(True)
            assert self.confirm_btn.isEnabled() is True
            self.auto_reboot_checkbox.setChecked(False)
            return QDialog.DialogCode.Accepted

        monkeypatch.setattr(ApplyConfirmationDialog, "exec", fake_apply_exec)
        win.apply_tab._on_apply()

        # Verify vbios written as REG_BINARY & SHA-256 matches
        vb_entry = backend.get_value(ACTIVE_KEY, VBIOS_VALUE_NAME)
        assert vb_entry is not None
        assert vb_entry[1] == REG_BINARY
        assert hashlib.sha256(vb_entry[0]).hexdigest() == expected_chain_sha

        # Verify EnableGpuFirmware NOT modified (never 0x11)
        fw_entry = backend.get_value(ACTIVE_KEY, ENABLE_GPU_FW_NAME)
        assert fw_entry == (0x01, REG_DWORD)
        assert not any(
            op == "set" and name.lower() == ENABLE_GPU_FW_NAME.lower()
            for op, _, name in backend.write_log
        )

        # Verify stale key was NEVER written
        assert not any(sub.lower() == STALE_KEY.lower() for _, sub, _ in backend.write_log)

        # Verify RunOnce & pending_verification.json written cleanly inside tmp_path
        assert runonce.get() is not None
        assert "--post-reboot-verify" in runonce.get()
        assert (tmp_path / "state" / "pending_verification.json").is_file()

        # Inspect emergency recovery .reg and .bat files
        reg_path = tmp_path / "recovery" / "emergency_unload_vbios.reg"
        bat_path = tmp_path / "recovery" / "emergency_unload_vbios.bat"
        assert reg_path.is_file() and bat_path.is_file()

        reg_bytes = reg_path.read_bytes()
        assert reg_bytes.startswith(b"\xff\xfe")  # UTF-16-LE BOM
        assert b"\r\x00\r\x00\n\x00" not in reg_bytes  # No double CR!
        reg_text = reg_bytes.decode("utf-16")
        assert reg_text.startswith("Windows Registry Editor Version 5.00\r\n")
        assert f"[HKEY_LOCAL_MACHINE\\{ACTIVE_KEY}]" in reg_text
        assert '"vbios"=-' in reg_text
        assert '"VixLoaderPreviousEnableGpuFirmware"=-' in reg_text
        assert '"EnableGpuFirmware"=dword:00000001' in reg_text
        assert "\\\\" not in reg_text  # No broken double escaping

        bat_bytes = bat_path.read_bytes()
        assert b"\r\r\n" not in bat_bytes  # No double CR!
        assert b"\r\n" in bat_bytes
        bat_text = bat_bytes.decode("ascii")
        assert "Safe Mode" in bat_text
        assert "Administrator" in bat_text
        assert 'reg import "%REG_FILE%"' in bat_text
        assert "Restart" in bat_text

        # Now run Unload end-to-end
        def fake_unload_exec(self: UnloadConfirmationDialog) -> int:
            self.confirm_chk.setChecked(True)
            assert self.ok_btn.isEnabled() is True
            self.auto_reboot_checkbox.setChecked(False)
            return QDialog.DialogCode.Accepted

        monkeypatch.setattr(UnloadConfirmationDialog, "exec", fake_unload_exec)
        win.apply_tab.trigger_unload()

        assert backend.get_value(ACTIVE_KEY, VBIOS_VALUE_NAME) is None
        assert backend.get_value(ACTIVE_KEY, PREV_ENABLE_GPU_FW_NAME) is None
        assert backend.get_value(ACTIVE_KEY, ENABLE_GPU_FW_NAME) == (0x01, REG_DWORD)
    finally:
        win.close()


def test_recovery_generation_spaces_korean_and_validation(tmp_path: Path) -> None:
    korean_dir = tmp_path / "긴급 복구 테스트 폴더"
    reg_p, bat_p = generate_emergency_recovery(ACTIVE_KEY, "absent", korean_dir)
    reg_txt = reg_p.read_bytes().decode("utf-16")
    assert '"EnableGpuFirmware"=-' in reg_txt
    assert b"\r\x00\r\x00\n\x00" not in reg_p.read_bytes()
    assert b"\r\r\n" not in bat_p.read_bytes()

    with pytest.raises(ValueError):
        generate_emergency_recovery("   ", "absent", korean_dir)


def test_reboot_countdown_dialog_cancel_and_tick(qapp: QApplication) -> None:
    dlg = RebootCountdownDialog(seconds=10, dry_run=True)
    try:
        assert dlg.progress.value() == 10
        assert "10 second" in dlg.countdown_label.text()

        # Simulate two ticks
        dlg._on_tick()
        dlg._on_tick()
        assert dlg.progress.value() == 8
        assert "8 second" in dlg.countdown_label.text()

        # Click Cancel cleanly
        dlg.cancel_btn.click()
        assert dlg.result() == QDialog.DialogCode.Rejected
        assert dlg.reboot_triggered is False
        assert "DRY-RUN" in dlg.last_message
        assert not dlg._timer.isActive()
    finally:
        dlg.close()

    # Closing via window X stops timer and records clear message
    dlg2 = RebootCountdownDialog(seconds=5, dry_run=True)
    dlg2.close()
    assert not dlg2._timer.isActive()
    assert dlg2.last_message != ""


@pytest.mark.parametrize(
    "status",
    ["VERIFIED", "VERIFIED_EC_LIMITED", "REBOOT_REQUIRED", "FAILED", "UNLOADED"],
)
def test_post_reboot_dialog_and_verify_tab_all_statuses(
    qapp: QApplication, tmp_path: Path, status: str
) -> None:
    report = _make_sample_report(status)
    dlg = PostRebootReportDialog(report)
    try:
        from PySide6.QtWidgets import QLabel

        label_texts = "\n".join(lbl.text() for lbl in dlg.findChildren(QLabel))
        assert status in label_texts
        if status == "UNLOADED":
            assert dlg.rollback_btn.isHidden()
        else:
            assert not dlg.rollback_btn.isHidden()
    finally:
        dlg.close()

    diag = PostRebootDiagnostics(
        registry_backend=InMemoryRegistryBackend(),
        event_log_provider=StaticEventLogProvider([]),
        gpu_probe_fn=lambda: [_make_simulated_gpu()],
        vbios_reader_fn=lambda bus_id=None: (b"\x00" * 256, {}),
        boot_time_fn=lambda: 2000.0,
        fast_startup_fn=lambda: False,
    )
    tab = VerifyTab(tmp_path, diagnostics=diag)
    try:
        tab.update_gpu_info(_make_simulated_gpu())
        pending = PendingVerification(
            action="unload" if status == "UNLOADED" else "load",
            applied_at=1000.0,
            applied_at_iso="2026-12-19T14:55:00+09:00",
            driver_key_subpath=ACTIVE_KEY,
            vendor_id=0x10DE,
            device_id=0x2D18,
            bus_id=1,
            gpu_name="NVIDIA GeForce RTX 5070 Laptop GPU",
            driver_version="621.47",
            expected_chain_sha256="b" * 64,
            expected_chain_size=916480,
            baseline_power_default_w=50.0,
            baseline_power_max_w=90.0,
            expected_power_default_w=80.0,
            expected_power_max_w=115.0,
        )
        tab.display_report(report, pending)
        assert status in tab.overall_title_lbl.text()
        assert tab.export_btn.isEnabled() is True
    finally:
        tab.close()


def test_monitor_tab_plots_toggle_and_sample_push(qapp: QApplication) -> None:
    tab = MonitorTab(dry_run=True)
    try:
        # 3 pyqtgraph plots initialized
        assert tab.pwr_plot is not None
        assert tab.temp_plot is not None
        assert tab.clk_plot is not None

        # Pause/resume toggle works cleanly without launching subprocesses (mock _request_poll)
        poll_calls = []
        tab._request_poll = lambda: poll_calls.append(1)
        assert tab._paused is True
        tab.toggle_monitoring()
        assert tab._paused is False
        assert "Pause" in tab.toggle_btn.text()
        assert len(poll_calls) == 1
        tab.toggle_monitoring()
        assert tab._paused is True
        assert "Start" in tab.toggle_btn.text()
        assert not tab._timer.isActive()

        # Update GPU info with None Enforced limit formats cleanly without "N/A W"
        gpu_no_enf = _make_simulated_gpu()
        gpu_no_enf.power_enforced_limit_w = None
        tab.update_gpu_info(gpu_no_enf)
        assert "N/A W" not in tab.pl_range_lbl.text()

        # Push mock TelemetrySample and verify KPI labels & curves update
        sample = TelemetrySample(
            timestamp=1700000001.0,
            power_draw_w=73.4,
            power_default_limit_w=80.0,
            power_max_limit_w=115.0,
            power_enforced_limit_w=90.9,
            temperature_c=68.0,
            gpu_clock_mhz=2415.0,
            mem_clock_mhz=12001.0,
            gpu_util_pct=96.0,
            mem_util_pct=42.0,
            throttle_reasons="0x0",
            pstate="P0",
        )
        tab._on_sample(sample)
        qapp.processEvents()

        assert tab.kpi_pwr.text() == "73.4"
        assert tab.kpi_tmp.text() == "68"
        assert tab.kpi_gr.text() == "2415"
        assert tab.kpi_mem.text() == "12001"
        assert tab.kpi_util.text() == "96/42"
        assert tab.kpi_ps.text() == "P0"
        assert "0x0" in tab.throttle_lbl.text()
        assert len(tab.curve_pwr.getData()[1]) == 1
        assert tab.curve_pwr.getData()[1][0] == pytest.approx(73.4)
        assert tab.curve_temp.getData()[1][0] == pytest.approx(68.0)
        assert tab.curve_gr.getData()[1][0] == pytest.approx(2415.0)
        assert tab.curve_mem.getData()[1][0] == pytest.approx(12001.0)

        tab.clear_history()
        assert tab.kpi_pwr.text() == "-"
        assert tab.throttle_lbl.text() == "Throttle: -"
        y_after = tab.curve_pwr.getData()[1]
        assert y_after is None or len(y_after) == 0
    finally:
        tab.shutdown()
        tab.close()
