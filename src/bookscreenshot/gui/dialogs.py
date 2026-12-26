"""Small themed modal dialogs."""

from __future__ import annotations

import logging
import sys
import tkinter as tk
import webbrowser
from collections.abc import Callable
from tkinter import font as tkfont
from tkinter import ttk
from typing import TYPE_CHECKING

from ..i18n import is_rtl, mirror, tr
from .widgets import PillButton, ScrollFrame, Switch, bring_to_front, set_dark_titlebar

if TYPE_CHECKING:  # pragma: no cover
    from .app import App


def open_link(url: str) -> None:
    """Open a web address in the person's browser."""
    try:
        webbrowser.open(url)
    except Exception:  # no browser registered: nothing useful to do
        logging.getLogger(__name__).warning("Could not open %s", url)


class LinkField(tk.Entry):
    """A web address that opens with a click and can be selected (by dragging) and copied."""

    def __init__(
        self, parent: tk.Misc, app: App, url: str, *, text: str = "", bg: str = "bg",
        in_row: bool = False,
    ):  # fmt: skip
        """`in_row`: styled like the other links of the About table."""
        font = tkfont.Font(parent, font=app.fonts.base if in_row else app.fonts.small)
        font.configure(underline=not in_row)
        shown = text or url  # a shortened form may be shown; Ctrl+C still copies the full address
        chars = font.measure(shown) // max(1, font.measure("0")) + (1 if in_row else 2)
        super().__init__(
            parent, width=chars, font=font, relief="flat", bd=0, highlightthickness=1,
            cursor="hand2",
            justify="right" if in_row and is_rtl() else "left",
        )  # fmt: skip
        self.url, self._font = url, font  # the font lives as long as the field
        self.insert(0, shown)
        self.configure(state="readonly")
        app.themer.track(
            self, readonlybackground=bg, fg="accent", highlightbackground=bg,
            highlightcolor="accent", selectbackground="accent", selectforeground="accent_text",
        )  # fmt: skip
        self.bind("<ButtonRelease-1>", self._click)
        self.bind("<Return>", self._enter)  # not the dialog's default button
        self.bind("<Control-Key>", self._control_key)

    def _click(self, event: tk.Event) -> None:
        inside = 0 <= event.x < self.winfo_width() and 0 <= event.y < self.winfo_height()
        if inside and not self.selection_present():  # a drag selects text instead
            open_link(self.url)

    def _enter(self, _event: tk.Event) -> str:
        open_link(self.url)
        return "break"

    def _control_key(self, event: tk.Event) -> str | None:
        """Ctrl+C and Ctrl+A by key position, so they work with a Persian keyboard too."""
        windows = sys.platform == "win32"
        key = chr(event.keycode).lower() if windows else str(event.keysym).lower()
        if key == "a":
            self.selection_range(0, "end")
            return "break"
        if key == "c":
            self.clipboard_clear()
            self.clipboard_append(self.selection_get() if self.selection_present() else self.url)
            return "break"
        return None


