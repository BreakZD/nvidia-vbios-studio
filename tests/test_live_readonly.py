"""Strictly read-only live hardware probe sanity tests (auto-skipped if unavailable)."""

from __future__ import annotations

import shutil

import pytest

from nv_vbios_studio import nvapi_bridge
from nv_vbios_studio.gpu_probe import (
    is_fast_startup_enabled,
    parse_driver_version_supported,
    poll_telemetry,
    probe_nvidia_gpus,
)


def _require_nvidia_smi() -> None:
    if shutil.which("nvidia-smi") is None:
        pytest.skip("nvidia-smi not available on this host")


class TestLiveHardwareReadOnly:
    def test_probe_active_gpu_and_driver_binding(self) -> None:
        _require_nvidia_smi()
        gpus = probe_nvidia_gpus()
        if not gpus:
            pytest.skip("No active NVIDIA GPU detected via probe_nvidia_gpus()")

        gpu = gpus[0]
        assert gpu.pci_id_str == "10de:2d18"
        assert gpu.family == "GB20x"
        assert gpu.driver_supported is True
        assert parse_driver_version_supported(gpu.driver_version) is True
        assert gpu.driver_key_subpath.endswith(r"\0002")
        assert not gpu.driver_key_subpath.endswith(r"\0000")
        assert gpu.pnp_status.upper() == "OK"

    def test_fast_startup_returns_bool(self) -> None:
        val = is_fast_startup_enabled()
        if val is None:
            pytest.skip("Fast Startup registry value unavailable")
        assert isinstance(val, bool)

    def test_nvapi_read_running_vbios_non_empty(self) -> None:
        try:
            image, info = nvapi_bridge.read_running_vbios()
        except nvapi_bridge.NvApiError as exc:
            pytest.skip(f"NvAPI unavailable: {exc}")

        assert isinstance(image, bytes)
        assert len(image) > 0
        assert info.get("vbios_length") == len(image)
        assert isinstance(info.get("vbios_sha256"), str) and len(info["vbios_sha256"]) == 64

    def test_poll_telemetry_returns_numeric_sample(self) -> None:
        _require_nvidia_smi()
        sample = poll_telemetry(gpu_index=0)
        assert isinstance(sample.timestamp, float) and sample.timestamp > 0
        assert isinstance(sample.power_draw_w, (int, float))
        assert isinstance(sample.temperature_c, (int, float))
        assert sample.temperature_c > 0
        assert isinstance(sample.gpu_clock_mhz, (int, float))
        assert isinstance(sample.mem_clock_mhz, (int, float))
        assert isinstance(sample.gpu_util_pct, (int, float))
