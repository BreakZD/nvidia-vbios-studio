"""Exact PCIR / NPDS / NPDE image chain parser and extractor for NVIDIA VBIOS dumps."""

from __future__ import annotations

import hashlib
import re
import struct
from dataclasses import dataclass
from typing import Any

from .i18n import tr
from .models import RomImageInfo

NVIDIA_VENDOR_ID = 0x10DE
GSP_BUFFER_LIMIT = 0x80000  # 512 KiB limit for TU10x / GA10x / AD10x GSP loader buffers

SIG_OPROM = b"\x55\xaa"
SIG_NPDS_IMG = b"\x56\x4e"  # "VN" (0x4E56 LE)
SIG_PCIR = b"PCIR"
SIG_NPDS = b"NPDS"
SIG_NPDE = b"NPDE"
SIG_BIT = b"\xff\xb8BIT\x00"

_RE_BUILD_DATE = re.compile(rb"\d{2}/\d{2}/\d{2}")
_RE_VBIOS_VERSION = re.compile(
    rb"\b([6-9A-Fa-f][0-9A-Fa-f]\.[0-9a-fA-F]{2}\.[0-9a-fA-F]{2}\.[0-9a-fA-F]{2}\.[0-9a-fA-F]{2})\b"
)


class PayloadError(ValueError):
    """Raised when a VBIOS dump fails PCIR/NPDS/NPDE validation or family scoping."""


@dataclass(frozen=True, slots=True)
class FamilyCapabilities:
    """Per-architecture extraction, inspection, and flashless loading capabilities."""

    family: str
    generation_key: str
    can_extract: bool
    can_inspect_rom: bool
    flashless_load_tier: str
    gsp_buffer_limit: int | None

    @property
    def generation_label(self) -> str:
        return tr(self.generation_key)

    @property
    def tier_label(self) -> str:
        return tr(f"compat.tier.{self.flashless_load_tier}")


@dataclass(frozen=True, slots=True)
class Chain:
    """Validated loadable PCIR/NPDS image chain extracted from a full VBIOS dump."""

    data: bytes
    family: str
    start: int
    end: int

    @property
    def length(self) -> int:
        return len(self.data)


def classify_any_nvidia_family(vendor: int, device: int) -> str:
    """Classify any NVIDIA PCI device ID across GTX 900/10-series through RTX 60-series+.

    Raises ``PayloadError`` only for non-NVIDIA vendor IDs (``vendor != 0x10DE``).
    """
    if vendor != NVIDIA_VENDOR_ID:
        raise PayloadError(tr("rom_chain.unsupported_vendor", vendor=vendor))

    if (0x1380 <= device <= 0x15EF) or (0x1600 <= device <= 0x17FF):
        return "GM20x"
    if (0x15F0 <= device <= 0x15FF) or (0x1B00 <= device <= 0x1CFF) or (0x1D00 <= device <= 0x1D7F):
        return "GP10x"
    if 0x1D80 <= device <= 0x1DFF:
        return "GV10x"
    if (0x1E00 <= device <= 0x1FFF) or (0x2180 <= device <= 0x21FF):
        return "TU10x"
    if 0x20B0 <= device <= 0x20BF:
        return "GA100"
    if 0x2200 <= device <= 0x25FF:
        return "GA10x"
    if 0x2600 <= device <= 0x28FF:
        return "AD10x"
    if 0x2900 <= device <= 0x2B7F:
        return "GH100_GB100"
    if 0x2B80 <= device <= 0x2FFF:
        return "GB20x"
    if device >= 0x3000:
        return "FUTURE_NV"
    return "NVIDIA_OTHER"


def get_family_capabilities(vendor: int, device: int) -> FamilyCapabilities:
    """Return capability metadata for any NVIDIA PCI vendor/device ID."""
    family = classify_any_nvidia_family(vendor, device)
    generation_key = f"compat.gen.{family}"

    if family in ("TU10x", "GA10x", "AD10x"):
        return FamilyCapabilities(
            family=family,
            generation_key=generation_key,
            can_extract=True,
            can_inspect_rom=True,
            flashless_load_tier="verified",
            gsp_buffer_limit=GSP_BUFFER_LIMIT,
        )
    if family == "GB20x":
        return FamilyCapabilities(
            family=family,
            generation_key=generation_key,
            can_extract=True,
            can_inspect_rom=True,
            flashless_load_tier="verified",
            gsp_buffer_limit=None,
        )
    if family == "FUTURE_NV":
        return FamilyCapabilities(
            family=family,
            generation_key=generation_key,
            can_extract=True,
            can_inspect_rom=True,
            flashless_load_tier="experimental_future",
            gsp_buffer_limit=None,
        )
    if family in ("GA100", "GH100_GB100"):
        return FamilyCapabilities(
            family=family,
            generation_key=generation_key,
            can_extract=True,
            can_inspect_rom=True,
            flashless_load_tier="blocked_datacenter",
            gsp_buffer_limit=None,
        )
    return FamilyCapabilities(
        family=family,
        generation_key=generation_key,
        can_extract=True,
        can_inspect_rom=True,
        flashless_load_tier="legacy_unsupported",
        gsp_buffer_limit=None,
    )


