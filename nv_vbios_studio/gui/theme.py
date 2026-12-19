"""Modern dark hardware-engineering QSS theme & UI helper widgets."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Iterable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..i18n import tr

COLORS = {
    "bg": "#111418",
    "card": "#191E25",
    "elevated": "#202731",
    "border": "#2A323D",
    "border_strong": "#3B4655",
    "accent": "#76B900",
    "accent_hover": "#88D000",
    "accent_pressed": "#629A00",
    "accent_dim": "#24350C",
    "amber": "#F59E0B",
    "amber_dim": "#33250B",
    "crimson": "#EF4444",
    "crimson_dim": "#341418",
    "cyan": "#38BDF8",
    "cyan_dim": "#102837",
    "text": "#E6EDF3",
    "muted": "#8B949E",
    "subtle": "#646E7A",
}

FONT_STACK = "'Segoe UI', 'Malgun Gothic', sans-serif"
MONO_STACK = "'Cascadia Mono', 'Consolas', 'Courier New', monospace"

APP_QSS = f"""
* {{
    font-family: {FONT_STACK};
    color: {COLORS['text']};
}}

QMainWindow, QDialog {{
    background-color: {COLORS['bg']};
}}

QWidget#centralWidget {{
    background-color: {COLORS['bg']};
}}

QFrame#headerBar {{
    background-color: {COLORS['card']};
    border-bottom: 1px solid {COLORS['border']};
}}

QFrame#card {{
    background-color: {COLORS['card']};
    border: 1px solid {COLORS['border']};
    border-radius: 8px;
}}

QFrame#cardElevated {{
    background-color: {COLORS['elevated']};
    border: 1px solid {COLORS['border']};
    border-radius: 8px;
}}

QFrame#bannerInfo {{
    background-color: {COLORS['cyan_dim']};
    border: 1px solid {COLORS['cyan']};
    border-radius: 6px;
}}

QFrame#bannerWarn {{
    background-color: {COLORS['amber_dim']};
    border: 1px solid {COLORS['amber']};
    border-radius: 6px;
}}

QFrame#bannerDanger {{
    background-color: {COLORS['crimson_dim']};
    border: 1px solid {COLORS['crimson']};
    border-radius: 6px;
}}

QFrame#bannerSuccess {{
    background-color: {COLORS['accent_dim']};
    border: 1px solid {COLORS['accent']};
    border-radius: 6px;
}}

QFrame#bannerNeutral {{
    background-color: {COLORS['elevated']};
    border: 1px solid {COLORS['border_strong']};
    border-radius: 6px;
}}

QLabel {{
    background: transparent;
}}

QLabel#appTitle {{
    font-size: 16px;
    font-weight: 700;
    color: {COLORS['text']};
}}

QLabel#appSubtitle {{
    font-size: 11px;
    color: {COLORS['muted']};
}}

QLabel#sectionTitle {{
    font-size: 13px;
    font-weight: 700;
    color: {COLORS['text']};
}}

QLabel#cardTitle {{
    font-size: 12px;
    font-weight: 700;
    color: {COLORS['muted']};
}}

QLabel#kpiValue {{
    font-size: 20px;
    font-weight: 700;
    color: {COLORS['text']};
}}

QLabel#kpiUnit {{
    font-size: 11px;
    color: {COLORS['muted']};
}}

QLabel#mutedLabel {{
    color: {COLORS['muted']};
    font-size: 12px;
}}

QLabel#monoLabel {{
    font-family: {MONO_STACK};
    font-size: 11px;
    color: {COLORS['text']};
}}

QTabWidget::pane {{
    border: none;
    background-color: {COLORS['bg']};
    top: 0px;
}}

QTabBar {{
    background-color: {COLORS['card']};
}}

QTabBar::tab {{
    background-color: {COLORS['card']};
    color: {COLORS['muted']};
    border: none;
    border-bottom: 2px solid transparent;
    padding: 10px 18px;
    font-size: 12px;
    font-weight: 600;
    min-width: 110px;
}}

QTabBar::tab:hover {{
    color: {COLORS['text']};
    background-color: {COLORS['elevated']};
}}

QTabBar::tab:selected {{
    color: {COLORS['accent']};
    border-bottom: 2px solid {COLORS['accent']};
    background-color: {COLORS['bg']};
}}

QPushButton {{
    background-color: {COLORS['elevated']};
    color: {COLORS['text']};
    border: 1px solid {COLORS['border_strong']};
    border-radius: 6px;
    padding: 7px 14px;
    font-size: 12px;
    font-weight: 600;
}}

