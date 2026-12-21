"""CLI & GUI entry point for NVIDIA VBIOS Studio."""

from __future__ import annotations

import argparse
import inspect
import json
import os
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .gpu_probe import is_fast_startup_enabled, probe_nvidia_gpus
from .i18n import load_saved_language, set_language, tr
from .nvapi_bridge import NvApiError, read_running_vbios
from .registry_loader import VbiosRegistryLoader, WindowsRegistryBackend
from .rom_extractor import extract_rom


def _print_cli_status() -> int:
    """Strictly read-only diagnostic summary of GPU, registry keys, Fast Startup, and NvAPI."""
    gpus = probe_nvidia_gpus()
    loader = VbiosRegistryLoader(WindowsRegistryBackend())
    fast_startup = is_fast_startup_enabled()

    items: list[dict[str, Any]] = []
    for g in gpus:
        reg_info: dict[str, Any] = {}
        if g.driver_key_subpath:
            reg_info = loader.status(g.driver_key_subpath)
            # Strip raw tuple object for JSON serialization
            reg_info.pop("enable_gpu_firmware_raw", None)

        nvapi_info: dict[str, Any] = {}
        try:
            raw_vbios, meta = read_running_vbios(bus_id=g.bus_id)
            nvapi_info = {
                "ok": True,
                "length": len(raw_vbios),
                "sha256": meta.get("vbios_sha256"),
                "pci_id": meta.get("pci_id"),
                "bus_id": meta.get("bus_id"),
            }
        except NvApiError as exc:
            nvapi_info = {"ok": False, "error": str(exc)}

        items.append(
            {
                "gpu": g.to_dict(),
                "registry": reg_info,
                "nvapi_readback": nvapi_info,
            }
        )

    payload = {
        "app": "NVIDIA VBIOS Studio",
        "version": __version__,
        "read_only": True,
        "fast_startup_enabled": fast_startup,
        "gpu_count": len(gpus),
        "gpus": items,
    }

    print(tr("cli.header"))
    print(tr("cli.meta", ver=__version__, fs=fast_startup))
    for entry in items:
        gd = entry["gpu"]
        rg = entry["registry"]
        nv = entry["nvapi_readback"]
        print(
            tr(
                "cli.gpu_hdr",
                idx=gd["index"],
                name=gd["name"],
                pci=gd["pci_id_str"],
                family=gd.get("family"),
            )
        )
        sub_id = gd.get("subsystem_id")
        sub_str = f"0x{sub_id:08X}" if sub_id is not None else "N/A"
        print(
            f"  Subsystem: {sub_str} | "
            f"Bus: {gd.get('pci_bus_id')} | VBIOS: {gd.get('vbios_version')}"
        )
        print(
            tr(
                "cli.driver_line",
                ver=gd.get("driver_version"),
                sup=gd.get("driver_supported"),
                pnp=gd.get("pnp_status"),
                code=gd.get("pnp_problem_code"),
            )
        )
        print(tr("cli.active_key").format(key=gd.get("driver_key_subpath")))
        if gd.get("stale_driver_keys"):
            print(tr("cli.stale_keys", keys=", ".join(gd["stale_driver_keys"])))
        print(
            tr(
                "cli.override_line",
                present=rg.get("vbios_present"),
                size=rg.get("vbios_size"),
                fw=rg.get("enable_gpu_firmware"),
            )
        )
        print(
            tr(
                "cli.power_line",
                d=gd.get("power_default_limit_w"),
                mn=gd.get("power_min_limit_w"),
                mx=gd.get("power_max_limit_w"),
                enf=gd.get("power_enforced_limit_w"),
            )
        )
        if nv.get("ok"):
            print(
                f"  NvAPI Readback: OK ({nv['length']:,} B, SHA-256={str(nv['sha256'])[:16]}...)"
            )
        else:
            print(tr("cli.nvapi_fail", err=nv.get("error")))
        print(tr("cli.admin_line", is_admin=gd.get("is_admin")))

    print("\n--- JSON ---")
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0


