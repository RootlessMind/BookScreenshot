"""The small window where the person presses the keys of a new shortcut."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from typing import TYPE_CHECKING

from .. import hotkeys
from ..i18n import mirror, tr
from .shortcut_service import ShortcutService
from .widgets import PillButton, bring_to_front, set_dark_titlebar

if TYPE_CHECKING:  # pragma: no cover
    from .app import App


class ShortcutDialog(tk.Toplevel):
    """Press the keys; a shortcut Windows (or this app) will not accept is explained here."""

    def __init__(
        self, app: App, service: ShortcutService, action_id: str,
        on_done: Callable[[], None], parent: tk.Misc | None = None,
    ):  # fmt: skip
        host = parent.winfo_toplevel() if parent is not None else app.root
        super().__init__(host)
        self.app, self.service, self.action_id, self._on_done = app, service, action_id, on_done
        self.action = hotkeys.ACTION_BY_ID[action_id]
        self._closed = False
        s = app.scale
        self.title(tr("Shortcut"))
        self.transient(host)
        self.resizable(False, False)
        self.configure(bg=app.themer.p["bg"])
        app.themer.track(self, bg="bg")
        body = tk.Frame(self)
        app.themer.track(body, bg="bg")
        body.pack(fill="both", expand=True, padx=int(24 * s), pady=int(20 * s))
        wrap = int(420 * s)
        app._label(body, self.action.label, bg="bg", font=app.fonts.heading).pack(anchor="w")
        app._label(
            body, tr("Press the keys you want to use for this."), bg="bg", justify="left",
            wraplength=wrap,
        ).pack(anchor="w", pady=(int(6 * s), 0))  # fmt: skip
        self.shown = app._label(body, self._current_text(), bg="bg", font=app.fonts.heading)
        self.shown.pack(anchor="w", pady=(int(14 * s), 0))
        self.message = app._label(
            body, "", role="danger", bg="bg", font=app.fonts.small, justify="left",
            wraplength=wrap,
        )  # fmt: skip
        self.message.pack(anchor="w", pady=(int(4 * s), 0))
        app._label(
            body,
            tr("One key is enough for the function keys, Print Screen, Pause and Scroll Lock. "
            "Any other key needs Ctrl, Alt or Shift held with it."),
            role="muted", bg="bg", font=app.fonts.small, justify="left", wraplength=wrap,
        ).pack(anchor="w", pady=(int(8 * s), 0))  # fmt: skip
        row = tk.Frame(body)
        app.themer.track(row, bg="bg")
        row.pack(fill="x", pady=(int(18 * s), 0))
        for text, command in (
            (tr("Cancel"), self.close), (tr(
                'Switch off'
            ), self._switch_off), (tr("Default"), self._default),
        ):
            PillButton(
                row, app.themer, s, text, command, font=app.fonts.base, parent_bg="bg",
                min_width=88,
            ).pack(side="right", padx=(int(8 * s), 0))  # fmt: skip

        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<KeyPress>", self._on_key)
        self.update_idletasks()
        x = host.winfo_rootx() + (host.winfo_width() - self.winfo_reqwidth()) // 2
        y = host.winfo_rooty() + (host.winfo_height() - self.winfo_reqheight()) // 3
        self.geometry(f"+{max(0, x)}+{max(0, y)}")
        set_dark_titlebar(self, app.is_dark)
        bring_to_front(self)
        mirror(self)
        try:
            self.grab_set()
        except tk.TclError:
            pass
        self.focus_force()
        service.pause()  # while choosing, the keys must reach this window, not an old shortcut

    def _current_text(self) -> str:
        combo = self.service.model.get(self.action_id)
        return combo.display if combo else tr("Not set")

    def _on_key(self, event: tk.Event) -> str | None:
        combo = hotkeys.combo_from_event(int(event.keycode), str(event.keysym), int(event.state))
        if combo is None:  # only Ctrl, Alt or Shift so far
            return "break"
        self.shown.configure(text=combo.display)
        reason = self.service.assign(self.action_id, combo)
        if reason:
            self.message.configure(text=reason)
            return "break"
        self.close()
        return "break"

    def _switch_off(self) -> None:
        self.service.assign(self.action_id, None)
        self.close()

    def _default(self) -> None:
        reason = self.service.reset(self.action_id)
        if reason:
            self.shown.configure(text=self._current_text())
            self.message.configure(text=reason)
            return
        self.close()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()
        self.service.resume()
        self._on_done()
