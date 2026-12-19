"""Native parser, verifier, and editor for NVIDIA Blackwell (GB20x) v3 object-directory VBIOS images."""

from __future__ import annotations

import hashlib
import json
import math
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .i18n import tr
from .models import EditChange, EditableField, RomEditPlan
from .rom_chain import PayloadError, chain_end, find_legacy, list_pcir_images

FORMAT_ID = "gb20x-object-directory-v3"
DIRECTORY_SHA384_REL_OFFSET = 0x209
DIRECTORY_HEADER_FMT = "<IIII"
DIRECTORY_HEADER_SIZE = 16
DIRECTORY_ENTRY_FMT = "<III48s"
DIRECTORY_ENTRY_SIZE = 60

NOTEBOOK_TGP_ROW_PREFIX = bytes.fromhex("010200000000012b07000ccc10")
DESKTOP_TGP_ROW_PREFIX = bytes.fromhex("010100000000012b07000ccc10")

OBJECT_ID_POWER_POLICY = 19  # 0x13
OBJECT_ID_THERMAL_POLICY = 27  # 0x1B


@dataclass(slots=True)
class DirectoryEntry:
    """Single 60-byte entry inside a GB20x v3 object directory."""

    index: int
    object_id: int
    entry_offset: int
    rel_offset: int
    abs_offset: int
    length: int
    sha384: bytes

    @property
    def sha384_offset(self) -> int:
        return self.entry_offset + 12


@dataclass(slots=True)
class DirectoryLayout:
    """Dynamically parsed layout of a GB20x v3 object directory and enclosing images."""

    dir_image_start: int
    dir_image_end: int
    npds_image_start: int | None
    chain_end_offset: int
    dir_sha384_offset: int
    dir_sha384_stored: bytes
    dir_header_offset: int
    version: int
    header_size: int
    object_count: int
    pci_device_id: int
    entries_end: int
    data_base: int
    entries: list[DirectoryEntry]
    objects_by_id: dict[int, DirectoryEntry]


def _sha384(data: bytes | bytearray | memoryview) -> bytes:
    return hashlib.sha384(data).digest()


def _sha256_hex(data: bytes | bytearray | memoryview) -> str:
    return hashlib.sha256(data).hexdigest()


def _fix_additive_checksum(buf: bytearray, start: int, end: int) -> int:
    """Adjust the last byte of ``buf[start:end]`` so its 8-bit sum is 0.

    Returns the checksum byte offset.
    """
    csum_off = end - 1
    current_sum = sum(buf[start:csum_off]) & 0xFF
    new_byte = (-current_sum) & 0xFF
    buf[csum_off] = new_byte
    return csum_off


def _compute_byte_ranges(before: bytes, after: bytes) -> tuple[int, list[dict[str, Any]]]:
    """Return total changed byte count and merged contiguous diff ranges."""
    if len(before) != len(after):
        raise ValueError(tr("editor.diff_length_mismatch"))

    ranges: list[dict[str, Any]] = []
    changed = 0
    in_range = False
    start = 0

    for i in range(len(before)):
        if before[i] != after[i]:
            changed += 1
            if not in_range:
                in_range = True
                start = i
        elif in_range:
            ranges.append(
                {
                    "start": start,
                    "end_exclusive": i,
                    "before": before[start:i].hex(),
                    "after": after[start:i].hex(),
                }
            )
            in_range = False

    if in_range:
        end = len(before)
        ranges.append(
            {
                "start": start,
                "end_exclusive": end,
                "before": before[start:end].hex(),
                "after": after[start:end].hex(),
            }
        )

    return changed, ranges


