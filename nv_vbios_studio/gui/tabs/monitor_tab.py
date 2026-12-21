"""Tab 5: Live Monitor (pyqtgraph dark charts, rolling 120 samples, safe runtime -pl control)."""

from __future__ import annotations

from collections import deque

import pyqtgraph as pg
from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...gpu_probe import is_admin, poll_telemetry
from ...i18n import tr
from ...models import GpuAdapterInfo, TelemetrySample
from ...reboot_manager import set_runtime_power_limit
from ..theme import (
    COLORS,
    install_wheel_guard,
    make_card,
    make_kpi_tile,
    qt_escape_amp,
    set_card_title,
    set_kpi_title,
)

MAX_SAMPLES = 120


class _TelemetryWorker(QObject):
    sample_ready = Signal(object)

    def __init__(self, gpu_index: int = 0) -> None:
        super().__init__()
        self.gpu_index = gpu_index

    def fetch(self) -> None:
        try:
            sample = poll_telemetry(self.gpu_index)
        except Exception:
            sample = TelemetrySample(timestamp=0.0)
        self.sample_ready.emit(sample)


class MonitorTab(QWidget):
    """Real-time GPU telemetry charts powered by pyqtgraph with safe nvidia-smi -pl control."""

    status_message = Signal(str)

    def __init__(self, *, dry_run: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.dry_run = dry_run
        self._gpu: GpuAdapterInfo | None = None
        self._gpu_index = 0
        self._polling_in_flight = False
        self._paused = True
        self._last_throttle = "-"

        self._t: deque[float] = deque(maxlen=MAX_SAMPLES)
        self._pwr: deque[float] = deque(maxlen=MAX_SAMPLES)
        self._enf: deque[float] = deque(maxlen=MAX_SAMPLES)
        self._maxp: deque[float] = deque(maxlen=MAX_SAMPLES)
        self._temp: deque[float] = deque(maxlen=MAX_SAMPLES)
        self._clk_gr: deque[float] = deque(maxlen=MAX_SAMPLES)
        self._clk_mem: deque[float] = deque(maxlen=MAX_SAMPLES)
        self._sample_seq = 0

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._request_poll)

        self._thread: QThread | None = None
        self._worker: _TelemetryWorker | None = None

        self._build_ui()

    def _build_ui(self) -> None:
        pg.setConfigOptions(antialias=True, background="#0E1217", foreground=COLORS["muted"])

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        root = QVBoxLayout(content)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        # Control Bar
        ctrl = QHBoxLayout()
        ctrl.setSpacing(8)
        self.toggle_btn = QPushButton(qt_escape_amp(tr("gui.monitor.start_btn")))
        self.toggle_btn.setObjectName("primaryButton")
        self.toggle_btn.clicked.connect(self.toggle_monitoring)
        ctrl.addWidget(self.toggle_btn)

        self.clear_btn = QPushButton(qt_escape_amp(tr("gui.monitor.clear_btn")))
        self.clear_btn.clicked.connect(self.clear_history)
        ctrl.addWidget(self.clear_btn)

        self.state_lbl = QLabel(tr("gui.monitor.state_paused"))
        self.state_lbl.setObjectName("mutedLabel")
        ctrl.addWidget(self.state_lbl)
        ctrl.addStretch(1)

        self.throttle_lbl = QLabel(tr("gui.monitor.throttle_fmt", val="-"))
        self.throttle_lbl.setObjectName("monoLabel")
        ctrl.addWidget(self.throttle_lbl)
        root.addLayout(ctrl)

        # KPI Tiles Row
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(8)
        self.tile_pwr, self.kpi_pwr = make_kpi_tile(tr("gui.monitor.kpi_pwr"), "-", "W")
        self.tile_tmp, self.kpi_tmp = make_kpi_tile(tr("gui.monitor.kpi_tmp"), "-", "°C")
        self.tile_gr, self.kpi_gr = make_kpi_tile(tr("gui.monitor.kpi_gr"), "-", "MHz")
        self.tile_mem, self.kpi_mem = make_kpi_tile(tr("gui.monitor.kpi_mem"), "-", "MHz")
        self.tile_util, self.kpi_util = make_kpi_tile(tr("gui.monitor.kpi_util"), "-", "%")
        self.tile_ps, self.kpi_ps = make_kpi_tile(tr("gui.monitor.kpi_ps"), "-", "")
        for tile in (self.tile_pwr, self.tile_tmp, self.tile_gr, self.tile_mem, self.tile_util, self.tile_ps):
            kpi_row.addWidget(tile, 1)
        root.addLayout(kpi_row)

        # 3 pyqtgraph charts
        self.pwr_plot = self._make_plot(tr("gui.monitor.plot_pwr_title"), "W")
        self.pwr_legend = self.pwr_plot.addLegend(offset=(10, 10))
        self.curve_pwr = self.pwr_plot.plot(
            pen=pg.mkPen(COLORS["accent"], width=2.2), name=tr("gui.monitor.curve_pwr")
        )
        self.curve_enf = self.pwr_plot.plot(
            pen=pg.mkPen(COLORS["amber"], width=1.6, style=Qt.PenStyle.DashLine),
            name=tr("gui.monitor.curve_enf"),
        )
        self.curve_max = self.pwr_plot.plot(
            pen=pg.mkPen(COLORS["crimson"], width=1.4, style=Qt.PenStyle.DotLine),
            name=tr("gui.monitor.curve_max"),
        )
        root.addWidget(self.pwr_plot)

        self.temp_plot = self._make_plot(tr("gui.monitor.plot_temp_title"), "°C")
        self.curve_temp = self.temp_plot.plot(
            pen=pg.mkPen("#F97316", width=2.2), name=tr("gui.monitor.curve_temp")
        )

        self.clk_plot = self._make_plot(tr("gui.monitor.plot_clk_title"), "MHz")
        self.clk_legend = self.clk_plot.addLegend(offset=(10, -10))
        self.clk_plot.getPlotItem().getViewBox().setDefaultPadding(0.14)
        self.curve_gr = self.clk_plot.plot(
            pen=pg.mkPen(COLORS["cyan"], width=2.0), name=tr("gui.monitor.curve_gr")
        )
        self.curve_mem = self.clk_plot.plot(
            pen=pg.mkPen("#A78BFA", width=2.0), name=tr("gui.monitor.curve_mem")
        )

        # Side-by-side Temp & Clock charts so all 3 fit cleanly on one screen
        lower_plots = QHBoxLayout()
        lower_plots.setSpacing(10)
        lower_plots.addWidget(self.temp_plot, 1)
        lower_plots.addWidget(self.clk_plot, 1)
        root.addLayout(lower_plots)

        # Safe Runtime Power Limit Control
        self.pl_card, pl_lay = make_card(tr("gui.monitor.pl_card"), compact=True)
        pl_row = QHBoxLayout()
        pl_row.setSpacing(8)
        self.pl_target_lbl = QLabel(tr("gui.monitor.pl_target_lbl"))
        pl_row.addWidget(self.pl_target_lbl)
        self.pl_spin = QDoubleSpinBox()
        self.pl_spin.setRange(10.0, 250.0)
        self.pl_spin.setSingleStep(5.0)
        self.pl_spin.setDecimals(1)
        self.pl_spin.setSuffix(" W")
        self.pl_spin.setValue(100.0)
        install_wheel_guard(self.pl_spin)
        pl_row.addWidget(self.pl_spin)

        self.pl_apply_btn = QPushButton(qt_escape_amp(tr("gui.monitor.pl_apply_btn")))
        self.pl_apply_btn.clicked.connect(self._on_apply_pl)
        pl_row.addWidget(self.pl_apply_btn)

        self.pl_range_lbl = QLabel(tr("gui.monitor.pl_range_waiting"))
        self.pl_range_lbl.setObjectName("mutedLabel")
        pl_row.addWidget(self.pl_range_lbl, 1)
        pl_lay.addLayout(pl_row)

        self.pl_note = QLabel(tr("gui.monitor.pl_note"))
        self.pl_note.setObjectName("mutedLabel")
        self.pl_note.setWordWrap(True)
        pl_lay.addWidget(self.pl_note)
        root.addWidget(self.pl_card)

        scroll.setWidget(content)
        outer.addWidget(scroll)
        self._apply_tooltips()

    def _apply_tooltips(self) -> None:
        self.toggle_btn.setToolTip(tr("tip.mon.toggle"))
        self.clear_btn.setToolTip(tr("tip.mon.clear"))
        self.throttle_lbl.setToolTip(tr("tip.mon.throttle"))
        self.tile_pwr.setToolTip(tr("tip.mon.kpi_pwr"))
        self.tile_tmp.setToolTip(tr("tip.mon.kpi_tmp"))
        self.tile_gr.setToolTip(tr("tip.mon.kpi_gr"))
        self.tile_mem.setToolTip(tr("tip.mon.kpi_mem"))
        self.tile_util.setToolTip(tr("tip.mon.kpi_util"))
        self.tile_ps.setToolTip(tr("tip.mon.kpi_ps"))
        self.pwr_plot.setToolTip(tr("tip.mon.plot_pwr"))
        self.temp_plot.setToolTip(tr("tip.mon.plot_temp"))
        self.clk_plot.setToolTip(tr("tip.mon.plot_clk"))
        self.pl_card.setToolTip(tr("tip.mon.pl_control"))

    def _make_plot(self, title: str, unit: str) -> pg.PlotWidget:
        pw = pg.PlotWidget()
        pw.setTitle(title, color=COLORS["text"], size="11pt")
        pw.setLabel("left", unit, color=COLORS["muted"])
        pw.setLabel("bottom", tr("gui.monitor.plot_x_label"), color=COLORS["muted"])
        pw.showGrid(x=True, y=True, alpha=0.18)
        pw.setMinimumHeight(155)
        pw.setMouseEnabled(x=False, y=False)
        pw.getPlotItem().getViewBox().setBorder(pg.mkPen(COLORS["border"]))
        return pw

    def _rebuild_legend(self, legend: pg.LegendItem, entries: list[tuple[pg.PlotDataItem, str]]) -> None:
        legend.clear()
        for item, label in entries:
            legend.addItem(item, label)

    def retranslate_ui(self) -> None:
        """Retranslate all Monitor tab labels, charts, and legends without dropping sample history."""
        if self._paused:
            self.toggle_btn.setText(tr("gui.monitor.start_btn"))
            self.state_lbl.setText(tr("gui.monitor.state_paused"))
        else:
            self.toggle_btn.setText(tr("gui.monitor.pause_btn"))
            self.state_lbl.setText(tr("gui.monitor.state_running"))
        self.clear_btn.setText(tr("gui.monitor.clear_btn"))
        self.throttle_lbl.setText(self._format_throttle_label(self._last_throttle))

        set_kpi_title(self.tile_pwr, tr("gui.monitor.kpi_pwr"))
        set_kpi_title(self.tile_tmp, tr("gui.monitor.kpi_tmp"))
        set_kpi_title(self.tile_gr, tr("gui.monitor.kpi_gr"))
        set_kpi_title(self.tile_mem, tr("gui.monitor.kpi_mem"))
        set_kpi_title(self.tile_util, tr("gui.monitor.kpi_util"))
        set_kpi_title(self.tile_ps, tr("gui.monitor.kpi_ps"))

        x_lbl = tr("gui.monitor.plot_x_label")
        self.pwr_plot.setTitle(tr("gui.monitor.plot_pwr_title"), color=COLORS["text"], size="11pt")
        self.pwr_plot.setLabel("bottom", x_lbl, color=COLORS["muted"])
        self._rebuild_legend(
            self.pwr_legend,
            [
                (self.curve_pwr, tr("gui.monitor.curve_pwr")),
                (self.curve_enf, tr("gui.monitor.curve_enf")),
                (self.curve_max, tr("gui.monitor.curve_max")),
            ],
        )

        self.temp_plot.setTitle(tr("gui.monitor.plot_temp_title"), color=COLORS["text"], size="11pt")
        self.temp_plot.setLabel("bottom", x_lbl, color=COLORS["muted"])

        self.clk_plot.setTitle(tr("gui.monitor.plot_clk_title"), color=COLORS["text"], size="11pt")
        self.clk_plot.setLabel("bottom", x_lbl, color=COLORS["muted"])
        self._rebuild_legend(
            self.clk_legend,
            [
                (self.curve_gr, tr("gui.monitor.curve_gr")),
                (self.curve_mem, tr("gui.monitor.curve_mem")),
            ],
        )

        set_card_title(self.pl_card, tr("gui.monitor.pl_card"))
        self.pl_target_lbl.setText(tr("gui.monitor.pl_target_lbl"))
        self.pl_apply_btn.setText(tr("gui.monitor.pl_apply_btn"))
        self.pl_note.setText(tr("gui.monitor.pl_note"))
        self._refresh_pl_range_label()
        self._apply_tooltips()

    @staticmethod
    def _format_throttle_label(raw: str) -> str:
        val = (raw or "").strip()
        if val == "0x0":
            val = tr("gui.monitor.throttle_none")
        return tr("gui.monitor.throttle_fmt", val=val or "-")

    def _refresh_pl_range_label(self) -> None:
        gpu = self._gpu
        if gpu is None:
            self.pl_range_lbl.setText(tr("gui.monitor.pl_range_none"))
            return
        lo = gpu.power_min_limit_w if gpu.power_min_limit_w is not None else 10.0
        hi = gpu.power_max_limit_w if gpu.power_max_limit_w is not None else 250.0
        if hi < lo:
            hi = lo
        enf_txt = f"{gpu.power_enforced_limit_w:.1f} W" if gpu.power_enforced_limit_w is not None else tr("gui.common.na")
        self.pl_range_lbl.setText(tr("gui.monitor.pl_range_fmt", lo=lo, hi=hi, enf=enf_txt))

    def update_gpu_info(self, gpu: GpuAdapterInfo | None) -> None:
        self._gpu = gpu
        if gpu is None:
            self.pl_range_lbl.setText(tr("gui.monitor.pl_range_none"))
            return
        self._gpu_index = gpu.index
        lo = gpu.power_min_limit_w if gpu.power_min_limit_w is not None else 10.0
        hi = gpu.power_max_limit_w if gpu.power_max_limit_w is not None else 250.0
        if hi < lo:
            hi = lo
        self.pl_spin.setRange(lo, hi)
        if gpu.power_enforced_limit_w is not None:
            self.pl_spin.setValue(max(lo, min(hi, gpu.power_enforced_limit_w)))
        self._refresh_pl_range_label()

    def start_monitoring(self) -> None:
        if not self._paused:
            return
        self._paused = False
        self.toggle_btn.setText(tr("gui.monitor.pause_btn"))
        self.toggle_btn.setObjectName("warnButton")
        self.toggle_btn.style().unpolish(self.toggle_btn)
        self.toggle_btn.style().polish(self.toggle_btn)
        self.state_lbl.setText(tr("gui.monitor.state_running"))
        self._timer.start()
        self._request_poll()

    def pause_monitoring(self) -> None:
        self._paused = True
        self._timer.stop()
        self.toggle_btn.setText(tr("gui.monitor.start_btn"))
        self.toggle_btn.setObjectName("primaryButton")
        self.toggle_btn.style().unpolish(self.toggle_btn)
        self.toggle_btn.style().polish(self.toggle_btn)
        self.state_lbl.setText(tr("gui.monitor.state_paused"))

    def toggle_monitoring(self) -> None:
        if self._paused:
            self.start_monitoring()
        else:
            self.pause_monitoring()

    def clear_history(self) -> None:
        self._t.clear()
        self._pwr.clear()
        self._enf.clear()
        self._maxp.clear()
        self._temp.clear()
        self._clk_gr.clear()
        self._clk_mem.clear()
        self._sample_seq = 0
        self._last_throttle = "-"
        self.curve_pwr.setData([], [])
        self.curve_enf.setData([], [])
        self.curve_max.setData([], [])
        self.curve_temp.setData([], [])
        self.curve_gr.setData([], [])
        self.curve_mem.setData([], [])
        self.kpi_pwr.setText("-")
        self.kpi_tmp.setText("-")
        self.kpi_gr.setText("-")
        self.kpi_mem.setText("-")
        self.kpi_util.setText("-")
        self.kpi_ps.setText("-")
        self.throttle_lbl.setText(tr("gui.monitor.throttle_fmt", val="-"))

    def _request_poll(self) -> None:
        if self._paused or self._polling_in_flight:
            return
        self._polling_in_flight = True
        thread = QThread(self)
        worker = _TelemetryWorker(self._gpu_index)
        worker.moveToThread(thread)
        thread.started.connect(worker.fetch)
        worker.sample_ready.connect(self._on_sample)
        worker.sample_ready.connect(thread.quit)
        thread.finished.connect(self._on_worker_finished)
        self._thread = thread
        self._worker = worker
        thread.start()

    def _on_worker_finished(self) -> None:
        self._polling_in_flight = False
        if self._worker is not None:
            self._worker.deleteLater()
            self._worker = None
        if self._thread is not None:
            self._thread.deleteLater()
            self._thread = None

    def _on_sample(self, sample: TelemetrySample) -> None:
        all_none = (
            sample.power_draw_w is None
            and sample.temperature_c is None
            and sample.gpu_clock_mhz is None
            and sample.mem_clock_mhz is None
        )
        if all_none:
            na = tr("gui.common.na")
            self.state_lbl.setText(tr("gui.monitor.state_offline"))
            self.kpi_pwr.setText(na)
            self.kpi_tmp.setText(na)
            self.kpi_gr.setText(na)
            self.kpi_mem.setText(na)
            self.kpi_util.setText("-/-")
            self.kpi_ps.setText(na)
            return

        if not self._paused:
            self.state_lbl.setText(tr("gui.monitor.state_running"))

        self._sample_seq += 1
        self._t.append(float(self._sample_seq))
        self._pwr.append(sample.power_draw_w if sample.power_draw_w is not None else 0.0)
        self._enf.append(sample.power_enforced_limit_w if sample.power_enforced_limit_w is not None else 0.0)
        self._maxp.append(sample.power_max_limit_w if sample.power_max_limit_w is not None else 0.0)
        self._temp.append(sample.temperature_c if sample.temperature_c is not None else 0.0)
        self._clk_gr.append(sample.gpu_clock_mhz if sample.gpu_clock_mhz is not None else 0.0)
        self._clk_mem.append(sample.mem_clock_mhz if sample.mem_clock_mhz is not None else 0.0)

        xs = list(self._t)
        self.curve_pwr.setData(xs, list(self._pwr))
        self.curve_enf.setData(xs, list(self._enf))
        self.curve_max.setData(xs, list(self._maxp))
        self.curve_temp.setData(xs, list(self._temp))
        self.curve_gr.setData(xs, list(self._clk_gr))
        self.curve_mem.setData(xs, list(self._clk_mem))

        na = tr("gui.common.na")
        self.kpi_pwr.setText(f"{sample.power_draw_w:.1f}" if sample.power_draw_w is not None else na)
        self.kpi_tmp.setText(f"{sample.temperature_c:.0f}" if sample.temperature_c is not None else na)
        self.kpi_gr.setText(f"{sample.gpu_clock_mhz:.0f}" if sample.gpu_clock_mhz is not None else na)
        self.kpi_mem.setText(f"{sample.mem_clock_mhz:.0f}" if sample.mem_clock_mhz is not None else na)
        gu = f"{sample.gpu_util_pct:.0f}" if sample.gpu_util_pct is not None else "-"
        mu = f"{sample.mem_util_pct:.0f}" if sample.mem_util_pct is not None else "-"
        self.kpi_util.setText(f"{gu}/{mu}")
        self.kpi_ps.setText(sample.pstate or na)
        self._last_throttle = sample.throttle_reasons or "0x0"
        self.throttle_lbl.setText(self._format_throttle_label(self._last_throttle))

    def _on_apply_pl(self) -> None:
        watts = self.pl_spin.value()
        if self.dry_run:
            QMessageBox.information(
                self,
                tr("gui.common.dry_run_sim"),
                tr("gui.monitor.pl_dry_run_msg", idx=self._gpu_index, watts=watts),
            )
            return
        if not is_admin():
            QMessageBox.warning(
                self,
                tr("gui.common.admin_required_title"),
                tr("gui.monitor.pl_admin_msg"),
            )
            return
        ok, msg = set_runtime_power_limit(watts, self._gpu_index)
        if ok:
            self.status_message.emit(tr("gui.monitor.pl_status_ok", watts=watts))
            QMessageBox.information(self, tr("gui.monitor.pl_ok_title"), msg)
        else:
            QMessageBox.warning(self, tr("gui.monitor.pl_fail_title"), msg)

    def shutdown(self) -> None:
        self._timer.stop()
        self._paused = True
        thread = self._thread
        if thread is not None:
            try:
                if thread.isRunning():
                    thread.quit()
                    thread.wait(3000)
            except RuntimeError:
                pass
            self._thread = None
