"""Taking a screenshot from start to finish: hide the app, grab, choose, then save/copy/edit."""

from __future__ import annotations

import logging
import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from tkinter import filedialog
from typing import TYPE_CHECKING

from PIL import Image

from .. import sizing
from ..i18n import tr
from ..screenshots import clipboard, output, screens, windows
from ..screenshots.modes import WINDOW_MODES, After, Mode, after_for
from . import space_prompt
from .dropdown import Dropdown
from .ocr_after import read_screenshot
from .picker import RegionPicker, WindowPicker
from .rtl_draw import UiLabel
from .shot_editor import AfterShotDialog, ScreenshotEditor
from .widgets import bring_to_front

if TYPE_CHECKING:  # pragma: no cover
    from .app import App

LOGGER = logging.getLogger("bookscreenshot.screenshots")

HIDE_SETTLE_MS = 450  # the main window needs a moment to disappear
SHORT_SETTLE_MS = 80
WINDOW_RAISE_MS = 300  # after a window is brought to the front
Status = Callable[[str, "Path | None"], None]


class ScreenshotController:
    def __init__(self, app: App):
        self.app = app
        self.busy = False
        self.read_text = False  # OCR each saved screenshot
        self.read_options: dict = {"formats": ("md",), "visual_order": False, "keep": False}
        self.last_path: Path | None = None
        self.last_ok = False  # did the last save or copy work?
        self.listeners: list[Status] = []
        self._restore = True
        self._was_visible = True
        self._frozen: Image.Image | None = None
        self._frozen_origin = (0, 0)

    # -- settings (stored with the other preferences) ---------------------------------------

    @property
    def prefs(self):
        return self.app.prefs

    def folder(self) -> Path:
        return output.resolve_folder(self.prefs.get("shot_folder", ""))

    def fmt(self) -> str:
        return output.normalize_format(str(self.prefs.get("shot_format", "PNG")))

    def quality(self) -> int:
        try:
            return min(100, max(1, int(self.prefs.get("shot_quality", 95))))
        except (TypeError, ValueError):
            return 95

    def hide_app(self) -> bool:
        return bool(self.prefs.get("shot_hide_app", True))

    def delay(self) -> int:
        try:
            return min(60, max(1, int(self.prefs.get("shot_delay", 3))))
        except (TypeError, ValueError):
            return 3

    def monitor_index(self) -> int:
        try:
            return max(0, int(self.prefs.get("shot_monitor", 0)))
        except (TypeError, ValueError):
            return 0

    def bring_back(self) -> bool:
        """Show this window again once a screenshot has been taken."""
        return bool(self.prefs.get("shot_bring_back", True))

    def after_choice(self, mode: Mode) -> After:
        return after_for(mode, self.prefs.get("shot_after"))

    def last_region(self) -> screens.Rect | None:
        saved = self.prefs.get("shot_last_region")
        try:
            left, top, right, bottom = (int(v) for v in saved)
        except (TypeError, ValueError):
            return None
        return (left, top, right, bottom) if right > left and bottom > top else None

    # -- status ------------------------------------------------------------------------------

    def notify(self, text: str, path: Path | None = None) -> None:
        if path is not None:
            self.last_path = path
        for listener in list(self.listeners):
            try:
                listener(text, path)
            except Exception:
                LOGGER.exception("Screenshot status listener failed")

    # -- taking ------------------------------------------------------------------------------

    def take(self, mode: Mode, restore: bool = True) -> None:
        """Start a screenshot. `restore` is True only for a click on a screenshot button: for
        shortcuts and the tray menu the window is never brought back."""
        if self.busy or self.app.job is not None:
            return
        if mode in WINDOW_MODES and not windows.is_supported():
            self.notify(tr("Capturing a window works on Windows only."))
            return
        if mode is Mode.LAST and self.last_region() is None:
            self.notify(tr("Take a region screenshot first, then it can be repeated."))
            return
        self.busy = True
        self._restore = restore
        root = self.app.root
        # choosing a window: this one stays where it is, so that it can be chosen too
        hide = self.hide_app() and mode not in WINDOW_MODES
        self._was_visible = root.state() in ("normal", "zoomed")
        if hide and self._was_visible:
            Dropdown.close_all()  # an open list would stay on the screen by itself
            self.app.hide_window()
        delay = HIDE_SETTLE_MS if hide and self._was_visible else SHORT_SETTLE_MS
        root.after(delay, lambda: self._run(mode))

    def _run(self, mode: Mode) -> None:
        try:
            monitors = screens.list_monitors()
            bounds = screens.virtual_bounds(monitors)
            if mode is Mode.FULL:
                monitor = monitors[min(self.monitor_index(), len(monitors) - 1)]
                self._deliver(screens.grab(monitor.bbox), mode)
            elif mode is Mode.ALL:
                self._deliver(screens.grab(bounds), mode)
            elif mode is Mode.LAST:
                rect = screens.clip_rect(self.last_region() or (0, 0, 0, 0), bounds)
                if rect is None:
                    self._fail(tr("The saved region is no longer on any screen."))
                    return
                self._deliver(screens.grab(rect), mode)
            elif mode is Mode.DELAYED:
                monitor = monitors[min(self.monitor_index(), len(monitors) - 1)]
                self._countdown(
                    self.delay(), lambda: self._deliver(screens.grab(monitor.bbox), mode)
                )
            elif mode is Mode.REGION:
                self._frozen, self._frozen_origin = screens.grab(bounds), (bounds[0], bounds[1])
                Dropdown.close_all()  # after the picture was taken, so it may show in it
                RegionPicker(self.app, self._frozen, self._frozen_origin, self._region_chosen)
            else:  # WINDOW, CONTENT
                self._frozen, self._frozen_origin = screens.grab(bounds), (bounds[0], bounds[1])
                found = windows.list_windows()
                if not found:
                    self._fail(tr("No windows were found to choose from."))
                    return
                self._pending_mode = mode
                Dropdown.close_all()
                WindowPicker(
                    self.app, self._frozen, self._frozen_origin, found, mode is Mode.CONTENT,
                    self._window_chosen,
                )  # fmt: skip
        except Exception as exc:
            LOGGER.exception("Screenshot failed")
            self._fail(tr('The screenshot could not be taken ({exc}).', exc=exc))

    def _region_chosen(self, rect: screens.Rect | None) -> None:
        if rect is None or self._frozen is None:
            self._finish_without_picture(tr("Screenshot canceled."))
            return
        ox, oy = self._frozen_origin
        crop = (rect[0] - ox, rect[1] - oy, rect[2] - ox, rect[3] - oy)
        self.prefs.set("shot_last_region", list(rect))
        frozen, self._frozen = self._frozen, None
        if self.after_choice(Mode.REGION) is After.EDIT:
            self._bring_window_back()
            # the editor gets the whole screen with the chosen area marked, so the area can
            # still be moved, made bigger or smaller before anything else is done
            marked = (float(crop[0]), float(crop[1]), float(crop[2]), float(crop[3]))
            self.open_editor(
                frozen, on_closed=self._done, initial_crop=marked, region_origin=(ox, oy)
            )
        else:
            self._deliver(frozen.crop(crop), Mode.REGION)

    def _window_chosen(self, window: windows.WindowInfo | None) -> None:
        mode = self._pending_mode
        self._frozen = None
        if window is None:
            self._finish_without_picture(tr("Screenshot canceled."))
            return
        windows.bring_to_front(window.hwnd)

        def grab_it() -> None:
            try:
                bounds = screens.virtual_bounds(screens.list_monitors())
                wanted = window.client if mode is Mode.CONTENT else window.frame
                rect = screens.clip_rect(wanted, bounds)
                if rect is None:
                    self._fail(tr("That window is not on any screen."))
                    return
                self._deliver(screens.grab(rect), mode)
            except Exception as exc:
                LOGGER.exception("Window screenshot failed")
                self._fail(tr('The screenshot could not be taken ({exc}).', exc=exc))

        self.app.root.after(WINDOW_RAISE_MS, grab_it)

    def _countdown(self, seconds: int, then: Callable[[], None]) -> None:
        """A small "3… 2… 1…" window, gone again before the picture is taken."""
        app, s = self.app, self.app.scale
        window = tk.Toplevel(app.root)
        window.overrideredirect(True)
        try:
            window.attributes("-topmost", True)
        except tk.TclError:
            pass
        label = UiLabel(
            window, font=app.fonts.heading, padx=int(18 * s), pady=int(10 * s),
            bg="#1f1f1d", fg="white",
        )  # fmt: skip
        label.pack()
        window.update_idletasks()
        x = (window.winfo_screenwidth() - window.winfo_reqwidth()) // 2
        window.geometry(f"+{x}+{int(24 * s)}")

        def tick(left: int) -> None:
            if left <= 0:
                window.destroy()
                app.root.after(250, then)
                return
            label.configure(text=tr('Screenshot in {left}…', left=left))
            app.root.after(1000, lambda: tick(left - 1))

        tick(seconds)

    # -- what happens next ---------------------------------------------------------------------

    def _bring_window_back(self) -> None:
        """If asked, the window comes back (from the taskbar or the tray) as soon as the picture
        is taken; any window opened for it afterward appears on top. Only after a button click."""
        if self._restore and self.bring_back():
            try:
                self.app.tray_service.restore()
            except tk.TclError:
                pass

    def _deliver(self, image: Image.Image, mode: Mode) -> None:
        Dropdown.close_all()
        self._bring_window_back()
        action = self.after_choice(mode)
        if action is After.SAVE:
            self.save(image)
            self._done()
        elif action is After.COPY:
            self.copy(image)
            self._done()
        elif action is After.ASK:
            AfterShotDialog(self.app, image, self, self._done)
        else:
            self.open_editor(image, on_closed=self._done)

    def open_editor(
        self, image: Image.Image, on_closed: Callable[[], None] | None = None,
        initial_crop: tuple[float, float, float, float] | None = None,
        region_origin: tuple[int, int] | None = None,
    ) -> None:  # fmt: skip
        ScreenshotEditor(
            self.app, image, self, on_closed or (lambda: None), initial_crop, region_origin
        )

    def remember_region(self, rect: tuple[int, int, int, int]) -> None:
        """"Repeat last region" takes this area of the screen next time."""
        self.prefs.set("shot_last_region", [int(v) for v in rect])

    def _room_for(self, image: Image.Image, folder: Path, parent: tk.Misc | None) -> bool:
        """True if the drive has room for the picture, or the person says to go on anyway."""
        size = sizing.page_bytes(self.fmt(), self.quality(), image.width * image.height)
        problems = sizing.check_single(size, folder)
        return not problems or space_prompt.ask_and_wait(self.app, problems, "screenshot", parent)

    def save(self, image: Image.Image, parent: tk.Misc | None = None) -> str:
        self.last_ok = False
        if not self._room_for(image, self.folder(), parent):
            message = tr("Not saved: not enough free space.")
            self.notify(message)
            return message
        try:
            path = output.save_image(image, self.folder(), self.fmt(), self.quality())
        except OSError as exc:
            message = tr('Could not save the screenshot ({exc}).', exc=exc.strerror or exc)
            self.notify(message)
            return message
        message = tr('Saved {name}', name=path.name)
        self.last_ok = True
        self.notify(message, path)
        self._read(path)
        return message

    def save_as(self, image: Image.Image, parent: tk.Misc) -> str | None:
        self.last_ok = False
        folder = self.folder()
        chosen = filedialog.asksaveasfilename(
            parent=parent.winfo_toplevel(), title=tr("Save the screenshot as"),
            initialdir=str(folder) if folder.exists() else None,
            initialfile=output.timestamp_stem(),
            defaultextension=output.extension_for(self.fmt()),
            filetypes=[
                (tr("PNG picture"), "*.png"), (tr("JPEG picture"), "*.jpg *.jpeg"),
                (tr("WebP picture"), "*.webp"),
            ],
        )  # fmt: skip
        if not chosen:
            return None
        path = Path(chosen)
        if not self._room_for(image, path.parent, parent):
            message = tr("Not saved: not enough free space.")
            self.notify(message)
            return message
        try:
            fmt = output.format_from_path(path, self.fmt())
            output.write_image(image, path, fmt, self.quality())
        except OSError as exc:
            message = tr('Could not save the screenshot ({exc}).', exc=exc.strerror or exc)
            self.notify(message)
            return message
        message = tr('Saved {name}', name=path.name)
        self.last_ok = True
        self.notify(message, path)
        self._read(path)
        return message

    def _read(self, path: Path) -> None:
        if self.read_text:
            self.app.root.after(400, lambda: read_screenshot(self.app, path))

    def copy(self, image: Image.Image) -> str:
        self.last_ok = False
        try:
            clipboard.copy_image(image)
        except clipboard.ClipboardError as exc:
            message = str(exc)
        else:
            message = tr("Copied to the clipboard")
            self.last_ok = True
        self.notify(message)
        return message

    # -- finishing ---------------------------------------------------------------------------

    def _fail(self, message: str) -> None:
        self.notify(message)
        self._done(show=True)  # with no picture, the reason has to be seen

    def _finish_without_picture(self, message: str) -> None:
        self.notify(message)
        self._done(show=True)

    def _done(self, show: bool | None = None) -> None:
        self.busy = False
        self._frozen = None
        if show is None:
            show = self.bring_back()
        if self._restore and self._was_visible and show:
            try:
                bring_to_front(self.app.root)
            except tk.TclError:
                pass