def parse_directory(data: bytes | bytearray) -> DirectoryLayout:
    """Dynamically locate and parse the ``gb20x-object-directory-v3`` structure.

    Never uses hardcoded absolute file offsets: scans PCIR images for the
    FWSEC/directory image carrying a SHA-384 envelope at ``img_start + 0x209``
    whose digest matches a following v3 directory header and entry table.
    """
    raw = bytes(data)
    images = list_pcir_images(raw)
    candidates: list[DirectoryLayout] = []

    for img in images:
        if img.signature != "55AA":
            continue
        sha_off = img.start + DIRECTORY_SHA384_REL_OFFSET
        if sha_off + 48 > img.end:
            continue
        stored_sha = raw[sha_off : sha_off + 48]

        # Scan candidate directory header positions inside the PCIR image
        scan_start = sha_off + 48
        scan_end = min(img.end, sha_off + 0x4000)
        for cand in range(scan_start, scan_end - DIRECTORY_HEADER_SIZE):
            ver, hsz, obj_count, pci_dev = struct.unpack_from(DIRECTORY_HEADER_FMT, raw, cand)
            if ver != 3 or hsz != DIRECTORY_HEADER_SIZE:
                continue
            if not (1 <= obj_count <= 1024):
                continue
            entries_end = cand + hsz + obj_count * DIRECTORY_ENTRY_SIZE
            if entries_end > len(raw):
                continue
            if _sha384(raw[cand:entries_end]) != stored_sha:
                continue

            data_base = entries_end
            entries: list[DirectoryEntry] = []
            objects_by_id: dict[int, DirectoryEntry] = {}

            for idx in range(obj_count):
                e_off = cand + hsz + idx * DIRECTORY_ENTRY_SIZE
                oid, rel_off, length, obj_sha = struct.unpack_from(DIRECTORY_ENTRY_FMT, raw, e_off)
                abs_off = data_base + rel_off
                entry = DirectoryEntry(
                    index=idx,
                    object_id=oid,
                    entry_offset=e_off,
                    rel_offset=rel_off,
                    abs_offset=abs_off,
                    length=length,
                    sha384=obj_sha,
                )
                entries.append(entry)
                if oid not in objects_by_id:
                    objects_by_id[oid] = entry

            # Identify enclosing chain end (follows NPDS image right after directory PCIR if present)
            npds_start: int | None = None
            try:
                c_end = chain_end(raw, img.start)
                if c_end > img.end and raw[img.end : img.end + 2] == b"\x56\x4e":
                    npds_start = img.end
            except PayloadError:
                c_end = img.end

            candidates.append(
                DirectoryLayout(
                    dir_image_start=img.start,
                    dir_image_end=img.end,
                    npds_image_start=npds_start,
                    chain_end_offset=c_end,
                    dir_sha384_offset=sha_off,
                    dir_sha384_stored=stored_sha,
                    dir_header_offset=cand,
                    version=ver,
                    header_size=hsz,
                    object_count=obj_count,
                    pci_device_id=pci_dev,
                    entries_end=entries_end,
                    data_base=data_base,
                    entries=entries,
                    objects_by_id=objects_by_id,
                )
            )
            break

    if not candidates:
        raise PayloadError(tr("editor.dir_not_found"))

    # Prefer the main FWSEC/policy directory containing Object 19 (and largest object_count)
    with_power = [c for c in candidates if OBJECT_ID_POWER_POLICY in c.objects_by_id]
    pool = with_power if with_power else candidates
    return max(pool, key=lambda c: c.object_count)


def verify_integrity(data: bytes | bytearray) -> dict[str, Any]:
    """Verify directory SHA-384, all object SHA-384 hashes, and PCIR/NPDS checksums."""
    raw = bytes(data)
    layout = parse_directory(raw)

    dir_calc = _sha384(raw[layout.dir_header_offset : layout.entries_end])
    dir_sha_valid = dir_calc == layout.dir_sha384_stored

    bad_object_ids: list[int] = []
    for entry in layout.entries:
        obj_end = entry.abs_offset + entry.length
        if obj_end > len(raw):
            bad_object_ids.append(entry.object_id)
            continue
        if _sha384(raw[entry.abs_offset : obj_end]) != entry.sha384:
            bad_object_ids.append(entry.object_id)

    dir_img_csum = sum(raw[layout.dir_image_start : layout.dir_image_end]) & 0xFF
    range_csum = sum(raw[layout.dir_image_start : layout.chain_end_offset]) & 0xFF
    image_checksums = [dir_img_csum, range_csum]
    if layout.npds_image_start is not None:
        npds_csum = sum(raw[layout.npds_image_start : layout.chain_end_offset]) & 0xFF
    else:
        npds_csum = 0

    pci_images = list_pcir_images(raw)
    pci_image_checksums = [
        {"start": img.start, "checksum": img.checksum} for img in pci_images
    ]

    legacy_ok = True
    try:
        find_legacy(raw, 0x10DE, layout.pci_device_id)
    except PayloadError:
        legacy_ok = False

    valid = (
        dir_sha_valid
        and len(bad_object_ids) == 0
        and dir_img_csum == 0
        and range_csum == 0
        and npds_csum == 0
    )

    return {
        "valid": valid,
        "format": FORMAT_ID,
        "pci_device": f"10de:{layout.pci_device_id:04x}",
        "object_count": layout.object_count,
        "bad_object_ids": bad_object_ids,
        "directory_sha384_valid": dir_sha_valid,
        "image_checksums": image_checksums,
        "npds_checksum": npds_csum,
        "pci_image_checksums": pci_image_checksums,
        "legacy_valid": legacy_ok,
        "dir_image_start": layout.dir_image_start,
        "dir_image_end": layout.dir_image_end,
        "chain_end_offset": layout.chain_end_offset,
        "cryptographic_signature": "not verified",
        "scope": "recognized format integrity; cryptographic signatures unverified",
    }


