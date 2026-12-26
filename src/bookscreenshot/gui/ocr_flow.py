"""Installing the optional OCR module and reading a list of books with it."""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from tkinter import filedialog
from typing import TYPE_CHECKING

from ..downloads import InstallResult
from ..i18n import tr
from ..imagepdf import list_images
from ..ocr import OcrModule, estimate, installer, runner
from .dialogs import Dialog
from .fs import open_folder

if TYPE_CHECKING:  # pragma: no cover
    import tkinter as tk

    from .app import App


@dataclass
class Job:
    source: Path
    name: str
    parent: str  # where the result folder is made
    picture_pages: str


def unique_folder(parent: str, name: str) -> str:
    """`parent/name`, or `parent/name 2` and so on if that folder exists."""
    candidate, number = os.path.join(parent, name), 2
    while os.path.exists(candidate):
        candidate = os.path.join(parent, f"{name} {number}")
        number += 1
    return candidate


def ensure_module(app: App, window: tk.Misc, module: OcrModule, then: Callable[[], None]) -> None:
    """Run `then` once the module is there, offering to get it first."""
    if module.is_installed():
        then()
        return

    def closed(ok: bool) -> None:
        if ok and window.winfo_exists():
            then()

    def answered(key: str) -> None:
        if key == "no" or not window.winfo_exists():
            return
        source = None
        if key == "folder":
            source = filedialog.askdirectory(parent=window.winfo_toplevel(),
                                             title=tr("Choose your OCR folder"))  # fmt: skip
            if not source:
                return
        from .settings_window import InstallDialog

        cancel = threading.Event()
        InstallDialog(
            app, title=tr("Install the OCR module"), parent=window.winfo_toplevel(),
            on_closed=closed, on_cancel=cancel.set,
            work=lambda report: installer.install_ocr(
                module, report, cancel=cancel, source=Path(source) if source else None
            ),
        )  # fmt: skip

    text = tr(
        "Reading the text of your pages needs a free open-source component, ketab-ocr, and its "
        "reading models. They are about 470 MB in total. They are downloaded from PyPI and "
        "Hugging Face, checked, and kept in the app’s Modules folder (files this computer already "
        "has are copied); nothing else on your "
        "computer is changed. To remove them later, delete the folder Modules\\ocr.\n\n"
        "It is made for printed Persian books. Each part has its own license, listed below. "
        "By downloading or using them you agree to those licenses."
    )  # fmt: skip
    other = module.made_for()
    if other:
        text = tr(
            "This OCR folder was made for another Python or kind of computer: {made}.",
            made=other,
        ) + "\n\n" + text
    Dialog(
        app, "OCR module", text,
        [(tr("Not now"), "no", "secondary"), (tr("Use a folder I have…"), "folder", "secondary"),
         (tr("Download and install"), "install", "primary")],
        default="install", cancel="no", heading=tr("A larger download is needed"),
        on_result=answered,
        entries=installer.license_entries(),
        links=[(tr("ketab-ocr project"), "https://github.com/iw4p/ketab-ocr")],
    )  # fmt: skip


def read_books(
    app: App, window: tk.Misc, module: OcrModule, jobs: list[Job], options: dict,
    cleanup: Callable[[], None] | None = None,
    finished: Callable[[list[Path]], None] | None = None,
) -> None:
    """Read the books one after another in one progress window. A failure skips that book."""
    from .settings_window import InstallDialog

    cancel = threading.Event()
    done: list[str] = []
    read: list[Path] = []  # sources that need no second reading

    def work(report) -> InstallResult:
        failed: list[str] = []
        for index, job in enumerate(jobs):
            if cancel.is_set():
                break
            title = tr("Book {number} of {total}: {name}",
                       number=index + 1, total=len(jobs), name=job.name)  # fmt: skip

            def progress(message, fraction, index=index, title=title):
                part = None if fraction is None else (index + fraction) / len(jobs)
                report(f"{title}\n{message}", part)

            try:
                os.makedirs(job.parent, exist_ok=True)
                started = time.monotonic()
                out = unique_folder(job.parent, f"{job.name} - OCR")
                result = runner.run_ocr(
                    module, job.source, out, title=job.name, progress=progress, cancel=cancel,
                    picture_pages=job.picture_pages, **options,
                )  # fmt: skip
            except OSError as exc:
                failed.append(f"{job.name}: {exc}")
                continue
            if result.ok:
                done.append(out)
                read.append(job.source)
                pages = len(list_images(job.source)) if job.source.is_dir() else 0
                if pages >= 20:  # short runs are mostly the time the models take to load
                    app.prefs.set(estimate.SPEED_PREF,
                                  round((time.monotonic() - started) / pages, 2))  # fmt: skip
            elif not result.canceled:
                failed.append(f"{job.name}: {result.message}")
        app.ocr_reading = False
        if cleanup:
            cleanup()
        lines = [tr("{done} of {total} books were read.", done=len(done), total=len(jobs))]
        if cancel.is_set():
            lines.append(tr("Canceled."))
        lines += done[-3:] + failed[:3]
        return InstallResult(len(done) == len(jobs), "\n".join(lines))

    def closed(_ok: bool) -> None:
        if finished and read:
            finished(read)
        if done:  # one book: its folder; several: where the last one went
            open_folder(done[0] if len(done) == 1 else os.path.dirname(done[-1]))

    app.ocr_reading = True
    InstallDialog(
        app, title=tr("Reading the text"), parent=window.winfo_toplevel(), on_closed=closed,
        on_cancel=cancel.set, work=work,
    )  # fmt: skip
