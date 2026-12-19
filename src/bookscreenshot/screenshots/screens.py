"""Monitors and grabbing pixels from the screen."""

from __future__ import annotations

import sys
from dataclasses import dataclass

from PIL import Image, ImageGrab

from ..i18n import tr

Rect = tuple[int, int, int, int]  # left, top, right, bottom (absolute screen pixels)


@dataclass(frozen=True)
class Monitor:
    index: int
    left: int
    top: int
    width: int
    height: int
    primary: bool = False

    @property
    def bbox(self) -> Rect:
        return self.left, self.top, self.left + self.width, self.top + self.height

    @property
    def label(self) -> str:
        name = tr("Primary monitor") if self.primary else tr("Monitor {n}", n=self.index + 1)
        return f"{name} · {self.width} × {self.height}"


def list_monitors() -> list[Monitor]:
    """Every monitor (primary first). Falls back to the one screen PIL can see."""
    found: list[Monitor] = []
    if sys.platform == "win32":
        try:
            found = _windows_monitors()
        except Exception:
            found = []
    if not found:
        width, height = ImageGrab.grab().size
        found = [Monitor(0, 0, 0, width, height, True)]
    found.sort(key=lambda m: (not m.primary, m.left, m.top))
    return [
        Monitor(i, m.left, m.top, m.width, m.height, m.primary) for i, m in enumerate(found)
    ]


def _windows_monitors() -> list[Monitor]:  # pragma: no cover - needs Windows
    import ctypes
    from ctypes import wintypes

    class MonitorInfo(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
        ]

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    result: list[Monitor] = []
    callback_type = ctypes.WINFUNCTYPE(
        wintypes.BOOL, wintypes.HANDLE, wintypes.HDC, ctypes.POINTER(wintypes.RECT),
        wintypes.LPARAM,
    )  # fmt: skip

    def callback(handle, _dc, _rect, _data):
        info = MonitorInfo()
        info.cbSize = ctypes.sizeof(MonitorInfo)
        if user32.GetMonitorInfoW(handle, ctypes.byref(info)):
            r = info.rcMonitor
            result.append(
                Monitor(len(result), r.left, r.top, r.right - r.left, r.bottom - r.top,
                        bool(info.dwFlags & 1))
            )  # fmt: skip
        return True

    user32.EnumDisplayMonitors.argtypes = [
        wintypes.HDC, ctypes.POINTER(wintypes.RECT), callback_type, wintypes.LPARAM,
    ]
    user32.EnumDisplayMonitors(None, None, callback_type(callback), 0)
    return result


def virtual_bounds(monitors: list[Monitor]) -> Rect:
    """The rectangle that holds every monitor."""
    return (
        min(m.left for m in monitors),
        min(m.top for m in monitors),
        max(m.left + m.width for m in monitors),
        max(m.top + m.height for m in monitors),
    )


def clip_rect(rect: Rect, bounds: Rect) -> Rect | None:
    """`rect` limited to `bounds`; None if nothing of it is left."""
    left, top = max(rect[0], bounds[0]), max(rect[1], bounds[1])
    right, bottom = min(rect[2], bounds[2]), min(rect[3], bounds[3])
    return (left, top, right, bottom) if right > left and bottom > top else None


def grab(bbox: Rect | None = None) -> Image.Image:
    """Pixels of the screen; `bbox` is in absolute (virtual desktop) coordinates."""
    if sys.platform == "win32":
        return ImageGrab.grab(bbox=bbox, all_screens=True).convert("RGB")
    return ImageGrab.grab(bbox=bbox).convert("RGB")
