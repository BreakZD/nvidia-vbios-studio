"""Pytest configuration ensuring the project root is importable and i18n resets to 'en'."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture(autouse=True)
def _reset_language() -> None:
    """Keep tests isolated on the default English language."""
    from nv_vbios_studio.i18n import set_language

    set_language("en", persist=False)
    yield
    set_language("en", persist=False)
