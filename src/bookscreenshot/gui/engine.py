"""Background capture job used by the graphical interface.

Takes the pages (crop check, page-turn delay, pauses, ESC / corner fail-safe
cancellation, PDF creation and keep-or-delete rules) and reports progress through a queue.

``legacy_capture`` must be imported before Tk is created: importing it enables
Windows DPI awareness, which keeps screen coordinates in physical pixels.
"""

from __future__ import annotations

import logging
import os
import queue
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from .. import legacy_capture as legacy
from .. import sessions as sess
from .. import watermark as wm
from ..i18n import tr
from ..keepawake import KeepAwake
from .inputs import in_corner, moving_turn_x

LOGGER = logging.getLogger("bookscreenshot.gui")

pyautogui = legacy.pyautogui
keyboard = legacy.keyboard

RESUME_SETTLE_SECONDS = 0.9
CORNER_HOLD_SECONDS = 0.25  # the pointer must rest in a corner this long (not just pass by)


TURN_KEYS = ("left", "right", "up", "down")  # arrow keys that can turn the page


@dataclass
class CaptureRequest:
    profile: dict[str, Any]
    total_pages: int
    pause_pages: tuple[int, ...]
    delay_ms: int
    image_format: str  # "PNG", "JPEG" or "WEBP"
    jpeg_quality: int  # the quality of JPEG and WebP pictures
    session_name: str
    make_pdf: bool
    pdf_name: str
    keep_images: bool
    watermark_rules: tuple[wm.WatermarkRule, ...] = ()
    resume: sess.SessionRecord | None = None  # set when continuing an earlier session
    start_page: int = 0  # resume: first page to (re)capture; 0 = right after the last one
    captures_dir: str = ""  # where screenshots go ("" = the default Captures folder)
    pdf_dir: str = ""  # where the PDF goes ("" = next to the screenshots)
    corner_stop: bool = True  # stop when the mouse rests in a screen corner
    book_total_pages: int = 0  # for profiles whose next-page button moves with the page numbers
    book_start_page: int = 1  # the reader's page number when the capture starts
    keep_awake: bool = True  # stop Windows sleeping or dimming the screen during the capture
    turn_key: str = ""  # "left", "right", "up" or "down": turn pages with this key; "" = click


@dataclass
class CaptureResult:
    session_dir: str = ""
    captured: int = 0
    total: int = 0
    cancelled: bool = False
    error: str | None = None
    pdf_path: str | None = None
    pdf_failed: bool = False
    images_deleted: bool = False
    delete_failed: bool = False
    watermarked_pages: list[int] = field(default_factory=list)
    resumable: bool = False  # stopped early: can be continued from Sessions
    session_id: str = ""
    stop_reason: str = ""  # "user", "esc" or "corner" (empty when it ran to the end)
    output_folder: str = ""  # where the finished files are (PDF folder, else the capture folder)
    notes: list[str] = field(default_factory=list)


