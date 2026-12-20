"""Official signed-ROM verification and signature-status analysis (strictly read-only)."""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from . import gb20x_editor
from .i18n import tr
from .paths import nvflash_subprocess_kwargs, stage_input_for_nvflash
from .rom_chain import inspect_rom_universal

_SUBSYS_PAIR_RE = re.compile(r"Subsystem\s*(?:ID)?\s*[:=]\s*([0-9A-Fa-f]{4})\s*[:\-]\s*([0-9A-Fa-f]{4})", re.IGNORECASE)
_SUBSYS_HEX_RE = re.compile(r"Subsystem\s*(?:ID)?\s*[:=]\s*(?:0x)?([0-9A-Fa-f]{8})\b", re.IGNORECASE)

_NVFW_MAGIC = b"NVFW"
_NVFW_SCAN_LIMIT = 0x4000
_CERT_MARKERS: tuple[bytes, ...] = (
    b"NVIDIA Corporation",
    b"BIOS Certificate",
    b"BCRT",
    b"NVGI",
)
_NVFLASH_FAIL_KEYWORDS: tuple[str, ...] = (
    "invalid signature",
    "signature mismatch",
    "certificate check failed",
    "invalid firmware",
    "unsigned",
    "corrupt",
    "signature error",
    "failed",
)

NvFlashVersionRunner = Callable[[list[str]], subprocess.CompletedProcess[str]]


@dataclass(slots=True)
class SignatureAnalysis:
    """Result of evaluating whether a VBIOS ROM is an intact officially signed image."""

    status: str  # "verified_official" | "likely_official_unverified" | "modified_unsigned" | "incomplete_shadow" | "invalid_rom"
    can_spi_flash: bool
    recommended_mode: str  # "spi_or_flashless" | "flashless_only" | "blocked"
    has_nvfw_header: bool
    has_cert_markers: bool
    sidecar_marked_modified: bool
    nvflash_checked: bool
    nvflash_verified: bool
    nvflash_summary: str
    reasons: list[str] = field(default_factory=list)
    rom_vendor_id: int | None = None
    rom_device_id: int | None = None
    rom_subsystem_id: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _default_version_runner(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=20.0,
        check=False,
        **nvflash_subprocess_kwargs(),
    )


def _check_sidecar_modified(rom_path: Path | str | None) -> bool:
    if rom_path is None:
        return False
    p = Path(rom_path)
    sidecar_path = gb20x_editor.find_matching_sidecar(p)
    if sidecar_path is None:
        return False
    try:
        sidecar = gb20x_editor.load_sidecar_json(sidecar_path)
    except (OSError, ValueError):
        return False
    edits = sidecar.get("edits")
    if isinstance(edits, list) and len(edits) > 0:
        return True
    crypto_field = str(sidecar.get("cryptographic_signatures", "")).lower()
    if "not verified" in crypto_field:
        return True
    return False


def _parse_subsystem_id(text: str) -> int | None:
    if not text:
        return None
    m_pair = _SUBSYS_PAIR_RE.search(text)
    if m_pair:
        sub_ven = int(m_pair.group(1), 16)
        sub_dev = int(m_pair.group(2), 16)
        return (sub_dev << 16) | sub_ven
    m_hex = _SUBSYS_HEX_RE.search(text)
    if m_hex:
        return int(m_hex.group(1), 16)
    return None


def _run_nvflash_version(
    nvflash_exe: Path,
    rom_bytes: bytes,
    rom_path: Path | None,
    runner: NvFlashVersionRunner,
) -> subprocess.CompletedProcess[str]:
    with stage_input_for_nvflash(rom_path, rom_bytes) as safe_rom:
        cmd = [str(nvflash_exe), "--version", str(safe_rom)]
        return runner(cmd)


