"""Tab 2: VBIOS Editor (GB20x v3 editor + Universal Read-Only ROM Inspector for GTX 10 -> RTX 60+)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...gb20x_editor import (
    apply_edits,
    find_matching_sidecar,
    inspect_fields,
    load_sidecar_json,
    verify_integrity,
    write_sidecar_json,
)
from ...i18n import tr
from ...models import EditableField, GpuAdapterInfo, RomEditPlan
from ...rom_chain import PayloadError, inspect_rom_universal
from ..theme import (
    COLORS,
    apply_badge_tone,
    extract_vbios_version,
    install_wheel_guard,
    make_badge,
    make_banner,
    make_card,
    make_kv_row,
    qt_escape_amp,
    read_rom_file_safe,
    set_banner_text,
    set_card_title,
    set_kv_key,
)

PROTECTED_FILENAMES = {
    "orig_backup.rom",
    "orig_backup-edited.rom",
    "orig_backup-edited.rom.json",
}


def _img_attr(img: Any, key: str, default: Any = None) -> Any:
    if isinstance(img, dict):
        return img.get(key, default)
    return getattr(img, key, default)


class EditorTab(QWidget):
    """Native GB20x v3 VBIOS editor with Universal Read-Only ROM Inspector fallback."""

    send_to_apply = Signal(str, bytes, dict)  # (label_or_path, bytes, meta_dict)
    status_message = Signal(str)

    def __init__(self, workspace_root: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.workspace_root = workspace_root
        self._gpu: GpuAdapterInfo | None = None
        self._source_path: Path | None = None
        self._source_bytes: bytes | None = None
        self._integrity: dict[str, Any] | None = None
        self._universal_info: dict[str, Any] | None = None
        self._universal_mode: bool = False
        self._parse_error: str | None = None
        self._sidecar_path: Path | None = None
        self._sidecar_auto: bool = False
        self._sidecar_error: str | None = None
        self._fields: list[EditableField] = []
        self._controls: dict[str, QDoubleSpinBox] = {}
        self._orig_values: dict[str, float] = {}
        self._sidecar_data: dict[str, Any] | None = None
        self._build_ui()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if self.ro_table.rowCount() > 0:
            self.ro_table.resizeRowsToContents()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        root = QVBoxLayout(content)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        # Quick file bar (compact 2-column metadata grid)
        self.bar_card, bar_lay = make_card(tr("gui.editor.file_card"), compact=True)
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.open_btn = QPushButton(qt_escape_amp(tr("gui.editor.open_btn")))
        self.open_btn.setObjectName("primaryButton")
        self.open_btn.clicked.connect(self._on_open_rom)
        btn_row.addWidget(self.open_btn)

        edited_path = self.workspace_root / "orig_backup-edited.rom"
        self.open_edited_btn = QPushButton(qt_escape_amp(tr("gui.editor.open_edited_btn")))
        self.open_edited_btn.setVisible(edited_path.is_file())
        self.open_edited_btn.clicked.connect(lambda: self.load_rom_file(edited_path))
        btn_row.addWidget(self.open_edited_btn)

        self.open_sidecar_btn = QPushButton(qt_escape_amp(tr("gui.editor.open_sidecar_btn")))
        self.open_sidecar_btn.clicked.connect(self._on_open_sidecar)
        btn_row.addWidget(self.open_sidecar_btn)
        btn_row.addStretch(1)
        bar_lay.addLayout(btn_row)

        # Metadata labels in compact 2-column grid
        self.file_lbl = QLabel(tr("gui.editor.no_file"))
        self.file_lbl.setObjectName("monoLabel")
        self.file_lbl.setWordWrap(True)
        self.file_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.sha_lbl = QLabel("-")
        self.sha_lbl.setObjectName("monoLabel")
        self.sha_lbl.setWordWrap(True)
        self.sha_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.format_lbl = QLabel("-")
        self.format_lbl.setWordWrap(True)
        self.format_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.ver_lbl = QLabel("-")
        self.ver_lbl.setObjectName("monoLabel")
        self.ver_lbl.setWordWrap(True)
        self.ver_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        self.row_file = make_kv_row(tr("gui.editor.kv_file"), self.file_lbl, key_width=128, compact=True)
        self.row_sha = make_kv_row(tr("gui.editor.kv_sha"), self.sha_lbl, key_width=128, compact=True)
        self.row_format = make_kv_row(tr("gui.editor.kv_format"), self.format_lbl, key_width=128, compact=True)
        self.row_ver = make_kv_row(tr("gui.editor.kv_ver"), self.ver_lbl, key_width=128, compact=True)
        meta_grid = QGridLayout()
        meta_grid.setHorizontalSpacing(14)
        meta_grid.setVerticalSpacing(2)
        meta_grid.addWidget(self.row_file, 0, 0)
        meta_grid.addWidget(self.row_sha, 0, 1)
        meta_grid.addWidget(self.row_ver, 1, 0)
        meta_grid.addWidget(self.row_format, 1, 1)
        meta_grid.setColumnStretch(0, 1)
        meta_grid.setColumnStretch(1, 1)
        bar_lay.addLayout(meta_grid)

        # Integrity badges row
        badge_row = QHBoxLayout()
        badge_row.setSpacing(8)
        self.badge_obj_sha = make_badge(tr("gui.editor.badge_obj_init"), "muted")
        self.badge_dir_sha = make_badge(tr("gui.editor.badge_dir_init"), "muted")
        self.badge_csum = make_badge(tr("gui.editor.badge_csum_init"), "muted")
        badge_row.addWidget(self.badge_obj_sha)
        badge_row.addWidget(self.badge_dir_sha)
        badge_row.addWidget(self.badge_csum)
        badge_row.addStretch(1)
        bar_lay.addLayout(badge_row)

        self.sidecar_lbl = QLabel(tr("gui.editor.sidecar_none"))
        self.sidecar_lbl.setObjectName("mutedLabel")
        self.sidecar_lbl.setWordWrap(True)
        bar_lay.addWidget(self.sidecar_lbl)
        root.addWidget(self.bar_card)

        # Warning banners
        self.ver_warn_banner, self.ver_warn_lbl = make_banner(
            "", tone="warn", title=tr("gui.editor.ver_warn_title")
        )
        self.ver_warn_banner.setVisible(False)
        root.addWidget(self.ver_warn_banner)

        self.oem_warn_banner, self.oem_warn_lbl = make_banner(
            "",
            tone="danger",
            title=tr("gui.editor.oem_warn_title"),
        )
        self.oem_warn_banner.setVisible(False)
        root.addWidget(self.oem_warn_banner)

        # Universal Read-Only ROM Inspector banner & cards (hidden in GB20x edit mode)
        self.universal_banner, self.universal_banner_lbl = make_banner(
            "",
            tone="info",
            title=tr("gui.editor.universal_banner_title"),
        )
        self.universal_banner.setVisible(False)
        root.addWidget(self.universal_banner)

        self.universal_info_card, uni_info_lay = make_card(tr("gui.editor.universal_card"))
        self.uni_gen_val = QLabel("-")
        self.uni_gen_val.setObjectName("monoLabel")
        self.uni_gen_val.setWordWrap(True)
        self.uni_bit_val = QLabel("-")
        self.uni_bit_val.setObjectName("monoLabel")
        self.uni_bit_val.setWordWrap(True)
        self.uni_chain_val = QLabel("-")
        self.uni_chain_val.setWordWrap(True)
        self.uni_row_gen = make_kv_row(tr("gui.editor.uni_kv_gen"), self.uni_gen_val)
        self.uni_row_bit = make_kv_row(tr("gui.editor.uni_kv_bit"), self.uni_bit_val)
        self.uni_row_chain = make_kv_row(tr("gui.editor.uni_kv_chain"), self.uni_chain_val)
        uni_info_lay.addWidget(self.uni_row_gen)
        uni_info_lay.addWidget(self.uni_row_bit)
        uni_info_lay.addWidget(self.uni_row_chain)
        self.universal_info_card.setVisible(False)
        root.addWidget(self.universal_info_card)

        self.universal_images_card, uni_img_lay = make_card(tr("gui.editor.universal_images_card"))
        self.uni_images_table = QTableWidget(0, 8)
        self._apply_uni_headers()
        uh = self.uni_images_table.horizontalHeader()
        for col in range(8):
            mode = QHeaderView.ResizeMode.Stretch if col in (3, 7) else QHeaderView.ResizeMode.ResizeToContents
            uh.setSectionResizeMode(col, mode)
        self.uni_images_table.verticalHeader().setVisible(False)
        self.uni_images_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.uni_images_table.setAlternatingRowColors(True)
        self.uni_images_table.setMinimumHeight(200)
        uni_img_lay.addWidget(self.uni_images_table)
        self.universal_images_card.setVisible(False)
        root.addWidget(self.universal_images_card)

        # GB20x Main split: Editable Parameters (left) + Read-only & Diff (right)
        self.mid_container = QWidget()
        mid_row = QHBoxLayout(self.mid_container)
        mid_row.setContentsMargins(0, 0, 0, 0)
        mid_row.setSpacing(12)

        self.edit_card, edit_lay = make_card(tr("gui.editor.edit_card"))
        self.form_container = QWidget()
        self.form_layout = QFormLayout(self.form_container)
        self.form_layout.setContentsMargins(0, 0, 0, 0)
        self.form_layout.setSpacing(10)
        self.form_placeholder = QLabel(tr("gui.editor.form_placeholder"))
        self.form_placeholder.setObjectName("mutedLabel")
        self.form_placeholder.setWordWrap(True)
        self.form_layout.addRow(self.form_placeholder)
        edit_lay.addWidget(self.form_container)
        edit_lay.addStretch(1)
        mid_row.addWidget(self.edit_card, 3)

        self.ro_card, ro_lay = make_card(tr("gui.editor.ro_card"))
        self.ro_table = QTableWidget(0, 3)
        self._apply_ro_headers()
        rh = self.ro_table.horizontalHeader()
        rh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        rh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        rh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.ro_table.verticalHeader().setVisible(False)
        self.ro_table.verticalHeader().setMinimumSectionSize(44)
        self.ro_table.setWordWrap(True)
        self.ro_table.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.ro_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.ro_table.setAlternatingRowColors(True)
        self.ro_table.setMinimumHeight(210)
        ro_lay.addWidget(self.ro_table)
        mid_row.addWidget(self.ro_card, 2)

        root.addWidget(self.mid_container)

        # Live Before -> After Diff Table (GB20x edit mode)
        self.diff_card, diff_lay = make_card(tr("gui.editor.diff_card"))
        self.diff_empty_lbl = QLabel(tr("gui.editor.diff_empty"))
        self.diff_empty_lbl.setObjectName("mutedLabel")
        self.diff_empty_lbl.setStyleSheet(f"color: {COLORS['muted']}; font-size: 12px; padding: 14px 4px;")
        self.diff_empty_lbl.setWordWrap(True)
        self.diff_empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        diff_lay.addWidget(self.diff_empty_lbl)
        self.diff_table = QTableWidget(0, 5)
        self._apply_diff_headers()
        dh = self.diff_table.horizontalHeader()
        dh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in (1, 2, 3, 4):
            dh.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        self.diff_table.verticalHeader().setVisible(False)
        self.diff_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.diff_table.setAlternatingRowColors(True)
        self.diff_table.setMinimumHeight(120)
        self.diff_table.setVisible(False)
        diff_lay.addWidget(self.diff_table)
        root.addWidget(self.diff_card)

        # Persistent Action Buttons (always visible so Send to Safe Apply works in Universal mode too)
        act_card, act_lay = make_card()
        act_row = QHBoxLayout()
        act_row.setSpacing(10)
        self.reset_btn = QPushButton(tr("gui.editor.reset_btn"))
        self.reset_btn.setEnabled(False)
        self.reset_btn.clicked.connect(self._on_reset)
        act_row.addWidget(self.reset_btn)

        self.save_btn = QPushButton(tr("gui.editor.save_btn"))
        self.save_btn.setEnabled(False)
        self.save_btn.clicked.connect(self._on_save_rom)
        act_row.addWidget(self.save_btn)

        act_row.addStretch(1)

        self.send_apply_btn = QPushButton(tr("gui.editor.send_apply_btn"))
        self.send_apply_btn.setObjectName("primaryButton")
        self.send_apply_btn.setEnabled(False)
        self.send_apply_btn.clicked.connect(self._on_send_to_apply)
        act_row.addWidget(self.send_apply_btn)
        act_lay.addLayout(act_row)
        root.addWidget(act_card)

        root.addStretch(1)
        scroll.setWidget(content)
        outer.addWidget(scroll)
        self._apply_tooltips()

    def _apply_tooltips(self) -> None:
        self.open_btn.setToolTip(tr("tip.edit.open"))
        self.open_sidecar_btn.setToolTip(tr("tip.edit.sidecar"))
        self.badge_obj_sha.setToolTip(tr("tip.edit.obj_sha"))
        self.badge_dir_sha.setToolTip(tr("tip.edit.dir_sha"))
        self.badge_csum.setToolTip(tr("tip.edit.csum"))
        self.ro_card.setToolTip(tr("tip.edit.ro_card"))
        self.diff_card.setToolTip(tr("tip.edit.diff_card"))
        self.reset_btn.setToolTip(tr("tip.edit.reset"))
        self.save_btn.setToolTip(tr("tip.edit.save"))
        self.send_apply_btn.setToolTip(tr("tip.edit.send_apply"))

    def _apply_ro_headers(self) -> None:
        self.ro_table.setHorizontalHeaderLabels(
            [
                tr("gui.editor.ro_col_field"),
                tr("gui.editor.ro_col_val"),
                tr("gui.editor.ro_col_desc"),
            ]
        )

    def _apply_diff_headers(self) -> None:
        self.diff_table.setHorizontalHeaderLabels(
            [
                tr("gui.editor.diff_col_field"),
                tr("gui.editor.diff_col_before"),
                tr("gui.editor.diff_col_after"),
                tr("gui.editor.diff_col_delta"),
                tr("gui.editor.diff_col_unit"),
            ]
        )

    def _apply_uni_headers(self) -> None:
        self.uni_images_table.setHorizontalHeaderLabels(
            [
                tr("gui.editor.uni_hdr_idx"),
                tr("gui.editor.uni_hdr_offset"),
                tr("gui.editor.uni_hdr_size"),
                tr("gui.editor.uni_hdr_sig"),
                tr("gui.editor.uni_hdr_pci"),
                tr("gui.editor.uni_hdr_code"),
                tr("gui.editor.uni_hdr_last"),
                tr("gui.editor.uni_hdr_csum"),
            ]
        )

    def _set_universal_mode(self, enabled: bool) -> None:
        self._universal_mode = enabled
        self.universal_banner.setVisible(enabled)
        self.universal_info_card.setVisible(enabled)
        self.universal_images_card.setVisible(enabled)
        self.mid_container.setVisible(not enabled)
        self.diff_card.setVisible(not enabled)
        self.oem_warn_banner.setVisible(False if enabled else self.oem_warn_banner.isVisible())

    def _populate_universal_view(self, info: dict[str, Any]) -> None:
        caps = info.get("capabilities")
        family = str(info.get("family") or getattr(caps, "family", None) or tr("gui.common.unclassified"))
        gen_label = getattr(caps, "generation_label", None) if caps is not None else None
        gen_key = getattr(caps, "generation_key", None) if caps is not None else None
        if gen_key:
            tr_gen = tr(gen_key)
            if tr_gen != gen_key:
                gen_label = tr_gen
        gen_str = str(gen_label or family)
        pci = str(info.get("pci_id") or tr("gui.common.unknown"))

        set_banner_text(
            self.universal_banner,
            tr("gui.editor.universal_banner_body", family=family, gen=gen_str, pci=pci),
            tr("gui.editor.universal_banner_title"),
        )
        self.format_lbl.setText(f"{family} ({gen_str})  |  PCI {pci}")
        self.uni_gen_val.setText(f"{family} — {gen_str}  (PCI {pci})")

        bit_info = info.get("bit_info") or {}
        vbios_ver = info.get("vbios_version") or bit_info.get("vbios_version") or tr("gui.common.ver_not_detected")
        build_date = bit_info.get("build_date") or tr("gui.common.unknown")
        self.uni_bit_val.setText(f"{vbios_ver}  |  {build_date}")

        chain_complete = bool(info.get("chain_complete"))
        chain_end_off = info.get("chain_end_offset")
        if chain_complete and chain_end_off is not None:
            self.uni_chain_val.setText(tr("gui.editor.uni_chain_ok", end=int(chain_end_off)))
            self.uni_chain_val.setStyleSheet(f"color: {COLORS['accent']}; font-weight: 600;")
        else:
            reason = str(info.get("truncation_reason") or tr("gui.common.unknown"))
            self.uni_chain_val.setText(tr("gui.editor.uni_chain_partial", reason=reason))
            self.uni_chain_val.setStyleSheet(f"color: {COLORS['amber']}; font-weight: 600;")

        images = list(info.get("images") or [])
        self.uni_images_table.setRowCount(len(images))
        all_csum_ok = bool(images)
        for row, img in enumerate(images):
            idx = _img_attr(img, "index", row)
            start = _img_attr(img, "start", 0)
            length = _img_attr(img, "length", 0)
            sig = _img_attr(img, "signature", "-")
            pcir_sig = _img_attr(img, "pcir_signature", "-")
            vendor_id = _img_attr(img, "vendor_id")
            device_id = _img_attr(img, "device_id")
            pci_id = _img_attr(img, "pci_id_str")
            if not pci_id and vendor_id is not None and device_id is not None:
                pci_id = f"{int(vendor_id):04x}:{int(device_id):04x}"
            code_type = _img_attr(img, "code_type")
            code_txt = f"0x{int(code_type):02X}" if code_type is not None else "-"
            is_last = bool(_img_attr(img, "is_last", False))
            npde_ver = _img_attr(img, "npde_version")
            last_parts = []
            if is_last:
                last_parts.append("LAST (0x80)")
            if npde_ver is not None:
                last_parts.append(f"NPDE 0x{int(npde_ver):04X}")
            last_txt = " / ".join(last_parts) if last_parts else "-"

            csum = _img_attr(img, "checksum")
            csum_valid = bool(_img_attr(img, "checksum_valid", csum == 0))
            if not csum_valid:
                all_csum_ok = False
            csum_txt = (
                f"0x{int(csum):02X} ({'OK' if csum_valid else 'BAD'})"
                if csum is not None
                else ("OK" if csum_valid else "BAD")
            )

            self.uni_images_table.setItem(row, 0, QTableWidgetItem(str(idx)))
            self.uni_images_table.setItem(row, 1, QTableWidgetItem(f"0x{int(start):X}"))
            sz_item = QTableWidgetItem(f"{int(length):,}")
            sz_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.uni_images_table.setItem(row, 2, sz_item)
            self.uni_images_table.setItem(row, 3, QTableWidgetItem(f"{sig} / {pcir_sig}"))
            self.uni_images_table.setItem(row, 4, QTableWidgetItem(str(pci_id or "-")))
            self.uni_images_table.setItem(row, 5, QTableWidgetItem(code_txt))
            self.uni_images_table.setItem(row, 6, QTableWidgetItem(last_txt))
            csum_item = QTableWidgetItem(csum_txt)
            csum_item.setForeground(Qt.GlobalColor.green if csum_valid else Qt.GlobalColor.red)
            self.uni_images_table.setItem(row, 7, csum_item)

        self.uni_images_table.resizeRowsToContents()

        # Update top integrity badges cleanly for non-GB20x ROM
        apply_badge_tone(self.badge_obj_sha, "muted", tr("gui.editor.badge_obj_na"))
        apply_badge_tone(self.badge_dir_sha, "muted", tr("gui.editor.badge_dir_na"))
        if images and all_csum_ok:
            apply_badge_tone(self.badge_csum, "green", tr("gui.editor.badge_csum_ok"))
        elif images:
            apply_badge_tone(self.badge_csum, "amber", tr("gui.editor.badge_csum_bad"))
        else:
            apply_badge_tone(self.badge_csum, "muted", tr("gui.editor.badge_csum_na"))

    def retranslate_ui(self) -> None:
        """Retranslate all Editor UI elements without losing loaded ROM or user edits."""
        set_card_title(self.bar_card, tr("gui.editor.file_card"))
        self.open_btn.setText(tr("gui.editor.open_btn"))
        self.open_edited_btn.setText(tr("gui.editor.open_edited_btn"))
        self.open_sidecar_btn.setText(tr("gui.editor.open_sidecar_btn"))
        set_kv_key(self.row_file, tr("gui.editor.kv_file"))
        set_kv_key(self.row_sha, tr("gui.editor.kv_sha"))
        set_kv_key(self.row_format, tr("gui.editor.kv_format"))
        set_kv_key(self.row_ver, tr("gui.editor.kv_ver"))

        set_card_title(self.universal_info_card, tr("gui.editor.universal_card"))
        set_kv_key(self.uni_row_gen, tr("gui.editor.uni_kv_gen"))
        set_kv_key(self.uni_row_bit, tr("gui.editor.uni_kv_bit"))
        set_kv_key(self.uni_row_chain, tr("gui.editor.uni_kv_chain"))
        set_card_title(self.universal_images_card, tr("gui.editor.universal_images_card"))
        self._apply_uni_headers()

        set_card_title(self.edit_card, tr("gui.editor.edit_card"))
        set_card_title(self.ro_card, tr("gui.editor.ro_card"))
        self._apply_ro_headers()
        set_card_title(self.diff_card, tr("gui.editor.diff_card"))
        self.diff_empty_lbl.setText(tr("gui.editor.diff_empty"))
        self._apply_diff_headers()

        self.reset_btn.setText(tr("gui.editor.reset_btn"))
        self.save_btn.setText(tr("gui.editor.save_btn"))
        self.send_apply_btn.setText(tr("gui.editor.send_apply_btn"))
        self._apply_tooltips()

        set_banner_text(self.ver_warn_banner, self.ver_warn_lbl.text(), tr("gui.editor.ver_warn_title"))
        set_banner_text(self.oem_warn_banner, self.oem_warn_lbl.text(), tr("gui.editor.oem_warn_title"))

        if self._source_bytes is None:
            self.file_lbl.setText(tr("gui.editor.no_file"))
            apply_badge_tone(self.badge_obj_sha, "muted", tr("gui.editor.badge_obj_init"))
            apply_badge_tone(self.badge_dir_sha, "muted", tr("gui.editor.badge_dir_init"))
            apply_badge_tone(self.badge_csum, "muted", tr("gui.editor.badge_csum_init"))
            self.sidecar_lbl.setText(tr("gui.editor.sidecar_none"))
            self._clear_form(tr("gui.editor.form_placeholder"))
            return

        # Refresh file metadata
        name = self._source_path.name if self._source_path else tr("gui.common.memory_buffer")
        self.file_lbl.setText(f"{name}  ({len(self._source_bytes):,} {tr('gui.common.bytes')})")
        ver = extract_vbios_version(self._source_bytes)
        self.ver_lbl.setText(ver or tr("gui.common.ver_not_detected"))
        self._refresh_sidecar_label()
        self._refresh_version_warning()

        if self._universal_mode and self._universal_info is not None:
            self._populate_universal_view(self._universal_info)
            return

        if self._parse_error is not None:
            self.format_lbl.setText(tr("gui.editor.unsupported_fmt", err=self._parse_error))
            apply_badge_tone(self.badge_obj_sha, "red", tr("gui.editor.badge_obj_na"))
            apply_badge_tone(self.badge_dir_sha, "red", tr("gui.editor.badge_dir_na"))
            apply_badge_tone(self.badge_csum, "red", tr("gui.editor.badge_csum_na"))
            self._clear_form(tr("gui.editor.unsupported_msg"))
            return

        if self._integrity is not None:
            self._apply_integrity_badges(self._integrity)

        # Preserve user spinbox edits while rebuilding translated labels/tooltips
        saved_edits = {key: spin.value() for key, spin in self._controls.items()}
        try:
            self._fields = inspect_fields(self._source_bytes)
        except PayloadError:
            pass
        self._populate_controls(self._fields, restore_values=saved_edits)
        self._update_diff_table()

    def _refresh_sidecar_label(self) -> None:
        if self._sidecar_error:
            self.sidecar_lbl.setText(tr("gui.editor.sidecar_fail", err=self._sidecar_error))
        elif self._sidecar_data is not None and self._sidecar_path is not None:
            if self._sidecar_auto:
                self.sidecar_lbl.setText(tr("gui.editor.sidecar_auto", name=self._sidecar_path.name))
            else:
                sc = self._sidecar_data
                self.sidecar_lbl.setText(
                    tr(
                        "gui.editor.sidecar_manual",
                        name=self._sidecar_path.name,
                        fmt=sc.get("format"),
                        chg=sc.get("changed_bytes"),
                        pci=sc.get("pci_device"),
                    )
                )
        else:
            self.sidecar_lbl.setText(tr("gui.editor.sidecar_none"))

    def _apply_integrity_badges(self, integrity: dict[str, Any]) -> None:
        obj_cnt = integrity["object_count"]
        bad = integrity["bad_object_ids"]
        self.format_lbl.setText(f"{integrity['format']}  |  PCI {integrity['pci_device']}")
        if not bad:
            apply_badge_tone(self.badge_obj_sha, "green", tr("gui.editor.badge_obj_ok", count=obj_cnt))
        else:
            apply_badge_tone(self.badge_obj_sha, "red", tr("gui.editor.badge_obj_bad", bad=bad))

        if integrity["directory_sha384_valid"]:
            apply_badge_tone(self.badge_dir_sha, "green", tr("gui.editor.badge_dir_ok"))
        else:
            apply_badge_tone(self.badge_dir_sha, "red", tr("gui.editor.badge_dir_bad"))

        csum_ok = all(c == 0 for c in integrity["image_checksums"]) and integrity["npds_checksum"] == 0
        if csum_ok:
            apply_badge_tone(self.badge_csum, "green", tr("gui.editor.badge_csum_ok"))
        else:
            apply_badge_tone(self.badge_csum, "red", tr("gui.editor.badge_csum_bad"))

    def set_gpu_info(self, gpu: GpuAdapterInfo | None) -> None:
        self._gpu = gpu
        self._refresh_version_warning()

    def _on_open_rom(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            tr("gui.editor.open_rom_title"),
            str(self.workspace_root),
            tr("gui.common.rom_filter"),
        )
        if path_str:
            self.load_rom_file(Path(path_str))

    def load_rom_file(self, path: Path) -> None:
        raw, err = read_rom_file_safe(path)
        if raw is None:
            QMessageBox.critical(self, tr("gui.common.read_failed_title"), err or str(path))
            return
        self.load_rom_bytes(str(path), raw)

    def load_rom_bytes(self, source_path: str, raw: bytes) -> None:
        self._source_path = Path(source_path) if source_path else None
        self._source_bytes = raw
        self._integrity = None
        self._universal_info = None
        self._parse_error = None
        self._sidecar_data = None
        self._sidecar_path = None
        self._sidecar_auto = False
        self._sidecar_error = None

        sha = hashlib.sha256(raw).hexdigest()
        name = self._source_path.name if self._source_path else tr("gui.common.memory_buffer")
        self.file_lbl.setText(f"{name}  ({len(raw):,} {tr('gui.common.bytes')})")
        self.sha_lbl.setText(sha)

        ver = extract_vbios_version(raw)
        self.ver_lbl.setText(ver or tr("gui.common.ver_not_detected"))

        # Try sidecar auto-detect
        if self._source_path is not None:
            sc_path = find_matching_sidecar(self._source_path)
            if sc_path is not None:
                try:
                    self._sidecar_data = load_sidecar_json(sc_path)
                    self._sidecar_path = sc_path
                    self._sidecar_auto = True
                except Exception as exc:
                    self._sidecar_error = str(exc)
        self._refresh_sidecar_label()
        self._refresh_version_warning()

        # Try GB20x v3 native edit mode first; otherwise switch seamlessly to Universal Inspector
        try:
            integrity = verify_integrity(raw)
            fields = inspect_fields(raw)
        except PayloadError as exc:
            self._parse_error = str(exc)
            self._clear_form(tr("gui.editor.unsupported_msg"))
            self.reset_btn.setEnabled(False)
            self.save_btn.setEnabled(False)
            self.send_apply_btn.setEnabled(True)

            try:
                uni_info = inspect_rom_universal(raw)
            except Exception:
                uni_info = None

            if isinstance(uni_info, dict):
                self._universal_info = uni_info
                self._set_universal_mode(True)
                self._populate_universal_view(uni_info)
                uni_ver = uni_info.get("vbios_version")
                if uni_ver:
                    self.ver_lbl.setText(str(uni_ver))
                fam = uni_info.get("family") or tr("gui.common.unclassified")
                self.status_message.emit(
                    tr("gui.editor.status_loaded", name=name, fmt=tr("gui.editor.readonly_tag", fam=fam))
                )
            else:
                self._set_universal_mode(False)
                self.format_lbl.setText(tr("gui.editor.unsupported_fmt", err=exc))
                apply_badge_tone(self.badge_obj_sha, "red", tr("gui.editor.badge_obj_na"))
                apply_badge_tone(self.badge_dir_sha, "red", tr("gui.editor.badge_dir_na"))
                apply_badge_tone(self.badge_csum, "red", tr("gui.editor.badge_csum_na"))
            return

        # GB20x v3 native edit mode
        self._set_universal_mode(False)
        self._integrity = integrity
        self._apply_integrity_badges(integrity)

        self._fields = fields
        self._populate_controls(fields)
        self.reset_btn.setEnabled(True)
        self.save_btn.setEnabled(True)
        self.send_apply_btn.setEnabled(True)
        self._update_diff_table()
        self.status_message.emit(tr("gui.editor.status_loaded", name=name, fmt=integrity["format"]))

    def _refresh_version_warning(self) -> None:
        if not self._source_bytes or not self._gpu or not self._gpu.vbios_version:
            self.ver_warn_banner.setVisible(False)
            return
        rom_ver = extract_vbios_version(self._source_bytes)
        if rom_ver and rom_ver.lower() != self._gpu.vbios_version.lower():
            set_banner_text(
                self.ver_warn_banner,
                tr("gui.editor.ver_warn_msg", rom=rom_ver, live=self._gpu.vbios_version),
                tr("gui.editor.ver_warn_title"),
            )
            self.ver_warn_banner.setVisible(True)
        else:
            self.ver_warn_banner.setVisible(False)

    def _clear_form(self, message: str) -> None:
        while self.form_layout.rowCount() > 0:
            self.form_layout.removeRow(0)
        self._controls.clear()
        self._orig_values.clear()
        self.ro_table.setRowCount(0)
        self.diff_table.setRowCount(0)
        self.diff_empty_lbl.setVisible(True)
        self.diff_table.setVisible(False)
        lbl = QLabel(message)
        lbl.setObjectName("mutedLabel")
        lbl.setWordWrap(True)
        self.form_layout.addRow(lbl)

    def _populate_controls(
        self,
        fields: list[EditableField],
        restore_values: dict[str, float] | None = None,
    ) -> None:
        while self.form_layout.rowCount() > 0:
            self.form_layout.removeRow(0)
        self._controls.clear()
        self._orig_values.clear()

        preferred_order = [
            "power_min_w",
            "power_default_w",
            "power_max_w",
            "notebook_base_tgp_w",
            "max_operating_temp_c",
        ]
        editable = [f for f in fields if f.editable]
        editable.sort(key=lambda f: preferred_order.index(f.key) if f.key in preferred_order else 99)
        readonly = [f for f in fields if not f.editable]

        for f in editable:
            cur = float(f.current) if f.current is not None else 0.0
            self._orig_values[f.key] = cur

            spin = QDoubleSpinBox()
            spin.setDecimals(1)
            spin.setSingleStep(1.0)
            # Allow slightly wider range for power_max_w/default/base; backend validates cross-field rules.
            lo = 1.0 if f.units == "W" else 40.0
            hi = 250.0 if f.units == "W" else 105.0
            spin.setRange(lo, hi)
            spin.setSuffix(f" {f.units}")
            install_wheel_guard(spin)
            target_val = restore_values.get(f.key, cur) if restore_values else cur
            spin.setValue(max(lo, min(hi, target_val)))
            spin.valueChanged.connect(self._update_diff_table)
            tip = f.description + (tr("gui.editor.caution_tip", warn=f.warning) if f.warning else "")
            spin.setToolTip(tip)
            self._controls[f.key] = spin

            row_w = QWidget()
            rl = QVBoxLayout(row_w)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.setSpacing(2)
            top = QHBoxLayout()
            top.addWidget(spin, 1)
            orig_lbl = QLabel(tr("gui.editor.orig_lbl", val=cur, unit=f.units))
            orig_lbl.setObjectName("mutedLabel")
            top.addWidget(orig_lbl)
            rl.addLayout(top)
            if f.warning:
                wlbl = QLabel(f"※ {f.warning}")
                wlbl.setStyleSheet(f"color: {COLORS['amber']}; font-size: 11px;")
                wlbl.setWordWrap(True)
                rl.addWidget(wlbl)

            label_lbl = QLabel(f.label)
            label_lbl.setToolTip(f.description)
            if f.experimental:
                label_lbl.setText(f"{f.label} *")
            self.form_layout.addRow(label_lbl, row_w)

        self.ro_table.setRowCount(len(readonly))
        for r, f in enumerate(readonly):
            cur_txt = f"{f.current} {f.units}" if f.current is not None else tr("gui.common.na")
            self.ro_table.setItem(r, 0, QTableWidgetItem(f.label))
            self.ro_table.setItem(r, 1, QTableWidgetItem(cur_txt))
            self.ro_table.setItem(r, 2, QTableWidgetItem(f.description))
        self.ro_table.resizeRowsToContents()

    def _collect_requested_changes(self) -> dict[str, float]:
        req: dict[str, float] = {}
        for key, spin in self._controls.items():
            cur = spin.value()
            orig = self._orig_values.get(key, cur)
            if abs(cur - orig) >= 1e-4:
                req[key] = cur
        return req

    def _update_diff_table(self) -> None:
        changes = self._collect_requested_changes()
        field_map = {f.key: f for f in self._fields}
        self.diff_table.setRowCount(len(changes))
        has_changes = bool(changes)
        self.diff_empty_lbl.setVisible(not has_changes)
        self.diff_table.setVisible(has_changes)
        for row, (key, after_val) in enumerate(changes.items()):
            f = field_map.get(key)
            orig_val = self._orig_values.get(key, after_val)
            delta = after_val - orig_val
            unit = f.units if f else ""
            label = f.label if f else key
            self.diff_table.setItem(row, 0, QTableWidgetItem(label))
            self.diff_table.setItem(row, 1, QTableWidgetItem(f"{orig_val:.1f}"))
            after_item = QTableWidgetItem(f"{after_val:.1f}")
            after_item.setForeground(Qt.GlobalColor.green)
            self.diff_table.setItem(row, 2, after_item)
            d_item = QTableWidgetItem(f"{delta:+.1f}")
            d_item.setForeground(Qt.GlobalColor.yellow if delta > 0 else Qt.GlobalColor.cyan)
            self.diff_table.setItem(row, 3, d_item)
            self.diff_table.setItem(row, 4, QTableWidgetItem(unit))
        self.diff_table.resizeRowsToContents()

        # OEM +20W safety warning
        if "power_max_w" in changes and "power_max_w" in self._orig_values:
            diff_max = changes["power_max_w"] - self._orig_values["power_max_w"]
            if diff_max > 20.0:
                set_banner_text(
                    self.oem_warn_banner,
                    tr("gui.editor.oem_warn_msg", diff=diff_max),
                    tr("gui.editor.oem_warn_title"),
                )
                self.oem_warn_banner.setVisible(True)
            else:
                self.oem_warn_banner.setVisible(False)
        else:
            self.oem_warn_banner.setVisible(False)

    def _on_reset(self) -> None:
        for key, orig in self._orig_values.items():
            spin = self._controls.get(key)
            if spin is not None:
                spin.blockSignals(True)
                spin.setValue(orig)
                spin.blockSignals(False)
        self._update_diff_table()
        self.status_message.emit(tr("gui.editor.status_reset"))

    def _build_modified_bytes(self) -> tuple[bytes, RomEditPlan | None]:
        if self._source_bytes is None:
            raise ValueError(tr("gui.editor.err_load_first"))
        changes = self._collect_requested_changes()
        if not changes:
            return self._source_bytes, None
        src_str = str(self._source_path) if self._source_path else ""
        return apply_edits(self._source_bytes, changes, source_path=src_str)

    def is_protected_save_path(self, out_path: Path) -> bool:
        """Return True if saving to ``out_path`` would overwrite a protected file or sidecar."""
        name_l = out_path.name.lower()
        sidecar_l = f"{out_path.name}.json".lower()
        return name_l in PROTECTED_FILENAMES or sidecar_l in PROTECTED_FILENAMES

    def save_rom_to_path(self, out_path: Path) -> tuple[bool, Path | None, str]:
        """Validate, write modified ROM and sidecar JSON to ``out_path``."""
        if self.is_protected_save_path(out_path):
            return (
                False,
                None,
                tr("gui.editor.err_protected", name=out_path.name),
            )
        modified, plan = self._build_modified_bytes()
        out_path.write_bytes(modified)
        sidecar_path = Path(f"{out_path}.json")
        if plan is not None:
            plan.output_path = str(out_path)
            write_sidecar_json(plan, sidecar_path)
        else:
            meta = {
                "schema_version": 1,
                "operation": "copy_unmodified",
                "source": str(self._source_path or ""),
                "output": str(out_path),
                "output_sha256": hashlib.sha256(modified).hexdigest(),
                "size": len(modified),
            }
            sidecar_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
        return True, sidecar_path, hashlib.sha256(modified).hexdigest()

    def _on_save_rom(self) -> None:
        try:
            self._build_modified_bytes()
        except Exception as exc:
            QMessageBox.critical(self, tr("gui.editor.err_validate_title"), str(exc))
            return

        default_name = "custom-edited.rom"
        if self._source_path is not None:
            stem = self._source_path.stem
            if not stem.endswith("-edited"):
                default_name = f"{stem}-edited.rom"
            else:
                default_name = f"{stem}-v2.rom"
        default_dir = self._source_path.parent if self._source_path else self.workspace_root
        out_str, _ = QFileDialog.getSaveFileName(
            self,
            tr("gui.editor.save_rom_title"),
            str(default_dir / default_name),
            tr("gui.common.rom_save_filter"),
        )
        if not out_str:
            return
        out_path = Path(out_str)
        if self.is_protected_save_path(out_path):
            QMessageBox.warning(
                self,
                tr("gui.editor.err_protected_title"),
                tr("gui.editor.err_protected", name=out_path.name),
            )
            return

        try:
            ok, sidecar_path, sha = self.save_rom_to_path(out_path)
        except OSError as exc:
            QMessageBox.critical(self, tr("gui.common.save_failed_title"), str(exc))
            return
        if not ok or sidecar_path is None:
            QMessageBox.warning(self, tr("gui.editor.err_protected_title"), sha)
            return

        self.status_message.emit(
            tr("gui.editor.status_saved", rom=out_path.name, json=sidecar_path.name)
        )
        QMessageBox.information(
            self,
            tr("gui.editor.save_ok_title"),
            tr("gui.editor.save_ok_msg", rom=out_path, json=sidecar_path, sha=sha),
        )

    def _on_send_to_apply(self) -> None:
        try:
            modified, plan = self._build_modified_bytes()
        except Exception as exc:
            QMessageBox.critical(self, tr("gui.editor.err_validate_title"), str(exc))
            return

        label = str(self._source_path) if self._source_path else "edited_buffer.rom"
        if plan is not None:
            base = self._source_path.name if self._source_path else "memory"
            label = tr("gui.editor.edited_suffix", name=base)
        meta: dict[str, Any] = {
            "source_path": str(self._source_path) if self._source_path else None,
            "source_sha256": hashlib.sha256(self._source_bytes).hexdigest() if self._source_bytes else None,
            "expected_power_min_w": self._controls["power_min_w"].value() if "power_min_w" in self._controls else None,
            "expected_power_default_w": self._controls["power_default_w"].value() if "power_default_w" in self._controls else None,
            "expected_power_max_w": self._controls["power_max_w"].value() if "power_max_w" in self._controls else None,
            "expected_notebook_base_tgp_w": self._controls["notebook_base_tgp_w"].value() if "notebook_base_tgp_w" in self._controls else None,
            "expected_max_temp_c": self._controls["max_operating_temp_c"].value() if "max_operating_temp_c" in self._controls else None,
            "plan": plan.to_dict() if plan is not None else None,
            "orig_power_default_w": self._orig_values.get("power_default_w"),
            "orig_power_max_w": self._orig_values.get("power_max_w"),
        }
        self.send_to_apply.emit(label, modified, meta)

    def _on_open_sidecar(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            tr("gui.editor.open_sidecar_title"),
            str(self.workspace_root),
            tr("gui.common.json_filter"),
        )
        if not path_str:
            return
        try:
            sc = load_sidecar_json(path_str)
        except Exception as exc:
            QMessageBox.critical(self, tr("gui.editor.sidecar_fail_title"), str(exc))
            return

        self._sidecar_data = sc
        self._sidecar_path = Path(path_str)
        self._sidecar_auto = False
        self._sidecar_error = None
        self._refresh_sidecar_label()
        affected = sc.get("affected_fields") or []
        summary_lines = [
            f"• {a.get('field')}: {a.get('before')} → {a.get('after')} {a.get('units', '')}"
            for a in affected[:10]
        ]
        if summary_lines:
            QMessageBox.information(
                self,
                tr("gui.editor.sidecar_summary_title"),
                f"{self._sidecar_path.name}\n\n" + "\n".join(summary_lines),
            )