class CaptureJob(threading.Thread):
    """Runs one capture session. Events are put on ``self.events``:

    ("started",) · ("progress", captured, total) · ("paused", captured) ·
    ("capture_complete",) · ("pdf_generated", path) · ("failed", message) ·
    ("done", CaptureResult)

    A capture the user stops is neither "complete" nor "failed".
    """

    def __init__(self, request: CaptureRequest, store: sess.SessionStore | None = None):
        super().__init__(name="BookScreenshotCapture", daemon=True)
        self.request = request
        self.store = store
        self.record: sess.SessionRecord | None = request.resume
        self._corner_enabled = False
        self._corner_since: float | None = None
        self.events: queue.Queue[tuple[Any, ...]] = queue.Queue()
        self.cancel_event = threading.Event()
        self.resume_event = threading.Event()
        self.result = CaptureResult(total=request.total_pages)

    # -- control (called from the UI thread) ---------------------------------

    def cancel(self) -> None:
        if not self.cancel_event.is_set():
            self.result.stop_reason = self.result.stop_reason or "user"
        self.cancel_event.set()

    def resume(self) -> None:
        self.resume_event.set()

    # -- worker ---------------------------------------------------------------

    def run(self) -> None:
        try:
            with KeepAwake(self.request.keep_awake):
                self._run()
        except Exception as exc:  # pragma: no cover - defensive
            LOGGER.exception("Unexpected capture error: %s", exc)
            self.result.error = str(exc)
        finally:
            self.events.put(("done", self.result))

    def _sleep(self, seconds: float) -> None:
        remaining = seconds
        while remaining > 0 and not self.cancel_event.is_set():
            step = min(0.05, remaining)
            time.sleep(step)
            remaining -= step
            self._check_corner()

    def _turn_page(self, page_number: int) -> None:
        """Go to the next page: press the chosen arrow key, or click the next-page button."""
        if self.request.turn_key in TURN_KEYS:
            pyautogui.press(self.request.turn_key)
        else:
            legacy.safe_click(*self._turn_point(page_number))

    def _turn_point(self, page_number: int) -> tuple[int, int]:
        """Where to click for "next page" after capturing screenshot number `page_number`."""
        req = self.request
        turn = self.request.profile["turn"]
        moving = req.profile.get("turn_dynamic")
        if not moving:
            return int(turn[0]), int(turn[1])
        reader_page = max(1, req.book_start_page) + page_number - 1
        total = req.book_total_pages or req.total_pages
        x = moving_turn_x(moving, total, reader_page)
        return x, int(turn[1])

    def _crop_for(self, page_number: int) -> tuple[int, int, int, int]:
        """Crop for screenshot number `page_number`; some readers move the page on the last page."""
        req = self.request
        profile = req.profile
        last_crop = profile.get("last_page_crop")
        if last_crop:
            reader_page = max(1, req.book_start_page) + page_number - 1
            total = req.book_total_pages or req.total_pages
            if reader_page >= total:
                left, top, right, bottom = (int(value) for value in last_crop)
                return left, top, right, bottom
        left, top, right, bottom = (int(value) for value in profile["crop"])
        return left, top, right, bottom

    def _check_corner(self) -> None:
        """Stop when the mouse rests in any screen corner (for people without a keyboard)."""
        if not self._corner_enabled or self.cancel_event.is_set():
            return
        try:
            position = pyautogui.position()
            width, height = pyautogui.size()
        except Exception:
            self._corner_since = None
            return
        if in_corner(position[0], position[1], width, height):
            now = time.monotonic()
            if self._corner_since is None:
                self._corner_since = now
            elif now - self._corner_since >= CORNER_HOLD_SECONDS:
                self.result.stop_reason = self.result.stop_reason or "corner"
                self.cancel_event.set()
        else:
            self._corner_since = None

    def _run(self) -> None:
        req = self.request
        result = self.result
        profile = req.profile
        pause_at = {page for page in req.pause_pages if 0 < page < req.total_pages}

        extension = {"PNG": ".png", "WEBP": ".webp"}.get(req.image_format, ".jpg")
        start_page = 1
        if req.resume is not None:  # continue an earlier session in its own folder
            session_dir = req.resume.session_dir
            image_paths = sess.scan_session_images(session_dir, extension)
            start_page = sess.next_page_number(image_paths)
            if req.start_page > 0:  # restart from an earlier page: later screenshots are replaced
                kept = [p for p in image_paths if (sess.page_number(p) or 0) < req.start_page]
                for path in image_paths:
                    if path not in kept:
                        try:
                            os.remove(path)
                        except OSError:
                            LOGGER.warning("Could not remove %s", path, exc_info=True)
                image_paths, start_page = kept, req.start_page
            if req.total_pages != req.resume.total_pages:
                req.resume.total_pages = req.total_pages
            result.captured = len(image_paths)
        else:
            captures_root = req.captures_dir or legacy.CAPTURES_DIR
            os.makedirs(captures_root, exist_ok=True)
            session_dir = legacy.unique_directory(captures_root, req.session_name)
            image_paths = []
        result.session_dir = session_dir
        self._create_record(session_dir)
        if self.record is not None:
            result.session_id = self.record.id
            if req.resume is not None:
                self._save_progress(len(image_paths))
        screen_w, screen_h = pyautogui.size()
        self._corner_enabled = req.corner_stop and not any(
            in_corner(point[0], point[1], screen_w, screen_h)
            for point in (profile["turn"], profile["activate"])
        )  # a profile that clicks inside a corner would stop itself

        LOGGER.info(
            "GUI capture initialized: profile=%s pages=%d delay_ms=%d format=%s output=%s",
            profile.get("name"), req.total_pages, req.delay_ms, req.image_format, session_dir,
        )  # fmt: skip

        def on_key_press(key: Any) -> bool | None:
            if key == keyboard.Key.esc:
                self.result.stop_reason = self.result.stop_reason or "esc"
                self.cancel_event.set()
                return False
            return None

        escape_listener = keyboard.Listener(on_press=on_key_press)
        escape_listener.start()
        self.events.put(("started",))

        try:
            legacy.bring_reader_to_front(tuple(profile["activate"]))
            self._sleep(legacy.INITIAL_DELAY_SECONDS)

            for page_number in range(start_page, req.total_pages + 1):
                if self.cancel_event.is_set():
                    break

                screenshot = None
                cropped = None
                try:
                    screenshot = pyautogui.screenshot()
                    left, top, right, bottom = self._crop_for(page_number)
                    if right > screenshot.width or bottom > screenshot.height:
                        raise ValueError(
                            tr(
                                'The crop area {area} is larger than the screen {screen}.'
                            , area=(left, top, right, bottom), screen=screenshot.size)
                        )
                    cropped = screenshot.crop((left, top, right, bottom))
                    filename = os.path.join(session_dir, f"page_{page_number:04d}{extension}")
                    if req.image_format == "PNG":
                        cropped.save(filename, "PNG", optimize=True)
                    elif req.image_format == "WEBP":
                        cropped.convert("RGB").save(
                            filename, "WEBP", quality=req.jpeg_quality, method=4
                        )
                    else:
                        cropped.convert("RGB").save(
                            filename, "JPEG", quality=req.jpeg_quality, optimize=True
                        )
                    image_paths.append(filename)
                    result.captured = len(image_paths)
                    self._save_progress(len(image_paths))
                    LOGGER.info("Captured page %d/%d: %s", page_number, req.total_pages, filename)
                    self.events.put(("progress", page_number, req.total_pages))
                except Exception as exc:
                    if isinstance(exc, pyautogui.FailSafeException):
                        raise
                    LOGGER.exception("Capture failed on page %d: %s", page_number, exc)
                    result.error = tr('Page {page_number}: {exc}', page_number=page_number, exc=exc)
                    break
                finally:
                    if cropped is not None:
                        cropped.close()
                    if screenshot is not None:
                        screenshot.close()

                if page_number < req.total_pages:
                    self._turn_page(page_number)
                    self._sleep(req.delay_ms / 1000.0)
                    if self.cancel_event.is_set():
                        break

                if page_number in pause_at and not self.cancel_event.is_set():
                    self.resume_event.clear()
                    self.events.put(("paused", page_number))
                    while not self.cancel_event.is_set() and not self.resume_event.is_set():
                        time.sleep(0.05)
                        self._check_corner()
                    if not self.cancel_event.is_set():
                        self.resume_event.clear()
                        legacy.bring_reader_to_front(tuple(profile["activate"]))
                        self._sleep(RESUME_SETTLE_SECONDS)

        except pyautogui.FailSafeException:
            self.result.stop_reason = self.result.stop_reason or "corner"
            self.cancel_event.set()
            LOGGER.warning("PyAutoGUI corner fail-safe triggered; capture canceled by user")
        finally:
            escape_listener.stop()
            escape_listener.join(timeout=1)

        result.cancelled = self.cancel_event.is_set()
        if result.error:
            self.events.put(("failed", result.error))
        elif not result.cancelled and image_paths:
            self.events.put(("capture_complete",))
        LOGGER.info(
            "GUI capture finished: %d/%d screenshots in %s",
            len(image_paths), req.total_pages, session_dir,
        )  # fmt: skip

        if not image_paths:
            # Nothing was kept, so there is nothing to put in a PDF or to resume.
            self._discard_record()
            try:
                os.rmdir(session_dir)
                result.session_dir = ""
            except OSError:
                pass
            return

        if result.error:
            status = sess.FAILED
        elif result.cancelled or len(image_paths) < req.total_pages:
            status = sess.CANCELLED
        else:
            status = sess.COMPLETED
        result.resumable = status != sess.COMPLETED
        self._finish_files(image_paths, session_dir, keep_for_resume=result.resumable)
        if result.resumable and result.pdf_path and self.record is not None:
            self.record.settings["partial_pdf"] = result.pdf_path  # replaced by the final PDF
        self._save_final(status, result.error or "")
        if result.pdf_path:
            result.output_folder = os.path.dirname(result.pdf_path)
        elif os.path.isdir(session_dir):
            result.output_folder = session_dir

    def _remove_partial_pdf(self) -> None:
        """A PDF made from an earlier, unfinished run is replaced by the new one."""
        if self.record is None:
            return
        old = self.record.settings.pop("partial_pdf", None)
        if old and os.path.isfile(old):
            try:
                os.remove(old)
            except OSError:
                LOGGER.warning("Could not remove the earlier partial PDF %s", old, exc_info=True)

    # -- session bookkeeping: must never interrupt a capture ------------------------

    def _create_record(self, session_dir: str) -> None:
        if self.store is None or self.record is not None:
            return
        req = self.request
        try:
            self.record = self.store.create(
                req.session_name, session_dir, req.total_pages, req.image_format, req.profile,
                request_settings(req),
            )  # fmt: skip
        except Exception:
            LOGGER.warning("Could not create the session file", exc_info=True)

    def _save_progress(self, captured: int) -> None:
        if self.store is None or self.record is None:
            return
        try:
            self.store.update_progress(self.record, captured)
        except Exception:
            LOGGER.warning("Could not update the session file", exc_info=True)

    def _save_final(self, status: str, error: str) -> None:
        if self.store is None or self.record is None:
            return
        try:
            self.store.finish(self.record, status, error)
        except Exception:
            LOGGER.warning("Could not finish the session file", exc_info=True)

    def _discard_record(self) -> None:
        if self.store is None or self.record is None or self.request.resume is not None:
            return
        try:
            self.store.delete(self.record.id)
        except Exception:
            LOGGER.warning("Could not remove the empty session file", exc_info=True)

    def _finish_files(
        self, image_paths: list[str], session_dir: str, keep_for_resume: bool = False
    ) -> None:
        req = self.request
        result = self.result
        # Screenshots are the only way to continue an unfinished session, so keep them.
        delete_images = not req.keep_images and not keep_for_resume
        self._remove_partial_pdf()

        if req.make_pdf:
            requested = req.pdf_name.strip() or req.session_name
            if requested.lower().endswith(".pdf"):
                requested = requested[:-4]
            pdf_folder = req.pdf_dir or session_dir
            try:
                os.makedirs(pdf_folder, exist_ok=True)
            except OSError:
                LOGGER.warning("Could not create %s; using the capture folder", pdf_folder)
                pdf_folder = session_dir
            pdf_path = legacy.unique_file_path(pdf_folder, legacy.clean_name(requested) + ".pdf")
            if self._create_pdf(image_paths, pdf_path):
                result.pdf_path = pdf_path
                self.events.put(("pdf_generated", pdf_path))
                if delete_images:
                    if legacy.delete_screenshots(image_paths, session_dir):
                        result.images_deleted = True
                    else:
                        result.delete_failed = True
            else:
                result.pdf_failed = True  # screenshots are retained
                self.events.put(("failed", tr("The PDF could not be created.")))
        elif delete_images:
            if legacy.delete_screenshots(image_paths, session_dir):
                result.images_deleted = True
            else:
                result.delete_failed = True

    def _create_pdf(self, image_paths: list[str], pdf_path: str) -> bool:
        rules = list(self.request.watermark_rules)
        if not rules:
            return bool(legacy.create_pdf(image_paths, pdf_path))
        try:
            outcome = wm.build_pdf(image_paths, pdf_path, rules)
        except Exception:
            LOGGER.exception("PDF generation with watermarks failed")
            return False
        self.result.watermarked_pages = outcome.applied_pages
        self.result.notes.extend(outcome.warnings)
        LOGGER.info("PDF created with watermarks on pages %s: %s", outcome.applied_pages, pdf_path)
        return outcome.ok


