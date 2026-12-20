"""Pytest configuration ensuring the project root is importable and i18n resets to 'en'."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture(autouse=True)
def _reset_language(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep tests isolated on the default English language (ignore persisted settings.json)."""
    from nv_vbios_studio import i18n

    monkeypatch.setattr(i18n, "load_saved_language", lambda settings_path=None: "en")
    if "nv_vbios_studio.gui.main_window" in sys.modules:
        monkeypatch.setattr(sys.modules["nv_vbios_studio.gui.main_window"], "load_saved_language", lambda settings_path=None: "en")
    i18n.set_language("en", persist=False)
    yield
    i18n.set_language("en", persist=False)
