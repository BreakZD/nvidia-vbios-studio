"""Edge-case hardening, version 0.5 unification, and zero-scroll dialog regression tests."""

from __future__ import annotations

import os
import re
import struct
import subprocess
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QApplication, QMessageBox, QScrollArea

import nv_vbios_studio
from nv_vbios_studio import (
    diagnostics,
    flash_manager,
    paths,
    rom_extractor,
    rom_signature,
)
from nv_vbios_studio.gui.dialogs import ApplyConfirmationDialog, SpiFlashConfirmationDialog
from nv_vbios_studio.gui.main_window import MainWindow
from nv_vbios_studio.gui.tabs.monitor_tab import MonitorTab
from nv_vbios_studio.gui.theme import MAX_ROM_SIZE_BYTES, read_rom_file_safe
from nv_vbios_studio.i18n import TRANSLATIONS, set_language
from nv_vbios_studio.models import GpuAdapterInfo, TelemetrySample
from nv_vbios_studio.registry_loader import InMemoryRegistryBackend, VbiosRegistryLoader

ROOT = Path(__file__).resolve().parent.parent
ACTIVE_KEY = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}\0002"
HANGUL_RE = re.compile(r"[\uAC00-\uD7A3\u1100-\u11FF\u3130-\u318F]")
PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)(?::[^}]*)?\}")


def _get_app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _make_gpu(*, device_id: int = 0x2D18) -> GpuAdapterInfo:
    return GpuAdapterInfo(
        index=0,
        name="NVIDIA GeForce RTX 5070 Laptop GPU",
        pci_bus_id="00000000:01:00.0",
        vendor_id=0x10DE,
        device_id=device_id,
        subsystem_id=0x8E35103C,
        bus_id=1,
        vbios_version="98.06.2a.40.da",
        driver_version="621.47",
        driver_supported=True,
        pnp_instance_id=r"PCI\VEN_10DE&DEV_2D18&SUBSYS_8E35103C\4&0",
        pnp_status="OK",
        pnp_problem_code=0,
        driver_key_subpath=ACTIVE_KEY,
        driver_key_index="0002",
        power_default_limit_w=80.0,
        power_min_limit_w=5.0,
        power_max_limit_w=115.0,
        power_enforced_limit_w=90.0,
        fast_startup_enabled=True,
    )


def _make_minimal_rom(device: int = 0x2D18, *, with_cert: bool = True) -> bytes:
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
    buf[pcir + 0x15] = 0x80
    if with_cert:
        marker = b"NVIDIA Corporation"
        buf[0x100 : 0x100 + len(marker)] = marker
    buf[-1] = (-sum(buf[:-1])) & 0xFF
    return bytes(buf)


def _make_verified_sig(device_id: int = 0x2D18) -> rom_signature.SignatureAnalysis:
    return rom_signature.SignatureAnalysis(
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
        rom_vendor_id=0x10DE,
        rom_device_id=device_id,
    )


@pytest.mark.parametrize("lang", ["en", "ko"])
def test_version_unified_to_0_5_no_parentheses(tmp_path: Path, lang: str) -> None:
    assert nv_vbios_studio.__version__ == "0.5"
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'version = "0.5"' in pyproject

    _get_app()
    win = MainWindow(
        dry_run=True,
        auto_probe=False,
        language=lang,
        settings_path=tmp_path / "settings.json",
        loader=VbiosRegistryLoader(InMemoryRegistryBackend()),
        runonce=diagnostics.InMemoryRunOnceBackend(),
    )
    try:
        title = win.windowTitle()
        app_lbl = win.app_title_lbl.text()
        assert "v0.5" in title
        assert "(v0.5)" not in title
        assert "(0.5)" not in title
        assert "v0.5" in app_lbl
        assert "(v0.5)" not in app_lbl
        assert "(0.5)" not in app_lbl
    finally:
        win.close()


