"""Tests for multi-generation GPU compatibility & universal ROM extraction (GTX 10 -> RTX 60+)."""

from __future__ import annotations

import json
import os
import re
import struct
import subprocess
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from nv_vbios_studio import nvapi_bridge, rom_chain, rom_extractor
from nv_vbios_studio.diagnostics import InMemoryRunOnceBackend
from nv_vbios_studio.gui.main_window import MainWindow
from nv_vbios_studio.gui.theme import extract_vbios_version
from nv_vbios_studio.i18n import TRANSLATIONS, set_language
from nv_vbios_studio.models import GpuAdapterInfo
from nv_vbios_studio.registry_loader import InMemoryRegistryBackend, VbiosRegistryLoader

ROOT = Path(__file__).resolve().parent.parent
ORIG_ROM = ROOT / "orig_backup.rom"
HANGUL_RE = re.compile(r"[\uAC00-\uD7A3\u1100-\u11FF\u3130-\u318F]")


def _get_app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _make_synthetic_rom(
    *,
    vendor: int = 0x10DE,
    device: int = 0x1B80,
    version_bytes: tuple[int, int, int, int, int] = (0x86, 0x04, 0x50, 0x00, 0x01),
    build_date: bytes = b"05/12/16",
    code_type: int = 0x00,
    indicator: int = 0x80,
    blocks: int = 2,
    fix_checksum: bool = True,
) -> bytes:
    """Build a minimal valid PCIR ROM with an embedded NVIDIA BIT ('B' + 'i') header."""
    size = blocks * 512
    buf = bytearray(size)
    buf[0:2] = b"\x55\xAA"
    buf[2] = blocks

    pcir_off = 0x1C
    struct.pack_into("<H", buf, 0x18, pcir_off)
    buf[pcir_off : pcir_off + 4] = b"PCIR"
    struct.pack_into("<HH", buf, pcir_off + 4, vendor, device)
    struct.pack_into("<H", buf, pcir_off + 0x0A, 0x18)
    struct.pack_into("<H", buf, pcir_off + 0x10, blocks)
    buf[pcir_off + 0x14] = code_type
    buf[pcir_off + 0x15] = indicator

    # BIT header at 0x60
    bit_off = 0x60
    buf[bit_off : bit_off + 6] = b"\xff\xb8BIT\x00"
    hdr_size = 12
    tok_size = 6
    tok_cnt = 2
    struct.pack_into("<HBBB", buf, bit_off + 6, 0x0100, hdr_size, tok_size, tok_cnt)

    b_rel = 0x90
    i_rel = 0xC0
    # Token 'B' (BIOSDATA): stored little-endian (v3, v2, v1, v0, oem)
    struct.pack_into("<BBHH", buf, bit_off + hdr_size, ord("B"), 2, 37, b_rel)
    v0, v1, v2, v3, oem = version_bytes
    struct.pack_into("<BBBBB", buf, b_rel, v3, v2, v1, v0, oem)
    # Token 'i' (INFO) with ASCII build date
    struct.pack_into("<BBHH", buf, bit_off + hdr_size + tok_size, ord("i"), 2, 32, i_rel)
    buf[i_rel : i_rel + len(build_date)] = build_date

    if fix_checksum:
        buf[-1] = (-sum(buf[:-1])) & 0xFF
    return bytes(buf)


def _make_gpu(index: int, device_id: int, name: str, vbios_ver: str = "86.04.50.00.01") -> GpuAdapterInfo:
    return GpuAdapterInfo(
        index=index,
        name=name,
        pci_bus_id=f"00000000:0{index + 1}:00.0",
        vendor_id=0x10DE,
        device_id=device_id,
        subsystem_id=0x123410DE,
        bus_id=index + 1,
        vbios_version=vbios_ver,
        driver_version="621.47",
        driver_supported=True,
        pnp_instance_id=rf"PCI\VEN_10DE&DEV_{device_id:04X}\4&0",
        pnp_status="OK",
        pnp_problem_code=0,
        driver_key_subpath=rf"SYSTEM\CurrentControlSet\Control\Class\{{4d36e968-e325-11ce-bfc1-08002be10318}}\000{index + 1}",
        driver_key_index=f"000{index + 1}",
        power_default_limit_w=180.0,
        power_min_limit_w=90.0,
        power_max_limit_w=215.0,
        power_enforced_limit_w=180.0,
        fast_startup_enabled=False,
    )


