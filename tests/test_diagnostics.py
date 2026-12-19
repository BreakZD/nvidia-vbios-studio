"""Mocked unit tests for nv_vbios_studio.diagnostics (zero real registry/RunOnce/reboot)."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest

from nv_vbios_studio.diagnostics import (
    RUNONCE_VALUE_NAME,
    InMemoryRunOnceBackend,
    PostRebootDiagnostics,
    StaticEventLogProvider,
    clear_pending_verification,
    load_pending_verification,
    save_pending_verification,
)
from nv_vbios_studio.models import GpuAdapterInfo, PendingVerification
from nv_vbios_studio.nvapi_bridge import NvApiError
from nv_vbios_studio.registry_loader import (
    REG_BINARY,
    VBIOS_VALUE_NAME,
    InMemoryRegistryBackend,
)

SUBKEY = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}\0002"
CHAIN_BYTES = b"\x55\xaa\x01\x02" + b"\x5a" * 4092
OTHER_BYTES = b"\x55\xaa\x99\x88" + b"\xa5" * 4092
CHAIN_SHA256 = hashlib.sha256(CHAIN_BYTES).hexdigest()
APPLIED_AT = 1_700_000_000.0
BOOT_AFTER = APPLIED_AT + 120.0
BOOT_BEFORE = APPLIED_AT - 300.0


def _make_pending(
    *,
    action: str = "load",
    expected_chain_bytes: bytes | None = CHAIN_BYTES,
    expected_max: float | None = 115.0,
    expected_def: float | None = 80.0,
) -> PendingVerification:
    return PendingVerification(
        action=action,
        applied_at=APPLIED_AT,
        applied_at_iso="2023-11-14T22:13:20+00:00",
        driver_key_subpath=SUBKEY,
        vendor_id=0x10DE,
        device_id=0x2D18,
        bus_id=1,
        gpu_name="NVIDIA GeForce RTX 5070 Laptop GPU",
        driver_version="621.47",
        expected_chain_sha256=hashlib.sha256(expected_chain_bytes).hexdigest()
        if expected_chain_bytes
        else None,
        expected_chain_size=len(expected_chain_bytes) if expected_chain_bytes else None,
        expected_power_default_w=expected_def,
        expected_power_max_w=expected_max,
        fast_startup_enabled=False,
        boot_time_at_apply=BOOT_BEFORE,
        previous_enable_gpu_firmware="absent",
    )


def _make_gpu(
    *,
    driver_version: str = "621.47",
    pnp_status: str = "OK",
    pnp_problem_code: int | None = 0,
    power_default_w: float | None = 80.0,
    power_max_w: float | None = 115.0,
    power_enforced_w: float | None = 115.0,
) -> GpuAdapterInfo:
    return GpuAdapterInfo(
        index=0,
        name="NVIDIA GeForce RTX 5070 Laptop GPU",
        vendor_id=0x10DE,
        device_id=0x2D18,
        subsystem_id=0x12341025,
        bus_id=1,
        pci_bus_id="0000:01:00.0",
        driver_version=driver_version,
        driver_supported=driver_version >= "616.56",
        vbios_version="98.06.01.00.01",
        pnp_instance_id=r"PCI\VEN_10DE&DEV_2D18&SUBSYS_12341025&REV_A1\4&1234&0&0008",
        pnp_status=pnp_status,
        pnp_problem_code=pnp_problem_code,
        driver_key_subpath=SUBKEY,
        driver_key_index="0002",
        stale_driver_keys=[],
        power_draw_w=15.0,
        power_default_limit_w=power_default_w,
        power_min_limit_w=5.0,
        power_max_limit_w=power_max_w,
        power_enforced_limit_w=power_enforced_w,
        temperature_c=42.0,
        memory_total_mb=8151.0,
        fast_startup_enabled=False,
        is_admin=True,
        family="GB20x",
    )


def _vbios_reader(data: bytes) -> Any:
    def _read(bus_id: int | None = None) -> tuple[bytes, dict[str, Any]]:
        return data, {"pci_id": "10de:2d18", "bus_id": bus_id or 1}

    return _read


class TestPendingVerificationPersistence:
    def test_save_load_clear_roundtrip(self, tmp_path: Path) -> None:
        state_path = tmp_path / "state" / "pending_verification.json"
        assert load_pending_verification(state_path) is None
        assert clear_pending_verification(state_path) is False

        pending = _make_pending()
        saved = save_pending_verification(pending, state_path)
        assert saved == state_path
        assert state_path.is_file()
        assert not state_path.with_suffix(".json.tmp").exists()

        loaded = load_pending_verification(state_path)
        assert loaded is not None
        assert loaded.action == "load"
        assert loaded.expected_chain_sha256 == CHAIN_SHA256
        assert loaded.expected_power_max_w == 115.0
        assert loaded.driver_key_subpath == SUBKEY

        assert clear_pending_verification(state_path) is True
        assert load_pending_verification(state_path) is None


class TestInMemoryRunOnceBackend:
    def test_register_get_clear(self) -> None:
        ro = InMemoryRunOnceBackend()
        assert ro.get() is None
        assert ro.clear() is False

        cmd = '"python.exe" -m nv_vbios_studio --verify-pending'
        ro.register(cmd)
        assert ro.get() == cmd
        assert ro.get(RUNONCE_VALUE_NAME) == cmd

        ro.register("other_cmd", value_name="CustomKey")
        assert ro.get("CustomKey") == "other_cmd"

        assert ro.clear() is True
        assert ro.get() is None
        assert ro.get("CustomKey") == "other_cmd"


class TestPostRebootDiagnosticsAllModes:
    def test_1_verified_clean_pass(self) -> None:
        reg = InMemoryRegistryBackend({SUBKEY: {VBIOS_VALUE_NAME: (CHAIN_BYTES, REG_BINARY)}})
        diag = PostRebootDiagnostics(
            registry_backend=reg,
            event_log_provider=StaticEventLogProvider([]),
            gpu_probe_fn=lambda: [_make_gpu()],
            vbios_reader_fn=_vbios_reader(CHAIN_BYTES),
            boot_time_fn=lambda: BOOT_AFTER,
            fast_startup_fn=lambda: False,
        )
        report = diag.verify(_make_pending(), expected_chain_bytes=CHAIN_BYTES)
        assert report.overall_status == "VERIFIED"
        assert report.ec_limited is False
        assert len(report.checks) == 6
        assert all(c.status == "pass" for c in report.checks)
        assert report.root_causes == []
        assert report.running_vbios_sha256 == CHAIN_SHA256

    def test_2_verified_ec_limited(self) -> None:
        reg = InMemoryRegistryBackend({SUBKEY: {VBIOS_VALUE_NAME: (CHAIN_BYTES, REG_BINARY)}})
        diag = PostRebootDiagnostics(
            registry_backend=reg,
            event_log_provider=StaticEventLogProvider([]),
            gpu_probe_fn=lambda: [
                _make_gpu(power_default_w=80.0, power_max_w=115.0, power_enforced_w=90.0)
            ],
            vbios_reader_fn=_vbios_reader(CHAIN_BYTES),
            boot_time_fn=lambda: BOOT_AFTER,
            fast_startup_fn=lambda: False,
        )
        report = diag.verify(_make_pending(), expected_chain_bytes=CHAIN_BYTES)
        assert report.overall_status == "VERIFIED_EC_LIMITED"
        assert report.ec_limited is True
        pwr_check = next(c for c in report.checks if c.id == "nvidia_smi_power_limits")
        assert pwr_check.status == "warn"
        assert "EC" in pwr_check.summary or "Dynamic Boost" in pwr_check.summary
        assert "90" in pwr_check.summary
        assert any("Dynamic Boost" in rc or "EC" in rc for rc in report.root_causes)

    @pytest.mark.parametrize("fast_startup", [True, False])
    def test_3_reboot_required(self, fast_startup: bool) -> None:
        reg = InMemoryRegistryBackend({SUBKEY: {VBIOS_VALUE_NAME: (CHAIN_BYTES, REG_BINARY)}})
        diag = PostRebootDiagnostics(
            registry_backend=reg,
            event_log_provider=StaticEventLogProvider([]),
            gpu_probe_fn=lambda: [_make_gpu()],
            vbios_reader_fn=_vbios_reader(CHAIN_BYTES),
            boot_time_fn=lambda: BOOT_BEFORE,
            fast_startup_fn=lambda: fast_startup,
        )
        report = diag.verify(_make_pending(), expected_chain_bytes=CHAIN_BYTES)
        assert report.overall_status == "REBOOT_REQUIRED"
        chk1 = next(c for c in report.checks if c.id == "reboot_fast_startup")
        assert chk1.status == "warn"
        if fast_startup:
            assert "Fast Startup" in chk1.summary
            assert "Restart" in chk1.summary
        else:
            assert "has not been restarted" in chk1.summary

    def test_4a_failed_registry_vbios_missing(self) -> None:
        reg = InMemoryRegistryBackend({SUBKEY: {}})
        diag = PostRebootDiagnostics(
            registry_backend=reg,
            event_log_provider=StaticEventLogProvider([]),
            gpu_probe_fn=lambda: [_make_gpu()],
            vbios_reader_fn=_vbios_reader(CHAIN_BYTES),
            boot_time_fn=lambda: BOOT_AFTER,
            fast_startup_fn=lambda: False,
        )
        report = diag.verify(_make_pending(), expected_chain_bytes=CHAIN_BYTES)
        assert report.overall_status == "FAILED"
        chk2 = next(c for c in report.checks if c.id == "registry_integrity")
        assert chk2.status == "fail"
        assert any("vbios" in rc for rc in report.root_causes)

    def test_4b_failed_registry_sha256_mismatch(self) -> None:
        reg = InMemoryRegistryBackend({SUBKEY: {VBIOS_VALUE_NAME: (OTHER_BYTES, REG_BINARY)}})
        diag = PostRebootDiagnostics(
            registry_backend=reg,
            event_log_provider=StaticEventLogProvider([]),
            gpu_probe_fn=lambda: [_make_gpu()],
            vbios_reader_fn=_vbios_reader(CHAIN_BYTES),
            boot_time_fn=lambda: BOOT_AFTER,
            fast_startup_fn=lambda: False,
        )
        report = diag.verify(_make_pending(), expected_chain_bytes=CHAIN_BYTES)
        assert report.overall_status == "FAILED"
        chk2 = next(c for c in report.checks if c.id == "registry_integrity")
        assert chk2.status == "fail"
        assert "SHA-256" in chk2.summary

    def test_5a_failed_unsupported_driver_version(self) -> None:
        reg = InMemoryRegistryBackend({SUBKEY: {VBIOS_VALUE_NAME: (CHAIN_BYTES, REG_BINARY)}})
        diag = PostRebootDiagnostics(
            registry_backend=reg,
            event_log_provider=StaticEventLogProvider([]),
            gpu_probe_fn=lambda: [_make_gpu(driver_version="581.15")],
            vbios_reader_fn=_vbios_reader(CHAIN_BYTES),
            boot_time_fn=lambda: BOOT_AFTER,
            fast_startup_fn=lambda: False,
        )
        report = diag.verify(_make_pending(), expected_chain_bytes=CHAIN_BYTES)
        assert report.overall_status == "FAILED"
        chk3 = next(c for c in report.checks if c.id == "driver_pnp_health")
        assert chk3.status == "fail"
        assert "616.56" in chk3.summary

    def test_5b_failed_pnp_code_43(self) -> None:
        reg = InMemoryRegistryBackend({SUBKEY: {VBIOS_VALUE_NAME: (CHAIN_BYTES, REG_BINARY)}})
        diag = PostRebootDiagnostics(
            registry_backend=reg,
            event_log_provider=StaticEventLogProvider([]),
            gpu_probe_fn=lambda: [_make_gpu(pnp_status="Error", pnp_problem_code=43)],
            vbios_reader_fn=_vbios_reader(CHAIN_BYTES),
            boot_time_fn=lambda: BOOT_AFTER,
            fast_startup_fn=lambda: False,
        )
        report = diag.verify(_make_pending(), expected_chain_bytes=CHAIN_BYTES)
        assert report.overall_status == "FAILED"
        chk3 = next(c for c in report.checks if c.id == "driver_pnp_health")
        assert chk3.status == "fail"
        assert "43" in chk3.summary
        assert any("Code 43" in rc for rc in report.root_causes)

    def test_6_failed_nvapi_running_vbios_mismatch(self) -> None:
        reg = InMemoryRegistryBackend({SUBKEY: {VBIOS_VALUE_NAME: (CHAIN_BYTES, REG_BINARY)}})
        diag = PostRebootDiagnostics(
            registry_backend=reg,
            event_log_provider=StaticEventLogProvider([]),
            gpu_probe_fn=lambda: [_make_gpu()],
            vbios_reader_fn=_vbios_reader(OTHER_BYTES),
            boot_time_fn=lambda: BOOT_AFTER,
            fast_startup_fn=lambda: False,
        )
        report = diag.verify(_make_pending(), expected_chain_bytes=CHAIN_BYTES)
        assert report.overall_status == "FAILED"
        chk4 = next(c for c in report.checks if c.id == "live_vbios_readback")
        assert chk4.status == "fail"
        assert "0x2" in chk4.summary  # first diff at byte index 2
        assert any("ignored" in rc or "differs" in rc for rc in report.root_causes)

    def test_6b_nvapi_error_reports_warn_not_crash(self) -> None:
        def _fail_reader(bus_id: int | None = None) -> tuple[bytes, dict[str, Any]]:
            raise NvApiError("simulated failure", -3)

        reg = InMemoryRegistryBackend({SUBKEY: {VBIOS_VALUE_NAME: (CHAIN_BYTES, REG_BINARY)}})
        diag = PostRebootDiagnostics(
            registry_backend=reg,
            event_log_provider=StaticEventLogProvider([]),
            gpu_probe_fn=lambda: [_make_gpu()],
            vbios_reader_fn=_fail_reader,
            boot_time_fn=lambda: BOOT_AFTER,
            fast_startup_fn=lambda: False,
        )
        report = diag.verify(_make_pending(), expected_chain_bytes=CHAIN_BYTES)
        chk4 = next(c for c in report.checks if c.id == "live_vbios_readback")
        assert chk4.status == "warn"

    def test_7_event_log_errors_produce_warnings_and_root_cause(self) -> None:
        events = [
            {
                "Time": "2023-11-14T22:15:30+00:00",
                "Provider": "nvlddmkm",
                "Id": 153,
                "Level": "Error",
                "Message": "The description for Event ID 153 from source nvlddmkm cannot be found.",
            },
            {
                "Time": "2023-11-14T22:15:31+00:00",
                "Provider": "Display",
                "Id": 4101,
                "Level": "Warning",
                "Message": "Display driver nvlddmkm stopped responding.",
            },
            {
                "Time": "2023-11-14T22:15:32+00:00",
                "Provider": "nvpcf",
                "Id": 100,
                "Level": "Warning",
                "Message": "NVPCF power limit notification.",
            },
        ]
        reg = InMemoryRegistryBackend({SUBKEY: {VBIOS_VALUE_NAME: (CHAIN_BYTES, REG_BINARY)}})
        diag = PostRebootDiagnostics(
            registry_backend=reg,
            event_log_provider=StaticEventLogProvider(events),
            gpu_probe_fn=lambda: [_make_gpu()],
            vbios_reader_fn=_vbios_reader(CHAIN_BYTES),
            boot_time_fn=lambda: BOOT_AFTER,
            fast_startup_fn=lambda: False,
        )
        report = diag.verify(_make_pending(), expected_chain_bytes=CHAIN_BYTES)
        chk6 = next(c for c in report.checks if c.id == "windows_event_log")
        assert chk6.status == "warn"
        assert "3" in chk6.summary and "event" in chk6.summary
        assert report.raw_summary["event_count"] == 3
        assert any("nvlddmkm" in rc for rc in report.root_causes)

    def test_8_unloaded_status(self) -> None:
        reg = InMemoryRegistryBackend({SUBKEY: {}})
        diag = PostRebootDiagnostics(
            registry_backend=reg,
            event_log_provider=StaticEventLogProvider([]),
            gpu_probe_fn=lambda: [_make_gpu(power_default_w=50.0, power_max_w=90.0, power_enforced_w=90.0)],
            vbios_reader_fn=_vbios_reader(OTHER_BYTES),
            boot_time_fn=lambda: BOOT_AFTER,
            fast_startup_fn=lambda: False,
        )
        pending = _make_pending(action="unload", expected_max=None, expected_def=None)
        report = diag.verify(pending, expected_chain_bytes=CHAIN_BYTES)
        assert report.overall_status == "UNLOADED"
        chk2 = next(c for c in report.checks if c.id == "registry_integrity")
        assert chk2.status == "pass"
        chk4 = next(c for c in report.checks if c.id == "live_vbios_readback")
        assert chk4.status == "pass"