def _run_cli_extract(
    *,
    gpu_index: int,
    output_path: Path,
    method: str,
    nvflash_path: Path | None,
) -> int:
    """Strictly read-only CLI extraction of the target GPU VBIOS ROM."""
    gpus = probe_nvidia_gpus()
    target = next((g for g in gpus if g.index == gpu_index), None)
    if target is None:
        print(tr("cli.extract_no_gpu", index=gpu_index))
        return 1

    out_path = output_path.expanduser().resolve()
    result = extract_rom(
        gpu=target,
        backups_dir=out_path.parent,
        method=method,
        configured_nvflash_path=nvflash_path,
        output_path=out_path,
    )
    if result.ok:
        print(
            tr(
                "cli.extract_ok",
                method=result.method,
                path=str(result.output_path),
                size=result.size,
                sha=result.sha256[:16],
            )
        )
        if result.truncation_warning:
            print(f"  [WARN] {result.truncation_warning}")
        return 0

    print(tr("cli.extract_fail", msg=result.message))
    return 1


def main(argv: list[str] | None = None) -> int:
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("--lang", choices=("en", "ko"), default=None)
    pre_args, _ = pre.parse_known_args(argv)
    set_language(pre_args.lang if pre_args.lang else load_saved_language())

    parser = argparse.ArgumentParser(
        prog="nv_vbios_studio",
        description=tr("cli.desc"),
    )
    parser.add_argument(
        "--cli-status",
        action="store_true",
        help=tr("cli.help.status"),
    )
    parser.add_argument(
        "--gpu",
        type=int,
        default=0,
        help=tr("cli.help.gpu"),
    )
    parser.add_argument(
        "--extract-rom",
        type=Path,
        default=None,
        help=tr("cli.help.extract_rom"),
    )
    parser.add_argument(
        "--extract-method",
        choices=("auto", "nvapi", "nvflash"),
        default="auto",
        help=tr("cli.help.extract_method"),
    )
    parser.add_argument(
        "--nvflash-path",
        type=Path,
        default=None,
        help=tr("cli.help.nvflash_path"),
    )
    parser.add_argument(
        "--post-reboot-verify",
        action="store_true",
        help=tr("cli.help.verify"),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help=tr("cli.help.dry_run"),
    )
    parser.add_argument(
        "--lang",
        choices=("en", "ko"),
        default=None,
        help=tr("cli.help.lang"),
    )
    args = parser.parse_args(argv)

    if args.cli_status:
        return _print_cli_status()

    if args.extract_rom is not None:
        return _run_cli_extract(
            gpu_index=args.gpu,
            output_path=args.extract_rom,
            method=args.extract_method,
            nvflash_path=args.nvflash_path,
        )

    os.environ.setdefault("QT_OPENGL", "software")
    os.environ.setdefault("QSG_RHI_BACKEND", "software")

    if os.name == "nt":
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("NVIDIAVBIOSStudio.App.1")
        except Exception:
            pass

    from PySide6.QtWidgets import QApplication

    from .gui.main_window import MainWindow
    from .gui.theme import get_app_icon, install_tooltip_delay_style

    app = QApplication(sys.argv)
    install_tooltip_delay_style(app)
    app.setApplicationName("NVIDIA VBIOS Studio")
    app.setApplicationVersion(__version__)
    app_icon = get_app_icon()
    if not app_icon.isNull():
        app.setWindowIcon(app_icon)

    win_kwargs: dict[str, Any] = {
        "post_reboot_verify": args.post_reboot_verify,
        "dry_run": args.dry_run,
    }
    if args.lang is not None and "language" in inspect.signature(MainWindow.__init__).parameters:
        win_kwargs["language"] = args.lang
    window = MainWindow(**win_kwargs)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
