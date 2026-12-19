"""Safety confirmation, reboot countdown, and post-reboot diagnostic dialogs."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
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
    make_badge,
    make_banner,
    make_card,
    make_kv_row,
    short_reg_key,
)


class ApplyConfirmationDialog(QDialog):
    """Mandatory safety checklist dialog before writing the flashless registry override."""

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
        self.setMinimumWidth(680)
        self.setModal(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        # Title row
        hdr = QHBoxLayout()
        title = QLabel(tr("gui.dialog.apply.title"))
        title.setStyleSheet("font-size: 16px; font-weight: 700;")
        hdr.addWidget(title)
        hdr.addStretch(1)
        if dry_run:
            hdr.addWidget(make_badge(tr("gui.common.dry_run_sim"), "cyan"))
        hdr.addWidget(make_badge(resolved_action, "amber"))
        root.addLayout(hdr)

        # Scrollable body so small laptop screens never clip checkboxes
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 0, 4, 0)
        bl.setSpacing(10)

        # Target summary card
        sum_card, sum_lay = make_card(tr("gui.dialog.apply.summary_card"))
        sum_lay.addWidget(make_kv_row(tr("gui.dialog.apply.kv_gpu"), f"{gpu_name}  ({pci_id})"))
        sum_lay.addWidget(
            make_kv_row(
                tr("gui.dialog.apply.kv_driver"),
                tr("gui.dialog.apply.driver_note", ver=driver_version),
            )
        )
        sum_lay.addWidget(
            make_kv_row(
                tr("gui.dialog.apply.kv_active_key"),
                f"HKLM\\{active_reg_key}" if active_reg_key else tr("gui.common.unknown"),
                mono=True,
            )
        )
        if stale_reg_keys:
            ignored = ", ".join(short_reg_key(k) for k in stale_reg_keys)
            sum_lay.addWidget(
                make_kv_row(
                    tr("gui.dialog.apply.kv_stale_keys"),
                    tr("gui.dialog.apply.stale_note", keys=ignored),
                )
            )
        sum_lay.addWidget(make_kv_row(tr("gui.dialog.apply.kv_action"), resolved_action))
        sum_lay.addWidget(
            make_kv_row(
                tr("gui.dialog.apply.kv_chain"),
                tr("gui.dialog.apply.chain_val", range=chain_range, size=chain_size),
            )
        )
        sum_lay.addWidget(make_kv_row(tr("gui.dialog.apply.kv_sha"), chain_sha256, mono=True))
        sum_lay.addWidget(
            make_kv_row(tr("gui.dialog.apply.kv_power"), f"{before_power}  →  {after_power}")
        )
        bl.addWidget(sum_card)

        # VBIOS version mismatch warning banner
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
            )
            bl.addWidget(warn_b)

        # Fast startup warning banner
        if fast_startup_enabled is True:
            fs_b, _ = make_banner(
                tr("gui.dialog.apply.fs_warn_msg"),
                tone="warn",
                title=tr("gui.dialog.apply.fs_warn_title"),
            )
            bl.addWidget(fs_b)
        else:
            info_b, _ = make_banner(
                tr("gui.dialog.apply.info_msg"),
                tone="info",
                title=tr("gui.dialog.apply.info_title"),
            )
            bl.addWidget(info_b)

        # Recovery path hint
        rec_b, _ = make_banner(
            tr("gui.dialog.apply.recovery_msg"),
            tone="neutral",
            title=tr("gui.dialog.apply.recovery_title"),
        )
        bl.addWidget(rec_b)

        # 4 mandatory safety checkboxes
        chk_card, chk_lay = make_card(tr("gui.dialog.apply.checks_card"))
        self._checks: list[QCheckBox] = []
        items = [
            tr("gui.dialog.apply.chk1"),
            tr("gui.dialog.apply.chk2"),
            tr("gui.dialog.apply.chk3"),
            tr("gui.dialog.apply.chk4"),
        ]
        for text in items:
            cb = QCheckBox(text)
            cb.toggled.connect(self._update_confirm_state)
            self._checks.append(cb)
            chk_lay.addWidget(cb)
        bl.addWidget(chk_card)

        self.auto_reboot_checkbox = QCheckBox(tr("gui.dialog.apply.auto_reboot"))
        self.auto_reboot_checkbox.setChecked(True)
        self.auto_reboot_checkbox.setStyleSheet("font-weight: 700; padding: 4px 2px;")
        bl.addWidget(self.auto_reboot_checkbox)

        scroll.setWidget(body)
        root.addWidget(scroll, 1)

        # Action buttons
        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.cancel_btn = QPushButton(tr("gui.common.cancel"))
        self.cancel_btn.clicked.connect(self.reject)
        self.confirm_btn = QPushButton(tr("gui.dialog.apply.confirm_btn"))
        self.confirm_btn.setObjectName("primaryButton")
        self.confirm_btn.setEnabled(False)
        self.confirm_btn.clicked.connect(self.accept)
        btn_row.addWidget(self.cancel_btn)
        btn_row.addWidget(self.confirm_btn)
        root.addLayout(btn_row)

    def _update_confirm_state(self) -> None:
        self.confirm_btn.setEnabled(all(c.isChecked() for c in self._checks))

    @property
    def should_auto_reboot(self) -> bool:
        return self.auto_reboot_checkbox.isChecked()


class UnloadConfirmationDialog(QDialog):
    """Explicit confirmation dialog for unloading the registry override."""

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
        self.setMinimumWidth(560)
        self.setModal(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        hdr = QHBoxLayout()
        t = QLabel(tr("gui.dialog.unload.title"))
        t.setStyleSheet("font-size: 15px; font-weight: 700;")
        hdr.addWidget(t)
        hdr.addStretch(1)
        if dry_run:
            hdr.addWidget(make_badge(tr("gui.common.dry_run"), "cyan"))
        root.addLayout(hdr)

        card, cl = make_card(tr("gui.dialog.unload.card"))
        cl.addWidget(make_kv_row(tr("gui.dialog.unload.kv_gpu"), gpu_name))
        cl.addWidget(make_kv_row(tr("gui.dialog.unload.kv_key"), f"HKLM\\{active_reg_key}", mono=True))
        cl.addWidget(make_kv_row(tr("gui.dialog.unload.kv_action"), tr("gui.dialog.unload.action_desc")))
        root.addWidget(card)

        if vbios_present is False:
            nb, _ = make_banner(tr("gui.dialog.unload.not_present_info"), tone="info")
            root.addWidget(nb)

        if fast_startup_enabled:
            b, _ = make_banner(tr("gui.dialog.unload.fs_warn"), tone="warn")
            root.addWidget(b)

        self.confirm_chk = QCheckBox(tr("gui.dialog.unload.confirm_chk"))
        self.confirm_chk.toggled.connect(lambda v: self.ok_btn.setEnabled(v))
        root.addWidget(self.confirm_chk)

        self.auto_reboot_checkbox = QCheckBox(tr("gui.dialog.unload.auto_reboot"))
        self.auto_reboot_checkbox.setChecked(True)
        root.addWidget(self.auto_reboot_checkbox)

        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel_btn = QPushButton(tr("gui.common.cancel"))
        cancel_btn.clicked.connect(self.reject)
        self.ok_btn = QPushButton(tr("gui.dialog.unload.ok_btn"))
        self.ok_btn.setObjectName("warnButton")
        self.ok_btn.setEnabled(False)
        self.ok_btn.clicked.connect(self.accept)
        btns.addWidget(cancel_btn)
        btns.addWidget(self.ok_btn)
        root.addLayout(btns)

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
        self.setMinimumSize(760, 560)
        self.setModal(True)

        self.rollback_requested = False
        self.view_details_requested = False

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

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
