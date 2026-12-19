"""Putting a picture on the Windows clipboard."""

from __future__ import annotations

import io
import sys
import time

from PIL import Image

from ..i18n import tr


class ClipboardError(Exception):
    pass


def dib_bytes(image: Image.Image) -> bytes:
    """The picture as a device-independent bitmap (what the clipboard's CF_DIB holds)."""
    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, "BMP")
    return buffer.getvalue()[14:]  # without the 14-byte BITMAPFILEHEADER


def is_supported() -> bool:
    return sys.platform == "win32"


def copy_image(image: Image.Image) -> None:  # pragma: no cover - needs Windows
    if not is_supported():
        raise ClipboardError(tr("Copying to the clipboard works on Windows only."))
    import ctypes
    from ctypes import wintypes

    data = dib_bytes(image)
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]

    for _attempt in range(10):  # another program may hold the clipboard for a moment
        if user32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        raise ClipboardError(tr("The clipboard is in use by another program."))
    try:
        user32.EmptyClipboard()
        handle = kernel32.GlobalAlloc(0x0002, len(data))  # GMEM_MOVEABLE
        if not handle:
            raise ClipboardError(tr("Not enough memory to copy the picture."))
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            kernel32.GlobalFree(handle)
            raise ClipboardError(tr("Could not copy the picture."))
        ctypes.memmove(pointer, data, len(data))
        kernel32.GlobalUnlock(handle)
        if not user32.SetClipboardData(8, handle):  # CF_DIB
            kernel32.GlobalFree(handle)
            raise ClipboardError(tr("Could not copy the picture."))
    finally:
        user32.CloseClipboard()
