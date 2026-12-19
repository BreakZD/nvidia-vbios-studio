"""Unit and golden byte-identity tests for nv_vbios_studio.gb20x_editor."""

from __future__ import annotations

import hashlib
import json
import struct
from pathlib import Path

import pytest

from nv_vbios_studio.gb20x_editor import (
    OBJECT_ID_POWER_POLICY,
    apply_edits,
    find_matching_sidecar,
    inspect_fields,
    load_sidecar_json,
    parse_directory,
    verify_integrity,
    write_sidecar_json,
)
from nv_vbios_studio.rom_chain import extract_chain

ROOT = Path(__file__).resolve().parent.parent
ORIG_ROM = ROOT / "orig_backup.rom"
EDITED_ROM = ROOT / "orig_backup-edited.rom"
EDITED_SIDECAR = ROOT / "orig_backup-edited.rom.json"

GOLDEN_EDITED_SHA256 = "8d535f8ac9d59530dbf14d432cfc2cdb0975fd24601829967cd0d7b4f4463c63"


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _field_map(data: bytes) -> dict[str, object]:
    return {f.key: f for f in inspect_fields(data)}


@pytest.fixture(scope="module")
def orig_bytes() -> bytes:
    if not ORIG_ROM.is_file():
        pytest.skip("Local reference ROM orig_backup.rom is not included in the repository")
    return ORIG_ROM.read_bytes()


@pytest.fixture(scope="module")
def golden_edited_bytes() -> bytes:
    if not EDITED_ROM.is_file():
        pytest.skip("Local reference ROM orig_backup-edited.rom is not included in the repository")
    return EDITED_ROM.read_bytes()


class TestGoldenByteIdentity:
    def test_apply_edits_matches_golden_edited_rom_byte_for_byte(
        self, orig_bytes: bytes, golden_edited_bytes: bytes
    ) -> None:
        out, plan = apply_edits(
            orig_bytes,
            {"power_max_w": 115, "power_default_w": 80},
            source_path=str(ORIG_ROM),
        )
        assert _sha256(out) == GOLDEN_EDITED_SHA256
        assert out == golden_edited_bytes
        assert plan.output_sha256 == GOLDEN_EDITED_SHA256
        assert plan.source_sha256 == _sha256(orig_bytes)
        assert plan.changed_object_ids == [OBJECT_ID_POWER_POLICY]
        assert plan.integrity["valid"] is True
        assert plan.integrity["object_count"] == 105
        assert plan.integrity["bad_object_ids"] == []
        assert plan.integrity["directory_sha384_valid"] is True
        assert plan.integrity["image_checksums"] == [0, 0]

    def test_extract_chain_from_edited_rom_contains_updated_power_offsets(
        self, orig_bytes: bytes
    ) -> None:
        out, plan = apply_edits(orig_bytes, {"power_max_w": 115, "power_default_w": 80})
        chain = extract_chain(out, 0x10DE, 0x2D18)
        assert chain.start == 0x35800
        assert chain.end == 0x115400

        fields = _field_map(out)
        def_off = fields["power_default_w"].offset
        max_off = fields["power_max_w"].offset
        assert def_off is not None and max_off is not None

        # Verify updated values inside the sliced loadable chain at relative offsets
        rel_def = def_off - chain.start
        rel_max = max_off - chain.start
        assert 0 <= rel_def < chain.length - 4
        assert 0 <= rel_max < chain.length - 4
        assert struct.unpack_from("<I", chain.data, rel_def)[0] == 80_000
        assert struct.unpack_from("<I", chain.data, rel_max)[0] == 115_000
        assert plan.changed_bytes > 0


class TestIntegrityVerification:
    def test_verify_integrity_passes_on_orig_and_edited(
        self, orig_bytes: bytes, golden_edited_bytes: bytes
    ) -> None:
        for blob in (orig_bytes, golden_edited_bytes):
            res = verify_integrity(blob)
            assert res["valid"] is True
            assert res["object_count"] == 105
            assert res["bad_object_ids"] == []
            assert res["directory_sha384_valid"] is True
            assert res["image_checksums"] == [0, 0]
            assert res["npds_checksum"] == 0
            assert res["legacy_valid"] is True

    def test_corrupting_object_19_detected(self, orig_bytes: bytes) -> None:
        layout = parse_directory(orig_bytes)
        obj19 = layout.objects_by_id[OBJECT_ID_POWER_POLICY]
        corrupted = bytearray(orig_bytes)
        corrupted[obj19.abs_offset + 10] ^= 0x01

        res = verify_integrity(corrupted)
        assert res["valid"] is False
        assert OBJECT_ID_POWER_POLICY in res["bad_object_ids"]
        assert res["directory_sha384_valid"] is True

    def test_corrupting_directory_header_detected(self, orig_bytes: bytes) -> None:
        layout = parse_directory(orig_bytes)
        corrupted = bytearray(orig_bytes)
        # Flip one byte inside the 105-object directory entry table (covered by dir SHA-384)
        corrupted[layout.dir_header_offset + 16 + 4] ^= 0x01

        res = verify_integrity(corrupted)
        assert res["valid"] is False
        # Corrupted 105-object directory fails SHA-384 match and must not validate as 105 objects
        assert res["object_count"] != 105
        assert any(c != 0 for c in res["image_checksums"])


