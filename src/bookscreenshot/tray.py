"""A system tray icon (the icons near the clock), written with plain Windows calls.

The icon lives on a thread of its own with a hidden window that receives its mouse messages.
Clicking the icon, or choosing a menu entry, calls `on_event(name)`; that call comes from the
tray thread, so the caller must only queue it for the main thread.
"""

from __future__ import annotations

import ctypes
import logging
import sys
import threading
from collections.abc import Callable
from typing import Any

LOGGER = logging.getLogger("bookscreenshot.tray")

# A menu entry is (name, text), a separator is None, a submenu is (None, text, [entries]).
MenuEntry = tuple | None

WM_USER, WM_APP, WM_NULL = 0x0400, 0x8000, 0x0000
WM_TRAY = WM_USER + 20  # what Windows sends for mouse events on the icon
WM_CMD_ADD, WM_CMD_REMOVE, WM_CMD_QUIT = WM_APP + 1, WM_APP + 2, WM_APP + 3
WM_LBUTTONUP, WM_LBUTTONDBLCLK, WM_RBUTTONUP, WM_CONTEXTMENU = 0x0202, 0x0203, 0x0205, 0x007B
NIM_ADD, NIM_DELETE = 0x0, 0x2
NIF_MESSAGE, NIF_ICON, NIF_TIP = 0x1, 0x2, 0x4
MF_STRING, MF_POPUP, MF_SEPARATOR = 0x0, 0x10, 0x800
TPM_RIGHTBUTTON, TPM_RETURNCMD, TPM_NONOTIFY = 0x2, 0x100, 0x80
IMAGE_ICON, LR_LOADFROMFILE, LR_DEFAULTSIZE = 1, 0x10, 0x40
HWND_MESSAGE = -3
FIRST_MENU_ID = 1000


def number_menu(entries: list[MenuEntry]) -> dict[int, str]:
    """Give every clickable entry a number (the way Windows menus identify them)."""
    names: dict[int, str] = {}

    def walk(items: list[MenuEntry]) -> None:
        for item in items:
            if item is None:
                continue
            if item[0] is None:
                walk(item[2])
            else:
                names[FIRST_MENU_ID + len(names)] = item[0]

    walk(entries)
    return names


class Tray:
    """What the app needs from a tray icon (the real one is `WindowsTray`)."""

    available = False

    def show(self) -> bool:
        return False

    def hide(self) -> None:
        pass

    def stop(self) -> None:
        pass


