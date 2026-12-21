"""Safety confirmation, reboot countdown, and post-reboot diagnostic dialogs."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..i18n import tr
from ..models import VerificationReport
from ..reboot_manager import cancel_reboot, schedule_reboot
from .theme import (
    COLORS,
    WrappedCheckBox,
    format_sha,
    make_badge,
    make_banner,
    make_card,
    make_kv_row,
    qt_escape_amp,
    short_reg_key,
)


class ApplyConfirmationDialog(QDialog):
    """Zero-scroll 2-column mandatory safety checklist before flashless registry override."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        action_label: str | None = None,
        gpu_name: str = "-",
        pci_id: str = "-",
        driver_version: str = "-",
        active_reg_key: str = "-",
        stale_reg_keys: list[str] | None = None,
        chain_range: str = "-",
        chain_size: int = 0,
        chain_sha256: str = "-",
        before_power: str = "-",
        after_power: str = "-",
        live_vbios_version: str = "-",
        rom_vbios_version: str | None = None,
        fast_startup_enabled: bool | None = None,
        dry_run: bool = False,
    ) -> None:
        super().__init__(parent)
        resolved_action = action_label if action_label is not None else tr("gui.dialog.apply.default_action")
        self.setWindowTitle(tr("gui.dialog.apply.window_title"))
        self.setMinimumWidth(900)
        self.setModal(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        # Header row
        hdr = QHBoxLayout()
        title = QLabel(tr("gui.dialog.apply.title"))
        title.setStyleSheet("font-size: 15px; font-weight: 700;")
        hdr.addWidget(title)
        hdr.addStretch(1)
        if dry_run:
            hdr.addWidget(make_badge(tr("gui.common.dry_run_sim"), "cyan"))
        hdr.addWidget(make_badge(resolved_action, "amber"))
        root.addLayout(hdr)

        # 2-column zero-scroll body
        cols = QHBoxLayout()
        cols.setSpacing(12)

        # Left column: Target summary + compact banners
        left = QVBoxLayout()
        left.setSpacing(8)
        sum_card, sum_lay = make_card(tr("gui.dialog.apply.summary_card"), compact=True)
        sum_lay.addWidget(
            make_kv_row(tr("gui.dialog.apply.kv_gpu"), f"{gpu_name}  ({pci_id})", key_width=118, compact=True)
        )
        sum_lay.addWidget(
            make_kv_row(
                tr("gui.dialog.apply.kv_driver"),
                tr("gui.dialog.apply.driver_note", ver=driver_version),
                key_width=118,
                compact=True,
            )
        )
        sum_lay.addWidget(
            make_kv_row(
                tr("gui.dialog.apply.kv_active_key"),
                f"HKLM\\{active_reg_key}" if active_reg_key else tr("gui.common.unknown"),
                mono=True,
                key_width=118,
                compact=True,
            )
        )
        if stale_reg_keys:
            ignored = ", ".join(short_reg_key(k) for k in stale_reg_keys)
            sum_lay.addWidget(
                make_kv_row(
                    tr("gui.dialog.apply.kv_stale_keys"),
                    tr("gui.dialog.apply.stale_note", keys=ignored),
                    key_width=118,
                    compact=True,
                )
            )
        sum_lay.addWidget(
            make_kv_row(
                tr("gui.dialog.apply.kv_chain"),
                tr("gui.dialog.apply.chain_val", range=chain_range, size=chain_size),
                key_width=118,
                compact=True,
            )
        )
        sha_lbl = QLabel(format_sha(chain_sha256, 24))
        sha_lbl.setObjectName("monoLabel")
        sha_lbl.setToolTip(chain_sha256)
        sha_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        sum_lay.addWidget(make_kv_row(tr("gui.dialog.apply.kv_sha"), sha_lbl, key_width=118, compact=True))
        sum_lay.addWidget(
            make_kv_row(
                tr("gui.dialog.apply.kv_power"),
                f"{before_power}  →  {after_power}",
                key_width=118,
                compact=True,
            )
        )
        left.addWidget(sum_card)

        if (
            rom_vbios_version
            and live_vbios_version
            and live_vbios_version != "-"
            and rom_vbios_version.lower() != live_vbios_version.lower()
        ):
            warn_b, _ = make_banner(
                tr("gui.dialog.apply.ver_warn_msg", live=live_vbios_version, rom=rom_vbios_version),
                tone="danger",
                title=tr("gui.dialog.apply.ver_warn_title"),
                compact=True,
            )
            left.addWidget(warn_b)

        if fast_startup_enabled is True:
            fs_b, _ = make_banner(
                tr("gui.dialog.apply.fs_warn_msg"),
                tone="warn",
                title=tr("gui.dialog.apply.fs_warn_title"),
                compact=True,
            )
            left.addWidget(fs_b)
        else:
            info_b, _ = make_banner(
                tr("gui.dialog.apply.compact_note"),
                tone="info",
                title=tr("gui.dialog.apply.info_title"),
                compact=True,
            )
            left.addWidget(info_b)

        rec_b, _ = make_banner(
            tr("gui.dialog.apply.recovery_msg"),
            tone="neutral",
            title=tr("gui.dialog.apply.recovery_title"),
            compact=True,
        )
        left.addWidget(rec_b)
        left.addStretch(1)
        cols.addLayout(left, 11)

        # Right column: All 4 mandatory checkboxes + auto-reboot visible simultaneously
        right = QVBoxLayout()
        right.setSpacing(8)
        chk_card, chk_lay = make_card(tr("gui.dialog.apply.checks_card"), elevated=True, compact=True)
        chk_lay.setSpacing(7)
        self._checks: list[WrappedCheckBox] = []
        items = [
            tr("gui.dialog.apply.chk1"),
            tr("gui.dialog.apply.chk2"),
            tr("gui.dialog.apply.chk3"),
            tr("gui.dialog.apply.chk4"),
        ]
        for text in items:
            cb = WrappedCheckBox(text, font_size=12)
            cb.toggled.connect(self._update_confirm_state)
            self._checks.append(cb)
            chk_lay.addWidget(cb)
        right.addWidget(chk_card, 1)

        rb_card, rb_lay = make_card(None, compact=True)
        self.auto_reboot_checkbox = WrappedCheckBox(
            tr("gui.dialog.apply.auto_reboot"), bold=True, font_size=12
        )
        self.auto_reboot_checkbox.setChecked(True)
        self.auto_reboot_checkbox.setToolTip(tr("tip.dlg.auto_reboot"))
        rb_lay.addWidget(self.auto_reboot_checkbox)
        right.addWidget(rb_card)
        cols.addLayout(right, 10)

        root.addLayout(cols, 1)

        # Action buttons
        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.cancel_btn = QPushButton(qt_escape_amp(tr("gui.common.cancel")))
        self.cancel_btn.setMinimumHeight(34)
        self.cancel_btn.clicked.connect(self.reject)
        self.confirm_btn = QPushButton(qt_escape_amp(tr("gui.dialog.apply.confirm_btn")))
        self.confirm_btn.setObjectName("primaryButton")
        self.confirm_btn.setMinimumHeight(34)
        self.confirm_btn.setEnabled(False)
        self.confirm_btn.setToolTip(tr("tip.dlg.confirm_apply"))
        self.confirm_btn.clicked.connect(self.accept)
        btn_row.addWidget(self.cancel_btn)
        btn_row.addWidget(self.confirm_btn)
        root.addLayout(btn_row)
        self.resize(980, 480)

    def _update_confirm_state(self) -> None:
        self.confirm_btn.setEnabled(all(c.isChecked() for c in self._checks))

    @property
    def should_auto_reboot(self) -> bool:
        return self.auto_reboot_checkbox.isChecked()


class UnloadConfirmationDialog(QDialog):
    """Compact zero-scroll confirmation dialog for unloading the registry override."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        gpu_name: str = "-",
        active_reg_key: str = "-",
        fast_startup_enabled: bool | None = None,
        vbios_present: bool | None = None,
        dry_run: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("gui.dialog.unload.window_title"))
        self.setMinimumWidth(620)
        self.setModal(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(9)

        hdr = QHBoxLayout()
        t = QLabel(tr("gui.dialog.unload.title"))
        t.setStyleSheet("font-size: 15px; font-weight: 700;")
        hdr.addWidget(t)
        hdr.addStretch(1)
        if dry_run:
            hdr.addWidget(make_badge(tr("gui.common.dry_run"), "cyan"))
        root.addLayout(hdr)

        card, cl = make_card(tr("gui.dialog.unload.card"), compact=True)
        cl.addWidget(make_kv_row(tr("gui.dialog.unload.kv_gpu"), gpu_name, key_width=118, compact=True))
        cl.addWidget(
            make_kv_row(
                tr("gui.dialog.unload.kv_key"), f"HKLM\\{active_reg_key}", mono=True, key_width=118, compact=True
            )
        )
        cl.addWidget(
            make_kv_row(
                tr("gui.dialog.unload.kv_action"),
                tr("gui.dialog.unload.action_desc"),
                key_width=118,
                compact=True,
            )
        )
        root.addWidget(card)

        if vbios_present is False:
            nb, _ = make_banner(tr("gui.dialog.unload.not_present_info"), tone="info", compact=True)
            root.addWidget(nb)

        if fast_startup_enabled:
            b, _ = make_banner(tr("gui.dialog.unload.fs_warn"), tone="warn", compact=True)
            root.addWidget(b)

        chk_card, chk_lay = make_card(None, elevated=True, compact=True)
        self.confirm_chk = WrappedCheckBox(tr("gui.dialog.unload.confirm_chk"), font_size=12)
        self.confirm_chk.toggled.connect(lambda v: self.ok_btn.setEnabled(v))
        chk_lay.addWidget(self.confirm_chk)

        self.auto_reboot_checkbox = WrappedCheckBox(
            tr("gui.dialog.unload.auto_reboot"), bold=True, font_size=12
        )
        self.auto_reboot_checkbox.setChecked(True)
        chk_lay.addWidget(self.auto_reboot_checkbox)
        root.addWidget(chk_card)

        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel_btn = QPushButton(qt_escape_amp(tr("gui.common.cancel")))
        cancel_btn.setMinimumHeight(34)
        cancel_btn.clicked.connect(self.reject)
        self.ok_btn = QPushButton(qt_escape_amp(tr("gui.dialog.unload.ok_btn")))
        self.ok_btn.setObjectName("warnButton")
        self.ok_btn.setMinimumHeight(34)
        self.ok_btn.setEnabled(False)
        self.ok_btn.clicked.connect(self.accept)
        btns.addWidget(cancel_btn)
        btns.addWidget(self.ok_btn)
        root.addLayout(btns)
        self.adjustSize()

    @property
    def should_auto_reboot(self) -> bool:
        return self.auto_reboot_checkbox.isChecked()


class SpiFlashConfirmationDialog(QDialog):
    """Zero-scroll 2-column mandatory safety checklist before official signed-ROM SPI flash."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        gpu_name: str = "-",
        pci_id: str = "-",
        nvflash_path: str = "-",
        rom_path: str = "-",
        signature_status_label: str = "-",
        signature_tone: str = "cyan",
        command_preview: str = "-",
        locking_procs: list[str] | None = None,
        battery_warning: str | None = None,
        subsys_warning: str | None = None,
        dry_run: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("gui.dialog.spi.window_title"))
        self.setMinimumWidth(900)
        self.setModal(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        # Header row
        hdr = QHBoxLayout()
        title = QLabel(tr("gui.dialog.spi.title"))
        title.setStyleSheet("font-size: 15px; font-weight: 700;")
        hdr.addWidget(title)
        hdr.addStretch(1)
        if dry_run:
            hdr.addWidget(make_badge(tr("gui.common.dry_run_sim"), "cyan"))
        hdr.addWidget(make_badge(signature_status_label, signature_tone))
        root.addLayout(hdr)

        # 2-column zero-scroll body
        cols = QHBoxLayout()
        cols.setSpacing(12)

        # Left column: Summary + mitigation + warnings
        left = QVBoxLayout()
        left.setSpacing(8)
        sum_card, sum_lay = make_card(tr("gui.dialog.spi.card"), compact=True)
        sum_lay.addWidget(
            make_kv_row(tr("gui.dialog.spi.kv_gpu"), f"{gpu_name}  ({pci_id})", key_width=105, compact=True)
        )
        sum_lay.addWidget(
            make_kv_row(tr("gui.dialog.spi.kv_nvflash"), nvflash_path, mono=True, key_width=105, compact=True)
        )
        sum_lay.addWidget(
            make_kv_row(tr("gui.dialog.spi.kv_rom"), rom_path, mono=True, key_width=105, compact=True)
        )
        sum_lay.addWidget(
            make_kv_row(
                tr("gui.dialog.spi.kv_sig"),
                make_badge(signature_status_label, signature_tone),
                key_width=105,
                compact=True,
            )
        )
        cmd_row = make_kv_row(tr("gui.dialog.spi.kv_cmd"), command_preview, mono=True, key_width=105, compact=True)
        cmd_row.setToolTip(tr("tip.dlg.spi_cmd"))
        sum_lay.addWidget(cmd_row)
        left.addWidget(sum_card)

        drv_banner, _ = make_banner(
            tr("gui.dialog.spi.driver_body"),
            tone="info",
            title=tr("gui.dialog.spi.driver_title"),
            compact=True,
        )
        left.addWidget(drv_banner)

        self.locking_banner = None
        if locking_procs:
            self.locking_banner, _ = make_banner(
                tr("gui.dialog.spi.locking_body", procs=", ".join(locking_procs)),
                tone="warn",
                title=tr("gui.dialog.spi.locking_title"),
                compact=True,
            )
            left.addWidget(self.locking_banner)

        if battery_warning:
            batt_b, _ = make_banner(
                battery_warning,
                tone="danger",
                title=tr("gui.dialog.spi.battery_title"),
                compact=True,
            )
            left.addWidget(batt_b)

        if subsys_warning:
            sub_b, _ = make_banner(
                subsys_warning,
                tone="warn",
                title=tr("gui.dialog.spi.subsys_title"),
                compact=True,
            )
            left.addWidget(sub_b)

        left.addStretch(1)
        cols.addLayout(left, 11)

        # Right column: All 4 mandatory checkboxes + auto-reboot visible simultaneously
        right = QVBoxLayout()
        right.setSpacing(8)
        chk_card, chk_lay = make_card(tr("gui.dialog.spi.chk_card"), elevated=True, compact=True)
        chk_lay.setSpacing(7)
        self._checks: list[WrappedCheckBox] = []
        items = [
            tr("gui.dialog.spi.chk1"),
            tr("gui.dialog.spi.chk2"),
            tr("gui.dialog.spi.chk3"),
            tr("gui.dialog.spi.chk4"),
        ]
        for text in items:
            cb = WrappedCheckBox(text, font_size=12)
            cb.toggled.connect(self._update_confirm_state)
            self._checks.append(cb)
            chk_lay.addWidget(cb)
        right.addWidget(chk_card, 1)

        rb_card, rb_lay = make_card(None, compact=True)
        self.auto_reboot_checkbox = WrappedCheckBox(
            tr("gui.dialog.spi.auto_reboot"), bold=True, font_size=12
        )
        self.auto_reboot_checkbox.setChecked(True)
        self.auto_reboot_checkbox.setToolTip(tr("tip.dlg.auto_reboot"))
        rb_lay.addWidget(self.auto_reboot_checkbox)
        right.addWidget(rb_card)
        cols.addLayout(right, 10)

        root.addLayout(cols, 1)

        # Buttons
        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.cancel_btn = QPushButton(qt_escape_amp(tr("gui.common.cancel")))
        self.cancel_btn.setMinimumHeight(34)
        self.cancel_btn.clicked.connect(self.reject)
        self.confirm_btn = QPushButton(qt_escape_amp(tr("gui.dialog.spi.confirm_btn")))
        self.confirm_btn.setObjectName("dangerButton")
        self.confirm_btn.setMinimumHeight(34)
        self.confirm_btn.setEnabled(False)
        self.confirm_btn.setToolTip(tr("tip.dlg.confirm_spi"))
        self.confirm_btn.clicked.connect(self.accept)
        btn_row.addWidget(self.cancel_btn)
        btn_row.addWidget(self.confirm_btn)
        root.addLayout(btn_row)
        self.resize(980, 480)

    def _update_confirm_state(self) -> None:
        self.confirm_btn.setEnabled(all(c.isChecked() for c in self._checks))

    @property
    def should_auto_reboot(self) -> bool:
        return self.auto_reboot_checkbox.isChecked()


class RebootCountdownDialog(QDialog):
    """15-second live progress bar countdown dialog before Windows restart."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        seconds: int = 15,
        reason: str = "NVIDIA VBIOS Studio: Applying flashless VBIOS override",
        dry_run: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("gui.dialog.reboot.window_title"))
        self.setMinimumWidth(480)
        self.setModal(True)

        self._total = max(1, int(seconds))
        self._remaining = self._total
        self._reason = reason
        self._dry_run = dry_run
        self.reboot_triggered = False
        self.last_message = ""

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 18, 18, 18)
        root.setSpacing(12)

        hdr = QHBoxLayout()
        title = QLabel(tr("gui.dialog.reboot.title"))
        title.setStyleSheet("font-size: 16px; font-weight: 700;")
        hdr.addWidget(title)
        hdr.addStretch(1)
        if dry_run:
            hdr.addWidget(make_badge(tr("gui.dialog.reboot.dry_run_badge"), "cyan"))
        root.addLayout(hdr)

        desc = QLabel(tr("gui.dialog.reboot.desc"))
        desc.setWordWrap(True)
        desc.setObjectName("mutedLabel")
        root.addWidget(desc)

        self.countdown_label = QLabel(tr("gui.dialog.reboot.countdown", sec=self._remaining))
        self.countdown_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.countdown_label.setStyleSheet(f"font-size: 20px; font-weight: 700; color: {COLORS['amber']};")
        root.addWidget(self.countdown_label)

        self.progress = QProgressBar()
        self.progress.setRange(0, self._total)
        self.progress.setValue(self._total)
        self.progress.setFormat(tr("gui.dialog.reboot.progress_fmt"))
        root.addWidget(self.progress)

        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        self.status_label.setObjectName("mutedLabel")
        root.addWidget(self.status_label)

        btns = QHBoxLayout()
        self.cancel_btn = QPushButton(tr("gui.dialog.reboot.cancel_btn"))
        self.cancel_btn.setObjectName("dangerButton")
        self.cancel_btn.setMinimumHeight(38)
        self.cancel_btn.clicked.connect(self._on_cancel)

        self.now_btn = QPushButton(tr("gui.dialog.reboot.now_btn"))
        self.now_btn.setObjectName("primaryButton")
        self.now_btn.setMinimumHeight(38)
        self.now_btn.clicked.connect(self._trigger_reboot)

        btns.addWidget(self.cancel_btn, 2)
        btns.addWidget(self.now_btn, 1)
        root.addLayout(btns)

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._on_tick)
        self._timer.start()

    def _on_tick(self) -> None:
        self._remaining -= 1
        if self._remaining <= 0:
            self._progress_done()
            self._trigger_reboot()
            return
        self.progress.setValue(self._remaining)
        self.countdown_label.setText(tr("gui.dialog.reboot.countdown", sec=self._remaining))

    def _progress_done(self) -> None:
        self.progress.setValue(0)
        self.countdown_label.setText(tr("gui.dialog.reboot.executing"))

    def _on_cancel(self) -> None:
        self._timer.stop()
        if self._dry_run:
            _, msg = cancel_reboot(dry_run=True)
            self.last_message = tr("gui.dialog.reboot.cancelled_dry_run", msg=msg)
        else:
            self.last_message = tr("gui.dialog.reboot.cancelled_user")
        self.reboot_triggered = False
        self.reject()

    def _trigger_reboot(self) -> None:
        self._timer.stop()
        ok, msg = schedule_reboot(delay_seconds=3, reason=self._reason, dry_run=self._dry_run)
        self.last_message = msg
        self.reboot_triggered = ok
        self.status_label.setText(msg)
        self.accept()

    def closeEvent(self, event) -> None:  # noqa: N802
        self._timer.stop()
        if not self.reboot_triggered and not self.last_message:
            self.last_message = tr("gui.dialog.reboot.closed_user")
        super().closeEvent(event)


def overall_status_meta(status: str) -> tuple[str, str, str]:
    """Return (localized label, badge tone, banner tone) for VerificationReport.overall_status."""
    mapping = {
        "VERIFIED": (tr("gui.status.overall.VERIFIED"), "green", "success"),
        "VERIFIED_EC_LIMITED": (tr("gui.status.overall.VERIFIED_EC_LIMITED"), "amber", "warn"),
        "REBOOT_REQUIRED": (tr("gui.status.overall.REBOOT_REQUIRED"), "cyan", "info"),
        "UNLOADED": (tr("gui.status.overall.UNLOADED"), "muted", "neutral"),
        "FAILED": (tr("gui.status.overall.FAILED"), "red", "danger"),
    }
    return mapping.get(status, (status, "muted", "neutral"))


def check_status_meta(status: str) -> tuple[str, str]:
    return {
        "pass": (tr("gui.status.check.pass"), "green"),
        "warn": (tr("gui.status.check.warn"), "amber"),
        "fail": (tr("gui.status.check.fail"), "red"),
        "skip": (tr("gui.status.check.skip"), "muted"),
    }.get(status, (status, "muted"))


class PostRebootReportDialog(QDialog):
    """Automatic popup report shown when launched with ``--post-reboot-verify``."""

    def __init__(self, report: VerificationReport, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("gui.dialog.report.window_title"))
        self.setMinimumSize(760, 480)
        self.setModal(True)

        self.rollback_requested = False
        self.view_details_requested = False

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(9)

        label_txt, _, banner_tone = overall_status_meta(report.overall_status)
        banner_msg = tr(
            "gui.dialog.report.banner_msg",
            headline=report.headline,
            rec=report.recommended_action,
        )
        banner, _ = make_banner(
            banner_msg,
            tone=banner_tone,
            title=tr("gui.dialog.report.banner_title", label=label_txt),
        )
        root.addWidget(banner)

        # Root cause summary
        if report.root_causes:
            rc_card, rc_lay = make_card(tr("gui.dialog.report.rc_card"))
            for rc in report.root_causes:
                lbl = QLabel(f"• {rc}")
                lbl.setWordWrap(True)
                rc_lay.addWidget(lbl)
            root.addWidget(rc_card)

        # 6-point table
        tbl = QTableWidget(len(report.checks), 3)
        tbl.setHorizontalHeaderLabels(
            [
                tr("gui.dialog.report.col_check"),
                tr("gui.dialog.report.col_status"),
                tr("gui.dialog.report.col_summary"),
            ]
        )
        tbl.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        tbl.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        tbl.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        tbl.verticalHeader().setVisible(False)
        tbl.verticalHeader().setMinimumSectionSize(34)
        tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        tbl.setAlternatingRowColors(True)

        for row, chk in enumerate(report.checks):
            tbl.setItem(row, 0, QTableWidgetItem(chk.title))
            st_lbl, st_tone = check_status_meta(chk.status)
            badge = make_badge(st_lbl, st_tone)
            wrap = QWidget()
            wl = QHBoxLayout(wrap)
            wl.setContentsMargins(4, 2, 4, 2)
            wl.addWidget(badge)
            tbl.setCellWidget(row, 1, wrap)
            tbl.setItem(row, 2, QTableWidgetItem(chk.summary))
        tbl.resizeRowsToContents()
        root.addWidget(tbl, 1)

        # Buttons
        btns = QHBoxLayout()
        self.rollback_btn = QPushButton(tr("gui.dialog.report.rollback_btn"))
        self.rollback_btn.setObjectName("dangerButton")
        self.rollback_btn.clicked.connect(self._on_rollback)
        self.rollback_btn.setVisible(report.overall_status != "UNLOADED")
        btns.addWidget(self.rollback_btn)

        btns.addStretch(1)
        self.details_btn = QPushButton(tr("gui.dialog.report.details_btn"))
        self.details_btn.setObjectName("primaryButton")
        self.details_btn.clicked.connect(self._on_details)
        close_btn = QPushButton(tr("gui.common.close"))
        close_btn.clicked.connect(self.reject)
        btns.addWidget(self.details_btn)
        btns.addWidget(close_btn)
        root.addLayout(btns)

    def _on_rollback(self) -> None:
        self.rollback_requested = True
        self.accept()

    def _on_details(self) -> None:
        self.view_details_requested = True
        self.accept()