class TestFieldEditingAndValidation:
    def test_edit_power_min_base_tgp_and_temp(self, orig_bytes: bytes) -> None:
        out, plan = apply_edits(
            orig_bytes,
            {
                "power_min_w": 15,
                "power_default_w": 75,
                "power_max_w": 110,
                "notebook_base_tgp_w": 85,
                "max_operating_temp_c": 85.0,
            },
        )
        res = verify_integrity(out)
        assert res["valid"] is True
        assert res["object_count"] == 105
        assert res["bad_object_ids"] == []
        assert res["directory_sha384_valid"] is True
        assert res["image_checksums"] == [0, 0]
        assert res["npds_checksum"] == 0
        assert plan.changed_object_ids == [19, 27]

        fields = _field_map(out)
        assert fields["power_min_w"].current == 15.0
        assert fields["power_default_w"].current == 75.0
        assert fields["power_max_w"].current == 110.0
        assert fields["notebook_base_tgp_w"].current == 85.0
        assert fields["max_operating_temp_c"].current == 85.0

    def test_edit_only_power_min_w(self, orig_bytes: bytes) -> None:
        out, plan = apply_edits(orig_bytes, {"power_min_w": 10})
        assert verify_integrity(out)["valid"] is True
        assert _field_map(out)["power_min_w"].current == 10.0
        assert plan.changed_object_ids == [19]

    def test_edit_only_notebook_base_tgp_w(self, orig_bytes: bytes) -> None:
        out, plan = apply_edits(orig_bytes, {"notebook_base_tgp_w": 70})
        assert verify_integrity(out)["valid"] is True
        assert _field_map(out)["notebook_base_tgp_w"].current == 70.0
        assert plan.changed_object_ids == [19]

    def test_edit_only_max_operating_temp_c_warns_when_raised(self, orig_bytes: bytes) -> None:
        out, plan = apply_edits(orig_bytes, {"max_operating_temp_c": 92.0})
        assert verify_integrity(out)["valid"] is True
        assert _field_map(out)["max_operating_temp_c"].current == 92.0
        assert plan.changed_object_ids == [27]
        assert any("max_operating_temp_c" in w for w in plan.warnings)

    @pytest.mark.parametrize(
        "bad_request",
        [
            {},
            {"power_max_w": 60, "power_default_w": 80},  # max < default
            {"power_min_w": 60, "power_default_w": 50},  # min > default
            {"power_max_w": 0},  # <= 0
            {"power_max_w": -20},  # negative
            {"power_max_w": float("nan")},
            {"power_max_w": float("inf")},
            {"power_max_w": 5_000_000},  # overflows uint32 mW
            {"max_operating_temp_c": 39.0},  # below 40 C
            {"max_operating_temp_c": 106.0},  # above 105 C
            {"runtime_power_limit_unlock": 1},  # read-only field
            {"nvvdd_output_ocp_rated_ma": 200000},  # read-only field
            {"unknown_magic_field": 123},  # unknown field
        ],
    )
    def test_invalid_edits_rejected_with_value_error(
        self, orig_bytes: bytes, bad_request: dict[str, object]
    ) -> None:
        with pytest.raises(ValueError):
            apply_edits(orig_bytes, bad_request)  # type: ignore[arg-type]


class TestSidecarJson:
    def test_load_existing_golden_sidecar(self) -> None:
        if not EDITED_ROM.is_file() or not EDITED_SIDECAR.is_file():
            pytest.skip("Local reference sidecar files are not included in the repository")
        assert find_matching_sidecar(EDITED_ROM) == EDITED_SIDECAR
        data = load_sidecar_json(EDITED_SIDECAR)
        assert data["schema_version"] == 1
        assert data["output_sha256"] == GOLDEN_EDITED_SHA256

    def test_write_and_load_sidecar_roundtrip(self, orig_bytes: bytes, tmp_path: Path) -> None:
        _, plan = apply_edits(
            orig_bytes,
            {"power_max_w": 115, "power_default_w": 80},
            source_path=str(ORIG_ROM),
        )
        sidecar_path = tmp_path / "custom_edited.rom.json"
        written = write_sidecar_json(plan, sidecar_path)
        assert written == sidecar_path
        assert sidecar_path.is_file()

        loaded = load_sidecar_json(sidecar_path)
        assert loaded["schema_version"] == 1
        assert loaded["output_sha256"] == GOLDEN_EDITED_SHA256
        assert loaded["source_sha256"] == plan.source_sha256
        assert loaded["requested"] == {"power_max_w": "115", "power_default_w": "80"}
        assert loaded["integrity"]["valid"] is True
        assert loaded["integrity"]["object_count"] == 105

    def test_load_sidecar_rejects_bad_schema_version(self, tmp_path: Path) -> None:
        bad = tmp_path / "bad.json"
        bad.write_text(json.dumps({"schema_version": 99}), encoding="utf-8")
        with pytest.raises(ValueError):
            load_sidecar_json(bad)

        non_dict = tmp_path / "list.json"
        non_dict.write_text(json.dumps([1, 2, 3]), encoding="utf-8")
        with pytest.raises(ValueError):
            load_sidecar_json(non_dict)