class TestFamilyClassificationMatrix:
    @pytest.mark.parametrize(
        ("dev_id", "expected_family", "expected_tier"),
        [
            (0x13C2, "GM20x", "legacy_unsupported"),  # GTX 970
            (0x1B06, "GP10x", "legacy_unsupported"),  # GTX 1080 Ti
            (0x1B80, "GP10x", "legacy_unsupported"),  # GTX 1080
            (0x1B81, "GP10x", "legacy_unsupported"),  # GTX 1070
            (0x1C03, "GP10x", "legacy_unsupported"),  # GTX 1060 6GB
            (0x1C82, "GP10x", "legacy_unsupported"),  # GTX 1050 Ti
            (0x1D10, "GP10x", "legacy_unsupported"),  # MX150
            (0x1D81, "GV10x", "legacy_unsupported"),  # Titan V
            (0x1E07, "TU10x", "verified"),            # RTX 2080 Ti
            (0x2182, "TU10x", "verified"),            # GTX 1660 Ti
            (0x20B0, "GA100", "blocked_datacenter"),  # A100
            (0x2206, "GA10x", "verified"),            # RTX 3080
            (0x2684, "AD10x", "verified"),            # RTX 4090
            (0x2900, "GH100_GB100", "blocked_datacenter"),
            (0x2D18, "GB20x", "verified"),            # RTX 5070 Laptop
            (0x3000, "FUTURE_NV", "experimental_future"),
            (0x3200, "FUTURE_NV", "experimental_future"),
            (0x3F00, "FUTURE_NV", "experimental_future"),
            (0x4000, "FUTURE_NV", "experimental_future"),
            (0x1022, "NVIDIA_OTHER", "legacy_unsupported"),
        ],
    )
    def test_universal_classification_and_capabilities(
        self, dev_id: int, expected_family: str, expected_tier: str
    ) -> None:
        assert rom_chain.classify_any_nvidia_family(0x10DE, dev_id) == expected_family
        caps = rom_chain.get_family_capabilities(0x10DE, dev_id)
        assert caps.family == expected_family
        assert caps.can_extract is True
        assert caps.can_inspect_rom is True
        assert caps.flashless_load_tier == expected_tier

        set_language("en")
        assert not HANGUL_RE.search(caps.generation_label)
        set_language("ko")
        assert len(caps.generation_label) > 0

    def test_non_nvidia_rejected(self) -> None:
        with pytest.raises(rom_chain.PayloadError):
            rom_chain.classify_any_nvidia_family(0x1002, 0x73BF)

    def test_future_gpu_requires_opt_in_for_extract_chain(self) -> None:
        rom = _make_synthetic_rom(
            device=0x3200,
            version_bytes=(0x9A, 0x01, 0x00, 0x10, 0xAA),
            build_date=b"01/15/28",
        )
        with pytest.raises(rom_chain.PayloadError):
            rom_chain.extract_chain(rom, 0x10DE, 0x3200, allow_future=False)

        chain = rom_chain.extract_chain(rom, 0x10DE, 0x3200, allow_future=True)
        assert chain.family == "FUTURE_NV"
        assert chain.start == 0
        assert chain.end == len(rom)

    def test_pascal_rejected_for_flashless_load_with_clear_message(self) -> None:
        with pytest.raises(rom_chain.PayloadError) as exc:
            rom_chain.classify_family(0x10DE, 0x1B80)
        assert "GP10x" in str(exc.value)
        assert "extract" in str(exc.value).lower()


