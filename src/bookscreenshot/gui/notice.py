"""A small message window that is shown on its own: in the middle of the screen, on top of other
windows, whether this program's main window is open, minimized or in the tray."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from typing import TYPE_CHECKING

from .widgets import PillButton, bring_to_front, set_dark_titlebar

if TYPE_CHECKING:  # pragma: no cover
    from .app import App


class NoticeWindow(tk.Toplevel):
    def __init__(
        self, app: App, heading: str, message: str, button: str = "OK",
        on_close: Callable[[], None] | None = None, seconds: float | None = None,
        second: tuple[str, Callable[[], None]] | None = None,
    ):  # fmt: skip
        super().__init__(app.root)
        self.withdraw()  # shown only once it has been put in the middle
        self.app, self._on_close, self._closed = app, on_close, False
        s = app.scale
        self.title(heading)
        self.resizable(False, False)
        self.configure(bg=app.themer.p["bg"])
        app.themer.track(self, bg="bg")
        body = tk.Frame(self)
        app.themer.track(body, bg="bg")
        body.pack(fill="both", expand=True, padx=int(24 * s), pady=int(20 * s))
        wrap = int(380 * s)
        app._label(body, heading, bg="bg", font=app.fonts.heading, justify="left",
                   wraplength=wrap).pack(anchor="w")  # fmt: skip
        self.message = app._label(
            body, message, bg="bg", justify="left", wraplength=wrap
        )  # fmt: skip
        self.message.pack(anchor="w", pady=(int(8 * s), 0))
        row = tk.Frame(body)
        app.themer.track(row, bg="bg")
        row.pack(fill="x", pady=(int(18 * s), 0))
        PillButton(
            row, app.themer, s, button, self.close, kind="primary", font=app.fonts.base,
            parent_bg="bg", min_width=90,
        ).pack(side="right")  # fmt: skip
        if second is not None:  # a second choice beside OK, e.g. "Show window"
            label, action = second
            PillButton(
                row, app.themer, s, label, lambda: (self.close(), action()), font=app.fonts.base,
                parent_bg="bg", min_width=90,
            ).pack(side="right", padx=(0, int(8 * s)))  # fmt: skip
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Return>", lambda _e: self.close())
        self.bind("<Escape>", lambda _e: self.close())
        self.attributes("-topmost", True)  # never behind another window
        self.center()
        set_dark_titlebar(self, app.is_dark)
        bring_to_front(self)
        self.attributes("-topmost", True)
        self.after_idle(self.center)
        if seconds:
            self.after(int(seconds * 1000), self.close)

    def center(self) -> None:
        if self._closed or not self.winfo_exists():
            return
        self.update_idletasks()
        x = max(0, (self.winfo_screenwidth() - self.winfo_reqwidth()) // 2)
        y = max(0, (self.winfo_screenheight() - self.winfo_reqheight()) // 2)
        self.geometry(f"+{x}+{y}")

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self.destroy()
        if self._on_close is not None:
            self._on_close()
