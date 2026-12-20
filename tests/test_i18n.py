"""Tests for English-default i18n with selectable Korean (runtime & GUI)."""

from __future__ import annotations

import os
import re
import string
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from nv_vbios_studio import gb20x_editor, rom_chain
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
from nv_vbios_studio.i18n import (
    DEFAULT_LANG,
    SUPPORTED_LANGS,
    TRANSLATIONS,
    get_language,
    load_saved_language,
    set_language,
    tr,
)
from nv_vbios_studio.models import (
    DiagnosticCheck,
    GpuAdapterInfo,
    PendingVerification,
    VerificationReport,
)
from nv_vbios_studio.registry_loader import InMemoryRegistryBackend, VbiosRegistryLoader

HANGUL_RE = re.compile(r"[\uAC00-\uD7A3\u1100-\u11FF\u3130-\u318F]")
FORMATTER = string.Formatter()
ROOT = Path(__file__).resolve().parent.parent
ORIG_ROM = ROOT / "orig_backup.rom"


def _placeholders(template: str) -> set[str]:
    return {
        field_name
        for _, field_name, _, _ in FORMATTER.parse(template)
        if field_name is not None
    }


def _get_app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


class TestI18nCatalogAndPersistence:
    def test_default_language_is_english(self) -> None:
        assert DEFAULT_LANG == "en"
        assert get_language() == "en"
        assert set(SUPPORTED_LANGS) == {"en", "ko"}

    def test_key_and_placeholder_parity(self) -> None:
        en_keys = set(TRANSLATIONS["en"])
        ko_keys = set(TRANSLATIONS["ko"])
        assert en_keys == ko_keys, f"Mismatch: en-ko={en_keys - ko_keys}, ko-en={ko_keys - en_keys}"

        for key in sorted(en_keys):
            en_ph = _placeholders(TRANSLATIONS["en"][key])
            ko_ph = _placeholders(TRANSLATIONS["ko"][key])
            assert en_ph == ko_ph, f"Placeholder mismatch for {key}: en={en_ph}, ko={ko_ph}"

    def test_english_catalog_has_no_hangul(self) -> None:
        bad = [k for k, v in TRANSLATIONS["en"].items() if HANGUL_RE.search(v)]
        assert not bad, f"Unexpected Hangul in EN catalog keys: {bad}"

    def test_positional_only_key_placeholder_works(self) -> None:
        set_language("en")
        assert "foo" in tr("editor.err.field_absent", key="foo")
        set_language("ko")
        assert "foo" in tr("editor.err.field_absent", key="foo")

    def test_settings_persistence_roundtrip(self, tmp_path: Path) -> None:
        cfg = tmp_path / "settings.json"
        assert load_saved_language(cfg) == "en"
        set_language("ko", persist=True, settings_path=cfg)
        assert load_saved_language(cfg) == "ko"
        set_language("en", persist=True, settings_path=cfg)
        assert load_saved_language(cfg) == "en"

    def test_invalid_language_rejected(self) -> None:
        with pytest.raises(ValueError):
            set_language("jp")


class TestBackendI18n:
    def test_rom_chain_and_editor_switch_languages(self) -> None:
        if not ORIG_ROM.is_file():
            pytest.skip("Local reference ROM orig_backup.rom is not included in the repository")
        data = ORIG_ROM.read_bytes()

        set_language("en")
        with pytest.raises(rom_chain.PayloadError) as en_exc:
            rom_chain.classify_family(0x10DE, 0x20B0)
        assert not HANGUL_RE.search(str(en_exc.value))
        en_fields = gb20x_editor.inspect_fields(data)
        assert all(not HANGUL_RE.search(f.label) for f in en_fields)

        set_language("ko")
        with pytest.raises(rom_chain.PayloadError) as ko_exc:
            rom_chain.classify_family(0x10DE, 0x20B0)
        assert HANGUL_RE.search(str(ko_exc.value))
        ko_fields = gb20x_editor.inspect_fields(data)
        assert any(HANGUL_RE.search(f.label) for f in ko_fields)

    def test_diagnostics_switch_languages(self, tmp_path: Path) -> None:
        subkey = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}\0002"
        backend = InMemoryRegistryBackend()
        loader = VbiosRegistryLoader(backend)
        fake_chain = b"\x55\xAA" + b"\x00" * 510
        res = loader.load(subkey, fake_chain)

        pending = PendingVerification(
            action="load",
            applied_at=1000.0,
            applied_at_iso="2026-12-18T00:00:00Z",
            driver_key_subpath=subkey,
            vendor_id=0x10DE,
            device_id=0x2D18,
            bus_id=1,
            gpu_name="NVIDIA GeForce RTX 5070 Laptop GPU",
            driver_version="621.47",
            expected_chain_sha256=res["chain_sha256"],
            expected_chain_size=len(fake_chain),
            expected_power_default_w=80.0,
            expected_power_max_w=115.0,
        )
        gpu = GpuAdapterInfo(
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
            driver_key_subpath=subkey,
            driver_key_index="0002",
            power_default_limit_w=80.0,
            power_max_limit_w=115.0,
            power_enforced_limit_w=90.0,
        )
        diag = PostRebootDiagnostics(
            registry_backend=backend,
            event_log_provider=StaticEventLogProvider([]),
            gpu_probe_fn=lambda: [gpu],
            vbios_reader_fn=lambda bus_id=None: (fake_chain, {"vbios_sha256": res["chain_sha256"]}),
            boot_time_fn=lambda: 2000.0,
            fast_startup_fn=lambda: False,
        )

        set_language("en")
        en_report = diag.verify(pending, expected_chain_bytes=fake_chain)
        assert en_report.overall_status == "VERIFIED_EC_LIMITED"
        assert not HANGUL_RE.search(en_report.headline)
        assert all(not HANGUL_RE.search(c.title) for c in en_report.checks)

        set_language("ko")
        ko_report = diag.verify(pending, expected_chain_bytes=fake_chain)
        assert ko_report.overall_status == "VERIFIED_EC_LIMITED"
        assert HANGUL_RE.search(ko_report.headline)
        assert all(HANGUL_RE.search(c.title) for c in ko_report.checks)


