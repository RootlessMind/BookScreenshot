"""Minimize to the system tray: the window leaves the taskbar and its icon stays by the clock."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING

from ..i18n import tr
from ..screenshots.modes import MODE_ORDER, MODE_TITLES
from ..tray import Tray, create_tray
from .widgets import bring_to_front

if TYPE_CHECKING:  # pragma: no cover
    import tkinter as tk

    from .app import App

LOGGER = logging.getLogger("bookscreenshot.tray")
PREF = "tray_minimize"


def tray_menu() -> list:
    """The icon's right-click menu."""
    shots = [(f"shot_{mode.value}", tr(MODE_TITLES[mode])) for mode in MODE_ORDER]
    return [("show", tr("Show BookScreenshot")), None, (None, tr("Take a screenshot"), shots), None,
            ("quit", tr("Quit"))]  # fmt: skip


class TrayService:
    def __init__(
        self, app: App, title: str, icon: str | None,
        factory: Callable[..., Tray] = create_tray,
    ):  # fmt: skip
        self.app = app
        self._title, self._icon, self._factory = title, icon, factory
        self.tray: Tray | None = None
        self.shown = False
        app.root.bind("<Map>", self._on_map, add="+")

    def enabled(self) -> bool:
        return bool(self.app.prefs.get(PREF, False))

    def _ensure(self) -> Tray:
        if self.tray is None:
            self.tray = self._factory(self._title, self._icon, tray_menu(), self._clicked)
        return self.tray

    def _clicked(self, name: str) -> None:
        """Runs on the tray's thread: only queue it, the main thread acts on it."""
        self.app.shortcuts.presses.put(f"tray:{name}")

    # -- the window ------------------------------------------------------------------------

    def hide_to_tray(self) -> bool:
        """Take the window off the screen and the taskbar and leave the tray icon instead.
        False (and nothing changes) when the tray icon cannot be shown."""
        tray = self._ensure()
        if tray.available and tray.show():
            self.app.root.withdraw()
            self.shown = True
            return True
        LOGGER.warning("The tray icon could not be shown")
        return False

    def _on_map(self, event: tk.Event) -> None:
        if event.widget is self.app.root and self.shown:
            self.shown = False
            if self.tray is not None:
                self.tray.hide()

    def restore(self) -> None:
        """Bring the window back from the tray."""
        root = self.app.root
        root.deiconify()
        bring_to_front(root)

    def handle(self, name: str) -> None:
        """A tray click or menu choice, on the main thread."""
        if name == "show":
            self.restore()
        elif name == "quit":
            self.app._on_close()
        elif name.startswith("shot_"):
            self.app.run_shortcut(name)

    def stop(self) -> None:
        if self.tray is not None:
            self.tray.stop()
