"""The screenshot editor's help: what each part does and how to use it. It does not block the
editor, so it can stay open beside it while trying things out."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from ..i18n import is_rtl, mirror, tr
from .rtl_draw import render
from .widgets import PillButton, bring_to_front, set_dark_titlebar

SECTIONS = (
    ("Crop", (
        "Drag on the picture to draw the area to keep.",
        "Drag a corner or an edge of the frame to resize it. Drag inside it to move it.",
        "Reset crop goes back to the area the editor opened with.",
        "After a Region screenshot, the area you finish with is used by Repeat last region.",
    )),
    ("Zoom and move", (
        "Hold Ctrl and scroll the mouse wheel over the picture to zoom at the pointer.",
        "− and + zoom out and in. 100% shows real pixels. Fit shows the whole picture.",
        "Keys: Ctrl + plus, Ctrl + minus, and Ctrl+0 for Fit.",
        "Move an enlarged picture with the wheel (Shift + wheel for sideways), or drag it "
        "with the middle or right mouse button.",
    )),
    ("Watermarks", (
        "Add my watermarks puts the ticked watermarks on the picture.",
        "Add another watermark makes a new one. Click one in the list to change it.",
        "Copy (above the list) duplicates a watermark. Remove deletes it, Clear all deletes "
        "them all.",
        "Import… and Export… load and save watermarks as files.",
        "Choose Text or Image, then color, font, position, size, opacity, rotation and margin.",
        "Reset to default restores the look and keeps your text or image.",
        "Changes are saved automatically and are shared with the Watermarks tab.",
    )),
    ("Typing text", (
        "Enter starts a new line. Ctrl+Shift+2 types a half-space.",
        "Double-click selects a word, triple-click a line.",
        "Ctrl+A, C, X, V select all, copy, cut and paste. Ctrl+Z undoes, Ctrl+Y redoes.",
        "If you see empty boxes, choose a font that has Persian letters, such as Arial.",
    )),
    ("Finishing", (
        "Save (Ctrl+S) puts the picture in your screenshot folder.",
        "Save as… lets you choose the name and place.",
        "Copy (under the picture, or Ctrl+C) copies the picture. While you are typing in a "
        "box, Ctrl+C copies the text instead.",
        "Done closes the editor, and asks first if the picture was not saved or copied.",
        "Esc closes it at once, without asking.",
    )),
)  # fmt: skip


class EditorHelp(tk.Toplevel):
    def __init__(self, app, owner: tk.Toplevel):
        super().__init__(owner)
        s = app.scale
        self.title(tr("Editor help"))
        self.transient(owner)
        app.themer.track(self, bg="bg")
        body = tk.Frame(self)
        app.themer.track(body, bg="bg")
        body.pack(fill="both", expand=True, padx=int(16 * s), pady=int(14 * s))
        row = tk.Frame(body)
        app.themer.track(row, bg="bg")
        row.pack(side="bottom", fill="x", pady=(int(10 * s), 0))
        PillButton(
            row, app.themer, s, tr("Close"), self.destroy, kind="primary", font=app.fonts.base,
            parent_bg="bg", min_width=90,
        ).pack(side="right")  # fmt: skip
        if is_rtl():  # a text box cannot show right-to-left text, so the help is drawn
            self.box = tk.Canvas(body, highlightthickness=0, width=1, height=1)
            app.themer.track(self.box, bg="field")
            text = "\n".join(
                line
                for heading, lines in SECTIONS
                for line in ("", f"« {tr(heading)} »", *(f"• {tr(item)}" for item in lines))
            )  # fmt: skip
            self.box.bind("<Configure>", lambda e: self._draw(app, text, e.width))
            self.box.bind(
                "<MouseWheel>",
                lambda e: self.box.yview_scroll(-3 if e.delta > 0 else 3, "units"),
            )  # fmt: skip
        else:
            self.box = tk.Text(
                body, wrap="word", relief="flat", bd=0, highlightthickness=0, font=app.fonts.base,
                padx=int(14 * s), pady=int(6 * s), cursor="arrow", width=1, height=1,
            )  # fmt: skip
            app.themer.track(self.box, bg="field", fg="text")
        scroll = ttk.Scrollbar(
            body, orient="vertical", command=self.box.yview, style="Thin.Vertical.TScrollbar"
        )
        self.box.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.box.pack(side="left", fill="both", expand=True)
        if not is_rtl():
            self.box.tag_configure("head", font=app.fonts.bold, spacing1=int(10 * s), spacing3=4)
            self.box.tag_configure("item", lmargin2=int(14 * s), spacing3=3)
            for heading, lines in SECTIONS:
                self.box.insert("end", tr(heading) + "\n", "head")
                for line in lines:
                    self.box.insert("end", f"•  {tr(line)}\n", "item")
            self.box.configure(state="disabled")
        self.bind("<Escape>", lambda _e: self.destroy())
        width = int(min(560 * s, self.winfo_screenwidth() - 80))
        height = int(min(640 * s, self.winfo_screenheight() - 140))
        owner.update_idletasks()
        x = owner.winfo_rootx() + (owner.winfo_width() - width) // 2
        y = owner.winfo_rooty() + (owner.winfo_height() - height) // 3
        self.geometry(f"{width}x{height}+{max(0, x)}+{max(0, y)}")
        set_dark_titlebar(self, app.is_dark)
        bring_to_front(self)
        self.box.focus_set()
        mirror(self)

    def _draw(self, app, text: str, width: int) -> None:
        pad = int(14 * app.scale)
        self.box.delete("all")
        self.photo = render(self.box, text, app.fonts.base, app.themer.p["text"], width - 2 * pad)
        self.box.create_image(width - pad, 0, image=self.photo, anchor="ne")
        self.box.configure(scrollregion=(0, 0, width, self.photo.height()), yscrollincrement=20)
