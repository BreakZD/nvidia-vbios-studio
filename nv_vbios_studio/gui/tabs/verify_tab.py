"""Tab 4: Post-Reboot Verify (6-point post-reboot verification, EC limit analysis, 1-click rollback)."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...diagnostics import PostRebootDiagnostics, load_pending_verification
from ...i18n import tr
from ...models import GpuAdapterInfo, PendingVerification, VerificationReport
from ..dialogs import check_status_meta, overall_status_meta
from ..theme import (
    COLORS,
    apply_badge_tone,
    make_badge,
    make_banner,
    make_card,
    qt_escape_amp,
    set_card_title,
)


class VerifyTab(QWidget):
    """Displays 6-point post-reboot diagnostics, root cause analysis, and event logs."""

    rollback_requested = Signal()
    status_message = Signal(str)

    _CARD_TITLE_KEYS = (
        "gui.verify.card1_title",
        "gui.verify.card2_title",
        "gui.verify.card3_title",
        "gui.verify.card4_title",
        "gui.verify.card5_title",
        "gui.verify.card6_title",
    )

    def __init__(
        self,
        workspace_root: Path,
        *,
        diagnostics: PostRebootDiagnostics,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.workspace_root = workspace_root
        self.pending_path = workspace_root / "state" / "pending_verification.json"
        self.diagnostics = diagnostics
        self._gpu: GpuAdapterInfo | None = None
        self._last_report: VerificationReport | None = None
        self._last_pending: PendingVerification | None = None
        self._check_cards: list[tuple[QLabel, QLabel, QLabel, QLabel]] = []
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

        # Overall status banner
        self.overall_frame, self.overall_lbl = make_banner(
            tr("gui.verify.overall_init_msg"),
            tone="neutral",
            title=tr("gui.verify.overall_init_title"),
            compact=True,
        )
        labels = self.overall_frame.findChildren(QLabel)
        self.overall_title_lbl = labels[0] if labels else self.overall_lbl
        root.addWidget(self.overall_frame)

        # Action toolbar
        act_row = QHBoxLayout()
        act_row.setSpacing(8)
        self.verify_btn = QPushButton(qt_escape_amp(tr("gui.verify.verify_btn")))
        self.verify_btn.setObjectName("primaryButton")
        self.verify_btn.clicked.connect(self.run_verification)
        act_row.addWidget(self.verify_btn)

        self.rollback_btn = QPushButton(qt_escape_amp(tr("gui.verify.rollback_btn")))
        self.rollback_btn.setObjectName("dangerButton")
        self.rollback_btn.clicked.connect(self.rollback_requested.emit)
        act_row.addWidget(self.rollback_btn)

        self.export_btn = QPushButton(qt_escape_amp(tr("gui.verify.export_btn")))
        self.export_btn.setEnabled(False)
        self.export_btn.clicked.connect(self._on_export_json)
        act_row.addWidget(self.export_btn)
        act_row.addStretch(1)
        root.addLayout(act_row)

        # 6-Point Diagnostic Cards Grid (2 x 3)
        grid = QGridLayout()
        grid.setSpacing(10)
        for idx, t_key in enumerate(self._CARD_TITLE_KEYS):
            card, cl = make_card(None, elevated=True)
            hdr = QHBoxLayout()
            t_lbl = QLabel(tr(t_key))
            t_lbl.setStyleSheet("font-size: 12px; font-weight: 700;")
            t_lbl.setWordWrap(True)
            badge = make_badge(tr("gui.common.waiting"), "muted")
            hdr.addWidget(t_lbl, 1)
            hdr.addWidget(badge)
            cl.addLayout(hdr)

            sum_lbl = QLabel(tr("gui.verify.card_waiting"))
            sum_lbl.setWordWrap(True)
            sum_lbl.setStyleSheet("font-size: 12px;")
            cl.addWidget(sum_lbl)

            ev_lbl = QLabel("")
            ev_lbl.setObjectName("monoLabel")
            ev_lbl.setStyleSheet(f"color: {COLORS['muted']}; font-size: 11px;")
            ev_lbl.setWordWrap(True)
            ev_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            cl.addWidget(ev_lbl)
            cl.addStretch(1)

            grid.addWidget(card, idx // 2, idx % 2)
            self._check_cards.append((t_lbl, badge, sum_lbl, ev_lbl))
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        root.addLayout(grid)

        # Side-by-side Before vs After Power Table & Root Cause panel
        mid_row = QHBoxLayout()
        mid_row.setSpacing(10)

        self.pwr_card, pwr_lay = make_card(tr("gui.verify.pwr_card"), compact=True)
        self.pwr_table = QTableWidget(3, 4)
        self._apply_pwr_headers()
        ph = self.pwr_table.horizontalHeader()
        ph.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.pwr_table.verticalHeader().setVisible(False)
        self.pwr_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.pwr_table.setAlternatingRowColors(True)
        for r, key in enumerate(
            ("gui.verify.pwr_row_default", "gui.verify.pwr_row_max", "gui.verify.pwr_row_enforced")
        ):
            self.pwr_table.setItem(r, 0, QTableWidgetItem(tr(key)))
            for c in (1, 2, 3):
                self.pwr_table.setItem(r, c, QTableWidgetItem("-"))
        self.pwr_table.setMinimumHeight(124)
        pwr_lay.addWidget(self.pwr_table)
        mid_row.addWidget(self.pwr_card, 1)

        self.rc_card, rc_lay = make_card(tr("gui.verify.rc_card"), compact=True)
        self.rc_text = QPlainTextEdit()
        self.rc_text.setReadOnly(True)
        self.rc_text.setMinimumHeight(124)
        self.rc_text.setPlaceholderText(tr("gui.verify.rc_placeholder"))
        rc_lay.addWidget(self.rc_text)
        mid_row.addWidget(self.rc_card, 1)
        root.addLayout(mid_row)

        # Evidence & Event log viewer
        self.ev_card, ev_lay = make_card(tr("gui.verify.ev_card"), compact=True)
        self.ev_text = QPlainTextEdit()
        self.ev_text.setReadOnly(True)
        self.ev_text.setMinimumHeight(120)
        ev_lay.addWidget(self.ev_text)
        root.addWidget(self.ev_card, 1)

        scroll.setWidget(content)
        outer.addWidget(scroll)
        self._apply_tooltips()

    def _apply_tooltips(self) -> None:
        self.verify_btn.setToolTip(tr("tip.verify.run"))
        self.rollback_btn.setToolTip(tr("tip.verify.rollback"))
        self.export_btn.setToolTip(tr("tip.verify.export"))
        card_tips = (
            "tip.verify.card1",
            "tip.verify.card2",
            "tip.verify.card3",
            "tip.verify.card4",
            "tip.verify.card5",
            "tip.verify.card6",
        )
        for (t_lbl, badge, sum_lbl, _), tk in zip(self._check_cards, card_tips):
            tip_txt = tr(tk)
            t_lbl.setToolTip(tip_txt)
            badge.setToolTip(tip_txt)
            sum_lbl.setToolTip(tip_txt)
        self.pwr_card.setToolTip(tr("tip.verify.pwr_table"))
        self.rc_card.setToolTip(tr("tip.verify.rc"))
        self.ev_card.setToolTip(tr("tip.verify.ev"))

    def _apply_pwr_headers(self) -> None:
        self.pwr_table.setHorizontalHeaderLabels(
            [
                tr("gui.verify.pwr_col_item"),
                tr("gui.verify.pwr_col_before"),
                tr("gui.verify.pwr_col_expected"),
                tr("gui.verify.pwr_col_after"),
            ]
        )

    def retranslate_ui(self) -> None:
        """Retranslate all Verify tab elements while preserving last diagnostic report."""
        self.verify_btn.setText(tr("gui.verify.verify_btn"))
        self.rollback_btn.setText(tr("gui.verify.rollback_btn"))
        self.export_btn.setText(tr("gui.verify.export_btn"))

        for idx, t_key in enumerate(self._CARD_TITLE_KEYS):
            t_lbl, _, _, _ = self._check_cards[idx]
            t_lbl.setText(tr(t_key))

        set_card_title(self.pwr_card, tr("gui.verify.pwr_card"))
        self._apply_pwr_headers()
        for r, key in enumerate(
            ("gui.verify.pwr_row_default", "gui.verify.pwr_row_max", "gui.verify.pwr_row_enforced")
        ):
            self.pwr_table.setItem(r, 0, QTableWidgetItem(tr(key)))
        set_card_title(self.rc_card, tr("gui.verify.rc_card"))
        self.rc_text.setPlaceholderText(tr("gui.verify.rc_placeholder"))
        set_card_title(self.ev_card, tr("gui.verify.ev_card"))
        self._apply_tooltips()

        if self._last_report is None:
            self.overall_title_lbl.setText(tr("gui.verify.overall_init_title"))
            self.overall_lbl.setText(tr("gui.verify.overall_init_msg"))
            for _, badge, sum_lbl, _ in self._check_cards:
                apply_badge_tone(badge, "muted", tr("gui.common.waiting"))
                sum_lbl.setText(tr("gui.verify.card_waiting"))
        else:
            self.display_report(self._last_report, self._last_pending)

    def update_gpu_info(self, gpu: GpuAdapterInfo | None) -> None:
        self._gpu = gpu

    def run_verification(self) -> VerificationReport | None:
        pending = load_pending_verification(self.pending_path)
        if pending is None:
            if self._gpu is None:
                QMessageBox.information(
                    self,
                    tr("gui.verify.no_pending_title"),
                    tr("gui.verify.no_pending_msg"),
                )
                return None
            pending = PendingVerification(
                action="unload",
                applied_at=0.0,
                applied_at_iso=tr("gui.verify.readonly_snapshot"),
                driver_key_subpath=self._gpu.driver_key_subpath,
                vendor_id=self._gpu.vendor_id,
                device_id=self._gpu.device_id,
                bus_id=self._gpu.bus_id,
                gpu_name=self._gpu.name,
                driver_version=self._gpu.driver_version,
                expected_chain_sha256=None,
                expected_chain_size=None,
                baseline_power_default_w=self._gpu.power_default_limit_w,
                baseline_power_max_w=self._gpu.power_max_limit_w,
                baseline_power_enforced_w=self._gpu.power_enforced_limit_w,
                fast_startup_enabled=self._gpu.fast_startup_enabled,
            )

        self._last_pending = pending
        try:
            report = self.diagnostics.verify(pending)
        except Exception as exc:
            QMessageBox.critical(self, tr("gui.verify.diag_err_title"), str(exc))
            return None

        self.display_report(report, pending)
        self.status_message.emit(
            tr("gui.verify.status_done", status=report.overall_status, headline=report.headline)
        )
        return report

    def display_report(self, report: VerificationReport, pending: PendingVerification | None = None) -> None:
        self._last_report = report
        self.export_btn.setEnabled(True)

        label_txt, _, banner_tone = overall_status_meta(report.overall_status)
        if report.overall_status in ("VERIFIED", "VERIFIED_EC_LIMITED"):
            self.rollback_btn.setObjectName("")
        else:
            self.rollback_btn.setObjectName("dangerButton")
        self.rollback_btn.style().unpolish(self.rollback_btn)
        self.rollback_btn.style().polish(self.rollback_btn)
        name_map = {
            "success": "bannerSuccess",
            "warn": "bannerWarn",
            "danger": "bannerDanger",
            "info": "bannerInfo",
            "neutral": "bannerNeutral",
        }
        self.overall_frame.setObjectName(name_map.get(banner_tone, "bannerNeutral"))
        self.overall_frame.style().unpolish(self.overall_frame)
        self.overall_frame.style().polish(self.overall_frame)
        self.overall_title_lbl.setText(tr("gui.dialog.report.banner_title", label=label_txt))
        self.overall_lbl.setText(
            tr("gui.dialog.report.banner_msg", headline=report.headline, rec=report.recommended_action)
        )

        for idx, (_, badge, sum_lbl, ev_lbl) in enumerate(self._check_cards):
            if idx < len(report.checks):
                chk = report.checks[idx]
                st_lbl, st_tone = check_status_meta(chk.status)
                apply_badge_tone(badge, st_tone, st_lbl)
                sum_lbl.setText(chk.summary)
                ev_lbl.setText("\n".join(chk.evidence[:5]))
            else:
                apply_badge_tone(badge, "muted", tr("gui.common.waiting"))
                sum_lbl.setText(tr("gui.verify.card_empty"))
                ev_lbl.setText("")

        # Power table
        p = pending or self._last_pending
        g = self._gpu

        def _fmt(v: float | None) -> str:
            return f"{v:.1f} W" if v is not None else "-"

        rows = [
            (
                p.baseline_power_default_w if p else None,
                p.expected_power_default_w if p else None,
                g.power_default_limit_w if g else None,
            ),
            (
                p.baseline_power_max_w if p else None,
                p.expected_power_max_w if p else None,
                g.power_max_limit_w if g else None,
            ),
            (
                p.baseline_power_enforced_w if p else None,
                None,
                g.power_enforced_limit_w if g else None,
            ),
        ]
        for r, (b, e, a) in enumerate(rows):
            self.pwr_table.setItem(r, 1, QTableWidgetItem(_fmt(b)))
            self.pwr_table.setItem(r, 2, QTableWidgetItem(_fmt(e)))
            self.pwr_table.setItem(r, 3, QTableWidgetItem(_fmt(a)))

        # Root cause & recommendation
        rc_lines = []
        if report.root_causes:
            rc_lines.append(tr("gui.verify.rc_hdr_causes"))
            for rc in report.root_causes:
                rc_lines.append(f"• {rc}")
            rc_lines.append("")
        rc_lines.append(tr("gui.verify.rc_hdr_action"))
        rc_lines.append(report.recommended_action)
        self.rc_text.setPlainText("\n".join(rc_lines))

        self.ev_text.setPlainText("\n".join(report.evidence_lines))

    def _on_export_json(self) -> None:
        if self._last_report is None:
            return
        out_str, _ = QFileDialog.getSaveFileName(
            self,
            tr("gui.verify.export_title"),
            str(self.workspace_root / "diagnostic_report.json"),
            tr("gui.common.json_filter"),
        )
        if not out_str:
            return
        try:
            Path(out_str).write_text(
                json.dumps(self._last_report.to_dict(), indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            self.status_message.emit(tr("gui.verify.status_exported", path=out_str))
        except OSError as exc:
            QMessageBox.critical(self, tr("gui.common.save_failed_title"), str(exc))