@pytest.mark.parametrize("lang", ["en", "ko"])
def test_confirmation_dialogs_are_zero_scroll_and_compact(lang: str) -> None:
    _get_app()
    set_language(lang)

    apply_dlg = ApplyConfirmationDialog(
        gpu_name="NVIDIA GeForce RTX 5070 Laptop GPU",
        pci_id="10de:2d18",
        driver_version="621.47",
        active_reg_key=ACTIVE_KEY,
        stale_reg_keys=[ACTIVE_KEY[:-1] + "0"],
        chain_range="0x35800 .. 0x115400",
        chain_size=916480,
        chain_sha256="a" * 64,
        before_power="Default 50.0W / Max 90.0W",
        after_power="Default 80.0W / Max 115.0W",
        live_vbios_version="98.06.2a.40.da",
        rom_vbios_version="98.06.2a.80.75",
        fast_startup_enabled=True,
        dry_run=True,
    )
    try:
        assert apply_dlg.findChildren(QScrollArea) == []
        assert apply_dlg.height() <= 680
        if lang == "en":
            assert "&&" in apply_dlg.confirm_btn.text()
        assert apply_dlg.confirm_btn.isEnabled() is False
        for cb in apply_dlg._checks:
            cb.setChecked(True)
        assert apply_dlg.confirm_btn.isEnabled() is True
    finally:
        apply_dlg.close()

    spi_dlg = SpiFlashConfirmationDialog(
        gpu_name="NVIDIA GeForce RTX 5070 Laptop GPU",
        pci_id="10de:2d18",
        nvflash_path=r"C:\Tools\nvflash64.exe",
        rom_path=r"C:\ROMs\official.rom",
        signature_status_label="Verified Official Signed",
        signature_tone="green",
        command_preview="nvflash64.exe --index=0 --auto official.rom",
        locking_procs=["msiafterburner.exe"],
        battery_warning="Running on battery (45%)",
        subsys_warning="Subsystem mismatch",
        dry_run=True,
    )
    try:
        assert spi_dlg.findChildren(QScrollArea) == []
        assert spi_dlg.height() <= 680
        if lang == "en":
            assert "&&" in spi_dlg.confirm_btn.text()
        assert spi_dlg.confirm_btn.isEnabled() is False
        for cb in spi_dlg._checks:
            cb.setChecked(True)
        assert spi_dlg.confirm_btn.isEnabled() is True
    finally:
        spi_dlg.close()


def test_low_battery_blocks_spi_flash(tmp_path: Path) -> None:
    rom_bytes = _make_minimal_rom()
    rom_path = tmp_path / "official.rom"
    rom_path.write_bytes(rom_bytes)
    exe = tmp_path / "nvflash64.exe"
    exe.write_bytes(b"MZ")

    res = flash_manager.execute_official_spi_flash(
        _make_gpu(),
        rom_path,
        rom_bytes,
        _make_verified_sig(),
        exe,
        backups_dir=tmp_path / "backups",
        state_dir=tmp_path / "state",
        dry_run=True,
        battery_status={"present": True, "percent": 15.0, "power_plugged": False},
    )
    assert res.ok is False
    assert res.error_code == "low_battery"


def test_pci_mismatch_blocks_spi_flash_and_ui_radio(tmp_path: Path) -> None:
    rom_bytes = _make_minimal_rom(device=0x2684)  # RTX 4090 ROM on RTX 5070 Laptop GPU
    rom_path = tmp_path / "wrong_gpu.rom"
    rom_path.write_bytes(rom_bytes)
    exe = tmp_path / "nvflash64.exe"
    exe.write_bytes(b"MZ")

    res = flash_manager.execute_official_spi_flash(
        _make_gpu(device_id=0x2D18),
        rom_path,
        rom_bytes,
        _make_verified_sig(device_id=0x2684),
        exe,
        backups_dir=tmp_path / "backups",
        state_dir=tmp_path / "state",
        dry_run=True,
    )
    assert res.ok is False
    assert res.error_code == "pci_mismatch"

    _get_app()
    win = MainWindow(
        dry_run=True,
        auto_probe=False,
        settings_path=tmp_path / "settings.json",
        loader=VbiosRegistryLoader(InMemoryRegistryBackend()),
        runonce=diagnostics.InMemoryRunOnceBackend(),
    )
    try:
        win.apply_tab.update_state(_make_gpu(device_id=0x2D18), {})
        win.apply_tab.set_target_rom(str(rom_path), rom_bytes)
        assert win.apply_tab.mode_spi_radio.isEnabled() is False
        assert "2684" in win.apply_tab.mode_spi_reason_lbl.text()
    finally:
        win.close()


