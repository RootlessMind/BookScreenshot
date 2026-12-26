"""Reading the text right after a capture or a screenshot."""

from __future__ import annotations

import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from .. import legacy_capture as legacy
from .. import sizing
from ..i18n import tr
from ..imagepdf import list_images
from ..ocr import OcrModule, estimate
from .ocr_flow import Job, ensure_module, read_books
from .ocr_options import OptionsDialog

if TYPE_CHECKING:  # pragma: no cover
    from .app import App


def module() -> OcrModule:
    return OcrModule(legacy.APP_PATHS.modules)


def choose(app: App, then: Callable[[dict], None], ask_pictures: bool = False) -> None:
    """Make sure the module is there, ask what to create, then hand the answer to `then`."""
    found = module()
    ensure_module(
        app, app.root, found,
        lambda: OptionsDialog(app, app.root, then, start_text="OK",
                              ask_pictures=ask_pictures),
    )  # fmt: skip


def estimate_line(
    app: App, options: dict, pages: int, picture_bytes: int, folder: str
) -> tuple[str, bool]:
    """The text for the Capture tab, and whether the drive looks too full."""
    speed = float(app.prefs.get(estimate.SPEED_PREF, estimate.SECONDS_PER_PAGE))
    result = estimate.estimate(pages, options["formats"], options["keep"], picture_bytes, speed)
    text = tr(
        "Reading the text afterwards: about {minutes} min, {size} MB of files, up to {peak} MB "
        "while working. It is heavy on the processor.",
        minutes=result.minutes, size=max(1, round(result.final_bytes / sizing.MB)),
        peak=max(1, round(result.peak_bytes / sizing.MB)),
    )  # fmt: skip
    path = Path(folder)
    while not path.exists() and path != path.parent:
        path = path.parent
    try:
        low = shutil.disk_usage(path).free < result.peak_bytes + sizing.SAFETY_BYTES
    except OSError:
        low = False
    return text, low


def peak_bytes(options: dict, pages: int, picture_bytes: int) -> int:
    """The most room that reading `pages` pages takes while it works."""
    return estimate.estimate(pages, options["formats"], options["keep"], picture_bytes).peak_bytes


def read_capture(app: App, result, options: dict) -> None:
    """Read a finished capture: its pictures, or its PDF if they are gone."""
    folder = Path(result.session_dir)
    source = folder if list_images(folder) else Path(result.pdf_path or "")
    if not source.exists() or source == Path():
        return
    options = dict(options)
    pictures = options.pop("picture_pages", "1")
    job = Job(source, folder.name, result.output_folder or str(folder), pictures)
    read_books(app, app.root, module(), [job], options)


def read_screenshot(app: App, path: Path) -> None:
    """Read one saved screenshot; the text goes into a folder beside it."""
    if getattr(app, "ocr_reading", False) or not module().is_installed():
        return
    work = Path(tempfile.mkdtemp(prefix="bookscreenshot-shot-"))
    try:
        shutil.copy2(path, work / path.name)
    except OSError:
        shutil.rmtree(work, ignore_errors=True)
        return
    if app.root.state() != "normal" and app.root.state() != "zoomed":
        app.tray_service.restore()  # the progress window must be seen
    options = dict(app.screenshots.read_options)
    read_books(
        app, app.root, module(), [Job(work, path.stem, str(path.parent), "")], options,
        cleanup=lambda: shutil.rmtree(work, ignore_errors=True),
    )  # fmt: skip