def classify_family(vendor: int, device: int, *, allow_future: bool = False) -> str:
    """Classify an NVIDIA PCI device ID for flashless VBIOS loading.

    Verified families:
      - ``TU10x`` (Turing): 0x1E00..0x1FFF, 0x2180..0x21FF
      - ``GA10x`` (Ampere): 0x2200..0x25FF (GA100 0x20B0..0x20BF blocked)
      - ``AD10x`` (Ada Lovelace): 0x2600..0x28FF
      - ``GB20x`` (Blackwell): 0x2B80..0x2FFF

    Next-gen ``FUTURE_NV`` (``device >= 0x3000``) is allowed only when
    ``allow_future=True``.
    """
    caps = get_family_capabilities(vendor, device)
    fam = caps.family

    if fam in ("TU10x", "GA10x", "AD10x", "GB20x"):
        return fam
    if fam == "GA100":
        raise PayloadError(tr("rom_chain.ga100_blocked", device=device))
    if fam == "GH100_GB100":
        raise PayloadError(
            tr("rom_chain.datacenter_blocked", family=fam, gen=caps.generation_label, device=device)
        )
    if fam == "FUTURE_NV":
        if allow_future:
            return "FUTURE_NV"
        raise PayloadError(
            tr(
                "rom_chain.future_requires_optin",
                family=fam,
                gen=caps.generation_label,
                vendor=vendor,
                device=device,
            )
        )

    raise PayloadError(
        tr(
            "rom_chain.legacy_load_unsupported",
            family=fam,
            gen=caps.generation_label,
            vendor=vendor,
            device=device,
        )
    )


def _read_image_header(data: bytes, offset: int) -> tuple[str, str, int, int, int, int, int, int, int | None, bool]:
    """Parse one PCIR or NPDS image header starting at ``offset``.

    Returns:
        (img_sig_hex, pcir_sig_ascii, vendor, device, pcir_len, blocks,
         code_type, indicator, npde_version, is_last)
    """
    n = len(data)
    if offset < 0 or offset + 0x1A > n:
        raise PayloadError(tr("rom_chain.offset_out_of_range", offset=offset, size=n))

    img_sig = data[offset : offset + 2]
    if img_sig not in (SIG_OPROM, SIG_NPDS_IMG):
        raise PayloadError(tr("rom_chain.invalid_signature", offset=offset, sig=img_sig.hex()))

    pcir_rel = struct.unpack_from("<H", data, offset + 0x18)[0]
    pcir = offset + pcir_rel
    if pcir + 0x18 > n:
        raise PayloadError(tr("rom_chain.pcir_ptr_out_of_range", rel=pcir_rel, offset=offset))

    pcir_sig = data[pcir : pcir + 4]
    if img_sig == SIG_OPROM and pcir_sig != SIG_PCIR:
        raise PayloadError(tr("rom_chain.pcir_sig_missing", pcir=pcir, sig=pcir_sig))
    if img_sig == SIG_NPDS_IMG and pcir_sig not in (SIG_NPDS, SIG_PCIR):
        raise PayloadError(tr("rom_chain.npds_sig_missing", pcir=pcir, sig=pcir_sig))

    vendor, device = struct.unpack_from("<HH", data, pcir + 0x04)
    pcir_len = struct.unpack_from("<H", data, pcir + 0x0A)[0]
    blocks = struct.unpack_from("<H", data, pcir + 0x10)[0]
    code_type = data[pcir + 0x14]
    indicator = data[pcir + 0x15]
    is_last = bool(indicator & 0x80)
    npde_version: int | None = None

    if pcir_len < 0x18 or pcir + pcir_len > n:
        raise PayloadError(tr("rom_chain.invalid_pcir_len", pcir=pcir, pcir_len=pcir_len))

    npde_off = (pcir + pcir_len + 0xF) & ~0xF
    if npde_off + 0x0A <= n and data[npde_off : npde_off + 4] == SIG_NPDE:
        ver, npde_len, ext_blocks = struct.unpack_from("<HHH", data, npde_off + 4)
        if ver in (0x0100, 0x0101) and npde_len >= 0x0A and npde_off + npde_len <= n:
            npde_version = ver
            if ext_blocks > 0:
                blocks = ext_blocks
            if npde_len >= 0x0B:
                is_last = bool(data[npde_off + 0x0A] & 0x80)

    if blocks <= 0:
        raise PayloadError(tr("rom_chain.zero_blocks", offset=offset))

    return (
        img_sig.hex().upper(),
        pcir_sig.decode("ascii", errors="replace"),
        vendor,
        device,
        pcir_len,
        blocks,
        code_type,
        indicator,
        npde_version,
        is_last,
    )


