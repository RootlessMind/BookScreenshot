"""Global shortcuts: registered with Windows (RegisterHotKey) on a thread of their own.

Windows tells us when another program already owns a shortcut, which is why this is used
instead of watching every key press. The shortcut is delivered whatever program has focus,
also while this window is minimized or hidden.
"""

from __future__ import annotations

import ctypes
import logging
import queue
import sys
import threading
from collections.abc import Callable
from typing import Any

from .hotkeys import VK, Combo
from .i18n import tr

LOGGER = logging.getLogger("bookscreenshot.hotkeys")

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x4000
WM_HOTKEY, WM_APP = 0x0312, 0x8000
ERROR_HOTKEY_ALREADY_REGISTERED = 1409
COMMAND_TIMEOUT = 3.0  # seconds to wait for the listener thread to answer


def modifier_flags(combo: Combo) -> int:
    """The Windows modifier bits for a combination (key repeat does not fire it again)."""
    flags = MOD_NOREPEAT
    if "CTRL" in combo.modifiers:
        flags |= MOD_CONTROL
    if "ALT" in combo.modifiers:
        flags |= MOD_ALT
    if "SHIFT" in combo.modifiers:
        flags |= MOD_SHIFT
    return flags


def error_text(code: int) -> str:
    if code == ERROR_HOTKEY_ALREADY_REGISTERED:
        return tr("Another program is already using this shortcut.")
    return tr('Windows would not accept this shortcut (error {code}).', code=code)


class RealWin32Api:
    """The few Windows calls the listener makes (Windows only)."""

    def __init__(self) -> None:
        from ctypes import wintypes

        self._wintypes = wintypes
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]
        self.kernel32 = ctypes.WinDLL("kernel32")  # type: ignore[attr-defined]
        user32 = self.user32
        user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
        user32.RegisterHotKey.restype = wintypes.BOOL
        user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.UnregisterHotKey.restype = wintypes.BOOL
        user32.GetMessageW.argtypes = [
            ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT,
        ]  # fmt: skip
        user32.GetMessageW.restype = ctypes.c_int
        user32.PeekMessageW.argtypes = [
            ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT,
            wintypes.UINT,
        ]  # fmt: skip
        user32.PeekMessageW.restype = wintypes.BOOL
        user32.PostThreadMessageW.argtypes = [
            wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
        ]  # fmt: skip
        user32.PostThreadMessageW.restype = wintypes.BOOL
        self.kernel32.GetCurrentThreadId.restype = wintypes.DWORD

    def thread_id(self) -> int:
        return int(self.kernel32.GetCurrentThreadId())

    def prepare_queue(self) -> None:
        """Make sure this thread has a message queue before anyone posts to it."""
        message = self._wintypes.MSG()
        self.user32.PeekMessageW(ctypes.byref(message), None, 0x0400, 0x0400, 0)  # PM_NOREMOVE

    def register(self, hotkey_id: int, modifiers: int, vk: int) -> int:
        """0 when registered, else the Windows error code."""
        if self.user32.RegisterHotKey(None, hotkey_id, modifiers, vk):
            return 0
        return int(ctypes.get_last_error()) or 1

    def unregister(self, hotkey_id: int) -> None:
        self.user32.UnregisterHotKey(None, hotkey_id)

    def wait_message(self) -> tuple[int, int] | None:
        """The next message (number, wParam), or None when the loop must end."""
        message = self._wintypes.MSG()
        if self.user32.GetMessageW(ctypes.byref(message), None, 0, 0) <= 0:
            return None
        return int(message.message), int(message.wParam)

    def post(self, thread: int, message: int) -> None:
        self.user32.PostThreadMessageW(thread, message, 0, 0)


class UnsupportedListener:
    """Stands in where there are no global shortcuts (not Windows)."""

    available = False

    def __init__(self, on_trigger: Callable[[str], None] | None = None):
        pass

    def register(self, action_id: str, combo: Combo) -> str | None:
        return tr("Global shortcuts work on Windows only.")

    def unregister(self, action_id: str) -> None:
        pass

    def unregister_all(self) -> None:
        pass

    def stop(self) -> None:
        pass


