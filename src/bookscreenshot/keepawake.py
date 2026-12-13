"""Keeping the computer (and its screen) awake while a capture runs.

A capture can take an hour with nobody touching the keyboard: Windows would dim the screen or
go to sleep half way and the screenshots would be of a black screen. While the capture thread
runs, Windows is told that this program needs the system and the display.
"""

from __future__ import annotations

import ctypes
import logging
import sys
from collections.abc import Callable

LOGGER = logging.getLogger("bookscreenshot.keepawake")

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002


def set_state(flags: int) -> bool:
    """Tell Windows what this thread needs; True when it was accepted (False elsewhere)."""
    if sys.platform != "win32":
        return False
    try:
        function = ctypes.windll.kernel32.SetThreadExecutionState  # type: ignore[attr-defined]
        function.argtypes = [ctypes.c_uint32]
        function.restype = ctypes.c_uint32
        return bool(function(flags))
    except Exception:
        LOGGER.exception("Could not change the sleep setting")
        return False


class KeepAwake:
    """`with KeepAwake(True):` keeps the system and display on for the thread that runs it.

    The setting belongs to the calling thread, so it must be entered and left on the same
    thread (the capture thread) and it ends by itself if that thread ends."""

    def __init__(self, enabled: bool = True, api: Callable[[int], bool] = set_state):
        self.enabled = enabled
        self._api = api
        self.active = False

    def __enter__(self) -> KeepAwake:
        if self.enabled:
            self.active = self._api(ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED)
            if not self.active and sys.platform == "win32":
                LOGGER.warning("Windows would not keep the computer awake")
        return self

    def __exit__(self, *exc_info: object) -> None:
        if self.enabled:
            self._api(ES_CONTINUOUS)  # back to the normal sleep rules
        self.active = False