def test_non_ascii_korean_path_staging_helpers_and_signature(tmp_path: Path) -> None:
    kor_dir = tmp_path / "한글 롬 폴더"
    kor_dir.mkdir(parents=True)
    kor_rom = kor_dir / "테스트_롬.rom"
    rom_bytes = _make_minimal_rom()
    kor_rom.write_bytes(rom_bytes)

    assert paths.needs_ascii_staging(kor_rom) is True
    with paths.stage_input_for_nvflash(kor_rom, rom_bytes) as staged_in:
        assert str(staged_in).isascii()
        assert staged_in.is_file()
        assert staged_in.read_bytes() == rom_bytes

    kor_out = kor_dir / "백업_덤프.rom"
    with paths.stage_output_for_nvflash(kor_out) as (staged_out, commit_fn):
        assert str(staged_out).isascii()
        staged_out.write_bytes(rom_bytes)
        commit_fn()
    assert kor_out.is_file()
    assert kor_out.read_bytes() == rom_bytes

    seen_cmds: list[list[str]] = []

    def fake_version_runner(cmd: list[str]) -> subprocess.CompletedProcess[str]:
        seen_cmds.append(cmd)
        return subprocess.CompletedProcess(
            cmd,
            0,
            stdout="Version: 98.06.2A.40.DA\nSubsystem ID: 103C:8E35",
            stderr="",
        )

    fake_exe = tmp_path / "nvflash64.exe"
    fake_exe.write_bytes(b"MZ")
    sig = rom_signature.analyze_rom_signature(
        rom_bytes, rom_path=kor_rom, nvflash_exe=fake_exe, runner=fake_version_runner
    )
    assert sig.status == "verified_official"
    assert sig.rom_subsystem_id == 0x8E35103C
    assert len(seen_cmds) == 1
    assert str(seen_cmds[0][-1]).isascii()


def test_readonly_app_dir_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_ro = tmp_path / "readonly_progfiles"
    fake_ro.mkdir()
    monkeypatch.setattr(paths, "get_app_dir", lambda: fake_ro)
    monkeypatch.setattr(paths, "_is_dir_writable", lambda d: False)

    if os.name == "nt":
        fake_localappdata = tmp_path / "localappdata"
        monkeypatch.setenv("LOCALAPPDATA", str(fake_localappdata))
        resolved = paths.get_writable_data_dir()
        assert resolved == fake_localappdata / "NVIDIA_VBIOS_Studio"
    else:
        fake_home = tmp_path / "home"
        fake_home.mkdir()
        monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))
        resolved = paths.get_writable_data_dir()
        assert resolved == fake_home / ".nvidia_vbios_studio"
    assert resolved.is_dir()


def test_read_rom_file_safe_rejects_empty_and_oversized(tmp_path: Path) -> None:
    empty = tmp_path / "empty.rom"
    empty.write_bytes(b"")
    data, err = read_rom_file_safe(empty)
    assert data is None and err is not None

    huge = tmp_path / "huge.rom"
    with huge.open("wb") as f:
        f.seek(MAX_ROM_SIZE_BYTES)
        f.write(b"\x00")
    data2, err2 = read_rom_file_safe(huge)
    assert data2 is None and err2 is not None

    missing = tmp_path / "missing.rom"
    data3, err3 = read_rom_file_safe(missing)
    assert data3 is None and err3 is not None

    good = tmp_path / "good.rom"
    good.write_bytes(b"\x55\xAA" * 64)
    data4, err4 = read_rom_file_safe(good)
    assert data4 == b"\x55\xAA" * 64 and err4 is None