class HotkeyListener:
    """Owns a thread that registers shortcuts and reports each press by action id."""

    available = True

    def __init__(self, on_trigger: Callable[[str], None], api: Any | None = None):
        self._on_trigger = on_trigger
        self._api = api if api is not None else RealWin32Api()
        self._commands: queue.Queue[tuple[str, tuple, queue.Queue]] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self._ready = threading.Event()
        self._ids: dict[int, str] = {}  # Windows hotkey id → action
        self._by_action: dict[str, int] = {}
        self._next_id = 1

    # -- called from the main thread -----------------------------------------------------

    def _start(self) -> bool:
        if self._thread is not None:
            return self._ready.is_set()
        self._thread = threading.Thread(target=self._run, name="hotkeys", daemon=True)
        self._thread.start()
        return self._ready.wait(COMMAND_TIMEOUT)

    def _ask(self, kind: str, *args: Any) -> Any:
        """Run a command on the listener thread and wait for its answer."""
        if not self._start():
            return tr("The shortcut listener could not be started.")
        answer: queue.Queue = queue.Queue(maxsize=1)
        self._commands.put((kind, args, answer))
        self._api.post(self._thread_id, WM_APP)
        try:
            return answer.get(timeout=COMMAND_TIMEOUT)
        except queue.Empty:
            return tr("The shortcut listener did not answer.")

    def register(self, action_id: str, combo: Combo) -> str | None:
        """None when the shortcut is registered, else a sentence saying why not."""
        return self._ask("register", action_id, combo)

    def unregister(self, action_id: str) -> None:
        if self._thread is not None:
            self._ask("unregister", action_id)

    def unregister_all(self) -> None:
        if self._thread is not None:
            self._ask("clear")

    def stop(self) -> None:
        thread = self._thread
        if thread is None:
            return
        self._commands.put(("quit", (), queue.Queue(maxsize=1)))
        self._api.post(self._thread_id, WM_APP)
        thread.join(COMMAND_TIMEOUT)
        self._thread = None
        self._ready.clear()

    # -- the listener thread -------------------------------------------------------------

    def _run(self) -> None:
        try:
            self._api.prepare_queue()
            self._thread_id = self._api.thread_id()
        except Exception:
            LOGGER.exception(tr("The shortcut listener could not start"))
            return
        self._ready.set()
        while True:
            try:
                message = self._api.wait_message()
            except Exception:
                LOGGER.exception("The shortcut listener failed")
                break
            if message is None:
                break
            number, wparam = message
            if number == WM_HOTKEY:
                action = self._ids.get(wparam)
                if action is not None:
                    try:
                        self._on_trigger(action)
                    except Exception:
                        LOGGER.exception("Shortcut %s failed", action)
            elif number == WM_APP and self._process_commands():
                break
        self._release_all()

    def _process_commands(self) -> bool:
        """Do the waiting commands; True when asked to quit."""
        while True:
            try:
                kind, args, answer = self._commands.get_nowait()
            except queue.Empty:
                return False
            if kind == "quit":
                return True
            result: str | None = None
            try:
                if kind == "register":
                    result = self._register(*args)
                elif kind == "unregister":
                    self._release(args[0])
                elif kind == "clear":
                    self._release_all()
            except Exception as exc:
                LOGGER.exception("Shortcut command %s failed", kind)
                result = tr('Windows would not accept this shortcut ({exc}).', exc=exc)
            answer.put(result)

    def _register(self, action_id: str, combo: Combo) -> str | None:
        vk = VK.get(combo.key)
        if vk is None:
            return tr("That key cannot be used for a shortcut.")
        self._release(action_id)
        hotkey_id = self._next_id
        self._next_id += 1
        code = self._api.register(hotkey_id, modifier_flags(combo), vk)
        if code:
            LOGGER.warning("Could not register %s for %s (error %s)", combo, action_id, code)
            return error_text(code)
        self._ids[hotkey_id] = action_id
        self._by_action[action_id] = hotkey_id
        return None

    def _release(self, action_id: str) -> None:
        hotkey_id = self._by_action.pop(action_id, None)
        if hotkey_id is not None:
            self._ids.pop(hotkey_id, None)
            self._api.unregister(hotkey_id)

    def _release_all(self) -> None:
        for action_id in list(self._by_action):
            self._release(action_id)


def create_listener(on_trigger: Callable[[str], None]) -> HotkeyListener | UnsupportedListener:
    """The listener for this system: real on Windows, an inert one elsewhere."""
    if sys.platform == "win32":
        try:
            return HotkeyListener(on_trigger)
        except Exception:
            LOGGER.exception("Global shortcuts are not available")
    return UnsupportedListener(on_trigger)
