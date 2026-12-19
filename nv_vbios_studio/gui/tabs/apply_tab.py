"""Tab 3: Safe Apply & Rollback (7-point pre-flight checks, emergency recovery files, flashless registry load/unload)."""

from __future__ import annotations

import datetime as dt
import hashlib
import os
import sys
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...diagnostics import (
    RunOnceBackend,
    save_pending_verification,
)
from ...gb20x_editor import verify_integrity
from ...gpu_probe import get_boot_time, is_admin
from ...i18n import tr
from ...models import GpuAdapterInfo, PendingVerification, PreFlightCheck
from ...registry_loader import VbiosRegistryLoader, generate_emergency_recovery
from ...rom_chain import (
    Chain,
    PayloadError,
    classify_family,
    extract_chain,
    get_family_capabilities,
    inspect_rom_universal,
)
from ..dialogs import ApplyConfirmationDialog, RebootCountdownDialog, UnloadConfirmationDialog
from ..theme import (
    COLORS,
    apply_badge_tone,
    extract_vbios_version,
    make_badge,
    make_banner,
    make_card,
    make_kv_row,
    set_banner_text,
    set_card_title,
    set_kv_key,
    short_reg_key,
)


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).astimezone().isoformat(timespec="seconds")


class ApplyTab(QWidget):
    """Flashless VBIOS registry override staging, 7-point pre-flight validation, apply & rollback."""

    state_changed = Signal()
    status_message = Signal(str)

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
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.workspace_root = workspace_root
        self.recovery_dir = workspace_root / "recovery"
        self.state_dir = workspace_root / "state"
        self.pending_path = self.state_dir / "pending_verification.json"
        self.expected_chain_path = self.state_dir / "expected_chain.bin"
        self.loader = loader
        self.runonce = runonce
        self.dry_run = dry_run

        self._gpu: GpuAdapterInfo | None = None
        self._reg_status: dict[str, Any] = {}
        self._rom_label: str = ""
        self._rom_bytes: bytes | None = None
        self._rom_meta: dict[str, Any] = {}
        self._chain: Chain | None = None
        self._chain_error: str | None = None
        self._target_family: str | None = None
        self._target_gen_label: str | None = None
        self._preflight_results: list[PreFlightCheck] = []
        self._preflight_widgets: list[tuple[QLabel, QLabel, QLabel]] = []
        self._dry_run_banner = None
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        root = QVBoxLayout(content)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        if self.dry_run:
            self._dry_run_banner, _ = make_banner(
                tr("gui.apply.dry_run_msg"),
                tone="info",
                title=tr("gui.apply.dry_run_title"),
            )
            root.addWidget(self._dry_run_banner)

        # Target ROM & Extracted Chain Card
        self.tgt_card, tgt_lay = make_card(tr("gui.apply.target_card"))
        top_btn = QHBoxLayout()
        self.pick_rom_btn = QPushButton(tr("gui.apply.pick_rom_btn"))
        self.pick_rom_btn.clicked.connect(self._on_pick_rom)
        top_btn.addWidget(self.pick_rom_btn)

        edited = self.workspace_root / "orig_backup-edited.rom"
        self.pick_edited_btn = QPushButton(tr("gui.apply.pick_edited_btn"))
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
        self.fw_policy_lbl.setStyleSheet(f"color: {COLORS['cyan']}; font-weight: 600;")
        self.fw_policy_lbl.setWordWrap(True)

        self.row_target = make_kv_row(tr("gui.apply.kv_target"), self.target_file_lbl)
        self.row_ver = make_kv_row(tr("gui.apply.kv_ver"), self.target_ver_lbl)
        self.row_chain = make_kv_row(tr("gui.apply.kv_chain"), self.chain_range_lbl)
        self.row_sha = make_kv_row(tr("gui.apply.kv_sha"), self.chain_sha_lbl)
        self.row_fw_policy = make_kv_row(tr("gui.apply.kv_fw_policy"), self.fw_policy_lbl)
        tgt_lay.addWidget(self.row_target)
        tgt_lay.addWidget(self.row_ver)
        tgt_lay.addWidget(self.row_chain)
        tgt_lay.addWidget(self.row_sha)
        tgt_lay.addWidget(self.row_fw_policy)

        self.future_optin_chk = QCheckBox(tr("gui.apply.future_optin_chk"))
        self.future_optin_chk.setStyleSheet(f"color: {COLORS['amber']}; font-weight: 600;")
        self.future_optin_chk.setVisible(False)
        self.future_optin_chk.toggled.connect(self._on_future_optin_toggled)
        tgt_lay.addWidget(self.future_optin_chk)

        root.addWidget(self.tgt_card)

        # 7-Point Pre-Flight Panel
        self.pf_card, pf_lay = make_card(tr("gui.apply.pf_card"))
        pf_grid = QGridLayout()
        pf_grid.setSpacing(8)
        for idx, t_key in enumerate(self._PREFLIGHT_TITLE_KEYS):
            badge = make_badge(tr("gui.common.waiting"), "muted")
            badge.setMinimumWidth(64)
            t_lbl = QLabel(tr(t_key))
            t_lbl.setStyleSheet("font-weight: 700; font-size: 12px;")
            d_lbl = QLabel("-")
            d_lbl.setObjectName("mutedLabel")
            d_lbl.setWordWrap(True)
            pf_grid.addWidget(badge, idx, 0, Qt.AlignmentFlag.AlignTop)
            pf_grid.addWidget(t_lbl, idx, 1, Qt.AlignmentFlag.AlignTop)
            pf_grid.addWidget(d_lbl, idx, 2)
            self._preflight_widgets.append((badge, t_lbl, d_lbl))
        pf_grid.setColumnStretch(2, 1)
        pf_lay.addLayout(pf_grid)
        root.addWidget(self.pf_card)

        # Action Buttons
        self.act_card, act_lay = make_card(tr("gui.apply.act_card"))
        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)

        self.apply_btn = QPushButton(tr("gui.apply.apply_btn"))
        self.apply_btn.setObjectName("primaryButton")
        self.apply_btn.setMinimumHeight(40)
        self.apply_btn.clicked.connect(self._on_apply)
        btn_row.addWidget(self.apply_btn, 2)

        self.unload_btn = QPushButton(tr("gui.apply.unload_btn"))
        self.unload_btn.setObjectName("dangerButton")
        self.unload_btn.setMinimumHeight(40)
        self.unload_btn.clicked.connect(self.trigger_unload)
        btn_row.addWidget(self.unload_btn, 1)

        self.recovery_btn = QPushButton(tr("gui.apply.recovery_btn"))
        self.recovery_btn.setMinimumHeight(40)
        self.recovery_btn.clicked.connect(self._on_generate_recovery)
        btn_row.addWidget(self.recovery_btn, 1)
        act_lay.addLayout(btn_row)

        self.admin_hint_lbl = QLabel("")
        self.admin_hint_lbl.setStyleSheet(f"color: {COLORS['amber']}; font-size: 11px;")
        self.admin_hint_lbl.setWordWrap(True)
        act_lay.addWidget(self.admin_hint_lbl)
        root.addWidget(self.act_card)

        # Execution Log Console
        self.log_card, log_lay = make_card(tr("gui.apply.log_card"))
        log_hdr = QHBoxLayout()
        log_hdr.addStretch(1)
        self.clear_log_btn = QPushButton(tr("gui.apply.clear_log_btn"))
        self.clear_log_btn.clicked.connect(lambda: self.log_console.clear())
        log_hdr.addWidget(self.clear_log_btn)
        log_lay.addLayout(log_hdr)

        self.log_console = QPlainTextEdit()
        self.log_console.setReadOnly(True)
        self.log_console.setMinimumHeight(180)
        self.log_console.setPlaceholderText(tr("gui.apply.log_placeholder"))
        log_lay.addWidget(self.log_console)
        root.addWidget(self.log_card, 1)

        scroll.setWidget(content)
        outer.addWidget(scroll)
        self.run_preflight()

    def retranslate_ui(self) -> None:
        """Retranslate all Apply tab elements while preserving staged ROM and logs."""
        if self._dry_run_banner is not None:
            set_banner_text(
                self._dry_run_banner,
                tr("gui.apply.dry_run_msg"),
                tr("gui.apply.dry_run_title"),
            )
        set_card_title(self.tgt_card, tr("gui.apply.target_card"))
        self.pick_rom_btn.setText(tr("gui.apply.pick_rom_btn"))
        self.pick_edited_btn.setText(tr("gui.apply.pick_edited_btn"))
        set_kv_key(self.row_target, tr("gui.apply.kv_target"))
        set_kv_key(self.row_ver, tr("gui.apply.kv_ver"))
        set_kv_key(self.row_chain, tr("gui.apply.kv_chain"))
        set_kv_key(self.row_sha, tr("gui.apply.kv_sha"))
        set_kv_key(self.row_fw_policy, tr("gui.apply.kv_fw_policy"))
        self.fw_policy_lbl.setText(tr("gui.apply.fw_policy_text"))
        self.future_optin_chk.setText(tr("gui.apply.future_optin_chk"))

        set_card_title(self.pf_card, tr("gui.apply.pf_card"))
        for idx, t_key in enumerate(self._PREFLIGHT_TITLE_KEYS):
            _, t_lbl, _ = self._preflight_widgets[idx]
            t_lbl.setText(tr(t_key))

        set_card_title(self.act_card, tr("gui.apply.act_card"))
        self.apply_btn.setText(tr("gui.apply.apply_btn"))
        self.unload_btn.setText(tr("gui.apply.unload_btn"))
        self.recovery_btn.setText(tr("gui.apply.recovery_btn"))

        set_card_title(self.log_card, tr("gui.apply.log_card"))
        self.clear_log_btn.setText(tr("gui.apply.clear_log_btn"))
        self.log_console.setPlaceholderText(tr("gui.apply.log_placeholder"))

        if self._rom_bytes is None:
            self.target_file_lbl.setText(tr("gui.apply.no_target"))
        else:
            self.target_file_lbl.setText(
                f"{self._rom_label}  ({len(self._rom_bytes):,} {tr('gui.common.bytes')})"
            )
            self._extract_chain_for_gpu()

        self.run_preflight()

    def log(self, message: str) -> None:
        stamp = dt.datetime.now().strftime("%H:%M:%S")
        self.log_console.appendPlainText(f"[{stamp}] {message}")

    def update_state(self, gpu: GpuAdapterInfo | None, reg_status: dict[str, Any] | None) -> None:
        self._gpu = gpu
        self._reg_status = reg_status or {}
        if self._rom_bytes is not None:
            self._extract_chain_for_gpu()
        self.run_preflight()

    def set_target_rom(self, label: str, raw: bytes, meta: dict[str, Any] | None = None) -> None:
        self._rom_label = label
        self._rom_bytes = raw
        self._rom_meta = dict(meta or {})
        self.target_file_lbl.setText(f"{label}  ({len(raw):,} {tr('gui.common.bytes')})")
        self._extract_chain_for_gpu()
        self.run_preflight()
        self.log(tr("gui.apply.log_rom_loaded", label=label, size=len(raw)))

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
        try:
            raw = path.read_bytes()
        except OSError as exc:
            QMessageBox.critical(self, tr("gui.common.read_failed_title"), str(exc))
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

        # 3. Active registry key mapping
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
                    tr("gui.apply.pf_key_ok", reg_key=gpu.driver_key_subpath, stale=stale_txt),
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
            badge, _, d_lbl = self._preflight_widgets[idx]
            txt, tone = status_map.get(chk.status, (chk.status, "muted"))
            apply_badge_tone(badge, tone, txt)
            d_lbl.setText(chk.detail)

        # Enable/disable apply button based on hard blockers
        has_fail = any(c.status == "fail" for c in checks)
        can_write = self.dry_run or admin_ok
        self.apply_btn.setEnabled((self._chain is not None) and (not has_fail) and can_write)
        self.unload_btn.setEnabled(bool(gpu and gpu.driver_key_subpath) and can_write)
        if not can_write:
            self.admin_hint_lbl.setText(tr("gui.apply.admin_hint_write"))
        elif has_fail:
            self.admin_hint_lbl.setText(tr("gui.apply.admin_hint_block"))
        else:
            self.admin_hint_lbl.setText("")
        return checks

    def _build_runonce_command(self) -> str:
        entry = self.workspace_root / "run_vbios_studio.py"
        exe = sys.executable
        return f'"{exe}" "{entry}" --post-reboot-verify'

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
            f"Default {b_def} / Max {b_max}"
            if (self._gpu.power_default_limit_w is not None or self._gpu.power_max_limit_w is not None)
            else na
        )
        exp_def = self._rom_meta.get("expected_power_default_w")
        exp_max = self._rom_meta.get("expected_power_max_w")
        after_pwr = (
            f"Default {exp_def:.1f}W / Max {exp_max:.1f}W"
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