def test_corrupt_pending_verification_returns_none(tmp_path: Path) -> None:
    p = tmp_path / "pending_verification.json"
    p.write_text("{corrupt json!!!", encoding="utf-8")
    assert diagnostics.load_pending_verification(p) is None


def test_main_window_close_blocked_during_active_flash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _get_app()
    warnings: list[str] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **kw: warnings.append(str(a[1])))
    win = MainWindow(
        dry_run=True,
        auto_probe=False,
        settings_path=tmp_path / "settings.json",
        loader=VbiosRegistryLoader(InMemoryRegistryBackend()),
        runonce=diagnostics.InMemoryRunOnceBackend(),
    )
    try:
        win.apply_tab._flash_in_flight = True
        ev = QCloseEvent()
        win.closeEvent(ev)
        assert ev.isAccepted() is False
        assert len(warnings) == 1
        win.apply_tab._flash_in_flight = False
    finally:
        win.close()


def test_monitor_tab_handles_offline_sample_without_zero_spike() -> None:
    _get_app()
    tab = MonitorTab(dry_run=True)
    try:
        offline = TelemetrySample(timestamp=1700000000.0)
        tab._on_sample(offline)
        assert tab._sample_seq == 0
        assert len(tab._pwr) == 0
        assert "offline" in tab.state_lbl.text().lower() or "오프라인" in tab.state_lbl.text()
    finally:
        tab.shutdown()
        tab.close()


def test_i18n_en_ko_placeholder_and_key_parity() -> None:
    en = TRANSLATIONS["en"]
    ko = TRANSLATIONS["ko"]
    assert set(en) == set(ko)
    for key in en:
        assert not HANGUL_RE.search(en[key]), f"Hangul leaked into EN key {key}"
        assert set(PLACEHOLDER_RE.findall(en[key])) == set(PLACEHOLDER_RE.findall(ko[key])), (
            f"Placeholder mismatch for {key}"
        )


def test_tooltip_delay_1s_and_live_retranslation(tmp_path: Path) -> None:
    from PySide6.QtWidgets import QStyle

    from nv_vbios_studio.gui.theme import TOOLTIP_WAKEUP_DELAY_MS, TooltipDelayStyle

    app = _get_app()
    win = MainWindow(
        dry_run=True,
        auto_probe=False,
        language="en",
        settings_path=tmp_path / "settings.json",
        loader=VbiosRegistryLoader(InMemoryRegistryBackend()),
        runonce=diagnostics.InMemoryRunOnceBackend(),
    )
    try:
        assert isinstance(app.style(), TooltipDelayStyle)
        assert app.style().styleHint(QStyle.StyleHint.SH_ToolTip_WakeUpDelay) == TOOLTIP_WAKEUP_DELAY_MS == 1000

        assert win.hdr_gpu_lbl.toolTip() != ""
        assert not HANGUL_RE.search(win.hdr_gpu_lbl.toolTip())
        assert win.dashboard_tab.extract_spi_btn.toolTip() != ""
        assert win.editor_tab.send_apply_btn.toolTip() != ""
        assert win.apply_tab.apply_btn.toolTip() != ""
        assert win.verify_tab.verify_btn.toolTip() != ""
        assert win.monitor_tab.toggle_btn.toolTip() != ""

        set_language("ko", persist=False)
        win.retranslate_ui()
        assert HANGUL_RE.search(win.hdr_gpu_lbl.toolTip())
        assert HANGUL_RE.search(win.dashboard_tab.extract_spi_btn.toolTip())
        assert HANGUL_RE.search(win.editor_tab.send_apply_btn.toolTip())
        assert HANGUL_RE.search(win.apply_tab.apply_btn.toolTip())
        assert HANGUL_RE.search(win.verify_tab.verify_btn.toolTip())
        assert HANGUL_RE.search(win.monitor_tab.toggle_btn.toolTip())
    finally:
        win.close()


