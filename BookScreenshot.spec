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
    # PyInstaller may leave it out, but miniaudio (_miniaudio.pyd) and the OCR download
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
        # the optional OCR module starts this program again as its worker
        'bookscreenshot.ocr',
        'bookscreenshot.ocr.worker',
        'bookscreenshot.ocr.outputs',
        'bookscreenshot.ocr.library',
        'bookscreenshot.ocr.containers',
        'bookscreenshot.gui.ocr_page',
        'bookscreenshot.gui.ocr_after',
        'bookscreenshot.ocr.estimate',
        'PIL.ImageTk',
        'miniaudio',
        '_miniaudio',
        '_cffi_backend',
        'pypdf',
        'bookscreenshot.gui.ocr_options',
        # standard library modules that the downloaded OCR packages need
        'base64',
        'binascii',
        'bisect',
        'codecs',
        'contextvars',
        'difflib',
        'decimal',
        'hashlib',
        'html',
        'html.entities',
        'html.parser',
        'inspect',
        'itertools',
        'math',
        'secrets',
        'string',
        'stringprep',
        'struct',
        'unicodedata',
        'timeit',
        'uuid',
        'xml.dom.minidom',
        'xml.sax',
        'xml.sax.handler',
        'xml.sax.saxutils',
        'xml.sax.xmlreader',
        'xml.parsers.expat',
        'zlib',
        # more of the standard library, found in the OCR packages' sources
        'ctypes.wintypes', 'msvcrt', 'winreg',
        '_ctypes', '_thread', 'abc', 'argparse', 'array', 'ast', 'atexit', 'builtins', 'bz2',
        'calendar', 'cmath', 'collections', 'collections.abc', 'concurrent.futures',
        'contextlib', 'copy', 'copyreg', 'csv', 'ctypes', 'ctypes.util', 'dataclasses',
        'datetime', 'email.header', 'email.message', 'email.parser', 'email.policy',
        'encodings', 'encodings.raw_unicode_escape', 'encodings.unicode_escape', 'enum',
        'errno', 'functools', 'gc', 'getopt', 'glob', 'graphlib', 'gzip', 'heapq', 'importlib',
        'importlib.machinery', 'importlib.metadata', 'importlib.resources',
        'importlib.resources.abc', 'importlib.util', 'io', 'json', 'keyword', 'linecache',
        'logging', 'lzma', 'mimetypes', 'mmap', 'multiprocessing', 'numbers', 'operator',
        'optparse', 'os', 'os.path', 'pathlib', 'pickle', 'pkgutil', 'platform', 'posixpath',
        'pprint', 'random', 're', 'runpy', 'shutil', 'signal', 'stat', 'statistics',
        'subprocess', 'sys', 'sysconfig', 'tarfile', 'tempfile', 'textwrap', 'threading',
        'time', 'tokenize', 'traceback', 'types', 'typing', 'urllib', 'urllib.error',
        'urllib.parse', 'urllib.request', 'warnings', 'weakref', 'webbrowser',
        'xml.etree.ElementTree', 'xml.etree.cElementTree', 'zipfile',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # MouseInfo and PyMsgBox (GPL) are optional parts of PyAutoGUI that this program never uses.
    excludes=['mouseinfo', 'pymsgbox',
              'cryptography',  # optional part of pypdf that this program does not use
              # The OCR module: downloaded only if the user accepts, never built in, even when
              # the Python that builds the program has these.
              'ketab_ocr', 'numpy', 'cv2', 'onnxruntime', 'fontTools', 'pyclipper',
              'pypdfium2', 'pypdfium2_raw', 'google', 'flatbuffers', 'pikepdf', 'lxml',
              'packaging',
              # optional extras of those, which a build computer may also have
              'huggingface_hub', 'hf_xet', 'httpx', 'httpx2', 'httpcore', 'httpcore2',
              'yaml', 'tqdm', 'click', 'pymupdf', 'fitz', 'psutil', 'setuptools', 'pluggy'],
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
