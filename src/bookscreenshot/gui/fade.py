"""Transparent theme fade: every window fades down, the colors change once, then back up.

Timed by the clock, so it lasts what the setting says however coarse the system timer is.
No Tk import: it only calls methods on the root window it is given.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

from .theme import ease

LOW = 0.15  # how faint the windows are while the colors change
TICK_MS = 15
HOLD_MS = 80  # lets the new colors finish drawing before they show again


class WindowFader:
    def __init__(self, root, clock: Callable[[], float] = time.monotonic):
        self.root = root
        self.clock = clock
        self.level = 1.0
        self._job = None
        self._swap: Callable[[], None] | None = None
        self._half = self._from = self._goal = self._start = self._span = 0.0

    def windows(self) -> list:
        """The main window and every pop-up, however deeply nested."""
        found, queue = [], [self.root]
        while queue:
            widget = queue.pop()
            try:
                if widget is self.root or widget.winfo_toplevel() is widget:
                    found.append(widget)
                queue.extend(widget.winfo_children())
            except Exception:  # closed while we were looking at it
                continue
        return found

    def possible(self) -> bool:
        """Is there a window on screen, and can this system make it see-through?"""
        try:
            if not any(window.winfo_viewable() for window in self.windows()):
                return False
            self.root.attributes("-alpha", self.level)
        except Exception:
            return False
        return True

    def fade(self, seconds: float, swap: Callable[[], None] | None) -> None:
        """Fade out, call `swap`, fade back in. A new call carries on from the current
        transparency; `swap=None` means the colors on screen are already right."""
        self._swap = swap
        self._half = seconds / 2
        self._head_for(LOW if swap else 1.0)

    def finish(self) -> None:
        """Jump to the end: new colors, fully visible."""
        self._cancel()
        self._run_swap()
        self._set(1.0)

    def stop(self) -> None:
        """Drop the fade without changing colors, and show the windows fully."""
        self._cancel()
        self._swap = None
        self._set(1.0)

    def _head_for(self, goal: float) -> None:
        self._cancel()
        self._from, self._goal = self.level, goal
        self._start = self.clock()
        self._span = self._half * abs(goal - self.level) / (1 - LOW)
        self._tick()

    def _tick(self) -> None:
        self._job = None
        try:
            done = 1.0 if self._span <= 0 else min(1.0, (self.clock() - self._start) / self._span)
            self._set(self._from + (self._goal - self._from) * ease(done))
            if done < 1:
                self._job = self.root.after(TICK_MS, self._tick)
            elif self._goal == LOW:
                self._run_swap()
                self._job = self.root.after(HOLD_MS, self._head_for, 1.0)
        except Exception:  # whatever happens, never leave the windows faint
            logging.getLogger(__name__).exception("Theme fade failed")
            self.finish()

    def _run_swap(self) -> None:
        swap, self._swap = self._swap, None
        if swap is None:
            return
        try:
            swap()
        except Exception:
            logging.getLogger(__name__).exception("Changing the theme colors failed")

    def _set(self, level: float) -> None:
        self.level = level
        for window in self.windows():
            try:
                window.attributes("-alpha", level)
            except Exception:
                continue

    def _cancel(self) -> None:
        if self._job is not None:
            try:
                self.root.after_cancel(self._job)
            except Exception:
                pass
            self._job = None
