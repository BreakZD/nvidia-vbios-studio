"""Modern dark hardware-engineering QSS theme & UI helper widgets."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Iterable

from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProxyStyle,
    QSizePolicy,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from ..i18n import tr
from ..paths import get_resource_dir, get_writable_data_dir

MAX_ROM_SIZE_BYTES = 16 * 1024 * 1024
TOOLTIP_WAKEUP_DELAY_MS = 1000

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


def _asset_qss_url(filename: str) -> str:
    """Return a forward-slash Qt QSS url(...) path for a bundled asset."""
    path = get_resource_dir() / "nv_vbios_studio" / "assets" / filename
    return path.resolve().as_posix()


_CHECK_SVG = _asset_qss_url("check_dark.svg")
_CHEVRON_DOWN_SVG = _asset_qss_url("chevron_down.svg")
_CHEVRON_UP_SVG = _asset_qss_url("chevron_up.svg")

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
    background-color: #262C36;
    color: #6B7280;
    border-color: #374151;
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
    background-color: #262C36;
    color: #6B7280;
    border-color: #374151;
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
    background-color: #262C36;
    color: #6B7280;
    border-color: #374151;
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
    background-color: #262C36;
    color: #6B7280;
    border-color: #374151;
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

QComboBox {{
    padding-right: 26px;
}}

QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 24px;
    border: none;
    background: transparent;
}}

QComboBox::down-arrow {{
    image: url("{_CHEVRON_DOWN_SVG}");
    width: 12px;
    height: 12px;
}}

QDoubleSpinBox, QSpinBox {{
    padding-right: 24px;
}}

QDoubleSpinBox::up-button, QSpinBox::up-button {{
    subcontrol-origin: border;
    subcontrol-position: top right;
    width: 22px;
    border-left: 1px solid {COLORS['border']};
    border-bottom: 1px solid {COLORS['border']};
    border-top-right-radius: 4px;
    background-color: {COLORS['elevated']};
}}

QDoubleSpinBox::down-button, QSpinBox::down-button {{
    subcontrol-origin: border;
    subcontrol-position: bottom right;
    width: 22px;
    border-left: 1px solid {COLORS['border']};
    border-bottom-right-radius: 4px;
    background-color: {COLORS['elevated']};
}}

QDoubleSpinBox::up-button:hover, QSpinBox::up-button:hover,
QDoubleSpinBox::down-button:hover, QSpinBox::down-button:hover {{
    background-color: #2A3442;
}}

QDoubleSpinBox::up-arrow, QSpinBox::up-arrow {{
    image: url("{_CHEVRON_UP_SVG}");
    width: 10px;
    height: 10px;
}}

QDoubleSpinBox::down-arrow, QSpinBox::down-arrow {{
    image: url("{_CHEVRON_DOWN_SVG}");
    width: 10px;
    height: 10px;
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

QTableWidget::item {{
    padding: 4px 8px;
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
    image: url("{_CHECK_SVG}");
}}

QRadioButton {{
    spacing: 8px;
    font-size: 12px;
    color: {COLORS['text']};
}}

QRadioButton:disabled {{
    color: {COLORS['subtle']};
}}

QRadioButton::indicator {{
    width: 14px;
    height: 14px;
    border-radius: 8px;
    border: 2px solid {COLORS['border_strong']};
    background-color: {COLORS['bg']};
}}

QRadioButton::indicator:checked {{
    border: 2px solid {COLORS['accent']};
    background-color: qradialgradient(
        cx:0.5, cy:0.5, radius:0.46,
        fx:0.5, fy:0.5,
        stop:0 {COLORS['accent']}, stop:0.62 {COLORS['accent']},
        stop:0.66 {COLORS['bg']}, stop:1 {COLORS['bg']}
    );
}}

QRadioButton::indicator:disabled {{
    background-color: {COLORS['card']};
    border-color: {COLORS['border']};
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
    border-radius: 6px;
    padding: 8px 10px;
    font-size: 12px;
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


def make_card(
    title: str | None = None,
    elevated: bool = False,
    *,
    compact: bool = False,
) -> tuple[QFrame, QVBoxLayout]:
    """Create a dark card container frame with an inner QVBoxLayout."""
    frame = QFrame()
    frame.setObjectName("cardElevated" if elevated else "card")
    layout = QVBoxLayout(frame)
    if compact:
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(6)
    else:
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)
    if title:
        title_lbl = QLabel(title)
        title_lbl.setObjectName("cardTitle")
        layout.addWidget(title_lbl)
    return frame, layout


def make_banner(
    text: str,
    tone: str = "info",
    title: str | None = None,
    *,
    compact: bool = False,
) -> tuple[QFrame, QLabel]:
    """Create a colored callout banner for warnings, tips, or status summaries."""
    frame = QFrame()
    frame.setObjectName(_BANNER_OBJECT_NAMES.get(tone, "bannerNeutral"))
    layout = QVBoxLayout(frame)
    if compact:
        layout.setContentsMargins(10, 6, 10, 6)
        layout.setSpacing(2)
    else:
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(3)
    if title:
        t_lbl = QLabel(title)
        t_lbl.setStyleSheet("font-size: 11px; font-weight: 700;" if compact else "font-size: 12px; font-weight: 700;")
        t_lbl.setWordWrap(True)
        layout.addWidget(t_lbl)
    msg_lbl = QLabel(text)
    msg_lbl.setStyleSheet("font-size: 11px;" if compact else "font-size: 12px;")
    msg_lbl.setWordWrap(True)
    msg_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    layout.addWidget(msg_lbl)
    return frame, msg_lbl


def make_kv_row(
    key_text: str,
    value_widget: QWidget | str,
    mono: bool = False,
    *,
    key_width: int = 128,
    compact: bool = False,
) -> QWidget:
    """Create a compact horizontal key-value row with left-aligned badges and crisp key alignment."""
    row = QWidget()
    h = QHBoxLayout(row)
    h.setContentsMargins(0, 1 if compact else 2, 0, 1 if compact else 2)
    h.setSpacing(10)
    k = QLabel(key_text)
    k.setObjectName("mutedLabel")
    k.setFixedWidth(key_width)
    k.setWordWrap(True)
    if compact:
        k.setStyleSheet(f"color: {COLORS['muted']}; font-size: 11px;")

    if isinstance(value_widget, str):
        v = QLabel(value_widget)
        v.setWordWrap(True)
        v.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        if mono:
            v.setObjectName("monoLabel")
        elif compact:
            v.setStyleSheet("font-size: 11px;")
        h.addWidget(k, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        h.addWidget(v, 1, Qt.AlignmentFlag.AlignTop)
    else:
        sp = value_widget.sizePolicy()
        is_fixed_h = sp.horizontalPolicy() in (
            QSizePolicy.Policy.Maximum,
            QSizePolicy.Policy.Fixed,
        )
        if is_fixed_h:
            h.addWidget(k, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            h.addWidget(value_widget, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            h.addStretch(1)
        else:
            h.addWidget(k, 0, Qt.AlignmentFlag.AlignLeft | (Qt.AlignmentFlag.AlignTop if compact else Qt.AlignmentFlag.AlignVCenter))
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


def qt_escape_amp(text: str) -> str:
    """Escape literal '&' so Qt does not swallow it as a mnemonic shortcut."""
    return text.replace("&", "&&")


def get_app_icon() -> QIcon:
    """Return the bundled multi-resolution app icon (empty QIcon if assets are missing)."""
    assets = get_resource_dir() / "nv_vbios_studio" / "assets"
    for name in ("app_icon.ico", "app_icon.png"):
        candidate = assets / name
        if candidate.is_file():
            icon = QIcon(str(candidate))
            if not icon.isNull():
                return icon
    return QIcon()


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


def format_subsys_id(subsys_id: int | None) -> str:
    """Format a 32-bit PCI Subsystem ID (e.g. 0x8D40103C) to nvflash format (103C:8D40)."""
    if subsys_id is None:
        return "-"
    return f"{(subsys_id & 0xFFFF):04X}:{(subsys_id >> 16) & 0xFFFF:04X}"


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


class _WheelGuardFilter(QObject):
    """Ignore wheel events on unfocused spinboxes/comboboxes so scrolling never mutates values."""

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.Wheel and isinstance(watched, QWidget) and not watched.hasFocus():
            event.ignore()
            return True
        return super().eventFilter(watched, event)


def install_wheel_guard(widget: QWidget) -> None:
    """Prevent accidental mouse-wheel value changes when `widget` lacks keyboard focus."""
    widget.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    filt = _WheelGuardFilter(widget)
    widget.installEventFilter(filt)
    # Keep filter referenced on the widget for its lifetime.
    widget._wheel_guard_filter = filt  # type: ignore[attr-defined]


class WrappedCheckBox(QWidget):
    """Checkbox paired with a clickable word-wrapped QLabel (QCheckBox-compatible API)."""

    toggled = Signal(bool)

    def __init__(
        self,
        text: str,
        parent: QWidget | None = None,
        *,
        bold: bool = False,
        font_size: int = 12,
    ) -> None:
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 3, 0, 3)
        lay.setSpacing(10)

        self._box = QCheckBox()
        self._box.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._box.setStyleSheet(
            "QCheckBox { spacing: 0px; margin: 0px; padding: 0px; }"
            "QCheckBox::indicator { margin-top: 2px; }"
        )
        self._box.toggled.connect(self.toggled.emit)
        lay.addWidget(self._box, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)

        self._label = QLabel(text)
        self._label.setWordWrap(True)
        self._label.setTextFormat(Qt.TextFormat.PlainText)
        self._label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        weight = "700" if bold else "400"
        self._label.setStyleSheet(
            f"font-size: {font_size}px; font-weight: {weight}; padding-top: 0px; margin-top: 0px;"
        )
        lay.addWidget(self._label, 1, Qt.AlignmentFlag.AlignTop)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self.isEnabled() and event.button() == Qt.MouseButton.LeftButton:
            if not self._box.geometry().contains(event.position().toPoint()):
                self._box.toggle()
        super().mouseReleaseEvent(event)

    def isChecked(self) -> bool:  # noqa: N802
        return self._box.isChecked()

    def setChecked(self, checked: bool) -> None:  # noqa: N802
        self._box.setChecked(bool(checked))

    def text(self) -> str:
        return self._label.text()

    def setText(self, text: str) -> None:  # noqa: N802
        self._label.setText(text)

    def setEnabled(self, enabled: bool) -> None:  # noqa: N802
        super().setEnabled(enabled)
        self._box.setEnabled(enabled)
        self._label.setEnabled(enabled)


def read_rom_file_safe(path: Path) -> tuple[bytes | None, str | None]:
    """Validate and read a ROM file safely (exists, regular file, 1..16 MiB)."""
    try:
        if not path.is_file():
            return None, tr("gui.common.rom_not_file", path=str(path))
        size = path.stat().st_size
        if size <= 0:
            return None, tr("gui.common.rom_empty")
        if size > MAX_ROM_SIZE_BYTES:
            return None, tr("gui.common.rom_too_large", size=size)
        return path.read_bytes(), None
    except OSError as exc:
        return None, str(exc)


class TooltipDelayStyle(QProxyStyle):
    """Qt style wrapper enforcing a consistent tooltip hover delay (default 1000 ms)."""

    def __init__(self, base_style=None, delay_ms: int = TOOLTIP_WAKEUP_DELAY_MS) -> None:
        super().__init__(base_style)
        self._delay_ms = max(0, int(delay_ms))

    def styleHint(self, hint, option=None, widget=None, returnData=None):  # noqa: N802, N803
        if hint == QStyle.StyleHint.SH_ToolTip_WakeUpDelay:
            return self._delay_ms
        return super().styleHint(hint, option, widget, returnData)


def install_tooltip_delay_style(
    app: QApplication,
    delay_ms: int = TOOLTIP_WAKEUP_DELAY_MS,
) -> TooltipDelayStyle:
    """Install ``TooltipDelayStyle`` on ``app`` if not already active."""
    current = app.style()
    if isinstance(current, TooltipDelayStyle):
        current._delay_ms = max(0, int(delay_ms))
        return current
    wrapper = TooltipDelayStyle(delay_ms=delay_ms)
    app.setStyle(wrapper)
    return wrapper


def default_workspace_root() -> Path:
    """Return writable workspace root directory (falls back to AppData if read-only)."""
    return get_writable_data_dir()
