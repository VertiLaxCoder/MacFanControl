# PyInstaller spec for Mac Fan Control.
# Build with:    pyinstaller MacFanControl.spec   (or via build_installer.ps1)
#
# Produces dist\MacFanControl\MacFanControl.exe (folder bundle).
# Installer.iss then packages the entire folder into a single setup .exe.

# -*- mode: python ; coding: utf-8 -*-

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

block_cipher = None

# customtkinter ships with assets (themes JSON, fonts) and dynamic imports
# that PyInstaller can't fully discover by default.
ctk_datas   = collect_data_files("customtkinter")
ctk_imports = collect_submodules("customtkinter")
driver_datas = [
    ("drivers/inpoutx64.dll", "drivers"),
    ("drivers/inpout32.dll", "drivers"),
    ("drivers/InpOut-LICENSE.txt", "drivers"),
]

a = Analysis(
    ["fancontrol.py"],
    pathex=["."],
    binaries=[],
    datas=ctk_datas + driver_datas,
    hiddenimports=ctk_imports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # Keep the bundle small.
        "pytest", "unittest", "tests",
        "PIL.ImageQt", "PIL.ImageTk",  # we don't use these in the runtime app
    ],
    noarchive=False,
    cipher=block_cipher,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MacFanControl",
    icon="installer/app.ico",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,             # GUI app, no console window
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    uac_admin=True,            # embeds requireAdministrator manifest
    contains_ctypes=True,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="MacFanControl",
)
