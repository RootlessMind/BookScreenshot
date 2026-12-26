"""List of unfinished captures that can be resumed."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from datetime import datetime
from tkinter import ttk
from typing import TYPE_CHECKING

from ..i18n import mirror, shown_name, tr
from ..sessions import FAILED, IN_PROGRESS, SessionRecord, next_page_number
from .my_tab import scroll_area
from .widgets import (
    Card,
    PillButton,
    bring_to_front,
    digits_only,
    set_dark_titlebar,
)

if TYPE_CHECKING:  # pragma: no cover
    from .app import App


def status_text(record: SessionRecord) -> str:
    if record.status == IN_PROGRESS:
        return tr("Interrupted")
    if record.status == FAILED:
        return tr("Stopped by an error")
    return tr("Stopped")


def when_text(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso).strftime("%b %d, %H:%M")
    except ValueError:
        return ""


class SessionsPage(tk.Frame):
    """The Sessions tab: unfinished captures that can be resumed."""

    def __init__(self, parent: tk.Misc, app: App):
        super().__init__(parent)
        self.app = app
        s = app.scale
        self.configure(bg=app.themer.p["bg"])
        app.themer.track(self, bg="bg")
        self.is_stage = True

        app._words(
            "sessions.title", self, tr("Unfinished captures"),
            {"anchor": "w", "padx": int(24 * s), "pady": (int(18 * s), 0)},
            bg="bg", font=app.fonts.heading,
        )  # fmt: skip
        app._words(
            "sessions.intro", self,
            tr("A capture that was stopped, interrupted or hit an error can be continued here. "
            "Your screenshots stay where they are; removing an entry never deletes them."),
            {"anchor": "w", "padx": int(24 * s), "pady": (int(4 * s), int(10 * s))},
            role="muted", bg="bg", font=app.fonts.small, justify="left", wraplength=int(580 * s),
        )  # fmt: skip
        self.area = scroll_area(
            app, self, "sessions", fill="both", expand=True, padx=(int(24 * s), int(14 * s))
        )
        # the list is one piece: its cards come and go
        self.list = app._piece(
            "sessions.list", self.area, lambda m: app._frame(m, bg="bg"), fill="x"
        )
        self.refresh()

    def on_show(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        app, s = self.app, self.app.scale
        for child in self.list.winfo_children():
            child.destroy()
        records = app.sessions.list()
        app.refresh_sessions_badge()
        if not records:
            app._label(
                self.list, tr("No unfinished captures."), role="muted", bg="bg"
            ).pack(  # fmt: skip
                anchor="w", pady=int(20 * s)
            )
        for record in records:
            card = Card(self.list, app.themer, s, pad=14)
            card.pack(fill="x", pady=(0, int(10 * s)), padx=(0, int(10 * s)))
            body = card.body
            top = app._frame(body)
            top.pack(fill="x")
            info = app._frame(top)
            info.pack(side="left", fill="x", expand=True)
            app._label(info, record.name, font=app.fonts.bold).pack(anchor="w")
            detail = "  ·  ".join((
                tr("{count} of {total} pages", count=record.captured, total=record.total_pages),
                shown_name(record.profile.get("name", tr("Profile"))), status_text(record),
                when_text(record.updated),
            ))  # fmt: skip
            app._label(
                info, detail, role="muted", font=app.fonts.small, justify="left",
                wraplength=int(360 * s),
            ).pack(anchor="w", pady=(2, 0))  # fmt: skip
            buttons = app._frame(top)
            buttons.pack(side="right")
            PillButton(
                buttons, app.themer, s, tr("Resume"), lambda r=record: self._resume(r),
                kind="primary", font=app.fonts.bold, height=32, min_width=84,
            ).pack(side="right")  # fmt: skip
            PillButton(
                buttons, app.themer, s, tr("Remove"), lambda r=record: self._remove(r),
                font=app.fonts.base, height=32,
            ).pack(side="right", padx=(0, 8))  # fmt: skip
        mirror(self.list)

    def _resume(self, record: SessionRecord) -> None:
        self.app.resume_session(record, on_started=lambda: self.app.select_tab("capture"))

    def _remove(self, record: SessionRecord) -> None:
        self.app.confirm_remove_session(record, on_removed=self.refresh)


class ResumeDialog(tk.Toplevel):
    """Choose where to continue from; the number of pages left is worked out live."""

    def __init__(
        self, app: App, record: SessionRecord, images: list[str],
        on_resume: Callable[[int, int], None],
    ):  # fmt: skip
        super().__init__(app.root)
        self.app = app
        self.on_resume = on_resume
        self.next_page = next_page_number(images)
        self.captured = len(images)
        s = app.scale
        self.title(tr("Resume capture"))
        self.transient(app.root)
        self.resizable(False, False)
        self.configure(bg=app.themer.p["bg"])
        app.themer.track(self, bg="bg")
        body = app._frame(self, bg="bg")
        body.pack(padx=int(24 * s), pady=int(20 * s))
        app._label(
            body, tr('Resume “{name}”?', name=record.name), bg="bg", font=app.fonts.heading
        ).pack(  # fmt: skip
            anchor="w"
        )
        app._label(
            body,
            tr(
                '{done} of {total} pages are captured. Open the book in your '
                'reader at the page you want to continue from, then press Resume. '
                'BookScreenshot minimizes and carries on from there.',
                done=self.captured, total=record.total_pages
            ),  # fmt: skip
            bg="bg", justify="left", wraplength=int(440 * s),
        ).pack(anchor="w", pady=(int(8 * s), int(14 * s)))  # fmt: skip

        row = app._frame(body, bg="bg")
        row.pack(fill="x")
        self.start_var = tk.StringVar(value=str(self.next_page))
        self.total_var = tk.StringVar(value=str(record.total_pages))
        for column, (label, var, high) in enumerate(
            ((tr("Continue from page"), self.start_var, self.next_page),
             (tr("Total pages in the book"), self.total_var, 100000))
        ):  # fmt: skip
            cell = app._frame(row, bg="bg")
            cell.grid(row=0, column=column, sticky="w", padx=(0, int(18 * s)))
            app._label(cell, label, role="muted", bg="bg", font=app.fonts.small).pack(anchor="w")
            ttk.Spinbox(
                cell, from_=1, to=high, textvariable=var, width=9, style="Field.TSpinbox",
                validate="key", validatecommand=digits_only(self), font=app.fonts.base,
            ).pack(pady=(3, 0))  # fmt: skip
            var.trace_add("write", lambda *_a: self._update())
        self.left_label = app._label(body, "", bg="bg", font=app.fonts.bold)
        self.left_label.pack(anchor="w", pady=(int(14 * s), 0))
        self.note = app._label(
            body, "", role="muted", bg="bg", font=app.fonts.small, justify="left",
            wraplength=int(440 * s),
        )  # fmt: skip
        self.note.pack(anchor="w", pady=(4, 0))

        buttons = app._frame(body, bg="bg")
        buttons.pack(fill="x", pady=(int(18 * s), 0))
        self.go = PillButton(
            buttons, app.themer, s, tr("Resume"), self._resume, kind="primary", font=app.fonts.bold,
            parent_bg="bg", min_width=100,
        )  # fmt: skip
        self.go.pack(side="right")
        PillButton(
            buttons, app.themer, s, tr("Cancel"), self.destroy, font=app.fonts.base, parent_bg="bg",
        ).pack(side="right", padx=(0, 8))  # fmt: skip
        self.bind("<Escape>", lambda _e: self.destroy())
        self.bind("<Return>", lambda _e: self._resume())
        self._update()
        self.update_idletasks()
        root = app.root
        x = root.winfo_rootx() + max(0, (root.winfo_width() - self.winfo_reqwidth()) // 2)
        y = root.winfo_rooty() + max(0, (root.winfo_height() - self.winfo_reqheight()) // 3)
        self.geometry(f"+{x}+{y}")
        set_dark_titlebar(self, app.is_dark)
        bring_to_front(self)
        try:
            self.grab_set()
        except tk.TclError:
            pass

    def values(self) -> tuple[int, int] | None:
        start, total = self.start_var.get().strip(), self.total_var.get().strip()
        if not (start.isdigit() and total.isdigit()):
            return None
        start_n, total_n = int(start), int(total)
        if not (1 <= start_n <= self.next_page) or total_n < start_n:
            return None
        return start_n, total_n

    def _update(self) -> None:
        values = self.values()
        self.go.set_enabled(values is not None)
        if values is None:
            self.left_label.configure(text="")
            self.note.configure(
                text=tr(
                    'Continue from a page between 1 and {next}, and a total that '
                    'is at least that page.'
                , next=self.next_page),
                fg=self.app.themer.p["danger"],
            )  # fmt: skip
            return
        start, total = values
        left = total - start + 1
        self.left_label.configure(
            text=tr(
                'Pages left to capture: {left} (page {start} to {total})'
            , left=left, start=start, total=total)
        )
        replaced = self.next_page - start
        self.note.configure(
            text=(
                tr(
                    'Screenshots from page {start} on will be replaced: {count}.'
                , start=start, count=replaced)
                if replaced
                else ""
            ),
            fg=self.app.themer.p["muted"],
        )  # fmt: skip

    def _resume(self) -> None:
        values = self.values()
        if values is None:
            return
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()
        self.on_resume(*values)
