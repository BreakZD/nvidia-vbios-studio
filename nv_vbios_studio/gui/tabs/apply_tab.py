"""Tab 3: Safe Apply & Rollback (7-point pre-flight checks, emergency recovery files, flashless registry load/unload)."""

from __future__ import annotations

import datetime as dt
import hashlib
import os
import subprocess
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QObject, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...diagnostics import (
    RunOnceBackend,
    save_pending_verification,
)
from ...flash_manager import (
    SpiFlashResult,
    build_nvflash_official_command,
    detect_gpu_locking_processes,
    execute_official_spi_flash,
)
from ...gb20x_editor import verify_integrity
from ...gpu_probe import get_battery_status, get_boot_time, is_admin
from ...i18n import tr
from ...models import GpuAdapterInfo, PendingVerification, PreFlightCheck
from ...nvapi_bridge import unload_nvapi
from ...paths import build_self_launch_command
from ...registry_loader import VbiosRegistryLoader, generate_emergency_recovery
from ...rom_chain import (
    Chain,
    PayloadError,
    classify_family,
    extract_chain,
    get_family_capabilities,
    inspect_rom_universal,
)
from ...rom_extractor import find_nvflash_executable
from ...rom_signature import SignatureAnalysis, analyze_rom_signature
from ..dialogs import (
    ApplyConfirmationDialog,
    RebootCountdownDialog,
    SpiFlashConfirmationDialog,
    UnloadConfirmationDialog,
)
from ..theme import (
    COLORS,
    apply_badge_tone,
    extract_vbios_version,
    format_subsys_id,
    make_badge,
    make_banner,
    make_card,
    make_kv_row,
    qt_escape_amp,
    read_rom_file_safe,
    set_banner_text,
    set_card_title,
    set_kv_key,
    short_reg_key,
)


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).astimezone().isoformat(timespec="seconds")


class _SpiFlashWorker(QObject):
    """Background worker streaming official nvflash64 SPI flash output safely off the GUI thread."""

    log_line = Signal(str)
    finished = Signal(object)

    def __init__(
        self,
        *,
        gpu: GpuAdapterInfo,
        rom_path: Path,
        rom_bytes: bytes,
        signature: SignatureAnalysis,
        nvflash_exe: Path,
        backups_dir: Path,
        state_dir: Path,
        runonce_backend: RunOnceBackend,
        runonce_cmd: str,
        dry_run: bool,
        allow_subsys_override: bool = False,
    ) -> None:
        super().__init__()
        self._gpu = gpu
        self._rom_path = rom_path
        self._rom_bytes = rom_bytes
        self._signature = signature
        self._nvflash_exe = nvflash_exe
        self._backups_dir = backups_dir
        self._state_dir = state_dir
        self._runonce_backend = runonce_backend
        self._runonce_cmd = runonce_cmd
        self._dry_run = dry_run
        self._allow_subsys_override = allow_subsys_override

    def run(self) -> None:
        try:
            result = execute_official_spi_flash(
                self._gpu,
                self._rom_path,
                self._rom_bytes,
                self._signature,
                self._nvflash_exe,
                backups_dir=self._backups_dir,
                state_dir=self._state_dir,
                runonce_backend=self._runonce_backend,
                runonce_cmd=self._runonce_cmd,
                dry_run=self._dry_run,
                allow_subsys_override=self._allow_subsys_override,
                line_callback=self.log_line.emit,
            )
        except Exception as exc:
            result = SpiFlashResult(
                ok=False,
                dry_run=self._dry_run,
                error_code="unexpected_error",
                summary=str(exc),
                log_path=None,
                backup_path=None,
                recovery=None,
                needs_reboot=False,
                output_lines=[str(exc)],
                pending_state_path=None,
                runonce_registered=False,
            )
        self.finished.emit(result)


