"""Unit and golden tests for nv_vbios_studio.rom_chain."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest

from nv_vbios_studio.rom_chain import (
    GSP_BUFFER_LIMIT,
    NVIDIA_VENDOR_ID,
    PayloadError,
    chain_end,
    classify_family,
    extract_chain,
    find_legacy,
    list_pcir_images,
)

ROOT = Path(__file__).resolve().parent.parent
ORIG_ROM = ROOT / "orig_backup.rom"
EDITED_ROM = ROOT / "orig_backup-edited.rom"

VENDOR_NV = 0x10DE
DEV_RTX5070M = 0x2D18


def _has_hangul(text: str) -> bool:
    return any("\uac00" <= ch <= "\ud7a3" for ch in text)


def _make_pcir_image(
    *,
    vendor: int = VENDOR_NV,
    device: int = DEV_RTX5070M,
    blocks: int = 1,
    code_type: int = 0x00,
    indicator: int = 0x80,
    img_sig: bytes = b"\x55\xaa",
    pcir_sig: bytes = b"PCIR",
    fix_checksum: bool = True,
) -> bytearray:
    """Build a minimal synthetic 0x200-aligned PCIR or NPDS image."""
    size = blocks * 512
    buf = bytearray(size)
    buf[0:2] = img_sig
    pcir_rel = 0x1C
    struct.pack_into("<H", buf, 0x18, pcir_rel)
    buf[pcir_rel : pcir_rel + 4] = pcir_sig
    struct.pack_into("<HH", buf, pcir_rel + 0x04, vendor, device)
    struct.pack_into("<H", buf, pcir_rel + 0x0A, 0x18)  # pcir_len
    struct.pack_into("<H", buf, pcir_rel + 0x10, blocks)
    buf[pcir_rel + 0x14] = code_type
    buf[pcir_rel + 0x15] = indicator
    if fix_checksum:
        buf[-1] = (-sum(buf[:-1])) & 0xFF
    return buf


@pytest.fixture(scope="module")
def orig_bytes() -> bytes:
    if not ORIG_ROM.is_file():
        pytest.skip("Local reference ROM orig_backup.rom is not included in the repository")
    return ORIG_ROM.read_bytes()


@pytest.fixture(scope="module")
def edited_bytes() -> bytes:
    if not EDITED_ROM.is_file():
        pytest.skip("Local reference ROM orig_backup-edited.rom is not included in the repository")
    return EDITED_ROM.read_bytes()


class TestGoldenChainExtraction:
    def test_orig_backup_golden_chain(self, orig_bytes: bytes) -> None:
        chain = extract_chain(orig_bytes, VENDOR_NV, DEV_RTX5070M)
        assert chain.family == "GB20x"
        assert chain.start == 219136 == 0x35800
        assert chain.end == 1135616 == 0x115400
        assert chain.length == 916480
        assert chain.data == orig_bytes[0x35800:0x115400]

    def test_edited_backup_golden_chain(self, edited_bytes: bytes) -> None:
        chain = extract_chain(edited_bytes, VENDOR_NV, DEV_RTX5070M)
        assert chain.family == "GB20x"
        assert chain.start == 219136 == 0x35800
        assert chain.end == 1135616 == 0x115400
        assert chain.length == 916480

        # Every image inside the extracted chain must have a valid additive checksum
        chain_images = list_pcir_images(chain.data)
        assert len(chain_images) == 4
        assert all(img.checksum_valid and img.checksum == 0 for img in chain_images)
        assert chain_images[-1].is_last is True

    def test_list_pcir_images_full_dump_and_npde_override(self, orig_bytes: bytes) -> None:
        images = list_pcir_images(orig_bytes)
        pcir_images = [img for img in images if img.pcir_signature == "PCIR"]
        npds_images = [img for img in images if img.pcir_signature == "NPDS"]

        # orig_backup.rom contains 7 PCIR (0x55AA) images + 1 final NPDS (0x4E56) image = 8 total
        assert len(pcir_images) == 7
        assert len(npds_images) == 1
        assert len(images) == 8
        assert all(img.checksum_valid and img.checksum == 0 for img in images)

        # Verify UEFI GOP image: raw indicator 0x80 overridden to is_last=False by NPDE
        gop_images = [img for img in images if img.code_type == 0x03]
        assert len(gop_images) == 1
        gop = gop_images[0]
        assert gop.start == 0x45200
        assert gop.indicator == 0x80
        assert gop.npde_version == 0x0100
        assert gop.is_last is False

        # Verify final 0x4E56 ("564E") NPDS image closes the loadable chain
        npds = npds_images[0]
        assert npds.signature == "564E"
        assert npds.start == 0x6CC00
        assert npds.end == 0x115400
        assert npds.indicator == 0x80
        assert npds.npde_version == 0x0101
        assert npds.is_last is True

        # Verify chain_end stops cleanly at NPDS end offset
        assert find_legacy(orig_bytes, VENDOR_NV, DEV_RTX5070M) == 0x35800
        assert chain_end(orig_bytes, 0x35800) == 0x115400

    def test_list_pcir_images_edited_all_checksums_valid(self, edited_bytes: bytes) -> None:
        images = list_pcir_images(edited_bytes)
        assert len(images) == 8
        assert all(img.checksum_valid and img.checksum == 0 for img in images)


class TestFamilyClassificationAndRejections:
    @pytest.mark.parametrize(
        ("device_id", "expected"),
        [
            (0x1E87, "TU10x"),  # Turing
            (0x2184, "TU10x"),  # TU11x
            (0x2206, "GA10x"),  # Ampere
            (0x2504, "GA10x"),
            (0x2684, "AD10x"),  # Ada
            (0x2860, "AD10x"),
            (0x2B85, "GB20x"),  # Blackwell
            (0x2D18, "GB20x"),
        ],
    )
    def test_supported_families(self, device_id: int, expected: str) -> None:
        assert classify_family(NVIDIA_VENDOR_ID, device_id) == expected

    def test_rejects_wrong_vendor(self, orig_bytes: bytes) -> None:
        with pytest.raises(PayloadError) as exc_info:
            extract_chain(orig_bytes, 0x1002, DEV_RTX5070M)
        assert not _has_hangul(str(exc_info.value))
        assert "0x1002" in str(exc_info.value)

    @pytest.mark.parametrize("ga100_dev", [0x20B0, 0x20B5, 0x20BF])
    def test_rejects_ga100_datacenter(self, ga100_dev: int) -> None:
        with pytest.raises(PayloadError) as exc_info:
            classify_family(NVIDIA_VENDOR_ID, ga100_dev)
        msg = str(exc_info.value)
        assert not _has_hangul(msg)
        assert "GA100" in msg

    def test_rejects_unsupported_device_id(self) -> None:
        with pytest.raises(PayloadError) as exc_info:
            classify_family(NVIDIA_VENDOR_ID, 0x1234)
        assert not _has_hangul(str(exc_info.value))
        assert "0x1234" in str(exc_info.value)

    def test_rejects_wrong_pci_device_id_in_rom(self, orig_bytes: bytes) -> None:
        with pytest.raises(PayloadError) as exc_info:
            extract_chain(orig_bytes, VENDOR_NV, 0x2B85)
        msg = str(exc_info.value)
        assert not _has_hangul(msg)
        assert "2B85" in msg.upper()

    def test_rejects_zero_legacy_images(self) -> None:
        # Image with code_type=0x03 (UEFI GOP), no legacy 0x00 image
        blob = bytes(_make_pcir_image(device=DEV_RTX5070M, code_type=0x03))
        with pytest.raises(PayloadError) as exc_info:
            extract_chain(blob, VENDOR_NV, DEV_RTX5070M)
        assert not _has_hangul(str(exc_info.value))
        assert "legacy" in str(exc_info.value).lower()

    def test_rejects_two_legacy_images(self) -> None:
        img1 = _make_pcir_image(device=DEV_RTX5070M, code_type=0x00, indicator=0x80)
        img2 = _make_pcir_image(device=DEV_RTX5070M, code_type=0x00, indicator=0x80)
        blob = bytes(img1 + img2)
        with pytest.raises(PayloadError) as exc_info:
            extract_chain(blob, VENDOR_NV, DEV_RTX5070M)
        msg = str(exc_info.value)
        assert not _has_hangul(msg)
        assert "2" in msg and "ambiguous" in msg.lower()

    def test_rejects_bad_checksum(self) -> None:
        img = _make_pcir_image(device=DEV_RTX5070M, code_type=0x00, indicator=0x80, fix_checksum=True)
        img[0x40] ^= 0x01  # break additive checksum
        with pytest.raises(PayloadError) as exc_info:
            extract_chain(bytes(img), VENDOR_NV, DEV_RTX5070M)
        assert not _has_hangul(str(exc_info.value))
        assert "checksum" in str(exc_info.value).lower() or "legacy" in str(exc_info.value).lower()

    def test_rejects_truncated_chain(self) -> None:
        # First image is valid legacy with is_last=False pointing to a truncated second image
        first = _make_pcir_image(device=DEV_RTX5070M, blocks=1, code_type=0x00, indicator=0x00)
        second = _make_pcir_image(device=DEV_RTX5070M, blocks=4, code_type=0x03, indicator=0x80)
        truncated = bytes(first + second[:512])  # declared 4 blocks (2048 B), only 512 B present
        with pytest.raises(PayloadError) as exc_info:
            extract_chain(truncated, VENDOR_NV, DEV_RTX5070M)
        assert not _has_hangul(str(exc_info.value))
        assert "exceeds" in str(exc_info.value).lower() or "truncated" in str(exc_info.value).lower()

    @pytest.mark.parametrize(
        ("family_name", "dev_id"),
        [
            ("TU10x", 0x1E87),
            ("GA10x", 0x2206),
            ("AD10x", 0x2684),
        ],
    )
    def test_rejects_over_512kib_non_gb20x_chain(self, family_name: str, dev_id: int) -> None:
        # Build a valid 2-image chain whose total length is 512 KiB + 512 B
        tail_blocks = (GSP_BUFFER_LIMIT // 512)  # 1024 blocks = 512 KiB
        first = _make_pcir_image(device=dev_id, blocks=1, code_type=0x00, indicator=0x00)
        second = _make_pcir_image(device=dev_id, blocks=tail_blocks, code_type=0x03, indicator=0x80)
        oversized = bytes(first + second)
        assert len(oversized) == GSP_BUFFER_LIMIT + 512

        with pytest.raises(PayloadError) as exc_info:
            extract_chain(oversized, VENDOR_NV, dev_id)
        msg = str(exc_info.value)
        assert not _has_hangul(msg)
        assert family_name in msg
        assert "512 KiB" in msg

    def test_gb20x_allows_over_512kib_chain(self, orig_bytes: bytes) -> None:
        chain = extract_chain(orig_bytes, VENDOR_NV, DEV_RTX5070M)
        assert chain.family == "GB20x"
        assert chain.length > GSP_BUFFER_LIMIT

    def test_rejects_corrupted_orig_legacy_checksum(self, orig_bytes: bytes) -> None:
        buf = bytearray(orig_bytes)
        buf[0x35800 + 0x100] ^= 0xFF
        with pytest.raises(PayloadError) as exc_info:
            extract_chain(bytes(buf), VENDOR_NV, DEV_RTX5070M)
        assert not _has_hangul(str(exc_info.value))
        assert "checksum" in str(exc_info.value).lower() or "legacy" in str(exc_info.value).lower()