class Dialog(tk.Toplevel):
    """Title, message, optional links and read-only text block, and a row of buttons.

    `buttons` is a list of (label, key, kind); kind is "primary" or "secondary".
    `default` is the key focused / chosen by Enter, `cancel` the key chosen by Esc or the
    window's close button. `on_result(key)` runs once, then the dialog closes.
    """

    def __init__(
        self,
        app: App,
        title: str,
        message: str,
        buttons: list[tuple[str, str, str]],
        default: str | None = None,
        cancel: str | None = None,
        text: str | None = None,
        text_height: int = 14,
        width: int = 520,
        on_result: Callable[[str], None] | None = None,
        heading: str | None = None,
        checkbox: str | None = None,
        parent: tk.Misc | None = None,
        links: list[tuple[str, str]] | None = None,
        entries: list[tuple[str, str, str]] | None = None,  # (name, detail, address), scrolls
    ):
        host = parent.winfo_toplevel() if parent is not None else app.root
        super().__init__(host)
        self.app = app
        self.on_result = on_result
        self.cancel_key = cancel or buttons[-1][1]
        self._done = False
        self.checked = False
        s = app.scale
        title, message = tr(title), tr(message)
        heading = tr(heading) if heading else heading
        checkbox = tr(checkbox) if checkbox else checkbox
        buttons = [(tr(label), key, kind) for label, key, kind in buttons]
        self.title(title)
        self.transient(host)
        self.resizable(False, False)
        self.configure(bg=app.themer.p["bg"])
        app.themer.track(self, bg="bg")

        body = tk.Frame(self)
        app.themer.track(body, bg="bg")
        body.pack(fill="both", expand=True, padx=int(24 * s), pady=int(20 * s))
        wrap = int(width * s)
        if heading:
            app._label(body, heading, bg="bg", font=app.fonts.heading).pack(anchor="w")
        app._label(body, message, bg="bg", justify="left", wraplength=wrap).pack(
            anchor="w", pady=(int(8 * s) if heading else 0, 0)
        )

        self.links: list[LinkField] = []
        if links:
            grid = tk.Frame(body)
            app.themer.track(grid, bg="bg")
            grid.pack(anchor="w", pady=(int(10 * s), 0))
            for line, (label, url) in enumerate(links):
                name = app._label(grid, label, role="muted", bg="bg", font=app.fonts.small)
                name.grid(row=line, column=0, sticky="w", padx=(0, int(12 * s)))
                field = LinkField(grid, app, url)
                field.grid(row=line, column=1, sticky="w")
                self.links.append(field)

        if entries:
            holder = ScrollFrame(body, app.themer)
            holder.pack(fill="x", pady=(int(14 * s), 0))
            holder.canvas.configure(width=wrap, height=int(200 * s))
            for name, detail, url in entries:
                entry = tk.Frame(holder.inner)
                app.themer.track(entry, bg="bg")
                entry.pack(fill="x", pady=(0, int(10 * s)))
                app._label(entry, name, bg="bg", font=app.fonts.bold).pack(anchor="w")
                app._label(
                    entry, detail, role="muted", bg="bg", font=app.fonts.small,
                    justify="left", wraplength=wrap - int(20 * s),
                ).pack(anchor="w")  # fmt: skip
                field = LinkField(entry, app, url)
                field.pack(anchor="w")
                self.links.append(field)

        if text is not None:
            holder = tk.Frame(body)
            app.themer.track(holder, bg="border")
            holder.pack(fill="both", expand=True, pady=(int(14 * s), 0))
            box = tk.Text(
                holder, wrap="word", width=max(40, int(width / 8)), height=text_height,
                font=app.fonts.small, relief="flat", bd=0, padx=int(10 * s), pady=int(8 * s),
                highlightthickness=0,
            )  # fmt: skip
            app.themer.track(box, bg="field", fg="text", insertbackground="text")
            scroll = ttk.Scrollbar(holder, orient="vertical", command=box.yview,
                                   style="Thin.Vertical.TScrollbar")  # fmt: skip
            box.configure(yscrollcommand=scroll.set)
            box.insert("1.0", text)
            box.configure(state="disabled")
            scroll.pack(side="right", fill="y", padx=(0, 1), pady=1)
            box.pack(side="left", fill="both", expand=True, padx=1, pady=1)

        if checkbox:  # e.g. "Don't show this again": read `dialog.checked` in on_result
            option = tk.Frame(body)
            app.themer.track(option, bg="bg")
            option.pack(fill="x", pady=(int(14 * s), 0))
            self._check = Switch(
                option, app.themer, s, False, lambda value: setattr(self, "checked", bool(value)),
                parent_bg="bg",
            )  # fmt: skip
            self._check.pack(side="left")
            label = app._label(option, checkbox, bg="bg", font=app.fonts.small)
            label.pack(side="left", padx=(10, 0))
            label.bind("<Button-1>", lambda _e: self._check.toggle())
        row = tk.Frame(body)
        app.themer.track(row, bg="bg")
        row.pack(fill="x", pady=(int(18 * s), 0))
        self._buttons: dict[str, PillButton] = {}
        for label, key, kind in reversed(buttons):
            button = PillButton(
                row, app.themer, s, label, lambda k=key: self._choose(k), kind=kind,
                font=app.fonts.bold if kind == "primary" else app.fonts.base, parent_bg="bg",
                min_width=96,
            )  # fmt: skip
            button.pack(side="right", padx=(int(8 * s), 0))
            self._buttons[key] = button

        self.protocol("WM_DELETE_WINDOW", lambda: self._choose(self.cancel_key))
        self.bind("<Escape>", lambda _e: self._choose(self.cancel_key))
        default_key = default or buttons[0][1]
        self.bind("<Return>", lambda _e: self._choose(default_key))

        self.update_idletasks()
        root = host
        x = root.winfo_rootx() + (root.winfo_width() - self.winfo_reqwidth()) // 2
        y = root.winfo_rooty() + (root.winfo_height() - self.winfo_reqheight()) // 3
        self.geometry(f"+{max(0, x)}+{max(0, y)}")
        set_dark_titlebar(self, app.is_dark)
        bring_to_front(self)
        mirror(self)
        try:
            self.grab_set()
        except tk.TclError:
            pass
        self._buttons[default_key].focus_set()

    def _choose(self, key: str) -> None:
        if self._done:
            return
        self._done = True
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()
        if self.on_result:
            self.on_result(key)