class ApplyTab(QWidget):
    """Flashless VBIOS registry override staging, official SPI flash mode, pre-flight validation & rollback."""

    state_changed = Signal()
    status_message = Signal(str)
    quiesce_gpu_requested = Signal()
    resume_gpu_requested = Signal()

    _PREFLIGHT_TITLE_KEYS = (
        "gui.apply.pf1_title",
        "gui.apply.pf2_title",
        "gui.apply.pf3_title",
        "gui.apply.pf4_title",
        "gui.apply.pf5_title",
        "gui.apply.pf6_title",
        "gui.apply.pf7_title",
    )

    def __init__(
        self,
        workspace_root: Path,
        *,
        loader: VbiosRegistryLoader,
        runonce: RunOnceBackend,
        dry_run: bool = False,
        nvflash_path_getter: Callable[[], Path | None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.workspace_root = workspace_root
        self.backups_dir = workspace_root / "backups"
        self.recovery_dir = workspace_root / "recovery"
        self.state_dir = workspace_root / "state"
        self.pending_path = self.state_dir / "pending_verification.json"
        self.expected_chain_path = self.state_dir / "expected_chain.bin"
        self.loader = loader
        self.runonce = runonce
        self.dry_run = dry_run
        self._nvflash_path_getter = nvflash_path_getter

        self._gpu: GpuAdapterInfo | None = None
        self._reg_status: dict[str, Any] = {}
        self._rom_label: str = ""
        self._rom_bytes: bytes | None = None
        self._rom_meta: dict[str, Any] = {}
        self._chain: Chain | None = None
        self._chain_error: str | None = None
        self._signature: SignatureAnalysis | None = None
        self._target_family: str | None = None
        self._target_gen_label: str | None = None
        self._preflight_results: list[PreFlightCheck] = []
        self._preflight_widgets: list[tuple[QLabel, QLabel, QLabel]] = []
        self._dry_run_banner = None
        self._flash_thread: QThread | None = None
        self._flash_worker: _SpiFlashWorker | None = None
        self._flash_in_flight: bool = False
        self._flash_auto_reboot: bool = True
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        root = QVBoxLayout(content)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        if self.dry_run:
            self._dry_run_banner, _ = make_banner(
                tr("gui.apply.dry_run_msg"),
                tone="info",
                title=tr("gui.apply.dry_run_title"),
                compact=True,
            )
            root.addWidget(self._dry_run_banner)

        # Balanced symmetric 2-column upper layout
        upper_cols = QHBoxLayout()
        upper_cols.setSpacing(12)
        left_col = QVBoxLayout()
        left_col.setSpacing(10)
        right_col = QVBoxLayout()
        right_col.setSpacing(10)

        # Target ROM & Extracted Chain Card
        self.tgt_card, tgt_lay = make_card(tr("gui.apply.target_card"), compact=True)
        top_btn = QHBoxLayout()
        self.pick_rom_btn = QPushButton(qt_escape_amp(tr("gui.apply.pick_rom_btn")))
        self.pick_rom_btn.clicked.connect(self._on_pick_rom)
        top_btn.addWidget(self.pick_rom_btn)

        edited = self.workspace_root / "orig_backup-edited.rom"
        self.pick_edited_btn = QPushButton(qt_escape_amp(tr("gui.apply.pick_edited_btn")))
        self.pick_edited_btn.setVisible(edited.is_file())
        self.pick_edited_btn.clicked.connect(lambda: self._load_rom_path(edited))
        top_btn.addWidget(self.pick_edited_btn)
        top_btn.addStretch(1)
        tgt_lay.addLayout(top_btn)

        self.target_file_lbl = QLabel(tr("gui.apply.no_target"))
        self.target_file_lbl.setObjectName("monoLabel")
        self.target_file_lbl.setWordWrap(True)
        self.target_file_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.target_ver_lbl = QLabel("-")
        self.target_ver_lbl.setObjectName("monoLabel")
        self.target_ver_lbl.setWordWrap(True)
        self.target_ver_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.chain_range_lbl = QLabel("-")
        self.chain_range_lbl.setObjectName("monoLabel")
        self.chain_range_lbl.setWordWrap(True)
        self.chain_range_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.chain_sha_lbl = QLabel("-")
        self.chain_sha_lbl.setObjectName("monoLabel")
        self.chain_sha_lbl.setWordWrap(True)
        self.chain_sha_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.fw_policy_lbl = QLabel(tr("gui.apply.fw_policy_text"))
        self.fw_policy_lbl.setStyleSheet(f"color: {COLORS['accent']}; font-size: 11px; font-weight: 600;")
        self.fw_policy_lbl.setWordWrap(True)

        self.row_target = make_kv_row(tr("gui.apply.kv_target"), self.target_file_lbl, key_width=116, compact=True)
        self.row_ver = make_kv_row(tr("gui.apply.kv_ver"), self.target_ver_lbl, key_width=116, compact=True)
        self.row_chain = make_kv_row(tr("gui.apply.kv_chain"), self.chain_range_lbl, key_width=116, compact=True)
        self.row_sha = make_kv_row(tr("gui.apply.kv_sha"), self.chain_sha_lbl, key_width=116, compact=True)
        self.row_fw_policy = make_kv_row(tr("gui.apply.kv_fw_policy"), self.fw_policy_lbl, key_width=116, compact=True)
        tgt_lay.addWidget(self.row_target)
        tgt_lay.addWidget(self.row_ver)
        tgt_lay.addWidget(self.row_chain)
        tgt_lay.addWidget(self.row_sha)
        tgt_lay.addWidget(self.row_fw_policy)

        self.future_optin_chk = QCheckBox(qt_escape_amp(tr("gui.apply.future_optin_chk")))
        self.future_optin_chk.setStyleSheet(f"color: {COLORS['amber']}; font-weight: 600;")
        self.future_optin_chk.setVisible(False)
        self.future_optin_chk.toggled.connect(self._on_future_optin_toggled)
        tgt_lay.addWidget(self.future_optin_chk)

        left_col.addWidget(self.tgt_card)

        # ROM Signature & Integrity Analysis Card (clean multi-row layout)
        self.sig_card, sig_lay = make_card(tr("gui.apply.sig_card"), compact=True)
        sig_top = QHBoxLayout()
        sig_top.setSpacing(8)
        self.sig_status_badge = make_badge(tr("gui.common.waiting"), "muted")
        sig_top.addWidget(self.sig_status_badge, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        sig_top.addStretch(1)

        self.sig_verify_btn = QPushButton(qt_escape_amp(tr("gui.apply.sig_verify_btn")))
        self.sig_verify_btn.clicked.connect(self._on_verify_signature_with_nvflash)
        sig_top.addWidget(self.sig_verify_btn)
        sig_lay.addLayout(sig_top)

        sig_rec_row = QHBoxLayout()
        sig_rec_row.setSpacing(8)
        self.sig_mode_lbl = QLabel(tr("gui.apply.sig_mode_lbl"))
        self.sig_mode_lbl.setObjectName("mutedLabel")
        self.sig_mode_lbl.setStyleSheet(f"color: {COLORS['muted']}; font-size: 11px;")
        sig_rec_row.addWidget(self.sig_mode_lbl, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)

        self.sig_rec_lbl = QLabel("-")
        self.sig_rec_lbl.setStyleSheet("font-weight: 700; font-size: 12px;")
        self.sig_rec_lbl.setWordWrap(True)
        sig_rec_row.addWidget(self.sig_rec_lbl, 1, Qt.AlignmentFlag.AlignTop)
        sig_lay.addLayout(sig_rec_row)

        self.sig_reasons_lbl = QLabel("-")
        self.sig_reasons_lbl.setObjectName("mutedLabel")
        self.sig_reasons_lbl.setStyleSheet(f"color: {COLORS['muted']}; font-size: 11px;")
        self.sig_reasons_lbl.setWordWrap(True)
        self.sig_reasons_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        sig_lay.addWidget(self.sig_reasons_lbl)

        self.sig_nvflash_summary_lbl = QLabel("")
        self.sig_nvflash_summary_lbl.setObjectName("monoLabel")
        self.sig_nvflash_summary_lbl.setWordWrap(True)
        self.sig_nvflash_summary_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.sig_nvflash_summary_lbl.setVisible(False)
        sig_lay.addWidget(self.sig_nvflash_summary_lbl)
        sig_lay.addStretch(1)
        left_col.addWidget(self.sig_card, 1)

        # Apply Mode Selector Card
        self.mode_card, mode_lay = make_card(tr("gui.apply.mode_card"), compact=True)
        mode_lay.setSpacing(6)
        self.mode_group = QButtonGroup(self)
        self.mode_flashless_radio = QRadioButton(qt_escape_amp(tr("gui.apply.mode_flashless")))
        self.mode_flashless_radio.setChecked(True)
        self.mode_spi_radio = QRadioButton(qt_escape_amp(tr("gui.apply.mode_spi")))
        self.mode_spi_radio.setEnabled(False)
        self.mode_group.addButton(self.mode_flashless_radio, 0)
        self.mode_group.addButton(self.mode_spi_radio, 1)
        self.mode_flashless_radio.toggled.connect(self._on_apply_mode_changed)
        self.mode_spi_radio.toggled.connect(self._on_apply_mode_changed)
        mode_lay.addWidget(self.mode_flashless_radio)
        mode_lay.addWidget(self.mode_spi_radio)

        # Indented official -6 Subsystem ID override opt-in directly under SPI radio
        subsys_wrap = QWidget()
        subsys_lay = QVBoxLayout(subsys_wrap)
        subsys_lay.setContentsMargins(24, 0, 0, 0)
        subsys_lay.setSpacing(3)
        self.spi_subsys_override_chk = QCheckBox(
            qt_escape_amp(tr("gui.apply.spi_subsys_override_chk"))
        )
        self.spi_subsys_override_chk.setEnabled(False)
        self.spi_subsys_override_chk.setStyleSheet("font-size: 11px;")
        self.spi_subsys_override_chk.toggled.connect(self._update_action_buttons)
        subsys_lay.addWidget(self.spi_subsys_override_chk)

        self.spi_subsys_hint_lbl = QLabel("")
        self.spi_subsys_hint_lbl.setStyleSheet(f"color: {COLORS['amber']}; font-size: 11px;")
        self.spi_subsys_hint_lbl.setWordWrap(True)
        self.spi_subsys_hint_lbl.setVisible(False)
        subsys_lay.addWidget(self.spi_subsys_hint_lbl)
        mode_lay.addWidget(subsys_wrap)

        self.mode_spi_reason_lbl = QLabel("")
        self.mode_spi_reason_lbl.setStyleSheet(f"color: {COLORS['amber']}; font-size: 11px;")
        self.mode_spi_reason_lbl.setWordWrap(True)
        self.mode_spi_reason_lbl.setVisible(False)
        mode_lay.addWidget(self.mode_spi_reason_lbl)
        left_col.addWidget(self.mode_card, 0)

        # Right column: 7-Point Pre-Flight Panel + Action Buttons
        self.pf_card, pf_lay = make_card(tr("gui.apply.pf_card"), compact=True)
        pf_grid = QGridLayout()
        pf_grid.setHorizontalSpacing(10)
        pf_grid.setVerticalSpacing(8)
        for idx, t_key in enumerate(self._PREFLIGHT_TITLE_KEYS):
            badge = make_badge(tr("gui.common.waiting"), "muted")
            badge.setMinimumWidth(62)
            t_lbl = QLabel(tr(t_key))
            t_lbl.setStyleSheet("font-weight: 700; font-size: 11px;")
            d_lbl = QLabel("-")
            d_lbl.setObjectName("mutedLabel")
            d_lbl.setStyleSheet(f"color: {COLORS['muted']}; font-size: 11px;")
            d_lbl.setWordWrap(True)
            pf_grid.addWidget(badge, idx, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            pf_grid.addWidget(t_lbl, idx, 1, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            pf_grid.addWidget(d_lbl, idx, 2, Qt.AlignmentFlag.AlignTop)
            self._preflight_widgets.append((badge, t_lbl, d_lbl))
        pf_grid.setColumnStretch(2, 1)
        pf_lay.addLayout(pf_grid)
        pf_lay.addStretch(1)
        right_col.addWidget(self.pf_card, 1)

        # Action Buttons
        self.act_card, act_lay = make_card(tr("gui.apply.act_card"), compact=True)
        act_lay.setSpacing(8)
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        self.apply_btn = QPushButton(qt_escape_amp(tr("gui.apply.apply_btn")))
        self.apply_btn.setObjectName("primaryButton")
        self.apply_btn.setMinimumHeight(38)
        self.apply_btn.clicked.connect(self._on_apply)
        btn_row.addWidget(self.apply_btn, 2)

        self.spi_flash_btn = QPushButton(qt_escape_amp(tr("gui.apply.spi_run_btn")))
        self.spi_flash_btn.setObjectName("dangerButton")
        self.spi_flash_btn.setMinimumHeight(38)
        self.spi_flash_btn.clicked.connect(self._on_spi_flash)
        self.spi_flash_btn.setVisible(False)
        btn_row.addWidget(self.spi_flash_btn, 2)
        act_lay.addLayout(btn_row)

        sub_btn_row = QHBoxLayout()
        sub_btn_row.setSpacing(8)
        self.unload_btn = QPushButton(qt_escape_amp(tr("gui.apply.unload_btn")))
        self.unload_btn.setMinimumHeight(34)
        self.unload_btn.clicked.connect(self.trigger_unload)
        sub_btn_row.addWidget(self.unload_btn, 1)

        self.recovery_btn = QPushButton(qt_escape_amp(tr("gui.apply.recovery_btn")))
        self.recovery_btn.setMinimumHeight(34)
        self.recovery_btn.clicked.connect(self._on_generate_recovery)
        sub_btn_row.addWidget(self.recovery_btn, 1)
        act_lay.addLayout(sub_btn_row)

        self.admin_hint_lbl = QLabel("")
        self.admin_hint_lbl.setStyleSheet(f"color: {COLORS['amber']}; font-size: 11px;")
        self.admin_hint_lbl.setWordWrap(True)
        act_lay.addWidget(self.admin_hint_lbl)
        right_col.addWidget(self.act_card, 0)

        upper_cols.addLayout(left_col, 1)
        upper_cols.addLayout(right_col, 1)
        root.addLayout(upper_cols)

        # Execution Log Console (full width, title + clear button on one clean row)
        self.log_card, log_lay = make_card(None, compact=True)
        log_hdr = QHBoxLayout()
        self.log_title_lbl = QLabel(tr("gui.apply.log_card"))
        self.log_title_lbl.setObjectName("cardTitle")
        log_hdr.addWidget(self.log_title_lbl)
        log_hdr.addStretch(1)
        self.clear_log_btn = QPushButton(qt_escape_amp(tr("gui.apply.clear_log_btn")))
        self.clear_log_btn.clicked.connect(lambda: self.log_console.clear())
        log_hdr.addWidget(self.clear_log_btn)
        log_lay.addLayout(log_hdr)

        self.log_console = QPlainTextEdit()
        self.log_console.setReadOnly(True)
        self.log_console.setMinimumHeight(145)
        self.log_console.setPlaceholderText(tr("gui.apply.log_placeholder"))
        log_lay.addWidget(self.log_console)
        root.addWidget(self.log_card, 1)

        scroll.setWidget(content)
        outer.addWidget(scroll)
        self._apply_tooltips()
        self.run_preflight()

    def _apply_tooltips(self) -> None:
        self.tgt_card.setToolTip(tr("tip.apply.target"))
        self.row_chain.setToolTip(tr("tip.apply.chain"))
        self.row_fw_policy.setToolTip(tr("tip.apply.fw_policy"))
        self.sig_status_badge.setToolTip(tr("tip.apply.sig_badge"))
        self.sig_verify_btn.setToolTip(tr("tip.apply.sig_verify"))
        self.mode_flashless_radio.setToolTip(tr("tip.apply.mode_flashless"))
        self.mode_spi_radio.setToolTip(tr("tip.apply.mode_spi"))
        self.spi_subsys_override_chk.setToolTip(tr("tip.apply.spi_subsys_chk"))
        pf_tip_keys = (
            "tip.apply.pf1",
            "tip.apply.pf2",
            "tip.apply.pf3",
            "tip.apply.pf4",
            "tip.apply.pf5",
            "tip.apply.pf6",
            "tip.apply.pf7",
        )
        for (badge, t_lbl, d_lbl), tk in zip(self._preflight_widgets, pf_tip_keys):
            tip_txt = tr(tk)
            badge.setToolTip(tip_txt)
            t_lbl.setToolTip(tip_txt)
            d_lbl.setToolTip(tip_txt)
        self.apply_btn.setToolTip(tr("tip.apply.apply_btn"))
        self.spi_flash_btn.setToolTip(tr("tip.apply.spi_btn"))
        self.unload_btn.setToolTip(tr("tip.apply.unload_btn"))
        self.recovery_btn.setToolTip(tr("tip.apply.recovery_btn"))
        self.log_console.setToolTip(tr("tip.apply.console"))

    def retranslate_ui(self) -> None:
        """Retranslate all Apply tab elements while preserving staged ROM and logs."""
        if self._dry_run_banner is not None:
            set_banner_text(
                self._dry_run_banner,
                tr("gui.apply.dry_run_msg"),
                tr("gui.apply.dry_run_title"),
            )
        set_card_title(self.tgt_card, tr("gui.apply.target_card"))
        self.pick_rom_btn.setText(qt_escape_amp(tr("gui.apply.pick_rom_btn")))
        self.pick_edited_btn.setText(qt_escape_amp(tr("gui.apply.pick_edited_btn")))
        set_kv_key(self.row_target, tr("gui.apply.kv_target"))
        set_kv_key(self.row_ver, tr("gui.apply.kv_ver"))
        set_kv_key(self.row_chain, tr("gui.apply.kv_chain"))
        set_kv_key(self.row_sha, tr("gui.apply.kv_sha"))
        set_kv_key(self.row_fw_policy, tr("gui.apply.kv_fw_policy"))
        self.fw_policy_lbl.setText(tr("gui.apply.fw_policy_text"))
        self.future_optin_chk.setText(qt_escape_amp(tr("gui.apply.future_optin_chk")))

        set_card_title(self.sig_card, tr("gui.apply.sig_card"))
        self.sig_mode_lbl.setText(tr("gui.apply.sig_mode_lbl"))
        self.sig_verify_btn.setText(qt_escape_amp(tr("gui.apply.sig_verify_btn")))

        set_card_title(self.mode_card, tr("gui.apply.mode_card"))
        self.mode_flashless_radio.setText(qt_escape_amp(tr("gui.apply.mode_flashless")))
        self.mode_spi_radio.setText(qt_escape_amp(tr("gui.apply.mode_spi")))
        self.spi_subsys_override_chk.setText(qt_escape_amp(tr("gui.apply.spi_subsys_override_chk")))

        set_card_title(self.pf_card, tr("gui.apply.pf_card"))
        for idx, t_key in enumerate(self._PREFLIGHT_TITLE_KEYS):
            _, t_lbl, _ = self._preflight_widgets[idx]
            t_lbl.setText(tr(t_key))

        set_card_title(self.act_card, tr("gui.apply.act_card"))
        self.apply_btn.setText(qt_escape_amp(tr("gui.apply.apply_btn")))
        self.spi_flash_btn.setText(qt_escape_amp(tr("gui.apply.spi_run_btn")))
        self.unload_btn.setText(qt_escape_amp(tr("gui.apply.unload_btn")))
        self.recovery_btn.setText(qt_escape_amp(tr("gui.apply.recovery_btn")))

        self.log_title_lbl.setText(tr("gui.apply.log_card"))
        self.clear_log_btn.setText(qt_escape_amp(tr("gui.apply.clear_log_btn")))
        self.log_console.setPlaceholderText(tr("gui.apply.log_placeholder"))
        self._apply_tooltips()

        if self._rom_bytes is None:
            self.target_file_lbl.setText(tr("gui.apply.no_target"))
            self._render_signature_analysis()
        else:
            self.target_file_lbl.setText(f"{self._rom_label}  ({len(self._rom_bytes):,} B)")
            self._extract_chain_for_gpu()
            if self._signature is not None and self._signature.nvflash_checked:
                self._render_signature_analysis()
            else:
                self._refresh_signature_analysis(nvflash_exe=None)

        self.run_preflight()

    def log(self, message: str) -> None:
        stamp = dt.datetime.now().strftime("%H:%M:%S")
        self.log_console.appendPlainText(f"[{stamp}] {message}")
        sb = self.log_console.verticalScrollBar()
        sb.setValue(sb.maximum())

    @property
    def is_flash_in_flight(self) -> bool:
        return self._flash_in_flight

    def update_state(self, gpu: GpuAdapterInfo | None, reg_status: dict[str, Any] | None) -> None:
        self._gpu = gpu
        self._reg_status = reg_status or {}
        if self._rom_bytes is not None:
            self._extract_chain_for_gpu()
            self._render_signature_analysis()
        self.run_preflight()

    def set_target_rom(self, label: str, raw: bytes, meta: dict[str, Any] | None = None) -> None:
        self._rom_label = label
        self._rom_bytes = raw
        self._rom_meta = dict(meta or {})
        self.target_file_lbl.setText(f"{label}  ({len(raw):,} B)")
        self._extract_chain_for_gpu()
        self._refresh_signature_analysis(nvflash_exe=None)
        self.run_preflight()
        self.log(tr("gui.apply.log_rom_loaded", label=label, size=len(raw)))

    def _resolve_nvflash_exe(self) -> Path | None:
        if self._nvflash_path_getter is not None:
            try:
                return self._nvflash_path_getter()
            except Exception:
                return None
        return find_nvflash_executable(workspace_root=self.workspace_root)

    def _resolve_rom_path(self) -> Path:
        src = self._rom_meta.get("source_path")
        if src:
            return Path(str(src))
        if self._rom_label:
            return Path(self._rom_label)
        return Path("memory_buffer.rom")

    @staticmethod
    def _sig_status_badge_meta(status: str) -> tuple[str, str]:
        mapping = {
            "verified_official": (tr("sig.status.verified_official"), "green"),
            "likely_official_unverified": (tr("sig.status.likely_official_unverified"), "cyan"),
            "modified_unsigned": (tr("sig.status.modified_unsigned"), "amber"),
            "incomplete_shadow": (tr("sig.status.incomplete_shadow"), "red"),
            "invalid_rom": (tr("sig.status.invalid_rom"), "red"),
        }
        return mapping.get(status, (status, "muted"))

    @staticmethod
    def _sig_recommended_label(mode: str) -> str:
        low = (mode or "").lower()
        if "blocked" in low:
            return tr("gui.apply.sig_rec_blocked")
        if "flashless" in low and "spi" not in low and "both" not in low:
            return tr("gui.apply.sig_rec_flashless")
        return tr("gui.apply.sig_rec_both")

    def _refresh_signature_analysis(self, *, nvflash_exe: Path | None = None) -> SignatureAnalysis | None:
        if self._rom_bytes is None:
            self._signature = None
            self._render_signature_analysis()
            return None
        src_path = self._resolve_rom_path()
        rom_path_arg = src_path if src_path.is_file() else None
        try:
            sig = analyze_rom_signature(
                self._rom_bytes,
                rom_path=rom_path_arg,
                nvflash_exe=nvflash_exe,
            )
        except Exception as exc:
            sig = SignatureAnalysis(
                status="invalid_rom",
                can_spi_flash=False,
                recommended_mode="blocked",
                has_nvfw_header=False,
                has_cert_markers=False,
                sidecar_marked_modified=False,
                nvflash_checked=nvflash_exe is not None,
                nvflash_verified=False,
                nvflash_summary=str(exc),
                reasons=[str(exc)],
            )
        self._signature = sig
        self._render_signature_analysis()
        return sig

    def _render_signature_analysis(self) -> None:
        sig = self._signature
        if sig is None:
            apply_badge_tone(self.sig_status_badge, "muted", tr("gui.common.waiting"))
            self.sig_rec_lbl.setText("-")
            self.sig_reasons_lbl.setText(tr("gui.apply.sig_no_rom_msg"))
            self.sig_nvflash_summary_lbl.setText("")
            self.sig_nvflash_summary_lbl.setVisible(False)
            self.mode_spi_radio.setEnabled(False)
            self.mode_flashless_radio.setChecked(True)
            self.mode_spi_reason_lbl.setText(
                tr("gui.apply.mode_spi_disabled_reason", reason=tr("gui.apply.sig_no_rom_msg"))
            )
            self.mode_spi_reason_lbl.setVisible(True)
            self._update_action_buttons()
            return

        status_label, tone = self._sig_status_badge_meta(sig.status)
        apply_badge_tone(self.sig_status_badge, tone, status_label)
        self.sig_rec_lbl.setText(self._sig_recommended_label(sig.recommended_mode))

        localized_reasons = [tr(str(r)) for r in (sig.reasons or [])]
        self.sig_reasons_lbl.setText("\n".join(f"• {r}" for r in localized_reasons) if localized_reasons else "-")

        if sig.nvflash_summary:
            self.sig_nvflash_summary_lbl.setText(sig.nvflash_summary)
            self.sig_nvflash_summary_lbl.setVisible(True)
        else:
            self.sig_nvflash_summary_lbl.setText("")
            self.sig_nvflash_summary_lbl.setVisible(False)

        pci_mismatch = (
            self._gpu is not None
            and sig.rom_vendor_id is not None
            and sig.rom_device_id is not None
            and (sig.rom_vendor_id != self._gpu.vendor_id or sig.rom_device_id != self._gpu.device_id)
        )
        if sig.can_spi_flash and not pci_mismatch:
            self.mode_spi_radio.setEnabled(True)
            self.mode_spi_reason_lbl.setText("")
            self.mode_spi_reason_lbl.setVisible(False)
        elif pci_mismatch and self._gpu is not None:
            self.mode_spi_radio.setEnabled(False)
            if self.mode_spi_radio.isChecked():
                self.mode_flashless_radio.setChecked(True)
            reason = tr(
                "gui.apply.mode_spi_pci_mismatch",
                rom_pci=f"{sig.rom_vendor_id:04x}:{sig.rom_device_id:04x}",
                gpu_pci=self._gpu.pci_id_str,
            )
            self.mode_spi_reason_lbl.setText(tr("gui.apply.mode_spi_disabled_reason", reason=reason))
            self.mode_spi_reason_lbl.setVisible(True)
        else:
            self.mode_spi_radio.setEnabled(False)
            if self.mode_spi_radio.isChecked():
                self.mode_flashless_radio.setChecked(True)
            reason = self._pick_spi_block_reason(sig, localized_reasons, status_label)
            self.mode_spi_reason_lbl.setText(tr("gui.apply.mode_spi_disabled_reason", reason=reason))
            self.mode_spi_reason_lbl.setVisible(True)
        self._update_action_buttons()

    @staticmethod
    def _pick_spi_block_reason(
        sig: SignatureAnalysis,
        localized_reasons: list[str],
        status_label: str,
    ) -> str:
        if sig.sidecar_marked_modified:
            return tr("sig.reason.sidecar_modified")
        if sig.status == "incomplete_shadow":
            return tr("sig.reason.incomplete_chain")
        block_keys = (
            "invalid",
            "incomplete",
            "modified",
            "missing",
            "fail",
            "unsigned",
            "sidecar",
            "truncat",
        )
        for raw, loc in zip(sig.reasons or [], localized_reasons):
            raw_low = str(raw).lower()
            loc_low = loc.lower()
            if any(tok in raw_low for tok in block_keys) or any(tok in loc_low for tok in block_keys):
                return loc
        return status_label

    def _update_subsys_controls(self) -> None:
        spi_enabled = self.mode_spi_radio.isEnabled()
        spi_checked = self.mode_spi_radio.isChecked()
        allow_enable = spi_enabled and spi_checked

        if not allow_enable and self.spi_subsys_override_chk.isChecked():
            self.spi_subsys_override_chk.blockSignals(True)
            self.spi_subsys_override_chk.setChecked(False)
            self.spi_subsys_override_chk.blockSignals(False)
        self.spi_subsys_override_chk.setEnabled(allow_enable and (not self._flash_in_flight))

        sig = self._signature
        subsys_mismatch = (
            spi_enabled
            and self._gpu is not None
            and sig is not None
            and sig.rom_subsystem_id is not None
            and self._gpu.subsystem_id is not None
            and sig.rom_subsystem_id != self._gpu.subsystem_id
        )
        if subsys_mismatch and sig is not None and self._gpu is not None:
            self.spi_subsys_hint_lbl.setText(
                tr(
                    "gui.apply.spi_subsys_mismatch_hint",
                    rom_sub=format_subsys_id(sig.rom_subsystem_id),
                    gpu_sub=format_subsys_id(self._gpu.subsystem_id),
                )
            )
            self.spi_subsys_hint_lbl.setVisible(True)
        else:
            self.spi_subsys_hint_lbl.setText("")
            self.spi_subsys_hint_lbl.setVisible(False)

    def _on_apply_mode_changed(self) -> None:
        self._update_subsys_controls()
        self._update_action_buttons()

    def _update_action_buttons(self) -> None:
        self._update_subsys_controls()
        spi_mode = self.mode_spi_radio.isChecked() and self.mode_spi_radio.isEnabled()
        self.apply_btn.setVisible(not spi_mode)
        self.spi_flash_btn.setVisible(spi_mode)

        admin_ok = is_admin() if not self.dry_run else (self._gpu.is_admin if self._gpu else False)
        can_write = self.dry_run or admin_ok
        has_fail = any(c.status == "fail" for c in self._preflight_results)

        self.apply_btn.setEnabled(
            (not self._flash_in_flight) and (self._chain is not None) and (not has_fail) and can_write
        )
        can_spi = bool(
            (not self._flash_in_flight)
            and self._gpu is not None
            and self._rom_bytes is not None
            and self._signature is not None
            and self._signature.can_spi_flash
            and can_write
        )
        self.spi_flash_btn.setEnabled(can_spi)
        self.unload_btn.setEnabled(
            (not self._flash_in_flight) and bool(self._gpu and self._gpu.driver_key_subpath) and can_write
        )
        self.recovery_btn.setEnabled((not self._flash_in_flight) and (not spi_mode))
        self.sig_verify_btn.setEnabled(not self._flash_in_flight)
        self.pick_rom_btn.setEnabled(not self._flash_in_flight)
        self.pick_edited_btn.setEnabled(not self._flash_in_flight)

    def _on_verify_signature_with_nvflash(self) -> None:
        if self._rom_bytes is None:
            QMessageBox.warning(self, tr("gui.apply.sig_card"), tr("gui.apply.sig_no_rom_msg"))
            return
        nvflash_exe = self._resolve_nvflash_exe()
        if nvflash_exe is None:
            QMessageBox.warning(self, tr("gui.apply.spi_no_nvflash_title"), tr("gui.apply.sig_no_nvflash_msg"))
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            sig = self._refresh_signature_analysis(nvflash_exe=nvflash_exe)
        finally:
            QApplication.restoreOverrideCursor()
        if sig is not None:
            status_lbl, _ = self._sig_status_badge_meta(sig.status)
            self.log(f"[{tr('gui.apply.sig_card')}] {status_lbl} — {sig.nvflash_summary or ''}")

    def _on_pick_rom(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            tr("gui.apply.pick_rom_title"),
            str(self.workspace_root),
            tr("gui.common.rom_filter"),
        )
        if path_str:
            self._load_rom_path(Path(path_str))

    def _load_rom_path(self, path: Path) -> None:
        raw, err = read_rom_file_safe(path)
        if raw is None:
            QMessageBox.critical(self, tr("gui.common.read_failed_title"), err or str(path))
            return
        self.set_target_rom(str(path), raw, {"source_path": str(path)})

    def _on_future_optin_toggled(self, _checked: bool) -> None:
        if self._rom_bytes is not None:
            self._extract_chain_for_gpu()
        self.run_preflight()

    def _resolve_target_family(self, vendor: int, device: int) -> tuple[str | None, str | None]:
        try:
            caps = get_family_capabilities(vendor, device)
            fam = caps.family
            gen_label = getattr(caps, "generation_label", None) or fam
            gen_key = getattr(caps, "generation_key", None)
            if gen_key:
                tr_gen = tr(gen_key)
                if tr_gen != gen_key:
                    gen_label = tr_gen
            return fam, str(gen_label)
        except Exception:
            try:
                fam = classify_family(vendor, device, allow_future=True)
                return fam, fam
            except Exception:
                return None, None

    def _update_future_optin_visibility(self) -> None:
        is_future = self._target_family == "FUTURE_NV"
        if not is_future and self._gpu is not None:
            gpu_fam, _ = self._resolve_target_family(self._gpu.vendor_id, self._gpu.device_id)
            if gpu_fam == "FUTURE_NV":
                is_future = True
        self.future_optin_chk.setVisible(is_future)

    def _extract_chain_for_gpu(self) -> None:
        self._chain = None
        self._chain_error = None
        self._target_family = None
        self._target_gen_label = None
        if self._rom_bytes is None:
            self.chain_range_lbl.setText("-")
            self.chain_sha_lbl.setText("-")
            self._update_future_optin_visibility()
            return

        vendor = self._gpu.vendor_id if self._gpu else 0x10DE
        device = self._gpu.device_id if self._gpu else 0x2D18
        if self._gpu is None:
            try:
                uni = inspect_rom_universal(self._rom_bytes)
                if isinstance(uni, dict) and uni.get("vendor_id") is not None and uni.get("device_id") is not None:
                    vendor = int(uni["vendor_id"])
                    device = int(uni["device_id"])
            except Exception:
                try:
                    integ = verify_integrity(self._rom_bytes)
                    pci = integ.get("pci_device", "")
                    if ":" in pci:
                        v_s, d_s = pci.split(":", 1)
                        vendor, device = int(v_s, 16), int(d_s, 16)
                except Exception:
                    pass

        fam, gen_label = self._resolve_target_family(vendor, device)
        self._target_family = fam
        self._target_gen_label = gen_label
        self._update_future_optin_visibility()

        try:
            chain = extract_chain(
                self._rom_bytes,
                vendor,
                device,
                allow_future=self.future_optin_chk.isChecked(),
            )
            self._chain = chain
            sha = hashlib.sha256(chain.data).hexdigest()
            self.chain_range_lbl.setText(
                tr("gui.apply.chain_val", start=chain.start, end=chain.end, length=chain.length, family=chain.family)
            )
            self.chain_sha_lbl.setText(sha)
        except PayloadError as exc:
            self._chain_error = str(exc)
            self.chain_range_lbl.setText(tr("gui.apply.chain_fail", err=exc))
            self.chain_sha_lbl.setText("-")

        rom_ver = extract_vbios_version(self._rom_bytes) or tr("gui.apply.ver_not_detected")
        live_ver = self._gpu.vbios_version if (self._gpu and self._gpu.vbios_version) else tr("gui.common.unknown")
        self.target_ver_lbl.setText(tr("gui.apply.ver_pair", rom=rom_ver, live=live_ver))

    def run_preflight(self) -> list[PreFlightCheck]:
        checks: list[PreFlightCheck] = []
        gpu = self._gpu
        admin_ok = is_admin() if not self.dry_run else (gpu.is_admin if gpu else False)

        # 1. Admin privilege
        if admin_ok:
            checks.append(
                PreFlightCheck("admin", tr("gui.apply.pf1_title"), "pass", tr("gui.apply.pf_admin_ok"))
            )
        else:
            note = tr("gui.apply.pf_admin_note_dry") if self.dry_run else tr("gui.apply.pf_admin_note_real")
            checks.append(
                PreFlightCheck(
                    "admin",
                    tr("gui.apply.pf1_title"),
                    "warn",
                    tr("gui.apply.pf_admin_warn", note=note),
                    tr("gui.apply.pf_admin_rec"),
                )
            )

        # 2. Driver version >= 616.56
        if gpu is None:
            checks.append(
                PreFlightCheck("driver", tr("gui.apply.pf2_title"), "fail", tr("gui.apply.pf_drv_none"))
            )
        elif gpu.driver_supported:
            checks.append(
                PreFlightCheck(
                    "driver",
                    tr("gui.apply.pf2_title"),
                    "pass",
                    tr("gui.apply.pf_drv_ok", ver=gpu.driver_version),
                )
            )
        else:
            checks.append(
                PreFlightCheck(
                    "driver",
                    tr("gui.apply.pf2_title"),
                    "fail",
                    tr("gui.apply.pf_drv_fail", ver=gpu.driver_version or tr("gui.common.unknown")),
                )
            )

        # 3. Active registry key mapping (compact display, full path in tooltip)
        if gpu and gpu.driver_key_subpath:
            stale_txt = (
                tr("gui.apply.pf_key_stale", keys=", ".join(short_reg_key(k) for k in gpu.stale_driver_keys))
                if gpu.stale_driver_keys
                else ""
            )
            checks.append(
                PreFlightCheck(
                    "reg_key",
                    tr("gui.apply.pf3_title"),
                    "pass",
                    tr("gui.apply.pf_key_ok", reg_key=short_reg_key(gpu.driver_key_subpath), stale=stale_txt),
                )
            )
        else:
            checks.append(
                PreFlightCheck("reg_key", tr("gui.apply.pf3_title"), "fail", tr("gui.apply.pf_key_fail"))
            )

        # 4. PCI ID match & PCIR/NPDE chain validation
        legacy_families = {"GP10x", "GM20x", "GV10x", "NVIDIA_OTHER"}
        self._update_future_optin_visibility()
        if self._rom_bytes is None:
            checks.append(
                PreFlightCheck("chain", tr("gui.apply.pf4_title"), "warn", tr("gui.apply.pf_chain_none"))
            )
        elif self._chain is not None:
            checks.append(
                PreFlightCheck(
                    "chain",
                    tr("gui.apply.pf4_title"),
                    "pass",
                    tr(
                        "gui.apply.pf_chain_ok",
                        start=self._chain.start,
                        end=self._chain.end,
                        length=self._chain.length,
                        family=self._chain.family,
                    ),
                )
            )
        elif self._target_family == "FUTURE_NV" and not self.future_optin_chk.isChecked():
            checks.append(
                PreFlightCheck(
                    "chain",
                    tr("gui.apply.pf4_title"),
                    "warn",
                    tr(
                        "gui.apply.pf_chain_future_warn",
                        family=self._target_family,
                        gen=self._target_gen_label or self._target_family,
                    ),
                )
            )
        elif self._target_family in legacy_families:
            checks.append(
                PreFlightCheck(
                    "chain",
                    tr("gui.apply.pf4_title"),
                    "fail",
                    tr(
                        "gui.apply.pf_chain_legacy_info",
                        family=self._target_family,
                        gen=self._target_gen_label or self._target_family,
                    ),
                )
            )
        else:
            checks.append(
                PreFlightCheck(
                    "chain",
                    tr("gui.apply.pf4_title"),
                    "fail",
                    self._chain_error or tr("gui.apply.pf_chain_fail"),
                )
            )

        # 5. GB20x integrity
        if self._rom_bytes is None:
            checks.append(
                PreFlightCheck("integrity", tr("gui.apply.pf5_title"), "warn", tr("gui.apply.pf_integ_none"))
            )
        else:
            try:
                integ = verify_integrity(self._rom_bytes)
                if integ["valid"]:
                    checks.append(
                        PreFlightCheck(
                            "integrity",
                            tr("gui.apply.pf5_title"),
                            "pass",
                            tr("gui.apply.pf_integ_ok", count=integ["object_count"]),
                        )
                    )
                else:
                    checks.append(
                        PreFlightCheck(
                            "integrity",
                            tr("gui.apply.pf5_title"),
                            "fail",
                            tr(
                                "gui.apply.pf_integ_fail",
                                bad=integ["bad_object_ids"],
                                dir_ok=integ["directory_sha384_valid"],
                            ),
                        )
                    )
            except PayloadError as exc:
                checks.append(
                    PreFlightCheck(
                        "integrity",
                        tr("gui.apply.pf5_title"),
                        "warn",
                        tr("gui.apply.pf_integ_warn", err=exc),
                    )
                )

        # 6. Live VBIOS version match warning (non-blocking amber warning)
        if self._rom_bytes is None:
            checks.append(
                PreFlightCheck("vbios_ver", tr("gui.apply.pf6_title"), "warn", tr("gui.apply.pf_ver_none"))
            )
        else:
            rom_ver = extract_vbios_version(self._rom_bytes)
            live_ver = gpu.vbios_version if gpu else ""
            if not rom_ver or not live_ver:
                checks.append(
                    PreFlightCheck(
                        "vbios_ver",
                        tr("gui.apply.pf6_title"),
                        "warn",
                        tr(
                            "gui.apply.pf_ver_cant",
                            rom=rom_ver or tr("gui.apply.ver_not_detected"),
                            live=live_ver or tr("gui.common.unknown"),
                        ),
                    )
                )
            elif rom_ver.lower() == live_ver.lower():
                checks.append(
                    PreFlightCheck(
                        "vbios_ver",
                        tr("gui.apply.pf6_title"),
                        "pass",
                        tr("gui.apply.pf_ver_ok", live=live_ver, rom=rom_ver),
                    )
                )
            else:
                checks.append(
                    PreFlightCheck(
                        "vbios_ver",
                        tr("gui.apply.pf6_title"),
                        "warn",
                        tr("gui.apply.pf_ver_warn", rom=rom_ver, live=live_ver),
                    )
                )

        # 7. Fast Startup
        fs = gpu.fast_startup_enabled if gpu else None
        if fs is True:
            checks.append(
                PreFlightCheck("fast_startup", tr("gui.apply.pf7_title"), "warn", tr("gui.apply.pf_fs_on"))
            )
        elif fs is False:
            checks.append(
                PreFlightCheck("fast_startup", tr("gui.apply.pf7_title"), "pass", tr("gui.apply.pf_fs_off"))
            )
        else:
            checks.append(
                PreFlightCheck("fast_startup", tr("gui.apply.pf7_title"), "warn", tr("gui.apply.pf_fs_unknown"))
            )

        self._preflight_results = checks
        status_map = {
            "pass": (tr("gui.status.preflight.pass"), "green"),
            "warn": (tr("gui.status.preflight.warn"), "amber"),
            "fail": (tr("gui.status.preflight.fail"), "red"),
        }
        for idx, chk in enumerate(checks):
            badge, t_lbl, d_lbl = self._preflight_widgets[idx]
            txt, tone = status_map.get(chk.status, (chk.status, "muted"))
            apply_badge_tone(badge, tone, txt)
            d_lbl.setText(chk.detail)
            if chk.key == "reg_key" and gpu and gpu.driver_key_subpath:
                full_lines = [f"HKLM\\{gpu.driver_key_subpath}"]
                if gpu.stale_driver_keys:
                    full_lines.extend(f"HKLM\\{k}" for k in gpu.stale_driver_keys)
                reg_tip = tr("tip.apply.pf3") + "\n\n" + "\n".join(full_lines)
                badge.setToolTip(reg_tip)
                t_lbl.setToolTip(reg_tip)
                d_lbl.setToolTip(reg_tip)

        # Enable/disable apply button based on hard blockers
        has_fail = any(c.status == "fail" for c in checks)
        can_write = self.dry_run or admin_ok
        self._update_action_buttons()
        if not can_write:
            self.admin_hint_lbl.setText(tr("gui.apply.admin_hint_write"))
        elif has_fail and not self.mode_spi_radio.isChecked():
            self.admin_hint_lbl.setText(tr("gui.apply.admin_hint_block"))
        else:
            self.admin_hint_lbl.setText("")
        return checks

    def _build_runonce_command(self) -> str:
        return build_self_launch_command(["--post-reboot-verify"])

    def _on_spi_flash(self) -> None:
        if self._flash_in_flight:
            return
        if self._gpu is None or self._rom_bytes is None:
            QMessageBox.warning(
                self,
                tr("gui.apply.cannot_apply_title"),
                tr("gui.apply.cannot_apply_msg"),
            )
            return
        if self._signature is None or not self._signature.can_spi_flash:
            status_lbl, _ = self._sig_status_badge_meta(
                self._signature.status if self._signature is not None else "invalid_rom"
            )
            QMessageBox.warning(
                self,
                tr("gui.apply.spi_blocked_title"),
                tr("gui.apply.spi_blocked_msg", status=status_lbl),
            )
            return

        nvflash_exe = self._resolve_nvflash_exe()
        if nvflash_exe is None:
            QMessageBox.warning(
                self,
                tr("gui.apply.spi_no_nvflash_title"),
                tr("gui.apply.spi_no_nvflash_msg"),
            )
            return

        if not self.dry_run and not is_admin():
            QMessageBox.warning(
                self,
                tr("gui.common.admin_required_title"),
                tr("flash.err.admin_required"),
            )
            return

        # Hard-block low battery (<20% unplugged) & warn if unplugged >= 20%
        battery_warning: str | None = None
        batt = get_battery_status()
        if batt.get("present") and batt.get("power_plugged") is False:
            pct = batt.get("percent")
            if pct is not None and float(pct) < 20.0:
                QMessageBox.warning(
                    self,
                    tr("gui.apply.spi_low_battery_title"),
                    tr("flash.err.low_battery", pct=float(pct)),
                )
                return
            if pct is not None:
                battery_warning = tr("gui.apply.spi_battery_warn", pct=float(pct))

        subsys_warning: str | None = None
        if (
            self._signature.rom_subsystem_id is not None
            and self._gpu.subsystem_id is not None
            and self._signature.rom_subsystem_id != self._gpu.subsystem_id
        ):
            subsys_warning = tr(
                "gui.apply.spi_subsys_warn",
                rom_sub=format_subsys_id(self._signature.rom_subsystem_id),
                gpu_sub=format_subsys_id(self._gpu.subsystem_id),
            )

        try:
            locking_procs = detect_gpu_locking_processes()
        except Exception:
            locking_procs = []
        if locking_procs:
            self.log(tr("gui.apply.spi_locking_warn", procs=", ".join(locking_procs)))

        allow_subsys = bool(
            self.mode_spi_radio.isEnabled()
            and self.mode_spi_radio.isChecked()
            and self.spi_subsys_override_chk.isChecked()
        )
        rom_path = self._resolve_rom_path()
        cmd_list = build_nvflash_official_command(
            nvflash_exe,
            self._gpu.index,
            rom_path,
            allow_subsys_override=allow_subsys,
        )
        cmd_preview = subprocess.list2cmdline(cmd_list)
        status_lbl, status_tone = self._sig_status_badge_meta(self._signature.status)

        dlg = SpiFlashConfirmationDialog(
            self,
            gpu_name=self._gpu.name,
            pci_id=self._gpu.pci_id_str,
            nvflash_path=str(nvflash_exe),
            rom_path=str(rom_path),
            signature_status_label=status_lbl,
            signature_tone=status_tone,
            command_preview=cmd_preview,
            locking_procs=locking_procs,
            battery_warning=battery_warning,
            subsys_warning=subsys_warning,
            allow_subsys_override=allow_subsys,
            rom_subsystem_id=self._signature.rom_subsystem_id,
            gpu_subsystem_id=self._gpu.subsystem_id,
            dry_run=self.dry_run,
        )
        if dlg.exec() != SpiFlashConfirmationDialog.DialogCode.Accepted:
            self.log(tr("gui.apply.log_apply_cancelled"))
            return

        self._flash_auto_reboot = dlg.should_auto_reboot
        self._flash_in_flight = True
        self._update_action_buttons()
        self.log(tr("gui.apply.spi_running"))
        self.status_message.emit(tr("gui.apply.spi_running"))

        # Quiesce GPU telemetry & unload NvAPI handles cleanly on the main thread first
        self.quiesce_gpu_requested.emit()
        if not self.dry_run:
            try:
                unload_nvapi()
            except Exception:
                pass

        thread = QThread(self)
        worker = _SpiFlashWorker(
            gpu=self._gpu,
            rom_path=rom_path,
            rom_bytes=self._rom_bytes,
            signature=self._signature,
            nvflash_exe=nvflash_exe,
            backups_dir=self.backups_dir,
            state_dir=self.state_dir,
            runonce_backend=self.runonce,
            runonce_cmd=self._build_runonce_command(),
            dry_run=self.dry_run,
            allow_subsys_override=allow_subsys,
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.log_line.connect(self.log)
        worker.finished.connect(self._on_spi_flash_finished)
        worker.finished.connect(thread.quit)
        thread.finished.connect(self._on_spi_thread_cleaned)
        self._flash_thread = thread
        self._flash_worker = worker
        thread.start()

    def _on_spi_thread_cleaned(self) -> None:
        if self._flash_worker is not None:
            self._flash_worker.deleteLater()
            self._flash_worker = None
        if self._flash_thread is not None:
            self._flash_thread.deleteLater()
            self._flash_thread = None

    def _on_spi_flash_finished(self, result: SpiFlashResult) -> None:
        self._flash_in_flight = False
        self.resume_gpu_requested.emit()
        self._update_action_buttons()
        self.state_changed.emit()

        if result.ok:
            msg = tr("gui.apply.spi_done_ok")
            self.log(msg)
            self.status_message.emit(msg)
            if self._flash_auto_reboot or result.needs_reboot:
                rb_dlg = RebootCountdownDialog(
                    self,
                    seconds=15,
                    reason="NVIDIA VBIOS Studio: Official Signed-ROM SPI Flash",
                    dry_run=self.dry_run,
                )
                rb_dlg.exec()
                self.log(rb_dlg.last_message)
            else:
                QMessageBox.information(self, tr("gui.apply.mode_spi"), result.summary or msg)
        else:
            msg = tr("gui.apply.spi_done_fail", summary=result.summary)
            self.log(msg)
            self.status_message.emit(msg)
            err_title = (
                tr("gui.apply.spi_blocked_title")
                if result.error_code == "cannot_flash"
                else tr("gui.apply.spi_fail_title")
            )
            QMessageBox.critical(self, err_title, msg)
            if result.needs_reboot:
                rb_dlg = RebootCountdownDialog(
                    self,
                    seconds=15,
                    reason="NVIDIA VBIOS Studio: Post-flash driver recovery restart",
                    dry_run=self.dry_run,
                )
                rb_dlg.exec()
                self.log(rb_dlg.last_message)

    def shutdown(self) -> None:
        """Wait cleanly for any in-flight SPI flash worker thread on window close."""
        thread = self._flash_thread
        if thread is not None:
            try:
                if thread.isRunning():
                    thread.quit()
                    thread.wait(5000)
            except RuntimeError:
                pass
            self._flash_thread = None

    def _on_apply(self) -> None:
        if self._gpu is None or self._chain is None or self._rom_bytes is None:
            QMessageBox.warning(
                self,
                tr("gui.apply.cannot_apply_title"),
                tr("gui.apply.cannot_apply_msg"),
            )
            return

        chain_sha = hashlib.sha256(self._chain.data).hexdigest()
        rom_ver = extract_vbios_version(self._rom_bytes)
        na = tr("gui.common.na")
        b_def = f"{self._gpu.power_default_limit_w:.1f}W" if self._gpu.power_default_limit_w is not None else na
        b_max = f"{self._gpu.power_max_limit_w:.1f}W" if self._gpu.power_max_limit_w is not None else na
        before_pwr = (
            tr("gui.apply.power_pair", d=b_def, m=b_max)
            if (self._gpu.power_default_limit_w is not None or self._gpu.power_max_limit_w is not None)
            else na
        )
        exp_def = self._rom_meta.get("expected_power_default_w")
        exp_max = self._rom_meta.get("expected_power_max_w")
        after_pwr = (
            tr("gui.apply.power_pair", d=f"{exp_def:.1f}W", m=f"{exp_max:.1f}W")
            if (exp_def is not None and exp_max is not None)
            else tr("gui.apply.after_pwr_rom_policy")
        )

        dlg = ApplyConfirmationDialog(
            self,
            action_label=tr("gui.dialog.apply.default_action"),
            gpu_name=self._gpu.name,
            pci_id=self._gpu.pci_id_str,
            driver_version=self._gpu.driver_version,
            active_reg_key=self._gpu.driver_key_subpath,
            stale_reg_keys=self._gpu.stale_driver_keys,
            chain_range=f"0x{self._chain.start:X} .. 0x{self._chain.end:X}",
            chain_size=self._chain.length,
            chain_sha256=chain_sha,
            before_power=before_pwr,
            after_power=after_pwr,
            live_vbios_version=self._gpu.vbios_version,
            rom_vbios_version=rom_ver,
            fast_startup_enabled=self._gpu.fast_startup_enabled,
            dry_run=self.dry_run,
        )
        if dlg.exec() != ApplyConfirmationDialog.DialogCode.Accepted:
            self.log(tr("gui.apply.log_apply_cancelled"))
            return

        subpath = self._gpu.driver_key_subpath
        tag = f" [{tr('gui.common.dry_run')}]" if self.dry_run else ""
        try:
            # 1. Generate emergency recovery files BEFORE writing registry
            cur_status = self.loader.status(subpath)
            prev_fw = cur_status.get("previous_enable_gpu_firmware") or cur_status.get("enable_gpu_firmware")
            reg_path, bat_path = generate_emergency_recovery(subpath, prev_fw, self.recovery_dir)
            self.log(tr("gui.apply.log_recovery_created", reg=reg_path.name, bat=bat_path.name))

            # 2. Save expected chain bytes & pending_verification.json
            now = dt.datetime.now().timestamp()
            self.state_dir.mkdir(parents=True, exist_ok=True)
            self.expected_chain_path.write_bytes(self._chain.data)

            pending = PendingVerification(
                action="load",
                applied_at=now,
                applied_at_iso=_now_iso(),
                driver_key_subpath=subpath,
                vendor_id=self._gpu.vendor_id,
                device_id=self._gpu.device_id,
                bus_id=self._gpu.bus_id,
                gpu_name=self._gpu.name,
                driver_version=self._gpu.driver_version,
                expected_chain_sha256=chain_sha,
                expected_chain_size=self._chain.length,
                expected_chain_path=str(self.expected_chain_path),
                source_rom_path=self._rom_meta.get("source_path") or self._rom_label,
                source_rom_sha256=self._rom_meta.get("source_sha256") or hashlib.sha256(self._rom_bytes).hexdigest(),
                expected_power_default_w=exp_def,
                expected_power_max_w=exp_max,
                expected_power_min_w=self._rom_meta.get("expected_power_min_w"),
                expected_notebook_base_tgp_w=self._rom_meta.get("expected_notebook_base_tgp_w"),
                expected_max_temp_c=self._rom_meta.get("expected_max_temp_c"),
                baseline_power_default_w=self._gpu.power_default_limit_w,
                baseline_power_max_w=self._gpu.power_max_limit_w,
                baseline_power_enforced_w=self._gpu.power_enforced_limit_w,
                fast_startup_enabled=self._gpu.fast_startup_enabled,
                boot_time_at_apply=get_boot_time(),
                previous_enable_gpu_firmware=prev_fw,
            )
            p_path = save_pending_verification(pending, self.pending_path)
            self.log(tr("gui.apply.log_pending_saved", path=p_path))

            # 3. Register RunOnce for automatic post-reboot verification
            cmd = self._build_runonce_command()
            self.runonce.register(cmd)
            self.log(tr("gui.apply.log_runonce", tag=tag, cmd=cmd))

            # 4. Write registry override (NEVER modifies EnableGpuFirmware!)
            res = self.loader.load(subpath, self._chain.data)
            self.log(
                tr(
                    "gui.apply.log_apply_ok",
                    tag=tag,
                    reg_key=subpath,
                    size=res["chain_size"],
                    sha=res["chain_sha256"][:16],
                    rb=res["readback_verified"],
                )
            )
            if res.get("removed_rom_override_keys"):
                self.log(tr("gui.apply.log_removed_override", keys=res["removed_rom_override_keys"]))
        except Exception as exc:
            self.log(tr("gui.apply.log_apply_err", exc=exc))
            QMessageBox.critical(self, tr("gui.apply.apply_fail_title"), str(exc))
            return

        self.state_changed.emit()
        if self.dry_run:
            self.status_message.emit(f"{tr('gui.apply.status_applied')} [{tr('gui.common.dry_run')}]")
        else:
            self.status_message.emit(tr("gui.apply.status_applied_reboot"))

        if dlg.should_auto_reboot:
            rb_dlg = RebootCountdownDialog(
                self,
                seconds=15,
                reason="NVIDIA VBIOS Studio: Applying flashless VBIOS override",
                dry_run=self.dry_run,
            )
            rb_dlg.exec()
            self.log(rb_dlg.last_message)
        else:
            QMessageBox.information(
                self,
                tr("gui.apply.apply_done_title"),
                tr("gui.apply.apply_done_msg"),
            )

    def trigger_unload(self) -> None:
        if self._gpu is None or not self._gpu.driver_key_subpath:
            QMessageBox.warning(
                self,
                tr("gui.apply.cannot_unload_title"),
                tr("gui.apply.cannot_unload_msg"),
            )
            return
        if not self.dry_run and not is_admin():
            QMessageBox.warning(
                self,
                tr("gui.common.admin_required_title"),
                tr("gui.apply.unload_admin_msg"),
            )
            return

        dlg = UnloadConfirmationDialog(
            self,
            gpu_name=self._gpu.name,
            active_reg_key=self._gpu.driver_key_subpath,
            fast_startup_enabled=self._gpu.fast_startup_enabled,
            vbios_present=bool(self._reg_status.get("vbios_present")),
            dry_run=self.dry_run,
        )
        if dlg.exec() != UnloadConfirmationDialog.DialogCode.Accepted:
            self.log(tr("gui.apply.log_unload_cancelled"))
            return

        subpath = self._gpu.driver_key_subpath
        tag = f" [{tr('gui.common.dry_run')}]" if self.dry_run else ""
        try:
            res = self.loader.unload(subpath)
            deleted_txt = tr("gui.common.yes") if res["deleted_vbios"] else tr("gui.common.no_none")
            self.log(
                tr(
                    "gui.apply.log_unload_ok",
                    tag=tag,
                    deleted=deleted_txt,
                    fw_act=res["enable_gpu_firmware_action"],
                )
            )
            now = dt.datetime.now().timestamp()
            pending = PendingVerification(
                action="unload",
                applied_at=now,
                applied_at_iso=_now_iso(),
                driver_key_subpath=subpath,
                vendor_id=self._gpu.vendor_id,
                device_id=self._gpu.device_id,
                bus_id=self._gpu.bus_id,
                gpu_name=self._gpu.name,
                driver_version=self._gpu.driver_version,
                expected_chain_sha256=None,
                expected_chain_size=None,
                expected_chain_path=str(self.expected_chain_path) if self.expected_chain_path.is_file() else None,
                baseline_power_default_w=self._gpu.power_default_limit_w,
                baseline_power_max_w=self._gpu.power_max_limit_w,
                baseline_power_enforced_w=self._gpu.power_enforced_limit_w,
                fast_startup_enabled=self._gpu.fast_startup_enabled,
                boot_time_at_apply=get_boot_time(),
            )
            save_pending_verification(pending, self.pending_path)
            self.runonce.register(self._build_runonce_command())
            self.log(tr("gui.apply.log_unload_pending"))
        except Exception as exc:
            self.log(tr("gui.apply.log_unload_err", exc=exc))
            QMessageBox.critical(self, tr("gui.apply.unload_fail_title"), str(exc))
            return

        self.state_changed.emit()
        self.status_message.emit(tr("gui.apply.status_unloaded"))

        if dlg.should_auto_reboot:
            rb_dlg = RebootCountdownDialog(
                self,
                seconds=15,
                reason="NVIDIA VBIOS Studio: Removing flashless VBIOS override",
                dry_run=self.dry_run,
            )
            rb_dlg.exec()
            self.log(rb_dlg.last_message)

    def _on_generate_recovery(self) -> None:
        if self._gpu is None or not self._gpu.driver_key_subpath:
            QMessageBox.warning(
                self,
                tr("gui.apply.cannot_gen_title"),
                tr("gui.apply.cannot_unload_msg"),
            )
            return
        subpath = self._gpu.driver_key_subpath
        try:
            st = self.loader.status(subpath)
            prev_fw = st.get("previous_enable_gpu_firmware") or st.get("enable_gpu_firmware")
            reg_path, bat_path = generate_emergency_recovery(subpath, prev_fw, self.recovery_dir)
        except Exception as exc:
            QMessageBox.critical(self, tr("gui.apply.gen_fail_title"), str(exc))
            return

        self.log(tr("gui.apply.log_recovery_manual", reg=reg_path, bat=bat_path))
        ans = QMessageBox.information(
            self,
            tr("gui.apply.gen_ok_title"),
            tr("gui.apply.gen_ok_msg", reg=reg_path, bat=bat_path),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if ans == QMessageBox.StandardButton.Yes and os.name == "nt":
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.recovery_dir)))