class TestGuiLiveLanguageSwitch:
    def test_mainwindow_starts_english_and_switches_live(self, tmp_path: Path) -> None:
        _get_app()
        cfg = tmp_path / "settings.json"
        win = MainWindow(
            dry_run=True,
            auto_probe=False,
            settings_path=cfg,
            loader=VbiosRegistryLoader(InMemoryRegistryBackend()),
            runonce=InMemoryRunOnceBackend(),
        )
        try:
            # Starts in English with zero Hangul in visible tab titles
            tabs_en = [win.tabs.tabText(i).replace("&&", "&") for i in range(win.tabs.count())]
            assert tabs_en == [
                "1. Dashboard & Backup",
                "2. VBIOS Editor",
                "3. Safe Apply & Rollback",
                "4. Post-Reboot Verify",
                "5. Live Monitor",
            ]
            for btn in win.findChildren(QPushButton):
                assert not HANGUL_RE.search(btn.text()), f"Hangul in EN button: {btn.text()!r}"

            # Load ROM and edit a field before switching languages (if local ROM is present)
            has_rom = ORIG_ROM.is_file()
            if has_rom:
                win.editor_tab.load_rom_bytes("orig_backup.rom", ORIG_ROM.read_bytes())
                win.editor_tab._controls["power_max_w"].setValue(115.0)
                assert win.editor_tab.diff_table.rowCount() == 1

            # Switch to Korean live via header combobox
            ko_idx = win.lang_combo.findData("ko")
            assert ko_idx >= 0
            win.lang_combo.setCurrentIndex(ko_idx)
            assert get_language() == "ko"
            assert load_saved_language(cfg) == "ko"
            tabs_ko = [win.tabs.tabText(i).replace("&&", "&") for i in range(win.tabs.count())]
            assert tabs_ko == [
                "1. 대시보드 & 백업",
                "2. VBIOS 편집기",
                "3. 안전 적용 & 복구",
                "4. 재부팅 후 진단",
                "5. 실시간 모니터링",
            ]
            # State preserved across switch
            if has_rom:
                assert win.editor_tab._controls["power_max_w"].value() == 115.0
                assert win.editor_tab.diff_table.rowCount() == 1

            # Switch back to English live
            en_idx = win.lang_combo.findData("en")
            win.lang_combo.setCurrentIndex(en_idx)
            assert get_language() == "en"
            assert load_saved_language(cfg) == "en"
            assert [win.tabs.tabText(i).replace("&&", "&") for i in range(win.tabs.count())] == tabs_en
            if has_rom:
                assert win.editor_tab._controls["power_max_w"].value() == 115.0
        finally:
            win.close()

    @pytest.mark.parametrize("lang", ["en", "ko"])
    def test_dialogs_render_in_both_languages(self, lang: str) -> None:
        _get_app()
        set_language(lang)

        d1 = ApplyConfirmationDialog(
            gpu_name="RTX 5070 Laptop GPU",
            pci_id="10de:2d18",
            driver_version="621.47",
            active_reg_key=r"SYSTEM\...\0002",
            stale_reg_keys=[r"SYSTEM\...\0000"],
            chain_range="0x35800..0x115400",
            chain_size=916480,
            chain_sha256="a" * 64,
            before_power="80W / 115W",
            after_power="80W / 115W",
            fast_startup_enabled=True,
            live_vbios_version="98.06.2a.40.da",
            rom_vbios_version="98.06.2a.80.75",
            dry_run=True,
        )
        d2 = UnloadConfirmationDialog(
            gpu_name="RTX 5070 Laptop GPU",
            active_reg_key=r"SYSTEM\...\0002",
            fast_startup_enabled=True,
            dry_run=True,
        )
        d3 = RebootCountdownDialog(seconds=5, dry_run=True)
        d3.cancel_btn.click()
        report = VerificationReport(
            overall_status="VERIFIED",
            checked_at=2000.0,
            checked_at_iso="2026-12-18T00:00:00Z",
            headline="OK",
            checks=[
                DiagnosticCheck("c1", "Check 1", "pass", "OK", []),
            ],
            root_causes=[],
            evidence_lines=[],
            recommended_action="Done",
        )
        d4 = PostRebootReportDialog(report)

        for dlg in (d1, d2, d3, d4):
            if lang == "en":
                assert not HANGUL_RE.search(dlg.windowTitle()), dlg.windowTitle()
                for lbl in dlg.findChildren(QLabel):
                    assert not HANGUL_RE.search(lbl.text()), f"Hangul in EN label: {lbl.text()!r}"
            else:
                assert HANGUL_RE.search(dlg.windowTitle()), dlg.windowTitle()
            dlg.close()
