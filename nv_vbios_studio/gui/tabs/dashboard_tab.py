"""Tab 1: Dashboard & Backup (Active GPU, multi-GPU compatibility, registry binding, extraction vault)."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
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

from ...gpu_probe import get_battery_status
from ...i18n import load_setting, save_setting, tr
from ...models import GpuAdapterInfo
from ...reboot_manager import is_admin, relaunch_as_admin
from ...rom_chain import get_family_capabilities
from ...rom_extractor import (
    ExtractionResult,
    extract_via_nvapi,
    extract_via_nvflash,
    find_nvflash_executable,
    read_rom_metadata,
)
from ..theme import (
    COLORS,
    apply_badge_tone,
    extract_vbios_version,
    format_sha,
    install_wheel_guard,
    make_badge,
    make_banner,
    make_card,
    make_kpi_tile,
    make_kv_row,
    qt_escape_amp,
    read_rom_file_safe,
    set_banner_text,
    set_card_title,
    set_kpi_title,
    set_kv_key,
    short_reg_key,
)


class DashboardTab(QWidget):
    """Overview of active GPU hardware, generation compatibility, registry bindings, and backup vault."""

    rom_loaded = Signal(str, bytes)  # (path_str, raw_bytes)
    refresh_requested = Signal()
    status_message = Signal(str)
    gpu_selected = Signal(int)  # emitted with GPU index when user switches combo
    relaunch_succeeded = Signal()

    def __init__(
        self,
        workspace_root: Path,
        parent: QWidget | None = None,
        *,
        dry_run: bool = False,
        settings_path: Path | None = None,
    ) -> None:
        super().__init__(parent)
        self.workspace_root = workspace_root
        self.backups_dir = workspace_root / "backups"
        self.dry_run = dry_run
        self._settings_path = settings_path

        self._gpus: list[GpuAdapterInfo] = []
        self._selected_gpu_index: int = 0
        self._gpu: GpuAdapterInfo | None = None
        self._reg_status: dict[str, Any] = {}

        saved_nvflash = load_setting("nvflash_path", None, settings_path=self._settings_path)
        self._configured_nvflash_path: str | None = (
            str(saved_nvflash) if isinstance(saved_nvflash, str) and saved_nvflash.strip() else None
        )

        self._build_ui()
        self._refresh_nvflash_label()
        self.refresh_backup_vault()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        root = QVBoxLayout(content)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        # Warning banners (hidden until triggered)
        self.fast_startup_banner, self.fast_startup_banner_lbl = make_banner(
            tr("gui.dashboard.fs_banner_msg"),
            tone="warn",
            title=tr("gui.dashboard.fs_banner_title"),
        )
        self.fast_startup_banner.setVisible(False)
        root.addWidget(self.fast_startup_banner)

        self.stale_key_banner, self.stale_key_banner_lbl = make_banner(
            "",
            tone="info",
            title=tr("gui.dashboard.stale_banner_title"),
        )
        self.stale_key_banner.setVisible(False)
        root.addWidget(self.stale_key_banner)

        # Multi-GPU selector row (shown when >= 1 GPU detected)
        self.gpu_select_row = QWidget()
        sel_lay = QHBoxLayout(self.gpu_select_row)
        sel_lay.setContentsMargins(0, 0, 0, 0)
        sel_lay.setSpacing(10)
        self.gpu_select_lbl = QLabel(tr("gui.dashboard.gpu_select_lbl"))
        self.gpu_select_lbl.setStyleSheet("font-weight: 700; font-size: 12px;")
        sel_lay.addWidget(self.gpu_select_lbl)

        self.gpu_combo = QComboBox()
        self.gpu_combo.setMinimumWidth(360)
        install_wheel_guard(self.gpu_combo)
        self.gpu_combo.currentIndexChanged.connect(self._on_gpu_combo_changed)
        sel_lay.addWidget(self.gpu_combo, 1)
        sel_lay.addStretch(1)
        self.gpu_select_row.setVisible(False)
        root.addWidget(self.gpu_select_row)

        # Row 1: GPU Info + System Status
        top_grid = QGridLayout()
        top_grid.setSpacing(12)

        # Active GPU Card
        self.gpu_card, gpu_lay = make_card(tr("gui.dashboard.gpu_card"))
        gpu_hdr = QHBoxLayout()
        self.gpu_name_lbl = QLabel(tr("gui.dashboard.gpu_searching"))
        self.gpu_name_lbl.setStyleSheet("font-size: 15px; font-weight: 700;")
        gpu_hdr.addWidget(self.gpu_name_lbl)
        gpu_hdr.addStretch(1)
        self.driver_badge = make_badge(tr("gui.dashboard.driver_checking"), "muted")
        gpu_hdr.addWidget(self.driver_badge)
        gpu_lay.addLayout(gpu_hdr)

        self.pci_val = QLabel("-")
        self.pci_val.setObjectName("monoLabel")
        self.subsys_val = QLabel("-")
        self.subsys_val.setObjectName("monoLabel")
        self.vbios_val = QLabel("-")
        self.vbios_val.setObjectName("monoLabel")
        self.driver_val = QLabel("-")
        self.active_key_badge = make_badge(tr("gui.common.unknown"), "muted")
        self.active_key_full = QLabel("-")
        self.active_key_full.setObjectName("monoLabel")
        self.active_key_full.setWordWrap(True)
        self.active_key_full.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.stale_keys_val = QLabel(tr("gui.common.none"))
        self.stale_keys_val.setWordWrap(True)

        self.row_pci = make_kv_row(tr("gui.dashboard.kv_pci"), self.pci_val)
        self.row_subsys = make_kv_row(tr("gui.dashboard.kv_subsys"), self.subsys_val)
        self.row_vbios = make_kv_row(tr("gui.dashboard.kv_vbios"), self.vbios_val)
        self.row_driver = make_kv_row(tr("gui.dashboard.kv_driver"), self.driver_val)
        gpu_lay.addWidget(self.row_pci)
        gpu_lay.addWidget(self.row_subsys)
        gpu_lay.addWidget(self.row_vbios)
        gpu_lay.addWidget(self.row_driver)

        ak_row = QWidget()
        akh = QHBoxLayout(ak_row)
        akh.setContentsMargins(0, 0, 0, 0)
        akh.setSpacing(8)
        akh.addWidget(self.active_key_badge)
        akh.addWidget(self.active_key_full, 1)
        self.row_active_key = make_kv_row(tr("gui.dashboard.kv_active_key"), ak_row)
        self.row_stale_keys = make_kv_row(tr("gui.dashboard.kv_stale_keys"), self.stale_keys_val)
        gpu_lay.addWidget(self.row_active_key)
        gpu_lay.addWidget(self.row_stale_keys)
        gpu_lay.addStretch(1)
        top_grid.addWidget(self.gpu_card, 0, 0, 1, 2)

        # System Status Card
        self.sys_card, sys_lay = make_card(tr("gui.dashboard.sys_card"))
        self.override_badge = make_badge(tr("gui.window.hdr_override_init"), "muted")
        self.fw_badge = make_badge(tr("gui.dashboard.fw_preserved", state="absent"), "cyan")
        self.fw_detail = QLabel(tr("gui.dashboard.fw_detail"))
        self.fw_detail.setObjectName("mutedLabel")
        self.fw_detail.setStyleSheet(f"color: {COLORS['muted']}; font-size: 11px; margin-left: 138px;")
        self.fw_detail.setWordWrap(True)
        self.fast_badge = make_badge(tr("gui.common.checking"), "muted")
        self.admin_badge = make_badge(tr("gui.common.checking"), "muted")
        self.power_badge = make_badge(tr("gui.common.checking"), "muted")

        self.row_override = make_kv_row(tr("gui.dashboard.kv_override"), self.override_badge, compact=True)
        self.row_fw = make_kv_row(tr("gui.dashboard.kv_fw"), self.fw_badge, compact=True)
        self.row_fs = make_kv_row(tr("gui.dashboard.kv_fast_startup"), self.fast_badge, compact=True)
        self.row_admin = make_kv_row(tr("gui.dashboard.kv_admin"), self.admin_badge, compact=True)
        self.row_power = make_kv_row(tr("gui.dashboard.kv_power"), self.power_badge, compact=True)

        sys_lay.addWidget(self.row_override)
        sys_lay.addWidget(self.row_fw)
        sys_lay.addWidget(self.fw_detail)
        sys_lay.addWidget(self.row_fs)
        sys_lay.addWidget(self.row_admin)
        sys_lay.addWidget(self.row_power)

        btn_sys = QHBoxLayout()
        self.refresh_btn = QPushButton(qt_escape_amp(tr("gui.dashboard.refresh_btn")))
        self.refresh_btn.clicked.connect(self.refresh_requested.emit)
        btn_sys.addWidget(self.refresh_btn)

        self.elevate_btn = QPushButton(qt_escape_amp(tr("gui.dashboard.elevate_btn")))
        self.elevate_btn.setObjectName("warnButton")
        self.elevate_btn.clicked.connect(self._on_relaunch_admin)
        self.elevate_btn.setVisible(not is_admin())
        btn_sys.addWidget(self.elevate_btn)
        btn_sys.addStretch(1)
        sys_lay.addLayout(btn_sys)
        sys_lay.addStretch(1)
        top_grid.addWidget(self.sys_card, 0, 2)
        top_grid.setColumnStretch(0, 1)
        top_grid.setColumnStretch(1, 1)
        top_grid.setColumnStretch(2, 1)
        root.addLayout(top_grid)

        # Row 1.5: GPU Generation & Compatibility Card
        self.compat_card, compat_lay = make_card(tr("gui.dashboard.compat_card"))
        compat_row = QHBoxLayout()
        compat_row.setSpacing(16)

        self.compat_gen_badge = make_badge(tr("gui.common.unknown"), "muted")
        compat_row.addWidget(self.compat_gen_badge)

        self.compat_extract_lbl = QLabel(tr("gui.dashboard.compat_extract"))
        self.compat_extract_lbl.setObjectName("mutedLabel")
        self.compat_extract_badge = make_badge(tr("gui.common.unknown"), "muted")

        self.compat_inspect_lbl = QLabel(tr("gui.dashboard.compat_inspect"))
        self.compat_inspect_lbl.setObjectName("mutedLabel")
        self.compat_inspect_badge = make_badge(tr("gui.common.unknown"), "muted")

        self.compat_edit_lbl = QLabel(tr("gui.dashboard.compat_edit"))
        self.compat_edit_lbl.setObjectName("mutedLabel")
        self.compat_edit_badge = make_badge(tr("gui.common.unknown"), "muted")

        self.compat_load_lbl = QLabel(tr("gui.dashboard.compat_load"))
        self.compat_load_lbl.setObjectName("mutedLabel")
        self.compat_load_badge = make_badge(tr("gui.common.unknown"), "muted")

        for lbl, badge in (
            (self.compat_extract_lbl, self.compat_extract_badge),
            (self.compat_inspect_lbl, self.compat_inspect_badge),
            (self.compat_edit_lbl, self.compat_edit_badge),
            (self.compat_load_lbl, self.compat_load_badge),
        ):
            grp = QHBoxLayout()
            grp.setSpacing(6)
            grp.addWidget(lbl)
            grp.addWidget(badge)
            compat_row.addLayout(grp)

        compat_row.addStretch(1)
        compat_lay.addLayout(compat_row)
        root.addWidget(self.compat_card)

        # Row 2: Live Power Summary Strip
        pwr_strip = QHBoxLayout()
        pwr_strip.setSpacing(10)
        self.tile_def, self.kpi_def = make_kpi_tile(tr("gui.dashboard.kpi_default"), "-", "W")
        self.tile_min, self.kpi_min = make_kpi_tile(tr("gui.dashboard.kpi_min"), "-", "W")
        self.tile_max, self.kpi_max = make_kpi_tile(tr("gui.dashboard.kpi_max"), "-", "W")
        self.tile_enf, self.kpi_enf = make_kpi_tile(tr("gui.dashboard.kpi_enforced"), "-", "W")
        self.tile_tmp, self.kpi_tmp = make_kpi_tile(tr("gui.dashboard.kpi_temp"), "-", "°C")
        for tile in (self.tile_def, self.tile_min, self.tile_max, self.tile_enf, self.tile_tmp):
            pwr_strip.addWidget(tile, 1)
        root.addLayout(pwr_strip)

        # Row 3: Quick Actions & Extraction Bar
        self.act_card, act_lay = make_card(tr("gui.dashboard.act_card"))
        act_row = QHBoxLayout()
        act_row.setSpacing(10)

        self.extract_nvapi_btn = QPushButton(qt_escape_amp(tr("gui.dashboard.extract_nvapi_btn")))
        self.extract_nvapi_btn.setObjectName("primaryButton")
        self.extract_nvapi_btn.clicked.connect(self._on_extract_nvapi)
        self.extract_btn = self.extract_nvapi_btn  # backwards-compatible alias
        act_row.addWidget(self.extract_nvapi_btn)

        self.extract_spi_btn = QPushButton(qt_escape_amp(tr("gui.dashboard.extract_spi_btn")))
        self.extract_spi_btn.clicked.connect(self._on_extract_spi)
        act_row.addWidget(self.extract_spi_btn)

        self.open_rom_btn = QPushButton(qt_escape_amp(tr("gui.dashboard.open_rom_btn")))
        self.open_rom_btn.clicked.connect(self._on_open_rom_dialog)
        act_row.addWidget(self.open_rom_btn)

        self.open_orig_btn = QPushButton(qt_escape_amp(tr("gui.dashboard.open_orig_btn")))
        orig_path = self.workspace_root / "orig_backup.rom"
        self.open_orig_btn.setVisible(orig_path.is_file())
        self.open_orig_btn.clicked.connect(lambda: self._load_rom_path(orig_path))
        act_row.addWidget(self.open_orig_btn)

        act_row.addStretch(1)
        act_lay.addLayout(act_row)

        # Compact read-only nvflash64 configuration row
        nvf_row = QHBoxLayout()
        nvf_row.setSpacing(8)
        self.nvflash_lbl = QLabel(tr("gui.dashboard.nvflash_path_lbl"))
        self.nvflash_lbl.setObjectName("mutedLabel")
        nvf_row.addWidget(self.nvflash_lbl)

        self.nvflash_path_lbl = QLabel("")
        self.nvflash_path_lbl.setObjectName("monoLabel")
        self.nvflash_path_lbl.setWordWrap(True)
        self.nvflash_path_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        nvf_row.addWidget(self.nvflash_path_lbl, 1)

        self.nvflash_browse_btn = QPushButton(tr("gui.dashboard.nvflash_browse_btn"))
        self.nvflash_browse_btn.clicked.connect(self._on_browse_nvflash)
        nvf_row.addWidget(self.nvflash_browse_btn)
        act_lay.addLayout(nvf_row)

        self.note_lbl = QLabel(tr("gui.dashboard.extract_note"))
        self.note_lbl.setObjectName("mutedLabel")
        self.note_lbl.setWordWrap(True)
        act_lay.addWidget(self.note_lbl)
        root.addWidget(self.act_card)

        # Row 4: Immutable Backup Vault Table
        self.vault_card, vault_lay = make_card(tr("gui.dashboard.vault_card"))
        self.vault_table = QTableWidget(0, 6)
        self._apply_vault_headers()
        hdr = self.vault_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        self.vault_table.verticalHeader().setVisible(False)
        self.vault_table.verticalHeader().setMinimumSectionSize(38)
        self.vault_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.vault_table.setAlternatingRowColors(True)
        self.vault_table.setMinimumHeight(180)
        vault_lay.addWidget(self.vault_table)

        v_btn_row = QHBoxLayout()
        self.vault_refresh_btn = QPushButton(tr("gui.dashboard.vault_refresh_btn"))
        self.vault_refresh_btn.clicked.connect(self.refresh_backup_vault)
        v_btn_row.addWidget(self.vault_refresh_btn)
        v_btn_row.addStretch(1)
        vault_lay.addLayout(v_btn_row)
        root.addWidget(self.vault_card, 1)

        scroll.setWidget(content)
        outer.addWidget(scroll)
        self._apply_tooltips()

    def _apply_tooltips(self) -> None:
        self.gpu_combo.setToolTip(tr("tip.dash.gpu_select"))
        self.row_pci.setToolTip(tr("tip.dash.pci"))
        self.row_subsys.setToolTip(tr("tip.dash.subsys"))
        self.row_vbios.setToolTip(tr("tip.dash.vbios"))
        self.row_driver.setToolTip(tr("tip.dash.driver"))
        self.row_active_key.setToolTip(tr("tip.dash.active_key"))
        self.row_stale_keys.setToolTip(tr("tip.dash.stale_keys"))
        self.row_override.setToolTip(tr("tip.dash.override"))
        self.row_fw.setToolTip(tr("tip.dash.fw"))
        self.row_fs.setToolTip(tr("tip.dash.fast_startup"))
        self.row_admin.setToolTip(tr("tip.dash.admin"))
        self.row_power.setToolTip(tr("tip.dash.power"))
        self.refresh_btn.setToolTip(tr("tip.dash.refresh"))
        self.elevate_btn.setToolTip(tr("tip.dash.elevate"))
        self.compat_extract_lbl.setToolTip(tr("tip.dash.compat_extract"))
        self.compat_extract_badge.setToolTip(tr("tip.dash.compat_extract"))
        self.compat_inspect_lbl.setToolTip(tr("tip.dash.compat_inspect"))
        self.compat_inspect_badge.setToolTip(tr("tip.dash.compat_inspect"))
        self.compat_edit_lbl.setToolTip(tr("tip.dash.compat_edit"))
        self.compat_edit_badge.setToolTip(tr("tip.dash.compat_edit"))
        self.compat_load_lbl.setToolTip(tr("tip.dash.compat_load"))
        self.compat_load_badge.setToolTip(tr("tip.dash.compat_load"))
        self.tile_def.setToolTip(tr("tip.dash.kpi_default"))
        self.tile_min.setToolTip(tr("tip.dash.kpi_min"))
        self.tile_max.setToolTip(tr("tip.dash.kpi_max"))
        self.tile_enf.setToolTip(tr("tip.dash.kpi_enforced"))
        self.tile_tmp.setToolTip(tr("tip.dash.kpi_temp"))
        self.extract_nvapi_btn.setToolTip(tr("tip.dash.extract_nvapi"))
        self.extract_spi_btn.setToolTip(tr("tip.dash.extract_spi"))
        self.open_rom_btn.setToolTip(tr("tip.dash.open_rom"))
        self.nvflash_browse_btn.setToolTip(tr("tip.dash.nvflash"))
        self.nvflash_path_lbl.setToolTip(tr("tip.dash.nvflash"))
        self.vault_table.setToolTip(tr("tip.dash.vault"))

    def _apply_vault_headers(self) -> None:
        self.vault_table.setHorizontalHeaderLabels(
            [
                tr("gui.dashboard.col_kind"),
                tr("gui.dashboard.col_file"),
                tr("gui.dashboard.col_size"),
                tr("gui.dashboard.col_sha"),
                tr("gui.dashboard.col_ver"),
                tr("gui.dashboard.col_action"),
            ]
        )

    def _on_gpu_combo_changed(self, combo_idx: int) -> None:
        data = self.gpu_combo.itemData(combo_idx)
        if data is None:
            return
        gpu_idx = int(data)
        self._selected_gpu_index = gpu_idx
        self.gpu_selected.emit(gpu_idx)

    def set_gpus(self, gpus: list[GpuAdapterInfo], selected_index: int = 0) -> None:
        """Populate the multi-GPU selector combo box without emitting spurious signals."""
        self._gpus = list(gpus)
        self._selected_gpu_index = selected_index
        self.gpu_combo.blockSignals(True)
        self.gpu_combo.clear()
        match_row = 0
        for row, g in enumerate(self._gpus):
            self.gpu_combo.addItem(f"#{g.index} {g.name} ({g.pci_id_str})", g.index)
            if g.index == selected_index:
                match_row = row
        if self._gpus:
            self.gpu_combo.setCurrentIndex(match_row)
        self.gpu_combo.blockSignals(False)
        self.gpu_select_row.setVisible(len(self._gpus) >= 1)

    def _refresh_nvflash_label(self) -> Path | None:
        exe = find_nvflash_executable(
            configured_path=self._configured_nvflash_path,
            workspace_root=self.workspace_root,
        )
        if exe is not None:
            self.nvflash_path_lbl.setText(str(exe))
            self.nvflash_path_lbl.setStyleSheet(f"color: {COLORS['text']};")
        else:
            self.nvflash_path_lbl.setText(tr("gui.dashboard.nvflash_not_found"))
            self.nvflash_path_lbl.setStyleSheet(f"color: {COLORS['muted']};")
        return exe

    def _update_compat_card(self, gpu: GpuAdapterInfo | None) -> None:
        if gpu is None:
            unk = tr("gui.common.unknown")
            apply_badge_tone(self.compat_gen_badge, "muted", unk)
            apply_badge_tone(self.compat_extract_badge, "muted", unk)
            apply_badge_tone(self.compat_inspect_badge, "muted", unk)
            apply_badge_tone(self.compat_edit_badge, "muted", unk)
            apply_badge_tone(self.compat_load_badge, "muted", unk)
            return

        caps = get_family_capabilities(gpu.vendor_id, gpu.device_id)
        gen_label = getattr(caps, "generation_label", None) or caps.family
        gen_key = getattr(caps, "generation_key", None)
        if gen_key:
            tr_gen = tr(gen_key)
            if tr_gen != gen_key:
                gen_label = tr_gen

        if caps.flashless_load_tier == "verified":
            gen_tone = "green"
        elif caps.flashless_load_tier == "experimental_future":
            gen_tone = "amber"
        elif caps.flashless_load_tier == "blocked_datacenter":
            gen_tone = "red"
        else:
            gen_tone = "cyan"
        apply_badge_tone(self.compat_gen_badge, gen_tone, f"{caps.family} — {gen_label}")

        # 1. ROM Extract
        if caps.can_extract:
            apply_badge_tone(self.compat_extract_badge, "green", tr("gui.dashboard.compat_yes"))
        else:
            apply_badge_tone(self.compat_extract_badge, "red", tr("gui.dashboard.compat_no"))

        # 2. ROM Inspect
        if caps.can_inspect_rom:
            apply_badge_tone(self.compat_inspect_badge, "green", tr("gui.dashboard.compat_yes"))
        else:
            apply_badge_tone(self.compat_inspect_badge, "red", tr("gui.dashboard.compat_no"))

        # 3. Native Edit
        if caps.family == "GB20x":
            apply_badge_tone(self.compat_edit_badge, "green", tr("gui.dashboard.compat_yes"))
        else:
            apply_badge_tone(self.compat_edit_badge, "cyan", tr("gui.dashboard.compat_ro"))

        # 4. Flashless Load
        tier = caps.flashless_load_tier
        if tier == "verified":
            apply_badge_tone(self.compat_load_badge, "green", tr("gui.dashboard.compat_yes"))
        elif tier == "experimental_future":
            apply_badge_tone(self.compat_load_badge, "amber", tr("gui.dashboard.compat_exp"))
        elif tier == "blocked_datacenter":
            apply_badge_tone(self.compat_load_badge, "red", tr("gui.dashboard.compat_blocked"))
        else:
            apply_badge_tone(self.compat_load_badge, "muted", tr("gui.dashboard.compat_no"))

    def retranslate_ui(self) -> None:
        """Retranslate all static and dynamic Dashboard UI elements while preserving state."""
        set_banner_text(
            self.fast_startup_banner,
            tr("gui.dashboard.fs_banner_msg"),
            tr("gui.dashboard.fs_banner_title"),
        )
        set_banner_text(
            self.stale_key_banner,
            self.stale_key_banner_lbl.text(),
            tr("gui.dashboard.stale_banner_title"),
        )
        self.gpu_select_lbl.setText(tr("gui.dashboard.gpu_select_lbl"))

        set_card_title(self.gpu_card, tr("gui.dashboard.gpu_card"))
        set_kv_key(self.row_pci, tr("gui.dashboard.kv_pci"))
        set_kv_key(self.row_subsys, tr("gui.dashboard.kv_subsys"))
        set_kv_key(self.row_vbios, tr("gui.dashboard.kv_vbios"))
        set_kv_key(self.row_driver, tr("gui.dashboard.kv_driver"))
        set_kv_key(self.row_active_key, tr("gui.dashboard.kv_active_key"))
        set_kv_key(self.row_stale_keys, tr("gui.dashboard.kv_stale_keys"))

        set_card_title(self.sys_card, tr("gui.dashboard.sys_card"))
        set_kv_key(self.row_override, tr("gui.dashboard.kv_override"))
        set_kv_key(self.row_fw, tr("gui.dashboard.kv_fw"))
        self.fw_detail.setText(tr("gui.dashboard.fw_detail"))
        set_kv_key(self.row_fs, tr("gui.dashboard.kv_fast_startup"))
        set_kv_key(self.row_admin, tr("gui.dashboard.kv_admin"))
        set_kv_key(self.row_power, tr("gui.dashboard.kv_power"))
        self.refresh_btn.setText(qt_escape_amp(tr("gui.dashboard.refresh_btn")))
        self.elevate_btn.setText(qt_escape_amp(tr("gui.dashboard.elevate_btn")))

        set_card_title(self.compat_card, tr("gui.dashboard.compat_card"))
        self.compat_extract_lbl.setText(tr("gui.dashboard.compat_extract"))
        self.compat_inspect_lbl.setText(tr("gui.dashboard.compat_inspect"))
        self.compat_edit_lbl.setText(tr("gui.dashboard.compat_edit"))
        self.compat_load_lbl.setText(tr("gui.dashboard.compat_load"))

        set_kpi_title(self.tile_def, tr("gui.dashboard.kpi_default"))
        set_kpi_title(self.tile_min, tr("gui.dashboard.kpi_min"))
        set_kpi_title(self.tile_max, tr("gui.dashboard.kpi_max"))
        set_kpi_title(self.tile_enf, tr("gui.dashboard.kpi_enforced"))
        set_kpi_title(self.tile_tmp, tr("gui.dashboard.kpi_temp"))

        set_card_title(self.act_card, tr("gui.dashboard.act_card"))
        self.extract_nvapi_btn.setText(qt_escape_amp(tr("gui.dashboard.extract_nvapi_btn")))
        self.extract_spi_btn.setText(qt_escape_amp(tr("gui.dashboard.extract_spi_btn")))
        self.open_rom_btn.setText(qt_escape_amp(tr("gui.dashboard.open_rom_btn")))
        self.open_orig_btn.setText(qt_escape_amp(tr("gui.dashboard.open_orig_btn")))
        self.nvflash_lbl.setText(tr("gui.dashboard.nvflash_path_lbl"))
        self.nvflash_browse_btn.setText(qt_escape_amp(tr("gui.dashboard.nvflash_browse_btn")))
        self._refresh_nvflash_label()
        self.note_lbl.setText(tr("gui.dashboard.extract_note"))

        set_card_title(self.vault_card, tr("gui.dashboard.vault_card"))
        self._apply_vault_headers()
        self.vault_refresh_btn.setText(qt_escape_amp(tr("gui.dashboard.vault_refresh_btn")))

        self.update_state(self._gpu, self._reg_status)
        self.refresh_backup_vault()
        self._apply_tooltips()

    def update_state(self, gpu: GpuAdapterInfo | None, reg_status: dict[str, Any] | None) -> None:
        self._gpu = gpu
        self._reg_status = reg_status or {}
        self._update_compat_card(gpu)

        if gpu is None:
            self.gpu_name_lbl.setText(tr("gui.dashboard.gpu_not_found"))
            apply_badge_tone(self.driver_badge, "red", tr("gui.common.undetected"))
            self.pci_val.setText("-")
            self.subsys_val.setText("-")
            self.vbios_val.setText("-")
            self.driver_val.setText("-")
            apply_badge_tone(self.active_key_badge, "red", tr("gui.common.unknown"))
            self.active_key_full.setText("-")
            self.stale_keys_val.setText("-")
            self.fast_startup_banner.setVisible(False)
            self.stale_key_banner.setVisible(False)
            apply_badge_tone(self.override_badge, "muted", tr("gui.common.unknown"))
            apply_badge_tone(self.fw_badge, "muted", tr("gui.common.unavailable"))
            apply_badge_tone(self.fast_badge, "muted", tr("gui.common.unavailable"))
            apply_badge_tone(self.admin_badge, "muted", tr("gui.common.unavailable"))
            self.kpi_def.setText("-")
            self.kpi_min.setText("-")
            self.kpi_max.setText("-")
            self.kpi_enf.setText("-")
            self.kpi_tmp.setText("-")
            return

        self.gpu_name_lbl.setText(gpu.name)
        if gpu.driver_supported:
            apply_badge_tone(
                self.driver_badge,
                "green",
                tr("gui.dashboard.driver_supported", ver=gpu.driver_version),
            )
        else:
            apply_badge_tone(
                self.driver_badge,
                "red",
                tr(
                    "gui.dashboard.driver_unsupported",
                    ver=gpu.driver_version or tr("gui.common.unknown"),
                ),
            )

        fam_txt = gpu.family or tr("gui.common.unclassified")
        self.pci_val.setText(f"{gpu.pci_id_str}  |  Bus {gpu.pci_bus_id or '-'}  |  {fam_txt}")
        self.subsys_val.setText(
            f"0x{gpu.subsystem_id:08X}" if gpu.subsystem_id is not None else tr("gui.common.na")
        )
        self.vbios_val.setText(gpu.vbios_version or tr("gui.common.na"))
        self.driver_val.setText(f"{gpu.driver_version}  (PnP: {gpu.pnp_status}, Problem={gpu.pnp_problem_code})")

        if gpu.driver_key_subpath:
            apply_badge_tone(
                self.active_key_badge,
                "green",
                tr("gui.dashboard.active_key_pill", reg_key=short_reg_key(gpu.driver_key_subpath)),
            )
            self.active_key_full.setText(f"HKLM\\{gpu.driver_key_subpath}")
        else:
            apply_badge_tone(self.active_key_badge, "red", tr("gui.dashboard.active_key_missing"))
            self.active_key_full.setText(tr("gui.dashboard.active_key_fail"))

        if gpu.stale_driver_keys:
            short_list = [short_reg_key(k) for k in gpu.stale_driver_keys]
            self.stale_keys_val.setText(
                ", ".join(tr("gui.dashboard.stale_item", reg_key=s) for s in short_list)
            )
            self.stale_keys_val.setStyleSheet(f"color: {COLORS['amber']}; font-weight: 600;")
            lines = "\n".join(tr("gui.dashboard.stale_banner_line", reg_key=k) for k in gpu.stale_driver_keys)
            set_banner_text(
                self.stale_key_banner,
                tr("gui.dashboard.stale_banner_body", lines=lines, active=gpu.driver_key_subpath),
                tr("gui.dashboard.stale_banner_title"),
            )
            self.stale_key_banner.setVisible(True)
        else:
            self.stale_keys_val.setText(tr("gui.dashboard.stale_none"))
            self.stale_keys_val.setStyleSheet(f"color: {COLORS['muted']};")
            self.stale_key_banner.setVisible(False)

        # Override status
        if self._reg_status.get("vbios_present"):
            sz = self._reg_status.get("vbios_size") or 0
            apply_badge_tone(self.override_badge, "green", tr("gui.dashboard.override_on", size=sz))
        else:
            apply_badge_tone(self.override_badge, "muted", tr("gui.dashboard.override_off"))

        fw_state = self._reg_status.get("enable_gpu_firmware", "absent")
        fw_display = tr("gui.common.none") if fw_state == "absent" else str(fw_state)
        apply_badge_tone(self.fw_badge, "cyan", tr("gui.dashboard.fw_preserved", state=fw_display))

        # Fast startup
        if gpu.fast_startup_enabled is True:
            apply_badge_tone(self.fast_badge, "amber", tr("gui.dashboard.fs_on"))
            self.fast_startup_banner.setVisible(True)
        elif gpu.fast_startup_enabled is False:
            apply_badge_tone(self.fast_badge, "green", tr("gui.dashboard.fs_off"))
            self.fast_startup_banner.setVisible(False)
        else:
            apply_badge_tone(self.fast_badge, "muted", tr("gui.common.unavailable"))
            self.fast_startup_banner.setVisible(False)

        # Admin status
        if gpu.is_admin:
            apply_badge_tone(self.admin_badge, "green", tr("gui.dashboard.admin_yes"))
            self.elevate_btn.setVisible(False)
        else:
            apply_badge_tone(self.admin_badge, "amber", tr("gui.dashboard.admin_no"))
            self.elevate_btn.setVisible(True)

        # AC / Battery power status
        self._refresh_power_badge()

        # Live power strip
        na = tr("gui.common.na")
        self.kpi_def.setText(f"{gpu.power_default_limit_w:.1f}" if gpu.power_default_limit_w is not None else na)
        self.kpi_min.setText(f"{gpu.power_min_limit_w:.1f}" if gpu.power_min_limit_w is not None else na)
        self.kpi_max.setText(f"{gpu.power_max_limit_w:.1f}" if gpu.power_max_limit_w is not None else na)
        self.kpi_enf.setText(f"{gpu.power_enforced_limit_w:.1f}" if gpu.power_enforced_limit_w is not None else na)
        self.kpi_tmp.setText(f"{gpu.temperature_c:.0f}" if gpu.temperature_c is not None else na)

    def refresh_backup_vault(self) -> None:
        entries: list[tuple[str, str, Path, str | None, dict[str, Any] | None]] = []
        # Reference workspace originals (read-only)
        for name, kind_code, label_key in (
            ("orig_backup.rom", "orig", "gui.dashboard.kind_orig"),
            ("orig_backup-edited.rom", "edited", "gui.dashboard.kind_edited"),
        ):
            p = self.workspace_root / name
            if p.is_file():
                entries.append((kind_code, tr(label_key), p, None, None))

        # Backups directory
        if self.backups_dir.is_dir():
            for p in sorted(self.backups_dir.glob("*.rom"), key=lambda x: x.stat().st_mtime, reverse=True):
                meta = read_rom_metadata(p)
                tip: str | None = None
                if isinstance(meta, dict):
                    method = str(meta.get("method") or "").lower()
                    chain_complete = meta.get("chain_complete")
                    if method == "nvflash":
                        kind_code = "spi"
                        kind_label = tr("gui.dashboard.kind_spi")
                    elif chain_complete is False or meta.get("truncation_warning"):
                        kind_code = "nvapi_partial"
                        kind_label = tr("gui.dashboard.kind_nvapi_partial")
                        tip = str(meta.get("truncation_warning") or tr("gui.dashboard.partial_tip"))
                    else:
                        kind_code = "nvapi"
                        kind_label = tr("gui.dashboard.kind_nvapi")
                else:
                    lower_name = p.name.lower()
                    if lower_name.startswith(("spi_", "nvflash_")):
                        kind_code = "spi"
                        kind_label = tr("gui.dashboard.kind_spi")
                    else:
                        kind_code = "nvapi"
                        kind_label = tr("gui.dashboard.kind_nvapi")
                entries.append((kind_code, kind_label, p, tip, meta))

        self.vault_table.setRowCount(len(entries))
        tone_map = {
            "orig": "green",
            "edited": "amber",
            "spi": "green",
            "nvapi": "cyan",
            "nvapi_partial": "amber",
        }
        for row, (kind_code, kind, path, tip, meta) in enumerate(entries):
            try:
                raw = path.read_bytes()
                sha = hashlib.sha256(raw).hexdigest()
                meta_ver = meta.get("vbios_version") if isinstance(meta, dict) else None
                ver = (str(meta_ver) if meta_ver else extract_vbios_version(raw)) or "-"
                size = len(raw)
            except OSError:
                sha = "-"
                ver = "-"
                size = 0

            kind_badge = make_badge(kind, tone_map.get(kind_code, "cyan"))
            if tip:
                kind_badge.setToolTip(tip)
            kw = QWidget()
            kl = QHBoxLayout(kw)
            kl.setContentsMargins(6, 2, 6, 2)
            kl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            kl.addWidget(kind_badge)
            self.vault_table.setCellWidget(row, 0, kw)

            self.vault_table.setItem(row, 1, QTableWidgetItem(path.name))
            sz_item = QTableWidgetItem(f"{size:,}")
            sz_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.vault_table.setItem(row, 2, sz_item)
            self.vault_table.setItem(row, 3, QTableWidgetItem(format_sha(sha, 16)))

            ver_item = QTableWidgetItem(ver)
            if (
                self._gpu
                and self._gpu.vbios_version
                and ver != "-"
                and ver.lower() != self._gpu.vbios_version.lower()
            ):
                ver_item.setForeground(Qt.GlobalColor.yellow)
                ver_item.setToolTip(tr("gui.dashboard.ver_mismatch_tip", live=self._gpu.vbios_version))
            self.vault_table.setItem(row, 4, ver_item)

            open_btn = QPushButton(tr("gui.common.load"))
            open_btn.setProperty("romPath", str(path))
            open_btn.clicked.connect(lambda _=False, p=path: self._load_rom_path(p))
            bw = QWidget()
            bl = QHBoxLayout(bw)
            bl.setContentsMargins(6, 2, 6, 2)
            bl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            bl.addWidget(open_btn)
            self.vault_table.setCellWidget(row, 5, bw)

        self.vault_table.resizeRowsToContents()

    def _handle_extraction_result(self, result: ExtractionResult) -> None:
        if not result.ok or result.output_path is None:
            QMessageBox.critical(
                self,
                tr("gui.dashboard.extract_fail_title"),
                result.message or tr("gui.dashboard.extract_fail_title"),
            )
            return

        out_path = Path(result.output_path)
        sha = result.sha256 or ""
        ver = result.vbios_version or tr("gui.common.unknown")
        self.refresh_backup_vault()
        self.status_message.emit(
            tr("gui.dashboard.status_backup_ok", name=out_path.name, size=result.size, sha=sha[:12])
        )
        msg = tr("gui.dashboard.backup_saved_msg", path=out_path, size=result.size, ver=ver, sha=sha)
        if result.truncation_warning:
            msg = f"{msg}\n\n{result.truncation_warning}"
        QMessageBox.information(self, tr("gui.dashboard.backup_saved_title"), msg)

    def _on_extract_nvapi(self) -> None:
        if self._gpu is None:
            QMessageBox.warning(
                self,
                tr("gui.dashboard.extract_fail_title"),
                tr("cli.extract_no_gpu", index=self._selected_gpu_index),
            )
            return
        result = extract_via_nvapi(self._gpu, self.backups_dir)
        self._handle_extraction_result(result)

    def _on_extract_spi(self) -> None:
        if self._gpu is None:
            QMessageBox.warning(
                self,
                tr("gui.dashboard.extract_fail_title"),
                tr("cli.extract_no_gpu", index=self._selected_gpu_index),
            )
            return
        exe = self._refresh_nvflash_label()
        if exe is None:
            QMessageBox.warning(
                self,
                tr("gui.dashboard.extract_fail_title"),
                tr("extract.nvflash_missing"),
            )
            return
        result = extract_via_nvflash(self._gpu, self.backups_dir, exe)
        self._handle_extraction_result(result)

    def _on_browse_nvflash(self) -> None:
        start_dir = (
            str(Path(self._configured_nvflash_path).parent)
            if self._configured_nvflash_path
            else str(self.workspace_root)
        )
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            tr("gui.dashboard.nvflash_browse_title"),
            start_dir,
            tr("gui.dashboard.nvflash_filter"),
        )
        if not path_str:
            return
        self._configured_nvflash_path = path_str
        persist = (not self.dry_run) or (self._settings_path is not None)
        if persist:
            save_setting("nvflash_path", path_str, settings_path=self._settings_path)
        self._refresh_nvflash_label()
        self.status_message.emit(tr("gui.dashboard.nvflash_saved", path=path_str))

    def _on_open_rom_dialog(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            tr("gui.dashboard.open_rom_title"),
            str(self.workspace_root),
            tr("gui.common.rom_filter"),
        )
        if path_str:
            self._load_rom_path(Path(path_str))

    def _refresh_power_badge(self) -> None:
        batt = get_battery_status()
        if not batt.get("present"):
            apply_badge_tone(self.power_badge, "green", tr("gui.common.power_desktop"))
        elif batt.get("power_plugged") is True:
            apply_badge_tone(self.power_badge, "green", tr("gui.common.power_ac"))
        else:
            pct = float(batt.get("percent") or 0.0)
            if pct < 20.0:
                apply_badge_tone(self.power_badge, "red", tr("gui.common.power_battery_low", pct=pct))
            else:
                apply_badge_tone(self.power_badge, "amber", tr("gui.common.power_battery", pct=pct))

    def set_flash_busy(self, busy: bool) -> None:
        self.gpu_combo.setEnabled(not busy)
        self.extract_nvapi_btn.setEnabled(not busy)
        self.extract_spi_btn.setEnabled(not busy)
        self.refresh_btn.setEnabled(not busy)

    def _load_rom_path(self, path: Path) -> None:
        if not path.is_file():
            QMessageBox.warning(
                self,
                tr("gui.common.file_not_found_title"),
                tr("gui.common.file_not_found_msg", path=path),
            )
            return
        raw, err = read_rom_file_safe(path)
        if raw is None:
            QMessageBox.critical(self, tr("gui.common.read_failed_title"), err or str(path))
            return
        self.rom_loaded.emit(str(path), raw)
        self.status_message.emit(tr("gui.dashboard.status_rom_loaded", name=path.name, size=len(raw)))

    def _on_relaunch_admin(self) -> None:
        ok = relaunch_as_admin()
        if ok:
            self.status_message.emit(tr("gui.dashboard.status_elevated"))
            self.relaunch_succeeded.emit()
        else:
            QMessageBox.warning(
                self,
                tr("gui.dashboard.elevate_cancel_title"),
                tr("gui.dashboard.elevate_cancel_msg"),
            )