@dataclass(slots=True)
class _ParsedPowerPolicy:
    entry: DirectoryEntry
    tgp_row_offset: int
    is_notebook_layout: bool
    power_min_off: int
    power_default_off: int
    power_max_off: int
    base_tgp_off: int | None
    runtime_unlock_state: int | None
    runtime_unlock_off: int | None
    ocp_rated_off: int | None
    ocp_max_off: int | None


def _parse_power_policy(raw: bytes, layout: DirectoryLayout) -> _ParsedPowerPolicy | None:
    entry = layout.objects_by_id.get(OBJECT_ID_POWER_POLICY)
    if entry is None:
        return None
    obj = raw[entry.abs_offset : entry.abs_offset + entry.length]
    if len(obj) < 0x40 or obj[0] != 0x40:
        return None

    hdr_size = obj[1]
    row_size = obj[2]
    row_count = obj[3]
    if hdr_size < 24 or row_size < 32 or hdr_size + row_size > len(obj):
        return None

    # Locate TGP row by known structural prefix (notebook first, then desktop fallback)
    is_notebook = False
    rel_row = obj.find(NOTEBOOK_TGP_ROW_PREFIX, hdr_size)
    if rel_row >= 0:
        is_notebook = True
    else:
        rel_row = obj.find(DESKTOP_TGP_ROW_PREFIX, hdr_size)
        if rel_row < 0:
            return None

    abs_row = entry.abs_offset + rel_row
    base_tgp_off: int | None = None
    if is_notebook and rel_row + 77 <= len(obj):
        base_val = struct.unpack_from("<I", obj, rel_row + 73)[0]
        if base_val > 0:
            base_tgp_off = abs_row + 73

    # Inspect header bytes 21..23 for runtime_power_limit_unlock flag
    runtime_unlock_state: int | None = None
    runtime_unlock_off: int | None = None
    hdr_21_23 = obj[21:24]
    if hdr_21_23 == b"\xff\xff\x02":
        runtime_unlock_state = 0
        runtime_unlock_off = entry.abs_offset + 22
    elif hdr_21_23 == b"\xff\x02\x02":
        runtime_unlock_state = 1
        runtime_unlock_off = entry.abs_offset + 22

    # Inspect NVVDD output OCP row (row 13, type 0x07, monitor 26 / 0x1A)
    ocp_rated_off: int | None = None
    ocp_max_off: int | None = None
    if row_count > 13:
        r13_rel = hdr_size + 13 * row_size
        if r13_rel + 25 <= len(obj):
            r13 = obj[r13_rel : r13_rel + 25]
            if r13[0] == 0x07 and r13[5] == 0x1A:
                rated_ma, max_ma = struct.unpack_from("<II", r13, 17)
                if 1 <= rated_ma <= 5_000_000 and 1 <= max_ma <= 5_000_000:
                    ocp_rated_off = entry.abs_offset + r13_rel + 17
                    ocp_max_off = entry.abs_offset + r13_rel + 21

    return _ParsedPowerPolicy(
        entry=entry,
        tgp_row_offset=abs_row,
        is_notebook_layout=is_notebook,
        power_min_off=abs_row + 13,
        power_default_off=abs_row + 17,
        power_max_off=abs_row + 21,
        base_tgp_off=base_tgp_off,
        runtime_unlock_state=runtime_unlock_state,
        runtime_unlock_off=runtime_unlock_off,
        ocp_rated_off=ocp_rated_off,
        ocp_max_off=ocp_max_off,
    )


@dataclass(slots=True)
class _ParsedThermalPolicy:
    entry: DirectoryEntry
    temp_offsets: tuple[int, int, int]
    current_c: float
    entry2_temps_c: tuple[float, float, float] | None