def request_settings(req: CaptureRequest) -> dict[str, Any]:
    """The part of a request a session stores so the job can be repeated or resumed."""
    return {
        "delay_ms": req.delay_ms,
        "pause_pages": list(req.pause_pages),
        "jpeg_quality": req.jpeg_quality,
        "session_name": req.session_name,
        "make_pdf": req.make_pdf,
        "pdf_name": req.pdf_name,
        "keep_images": req.keep_images,
        "pdf_dir": req.pdf_dir,
        "corner_stop": req.corner_stop,
        "keep_awake": req.keep_awake,
        "turn_key": req.turn_key,
        "book_total_pages": req.book_total_pages,
        "book_start_page": req.book_start_page,
        "watermark_rules": [wm.rule_to_dict(rule) for rule in req.watermark_rules],
    }


def request_from_session(
    record: sess.SessionRecord, start_page: int = 0, total_pages: int | None = None
) -> CaptureRequest:
    """Rebuild the request of an unfinished session (tolerates missing settings).

    `start_page` resumes from a chosen page; `total_pages` changes how many pages the book has.
    """
    data = record.settings
    return CaptureRequest(
        profile=dict(record.profile),
        total_pages=total_pages or record.total_pages,
        start_page=start_page,
        pdf_dir=str(data.get("pdf_dir", "")),
        corner_stop=bool(data.get("corner_stop", True)),
        keep_awake=bool(data.get("keep_awake", True)),
        turn_key=str(data.get("turn_key", "")) if data.get("turn_key") in TURN_KEYS else "",
        book_total_pages=int(data.get("book_total_pages", 0) or 0),
        book_start_page=int(data.get("book_start_page", 1) or 1),
        pause_pages=tuple(int(p) for p in data.get("pause_pages", []) if str(p).isdigit()),
        delay_ms=int(data.get("delay_ms", legacy.DEFAULT_DELAY_MS)),
        image_format=record.image_format,
        jpeg_quality=int(data.get("jpeg_quality", legacy.JPEG_QUALITY_DEFAULT)),
        session_name=str(data.get("session_name") or record.name),
        make_pdf=bool(data.get("make_pdf", True)),
        pdf_name=str(data.get("pdf_name", "")),
        keep_images=bool(data.get("keep_images", True)),
        watermark_rules=tuple(wm.rules_from_list(data.get("watermark_rules"))),
        resume=record,
    )
