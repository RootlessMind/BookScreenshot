"""Make a PDF from a folder of images."""

from __future__ import annotations

import logging
import os
import queue
import threading
import tkinter as tk
from tkinter import filedialog
from typing import TYPE_CHECKING

from .. import imagepdf
from .. import legacy_capture as legacy
from .. import watermark as wm
from ..audio import SoundEvent
from ..i18n import tr
from .fs import open_folder
from .path_box import PathBox
from .rtl_text import RtlEntry
from .widgets import PillButton, Switch

if TYPE_CHECKING:  # pragma: no cover
    from .app import App

LOGGER = logging.getLogger("bookscreenshot.gui")


class ImagesPdfPage(tk.Frame):
    """The "Images → PDF" tab."""

    def __init__(self, parent: tk.Misc, app: App):
        super().__init__(parent)
        self.app = app
        s = app.scale
        self.images: list[str] = []
        self.pdf_dir = app.pdf_dir  # "" = next to the images
        self._pdf_dir_chosen_here = False
        self._queue: queue.Queue = queue.Queue()
        self._busy = False
        self._last_folder = ""
        self.configure(bg=app.themer.p["bg"])
        app.themer.track(self, bg="bg")
        self.is_stage = True  # its pieces can be dragged anywhere on the page
        body = app._frame(self, bg="bg")
        body.pack(anchor="n", padx=int(26 * s), pady=int(22 * s))
        wrap = int(520 * s)
        app._words(
            "images.title", body, tr("Make a PDF from images"), {"anchor": "w"},
            bg="bg", font=app.fonts.heading,
        )  # fmt: skip
        app._words(
            "images.intro", body, tr("Pick a folder with your images. They are added in "
            "file-name order (page_2 comes before page_10). Your images are never changed."),
            {"anchor": "w", "pady": (int(4 * s), int(14 * s))},
            role="muted", bg="bg", font=app.fonts.small, justify="left", wraplength=wrap,
        )  # fmt: skip

        self.folder_var = tk.StringVar()
        self.source_box = self._path_row(
            body, tr("Images folder"), self.folder_var, self._browse_folder,
            shown=lambda: self._last_folder, apply=self.set_folder, kind="source",
            allow_empty=False, name="images.folder",
        )  # fmt: skip
        self.count_label = app._words(
            "images.count", body, "", {"anchor": "w", "pady": (4, int(12 * s))},
            role="muted", bg="bg", font=app.fonts.small, justify="left", wraplength=wrap,
        )  # fmt: skip

        app._words("images.name.label", body, tr("PDF file name"), {"anchor": "w"},
                   role="muted", bg="bg", font=app.fonts.small)  # fmt: skip
        self.name_var = tk.StringVar()
        app._piece("images.name.box", body, lambda m: RtlEntry(m, app, self.name_var),
                   fill="x", pady=(3, int(12 * s)))  # fmt: skip
        self.out_var = tk.StringVar()
        self.out_box = self._path_row(
            body,
            tr("Save the PDF in"),
            self.out_var,
            self._browse_out,
            extra=(tr("Default"), self._default_out),
            shown=self._out_shown, apply=self._set_out, name="images.out",
        )
        self._show_out()

        row = app._frame(body, bg="bg")
        row.pack(fill="x", pady=(int(16 * s), 0))
        has_rules = any(rule.enabled for rule in app.watermark_rules)
        self.wm_switch = app._piece("images.watermarks.switch", row, lambda m: Switch(
            m, app.themer, s, has_rules and app.watermark_enabled, parent_bg="bg"
        ), side="right")  # fmt: skip
        left = app._frame(row, bg="bg")
        left.pack(side="left")
        app._words("images.watermarks.text", left, tr("Add my watermarks"), {"anchor": "w"},
                   bg="bg")  # fmt: skip
        self.wm_hint = app._words(
            "images.watermarks.hint", left, "", {"anchor": "w"},
            role="muted", bg="bg", font=app.fonts.small,
        )  # fmt: skip
        self._sync_watermarks(initial=True)

        self.status = app._words(
            "images.status", body, "", {"anchor": "w", "pady": (int(14 * s), 0)},
            bg="bg", font=app.fonts.small, justify="left", wraplength=wrap,
        )  # fmt: skip
        buttons = app._frame(body, bg="bg")
        buttons.pack(fill="x", pady=(int(14 * s), 0))
        self._go_holder = app._frame(buttons, bg="bg")
        self._go_holder.pack(side="right")
        self.go = app._piece("images.create", self._go_holder, lambda m: PillButton(
            m, app.themer, s, tr("Create PDF"), self._create, kind="primary",
            font=app.fonts.bold, parent_bg="bg", height=38, min_width=130,
        ))  # fmt: skip
        self.go.commits_paths = True  # type: ignore[attr-defined]
        self.go.set_enabled(False)
        holder = app._frame(buttons, bg="bg")  # shown once there is a PDF to open
        self.open_button = app._piece("images.open", holder, lambda m: PillButton(
            m, app.themer, s, tr("Open folder"), self._open, font=app.fonts.base,
            parent_bg="bg", height=38,
        ))  # fmt: skip
        app._shows_in(self.open_button, holder)
        self._result_folder = ""
        self._last_result: tuple | None = None  # (path, count, result) of the last PDF
        self.after(100, self._poll)

    def state(self) -> dict:
        """What was chosen, to put back after the window is rebuilt."""
        return {
            "folder": self._last_folder,
            "name": self.name_var.get(),
            "pdf_dir": self.pdf_dir,
            "chosen_here": self._pdf_dir_chosen_here,
            "watermarks": self.wm_switch.get(),
            "result": self._last_result,
        }

    def restore(self, state: dict) -> None:
        if state["folder"]:
            self.set_folder(state["folder"])
        self.name_var.set(state["name"])
        self.pdf_dir = state["pdf_dir"]
        self._pdf_dir_chosen_here = state["chosen_here"]
        self._show_out()
        self.wm_switch.set(state["watermarks"])
        if state["result"]:
            self._show_result(*state["result"])

    def on_show(self) -> None:
        """Pick up changes made in the Watermarks and Settings tabs."""
        self._sync_watermarks()
        if not self._pdf_dir_chosen_here:
            self.pdf_dir = self.app.pdf_dir
            self._show_out()

    def _sync_watermarks(self, initial: bool = False) -> None:
        app = self.app
        has_rules = any(rule.enabled for rule in app.watermark_rules)
        self.wm_hint.configure(
            text=tr("Uses the ticked watermarks from the Watermarks tab.")
            if has_rules
            else tr("Set up watermarks in the Watermarks tab first.")
        )
        if not has_rules:
            self.wm_switch.set(False)
        elif initial:
            self.wm_switch.set(app.watermark_enabled)

    # -- helpers ----------------------------------------------------------------------

    # -- helpers ----------------------------------------------------------------------

    def _path_row(self, parent, title, var, browse, extra=None, name="", **box) -> PathBox:
        app, s = self.app, self.app.scale
        app._words(f"{name}.label", parent, title, {"anchor": "w"},
                   role="muted", bg="bg", font=app.fonts.small)  # fmt: skip
        row = app._frame(parent, bg="bg")
        row.pack(fill="x", pady=(3, 0))
        entry = app._piece(f"{name}.box", row, lambda m: PathBox(m, app, var, **box),
                           side="left", fill="x", expand=True)  # fmt: skip
        buttons = [("browse", tr("Browse…"), browse, 8)]
        if extra:
            buttons.append(("default", extra[0], extra[1], 6))
        for part, text, command, gap in buttons:
            app._piece(f"{name}.{part}", row, lambda m, t=text, c=command: PillButton(
                m, app.themer, s, t, c, font=app.fonts.base, parent_bg="bg", height=32
            ), side="left", padx=(gap, 0))  # fmt: skip
        return entry

    def _out_shown(self) -> str:
        return self.pdf_dir or tr("Default (inside the images folder)")

    def _show_out(self) -> None:
        self.out_var.set(self._out_shown())

    def _set_out(self, folder: str) -> None:
        self.pdf_dir = folder
        self._pdf_dir_chosen_here = True
        self._show_out()

    def _default_out(self) -> None:
        self._set_out("")

    def _browse_out(self) -> None:
        chosen = filedialog.askdirectory(
            parent=self.winfo_toplevel(), title=tr("Save the PDF in"), mustexist=False
        )
        if chosen:
            self._set_out(chosen)

    def _boxes_ready(self, then) -> bool:
        """Take anything typed but not yet entered; `then` runs after a question is answered."""
        return self.source_box.commit(then) and self.out_box.commit(then)

    def leave_check(self, retry) -> bool:
        return self._boxes_ready(retry)

    def _browse_folder(self) -> None:
        chosen = filedialog.askdirectory(
            parent=self.winfo_toplevel(), title=tr("Choose the folder with your images")
        )
        if chosen:
            self.set_folder(chosen)

    def set_folder(self, folder: str) -> None:
        self._last_folder = folder
        self.folder_var.set(folder)
        self.images = imagepdf.list_images(folder)
        if self.images:
            first, last = (os.path.basename(self.images[0]), os.path.basename(self.images[-1]))
            self.count_label.configure(
                text=tr(
                    '{count} images found: from {first} to {last}',
                    count=len(self.images), first=first, last=last
                ),  # fmt: skip
                fg=self.app.themer.p["muted"],
            )  # fmt: skip
            self.name_var.set(os.path.basename(folder.rstrip("/\\\\")) or "Images")
        else:
            self.count_label.configure(
                text=tr("No images found in this folder "
                "(PNG, JPG, BMP, TIFF, WebP and GIF are supported)."),
                fg=self.app.themer.p["danger"],
            )  # fmt: skip
        self.go.set_enabled(bool(self.images) and not self._busy)
        self.status.configure(text="")
        self.open_button.pack_forget()
        self._last_result = None

    # -- creating ---------------------------------------------------------------------

    def _create(self) -> None:
        if not self._boxes_ready(self._create):
            return
        if self._busy or not self.images:
            return
        name = legacy.clean_name(self.name_var.get().strip() or "Images")
        folder = self.pdf_dir or self._last_folder
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError as exc:
            self.status.configure(
                text=tr(
                    'Could not use that folder: {error}', error=exc
                ), fg=self.app.themer.p["danger"]  # fmt: skip
            )
            return
        pdf_path = legacy.unique_file_path(folder, name + ".pdf")
        rules = list(self.app.watermark_rules) if self.wm_switch.get() else []
        self._busy = True
        self.go.set_enabled(False)
        self.status.configure(
            text=tr(
                'Creating the PDF from {count} images…', count=len(self.images)
            ), fg=self.app.themer.p["muted"]  # fmt: skip
        )
        images = list(self.images)

        def work() -> None:
            try:
                result = wm.build_pdf(images, pdf_path, rules)
                self._queue.put(("ok", pdf_path, len(images), result))
            except Exception as exc:
                LOGGER.exception("PDF from images failed")
                self._queue.put(("error", str(exc)))

        threading.Thread(target=work, name="ImagesToPdf", daemon=True).start()

    @property
    def busy(self) -> bool:
        """A PDF is being made."""
        return self._busy

    def _poll(self) -> None:
        try:
            item = self._queue.get_nowait()
        except queue.Empty:
            if self.winfo_exists():
                self.after(100, self._poll)
            return
        self._busy = False
        self.go.set_enabled(bool(self.images))
        p = self.app.themer.p
        if item[0] == "ok":
            self._show_result(*item[1:])
            self.app.audio.notify(SoundEvent.PDF_GENERATED)
        else:
            self.status.configure(
                text=tr('The PDF could not be created: {error}', error=item[1]), fg=p["danger"]
            )  # fmt: skip
            self.app.audio.notify(SoundEvent.CAPTURE_FAILED)
        if self.winfo_exists():
            self.after(100, self._poll)

    def _show_result(self, path: str, count: int, result) -> None:
        self._last_result = (path, count, result)
        p = self.app.themer.p
        marks = (
            " " + tr(
                "Watermark on page(s) {pages}.",
                pages=", ".join(map(str, result.applied_pages[:6])),
            )
            if result.applied_pages
            else ""
        )
        notes = "\n" + "\n".join(result.warnings) if result.warnings else ""
        self.status.configure(
            text=tr(
                'PDF created with {count} pages:\n{path}{marks}{notes}',
                count=count, path=path, marks=marks, notes=notes
            ), fg=p["ok"]  # fmt: skip
        )
        self._result_folder = os.path.dirname(path)
        self.open_button.pack(side="right", padx=(0, 8), before=self._go_holder)

    def _open(self) -> None:
        if self._result_folder:
            open_folder(self._result_folder)