def test_admin_relaunch_emits_and_closes_old_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from nv_vbios_studio.gui.tabs import dashboard_tab as dt_mod

    _get_app()
    win = MainWindow(
        dry_run=True,
        auto_probe=False,
        settings_path=tmp_path / "settings.json",
        loader=VbiosRegistryLoader(InMemoryRegistryBackend()),
        runonce=diagnostics.InMemoryRunOnceBackend(),
    )
    try:
        emitted: list[bool] = []
        win.dashboard_tab.relaunch_succeeded.connect(lambda: emitted.append(True))
        monkeypatch.setattr(dt_mod, "relaunch_as_admin", lambda: True)
        # Prevent actual QApplication.quit during pytest
        monkeypatch.setattr("nv_vbios_studio.gui.main_window.QTimer.singleShot", lambda *a, **kw: None)

        win.dashboard_tab._on_relaunch_admin()
        assert emitted == [True]
        assert win._closed is True
    finally:
        if not win._closed:
            win.close()


def test_npde_subsystem_id_and_subsys_override_ui_wiring(tmp_path: Path) -> None:
    from nv_vbios_studio.rom_chain import inspect_rom_universal

    orig_rom = ROOT / "orig_backup.rom"
    if not orig_rom.is_file():
        pytest.skip("Local reference ROM orig_backup.rom is not included")

    raw = orig_rom.read_bytes()
    insp = inspect_rom_universal(raw)
    assert insp["subsystem_id"] == 0x8D40103C

    sig = rom_signature.analyze_rom_signature(raw, rom_path=orig_rom)
    assert sig.rom_subsystem_id == 0x8D40103C

    _get_app()
    win = MainWindow(
        dry_run=True,
        auto_probe=False,
        language="ko",
        settings_path=tmp_path / "settings.json",
        loader=VbiosRegistryLoader(InMemoryRegistryBackend()),
        runonce=diagnostics.InMemoryRunOnceBackend(),
    )
    try:
        win.apply_tab.update_state(_make_gpu(device_id=0x2D18), {})
        win.apply_tab.set_target_rom(str(orig_rom), raw)
        assert win.apply_tab.mode_flashless_radio.isChecked() is True
        assert win.apply_tab.spi_subsys_override_chk.isEnabled() is False

        win.apply_tab.mode_spi_radio.setChecked(True)
        assert win.apply_tab.spi_subsys_override_chk.isEnabled() is True
        assert win.apply_tab.recovery_btn.isEnabled() is False
        assert "103C:8D40" in win.apply_tab.spi_subsys_hint_lbl.text()
        assert "103C:8E35" in win.apply_tab.spi_subsys_hint_lbl.text()

        win.apply_tab.spi_subsys_override_chk.setChecked(True)
        win.apply_tab.mode_flashless_radio.setChecked(True)
        assert win.apply_tab.spi_subsys_override_chk.isChecked() is False
        assert win.apply_tab.spi_subsys_override_chk.isEnabled() is False
        assert win.apply_tab.recovery_btn.isEnabled() is True
    finally:
        win.close()


def test_wrapped_checkbox_alignment_and_badge_left_align() -> None:
    from nv_vbios_studio.gui.theme import WrappedCheckBox, make_badge, make_kv_row

    app = _get_app()
    wcb = WrappedCheckBox("1. Short check line for alignment verification.")
    wcb.resize(380, wcb.sizeHint().height())
    wcb.show()
    app.processEvents()
    try:
        assert wcb.height() <= 60
        assert abs(wcb._box.y() - wcb._label.y()) <= 4
    finally:
        wcb.close()

    row = make_kv_row("Status", make_badge("Verified", "green"), key_width=120, compact=True)
    row.resize(460, 36)
    row.show()
    app.processEvents()
    try:
        from PySide6.QtWidgets import QLabel

        badge = [lbl for lbl in row.findChildren(QLabel) if lbl.text() == "Verified"][0]
        assert badge.x() < row.width() // 2
    finally:
        row.close()