QPushButton:hover {{
    background-color: #2A3442;
    border-color: {COLORS['muted']};
}}

QPushButton:pressed {{
    background-color: #181E27;
}}

QPushButton:disabled {{
    background-color: {COLORS['card']};
    color: {COLORS['subtle']};
    border-color: {COLORS['border']};
}}

QPushButton#primaryButton {{
    background-color: {COLORS['accent']};
    color: #0D1206;
    border: 1px solid {COLORS['accent']};
    font-weight: 700;
}}

QPushButton#primaryButton:hover {{
    background-color: {COLORS['accent_hover']};
    border-color: {COLORS['accent_hover']};
}}

QPushButton#primaryButton:pressed {{
    background-color: {COLORS['accent_pressed']};
}}

QPushButton#primaryButton:disabled {{
    background-color: #2C3A16;
    color: #879A6B;
    border-color: #36471C;
}}

QPushButton#dangerButton {{
    background-color: {COLORS['crimson']};
    color: #FFFFFF;
    border: 1px solid {COLORS['crimson']};
    font-weight: 700;
}}

QPushButton#dangerButton:hover {{
    background-color: #F87171;
    border-color: #F87171;
}}

QPushButton#dangerButton:disabled {{
    background-color: #3A1D20;
    color: #885C60;
    border-color: #4A2428;
}}

QPushButton#warnButton {{
    background-color: {COLORS['amber']};
    color: #171206;
    border: 1px solid {COLORS['amber']};
    font-weight: 700;
}}

QPushButton#warnButton:hover {{
    background-color: #FBBF24;
}}

QPushButton#warnButton:disabled {{
    background-color: #3A2E14;
    color: #8E7848;
    border-color: #4D3C1A;
}}

QLineEdit, QDoubleSpinBox, QSpinBox, QComboBox {{
    background-color: {COLORS['bg']};
    color: {COLORS['text']};
    border: 1px solid {COLORS['border_strong']};
    border-radius: 5px;
    padding: 5px 8px;
    font-size: 12px;
    min-height: 22px;
}}

QLineEdit:focus, QDoubleSpinBox:focus, QSpinBox:focus, QComboBox:focus {{
    border: 1px solid {COLORS['accent']};
}}

QLineEdit:disabled, QDoubleSpinBox:disabled, QSpinBox:disabled {{
    background-color: {COLORS['card']};
    color: {COLORS['muted']};
    border-color: {COLORS['border']};
}}

QPlainTextEdit, QTextEdit {{
    background-color: #0C0F13;
    color: {COLORS['text']};
    border: 1px solid {COLORS['border']};
    border-radius: 6px;
    font-family: {MONO_STACK};
    font-size: 11px;
    padding: 8px;
}}

QTableWidget {{
    background-color: {COLORS['bg']};
    alternate-background-color: #151A20;
    color: {COLORS['text']};
    border: 1px solid {COLORS['border']};
    border-radius: 6px;
    gridline-color: {COLORS['border']};
    selection-background-color: {COLORS['accent_dim']};
    selection-color: {COLORS['text']};
    font-size: 12px;
}}

QHeaderView::section {{
    background-color: {COLORS['elevated']};
    color: {COLORS['muted']};
    border: none;
    border-right: 1px solid {COLORS['border']};
    border-bottom: 1px solid {COLORS['border']};
    padding: 6px 8px;
    font-size: 11px;
    font-weight: 700;
}}

QCheckBox {{
    spacing: 8px;
    font-size: 12px;
    color: {COLORS['text']};
}}

QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid {COLORS['border_strong']};
    background-color: {COLORS['bg']};
}}

QCheckBox::indicator:checked {{
    background-color: {COLORS['accent']};
    border-color: {COLORS['accent']};
}}

QProgressBar {{
    background-color: {COLORS['bg']};
    border: 1px solid {COLORS['border']};
    border-radius: 5px;
    height: 16px;
    text-align: center;
    font-size: 11px;
    font-weight: 700;
    color: {COLORS['text']};
}}

QProgressBar::chunk {{
    background-color: {COLORS['accent']};
    border-radius: 4px;
}}

QScrollArea {{
    border: none;
    background-color: transparent;
}}

QScrollArea > QWidget > QWidget {{
    background-color: transparent;
}}

QScrollBar:vertical {{
    background: {COLORS['bg']};
    width: 10px;
    margin: 0px;
}}

