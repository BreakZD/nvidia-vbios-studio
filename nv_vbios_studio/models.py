"""Strongly typed data models shared across NVIDIA VBIOS Studio modules."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(slots=True)
class GpuAdapterInfo:
    """Read-only summary of an active NVIDIA GPU adapter and its Windows binding."""

    index: int
    name: str
    vendor_id: int
    device_id: int
    subsystem_id: int | None
    bus_id: int | None
    pci_bus_id: str | None
    driver_version: str
    driver_supported: bool
    vbios_version: str
    pnp_instance_id: str
    pnp_status: str
    pnp_problem_code: int | None
    driver_key_subpath: str
    driver_key_index: str
    stale_driver_keys: list[str] = field(default_factory=list)
    power_draw_w: float | None = None
    power_default_limit_w: float | None = None
    power_min_limit_w: float | None = None
    power_max_limit_w: float | None = None
    power_enforced_limit_w: float | None = None
    temperature_c: float | None = None
    memory_total_mb: float | None = None
    fast_startup_enabled: bool | None = None
    is_admin: bool = False
    family: str | None = None

    @property
    def pci_id_str(self) -> str:
        return f"{self.vendor_id:04x}:{self.device_id:04x}"

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["pci_id_str"] = self.pci_id_str
        return data


@dataclass(slots=True)
class RomImageInfo:
    """Metadata describing a single PCIR / NPDS image inside a VBIOS dump."""

    index: int
    start: int
    end: int
    length: int
    signature: str
    pcir_signature: str
    vendor_id: int
    device_id: int
    code_type: int
    indicator: int
    is_last: bool
    blocks: int
    npde_version: int | None
    checksum: int
    checksum_valid: bool

    @property
    def pci_id_str(self) -> str:
        return f"{self.vendor_id:04x}:{self.device_id:04x}"

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["pci_id_str"] = self.pci_id_str
        return data


@dataclass(slots=True)
class EditableField:
    """Describes a parsed field inside a VBIOS object directory."""

    key: str
    label: str
    category: str
    units: str
    current: float | int | None
    editable: bool
    capability_status: str
    object_id: int | None = None
    offset: int | None = None
    stored_units: str | None = None
    storage_encoding: str | None = None
    min_value: float | int | None = None
    max_value: float | int | None = None
    description: str = ""
    experimental: bool = False
    warning: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class EditChange:
    """One planned or applied byte-level field modification."""

    field: str
    offset: int
    before_raw: int
    after_raw: int
    before_value: float | int
    after_value: float | int
    units: str
    stored_units: str
    object_id: int | None = None
    requested: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class RomEditPlan:
    """Complete plan and verification metadata for editing a VBIOS image."""

    source_path: str
    source_sha256: str
    output_sha256: str
    size: int
    pci_device: str
    format: str
    requested: dict[str, Any]
    edits: list[EditChange]
    integrity_repairs: list[dict[str, Any]]
    changed_object_ids: list[int]
    changed_bytes: int
    byte_ranges: list[dict[str, Any]]
    integrity: dict[str, Any]
    warnings: list[str] = field(default_factory=list)
    output_path: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "operation": "plan",
            "source": self.source_path,
            "source_sha256": self.source_sha256,
            "original_source_sha256": self.source_sha256,
            "output_sha256": self.output_sha256,
            "size": self.size,
            "pci_device": self.pci_device,
            "format": self.format,
            "requested": self.requested,
            "edits": [
                {
                    "field": e.field,
                    "offset": e.offset,
                    "before": e.before_raw,
                    "after": e.after_raw,
                    "stored_units": e.stored_units,
                }
                for e in self.edits
            ],
            "affected_fields": [
                {
                    "field": e.field,
                    "before": float(e.before_value),
                    "after": float(e.after_value),
                    "units": e.units,
                    "requested": e.requested,
                }
                for e in self.edits
            ],
            "integrity_repairs": self.integrity_repairs,
            "changed_object_ids": self.changed_object_ids,
            "changed_bytes": self.changed_bytes,
            "byte_ranges": self.byte_ranges,
            "integrity": self.integrity,
            "warnings": self.warnings,
            "preservation": {
                "factory_defaults": not any(e.field == "power_default_w" for e in self.edits),
                "changed_rated_defaults": [
                    e.field for e in self.edits if e.field == "power_default_w"
                ],
                "identity_and_unknown_bytes": True,
                "temperature_coefficients": 27 not in self.changed_object_ids,
                "archive_tail": True,
            },
            "runtime_validation": {
                "new_edit_hardware_tested": False,
                "source_hardware_tested": None,
            },
            "cryptographic_signatures": "not verified or regenerated",
            "output": self.output_path,
        }


@dataclass(slots=True)
class PreFlightCheck:
    """Single pre-flight validation gate result."""

    key: str
    title: str
    status: str  # "pass" | "warn" | "fail"
    detail: str
    remediation: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class ApplyResult:
    """Outcome of a flashless registry load or unload operation."""

    ok: bool
    action: str  # "load" | "unload"
    driver_key_subpath: str
    chain_sha256: str | None = None
    chain_size: int | None = None
    previous_enable_gpu_firmware: str | None = None
    readback_verified: bool = False
    removed_rom_override_keys: list[str] = field(default_factory=list)
    emergency_reg_path: str | None = None
    emergency_bat_path: str | None = None
    pending_state_path: str | None = None
    runonce_registered: bool = False
    message: str = ""
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class PendingVerification:
    """Persisted expectation created immediately before reboot for post-reboot verification."""

    action: str  # "load" | "unload"
    applied_at: float
    applied_at_iso: str
    driver_key_subpath: str
    vendor_id: int
    device_id: int
    bus_id: int | None
    gpu_name: str
    driver_version: str
    expected_chain_sha256: str | None
    expected_chain_size: int | None
    expected_chain_path: str | None = None
    source_rom_path: str | None = None
    source_rom_sha256: str | None = None
    edited_rom_path: str | None = None
    expected_power_default_w: float | None = None
    expected_power_max_w: float | None = None
    expected_power_min_w: float | None = None
    expected_notebook_base_tgp_w: float | None = None
    expected_max_temp_c: float | None = None
    baseline_power_default_w: float | None = None
    baseline_power_max_w: float | None = None
    baseline_power_enforced_w: float | None = None
    fast_startup_enabled: bool | None = None
    boot_time_at_apply: float | None = None
    previous_enable_gpu_firmware: str | None = None
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PendingVerification:
        valid_keys = {f for f in cls.__dataclass_fields__}
        filtered = {k: v for k, v in data.items() if k in valid_keys}
        return cls(**filtered)


@dataclass(slots=True)
class DiagnosticCheck:
    """Single item in the 6-point post-reboot diagnostic report."""

    id: str
    title: str
    status: str  # "pass" | "warn" | "fail" | "skip"
    summary: str
    evidence: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class VerificationReport:
    """Full 6-point post-reboot verification & root-cause report."""

    overall_status: str  # "VERIFIED" | "VERIFIED_EC_LIMITED" | "REBOOT_REQUIRED" | "FAILED" | "UNLOADED"
    checked_at: float
    checked_at_iso: str
    headline: str
    checks: list[DiagnosticCheck]
    root_causes: list[str]
    evidence_lines: list[str]
    recommended_action: str
    running_vbios_sha256: str | None = None
    running_vbios_length: int | None = None
    ec_limited: bool = False
    raw_summary: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "overall_status": self.overall_status,
            "checked_at": self.checked_at,
            "checked_at_iso": self.checked_at_iso,
            "headline": self.headline,
            "checks": [c.to_dict() for c in self.checks],
            "root_causes": self.root_causes,
            "evidence_lines": self.evidence_lines,
            "recommended_action": self.recommended_action,
            "running_vbios_sha256": self.running_vbios_sha256,
            "running_vbios_length": self.running_vbios_length,
            "ec_limited": self.ec_limited,
            "raw_summary": self.raw_summary,
        }


@dataclass(slots=True)
class TelemetrySample:
    """Single live GPU monitoring sample from nvidia-smi."""

    timestamp: float
    power_draw_w: float | None = None
    power_default_limit_w: float | None = None
    power_max_limit_w: float | None = None
    power_enforced_limit_w: float | None = None
    temperature_c: float | None = None
    gpu_clock_mhz: float | None = None
    mem_clock_mhz: float | None = None
    gpu_util_pct: float | None = None
    mem_util_pct: float | None = None
    throttle_reasons: str = ""
    pstate: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