class TestUniversalBitAndRomInspection:
    def test_orig_backup_bit_and_universal_inspection(self) -> None:
        if not ORIG_ROM.is_file():
            pytest.skip("Local reference ROM orig_backup.rom is not included in the repository")
        data = ORIG_ROM.read_bytes()
        bit = rom_chain.parse_bit_info(data)
        assert bit["vbios_version"] == "98.06.2a.80.75"
        assert bit["build_date"] == "03/21/25"

        info = rom_chain.inspect_rom_universal(data)
        assert info["pci_id"] == "10de:2d18"
        assert info["family"] == "GB20x"
        assert info["vbios_version"] == "98.06.2a.80.75"
        assert info["chain_complete"] is True
        assert info["chain_end_offset"] == 0x115400
        assert info["gb20x_v3_detected"] is True
        assert extract_vbios_version(data) == "98.06.2a.80.75"

    @pytest.mark.parametrize(
        ("dev_id", "ver_bytes", "expected_ver", "expected_fam"),
        [
            (0x1B80, (0x86, 0x04, 0x50, 0x00, 0x01), "86.04.50.00.01", "GP10x"),
            (0x2684, (0x95, 0x02, 0x3C, 0x00, 0x12), "95.02.3c.00.12", "AD10x"),
            (0x3200, (0x9A, 0x01, 0x00, 0x10, 0xAA), "9a.01.00.10.aa", "FUTURE_NV"),
            (0x4000, (0xA0, 0x00, 0x01, 0x00, 0x01), "a0.00.01.00.01", "FUTURE_NV"),
        ],
    )
    def test_synthetic_multi_gen_roms(
        self, dev_id: int, ver_bytes: tuple[int, int, int, int, int], expected_ver: str, expected_fam: str
    ) -> None:
        rom = _make_synthetic_rom(device=dev_id, version_bytes=ver_bytes)
        info = rom_chain.inspect_rom_universal(rom)
        assert info["family"] == expected_fam
        assert info["vbios_version"] == expected_ver
        assert info["chain_complete"] is True
        assert info["gb20x_v3_detected"] is False
        assert extract_vbios_version(rom) == expected_ver


class TestAdaptiveNvApiAndExtractor:
    def test_adaptive_nvapi_fallback_to_v1_80000(self) -> None:
        calls: list[tuple[int, int]] = []
        payload = _make_synthetic_rom(device=0x1B80)

        def fake_read(
            handle: int, vbios_fn: object, version: int, buf_size: int
        ) -> tuple[int, bytes, int]:
            calls.append((version, buf_size))
            if version == 0x00010010 and buf_size == 0x80000:
                return 0, payload, len(payload)
            return -5, b"", 0

        sess = nvapi_bridge._NvApiSession()
        with (
            patch.object(sess, "enumerate_gpus", return_value=[{"handle": 1, "bus_id": 1}]),
            patch.object(sess, "_resolve", return_value=object()),
            patch.object(sess, "_read_with_params", side_effect=fake_read),
        ):
            raw, info = sess.read_running_vbios(bus_id=1)

        assert raw == payload
        assert info["struct_version_used"] == 0x00010010
        assert info["buffer_size_used"] == 0x80000
        assert len(calls) >= 7

    def test_nvflash_command_is_strictly_readonly(self, tmp_path: Path) -> None:
        cmd = rom_extractor.build_nvflash_save_command(Path("nvflash64.exe"), 2, tmp_path / "out.rom")
        assert cmd == ["nvflash64.exe", "--index=2", "--save", str(tmp_path / "out.rom")]
        flags_only = [arg.lower() for arg in cmd[:-1]]
        for forbidden in ("-6", "-5", "-4", "--protectoff", "--overridesub", "--overrideid"):
            assert forbidden not in flags_only

    def test_extract_rom_auto_prefers_nvflash_and_writes_sidecars(self, tmp_path: Path) -> None:
        fake_exe = tmp_path / "nvflash64.exe"
        fake_exe.write_bytes(b"MZ")
        backups = tmp_path / "backups"
        gpu = _make_gpu(0, 0x1B80, "NVIDIA GeForce GTX 1080")
        rom = _make_synthetic_rom(device=0x1B80)

        def fake_runner(cmd: list[str]) -> subprocess.CompletedProcess[str]:
            out_path = Path(cmd[cmd.index("--save") + 1])
            out_path.write_bytes(rom)
            return subprocess.CompletedProcess(cmd, 0, stdout="Saved OK", stderr="")

        res = rom_extractor.extract_rom(
            gpu,
            backups,
            method="auto",
            nvflash_exe=fake_exe,
            runner=fake_runner,
        )
        assert res.ok is True
        assert res.method == "nvflash"
        assert res.chain_complete is True
        assert res.truncation_warning is None
        assert res.output_path and res.output_path.is_file()
        assert res.sha256_path and res.sha256_path.is_file()
        assert res.meta_path and res.meta_path.is_file()
        meta = rom_extractor.read_rom_metadata(res.output_path)
        assert meta is not None and meta["method"] == "nvflash"

    def test_extract_via_nvapi_flags_partial_shadow_copy(self, tmp_path: Path) -> None:
        gpu = _make_gpu(0, 0x2D18, "NVIDIA GeForce RTX 5070 Laptop GPU", "98.06.2a.40.da")
        # Truncated ROM (indicator=0x00, no closing image)
        truncated = _make_synthetic_rom(device=0x2D18, indicator=0x00, blocks=2)

        def fake_reader(bus_id: int | None = None) -> tuple[bytes, dict]:
            return truncated, {"buffer_size_used": 0xFA000, "possibly_truncated": False}

        res = rom_extractor.extract_via_nvapi(gpu, tmp_path / "backups", reader_fn=fake_reader)
        assert res.ok is True
        assert res.method == "nvapi"
        assert res.chain_complete is False
        assert res.truncation_warning is not None
        assert "nvflash64" in res.message.lower()
        assert "truncated" in res.truncation_warning.lower()


