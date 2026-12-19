# -*- mode: python ; coding: utf-8 -*-
#
# Builds a program FOLDER (onedir):
#     dist/BookScreenshot-<version>-<phase>/BookScreenshot-<version>-<phase>.exe  (+ _internal/)
# for example dist/BookScreenshot-1.0.0/. Nothing is unpacked into Temp when it starts.
# The version and phase come from src/bookscreenshot/__init__.py, so they are set in one place.
# They are also written into the executable's Details tab and hover tooltip.
# tools/make_release.py builds this and zips the folder for GitHub.

import os
import sys

sys.path.insert(0, os.path.join(SPECPATH, "src"))

import bookscreenshot  # noqa: E402
from PyInstaller.utils.win32.versioninfo import (  # noqa: E402
    FixedFileInfo,
    StringFileInfo,
    StringStruct,
    StringTable,
    VarFileInfo,
    VarStruct,
    VSVersionInfo,
)

_numbers = [int(part) for part in bookscreenshot.__version__.split(".")[:3]]
_numbers += [0] * (4 - len(_numbers))
_version_tuple = tuple(_numbers)
_display = bookscreenshot.display_version()  # "BookScreenshot v1.0.0"
_stem = bookscreenshot.executable_stem()  # "BookScreenshot-1.0.0"

_version_info = VSVersionInfo(
    ffi=FixedFileInfo(
        filevers=_version_tuple,
        prodvers=_version_tuple,
        mask=0x3F,
        flags=0x0,
        OS=0x40004,
        fileType=0x1,
        subtype=0x0,
        date=(0, 0),
    ),
    kids=[
        StringFileInfo(
            [
                StringTable(
                    "040904B0",
                    [
                        StringStruct("FileDescription", _display),
                        StringStruct("ProductName", bookscreenshot.APP_NAME),
                        StringStruct("ProductVersion", f"{bookscreenshot.__version__} {bookscreenshot.__phase__}".strip()),
                        StringStruct("FileVersion", ".".join(str(n) for n in _version_tuple)),
                        StringStruct("InternalName", bookscreenshot.APP_NAME),
                        StringStruct("OriginalFilename", _stem + ".exe"),
                        StringStruct("LegalCopyright", "MIT License"),
                    ],
                )
            ]
        ),
        VarFileInfo([VarStruct("Translation", [1033, 1200])]),
    ],
)
_version_file = os.path.join(SPECPATH, "build", "version_info.txt")
os.makedirs(os.path.dirname(_version_file), exist_ok=True)
with open(_version_file, "w", encoding="utf-8") as _handle:
    _handle.write(str(_version_info))


_python3_dll = next(
    (
        os.path.join(folder, "python3.dll")
        for folder in (sys.base_prefix, os.path.dirname(sys.executable))
        if os.path.isfile(os.path.join(folder, "python3.dll"))
    ),
    None,
)
if sys.platform == "win32" and not _python3_dll:
    raise SystemExit("python3.dll was not found next to the Python used to build; it is required.")


a = Analysis(
    ['run.py'],
    pathex=['src'],
    # python3.dll is Python's stable-ABI forwarder. Nothing inside the exe needs it, so
    # PyInstaller leaves it out, but the optional miniaudio download (_miniaudio.pyd)
    # links against it and cannot load without it.
    binaries=[(_python3_dll, '.')] if _python3_dll else [],
    datas=[
        ('BookScreenshot.ico', '.'),
        ('src/bookscreenshot/languages', 'bookscreenshot/languages'),  # translations
        ('sounds/default', 'sounds/default'),  # bundled default notification sounds
    ],
    hiddenimports=[
        'bookscreenshot.legacy_capture',
        'bookscreenshot.gui.app',
        'bookscreenshot.gui.crop_editor',
        'bookscreenshot.gui.engine',
        'bookscreenshot.gui.settings_window',
        'bookscreenshot.audio',
        'PIL.ImageTk',
        # standard library modules that the downloaded pypdf needs
        'base64',
        'binascii',
        'bisect',
        'codecs',
        'contextvars',
        'decimal',
        'hashlib',
        'inspect',
        'itertools',
        'math',
        'secrets',
        'string',
        'stringprep',
        'struct',
        'unicodedata',
        'uuid',
        'xml.dom.minidom',
        'xml.parsers.expat',
        'zlib',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # miniaudio is an optional download (Settings > Sounds); it must not be bundled.
    # MouseInfo and PyMsgBox (GPL) are optional parts of PyAutoGUI that this program never uses.
    excludes=['miniaudio', '_miniaudio', 'mouseinfo', 'pymsgbox',
              'pypdf', 'cryptography'],  # pypdf is downloaded only if the user accepts
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,  # onedir: the libraries go next to the exe, not inside it
    name=_stem,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['BookScreenshot.ico'],
    version=_version_file,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name=_stem,
)
