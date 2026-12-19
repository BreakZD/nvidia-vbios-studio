"""Mocked unit tests for nv_vbios_studio.registry_loader (zero real HKLM access)."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest

from nv_vbios_studio.registry_loader import (
    ENABLE_GPU_FW_NAME,
    PREV_ENABLE_GPU_FW_NAME,
    REG_BINARY,
    REG_DWORD,
    REG_QWORD,
    REG_SZ,
    VBIOS_VALUE_NAME,
    InMemoryRegistryBackend,
    VbiosRegistryLoader,
    format_previous_fw_state,
    generate_emergency_recovery,
    parse_previous_fw_state,
)

SUBKEY = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}\0002"
SAMPLE_CHAIN = b"\x55\xaa\x01" + b"\xab\xcd" * 1024
SAMPLE_CHAIN_2 = b"\x55\xaa\x02" + b"\x12\x34" * 512


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class CorruptingReadbackBackend(InMemoryRegistryBackend):
    """Test double that flips a byte when reading back ``vbios`` after a write."""

    def __init__(self, initial: dict[str, dict[str, tuple[Any, int]]] | None = None) -> None:
        super().__init__(initial)
        self._vbios_written = False

    def set_value(self, subpath: str, name: str, value: Any, reg_type: int) -> None:
        super().set_value(subpath, name, value, reg_type)
        if name.lower() == VBIOS_VALUE_NAME.lower():
            self._vbios_written = True

    def get_value(self, subpath: str, name: str) -> tuple[Any, int] | None:
        res = super().get_value(subpath, name)
        if (
            self._vbios_written
            and res is not None
            and name.lower() == VBIOS_VALUE_NAME.lower()
            and isinstance(res[0], bytes)
        ):
            corrupted = bytearray(res[0])
            corrupted[0] ^= 0xFF
            return bytes(corrupted), res[1]
        return res


class TestFormatAndParsePreviousFwState:
    @pytest.mark.parametrize(
        ("entry", "expected_text"),
        [
            (None, "absent"),
            ((0x11, REG_DWORD), "0x00000011"),
            ((0x00, REG_DWORD), "0x00000000"),
            ((0xFFFFFFFF, REG_DWORD), "0xFFFFFFFF"),
        ],
    )
    def test_roundtrip_absent_and_dword(
        self, entry: tuple[Any, int] | None, expected_text: str
    ) -> None:
        formatted = format_previous_fw_state(entry)
        assert formatted == expected_text
        assert parse_previous_fw_state(formatted) == entry

    @pytest.mark.parametrize(
        "entry",
        [
            ("1", REG_SZ),
            ("custom_mode", REG_SZ),
            (b"\xde\xad\xbe\xef", REG_BINARY),
            (b"", REG_BINARY),
            (0x0102030405060708, REG_QWORD),
        ],
    )
    def test_roundtrip_reg_hex_forms(self, entry: tuple[Any, int]) -> None:
        text = format_previous_fw_state(entry)
        assert text.startswith(f"hex({entry[1]:x}):")
        parsed = parse_previous_fw_state(text)
        assert parsed == entry

    def test_parse_edge_cases(self) -> None:
        assert parse_previous_fw_state("") is None
        assert parse_previous_fw_state("  ABSENT  ") is None
        assert parse_previous_fw_state("0x12") == (0x12, REG_DWORD)
        assert parse_previous_fw_state("hex(3):") == (b"", REG_BINARY)
        assert parse_previous_fw_state("hex(4):12,00,00,00") == (0x12, REG_DWORD)
        with pytest.raises(ValueError):
            parse_previous_fw_state("not-a-valid-state")


class TestVbiosRegistryLoaderInMemory:
    def test_load_sets_vbios_clears_rom_override_flushes_and_verifies(self) -> None:
        backend = InMemoryRegistryBackend(
            {
                SUBKEY: {
                    "romOverride00": (b"old0", REG_BINARY),
                    "romOverride0A": (b"oldA", REG_BINARY),
                    "romOverrideFF": (b"oldF", REG_BINARY),
                    "unrelatedKey": ("keep", REG_SZ),
                }
            }
        )
        loader = VbiosRegistryLoader(backend)
        res = loader.load(SUBKEY, SAMPLE_CHAIN)

        assert res["readback_verified"] is True
        assert res["chain_sha256"] == _sha256(SAMPLE_CHAIN)
        assert res["chain_size"] == len(SAMPLE_CHAIN)
        assert res["previous_enable_gpu_firmware"] == "absent"
        assert sorted(res["removed_rom_override_keys"]) == [
            "romOverride00",
            "romOverride0A",
            "romOverrideFF",
        ]
        assert backend.flush_count == 1
        assert backend.get_value(SUBKEY, VBIOS_VALUE_NAME) == (SAMPLE_CHAIN, REG_BINARY)
        assert backend.get_value(SUBKEY, PREV_ENABLE_GPU_FW_NAME) == ("absent", REG_SZ)
        assert backend.get_value(SUBKEY, "unrelatedKey") == ("keep", REG_SZ)

    @pytest.mark.parametrize(
        "initial_fw",
        [
            None,
            (0x11, REG_DWORD),
            (0x12, REG_DWORD),
            ("disabled", REG_SZ),
            (b"\x01\x02\x03", REG_BINARY),
        ],
    )
    def test_load_never_modifies_enable_gpu_firmware(
        self, initial_fw: tuple[Any, int] | None
    ) -> None:
        init_dict: dict[str, tuple[Any, int]] = {}
        if initial_fw is not None:
            init_dict[ENABLE_GPU_FW_NAME] = initial_fw
        backend = InMemoryRegistryBackend({SUBKEY: init_dict})
        loader = VbiosRegistryLoader(backend)

        loader.load(SUBKEY, SAMPLE_CHAIN)

        # Critical hardware invariant: EnableGpuFirmware must never be written or deleted
        assert backend.get_value(SUBKEY, ENABLE_GPU_FW_NAME) == initial_fw
        assert not any(
            name.lower() == ENABLE_GPU_FW_NAME.lower()
            for _op, _sub, name in backend.write_log
        )
        assert backend.get_value(SUBKEY, PREV_ENABLE_GPU_FW_NAME) == (
            format_previous_fw_state(initial_fw),
            REG_SZ,
        )

    def test_double_load_preserves_original_previous_state(self) -> None:
        backend = InMemoryRegistryBackend({SUBKEY: {ENABLE_GPU_FW_NAME: (0x12, REG_DWORD)}})
        loader = VbiosRegistryLoader(backend)

        r1 = loader.load(SUBKEY, SAMPLE_CHAIN)
        assert r1["previous_enable_gpu_firmware"] == "0x00000012"

        # Simulate external change before second load
        backend.set_value(SUBKEY, ENABLE_GPU_FW_NAME, 0x99, REG_DWORD)
        r2 = loader.load(SUBKEY, SAMPLE_CHAIN_2)
        assert r2["previous_enable_gpu_firmware"] == "0x00000012"
        assert backend.get_value(SUBKEY, PREV_ENABLE_GPU_FW_NAME) == ("0x00000012", REG_SZ)
        assert backend.get_value(SUBKEY, VBIOS_VALUE_NAME) == (SAMPLE_CHAIN_2, REG_BINARY)

    def test_load_empty_chain_rejected(self) -> None:
        backend = InMemoryRegistryBackend()
        loader = VbiosRegistryLoader(backend)
        with pytest.raises(ValueError):
            loader.load(SUBKEY, b"")

    @pytest.mark.parametrize(
        "orig_fw",
        [
            None,  # "absent"
            (0x12, REG_DWORD),  # "0x00000012"
            ("modeA", REG_SZ),  # "hex(1):..."
            (b"\xaa\xbb\xcc", REG_BINARY),  # "hex(3):..."
            (0x0123456789ABCDEF, REG_QWORD),  # "hex(b):..."
        ],
    )
    def test_unload_restores_exact_original_enable_gpu_firmware(
        self, orig_fw: tuple[Any, int] | None
    ) -> None:
        init_dict: dict[str, tuple[Any, int]] = {"romOverride01": (b"x", REG_BINARY)}
        if orig_fw is not None:
            init_dict[ENABLE_GPU_FW_NAME] = orig_fw
        backend = InMemoryRegistryBackend({SUBKEY: init_dict})
        loader = VbiosRegistryLoader(backend)

        loader.load(SUBKEY, SAMPLE_CHAIN)
        # Simulate something mutating EnableGpuFirmware in between
        backend.set_value(SUBKEY, ENABLE_GPU_FW_NAME, 0x11, REG_DWORD)

        out = loader.unload(SUBKEY)
        assert out["deleted_vbios"] is True
        assert backend.get_value(SUBKEY, VBIOS_VALUE_NAME) is None
        assert backend.get_value(SUBKEY, PREV_ENABLE_GPU_FW_NAME) is None
        assert backend.get_value(SUBKEY, ENABLE_GPU_FW_NAME) == orig_fw
        assert backend.flush_count == 2

    def test_readback_mismatch_rolls_back_and_raises(self) -> None:
        # Case 1: Fresh load (no prior vbios or prev_fw)
        backend1 = CorruptingReadbackBackend()
        loader1 = VbiosRegistryLoader(backend1)
        with pytest.raises(RuntimeError) as exc1:
            loader1.load(SUBKEY, SAMPLE_CHAIN)
        assert "rollback" in str(exc1.value).lower()
        assert backend1._store.get(SUBKEY.lower(), {}).get(VBIOS_VALUE_NAME) is None
        assert backend1._store.get(SUBKEY.lower(), {}).get(PREV_ENABLE_GPU_FW_NAME) is None
        assert backend1.flush_count == 2  # write flush + rollback flush

        # Case 2: Overwrite load (prior vbios and prev_fw exist) -> restores prior vbios
        backend2 = CorruptingReadbackBackend(
            {
                SUBKEY: {
                    VBIOS_VALUE_NAME: (SAMPLE_CHAIN_2, REG_BINARY),
                    PREV_ENABLE_GPU_FW_NAME: ("0x00000012", REG_SZ),
                }
            }
        )
        loader2 = VbiosRegistryLoader(backend2)
        with pytest.raises(RuntimeError):
            loader2.load(SUBKEY, SAMPLE_CHAIN)
        assert backend2._store[SUBKEY.lower()][VBIOS_VALUE_NAME] == (SAMPLE_CHAIN_2, REG_BINARY)
        assert backend2._store[SUBKEY.lower()][PREV_ENABLE_GPU_FW_NAME] == ("0x00000012", REG_SZ)


class TestEmergencyRecoveryGeneration:
    @pytest.mark.parametrize(
        ("prev_state", "expected_fw_line"),
        [
            ("absent", '"EnableGpuFirmware"=-'),
            ("0x00000011", '"EnableGpuFirmware"=dword:00000011'),
            ("hex(1):31,00,00,00", '"EnableGpuFirmware"=hex(1):31,00,00,00'),
        ],
    )
    def test_generates_valid_reg_and_bat_files(
        self, tmp_path: Path, prev_state: str, expected_fw_line: str
    ) -> None:
        reg_path, bat_path = generate_emergency_recovery(SUBKEY, prev_state, tmp_path)
        assert reg_path.is_file()
        assert bat_path.is_file()

        # Exact UTF-16 LE BOM + single CRLF (no doubled \r\r\n!)
        reg_bytes = reg_path.read_bytes()
        assert reg_bytes.startswith(b"\xff\xfe")
        assert "\r\r\n".encode("utf-16-le") not in reg_bytes

        reg_text = reg_bytes.decode("utf-16")
        assert reg_text.startswith("Windows Registry Editor Version 5.00\r\n")
        assert f"[HKEY_LOCAL_MACHINE\\{SUBKEY}]\r\n" in reg_text
        assert '"vbios"=-\r\n' in reg_text
        assert '"VixLoaderPreviousEnableGpuFirmware"=-\r\n' in reg_text
        assert f"{expected_fw_line}\r\n" in reg_text

        bat_bytes = bat_path.read_bytes()
        assert b"\r\r\n" not in bat_bytes
        assert b"\r\n" in bat_bytes
        bat_text = bat_bytes.decode("ascii")
        assert "@echo off\r\n" in bat_text
        assert 'reg import "%REG_FILE%"' in bat_text
        assert "emergency_unload_vbios.reg" in bat_text
