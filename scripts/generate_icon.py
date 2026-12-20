"""Generate crisp multi-resolution Windows .ico and .png app icons for NVIDIA VBIOS Studio."""

from __future__ import annotations

import os
import struct
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QGuiApplication,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QRadialGradient,
)

SIZES = (16, 24, 32, 48, 64, 128, 256)
ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT / "nv_vbios_studio" / "assets"


def _render_icon(size: int) -> QImage:
    """Render a vector hardware-inspired GPU/ROM shield icon at exact pixel `size`."""
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)

    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    s = float(size)
    # Work in a normalized 256x256 coordinate system for consistent proportions.
    p.scale(s / 256.0, s / 256.0)

    # 1. Outer rounded-square dark-slate badge
    badge_rect = QRectF(10, 10, 236, 236)
    bg_grad = QLinearGradient(0, 10, 256, 246)
    bg_grad.setColorAt(0.0, QColor("#1D2632"))
    bg_grad.setColorAt(0.55, QColor("#121820"))
    bg_grad.setColorAt(1.0, QColor("#0B0F14"))
    p.setBrush(bg_grad)
    border_pen = QPen(QColor("#314052"), 6 if size >= 32 else 10)
    p.setPen(border_pen)
    p.drawRoundedRect(badge_rect, 48, 48)

    # Subtle green radial glow behind the center chip
    glow = QRadialGradient(QPointF(128, 128), 108)
    glow.setColorAt(0.0, QColor(118, 185, 0, 110))
    glow.setColorAt(0.55, QColor(118, 185, 0, 32))
    glow.setColorAt(1.0, QColor(118, 185, 0, 0))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(glow)
    p.drawRoundedRect(QRectF(18, 18, 220, 220), 42, 42)

    # Subtle inner metallic bevel ring
    bevel_grad = QLinearGradient(0, 16, 0, 240)
    bevel_grad.setColorAt(0.0, QColor(158, 240, 26, 120))
    bevel_grad.setColorAt(0.35, QColor(118, 185, 0, 45))
    bevel_grad.setColorAt(1.0, QColor(49, 64, 82, 80))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(bevel_grad, 3.0))
    p.drawRoundedRect(QRectF(17, 17, 222, 222), 42, 42)

    # 2. Microchip pins on all 4 sides (fewer/bolder at tiny sizes so they stay crisp)
    pin_count = 4 if size < 32 else 5
    pin_w = 13.0 if size < 32 else 11.0
    pin_len = 20.0
    span_start = 76.0
    span_end = 180.0
    step = (span_end - span_start) / (pin_count - 1)

    pin_grad = QLinearGradient(0, 40, 0, 216)
    pin_grad.setColorAt(0.0, QColor("#C6E865"))
    pin_grad.setColorAt(0.5, QColor("#76B900"))
    pin_grad.setColorAt(1.0, QColor("#538400"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(pin_grad)

    for i in range(pin_count):
        pos = span_start + i * step - pin_w / 2.0
        # Top pins
        p.drawRoundedRect(QRectF(pos, 60 - pin_len, pin_w, pin_len + 4), 4, 4)
        # Bottom pins
        p.drawRoundedRect(QRectF(pos, 196 - 4, pin_w, pin_len + 4), 4, 4)
        # Left pins
        p.drawRoundedRect(QRectF(60 - pin_len, pos, pin_len + 4, pin_w), 4, 4)
        # Right pins
        p.drawRoundedRect(QRectF(196 - 4, pos, pin_len + 4, pin_w), 4, 4)

    # 3. GPU / ROM package body
    chip_rect = QRectF(56, 56, 144, 144)
    chip_grad = QLinearGradient(56, 56, 200, 200)
    chip_grad.setColorAt(0.0, QColor("#25303F"))
    chip_grad.setColorAt(1.0, QColor("#12171F"))
    p.setBrush(chip_grad)
    p.setPen(QPen(QColor("#76B900"), 6.0 if size >= 32 else 8.0))
    p.drawRoundedRect(chip_rect, 22, 22)

    # Corner notch (pin-1 orientation marker like a real SPI ROM chip)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#9EF01A"))
    p.drawEllipse(QPointF(76, 76), 6.0 if size >= 24 else 8.0, 6.0 if size >= 24 else 8.0)

    # 4. Inner shield outline representing verified/protected VBIOS
    shield = QPainterPath()
    shield.moveTo(128, 76)
    shield.lineTo(170, 92)
    shield.lineTo(166, 134)
    shield.quadTo(160, 166, 128, 182)
    shield.quadTo(96, 166, 90, 134)
    shield.lineTo(86, 92)
    shield.closeSubpath()

    shield_grad = QLinearGradient(128, 76, 128, 182)
    shield_grad.setColorAt(0.0, QColor(118, 185, 0, 75))
    shield_grad.setColorAt(1.0, QColor(50, 82, 0, 120))
    p.setBrush(shield_grad)
    p.setPen(QPen(QColor("#8CE000"), 4.5 if size >= 32 else 6.0))
    p.drawPath(shield)

    # 5. Bold power/flash bolt emblem inside the shield
    bolt = QPolygonF(
        [
            QPointF(135, 92),
            QPointF(107, 132),
            QPointF(126, 132),
            QPointF(119, 166),
            QPointF(151, 122),
            QPointF(131, 122),
        ]
    )
    bolt_grad = QLinearGradient(110, 92, 148, 166)
    bolt_grad.setColorAt(0.0, QColor("#E7FF99"))
    bolt_grad.setColorAt(0.45, QColor("#9EF01A"))
    bolt_grad.setColorAt(1.0, QColor("#76B900"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(bolt_grad)
    p.drawPolygon(bolt)

    p.end()
    return img


def _encode_png(image: QImage) -> bytes:
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    ok = image.save(buf, "PNG")
    buf.close()
    if not ok:
        raise RuntimeError("Failed to encode PNG icon frame.")
    return bytes(buf.data())


def _write_ico(frames: list[tuple[int, bytes]], out_path: Path) -> None:
    """Pack PNG-compressed frames into a standard multi-resolution Windows ICO."""
    count = len(frames)
    header = struct.pack("<HHH", 0, 1, count)  # reserved=0, type=1 (icon), count
    offset = 6 + 16 * count
    entries = bytearray()
    payload = bytearray()
    for size, png in frames:
        dim = 0 if size >= 256 else size
        entries += struct.pack(
            "<BBBBHHII",
            dim,        # width (0 means 256)
            dim,        # height (0 means 256)
            0,          # color count
            0,          # reserved
            1,          # planes
            32,         # bit count
            len(png),   # bytes in res
            offset,     # image offset
        )
        payload += png
        offset += len(png)
    out_path.write_bytes(header + bytes(entries) + bytes(payload))


def main() -> int:
    app = QGuiApplication.instance()
    if app is None:
        app = QGuiApplication(sys.argv)

    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    frames: list[tuple[int, bytes]] = []
    png_256 = b""
    for sz in SIZES:
        img = _render_icon(sz)
        png = _encode_png(img)
        frames.append((sz, png))
        if sz == 256:
            png_256 = png

    png_path = ASSETS_DIR / "app_icon.png"
    ico_path = ASSETS_DIR / "app_icon.ico"
    png_path.write_bytes(png_256)
    _write_ico(frames, ico_path)

    print(f"[OK] Wrote {png_path} ({len(png_256):,} bytes)")
    print(f"[OK] Wrote {ico_path} ({ico_path.stat().st_size:,} bytes, {len(frames)} sizes: {SIZES})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