def find_legacy(data: bytes, vendor: int, device: int) -> int:
    """Locate the unique valid x86 legacy option ROM image matching ``vendor:device``.

    Scans 0x200-aligned offsets for ``0x55 0xAA`` + ``PCIR`` + ``code_type == 0x00``,
    checks PCI ID match, length bounds, and 8-bit additive checksum == 0.
    Raises ``PayloadError`` if 0 or >1 matching legacy images are found.
    """
    target_id = (vendor & 0xFFFF) | ((device & 0xFFFF) << 16)
    matches: list[int] = []
    n = len(data)

    for offset in range(0, n - 0x20, 0x200):
        if data[offset : offset + 2] != SIG_OPROM:
            continue
        pcir_rel = struct.unpack_from("<H", data, offset + 0x18)[0]
        pcir = offset + pcir_rel
        if pcir + 0x18 > n:
            continue
        if data[pcir : pcir + 4] != SIG_PCIR:
            continue
        pci_id = struct.unpack_from("<I", data, pcir + 0x04)[0]
        if pci_id != target_id:
            continue
        code_type = data[pcir + 0x14]
        if code_type != 0x00:
            continue

        pcir_len = struct.unpack_from("<H", data, pcir + 0x0A)[0]
        blocks = struct.unpack_from("<H", data, pcir + 0x10)[0]
        if pcir_len >= 0x18 and pcir + pcir_len <= n:
            npde_off = (pcir + pcir_len + 0xF) & ~0xF
            if npde_off + 0x0A <= n and data[npde_off : npde_off + 4] == SIG_NPDE:
                ver, npde_len, ext_blocks = struct.unpack_from("<HHH", data, npde_off + 4)
                if ver in (0x0100, 0x0101) and npde_len >= 0x0A and npde_off + npde_len <= n and ext_blocks > 0:
                    blocks = ext_blocks

        img_len = blocks * 512
        if img_len <= 0 or offset + img_len > n:
            continue
        if (sum(data[offset : offset + img_len]) & 0xFF) != 0:
            continue
        matches.append(offset)

    if len(matches) == 0:
        raise PayloadError(tr("rom_chain.no_legacy_image", vendor=vendor, device=device))
    if len(matches) > 1:
        offsets_str = ", ".join(f"0x{m:X}" for m in matches)
        raise PayloadError(
            tr("rom_chain.multiple_legacy_images", count=len(matches), offsets=offsets_str)
        )
    return matches[0]


def chain_end(data: bytes, start: int) -> int:
    """Walk chained PCIR/NPDS images starting at ``start`` and return exclusive end offset."""
    n = len(data)
    cursor = start
    visited: set[int] = set()

    while True:
        if cursor in visited:
            raise PayloadError(tr("rom_chain.cycle_detected", offset=cursor))
        visited.add(cursor)

        (_, _, _, _, _, blocks, _, _, _, is_last) = _read_image_header(data, cursor)
        img_len = blocks * 512
        end = cursor + img_len
        if end > n:
            raise PayloadError(tr("rom_chain.image_truncated", offset=cursor, end=end, size=n))

        if is_last:
            return end
        cursor = end


def list_pcir_images(data: bytes) -> list[RomImageInfo]:
    """Scan a full VBIOS dump for all 0x200-aligned PCIR / NPDS images for UI inspection."""
    images: list[RomImageInfo] = []
    n = len(data)
    offset = 0
    idx = 0

    while offset + 0x20 <= n:
        sig = data[offset : offset + 2]
        if sig in (SIG_OPROM, SIG_NPDS_IMG):
            try:
                (
                    img_sig_hex,
                    pcir_sig_ascii,
                    vendor,
                    device,
                    _pcir_len,
                    blocks,
                    code_type,
                    indicator,
                    npde_version,
                    is_last,
                ) = _read_image_header(data, offset)
            except PayloadError:
                offset += 0x200
                continue

            img_len = blocks * 512
            end = offset + img_len
            if end <= n:
                csum = sum(data[offset:end]) & 0xFF
                images.append(
                    RomImageInfo(
                        index=idx,
                        start=offset,
                        end=end,
                        length=img_len,
                        signature=img_sig_hex,
                        pcir_signature=pcir_sig_ascii,
                        vendor_id=vendor,
                        device_id=device,
                        code_type=code_type,
                        indicator=indicator,
                        is_last=is_last,
                        blocks=blocks,
                        npde_version=npde_version,
                        checksum=csum,
                        checksum_valid=(csum == 0),
                    )
                )
                idx += 1
                offset = end
                continue
        offset += 0x200

    return images


