"""NVIDIA VBIOS Studio — flashless VBIOS editing, loading, verification, and diagnostics."""

from __future__ import annotations

__version__ = "1.0.0"

from .i18n import get_language, set_language, tr
from .models import (
    ApplyResult,
    DiagnosticCheck,
    EditableField,
    EditChange,
    GpuAdapterInfo,
    PendingVerification,
    PreFlightCheck,
    RomEditPlan,
    RomImageInfo,
    TelemetrySample,
    VerificationReport,
)

__all__ = [
    "__version__",
    "get_language",
    "set_language",
    "tr",
    "ApplyResult",
    "DiagnosticCheck",
    "EditableField",
    "EditChange",
    "GpuAdapterInfo",
    "PendingVerification",
    "PreFlightCheck",
    "RomEditPlan",
    "RomImageInfo",
    "TelemetrySample",
    "VerificationReport",
]
