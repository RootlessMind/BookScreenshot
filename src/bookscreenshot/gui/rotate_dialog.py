"""The "Keep this orientation?" question after the display was rotated."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from typing import TYPE_CHECKING

from ..i18n import mirror, tr
from .widgets import PillButton, bring_to_front, set_dark_titlebar

if TYPE_CHECKING:  # pragma: no cover
    from .app import App

KEEP, REVERT = "keep", "revert"
RECENTER_MS = (300, 1200)  # Windows changes the screen size a moment after the rotation


class RotateConfirm(tk.Toplevel):
    """Always in the middle of the screen (not of this program's window, which may be anywhere
    after the display turned), with a countdown; with no answer the display goes back."""

    def __init__(
        self, app: App, now: str, before: str, seconds: int, on_result: Callable[[str], None]
    ):  # fmt: skip
        super().__init__(app.root)
        self.withdraw()  # shown only once it has been put in the middle
        self.app, self.before, self.remaining = app, before, seconds
        self._on_result = on_result
        self._answered = False
        s = app.scale
        self.title(tr("Rotate display"))
        self.resizable(False, False)
        self.configure(bg=app.themer.p["bg"])
        app.themer.track(self, bg="bg")
        body = tk.Frame(self)
        app.themer.track(body, bg="bg")
        body.pack(fill="both", expand=True, padx=int(26 * s), pady=int(22 * s))
        wrap = int(380 * s)
        app._label(body, tr("Keep this orientation?"), bg="bg", font=app.fonts.heading).pack(
            anchor="w"
        )
        app._label(
            body, tr('The display is now {now}.', now=now), bg="bg", justify="left", wraplength=wrap
        ).pack(anchor="w", pady=(int(8 * s), 0))  # fmt: skip
        self.countdown = app._label(body, "", bg="bg", justify="left", wraplength=wrap)
        self.countdown.pack(anchor="w", pady=(int(4 * s), 0))
        row = tk.Frame(body)
        app.themer.track(row, bg="bg")
        row.pack(fill="x", pady=(int(20 * s), 0))
        PillButton(
            row, app.themer, s, tr("Keep"), lambda: self._answer(KEEP), font=app.fonts.base,
            parent_bg="bg", min_width=90,
        ).pack(side="right", padx=(int(8 * s), 0))  # fmt: skip
        self.revert_button = PillButton(
            row, app.themer, s, tr("Go back"), lambda: self._answer(REVERT), kind="primary",
            font=app.fonts.base, parent_bg="bg", min_width=90,
        )  # fmt: skip
        self.revert_button.pack(side="right")
        self.protocol("WM_DELETE_WINDOW", lambda: self._answer(REVERT))
        self.bind("<Return>", lambda _e: self._answer(REVERT))
        self.bind("<Escape>", lambda _e: self._answer(REVERT))
        self.attributes("-topmost", True)  # it must never end up behind another window
        self._show_remaining()
        mirror(self)
        self.center()
        set_dark_titlebar(self, app.is_dark)
        bring_to_front(self)
        self.attributes("-topmost", True)
        self.after_idle(self.center)
        for delay in RECENTER_MS:
            self.after(delay, self.center)
        self.after(1000, self._tick)

    def center(self) -> None:
        """Put the window in the middle of the screen as it is right now."""
        if self._answered or not self.winfo_exists():
            return
        self.update_idletasks()
        width, height = self.winfo_reqwidth(), self.winfo_reqheight()
        x = max(0, (self.winfo_screenwidth() - width) // 2)
        y = max(0, (self.winfo_screenheight() - height) // 2)
        self.geometry(f"+{x}+{y}")

    def _show_remaining(self) -> None:
        unit = tr("second" if self.remaining == 1 else "seconds")
        self.countdown.configure(
            text=tr(
                'Going back to {before} in {remaining} {unit} unless you '
                'keep it.'
            , before=self.before, remaining=self.remaining, unit=unit)
        )

    def _tick(self) -> None:
        if self._answered or not self.winfo_exists():
            return
        self.remaining -= 1
        if self.remaining <= 0:
            self._answer(REVERT)
            return
        self._show_remaining()
        self.after(1000, self._tick)

    def _answer(self, key: str) -> None:
        if self._answered:
            return
        self._answered = True
        self.destroy()
        self._on_result(key)