def _parse_thermal_policy(raw: bytes, layout: DirectoryLayout) -> _ParsedThermalPolicy | None:
    entry = layout.objects_by_id.get(OBJECT_ID_THERMAL_POLICY)
    if entry is None:
        return None
    obj = raw[entry.abs_offset : entry.abs_offset + entry.length]
    if len(obj) < 12 + 48 or obj[0] != 0x20:
        return None

    hdr_size = obj[1]
    entry_size = obj[2]
    entry_count = obj[3]
    if hdr_size != 0x0C or entry_size != 0x30 or entry_count < 1:
        return None
    if hdr_size + entry_size > len(obj):
        return None

    e0 = obj[hdr_size : hdr_size + entry_size]
    if e0[0] != 1 or e0[1] != 1:
        return None
    t0, t1, t2 = struct.unpack_from("<hhh", e0, 2)
    if not (t0 == t1 == t2 and 1280 <= t0 <= 4000):  # 40°C .. 125°C
        return None

    entry2_temps: tuple[float, float, float] | None = None
    if entry_count >= 3 and hdr_size + 3 * entry_size <= len(obj):
        e2 = obj[hdr_size + 2 * entry_size : hdr_size + 3 * entry_size]
        if e2[0] == 1 and e2[1] == 1:
            et0, et1, et2 = struct.unpack_from("<hhh", e2, 2)
            entry2_temps = (et0 / 32.0, et1 / 32.0, et2 / 32.0)

    abs_e0 = entry.abs_offset + hdr_size
    return _ParsedThermalPolicy(
        entry=entry,
        temp_offsets=(abs_e0 + 2, abs_e0 + 4, abs_e0 + 6),
        current_c=t0 / 32.0,
        entry2_temps_c=entry2_temps,
    )


