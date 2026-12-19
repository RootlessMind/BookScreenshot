"""Turning the main Windows display between landscape and portrait.

Reader profiles differ for the two orientations, so being able to turn the screen from this
program saves a trip to the Windows display settings. Only the main display is turned, the one
that is captured.
"""

from __future__ import annotations

import ctypes
import logging
import sys

from .i18n import tr

LOGGER = logging.getLogger("bookscreenshot.display")

# DEVMODEW.dmDisplayOrientation values
DMDO_DEFAULT, DMDO_90, DMDO_180, DMDO_270 = 0, 1, 2, 3
DM_DISPLAYORIENTATION, DM_PELSWIDTH, DM_PELSHEIGHT = 0x80, 0x80000, 0x100000
CDS_UPDATEREGISTRY = 0x1
ENUM_CURRENT_SETTINGS = 0xFFFFFFFF
DISP_CHANGE_SUCCESSFUL, DISP_CHANGE_RESTART = 0, 1

NAMES = {0: "landscape", 1: "portrait", 2: "landscape (flipped)", 3: "portrait (flipped)"}


class DEVMODEW(ctypes.Structure):
    """Windows' description of a display mode. Fixed-width types are used on purpose: the
    structure must be exactly 220 bytes, whatever size `long` or a wide character has on this
    system (the two name fields are 16-bit units and are never read here)."""

    _fields_ = [
        ("dmDeviceName", ctypes.c_uint16 * 32), ("dmSpecVersion", ctypes.c_uint16),
        ("dmDriverVersion", ctypes.c_uint16), ("dmSize", ctypes.c_uint16),
        ("dmDriverExtra", ctypes.c_uint16), ("dmFields", ctypes.c_uint32),
        ("dmPositionX", ctypes.c_int32), ("dmPositionY", ctypes.c_int32),
        ("dmDisplayOrientation", ctypes.c_uint32), ("dmDisplayFixedOutput", ctypes.c_uint32),
        ("dmColor", ctypes.c_int16), ("dmDuplex", ctypes.c_int16),
        ("dmYResolution", ctypes.c_int16), ("dmTTOption", ctypes.c_int16),
        ("dmCollate", ctypes.c_int16), ("dmFormName", ctypes.c_uint16 * 32),
        ("dmLogPixels", ctypes.c_uint16), ("dmBitsPerPel", ctypes.c_uint32),
        ("dmPelsWidth", ctypes.c_uint32), ("dmPelsHeight", ctypes.c_uint32),
        ("dmDisplayFlags", ctypes.c_uint32), ("dmDisplayFrequency", ctypes.c_uint32),
        ("dmICMMethod", ctypes.c_uint32), ("dmICMIntent", ctypes.c_uint32),
        ("dmMediaType", ctypes.c_uint32), ("dmDitherType", ctypes.c_uint32),
        ("dmReserved1", ctypes.c_uint32), ("dmReserved2", ctypes.c_uint32),
        ("dmPanningWidth", ctypes.c_uint32), ("dmPanningHeight", ctypes.c_uint32),
    ]  # fmt: skip


def available() -> bool:
    return sys.platform == "win32"


def next_orientation(current: int) -> int:
    """The other kind of orientation: landscape becomes portrait, portrait becomes landscape."""
    return DMDO_90 if current in (DMDO_DEFAULT, DMDO_180) else DMDO_DEFAULT


def describe(orientation: int) -> str:
    return tr(NAMES.get(orientation, "rotated"))


def swapped_size(width: int, height: int, old: int, new: int) -> tuple[int, int]:
    """The pixel size after turning from `old` to `new` (it swaps when landscape ↔ portrait)."""
    if (old in (DMDO_90, DMDO_270)) != (new in (DMDO_90, DMDO_270)):
        return height, width
    return width, height


def change_text(code: int) -> str | None:
    """None when the change worked, otherwise a sentence for the person."""
    if code == DISP_CHANGE_SUCCESSFUL:
        return None
    if code == DISP_CHANGE_RESTART:
        return tr("Windows needs a restart before the display can be rotated.")
    return (
        tr(
                'Windows could not rotate the display. The graphics driver '
                'may not allow it from here; the Windows display settings '
                'can still do it. (code {code})'
            , code=code
        )  # fmt: skip
    )


def _user32() -> ctypes.WinDLL:  # type: ignore[name-defined]
    user32 = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]
    user32.EnumDisplaySettingsW.argtypes = [
        ctypes.c_wchar_p, ctypes.c_uint32, ctypes.POINTER(DEVMODEW),
    ]  # fmt: skip
    user32.EnumDisplaySettingsW.restype = ctypes.c_int
    user32.ChangeDisplaySettingsExW.argtypes = [
        ctypes.c_wchar_p, ctypes.POINTER(DEVMODEW), ctypes.c_void_p, ctypes.c_uint32,
        ctypes.c_void_p,
    ]  # fmt: skip
    user32.ChangeDisplaySettingsExW.restype = ctypes.c_long
    return user32


def _current_mode(user32: ctypes.WinDLL) -> DEVMODEW | None:  # type: ignore[name-defined]
    mode = DEVMODEW()
    mode.dmSize = ctypes.sizeof(DEVMODEW)
    if not user32.EnumDisplaySettingsW(None, ENUM_CURRENT_SETTINGS, ctypes.byref(mode)):
        return None
    return mode


def orientation() -> int | None:
    """0 landscape, 1 portrait, 2 landscape flipped, 3 portrait flipped; None if unknown."""
    if not available():
        return None
    try:
        mode = _current_mode(_user32())
    except Exception:
        LOGGER.exception("Could not read the display orientation")
        return None
    return int(mode.dmDisplayOrientation) if mode is not None else None


def rotate(target: int, persist: bool = False) -> str | None:
    """Turn the main display to `target` (see `orientation`). Without `persist` the change
    lasts until the person signs out or it is changed again; with it Windows remembers it.
    Returns None when it worked, otherwise a sentence saying why not."""
    if not available():
        return tr("Rotating the display works on Windows only.")
    try:
        user32 = _user32()
        mode = _current_mode(user32)
        if mode is None:
            return tr("Windows would not tell this program about the display.")
        old = int(mode.dmDisplayOrientation)
        mode.dmPelsWidth, mode.dmPelsHeight = swapped_size(
            int(mode.dmPelsWidth), int(mode.dmPelsHeight), old, target
        )
        mode.dmDisplayOrientation = target
        mode.dmFields |= DM_DISPLAYORIENTATION | DM_PELSWIDTH | DM_PELSHEIGHT
        flags = CDS_UPDATEREGISTRY if persist else 0
        code = int(user32.ChangeDisplaySettingsExW(None, ctypes.byref(mode), None, flags, None))
    except Exception as exc:
        LOGGER.exception("Could not rotate the display")
        return tr('Windows could not rotate the display ({exc}).', exc=exc)
    return change_text(code)
