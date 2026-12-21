# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller one-file windowed build specification for NVIDIA VBIOS Studio."""

from PyInstaller.utils.hooks import collect_submodules

block_cipher = None

hiddenimports = [
    *collect_submodules("nv_vbios_studio"),
    "psutil",
    "pyqtgraph",
    "pyqtgraph.graphicsItems.PlotItem",
    "pyqtgraph.graphicsItems.ViewBox",
    "pyqtgraph.graphicsItems.PlotDataItem",
    "pyqtgraph.graphicsItems.LegendItem",
    "pyqtgraph.graphicsItems.AxisItem",
    "pyqtgraph.graphicsItems.GridItem",
    "pyqtgraph.graphicsItems.GraphicsObject",
]

excludes = [
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DExtras",
    "PySide6.Qt3DAnimation",
    "PySide6.QtQuick",
    "PySide6.QtQml",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQuickControls2",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtBluetooth",
    "PySide6.QtNfc",
    "PySide6.QtPositioning",
    "PySide6.QtSensors",
    "PySide6.QtSerialPort",
    "PySide6.QtSql",
    "PySide6.QtTest",
    "matplotlib",
    "scipy",
    "pandas",
    "tkinter",
    "pytest",
]

a = Analysis(
    ["run_vbios_studio.py"],
    pathex=["."],
    binaries=[],
    datas=[
        ("nv_vbios_studio/assets/app_icon.ico", "nv_vbios_studio/assets"),
        ("nv_vbios_studio/assets/app_icon.png", "nv_vbios_studio/assets"),
        ("nv_vbios_studio/assets/check_dark.svg", "nv_vbios_studio/assets"),
        ("nv_vbios_studio/assets/chevron_down.svg", "nv_vbios_studio/assets"),
        ("nv_vbios_studio/assets/chevron_up.svg", "nv_vbios_studio/assets"),
    ],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="NVIDIA_VBIOS_Studio",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon="nv_vbios_studio/assets/app_icon.ico",
    uac_admin=False,
)