def inspect_fields(data: bytes | bytearray) -> list[EditableField]:
    """Parse and return all recognized editable & read-only fields from a GB20x VBIOS."""
    raw = bytes(data)
    layout = parse_directory(raw)
    fields: list[EditableField] = []

    power = _parse_power_policy(raw, layout)
    if power is not None:
        min_mw = struct.unpack_from("<I", raw, power.power_min_off)[0]
        def_mw = struct.unpack_from("<I", raw, power.power_default_off)[0]
        max_mw = struct.unpack_from("<I", raw, power.power_max_off)[0]
        min_w = min_mw / 1000.0
        def_w = def_mw / 1000.0
        max_w = max_mw / 1000.0

        fields.append(
            EditableField(
                key="power_max_w",
                label=tr("editor.field.power_max_w.label"),
                category=tr("editor.cat.power_policy"),
                units="W",
                current=max_w,
                editable=True,
                capability_status="supported",
                object_id=OBJECT_ID_POWER_POLICY,
                offset=power.power_max_off,
                stored_units="mW",
                storage_encoding="<I",
                min_value=def_w,
                max_value=250.0,
                description=tr("editor.field.power_max_w.desc"),
                extra={"notebook_tgp": power.is_notebook_layout, "factory_default_w": def_w},
            )
        )
        fields.append(
            EditableField(
                key="power_default_w",
                label=tr("editor.field.power_default_w.label"),
                category=tr("editor.cat.power_policy"),
                units="W",
                current=def_w,
                editable=True,
                capability_status="supported",
                object_id=OBJECT_ID_POWER_POLICY,
                offset=power.power_default_off,
                stored_units="mW",
                storage_encoding="<I",
                min_value=min_w,
                max_value=max_w,
                description=tr("editor.field.power_default_w.desc"),
                extra={"notebook_tgp": power.is_notebook_layout},
            )
        )
        fields.append(
            EditableField(
                key="power_min_w",
                label=tr("editor.field.power_min_w.label"),
                category=tr("editor.cat.power_policy"),
                units="W",
                current=min_w,
                editable=True,
                capability_status="supported",
                object_id=OBJECT_ID_POWER_POLICY,
                offset=power.power_min_off,
                stored_units="mW",
                storage_encoding="<I",
                min_value=1.0,
                max_value=def_w,
                description=tr("editor.field.power_min_w.desc"),
                extra={"notebook_tgp": power.is_notebook_layout},
            )
        )

        if power.base_tgp_off is not None:
            base_mw = struct.unpack_from("<I", raw, power.base_tgp_off)[0]
            fields.append(
                EditableField(
                    key="notebook_base_tgp_w",
                    label=tr("editor.field.notebook_base_tgp_w.label"),
                    category=tr("editor.cat.power_policy"),
                    units="W",
                    current=base_mw / 1000.0,
                    editable=True,
                    capability_status="supported",
                    object_id=OBJECT_ID_POWER_POLICY,
                    offset=power.base_tgp_off,
                    stored_units="mW",
                    storage_encoding="<I",
                    min_value=def_w,
                    max_value=max_w,
                    description=tr("editor.field.notebook_base_tgp_w.desc"),
                    experimental=True,
                    warning=tr("editor.field.notebook_base_tgp_w.warn"),
                )
            )

        if power.runtime_unlock_state is not None and power.runtime_unlock_off is not None:
            fields.append(
                EditableField(
                    key="runtime_power_limit_unlock",
                    label=tr("editor.field.runtime_power_limit_unlock.label"),
                    category=tr("editor.cat.power_policy"),
                    units="flag",
                    current=power.runtime_unlock_state,
                    editable=False,
                    capability_status="read-only",
                    object_id=OBJECT_ID_POWER_POLICY,
                    offset=power.runtime_unlock_off,
                    stored_units="flag",
                    storage_encoding="<B",
                    min_value=0,
                    max_value=1,
                    description=tr("editor.field.runtime_power_limit_unlock.desc"),
                    experimental=True,
                )
            )

        if power.ocp_rated_off is not None and power.ocp_max_off is not None:
            rated_ma = struct.unpack_from("<I", raw, power.ocp_rated_off)[0]
            max_ma = struct.unpack_from("<I", raw, power.ocp_max_off)[0]
            fields.append(
                EditableField(
                    key="nvvdd_output_ocp_rated_ma",
                    label=tr("editor.field.nvvdd_output_ocp_rated_ma.label"),
                    category=tr("editor.cat.ocp"),
                    units="mA",
                    current=rated_ma,
                    editable=False,
                    capability_status="read-only",
                    object_id=OBJECT_ID_POWER_POLICY,
                    offset=power.ocp_rated_off,
                    stored_units="mA",
                    storage_encoding="<I",
                    description=tr("editor.field.nvvdd_output_ocp_rated_ma.desc"),
                )
            )
            fields.append(
                EditableField(
                    key="nvvdd_output_ocp_max_ma",
                    label=tr("editor.field.nvvdd_output_ocp_max_ma.label"),
                    category=tr("editor.cat.ocp"),
                    units="mA",
                    current=max_ma,
                    editable=False,
                    capability_status="read-only",
                    object_id=OBJECT_ID_POWER_POLICY,
                    offset=power.ocp_max_off,
                    stored_units="mA",
                    storage_encoding="<I",
                    description=tr("editor.field.nvvdd_output_ocp_max_ma.desc"),
                )
            )

    thermal = _parse_thermal_policy(raw, layout)
    if thermal is not None:
        warn = ""
        if thermal.entry2_temps_c is not None:
            warn = tr(
                "editor.field.max_operating_temp_c.entry2_warn",
                t0=thermal.entry2_temps_c[0],
                t1=thermal.entry2_temps_c[1],
                t2=thermal.entry2_temps_c[2],
            )
        fields.append(
            EditableField(
                key="max_operating_temp_c",
                label=tr("editor.field.max_operating_temp_c.label"),
                category=tr("editor.cat.thermal_policy"),
                units="°C",
                current=thermal.current_c,
                editable=True,
                capability_status="supported",
                object_id=OBJECT_ID_THERMAL_POLICY,
                offset=thermal.temp_offsets[0],
                stored_units="1/32 °C",
                storage_encoding="<h",
                min_value=40.0,
                max_value=thermal.current_c,
                description=tr("editor.field.max_operating_temp_c.desc"),
                experimental=True,
                warning=warn,
                extra={
                    "temp_offsets": list(thermal.temp_offsets),
                    "entry2_temps_c": list(thermal.entry2_temps_c) if thermal.entry2_temps_c else None,
                },
            )
        )

    return fields


