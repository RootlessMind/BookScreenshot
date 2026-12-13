"""Finding windows on screen (Windows only; elsewhere the list is empty)."""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass

from .screens import Rect


@dataclass(frozen=True)
class WindowInfo:
    hwnd: int
    title: str
    frame: Rect  # the visible window including its borders and title bar
    client: Rect  # the inside of the window


def is_supported() -> bool:
    return sys.platform == "win32"


def inside(rect: Rect, x: int, y: int) -> bool:
    return rect[0] <= x < rect[2] and rect[1] <= y < rect[3]


def window_at(windows: list[WindowInfo], x: int, y: int) -> WindowInfo | None:
    """The top-most window under a point (`windows` is ordered top to bottom)."""
    for window in windows:
        if inside(window.frame, x, y):
            return window
    return None


def list_windows(skip_titles: tuple[str, ...] = ()) -> list[WindowInfo]:
    """Visible top-level windows, top-most first."""
    if not is_supported():
        return []
    try:
        return _list_windows(skip_titles)
    except Exception:
        return []


def _list_windows(skip_titles: tuple[str, ...]) -> list[WindowInfo]:  # pragma: no cover
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    dwm = ctypes.WinDLL("dwmapi", use_last_error=True)
    enum_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [enum_type, wintypes.LPARAM]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    dwm.DwmGetWindowAttribute.argtypes = [
        wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
    ]  # fmt: skip
    found: list[WindowInfo] = []

    def callback(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return True
        cloaked = wintypes.DWORD(0)
        if dwm.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), 4) == 0 and cloaked.value:
            return True  # a window of another virtual desktop or a suspended app
        style = user32.GetWindowLongW(hwnd, -20)  # GWL_EXSTYLE
        if style & 0x80 and not style & 0x40000:  # WS_EX_TOOLWINDOW without WS_EX_APPWINDOW
            return True  # a tool window (not in the taskbar)
        title = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, title, 256)
        klass = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, klass, 64)
        if not title.value or klass.value in ("Progman", "WorkerW") or title.value in skip_titles:
            return True
        rect = wintypes.RECT()
        if dwm.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(rect), ctypes.sizeof(rect)) != 0:
            if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                return True
        frame = (rect.left, rect.top, rect.right, rect.bottom)
        inner = wintypes.RECT()
        if not user32.GetClientRect(hwnd, ctypes.byref(inner)):
            return True
        origin = wintypes.POINT(0, 0)
        user32.ClientToScreen(hwnd, ctypes.byref(origin))
        client = (origin.x, origin.y, origin.x + inner.right, origin.y + inner.bottom)
        if frame[2] - frame[0] < 20 or frame[3] - frame[1] < 20:
            return True
        found.append(WindowInfo(int(hwnd), title.value, frame, client))
        return True

    user32.EnumWindows(enum_type(callback), 0)
    return found


def bring_to_front(hwnd: int) -> None:  # pragma: no cover - needs Windows
    """Raise a window so nothing covers it before it is captured."""
    if not is_supported():
        return
    import ctypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    try:
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.keybd_event(0x12, 0, 0, 0)  # a tapped Alt lets SetForegroundWindow succeed
        user32.keybd_event(0x12, 0, 2, 0)
        user32.SetForegroundWindow(hwnd)
        time.sleep(0.05)
    except Exception:
        pass
