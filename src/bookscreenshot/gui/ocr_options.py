"""What to create from a reading, and the picture-page chooser."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from typing import TYPE_CHECKING

from PIL import Image, ImageTk

from ..i18n import mirror, tr
from .rtl_text import RtlEntry
from .widgets import PillButton, Switch, bring_to_front, set_dark_titlebar

if TYPE_CHECKING:  # pragma: no cover
    from .app import App

FORMATS = (
    ("epub", "EPUB"), ("pdf", "PDF with selectable text (search and copy)"),
    ("docx", "Word (.docx)"),
    ("md", "Markdown"), ("html", "HTML"),
)  # fmt: skip
PER_SCREEN = 12


def valid_pages(text: str) -> bool:
    """Empty, or numbers and ranges: what the worker can read."""
    parts = [p.strip() for p in text.split(",") if p.strip()]
    return all(all(n.strip().isdecimal() for n in p.split("-", 1)) for p in parts)


class _Window(tk.Toplevel):
    def __init__(self, app: App, host: tk.Misc, title: str):
        super().__init__(host)
        self.app = app
        self.title(tr(title))
        self.transient(host)
        self.resizable(False, False)
        app.themer.track(self, bg="bg")
        self.body = app._frame(self, bg="bg")
        self.body.pack(padx=int(24 * app.scale), pady=int(20 * app.scale))
        set_dark_titlebar(self, app.is_dark)
        bring_to_front(self)
        try:
            self.grab_set()
        except tk.TclError:
            pass

    def button(self, parent, text, command, kind="secondary") -> PillButton:
        return PillButton(parent, self.app.themer, self.app.scale, text, command, kind=kind,
                          font=self.app.fonts.base, parent_bg="bg", min_width=96)  # fmt: skip

    def section(self, text: str, gap: int = 0) -> None:
        self.app._label(self.body, text, bg="bg", font=self.app.fonts.bold).pack(
            anchor="w", pady=(int(gap * self.app.scale), int(4 * self.app.scale))
        )

    def switch_row(self, text: str, value: bool) -> Switch:
        row = self.app._frame(self.body, bg="bg")
        row.pack(fill="x", pady=int(3 * self.app.scale))
        switch = Switch(row, self.app.themer, self.app.scale, value, parent_bg="bg")
        switch.pack(side="left")
        self.app._label(row, text, bg="bg").pack(side="left", padx=int(8 * self.app.scale))
        return switch


class OptionsDialog(_Window):
    """Asks before reading; `on_start` gets the keyword arguments for `run_ocr`."""

    def __init__(self, app: App, host: tk.Misc, on_start: Callable[[dict], None],
                 start_text: str = "Start", ask_pictures: bool = False):
        super().__init__(app, host, "Read the text")
        self.on_start = on_start
        self.section(tr("Files to create"))
        self.switches = {
            key: self.switch_row(tr(label) if key == "pdf" else label, key == "epub")
            for key, label in FORMATS
        }  # fmt: skip
        self.section(tr("Options"), gap=14)
        self.visual = self.switch_row(tr("PDF: turn on if copied text comes out backwards"), False)
        self.keep = self.switch_row(tr("Keep temporary files (uses more disk space)"), False)
        self.pictures: tk.StringVar | None = None
        if ask_pictures:  # the pages do not exist yet, so their numbers are typed
            app._label(self.body, tr("Pages to keep as pictures (1 is the cover)"), bg="bg").pack(
                anchor="w", pady=(int(10 * app.scale), 0)
            )
            app._label(self.body, tr("For example: 1, 3, 5-7. Leave empty for none."),
                       role="muted", bg="bg", font=app.fonts.small).pack(anchor="w")  # fmt: skip
            self.pictures = tk.StringVar(master=self, value="1")
            RtlEntry(self.body, app, self.pictures).pack(fill="x", pady=(3, 0))
        self.warning = app._label(self.body, "", bg="bg")
        self.warning.pack(anchor="w", pady=(int(10 * app.scale), 0))
        row = app._frame(self.body, bg="bg")
        row.pack(anchor="e", pady=(int(8 * app.scale), 0))
        self.button(row, tr("Cancel"), self.destroy).pack(side="left", padx=int(8 * app.scale))
        self.button(row, tr(start_text), self._start, "primary").pack(side="left")
        mirror(self.body)

    def options(self) -> dict:
        chosen = {
            "formats": tuple(k for k, s in self.switches.items() if s.get()),
            "visual_order": self.visual.get(),
            "keep": self.keep.get(),
        }
        if self.pictures is not None:
            chosen["picture_pages"] = self.pictures.get().strip()
        return chosen

    def _start(self) -> None:
        options = self.options()
        if not options["formats"]:
            self.warning.configure(text=tr("Choose at least one file to create."))
            return
        if not valid_pages(options.get("picture_pages", "")):
            self.warning.configure(text=tr("Write picture pages like this: 1, 3, 5-7"))
            return
        self.destroy()
        self.on_start(options)


class PagePicker(_Window):
    """Thumbnails, a screenful at a time; click a page to keep it as a picture."""

    def __init__(self, app, host, images: list[str], chosen: set[int], on_done):
        super().__init__(app, host, "Picture pages")
        self.images, self.chosen, self.on_done = images, set(chosen), on_done
        self.first = 0
        self.grid_frame = app._frame(self.body, bg="bg")
        self.grid_frame.pack()
        row = app._frame(self.body, bg="bg")
        row.pack(fill="x", pady=(int(12 * app.scale), 0))
        self.button(row, "‹", lambda: self._turn(-1)).pack(side="left")
        self.button(row, "›", lambda: self._turn(1)).pack(side="left", padx=int(8 * app.scale))
        self.button(row, tr("Done"), self._done, "primary").pack(side="right")
        self._draw()

    def _turn(self, step: int) -> None:
        first = self.first + step * PER_SCREEN
        if 0 <= first < len(self.images):
            self.first = first
            self._draw()

    def toggle(self, number: int) -> None:
        self.chosen ^= {number}

    def _draw(self) -> None:
        for child in self.grid_frame.winfo_children():
            child.destroy()
        size = int(150 * self.app.scale)
        self.configure(cursor="watch")  # PDF pages take a moment to draw
        self.update_idletasks()
        paths = self.images[self.first : self.first + PER_SCREEN]
        self.configure(cursor="")
        shown = 0
        for slot, path in enumerate(paths):
            number = self.first + slot + 1
            try:
                with Image.open(path) as image:
                    image.thumbnail((size, size))
                    photo = ImageTk.PhotoImage(image.convert("RGB"), master=self)
            except OSError:
                continue
            shown += 1
            box = tk.Checkbutton(
                self.grid_frame, image=photo, text=str(number), compound="top",
                indicatoron=False, bd=4, command=lambda n=number: self.toggle(n),
            )  # fmt: skip
            box.image = photo  # Tk does not keep the picture alive itself
            if number in self.chosen:
                box.select()
            self.app.themer.track(box, bg="bg", fg="text", selectcolor="accent",
                                  activebackground="bg")  # fmt: skip
            box.grid(row=slot // 4, column=slot % 4, padx=4, pady=4)
        if paths and not shown:
            self.app._label(
                self.grid_frame, tr("That file could not be read."), role="danger", bg="bg"
            ).pack()

    def _done(self) -> None:
        self.destroy()
        self.on_done(self.chosen)