class TestUniversalGuiAndI18nParity:
    def test_i18n_keys_still_have_full_parity(self) -> None:
        assert set(TRANSLATIONS["en"]) == set(TRANSLATIONS["ko"])
        assert not [k for k, v in TRANSLATIONS["en"].items() if HANGUL_RE.search(v)]

    def test_gui_multi_gpu_universal_inspector_and_future_optin(self, tmp_path: Path) -> None:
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
            g_pascal = _make_gpu(0, 0x1B80, "NVIDIA GeForce GTX 1080", "86.04.50.00.01")
            g_future = _make_gpu(1, 0x3200, "NVIDIA GeForce RTX 6090", "9a.01.00.10.aa")
            win._gpus = [g_pascal, g_future]
            win.dashboard_tab.set_gpus(win._gpus, selected_index=0)
            assert win.dashboard_tab.gpu_combo.count() == 2

            # Load Pascal ROM into EditorTab -> enters Universal Read-Only Inspector mode
            pascal_rom = _make_synthetic_rom(device=0x1B80)
            win.editor_tab.load_rom_bytes("gtx1080.rom", pascal_rom)
            assert not win.editor_tab.universal_banner.isHidden()
            assert win.editor_tab.uni_images_table.rowCount() == 1
            assert win.editor_tab.send_apply_btn.isEnabled()

            # Load Future RTX 6090 ROM and check ApplyTab opt-in behavior
            future_rom = _make_synthetic_rom(
                device=0x3200,
                version_bytes=(0x9A, 0x01, 0x00, 0x10, 0xAA),
            )
            win._on_gpu_selected(1)
            win.apply_tab.set_target_rom("rtx6090.rom", future_rom)
            assert not win.apply_tab.future_optin_chk.isHidden()
            win.apply_tab.future_optin_chk.setChecked(False)
            checks_off = win.apply_tab.run_preflight()
            statuses_off = {c.key: c.status for c in checks_off}
            assert statuses_off["chain"] == "warn"

            win.apply_tab.future_optin_chk.setChecked(True)
            checks_on = win.apply_tab.run_preflight()
            statuses_on = {c.key: c.status for c in checks_on}
            assert statuses_on["chain"] == "pass"

            # Live switch to Korean in Universal mode
            ko_idx = win.lang_combo.findData("ko")
            win.lang_combo.setCurrentIndex(ko_idx)
            assert HANGUL_RE.search(win.apply_tab.future_optin_chk.text())
        finally:
            win.close()
