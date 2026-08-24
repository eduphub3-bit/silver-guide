# -*- mode: python ; coding: utf-8 -*-
"""Спецификация PyInstaller для сборки VPN Promo Studio в один файл.

Сборка:

    pip install pyinstaller
    pyinstaller vpnpromo.spec

Готовый файл появится в ``dist/``. Шрифты и пак шаблонов упаковываются внутрь
и распаковываются во временный каталог — путь к ним ищет ``core.config.resource_path``.
ffmpeg внутрь НЕ кладётся: положите его рядом в ``bin/`` или укажите путь в GUI.

Собирается один исполняемый файл — в том числе на macOS: связка «onefile + .app»
объявлена в PyInstaller устаревшей и перестанет работать в 7.0.
"""

from pathlib import Path

block_cipher = None
ROOT = Path(SPECPATH)

datas = [
    (str(ROOT / "assets" / "fonts"), "assets/fonts"),
    (str(ROOT / "templates" / "templates.json"), "templates"),
    (str(ROOT / "presets" / "default.json"), "presets"),
]

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT.parent)],
    binaries=[],
    datas=datas,
    hiddenimports=["vpnpromo.core.gui"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter", "matplotlib", "scipy", "pandas", "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets", "PySide6.QtQuick", "PySide6.QtQml",
        "PySide6.Qt3DCore", "PySide6.QtMultimedia", "PySide6.QtCharts",
    ],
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
    name="VPNPromoStudio",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=None,
)
