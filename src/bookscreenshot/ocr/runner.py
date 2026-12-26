"""Runs the OCR worker in its own process and follows its progress."""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from ..downloads import Progress
from ..i18n import tr
from .module import OcrModule

LOGGER = logging.getLogger("bookscreenshot.ocr")


@dataclass
class OcrResult:
    ok: bool
    message: str
    files: list[str] = field(default_factory=list)
    canceled: bool = False


def _failure(error: object) -> OcrResult:
    return OcrResult(False, tr("The text could not be read: {error}", error=error))


def worker_environment() -> dict[str, str]:
    """The worker's environment: from source it must find this package."""
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    if not getattr(sys, "frozen", False):
        package_root = str(Path(__file__).resolve().parents[2])
        env["PYTHONPATH"] = package_root + os.pathsep + env.get("PYTHONPATH", "")
    return env


def _process_flags() -> dict:
    if sys.platform != "win32":
        return {}
    # no console window, and below normal priority so the computer stays usable
    return {"creationflags": 0x08000000 | 0x00004000}


def _read_new_lines(path: Path, offset: int) -> tuple[list[dict], int]:
    events: list[dict] = []
    try:
        with open(path, "rb") as handle:
            handle.seek(offset)
            data = handle.read()
    except OSError:
        return events, offset
    end = data.rfind(b"\n")
    if end < 0:
        return events, offset
    for line in data[: end + 1].splitlines():
        try:
            events.append(json.loads(line.decode("utf-8")))
        except ValueError:
            continue
    return events, offset + end + 1


def _remaining(done: int, total: int, seconds: float) -> str:
    if done < 3 or total <= done:
        return ""
    left = int(seconds / done * (total - done))
    minutes, secs = divmod(left, 60)
    return " " + tr("About {time} left.", time=f"{minutes}:{secs:02d}")


class PdfThumbnails:
    """A PDF's pages as a list of small pictures, each screenful made when it is asked for."""

    def __init__(self, module: OcrModule, pdf: Path, pages: int):
        self.module, self.pdf, self.pages = module, pdf, pages
        self.folder = tempfile.TemporaryDirectory(prefix="bookscreenshot-thumbs-")

    def __len__(self) -> int:
        return self.pages

    def __getitem__(self, wanted: slice) -> list[str]:
        numbers = range(*wanted.indices(self.pages))
        out = Path(self.folder.name)
        paths = [out / f"{index + 1}.png" for index in numbers]
        if not all(path.is_file() for path in paths):
            command = self.module.worker_command() + [
                "--site", str(self.module.site),
                "--thumbnails", f"{numbers.start}:{len(numbers)}", str(self.pdf), str(out),
            ]  # fmt: skip
            try:
                subprocess.run(command, capture_output=True, timeout=120,
                               env=worker_environment(), **_process_flags())  # fmt: skip
            except (OSError, subprocess.TimeoutExpired):
                LOGGER.exception("Could not make page pictures of %s", self.pdf)
        return [str(path) for path in paths]


def run_ocr(
    module: OcrModule,
    source: Path,
    out: Path,
    *,
    title: str,
    pages: str = "",
    formats: tuple[str, ...] = ("epub",),
    picture_pages: str = "1",
    visual_order: bool = False,
    keep: bool = False,
    progress: Progress = lambda _message, _fraction: None,
    cancel: threading.Event | None = None,
    popen: Callable[..., subprocess.Popen] = subprocess.Popen,
) -> OcrResult:
    """Read the text of `source` (a folder of pictures or a PDF) into the new folder `out`."""
    cancel = cancel or threading.Event()
    work = Path(tempfile.mkdtemp(prefix="bookscreenshot-ocr-"))
    progress_file = work / "progress.jsonl"
    log_file = work / "worker.log"
    command = module.worker_command() + [
        "--site", str(module.site), "--models", str(module.models),
        "--progress", str(progress_file), "--title", title,
    ]  # fmt: skip
    font = module.font_path()
    if font:
        command += ["--font", str(font)]
    if pages:
        command += ["--pages", pages]
    command += ["--formats", ",".join(formats), "--picture-pages", picture_pages]
    command += ["--visual-order"] if visual_order else []
    command += ["--keep"] if keep else []
    command += [str(source), str(out)]
    result: OcrResult | None = None
    process = None
    try:
        with open(log_file, "wb") as log:
            process = popen(
                command, stdout=log, stderr=log, env=worker_environment(), **_process_flags()
            )  # fmt: skip
            offset, seen_done, files = 0, None, []
            while True:
                finished = process.poll() is not None
                events, offset = _read_new_lines(progress_file, offset)
                for event in events:
                    kind = event.get("event")
                    if kind == "stage":
                        progress(tr(str(event["message"])), event.get("fraction"))
                    elif kind == "page":
                        done, total = int(event["done"]), int(event["total"])
                        progress(
                            tr("Reading page {done} of {total}…", done=done, total=total)
                            + _remaining(done, total, float(event.get("seconds") or 0)),
                            event.get("fraction"),
                        )  # fmt: skip
                    elif kind == "done":
                        seen_done, files = event, list(event.get("files", []))
                    elif kind == "error":
                        message = str(event.get("message")).removeprefix("ValueError: ")
                        result = _failure(tr(message))
                        LOGGER.error("OCR worker failed: %s", event.get("detail"))
                if cancel.is_set() and not finished:
                    process.terminate()
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill()
                    result = OcrResult(False, tr("Canceled."), canceled=True)
                    break
                if finished:
                    break
                time.sleep(0.2)
        if result is None:
            if seen_done is not None and process.returncode == 0:
                result = OcrResult(True, tr("Done."), files)
            else:
                tail = ""
                try:
                    lines = log_file.read_text("utf-8", "replace").strip().splitlines()
                    tail = " ".join(lines[-3:])
                except OSError:
                    pass
                result = _failure(tail or process.returncode)
    except OSError as exc:
        result = _failure(exc)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    if not result.ok:
        shutil.rmtree(out, ignore_errors=True)  # no half-finished folder is left behind
    return result
