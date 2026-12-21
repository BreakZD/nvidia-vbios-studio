"""Main application window wiring all 5 dark-theme tabs for NVIDIA VBIOS Studio."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QStatusBar,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..diagnostics import (
    InMemoryRunOnceBackend,
    PostRebootDiagnostics,
    RunOnceBackend,
    WindowsRunOnceBackend,
)
from ..gpu_probe import probe_nvidia_gpus
from ..i18n import (
    LANG_LABELS,
    SUPPORTED_LANGS,
    get_language,
    load_saved_language,
    set_language,
    tr,
)
from ..models import GpuAdapterInfo
from ..nvapi_bridge import unload_nvapi
from ..registry_loader import InMemoryRegistryBackend, VbiosRegistryLoader, WindowsRegistryBackend
from ..rom_extractor import find_nvflash_executable
from .dialogs import PostRebootReportDialog
from .tabs import ApplyTab, DashboardTab, EditorTab, MonitorTab, VerifyTab
from .theme import (
    APP_QSS,
    COLORS,
    apply_badge_tone,
    default_workspace_root,
    get_app_icon,
    install_tooltip_delay_style,
    install_wheel_guard,
    make_badge,
    qt_escape_amp,
    short_reg_key,
)


class MainWindow(QMainWindow):
    """Top-level NVIDIA VBIOS Studio desktop window."""

    TAB_DASHBOARD = 0
    TAB_EDITOR = 1
    TAB_APPLY = 2
    TAB_VERIFY = 3
    TAB_MONITOR = 4

    def __init__(
        self,
        *,
        post_reboot_verify: bool = False,
        loader: VbiosRegistryLoader | None = None,
        runonce: RunOnceBackend | None = None,
        diagnostics: PostRebootDiagnostics | None = None,
        dry_run: bool = False,
        workspace_root: Path | None = None,
        auto_probe: bool = True,
        language: str | None = None,
        settings_path: Path | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.dry_run = dry_run
        self.post_reboot_verify = post_reboot_verify
        self.workspace_root = Path(workspace_root) if workspace_root else default_workspace_root()
        self._settings_path = settings_path

        # Initialize runtime language before building UI widgets
        if language is not None:
            set_language(language, persist=False)
        else:
            set_language(load_saved_language(settings_path), persist=False)

        # Safe default DI: dry_run NEVER touches real HKLM or RunOnce
        if loader is not None:
            self.loader = loader
        elif dry_run:
            self.loader = VbiosRegistryLoader(InMemoryRegistryBackend())
        else:
            self.loader = VbiosRegistryLoader(WindowsRegistryBackend())

        if runonce is not None:
            self.runonce = runonce
        elif dry_run:
            self.runonce = InMemoryRunOnceBackend()
        else:
            self.runonce = WindowsRunOnceBackend()

        if diagnostics is not None:
            self.diagnostics = diagnostics
        else:
            self.diagnostics = PostRebootDiagnostics(registry_backend=self.loader.backend)

        self._gpus: list[GpuAdapterInfo] = []
        self._selected_gpu_index: int = 0
        self._gpu: GpuAdapterInfo | None = None
        self._active_gpu: GpuAdapterInfo | None = None
        self._reg_status: dict[str, Any] = {}
        self._closed = False
        self._has_probed = False
        self._monitor_was_running_before_quiesce = False

        self.resize(1240, 860)
        self.setMinimumSize(1060, 720)
        app_inst = QApplication.instance()
        if isinstance(app_inst, QApplication):
            install_tooltip_delay_style(app_inst)
        app_icon = get_app_icon()
        if not app_icon.isNull():
            self.setWindowIcon(app_icon)
        self.setStyleSheet(APP_QSS)

        self._build_ui()
        self._apply_window_title()
        self._wire_signals()

        self._init_timer: QTimer | None = None
        if auto_probe:
            self._init_timer = QTimer(self)
            self._init_timer.setSingleShot(True)
            self._init_timer.timeout.connect(self._on_deferred_startup)
            self._init_timer.start(50)

        if self.post_reboot_verify:
            self.tabs.setCurrentIndex(self.TAB_VERIFY)

    def _apply_window_title(self) -> None:
        key = "gui.window.title_dry_run" if self.dry_run else "gui.window.title"
        self.setWindowTitle(tr(key, ver=__version__))

    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("centralWidget")
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Header bar
        header = QFrame()
        header.setObjectName("headerBar")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(18, 12, 18, 12)
        hl.setSpacing(12)

        brand_dot = QLabel("●")
        brand_dot.setStyleSheet(f"color: {COLORS['accent']}; font-size: 16px;")
        hl.addWidget(brand_dot)

        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        self.app_title_lbl = QLabel(tr("gui.window.app_title", ver=__version__))
        self.app_title_lbl.setObjectName("appTitle")
        self.app_subtitle_lbl = QLabel(tr("gui.window.app_subtitle"))
        self.app_subtitle_lbl.setObjectName("appSubtitle")
        title_col.addWidget(self.app_title_lbl)
        title_col.addWidget(self.app_subtitle_lbl)
        hl.addLayout(title_col)

        hl.addStretch(1)

        # Header status pills
        self.hdr_gpu_lbl = QLabel(tr("gui.window.hdr_gpu_waiting"))
        self.hdr_gpu_lbl.setStyleSheet("font-size: 12px; font-weight: 600;")
        hl.addWidget(self.hdr_gpu_lbl)

        self.hdr_driver_pill = make_badge(tr("gui.window.hdr_driver_init"), "muted")
        self.hdr_regkey_pill = make_badge(tr("gui.window.hdr_key_init"), "muted")
        self.hdr_override_pill = make_badge(tr("gui.window.hdr_override_init"), "muted")
        hl.addWidget(self.hdr_driver_pill)
        hl.addWidget(self.hdr_regkey_pill)
        hl.addWidget(self.hdr_override_pill)
        if self.dry_run:
            self.hdr_dry_run_pill = make_badge(tr("gui.common.dry_run"), "cyan")
            hl.addWidget(self.hdr_dry_run_pill)
        else:
            self.hdr_dry_run_pill = None

        # Sleek runtime language selector
        self.lang_combo = QComboBox()
        self.lang_combo.setObjectName("langCombo")
        self.lang_combo.setToolTip(tr("gui.window.lang_tooltip"))
        self.lang_combo.setMinimumWidth(96)
        install_wheel_guard(self.lang_combo)
        self.lang_combo.setStyleSheet(
            f"QComboBox#langCombo {{ background-color: {COLORS['elevated']}; "
            f"border: 1px solid {COLORS['border_strong']}; border-radius: 6px; "
            f"padding: 3px 10px; font-size: 11px; font-weight: 600; }}"
            f"QComboBox#langCombo:hover {{ border-color: {COLORS['accent']}; }}"
        )
        for code in SUPPORTED_LANGS:
            self.lang_combo.addItem(LANG_LABELS[code], code)
        self._sync_lang_combo()
        hl.addWidget(self.lang_combo)

        root.addWidget(header)

        # 5 Tabs
        self.tabs = QTabWidget()
        self.dashboard_tab = DashboardTab(
            self.workspace_root,
            dry_run=self.dry_run,
            settings_path=self._settings_path,
        )
        self.editor_tab = EditorTab(self.workspace_root)
        self.apply_tab = ApplyTab(
            self.workspace_root,
            loader=self.loader,
            runonce=self.runonce,
            dry_run=self.dry_run,
            nvflash_path_getter=self._get_nvflash_executable,
        )
        self.verify_tab = VerifyTab(self.workspace_root, diagnostics=self.diagnostics)
        self.monitor_tab = MonitorTab(dry_run=self.dry_run)

        self.tabs.addTab(self.dashboard_tab, qt_escape_amp(tr("gui.tab.dashboard")))
        self.tabs.addTab(self.editor_tab, qt_escape_amp(tr("gui.tab.editor")))
        self.tabs.addTab(self.apply_tab, qt_escape_amp(tr("gui.tab.apply")))
        self.tabs.addTab(self.verify_tab, qt_escape_amp(tr("gui.tab.verify")))
        self.tabs.addTab(self.monitor_tab, qt_escape_amp(tr("gui.tab.monitor")))
        root.addWidget(self.tabs, 1)

        self.setCentralWidget(central)

        sb = QStatusBar()
        self.setStatusBar(sb)
        self._apply_tooltips()
        self._show_ready_status()

    def _apply_tooltips(self) -> None:
        self.hdr_gpu_lbl.setToolTip(tr("tip.hdr.gpu"))
        self.hdr_driver_pill.setToolTip(tr("tip.hdr.driver"))
        self.hdr_regkey_pill.setToolTip(tr("tip.hdr.regkey"))
        self.hdr_override_pill.setToolTip(tr("tip.hdr.override"))
        self.lang_combo.setToolTip(tr("gui.window.lang_tooltip"))
        self.tabs.setTabToolTip(self.TAB_DASHBOARD, tr("tip.tab.dashboard"))
        self.tabs.setTabToolTip(self.TAB_EDITOR, tr("tip.tab.editor"))
        self.tabs.setTabToolTip(self.TAB_APPLY, tr("tip.tab.apply"))
        self.tabs.setTabToolTip(self.TAB_VERIFY, tr("tip.tab.verify"))
        self.tabs.setTabToolTip(self.TAB_MONITOR, tr("tip.tab.monitor"))

    def _sync_lang_combo(self) -> None:
        cur = get_language()
        idx = self.lang_combo.findData(cur)
        if idx >= 0:
            self.lang_combo.blockSignals(True)
            self.lang_combo.setCurrentIndex(idx)
            self.lang_combo.blockSignals(False)

    def _show_ready_status(self) -> None:
        key = "gui.window.status_ready_dry_run" if self.dry_run else "gui.window.status_ready"
        self._set_status(tr(key, ver=__version__))

    def _on_language_changed(self, index: int) -> None:
        code = self.lang_combo.itemData(index)
        if not code:
            return
        persist = (not self.dry_run) or (self._settings_path is not None)
        set_language(str(code), persist=persist, settings_path=self._settings_path)
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        """Live-retranslate the main window, header, tab titles, status bar, and all 5 tabs."""
        self._sync_lang_combo()
        self._apply_window_title()
        self.app_title_lbl.setText(tr("gui.window.app_title", ver=__version__))
        self.app_subtitle_lbl.setText(tr("gui.window.app_subtitle"))
        self.lang_combo.setToolTip(tr("gui.window.lang_tooltip"))
        if self.hdr_dry_run_pill is not None:
            apply_badge_tone(self.hdr_dry_run_pill, "cyan", tr("gui.common.dry_run"))

        if self._has_probed:
            self._update_header_pills()
            if self._gpu:
                self._set_status(
                    tr(
                        "gui.window.status_detected",
                        name=self._gpu.name,
                        pci=self._gpu.pci_id_str,
                        drv=self._gpu.driver_version,
                        reg_key=short_reg_key(self._gpu.driver_key_subpath),
                    )
                )
            else:
                self._set_status(tr("gui.window.status_no_gpu"))
        else:
            self.hdr_gpu_lbl.setText(tr("gui.window.hdr_gpu_waiting"))
            apply_badge_tone(self.hdr_driver_pill, "muted", tr("gui.window.hdr_driver_init"))
            apply_badge_tone(self.hdr_regkey_pill, "muted", tr("gui.window.hdr_key_init"))
            apply_badge_tone(self.hdr_override_pill, "muted", tr("gui.window.hdr_override_init"))
            self._show_ready_status()

        self.tabs.setTabText(self.TAB_DASHBOARD, qt_escape_amp(tr("gui.tab.dashboard")))
        self.tabs.setTabText(self.TAB_EDITOR, qt_escape_amp(tr("gui.tab.editor")))
        self.tabs.setTabText(self.TAB_APPLY, qt_escape_amp(tr("gui.tab.apply")))
        self.tabs.setTabText(self.TAB_VERIFY, qt_escape_amp(tr("gui.tab.verify")))
        self.tabs.setTabText(self.TAB_MONITOR, qt_escape_amp(tr("gui.tab.monitor")))
        self._apply_tooltips()

        self.dashboard_tab.retranslate_ui()
        self.editor_tab.retranslate_ui()
        self.apply_tab.retranslate_ui()
        self.verify_tab.retranslate_ui()
        self.monitor_tab.retranslate_ui()

    def _wire_signals(self) -> None:
        self.lang_combo.currentIndexChanged.connect(self._on_language_changed)

        self.dashboard_tab.refresh_requested.connect(self.refresh_system_status)
        self.dashboard_tab.gpu_selected.connect(self._on_gpu_selected)
        self.dashboard_tab.rom_loaded.connect(self._on_rom_loaded_from_dashboard)
        self.dashboard_tab.status_message.connect(self._set_status)
        self.dashboard_tab.relaunch_succeeded.connect(self._on_relaunch_succeeded)

        self.editor_tab.send_to_apply.connect(self._on_send_to_apply)
        self.editor_tab.status_message.connect(self._set_status)

        self.apply_tab.state_changed.connect(self.refresh_system_status)
        self.apply_tab.status_message.connect(self._set_status)
        self.apply_tab.quiesce_gpu_requested.connect(self._on_quiesce_gpu_for_flash)
        self.apply_tab.resume_gpu_requested.connect(self._on_resume_gpu_after_flash)

        self.verify_tab.rollback_requested.connect(self._on_rollback_from_verify)
        self.verify_tab.status_message.connect(self._set_status)

        self.monitor_tab.status_message.connect(self._set_status)
        self.tabs.currentChanged.connect(self._on_tab_changed)

    def _set_status(self, msg: str) -> None:
        self.statusBar().showMessage(msg)

    def _on_deferred_startup(self) -> None:
        if self._closed:
            return
        self.refresh_system_status()
        if self.post_reboot_verify:
            self._run_post_reboot_popup()

    def _run_post_reboot_popup(self) -> None:
        self.tabs.setCurrentIndex(self.TAB_VERIFY)
        report = self.verify_tab.run_verification()
        if report is None:
            return
        dlg = PostRebootReportDialog(report, self)
        dlg.exec()
        if dlg.rollback_requested:
            self._on_rollback_from_verify()
        elif dlg.view_details_requested:
            self.tabs.setCurrentIndex(self.TAB_VERIFY)

    def _apply_active_gpu(self, gpu: GpuAdapterInfo | None) -> None:
        self._active_gpu = gpu
        self._gpu = gpu
        if gpu is not None:
            self._selected_gpu_index = gpu.index
        if gpu and gpu.driver_key_subpath:
            try:
                self._reg_status = self.loader.status(gpu.driver_key_subpath)
            except Exception:
                self._reg_status = {}
        else:
            self._reg_status = {}

        self._update_header_pills()
        self.dashboard_tab.update_state(gpu, self._reg_status)
        self.editor_tab.set_gpu_info(gpu)
        self.apply_tab.update_state(gpu, self._reg_status)
        self.verify_tab.update_gpu_info(gpu)
        self.monitor_tab.update_gpu_info(gpu)

        if gpu:
            self._set_status(
                tr(
                    "gui.window.status_detected",
                    name=gpu.name,
                    pci=gpu.pci_id_str,
                    drv=gpu.driver_version,
                    reg_key=short_reg_key(gpu.driver_key_subpath),
                )
            )
        else:
            self._set_status(tr("gui.window.status_no_gpu"))

    def _on_gpu_selected(self, gpu_index: int) -> None:
        if not self._gpus:
            return
        selected = next((g for g in self._gpus if g.index == gpu_index), None)
        if selected is None and 0 <= gpu_index < len(self._gpus):
            selected = self._gpus[gpu_index]
        if selected is None:
            selected = self._gpus[0]
        self._apply_active_gpu(selected)

    def refresh_system_status(self) -> None:
        """Probe active GPUs and read registry override status (strictly read-only)."""
        self._has_probed = True
        try:
            gpus = probe_nvidia_gpus()
        except Exception as exc:
            self._set_status(tr("gui.window.status_probe_err", err=exc))
            gpus = []

        self._gpus = list(gpus)
        selected = next((g for g in self._gpus if g.index == self._selected_gpu_index), None)
        if selected is None and self._gpus:
            selected = self._gpus[0]
            self._selected_gpu_index = selected.index

        self.dashboard_tab.set_gpus(self._gpus, selected_index=self._selected_gpu_index)
        self._apply_active_gpu(selected)

    def _update_header_pills(self) -> None:
        if self._gpu is None:
            self.hdr_gpu_lbl.setText(tr("gui.window.hdr_gpu_none"))
            apply_badge_tone(self.hdr_driver_pill, "red", tr("gui.window.hdr_driver_none"))
            apply_badge_tone(self.hdr_regkey_pill, "red", tr("gui.window.hdr_key_none"))
            apply_badge_tone(self.hdr_override_pill, "muted", tr("gui.common.unknown"))
            return

        self.hdr_gpu_lbl.setText(f"{self._gpu.name}  ({self._gpu.pci_id_str})")
        if self._gpu.driver_supported:
            apply_badge_tone(
                self.hdr_driver_pill, "green", tr("gui.window.hdr_driver_val", ver=self._gpu.driver_version)
            )
        else:
            apply_badge_tone(
                self.hdr_driver_pill,
                "red",
                tr("gui.window.hdr_driver_val", ver=self._gpu.driver_version or "-"),
            )

        if self._gpu.driver_key_subpath:
            apply_badge_tone(
                self.hdr_regkey_pill,
                "cyan",
                tr("gui.window.hdr_key_active", reg_key=short_reg_key(self._gpu.driver_key_subpath)),
            )
        else:
            apply_badge_tone(self.hdr_regkey_pill, "red", tr("gui.window.hdr_key_unknown"))

        if self._reg_status.get("vbios_present"):
            apply_badge_tone(self.hdr_override_pill, "green", tr("gui.window.hdr_override_on"))
        else:
            apply_badge_tone(self.hdr_override_pill, "muted", tr("gui.window.hdr_override_off"))

    def _on_rom_loaded_from_dashboard(self, path_str: str, raw: bytes) -> None:
        self.editor_tab.load_rom_bytes(path_str, raw)
        self.tabs.setCurrentIndex(self.TAB_EDITOR)

    def _on_send_to_apply(self, label: str, raw: bytes, meta: dict[str, Any]) -> None:
        self.apply_tab.set_target_rom(label, raw, meta)
        self.tabs.setCurrentIndex(self.TAB_APPLY)
        self._set_status(tr("gui.window.status_sent_apply", label=label))

    def _on_rollback_from_verify(self) -> None:
        self.tabs.setCurrentIndex(self.TAB_APPLY)
        self.apply_tab.trigger_unload()

    def _get_nvflash_executable(self) -> Path | None:
        return find_nvflash_executable(
            configured_path=self.dashboard_tab._configured_nvflash_path,
            workspace_root=self.workspace_root,
        )

    def _on_quiesce_gpu_for_flash(self) -> None:
        self._monitor_was_running_before_quiesce = not self.monitor_tab._paused
        self.dashboard_tab.set_flash_busy(True)
        self.monitor_tab.shutdown()
        if not self.dry_run:
            try:
                unload_nvapi()
            except Exception:
                pass

    def _on_resume_gpu_after_flash(self) -> None:
        self.dashboard_tab.set_flash_busy(False)
        if self._monitor_was_running_before_quiesce and not self._closed:
            self._monitor_was_running_before_quiesce = False
            self.monitor_tab.start_monitoring()

    def _on_tab_changed(self, index: int) -> None:
        if index != self.TAB_MONITOR:
            self.monitor_tab.pause_monitoring()

    def _on_relaunch_succeeded(self) -> None:
        if self.apply_tab.is_flash_in_flight:
            return
        self.close()
        app_inst = QApplication.instance()
        if app_inst is not None:
            QTimer.singleShot(50, app_inst.quit)

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.apply_tab.is_flash_in_flight:
            event.ignore()
            QMessageBox.warning(
                self,
                tr("gui.window.flash_close_block_title"),
                tr("gui.window.flash_close_block_msg"),
            )
            return
        self._closed = True
        if self._init_timer is not None:
            self._init_timer.stop()
        self.apply_tab.shutdown()
        self.monitor_tab.shutdown()
        super().closeEvent(event)
