"""Universal read-only VBIOS ROM extractor supporting nvflash64 --save and built-in NvAPI."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .i18n import tr
from .models import GpuAdapterInfo
from .nvapi_bridge import NvApiError, read_running_vbios
from .paths import get_app_dir, needs_ascii_staging, nvflash_subprocess_kwargs, stage_output_for_nvflash
from .rom_chain import PayloadError, get_family_capabilities, inspect_rom_universal

_DEFAULT_WORKSPACE_ROOT = get_app_dir()
_PROTECTED_FILENAMES = frozenset(
    {
        "orig_backup.rom",
        "orig_backup-edited.rom",
        "orig_backup-edited.rom.json",
    }
)

NvFlashRunner = Callable[[list[str]], subprocess.CompletedProcess[str]]
NvApiReader = Callable[..., tuple[bytes, dict[str, Any]]]


@dataclass(frozen=True, slots=True)
class ExtractionResult:
    """Outcome and parsed universal metadata of a read-only VBIOS ROM extraction."""

    ok: bool
    method: str
    output_path: Path | None
    sha256_path: Path | None
    meta_path: Path | None
    size: int
    sha256: str
    pci_id: str
    family: str
    generation_label: str
    vbios_version: str | None
    chain_complete: bool
    truncation_warning: str | None
    message: str

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["output_path"] = str(self.output_path) if self.output_path is not None else None
        data["sha256_path"] = str(self.sha256_path) if self.sha256_path is not None else None
        data["meta_path"] = str(self.meta_path) if self.meta_path is not None else None
        return data


def _resolve_family_info(gpu: GpuAdapterInfo, insp: dict[str, Any]) -> tuple[str, str, str | None]:
    family = str(insp.get("family") or gpu.family or "")
    gen_key = insp.get("generation_key")
    gen_label = str(insp.get("generation_label") or "")

    if not family or not gen_label:
        try:
            caps = get_family_capabilities(gpu.vendor_id, gpu.device_id)
            family = family or caps.family
            gen_key = gen_key or caps.generation_key
            gen_label = gen_label or caps.generation_label
        except PayloadError:
            family = family or "UNKNOWN"
            gen_label = gen_label or family

    return family, gen_label, (str(gen_key) if gen_key else None)


def _is_protected_workspace_target(path: Path) -> bool:
    if path.name.lower() not in _PROTECTED_FILENAMES:
        return False
    try:
        return path.resolve().parent == _DEFAULT_WORKSPACE_ROOT.resolve()
    except OSError:
        return False


def _default_output_path(gpu: GpuAdapterInfo, backups_dir: Path, method: str) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    name = f"gpu{gpu.index}_{gpu.vendor_id:04x}_{gpu.device_id:04x}_{method}_{stamp}.rom"
    return backups_dir / name


def _sidecar_paths(rom_path: Path) -> tuple[Path, Path]:
    return (
        rom_path.with_name(rom_path.name + ".sha256"),
        rom_path.with_name(rom_path.name + ".meta.json"),
    )


def _write_sidecars(
    *,
    rom_path: Path,
    sha256: str,
    size: int,
    method: str,
    method_label_key: str,
    gpu: GpuAdapterInfo,
    insp: dict[str, Any],
    family: str,
    gen_key: str | None,
    gen_label: str,
    pci_id: str,
    vbios_version: str | None,
    chain_complete: bool,
    truncation_warning: str | None,
    possibly_truncated: bool,
    nvapi_meta: dict[str, Any] | None = None,
) -> tuple[Path, Path]:
    sha_path, meta_path = _sidecar_paths(rom_path)
    sha_path.write_text(f"{sha256}  {rom_path.name}\n", encoding="utf-8")

    bit_info = insp.get("bit_info")
    build_date = bit_info.get("build_date") if isinstance(bit_info, dict) else None

    meta: dict[str, Any] = {
        "schema_version": 1,
        "method": method,
        "method_label_key": method_label_key,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "filename": rom_path.name,
        "size": size,
        "sha256": sha256,
        "gpu_index": gpu.index,
        "gpu_name": gpu.name,
        "pci_id": pci_id,
        "vendor_id": insp.get("vendor_id") if insp.get("vendor_id") is not None else gpu.vendor_id,
        "device_id": insp.get("device_id") if insp.get("device_id") is not None else gpu.device_id,
        "subsystem_id": gpu.subsystem_id,
        "driver_version": gpu.driver_version,
        "family": family,
        "generation_key": gen_key,
        "generation_label": gen_label,
        "vbios_version": vbios_version,
        "build_date": build_date,
        "chain_complete": chain_complete,
        "chain_end_offset": insp.get("chain_end_offset"),
        "truncation_reason": insp.get("truncation_reason"),
        "truncation_warning": truncation_warning,
        "possibly_truncated": possibly_truncated,
        "gb20x_v3_detected": bool(insp.get("gb20x_v3_detected", False)),
        "image_count": len(insp.get("images") or ()),
    }
    if nvapi_meta is not None:
        meta["nvapi_info"] = nvapi_meta

    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return sha_path, meta_path


def find_nvflash_executable(
    configured_path: Path | str | None = None,
    workspace_root: Path | str | None = None,
) -> Path | None:
    """Locate a local nvflash64 / nvflash executable for read-only ``--save`` dumps."""
    if configured_path is not None and str(configured_path).strip():
        cand = Path(configured_path).expanduser()
        if cand.is_file():
            return cand

    root = Path(workspace_root) if workspace_root is not None else _DEFAULT_WORKSPACE_ROOT
    for rel in (
        Path("nvflash64.exe"),
        Path("nvflash.exe"),
        Path("tools") / "nvflash64.exe",
        Path("tools") / "nvflash.exe",
    ):
        cand = root / rel
        if cand.is_file():
            return cand

    for exe_name in ("nvflash64", "nvflash"):
        found = shutil.which(exe_name)
        if found:
            cand = Path(found)
            if cand.is_file():
                return cand

    return None


def build_nvflash_save_command(
    nvflash_exe: Path,
    gpu_index: int,
    output_path: Path,
) -> list[str]:
    """Build a strictly read-only nvflash ``--save`` command with zero write/flash flags."""
    idx = int(gpu_index)
    if idx < 0:
        raise ValueError(f"GPU index must be non-negative: {idx}")
    return [str(nvflash_exe), f"--index={idx}", "--save", str(output_path)]


def _default_nvflash_runner(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120.0,
        check=False,
        **nvflash_subprocess_kwargs(),
    )


def _failure_result(gpu: GpuAdapterInfo, method: str, message: str) -> ExtractionResult:
    family, gen_label, _ = _resolve_family_info(gpu, {})
    return ExtractionResult(
        ok=False,
        method=method,
        output_path=None,
        sha256_path=None,
        meta_path=None,
        size=0,
        sha256="",
        pci_id=gpu.pci_id_str,
        family=family,
        generation_label=gen_label,
        vbios_version=gpu.vbios_version or None,
        chain_complete=False,
        truncation_warning=None,
        message=message,
    )


def extract_via_nvflash(
    gpu: GpuAdapterInfo,
    backups_dir: Path | str,
    nvflash_exe: Path | str,
    runner: NvFlashRunner | None = None,
    *,
    output_path: Path | str | None = None,
) -> ExtractionResult:
    """Extract a full SPI flash ROM image using strictly read-only ``nvflash --save``."""
    exe = Path(nvflash_exe)
    if not exe.is_file():
        return _failure_result(gpu, "nvflash", tr("extract.nvflash_missing"))

    target_dir = Path(backups_dir)
    out_path = Path(output_path) if output_path is not None else _default_output_path(gpu, target_dir, "nvflash")
    if _is_protected_workspace_target(out_path):
        return _failure_result(gpu, "nvflash", f"Refusing to overwrite protected file: {out_path}")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    run_fn = runner if runner is not None else _default_nvflash_runner

    try:
        if runner is None and needs_ascii_staging(out_path):
            with stage_output_for_nvflash(out_path) as (effective_out, commit_fn):
                cmd = build_nvflash_save_command(exe, gpu.index, effective_out)
                proc = run_fn(cmd)
                if proc.returncode == 0:
                    commit_fn()
        else:
            cmd = build_nvflash_save_command(exe, gpu.index, out_path)
            proc = run_fn(cmd)
    except (OSError, subprocess.SubprocessError) as exc:
        return _failure_result(gpu, "nvflash", tr("extract.nvflash_failed", code=-1, detail=str(exc)))

    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip() or "unknown error"
        return _failure_result(
            gpu,
            "nvflash",
            tr("extract.nvflash_failed", code=proc.returncode, detail=detail),
        )

    if not out_path.is_file() or out_path.stat().st_size <= 0:
        return _failure_result(gpu, "nvflash", tr("extract.nvflash_empty", path=str(out_path)))

    data = out_path.read_bytes()
    sha256 = hashlib.sha256(data).hexdigest()
    insp = inspect_rom_universal(data)
    family, gen_label, gen_key = _resolve_family_info(gpu, insp)
    pci_id = str(insp.get("pci_id") or gpu.pci_id_str)
    vbios_version = insp.get("vbios_version") or (gpu.vbios_version or None)
    chain_complete = bool(insp.get("chain_complete", False))
    truncation_warning = None if chain_complete else tr("extract.truncation_no_end", size=len(data))

    sha_path, meta_path = _write_sidecars(
        rom_path=out_path,
        sha256=sha256,
        size=len(data),
        method="nvflash",
        method_label_key="extract.method_nvflash",
        gpu=gpu,
        insp=insp,
        family=family,
        gen_key=gen_key,
        gen_label=gen_label,
        pci_id=pci_id,
        vbios_version=vbios_version,
        chain_complete=chain_complete,
        truncation_warning=truncation_warning,
        possibly_truncated=False,
    )

    return ExtractionResult(
        ok=True,
        method="nvflash",
        output_path=out_path,
        sha256_path=sha_path,
        meta_path=meta_path,
        size=len(data),
        sha256=sha256,
        pci_id=pci_id,
        family=family,
        generation_label=gen_label,
        vbios_version=vbios_version,
        chain_complete=chain_complete,
        truncation_warning=truncation_warning,
        message=tr("extract.nvflash_ok", size=len(data)),
    )


def extract_via_nvapi(
    gpu: GpuAdapterInfo,
    backups_dir: Path | str,
    reader_fn: NvApiReader | None = None,
    *,
    output_path: Path | str | None = None,
) -> ExtractionResult:
    """Extract the currently active VBIOS image from GPU memory via read-only NvAPI."""
    reader = reader_fn if reader_fn is not None else read_running_vbios
    try:
        data, nv_info = reader(bus_id=gpu.bus_id)
    except (NvApiError, OSError) as exc:
        return _failure_result(gpu, "nvapi", str(exc))

    if not data:
        return _failure_result(gpu, "nvapi", "NvAPI returned an empty VBIOS buffer.")

    target_dir = Path(backups_dir)
    out_path = Path(output_path) if output_path is not None else _default_output_path(gpu, target_dir, "nvapi")
    if _is_protected_workspace_target(out_path):
        return _failure_result(gpu, "nvapi", f"Refusing to overwrite protected file: {out_path}")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(data)

    sha256 = hashlib.sha256(data).hexdigest()
    insp = inspect_rom_universal(data)
    family, gen_label, gen_key = _resolve_family_info(gpu, insp)
    pci_id = str(insp.get("pci_id") or nv_info.get("pci_id") or gpu.pci_id_str)
    vbios_version = insp.get("vbios_version") or (gpu.vbios_version or None)
    chain_complete = bool(insp.get("chain_complete", False))
    possibly_truncated = bool(nv_info.get("possibly_truncated", False))
    buf_limit = int(nv_info.get("buffer_size_used") or nv_info.get("max_buffer_size") or len(data))

    warnings: list[str] = []
    if not chain_complete:
        warnings.append(tr("extract.truncation_no_end", size=len(data)))
    if possibly_truncated:
        warnings.append(tr("extract.truncation_limit", size=len(data), limit=buf_limit))
    truncation_warning = " ".join(warnings) if warnings else None

    is_complete = chain_complete and not possibly_truncated
    method_label_key = "extract.method_nvapi" if is_complete else "extract.method_nvapi_partial"
    message = (
        tr("extract.nvapi_ok_complete", size=len(data))
        if is_complete
        else tr("extract.nvapi_ok_partial", size=len(data))
    )

    nvapi_meta = {
        "buffer_size_used": nv_info.get("buffer_size_used"),
        "struct_version_used": nv_info.get("struct_version_used"),
        "possibly_truncated": possibly_truncated,
    }

    sha_path, meta_path = _write_sidecars(
        rom_path=out_path,
        sha256=sha256,
        size=len(data),
        method="nvapi",
        method_label_key=method_label_key,
        gpu=gpu,
        insp=insp,
        family=family,
        gen_key=gen_key,
        gen_label=gen_label,
        pci_id=pci_id,
        vbios_version=vbios_version,
        chain_complete=chain_complete,
        truncation_warning=truncation_warning,
        possibly_truncated=possibly_truncated,
        nvapi_meta=nvapi_meta,
    )

    return ExtractionResult(
        ok=True,
        method="nvapi",
        output_path=out_path,
        sha256_path=sha_path,
        meta_path=meta_path,
        size=len(data),
        sha256=sha256,
        pci_id=pci_id,
        family=family,
        generation_label=gen_label,
        vbios_version=vbios_version,
        chain_complete=chain_complete,
        truncation_warning=truncation_warning,
        message=message,
    )


def extract_rom(
    gpu: GpuAdapterInfo,
    backups_dir: Path | str,
    method: str = "auto",
    nvflash_exe: Path | str | None = None,
    configured_nvflash_path: Path | str | None = None,
    workspace_root: Path | str | None = None,
    reader_fn: NvApiReader | None = None,
    runner: NvFlashRunner | None = None,
    *,
    output_path: Path | str | None = None,
) -> ExtractionResult:
    """Extract a VBIOS ROM read-only using ``auto``, ``nvflash``, or ``nvapi`` strategy."""
    mode = method.strip().lower()
    if mode not in ("auto", "nvflash", "nvapi"):
        raise ValueError(f"Unsupported extraction method: {method!r}")

    if mode == "nvapi":
        return extract_via_nvapi(gpu, backups_dir, reader_fn=reader_fn, output_path=output_path)

    exe = (
        Path(nvflash_exe)
        if nvflash_exe is not None
        else find_nvflash_executable(
            configured_path=configured_nvflash_path,
            workspace_root=workspace_root,
        )
    )
    if mode == "nvflash":
        if exe is None:
            return _failure_result(gpu, "nvflash", tr("extract.nvflash_missing"))
        return extract_via_nvflash(gpu, backups_dir, exe, runner=runner, output_path=output_path)

    # mode == "auto"
    if exe is not None:
        return extract_via_nvflash(gpu, backups_dir, exe, runner=runner, output_path=output_path)
    return extract_via_nvapi(gpu, backups_dir, reader_fn=reader_fn, output_path=output_path)


def read_rom_metadata(rom_path: Path | str) -> dict[str, Any] | None:
    """Read sibling ``<rom>.meta.json`` sidecar metadata if present and valid."""
    p = Path(rom_path)
    meta_path = p.with_name(p.name + ".meta.json")
    if not meta_path.is_file():
        return None
    try:
        parsed = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return parsed if isinstance(parsed, dict) else None