QScrollBar::handle:vertical {{
    background: {COLORS['border_strong']};
    border-radius: 5px;
    min-height: 24px;
}}

QScrollBar::handle:vertical:hover {{
    background: {COLORS['muted']};
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}

QSplitter::handle {{
    background-color: {COLORS['border']};
}}

QStatusBar {{
    background-color: {COLORS['card']};
    border-top: 1px solid {COLORS['border']};
    color: {COLORS['muted']};
    font-size: 11px;
}}

QToolTip {{
    background-color: {COLORS['elevated']};
    color: {COLORS['text']};
    border: 1px solid {COLORS['border_strong']};
    padding: 5px;
    font-size: 11px;
}}
"""


_BADGE_STYLES: dict[str, tuple[str, str, str]] = {
    # tone -> (bg, border, text)
    "green": (COLORS["accent_dim"], COLORS["accent"], "#B8F056"),
    "amber": (COLORS["amber_dim"], COLORS["amber"], "#FCD34D"),
    "red": (COLORS["crimson_dim"], COLORS["crimson"], "#FCA5A5"),
    "cyan": (COLORS["cyan_dim"], COLORS["cyan"], "#7DD3FC"),
    "muted": (COLORS["elevated"], COLORS["border_strong"], COLORS["muted"]),
}

_BANNER_OBJECT_NAMES: dict[str, str] = {
    "info": "bannerInfo",
    "cyan": "bannerInfo",
    "warn": "bannerWarn",
    "amber": "bannerWarn",
    "danger": "bannerDanger",
    "red": "bannerDanger",
    "success": "bannerSuccess",
    "green": "bannerSuccess",
    "neutral": "bannerNeutral",
}


def make_badge(text: str, tone: str = "muted") -> QLabel:
    """Create a rounded pill status badge label."""
    lbl = QLabel(text)
    lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lbl.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    apply_badge_tone(lbl, tone, text)
    return lbl


def apply_badge_tone(label: QLabel, tone: str, text: str | None = None) -> None:
    """Update an existing badge label's tone and optional text."""
    bg, border, fg = _BADGE_STYLES.get(tone, _BADGE_STYLES["muted"])
    if text is not None:
        label.setText(text)
    label.setStyleSheet(
        f"background-color: {bg}; color: {fg}; border: 1px solid {border}; "
        "border-radius: 10px; padding: 2px 10px; font-size: 11px; font-weight: 700;"
    )


def make_card(title: str | None = None, elevated: bool = False) -> tuple[QFrame, QVBoxLayout]:
    """Create a dark card container frame with an inner QVBoxLayout."""
    frame = QFrame()
    frame.setObjectName("cardElevated" if elevated else "card")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(14, 12, 14, 12)
    layout.setSpacing(8)
    if title:
        title_lbl = QLabel(title)
        title_lbl.setObjectName("cardTitle")
        layout.addWidget(title_lbl)
    return frame, layout


def make_banner(text: str, tone: str = "info", title: str | None = None) -> tuple[QFrame, QLabel]:
    """Create a colored callout banner for warnings, tips, or status summaries."""
    frame = QFrame()
    frame.setObjectName(_BANNER_OBJECT_NAMES.get(tone, "bannerNeutral"))
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(12, 9, 12, 9)
    layout.setSpacing(3)
    if title:
        t_lbl = QLabel(title)
        t_lbl.setStyleSheet("font-size: 12px; font-weight: 700;")
        t_lbl.setWordWrap(True)
        layout.addWidget(t_lbl)
    msg_lbl = QLabel(text)
    msg_lbl.setStyleSheet("font-size: 12px;")
    msg_lbl.setWordWrap(True)
    msg_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    layout.addWidget(msg_lbl)
    return frame, msg_lbl


def make_kv_row(key_text: str, value_widget: QWidget | str, mono: bool = False) -> QWidget:
    """Create a compact horizontal key-value row."""
    row = QWidget()
    h = QHBoxLayout(row)
    h.setContentsMargins(0, 1, 0, 1)
    h.setSpacing(10)
    k = QLabel(key_text)
    k.setObjectName("mutedLabel")
    k.setMinimumWidth(125)
    h.addWidget(k)
    if isinstance(value_widget, str):
        v = QLabel(value_widget)
        v.setWordWrap(True)
        v.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        if mono:
            v.setObjectName("monoLabel")
        h.addWidget(v, 1)
    else:
        h.addWidget(value_widget, 1)
    return row


def make_kpi_tile(label: str, initial_value: str = "-", unit: str = "") -> tuple[QFrame, QLabel]:
    """Create a compact numeric KPI tile."""
    frame = QFrame()
    frame.setObjectName("cardElevated")
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(12, 9, 12, 9)
    lay.setSpacing(2)

    lbl = QLabel(label)
    lbl.setObjectName("cardTitle")
    lay.addWidget(lbl)

    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(4)
    val = QLabel(initial_value)
    val.setObjectName("kpiValue")
    row.addWidget(val)
    if unit:
        u = QLabel(unit)
        u.setObjectName("kpiUnit")
        u.setAlignment(Qt.AlignmentFlag.AlignBottom)
        row.addWidget(u)
    row.addStretch(1)
    lay.addLayout(row)
    return frame, val


def format_sha(sha: str | None, length: int = 16) -> str:
    if not sha:
        return "-"
    return f"{sha[:length]}..." if len(sha) > length else sha


def format_watts(value: float | None) -> str:
    if value is None:
        return "N/A"
    return f"{value:.1f} W"


def format_temp(value: float | None) -> str:
    if value is None:
        return "N/A"
    return f"{value:.0f} °C"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


_VBIOS_VER_RE = re.compile(
    rb"\b([6-9A-Fa-f][0-9A-Fa-f]\.[0-9a-fA-F]{2}\.[0-9a-fA-F]{2}\.[0-9a-fA-F]{2}\.[0-9a-fA-F]{2})\b"
)


def extract_vbios_version(data: bytes) -> str | None:
    """Best-effort extraction of embedded NVIDIA VBIOS version string from a ROM binary."""
    if not data:
        return None
    try:
        from ..rom_chain import parse_bit_info

        bit = parse_bit_info(data)
        ver = bit.get("vbios_version") if isinstance(bit, dict) else None
        if isinstance(ver, str) and ver.strip():
            return ver.strip().lower()
    except Exception:
        pass
    matches = _VBIOS_VER_RE.findall(data)
    if not matches:
        return None
    return matches[0].decode("ascii", errors="replace").lower()


def extract_all_vbios_versions(data: bytes) -> list[str]:
    """Return unique embedded VBIOS version strings found in a ROM binary."""
    if not data:
        return []
    seen: list[str] = []
    for m in _VBIOS_VER_RE.findall(data):
        s = m.decode("ascii", errors="replace").lower()
        if s not in seen:
            seen.append(s)
    return seen


def set_card_title(card: QFrame, text: str) -> None:
    """Update title label inside a frame created by ``make_card``."""
    lbl = card.findChild(QLabel, "cardTitle")
    if lbl is not None:
        lbl.setText(text)


def set_kpi_title(tile: QFrame, text: str) -> None:
    """Update title label inside a frame created by ``make_kpi_tile``."""
    lbl = tile.findChild(QLabel, "cardTitle")
    if lbl is not None:
        lbl.setText(text)


def set_kv_key(row: QWidget, text: str) -> None:
    """Update key label inside a row created by ``make_kv_row``."""
    lbl = row.findChild(QLabel, "mutedLabel")
    if lbl is not None:
        lbl.setText(text)


def set_banner_text(frame: QFrame, text: str, title: str | None = None) -> None:
    """Update title/body labels inside a banner created by ``make_banner``."""
    lay = frame.layout()
    if lay is None:
        return
    if title is not None and lay.count() >= 2:
        t_item = lay.itemAt(0)
        if t_item and isinstance(t_item.widget(), QLabel):
            t_item.widget().setText(title)
        m_item = lay.itemAt(1)
        if m_item and isinstance(m_item.widget(), QLabel):
            m_item.widget().setText(text)
    elif lay.count() >= 1:
        m_item = lay.itemAt(0)
        if m_item and isinstance(m_item.widget(), QLabel):
            m_item.widget().setText(text)


def short_reg_key(subpath: str) -> str:
    """Format a display class registry subpath compactly (e.g. ...\\0002)."""
    if not subpath:
        return tr("gui.common.unknown")
    cleaned = subpath.strip("\\")
    if "\\" in cleaned:
        tail = cleaned.rsplit("\\", 1)[-1]
        return f"...\\{tail}"
    return cleaned


def join_lines(items: Iterable[str]) -> str:
    return "\n".join(items)


def default_workspace_root() -> Path:
    """Return workspace root directory (parent of nv_vbios_studio package)."""
    return Path(__file__).resolve().parent.parent.parent
