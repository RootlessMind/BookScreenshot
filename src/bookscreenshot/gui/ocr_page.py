"""The OCR tab: a list of books to read."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog
from typing import TYPE_CHECKING

from .. import legacy_capture as legacy
from .. import sizing
from ..i18n import mirror, tr
from ..imagepdf import list_images
from ..ocr import OcrModule, containers, installer, library, runner
from .dialogs import Dialog
from .my_tab import scroll_area
from .ocr_flow import Job, ensure_module, read_books
from .ocr_options import OptionsDialog, PagePicker, valid_pages
from .rtl_text import RtlEntry
from .widgets import PillButton, Switch

if TYPE_CHECKING:  # pragma: no cover
    from .app import App


class OcrPage(tk.Frame):
    def __init__(self, parent: tk.Misc, app: App):
        super().__init__(parent)
        self.app = app
        s = app.scale
        self.books: list[library.Book] = []
        self.module = OcrModule(legacy.APP_PATHS.modules)
        app.themer.track(self, bg="bg")
        self.is_stage = True
        area = scroll_area(app, self, "ocr", fill="both", expand=True)
        body = app._frame(area, bg="bg")
        body.pack(anchor="n", padx=int(26 * s), pady=int(18 * s))
        wrap = int(520 * s)
        app._words("ocr.title", body, tr("Read the text of books"), {"anchor": "w"},
                   bg="bg", font=app.fonts.heading)  # fmt: skip
        app._words(
            "ocr.intro", body,
            tr("Language: Persian (printed books). Reading is heavy on the processor "
               "and takes a few minutes for a whole book."),
            {"anchor": "w", "pady": (int(4 * s), int(8 * s))},
            role="muted", bg="bg", font=app.fonts.small, justify="left", wraplength=wrap,
        )  # fmt: skip

        row = app._frame(body, bg="bg")
        row.pack(fill="x")
        self.module_label = app._words("ocr.module.text", row, "", {"side": "left"},
                                       role="muted", bg="bg", font=app.fonts.small)  # fmt: skip
        self.module_button = app._piece(
            "ocr.module.button", row,
            lambda m: self._button(m, tr("Install…"), self._module_action), side="right",
        )  # fmt: skip

        row = app._frame(body, bg="bg")
        row.pack(fill="x", pady=(int(10 * s), int(8 * s)))
        for name, text, command, pack in (
            ("folder", tr("Add a folder…"), self._add_folder, {"side": "left"}),
            ("files", tr("Add book files…"), self._add_files,
             {"side": "left", "padx": int(8 * s)}),
            ("clear", tr("Clear the list"), self._clear, {"side": "right"}),
        ):  # fmt: skip
            app._piece(f"ocr.add.{name}", row,
                       lambda m, t=text, c=command: self._button(m, t, c), **pack)  # fmt: skip

        self.start = app._piece("ocr.start", body, lambda m: PillButton(
            m, app.themer, s, tr("Start"), self._start, kind="primary", font=app.fonts.bold,
            parent_bg="bg", height=38, min_width=130,
        ), anchor="e", pady=(0, int(8 * s)))  # fmt: skip
        # the list is one piece: its lines come and go
        self.rows = app._piece("ocr.list", body, app._frame, fill="x")
        self._show_books()
        self.on_show()

    def _button(self, parent, text, command) -> PillButton:
        return PillButton(parent, self.app.themer, self.app.scale, text, command,
                          font=self.app.fonts.base, parent_bg="bg", height=32)  # fmt: skip

    # -- the module -------------------------------------------------------------------

    def on_show(self) -> None:
        installed = self.module.is_installed()
        size = round(self.module.disk_size() / sizing.MB) if installed else 0
        self.module_label.configure(
            text=tr("OCR module installed ({size} MB)", size=size)
            if installed
            else tr("OCR module not installed")
        )
        self.module_button.set_text(tr("Remove") if installed else tr("Install…"))

    def _module_action(self) -> None:
        if not self.module.is_installed():
            ensure_module(self.app, self, self.module, self.on_show)
            return

        def answered(key: str) -> None:
            if key == "remove":
                installer.uninstall(self.module)
                self.on_show()

        Dialog(
            self.app, "OCR module", "Remove the OCR module and its models from this computer?",
            [(tr("Cancel"), "no", "secondary"), (tr("Remove"), "remove", "primary")],
            default="no", cancel="no", on_result=answered,
        )  # fmt: skip

    # -- the list ---------------------------------------------------------------------

    def add_books(self, books: list[library.Book]) -> None:
        known = {s.path for b in self.books for s in b.sources}
        self.books += [b for b in books if not known & {s.path for s in b.sources}]
        self._show_books()

    def _add_folder(self) -> None:
        chosen = filedialog.askdirectory(parent=self.winfo_toplevel(), title=tr("Add a folder…"))
        if chosen:
            found = library.find_books(chosen)
            if not found:
                Dialog(self.app, "OCR", "No pictures or book files were found in that folder.",
                       [(tr("Close"), "ok", "primary")], default="ok", cancel="ok")  # fmt: skip
            self.add_books(found)

    def _add_files(self) -> None:
        kinds = " ".join(f"*{s}" for s in (".pdf", *containers.SUFFIXES))
        chosen = filedialog.askopenfilenames(
            parent=self.winfo_toplevel(), title=tr("Add book files…"),
            filetypes=[(tr("Book files"), kinds)],
        )  # fmt: skip
        books = [library.file_book(Path(p)) for p in chosen]
        self.add_books(books)
        if any(s.problem == containers.NEEDS_DJVU for b in books for s in b.sources):
            self._explain_djvu()

    def _explain_djvu(self) -> None:
        message = tr(
            "DjVu files need DjVuLibre, a free program under the GNU General Public License. "
            "BookScreenshot does not include it. If you agree to its license, install it from "
            "its own website, then add the file again."
        )
        Dialog(
            self.app, "OCR", message, [(tr("Close"), "ok", "primary")], default="ok", cancel="ok",
            links=[("DjVuLibre", containers.DJVULIBRE_PAGE),
                   (tr("License"), containers.DJVULIBRE_LICENSE)],
        )  # fmt: skip

    def finished(self, paths: list[Path]) -> None:
        """Take what was read off the list; a book with something left to read stays."""
        done, left = set(paths), []
        for book in self.books:
            chosen = [s for s in book.sources if s.selected]
            if chosen and all(s.path in done for s in chosen):
                continue
            for source in chosen:
                if source.path in done:
                    source.selected = False
            left.append(book)
        self.books = left
        self._show_books()

    def restore_books(self, books: list[library.Book]) -> None:
        """Put the list back after the window was rebuilt."""
        self.books = list(books)
        self._show_books()

    def _clear(self) -> None:
        self.books = []
        self._show_books()

    def _show_books(self) -> None:
        app, s = self.app, self.app.scale
        for child in self.rows.winfo_children():
            child.destroy()
        self.pages_vars: list[tk.StringVar] = []
        if not self.books:
            app._label(self.rows, tr("Nothing added yet."), role="muted").pack(
                anchor="w", padx=8, pady=8
            )
        for book in self.books:
            frame = app._frame(self.rows)
            frame.pack(fill="x", padx=int(8 * s), pady=int(6 * s))
            app._label(frame, book.name, font=app.fonts.bold).pack(anchor="w")
            if len(book.sources) > 1:
                app._label(
                    frame, tr("These look like the same book. Tick what to read."),
                    role="muted", font=app.fonts.small,
                ).pack(anchor="w")  # fmt: skip
            for source in book.sources:
                if source.is_container:
                    kind = source.path.suffix[1:].upper()
                    text = tr("{kind}, {count} pages", kind=kind, count=source.pages)
                else:
                    kind = "PDF, {count} pages" if source.is_pdf else "Pictures, {count} pages"
                    text = tr(kind, count=source.pages)
                line = app._frame(frame)
                line.pack(anchor="w", pady=1)
                switch = Switch(
                    line, app.themer, s, source.selected,
                    lambda on, src=source: self._tick(src, on),
                )  # fmt: skip
                switch.pack(side="left")
                app._label(line, f"{text}: {source.path.name}").pack(side="left", padx=int(8 * s))
            row = app._frame(frame)
            row.pack(anchor="w")
            app._label(row, tr("Picture pages"), role="muted", font=app.fonts.small).pack(
                side="left"
            )
            var = tk.StringVar(value=book.picture_pages)
            var.trace_add("write", lambda *_a, b=book, v=var: setattr(b, "picture_pages", v.get()))
            self.pages_vars.append(var)
            RtlEntry(row, app, var).pack(side="left", padx=int(8 * s))
            # pictures are quicker to show than PDF pages, so a folder comes first
            picked = next((x for x in book.sources if not x.is_file), None) or next(
                (x for x in book.sources if x.is_pdf), None
            )
            if picked is not None:
                PillButton(
                    row, app.themer, s, tr("Choose…"),
                    lambda x=picked, b=book, v=var: self._pick(x, b, v),
                    font=app.fonts.small, parent_bg="surface", height=28,
                ).pack(side="left")  # fmt: skip
            mirror(frame)  # rows added later are not reached by the page's own mirroring
        self.start.set_enabled(bool(self.books))

    def _tick(self, source: library.Source, on: bool) -> None:
        source.selected = on

    def _pick(self, source: library.Source, book: library.Book, var: tk.StringVar) -> None:
        chosen = {int(p) for p in book.picture_pages.split(",") if p.strip().isdecimal()}
        def show(pages) -> None:
            PagePicker(self.app, self.winfo_toplevel(), pages, chosen,
                       lambda found: var.set(",".join(map(str, sorted(found)))))  # fmt: skip

        if not source.is_pdf:
            show(list_images(source.path))
            return
        module = OcrModule(legacy.APP_PATHS.modules)  # it draws the PDF pages
        ensure_module(
            self.app, self.winfo_toplevel(), module,
            lambda: show(runner.PdfThumbnails(module, source.path, source.pages)),
        )  # fmt: skip

    # -- reading ----------------------------------------------------------------------

    def jobs(self) -> list[Job]:
        jobs = []
        for book in self.books:
            chosen = [s for s in book.sources if s.selected]
            for source in chosen:
                name = legacy.clean_name(book.name)
                if len(chosen) > 1 and source.is_file:
                    name += f" ({source.path.suffix[1:].upper()})"
                parent = self.app.pdf_dir or str(
                    source.path.parent if source.is_file else source.path
                )
                jobs.append(Job(source.path, name, parent, book.picture_pages.strip()))
        return jobs

    def _start(self) -> None:
        jobs = self.jobs()
        if not jobs:
            return
        if any(not valid_pages(j.picture_pages) for j in jobs):
            Dialog(self.app, "OCR", "Write picture pages like this: 1, 3, 5-7",
                   [(tr("Close"), "ok", "primary")], default="ok", cancel="ok")  # fmt: skip
            return

        files = [j.source for j in jobs if j.source.suffix.lower() in containers.SUFFIXES]
        broken = []
        for path in files:
            pages, problem = containers.inspect(path)
            if not pages:
                broken.append(f"{path.name}: {tr(problem)}")
        if broken:
            message = tr("These files cannot be read:")
            Dialog(self.app, "OCR", message + "\n\n" + "\n".join(broken),
                   [(tr("Close"), "ok", "primary")], default="ok", cancel="ok")  # fmt: skip
            return
        typed = [p.name for p in files if containers.has_text(p)]

        def ready() -> None:
            self.on_show()
            OptionsDialog(
                self.app, self.winfo_toplevel(),
                lambda options: read_books(
                    self.app, self, self.module, jobs, options, finished=self.finished
                ),
            )  # fmt: skip

        def proceed() -> None:
            ensure_module(self.app, self, self.module, ready)

        if not typed:
            proceed()
            return
        message = tr(
            "These files already contain text. Reading works on their pictures only, "
            "so the result can lack the text that is already there. Continue anyway?"
        )
        Dialog(
            self.app, "OCR", message + "\n\n" + "\n".join(typed),
            [(tr("Cancel"), "no", "secondary"), (tr("Continue"), "yes", "primary")],
            default="no", cancel="no",
            on_result=lambda key: proceed() if key == "yes" else None,
        )  # fmt: skip