class WindowsTray(Tray):
    available = True

    def __init__(
        self, tooltip: str, icon_path: str | None, menu: list[MenuEntry],
        on_event: Callable[[str], None],
    ):  # fmt: skip
        self.tooltip, self.icon_path, self.menu = tooltip[:120], icon_path, menu
        self.on_event = on_event
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._failed = False
        self._hwnd: Any = None
        self._api: Any = None
        self._visible = False

    # -- called from the main thread -----------------------------------------------------

    def show(self) -> bool:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="tray", daemon=True)
            self._thread.start()
        if not self._ready.wait(3.0) or self._failed:
            return False
        self._api.user32.PostMessageW(self._hwnd, WM_CMD_ADD, 0, 0)
        self._visible = True
        return True

    def hide(self) -> None:
        if self._visible and self._ready.is_set() and not self._failed:
            self._api.user32.PostMessageW(self._hwnd, WM_CMD_REMOVE, 0, 0)
        self._visible = False

    def stop(self) -> None:
        thread = self._thread
        if thread is not None and self._ready.is_set() and not self._failed:
            self._api.user32.PostMessageW(self._hwnd, WM_CMD_QUIT, 0, 0)
            thread.join(3.0)
        self._thread = None
        self._visible = False

    # -- the tray thread -----------------------------------------------------------------

    def _run(self) -> None:
        try:
            self._loop()
        except Exception:
            LOGGER.exception("The tray icon failed")
            self._failed = True
            self._ready.set()

    def _loop(self) -> None:
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]
        shell32 = ctypes.WinDLL("shell32")  # type: ignore[attr-defined]
        kernel32 = ctypes.WinDLL("kernel32")  # type: ignore[attr-defined]
        lresult = ctypes.c_ssize_t
        wndproc_type = ctypes.WINFUNCTYPE(  # type: ignore[attr-defined]
            lresult, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
        )

        class WNDCLASSEXW(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.UINT), ("style", wintypes.UINT),
                ("lpfnWndProc", wndproc_type), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE),
                ("hIcon", wintypes.HANDLE), ("hCursor", wintypes.HANDLE),
                ("hbrBackground", wintypes.HANDLE), ("lpszMenuName", wintypes.LPCWSTR),
                ("lpszClassName", wintypes.LPCWSTR), ("hIconSm", wintypes.HANDLE),
            ]  # fmt: skip

        class NOTIFYICONDATAW(ctypes.Structure):
            # the whole current structure (Windows checks the size it is told against its
            # known versions, so a shortened copy would be refused)
            _fields_ = [
                ("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uID", wintypes.UINT),
                ("uFlags", wintypes.UINT), ("uCallbackMessage", wintypes.UINT),
                ("hIcon", wintypes.HANDLE), ("szTip", wintypes.WCHAR * 128),
                ("dwState", wintypes.DWORD), ("dwStateMask", wintypes.DWORD),
                ("szInfo", wintypes.WCHAR * 256), ("uTimeout", wintypes.UINT),
                ("szInfoTitle", wintypes.WCHAR * 64), ("dwInfoFlags", wintypes.DWORD),
                ("guidItem", ctypes.c_ubyte * 16), ("hBalloonIcon", wintypes.HANDLE),
            ]  # fmt: skip

        user32.DefWindowProcW.argtypes = [
            wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
        ]  # fmt: skip
        user32.DefWindowProcW.restype = lresult
        user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
        user32.RegisterClassExW.restype = wintypes.ATOM
        user32.CreateWindowExW.argtypes = [
            wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU,
            wintypes.HINSTANCE, wintypes.LPVOID,
        ]  # fmt: skip
        user32.CreateWindowExW.restype = wintypes.HWND
        user32.GetMessageW.argtypes = [
            ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT,
        ]  # fmt: skip
        user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
        user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
        user32.DispatchMessageW.restype = lresult
        user32.PostMessageW.argtypes = [
            wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
        ]  # fmt: skip
        user32.PostMessageW.restype = wintypes.BOOL
        user32.PostQuitMessage.argtypes = [ctypes.c_int]
        user32.DestroyWindow.argtypes = [wintypes.HWND]
        user32.LoadImageW.argtypes = [
            wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int,
            wintypes.UINT,
        ]  # fmt: skip
        user32.LoadImageW.restype = wintypes.HANDLE
        user32.LoadIconW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
        user32.LoadIconW.restype = wintypes.HANDLE
        user32.DestroyIcon.argtypes = [wintypes.HANDLE]
        user32.CreatePopupMenu.restype = wintypes.HMENU
        user32.AppendMenuW.argtypes = [
            wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR,
        ]  # fmt: skip
        user32.TrackPopupMenu.argtypes = [
            wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.HWND, ctypes.c_void_p,
        ]  # fmt: skip
        user32.TrackPopupMenu.restype = ctypes.c_int
        user32.DestroyMenu.argtypes = [wintypes.HMENU]
        user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
        user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
        user32.RegisterWindowMessageW.restype = wintypes.UINT
        shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
        shell32.Shell_NotifyIconW.restype = wintypes.BOOL
        kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        kernel32.GetModuleHandleW.restype = wintypes.HINSTANCE

        names = number_menu(self.menu)
        icon = None
        if self.icon_path:
            icon = user32.LoadImageW(
                None, self.icon_path, IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE
            )
        if not icon:
            icon = user32.LoadIconW(None, 32512)  # the standard application icon (IDI_APPLICATION)
        taskbar_created = user32.RegisterWindowMessageW("TaskbarCreated")
        state = {"added": False}

        def notify(command: int) -> None:
            data = NOTIFYICONDATAW()
            data.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
            data.hWnd = self._hwnd
            data.uID = 1
            data.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
            data.uCallbackMessage = WM_TRAY
            data.hIcon = icon
            data.szTip = self.tooltip
            shell32.Shell_NotifyIconW(command, ctypes.byref(data))

        def build_menu(items: list[MenuEntry], counter: list[int]) -> Any:
            menu = user32.CreatePopupMenu()
            for item in items:
                if item is None:
                    user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
                elif item[0] is None:
                    user32.AppendMenuW(menu, MF_POPUP, build_menu(item[2], counter), item[1])
                else:
                    user32.AppendMenuW(menu, MF_STRING, FIRST_MENU_ID + counter[0], item[1])
                    counter[0] += 1
            return menu

        def show_menu(hwnd: Any) -> None:
            point = wintypes.POINT()
            user32.GetCursorPos(ctypes.byref(point))
            menu = build_menu(self.menu, [0])
            user32.SetForegroundWindow(hwnd)  # needed or the menu would not close when clicked away
            chosen = user32.TrackPopupMenu(
                menu, TPM_RETURNCMD | TPM_NONOTIFY | TPM_RIGHTBUTTON, point.x, point.y, 0, hwnd,
                None,
            )  # fmt: skip
            user32.PostMessageW(hwnd, WM_NULL, 0, 0)
            user32.DestroyMenu(menu)
            if chosen in names:
                self.on_event(names[chosen])

        def on_message(hwnd: Any, message: int, wparam: int, lparam: int) -> int:
            try:
                if message == WM_TRAY:
                    event = int(lparam) & 0xFFFF
                    if event in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                        self.on_event("show")
                    elif event in (WM_RBUTTONUP, WM_CONTEXTMENU):
                        show_menu(hwnd)
                    return 0
                if message == WM_CMD_ADD:
                    if not state["added"]:
                        notify(NIM_ADD)
                        state["added"] = True
                    return 0
                if message == WM_CMD_REMOVE:
                    if state["added"]:
                        notify(NIM_DELETE)
                        state["added"] = False
                    return 0
                if message == WM_CMD_QUIT:
                    if state["added"]:
                        notify(NIM_DELETE)
                        state["added"] = False
                    user32.DestroyWindow(hwnd)
                    return 0
                if taskbar_created and message == taskbar_created and state["added"]:
                    notify(NIM_ADD)  # Explorer restarted: put the icon back
                    return 0
                if message == 0x0002:  # WM_DESTROY
                    user32.PostQuitMessage(0)
                    return 0
            except Exception:
                LOGGER.exception("Tray message %s failed", message)
            return user32.DefWindowProcW(hwnd, message, wparam, lparam)

        callback = wndproc_type(on_message)  # kept alive for as long as the window exists
        instance = kernel32.GetModuleHandleW(None)
        window_class = WNDCLASSEXW()
        window_class.cbSize = ctypes.sizeof(WNDCLASSEXW)
        window_class.lpfnWndProc = callback
        window_class.hInstance = instance
        window_class.lpszClassName = "BookScreenshotTrayWindow"
        if not user32.RegisterClassExW(ctypes.byref(window_class)):
            raise ctypes.WinError(ctypes.get_last_error())  # type: ignore[attr-defined]
        self._hwnd = user32.CreateWindowExW(
            0, "BookScreenshotTrayWindow", "BookScreenshot", 0, 0, 0, 0, 0,
            ctypes.c_void_p(HWND_MESSAGE), None, instance, None,
        )  # fmt: skip
        if not self._hwnd:
            raise ctypes.WinError(ctypes.get_last_error())  # type: ignore[attr-defined]
        self._api = type("Api", (), {"user32": user32})()
        self._ready.set()
        message = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(message))
            user32.DispatchMessageW(ctypes.byref(message))
        if icon and self.icon_path:
            user32.DestroyIcon(icon)
        # so the icon can be created again (the window is rebuilt when the language changes)
        user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
        user32.UnregisterClassW("BookScreenshotTrayWindow", instance)


def create_tray(
    tooltip: str, icon_path: str | None, menu: list[MenuEntry], on_event: Callable[[str], None]
) -> Tray:
    """A working tray icon on Windows; an inert one elsewhere."""
    if sys.platform == "win32":
        try:
            return WindowsTray(tooltip, icon_path, menu, on_event)
        except Exception:
            LOGGER.exception("The tray icon is not available")
    return Tray()