def analyze_rom_signature(
    rom_bytes: bytes,
    rom_path: Path | str | None = None,
    nvflash_exe: Path | None = None,
    runner: NvFlashVersionRunner | None = None,
) -> SignatureAnalysis:
    """Analyze ROM structural integrity, sidecar provenance, and optional read-only nvflash check."""
    raw = bytes(rom_bytes)
    reasons: list[str] = []

    has_nvfw_header = _NVFW_MAGIC in raw[:_NVFW_SCAN_LIMIT]
    has_cert_markers = any(marker in raw for marker in _CERT_MARKERS)
    sidecar_marked_modified = _check_sidecar_modified(rom_path)

    # 1. Universal PCIR/NPDS/NPDE chain completeness
    insp = inspect_rom_universal(raw)
    rom_ven = int(insp["vendor_id"]) if insp.get("vendor_id") is not None else None
    rom_dev = int(insp["device_id"]) if insp.get("device_id") is not None else None
    rom_sub = int(insp["subsystem_id"]) if insp.get("subsystem_id") is not None else None
    if not insp.get("chain_complete", False):
        return SignatureAnalysis(
            status="incomplete_shadow",
            can_spi_flash=False,
            recommended_mode="blocked",
            has_nvfw_header=has_nvfw_header,
            has_cert_markers=has_cert_markers,
            sidecar_marked_modified=sidecar_marked_modified,
            nvflash_checked=False,
            nvflash_verified=False,
            nvflash_summary="",
            reasons=[tr("sig.reason.incomplete_chain")],
            rom_vendor_id=rom_ven,
            rom_device_id=rom_dev,
            rom_subsystem_id=rom_sub,
        )

    # 2. Validate every discovered image checksum
    images = insp.get("images") or []
    if any(not getattr(img, "checksum_valid", False) for img in images):
        return SignatureAnalysis(
            status="invalid_rom",
            can_spi_flash=False,
            recommended_mode="blocked",
            has_nvfw_header=has_nvfw_header,
            has_cert_markers=has_cert_markers,
            sidecar_marked_modified=sidecar_marked_modified,
            nvflash_checked=False,
            nvflash_verified=False,
            nvflash_summary="",
            reasons=[tr("sig.reason.checksum_invalid")],
            rom_vendor_id=rom_ven,
            rom_device_id=rom_dev,
            rom_subsystem_id=rom_sub,
        )

    # 3. Validate GB20x v3 object directory SHA-384 / checksum integrity when present
    if insp.get("gb20x_v3_detected", False):
        try:
            integrity = gb20x_editor.verify_integrity(raw)
        except Exception:
            integrity = {"valid": False}
        if not integrity.get("valid", False):
            return SignatureAnalysis(
                status="invalid_rom",
                can_spi_flash=False,
                recommended_mode="blocked",
                has_nvfw_header=has_nvfw_header,
                has_cert_markers=has_cert_markers,
                sidecar_marked_modified=sidecar_marked_modified,
                nvflash_checked=False,
                nvflash_verified=False,
                nvflash_summary="",
                reasons=[tr("sig.reason.gb20x_invalid")],
                rom_vendor_id=rom_ven,
                rom_device_id=rom_dev,
                rom_subsystem_id=rom_sub,
            )

    if has_nvfw_header:
        reasons.append(tr("sig.reason.nvfw_present"))
    if has_cert_markers:
        reasons.append(tr("sig.reason.cert_markers_present"))

    # 4 & 6. Sidecar marks this ROM as modified/unsigned
    if sidecar_marked_modified:
        reasons.append(tr("sig.reason.sidecar_modified"))
        return SignatureAnalysis(
            status="modified_unsigned",
            can_spi_flash=False,
            recommended_mode="flashless_only",
            has_nvfw_header=has_nvfw_header,
            has_cert_markers=has_cert_markers,
            sidecar_marked_modified=True,
            nvflash_checked=False,
            nvflash_verified=False,
            nvflash_summary="",
            reasons=reasons,
            rom_vendor_id=rom_ven,
            rom_device_id=rom_dev,
            rom_subsystem_id=rom_sub,
        )

    # 7. Optional read-only nvflash64 --version verification
    if nvflash_exe is not None:
        exe_path = Path(nvflash_exe)
        if runner is not None or exe_path.is_file():
            run_fn = runner if runner is not None else _default_version_runner
            path_obj = Path(rom_path) if rom_path is not None else None
            try:
                proc = _run_nvflash_version(exe_path, raw, path_obj, run_fn)
            except (OSError, subprocess.SubprocessError) as exc:
                summary = str(exc).strip()
                reasons.append(tr("sig.reason.nvflash_other_fail", code=-1))
                status = "likely_official_unverified" if has_cert_markers else "modified_unsigned"
                return SignatureAnalysis(
                    status=status,
                    can_spi_flash=has_cert_markers,
                    recommended_mode="spi_or_flashless" if has_cert_markers else "flashless_only",
                    has_nvfw_header=has_nvfw_header,
                    has_cert_markers=has_cert_markers,
                    sidecar_marked_modified=False,
                    nvflash_checked=True,
                    nvflash_verified=False,
                    nvflash_summary=summary,
                    reasons=reasons,
                    rom_vendor_id=rom_ven,
                    rom_device_id=rom_dev,
                    rom_subsystem_id=rom_sub,
                )

            combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
            parsed_sub = _parse_subsystem_id(combined)
            if parsed_sub is not None:
                rom_sub = parsed_sub
            combined_low = combined.lower()
            sig_failed = any(kw in combined_low for kw in _NVFLASH_FAIL_KEYWORDS)

            if sig_failed:
                reasons.append(tr("sig.reason.nvflash_sig_fail"))
                return SignatureAnalysis(
                    status="modified_unsigned",
                    can_spi_flash=False,
                    recommended_mode="flashless_only",
                    has_nvfw_header=has_nvfw_header,
                    has_cert_markers=has_cert_markers,
                    sidecar_marked_modified=False,
                    nvflash_checked=True,
                    nvflash_verified=False,
                    nvflash_summary=combined,
                    reasons=reasons,
                    rom_vendor_id=rom_ven,
                    rom_device_id=rom_dev,
                    rom_subsystem_id=rom_sub,
                )

            if proc.returncode == 0:
                reasons.append(tr("sig.reason.nvflash_verified"))
                return SignatureAnalysis(
                    status="verified_official",
                    can_spi_flash=True,
                    recommended_mode="spi_or_flashless",
                    has_nvfw_header=has_nvfw_header,
                    has_cert_markers=has_cert_markers,
                    sidecar_marked_modified=False,
                    nvflash_checked=True,
                    nvflash_verified=True,
                    nvflash_summary=combined,
                    reasons=reasons,
                    rom_vendor_id=rom_ven,
                    rom_device_id=rom_dev,
                    rom_subsystem_id=rom_sub,
                )

            reasons.append(tr("sig.reason.nvflash_other_fail", code=proc.returncode))
            status = "likely_official_unverified" if has_cert_markers else "modified_unsigned"
            return SignatureAnalysis(
                status=status,
                can_spi_flash=has_cert_markers,
                recommended_mode="spi_or_flashless" if has_cert_markers else "flashless_only",
                has_nvfw_header=has_nvfw_header,
                has_cert_markers=has_cert_markers,
                sidecar_marked_modified=False,
                nvflash_checked=True,
                nvflash_verified=False,
                nvflash_summary=combined,
                reasons=reasons,
                rom_vendor_id=rom_ven,
                rom_device_id=rom_dev,
                rom_subsystem_id=rom_sub,
            )

    # 8. No nvflash64 verification performed
    if has_cert_markers:
        reasons.append(tr("sig.reason.no_nvflash_yet"))
        return SignatureAnalysis(
            status="likely_official_unverified",
            can_spi_flash=True,
            recommended_mode="spi_or_flashless",
            has_nvfw_header=has_nvfw_header,
            has_cert_markers=True,
            sidecar_marked_modified=False,
            nvflash_checked=False,
            nvflash_verified=False,
            nvflash_summary="",
            reasons=reasons,
            rom_vendor_id=rom_ven,
            rom_device_id=rom_dev,
            rom_subsystem_id=rom_sub,
        )

    reasons.append(tr("sig.reason.cert_markers_missing"))
    return SignatureAnalysis(
        status="modified_unsigned",
        can_spi_flash=False,
        recommended_mode="flashless_only",
        has_nvfw_header=has_nvfw_header,
        has_cert_markers=False,
        sidecar_marked_modified=False,
        nvflash_checked=False,
        nvflash_verified=False,
        nvflash_summary="",
        reasons=reasons,
        rom_vendor_id=rom_ven,
        rom_device_id=rom_dev,
        rom_subsystem_id=rom_sub,
    )