def extract_chain(
    data: bytes,
    vendor: int,
    device: int,
    *,
    allow_future: bool = False,
) -> Chain:
    """Extract and validate the flashless-loadable PCIR/NPDS chain for ``vendor:device``.

    Enforces:
      - Family scope (TU10x, GA10x excl. GA100, AD10x, GB20x; optional FUTURE_NV)
      - Unique legacy image with valid additive checksum
      - Full chain bounds & checksum integrity
      - 512 KiB (0x80000) GSP buffer size limit for TU10x / GA10x / AD10x
    """
    family = classify_family(vendor, device, allow_future=allow_future)
    caps = get_family_capabilities(vendor, device)
    start = find_legacy(data, vendor, device)
    end = chain_end(data, start)
    payload = data[start:end]

    if caps.gsp_buffer_limit is not None and len(payload) > caps.gsp_buffer_limit:
        raise PayloadError(
            tr(
                "rom_chain.gsp_limit_exceeded",
                family=family,
                size=len(payload),
                limit=caps.gsp_buffer_limit,
            )
        )

    # Re-validate extracted slice starts cleanly at offset 0 and terminates at exact len
    rel_start = find_legacy(payload, vendor, device)
    if rel_start != 0:
        raise PayloadError(tr("rom_chain.chain_start_nonzero", offset=rel_start))
    rel_end = chain_end(payload, 0)
    if rel_end != len(payload):
        raise PayloadError(tr("rom_chain.chain_end_mismatch", end=rel_end, size=len(payload)))

    return Chain(data=payload, family=family, start=start, end=end)


def _find_enclosing_pcir_image_start(data: bytes, pos: int) -> int:
    """Locate the nearest 0x200-aligned legacy 0x55AA/PCIR image start at or before ``pos``."""
    n = len(data)
    limit = min(pos, n - 0x1A)
    start_cand = limit & ~0x1FF
    for cand in range(start_cand, -1, -0x200):
        if data[cand : cand + 2] != SIG_OPROM:
            continue
        pcir_rel = struct.unpack_from("<H", data, cand + 0x18)[0]
        pcir = cand + pcir_rel
        if pcir + 4 <= n and data[pcir : pcir + 4] == SIG_PCIR:
            return cand
    return 0


def parse_bit_info(data: bytes) -> dict[str, Any]:
    """Parse NVIDIA BIT (``\\xff\\xb8BIT\\x00``) header for VBIOS version and build date.

    Safely returns ``{}`` or a partial dict on malformed/truncated dumps; never raises.
    """
    n = len(data)
    bit_pos = data.find(SIG_BIT)
    if bit_pos < 0 or bit_pos + 11 > n:
        return {}

    try:
        hdr_ver, hdr_size, tok_size, tok_cnt = struct.unpack_from("<HBBB", data, bit_pos + 6)
    except struct.error:
        return {}

    if hdr_size < 12 or tok_size < 6 or tok_cnt == 0:
        return {}

    img_start = _find_enclosing_pcir_image_start(data, bit_pos)
    info: dict[str, Any] = {
        "bit_offset": bit_pos,
        "image_start": img_start,
        "header_version": hdr_ver,
        "token_count": tok_cnt,
    }

    tok_base = bit_pos + hdr_size
    for i in range(tok_cnt):
        entry_off = tok_base + i * tok_size
        if entry_off + 6 > n:
            break
        tid, _tver, tlen, toff = struct.unpack_from("<BBHH", data, entry_off)
        abs_off = img_start + toff
        if abs_off >= n:
            continue
        slice_end = min(abs_off + tlen, n)
        if tid == ord("B") and abs_off + 5 <= slice_end:
            v3, v2, v1, v0, oem = struct.unpack_from("<BBBBB", data, abs_off)
            info["vbios_version"] = f"{v0:02x}.{v1:02x}.{v2:02x}.{v3:02x}.{oem:02x}"
        elif tid == ord("i"):
            raw_tok = data[abs_off:slice_end]
            m_date = _RE_BUILD_DATE.search(raw_tok)
            if m_date:
                info["build_date"] = m_date.group(0).decode("ascii", errors="ignore")

    return info