def apply_edits(
    data: bytes | bytearray,
    requested: dict[str, float | int | str],
    source_path: str = "",
) -> tuple[bytes, RomEditPlan]:
    """Apply requested field edits to a GB20x VBIOS dump and repair all hashes & checksums.

    Returns:
        (modified_bytes, RomEditPlan)
    """
    before = bytes(data)
    layout = parse_directory(before)
    power = _parse_power_policy(before, layout)
    thermal = _parse_thermal_policy(before, layout)

    buf = bytearray(before)
    edits: list[EditChange] = []
    changed_object_ids: set[int] = set()
    warnings: list[str] = []
    normalized_requested: dict[str, str] = {}

    if not requested:
        raise ValueError(tr("editor.err.no_fields"))

    # Validate current power values for cross-field sanity checks
    def _val_w(v: float | int | str) -> int:
        fv = float(v)
        if not math.isfinite(fv) or fv <= 0:
            raise ValueError(tr("editor.err.invalid_power", value=v))
        mw = int(round(fv * 1000.0))
        if mw <= 0 or mw > 0xFFFFFFFF:
            raise ValueError(tr("editor.err.power_uint32_range", value=v, mw=mw))
        return mw

    new_power_mw: dict[str, int] = {}
    if power is not None:
        new_power_mw["power_min_w"] = struct.unpack_from("<I", buf, power.power_min_off)[0]
        new_power_mw["power_default_w"] = struct.unpack_from("<I", buf, power.power_default_off)[0]
        new_power_mw["power_max_w"] = struct.unpack_from("<I", buf, power.power_max_off)[0]
        if power.base_tgp_off is not None:
            new_power_mw["notebook_base_tgp_w"] = struct.unpack_from("<I", buf, power.base_tgp_off)[0]

    for key, raw_val in requested.items():
        normalized_requested[key] = str(raw_val)

        if key in ("power_min_w", "power_default_w", "power_max_w", "notebook_base_tgp_w"):
            if power is None:
                raise PayloadError(tr("editor.err.power_table_missing"))
            target_off = {
                "power_min_w": power.power_min_off,
                "power_default_w": power.power_default_off,
                "power_max_w": power.power_max_off,
                "notebook_base_tgp_w": power.base_tgp_off,
            }[key]
            if target_off is None:
                raise PayloadError(tr("editor.err.field_absent").format(key=key))

            before_mw = struct.unpack_from("<I", buf, target_off)[0]
            after_mw = _val_w(raw_val)
            new_power_mw[key] = after_mw
            if after_mw != before_mw:
                struct.pack_into("<I", buf, target_off, after_mw)
                edits.append(
                    EditChange(
                        field=key,
                        offset=target_off,
                        before_raw=before_mw,
                        after_raw=after_mw,
                        before_value=before_mw / 1000.0,
                        after_value=after_mw / 1000.0,
                        units="W",
                        stored_units="mW",
                        object_id=OBJECT_ID_POWER_POLICY,
                        requested=True,
                    )
                )
                changed_object_ids.add(OBJECT_ID_POWER_POLICY)

        elif key == "max_operating_temp_c":
            if thermal is None:
                raise PayloadError(tr("editor.err.thermal_table_missing"))
            temp_c = float(raw_val)
            if not math.isfinite(temp_c) or not (40.0 <= temp_c <= 105.0):
                raise ValueError(tr("editor.err.temp_range", temp=temp_c))
            if temp_c > thermal.current_c:
                warnings.append(
                    tr("editor.warn.temp_raised", old=thermal.current_c, new=temp_c)
                )
            after_raw = int(round(temp_c * 32.0))
            before_raw = struct.unpack_from("<h", buf, thermal.temp_offsets[0])[0]
            if after_raw != before_raw:
                for t_off in thermal.temp_offsets:
                    struct.pack_into("<h", buf, t_off, after_raw)
                edits.append(
                    EditChange(
                        field=key,
                        offset=thermal.temp_offsets[0],
                        before_raw=before_raw,
                        after_raw=after_raw,
                        before_value=before_raw / 32.0,
                        after_value=after_raw / 32.0,
                        units="°C",
                        stored_units="1/32 °C",
                        object_id=OBJECT_ID_THERMAL_POLICY,
                        requested=True,
                    )
                )
                changed_object_ids.add(OBJECT_ID_THERMAL_POLICY)

        else:
            raise ValueError(tr("editor.err.unsupported_or_ro").format(key=key))

    # Cross-field power policy validation
    if power is not None:
        pmin = new_power_mw["power_min_w"]
        pdef = new_power_mw["power_default_w"]
        pmax = new_power_mw["power_max_w"]
        if pmin > pdef:
            raise ValueError(
                tr("editor.err.min_gt_default", pmin=pmin / 1000, pdef=pdef / 1000)
            )
        if pdef > pmax:
            raise ValueError(
                tr("editor.err.default_gt_max", pdef=pdef / 1000, pmax=pmax / 1000)
            )
        if "notebook_base_tgp_w" in new_power_mw:
            pbase = new_power_mw["notebook_base_tgp_w"]
            if not (pdef <= pbase <= pmax):
                warnings.append(
                    tr(
                        "editor.err.base_out_of_range",
                        pbase=pbase / 1000,
                        pdef=pdef / 1000,
                        pmax=pmax / 1000,
                    )
                )

    integrity_repairs: list[dict[str, Any]] = []

    if edits:
        # 1. Recompute SHA-384 for each modified object
        for oid in sorted(changed_object_ids):
            entry = layout.objects_by_id[oid]
            new_obj_sha = _sha384(buf[entry.abs_offset : entry.abs_offset + entry.length])
            buf[entry.sha384_offset : entry.sha384_offset + 48] = new_obj_sha
            integrity_repairs.append(
                {
                    "kind": "object_sha384",
                    "offset": entry.sha384_offset,
                    "object_id": oid,
                }
            )

        # 2. Recompute directory SHA-384 envelope
        new_dir_sha = _sha384(buf[layout.dir_header_offset : layout.entries_end])
        buf[layout.dir_sha384_offset : layout.dir_sha384_offset + 48] = new_dir_sha
        integrity_repairs.append(
            {
                "kind": "directory_sha384",
                "offset": layout.dir_sha384_offset,
            }
        )

        # 3. Recompute directory PCIR image additive checksum
        dir_csum_off = _fix_additive_checksum(buf, layout.dir_image_start, layout.dir_image_end)
        integrity_repairs.append(
            {
                "kind": "additive_checksum",
                "offset": dir_csum_off,
            }
        )

        # 4. Recompute NPDS / chain-end additive checksum so both NPDS image and combined range sum to 0
        if layout.chain_end_offset > layout.dir_image_end:
            npds_start = layout.npds_image_start if layout.npds_image_start is not None else layout.dir_image_start
            tail_csum_off = _fix_additive_checksum(buf, npds_start, layout.chain_end_offset)
            integrity_repairs.append(
                {
                    "kind": "additive_checksum",
                    "offset": tail_csum_off,
                }
            )

    after = bytes(buf)
    integrity = verify_integrity(after)
    if not integrity["valid"]:
        raise RuntimeError(tr("editor.err.integrity_failed", integrity=integrity))

    changed_bytes, byte_ranges = _compute_byte_ranges(before, after)

    plan = RomEditPlan(
        source_path=source_path,
        source_sha256=_sha256_hex(before),
        output_sha256=_sha256_hex(after),
        size=len(after),
        pci_device=f"10de:{layout.pci_device_id:04x}",
        format=FORMAT_ID,
        requested=normalized_requested,
        edits=edits,
        integrity_repairs=integrity_repairs,
        changed_object_ids=sorted(changed_object_ids),
        changed_bytes=changed_bytes,
        byte_ranges=byte_ranges,
        integrity={
            "object_count": integrity["object_count"],
            "bad_object_ids": integrity["bad_object_ids"],
            "directory_sha384_valid": integrity["directory_sha384_valid"],
            "image_checksums": integrity["image_checksums"],
            "pci_image_checksums": integrity["pci_image_checksums"],
            "valid": integrity["valid"],
            "cryptographic_signature": integrity["cryptographic_signature"],
            "scope": integrity["scope"],
        },
        warnings=warnings,
    )
    return after, plan


def load_sidecar_json(path: str | Path) -> dict[str, Any]:
    """Load an external Vix Editor schema_version 1 sidecar JSON plan."""
    p = Path(path)
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(tr("editor.err.sidecar_format"))
    schema_ver = data.get("schema_version")
    if schema_ver != 1:
        raise ValueError(tr("editor.err.sidecar_schema", ver=schema_ver))
    return data


def find_matching_sidecar(rom_path: str | Path) -> Path | None:
    """Return ``<rom_path>.json`` if it exists alongside the ROM file."""
    candidate = Path(f"{rom_path}.json")
    return candidate if candidate.is_file() else None


def write_sidecar_json(plan: RomEditPlan, path: str | Path) -> Path:
    """Write a clean JSON edit plan / sidecar atomically."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(plan.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)
    return p