def inspect_rom_universal(data: bytes) -> dict[str, Any]:
    """Inspect any NVIDIA VBIOS ROM (GTX 10-series through RTX 60-series+) without raising."""
    raw = bytes(data)
    images = list_pcir_images(raw)

    legacy_img: RomImageInfo | None = None
    for img in images:
        if img.signature == "55AA" and img.code_type == 0x00 and img.vendor_id == NVIDIA_VENDOR_ID:
            legacy_img = img
            break
    if legacy_img is None:
        for img in images:
            if img.vendor_id == NVIDIA_VENDOR_ID:
                legacy_img = img
                break

    legacy_offset: int | None = legacy_img.start if legacy_img is not None else None
    vendor_id: int | None = legacy_img.vendor_id if legacy_img is not None else None
    device_id: int | None = legacy_img.device_id if legacy_img is not None else None
    subsystem_id: int | None = None
    if legacy_offset is not None and legacy_offset + 0x1A <= len(raw):
        try:
            pcir_rel = struct.unpack_from("<H", raw, legacy_offset + 0x18)[0]
            pcir_off = legacy_offset + pcir_rel
            if pcir_off + 0x0C <= len(raw) and raw[pcir_off : pcir_off + 4] == SIG_PCIR:
                pcir_len = struct.unpack_from("<H", raw, pcir_off + 0x0A)[0]
                npde_aligned = (pcir_off + pcir_len + 0x0F) & ~0x0F
                search_start = pcir_off + pcir_len
                search_end = min(search_start + 0x40, len(raw) - 0x14)
                npde_off: int | None = None
                if npde_aligned + 0x14 <= len(raw) and raw[npde_aligned : npde_aligned + 4] == b"NPDE":
                    npde_off = npde_aligned
                elif search_end > search_start:
                    found_idx = raw.find(b"NPDE", search_start, search_end + 4)
                    if found_idx >= 0 and found_idx + 0x14 <= len(raw):
                        npde_off = found_idx
                if npde_off is not None:
                    npde_len = struct.unpack_from("<H", raw, npde_off + 6)[0]
                    if npde_len >= 0x14:
                        sub_ven, sub_dev = struct.unpack_from("<HH", raw, npde_off + 0x10)
                        if sub_ven != 0:
                            subsystem_id = (sub_dev << 16) | sub_ven
        except struct.error:
            pass
    pci_id: str | None = (
        f"{vendor_id:04x}:{device_id:04x}"
        if vendor_id is not None and device_id is not None
        else None
    )

    family: str | None = None
    capabilities: FamilyCapabilities | None = None
    generation_key: str | None = None
    generation_label: str | None = None
    if vendor_id == NVIDIA_VENDOR_ID and device_id is not None:
        capabilities = get_family_capabilities(vendor_id, device_id)
        family = capabilities.family
        generation_key = capabilities.generation_key
        generation_label = capabilities.generation_label

    bit_info = parse_bit_info(raw)
    vbios_version: str | None = bit_info.get("vbios_version")
    if not vbios_version:
        m_ver = _RE_VBIOS_VERSION.search(raw)
        if m_ver:
            vbios_version = m_ver.group(1).decode("ascii", errors="ignore").lower()

    chain_complete = False
    chain_end_offset: int | None = None
    truncation_reason: str | None = None
    if legacy_offset is not None:
        try:
            chain_end_offset = chain_end(raw, legacy_offset)
            chain_complete = True
        except PayloadError as exc:
            truncation_reason = str(exc)
    else:
        truncation_reason = "no_pcir_image"

    gb20x_v3_detected = False
    try:
        from .gb20x_editor import parse_directory

        parse_directory(raw)
        gb20x_v3_detected = True
    except Exception:
        gb20x_v3_detected = False

    return {
        "size": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "images": images,
        "legacy_offset": legacy_offset,
        "vendor_id": vendor_id,
        "device_id": device_id,
        "subsystem_id": subsystem_id,
        "pci_id": pci_id,
        "family": family,
        "generation_key": generation_key,
        "generation_label": generation_label,
        "capabilities": capabilities,
        "bit_info": bit_info,
        "vbios_version": vbios_version,
        "chain_complete": chain_complete,
        "chain_end_offset": chain_end_offset,
        "truncation_reason": truncation_reason,
        "gb20x_v3_detected": gb20x_v3_detected,
    }
