"""Capture sessions: progress is saved as the capture runs so an unfinished job can be
resumed later (after Stop, a crash, a power cut...). One small JSON file per session in
the application's `sessions` folder; screenshots stay where they were captured.
"""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from .i18n import tr

LOGGER = logging.getLogger("bookscreenshot.sessions")

SCHEMA_VERSION = 1
IN_PROGRESS, CANCELLED, FAILED, COMPLETED = "in_progress", "cancelled", "failed", "completed"
UNFINISHED = (IN_PROGRESS, CANCELLED, FAILED)
_PAGE_FILE = re.compile(r"^page_(\d+)\.(png|jpg)$", re.IGNORECASE)


def _now() -> str:
    return datetime.now().isoformat(timespec="microseconds")


@dataclass
class SessionRecord:
    id: str
    name: str
    status: str
    created: str
    updated: str
    session_dir: str
    total_pages: int
    captured: int
    image_format: str  # "PNG" | "JPEG" | "WEBP"
    profile: dict[str, Any]
    settings: dict[str, Any] = field(default_factory=dict)
    last_error: str = ""
    version: int = SCHEMA_VERSION

    @property
    def remaining(self) -> int:
        return max(0, self.total_pages - self.captured)

    @property
    def resumable(self) -> bool:
        return self.status in UNFINISHED and self.captured < self.total_pages

    @property
    def extension(self) -> str:
        return {"PNG": ".png", "WEBP": ".webp"}.get(self.image_format, ".jpg")

    @property
    def interrupted(self) -> bool:
        """Still marked in progress although nothing is running: the app closed or crashed."""
        return self.status == IN_PROGRESS


def record_from_dict(data: dict[str, Any]) -> SessionRecord:
    known = {name for name in SessionRecord.__dataclass_fields__}
    record = SessionRecord(**{key: value for key, value in data.items() if key in known})
    record.total_pages = int(record.total_pages)
    record.captured = int(record.captured)
    return record


def scan_session_images(session_dir: str | Path, extension: str) -> list[str]:
    """Existing page files of a session, in page order (the folder is the source of truth)."""
    folder = Path(session_dir)
    found: list[tuple[int, str]] = []
    try:
        for entry in folder.iterdir():
            match = _PAGE_FILE.match(entry.name)
            if match and entry.suffix.lower() == extension.lower() and entry.is_file():
                found.append((int(match[1]), str(entry)))
    except OSError:
        return []
    return [path for _number, path in sorted(found)]


def page_number(path: str) -> int | None:
    match = _PAGE_FILE.match(os.path.basename(path))
    return int(match[1]) if match else None


def next_page_number(images: list[str]) -> int:
    numbers = []
    for path in images:
        match = _PAGE_FILE.match(os.path.basename(path))
        if match:
            numbers.append(int(match[1]))
    return (max(numbers) + 1) if numbers else 1


class SessionStore:
    def __init__(self, directory: str | Path):
        self.directory = Path(directory)

    def _path(self, session_id: str) -> Path:
        return self.directory / f"{session_id}.json"

    def _write(self, record: SessionRecord) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(asdict(record), indent=2, ensure_ascii=False)
        handle, temp = tempfile.mkstemp(dir=self.directory, suffix=".tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                stream.write(payload)
            os.replace(temp, self._path(record.id))  # atomic: never a half-written file
        except BaseException:
            try:
                os.unlink(temp)
            except OSError:
                pass
            raise

    # -- writing ---------------------------------------------------------------

    def create(
        self, name: str, session_dir: str, total_pages: int, image_format: str,
        profile: dict[str, Any], settings: dict[str, Any],
    ) -> SessionRecord:  # fmt: skip
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        record = SessionRecord(
            id=f"{stamp}_{uuid.uuid4().hex[:6]}", name=name, status=IN_PROGRESS,
            created=_now(), updated=_now(), session_dir=str(session_dir),
            total_pages=total_pages, captured=0, image_format=image_format,
            profile=dict(profile), settings=dict(settings),
        )  # fmt: skip
        self._write(record)
        return record

    def update_progress(self, record: SessionRecord, captured: int) -> None:
        record.captured = captured
        record.status = IN_PROGRESS
        record.updated = _now()
        self._write(record)

    def finish(self, record: SessionRecord, status: str, error: str = "") -> None:
        record.status = status
        record.last_error = error
        record.updated = _now()
        self._write(record)

    def delete(self, session_id: str) -> None:
        try:
            self._path(session_id).unlink()
        except FileNotFoundError:
            pass
        except OSError:
            LOGGER.warning("Could not delete session %s", session_id, exc_info=True)

    # -- reading -----------------------------------------------------------------

    def load(self, session_id: str) -> SessionRecord | None:
        try:
            return record_from_dict(json.loads(self._path(session_id).read_text("utf-8")))
        except (OSError, ValueError, TypeError, KeyError):
            return None

    def list(self, unfinished_only: bool = True) -> list[SessionRecord]:
        records: list[SessionRecord] = []
        try:
            files = sorted(self.directory.glob("*.json"))
        except OSError:
            return []
        for file in files:
            try:
                record = record_from_dict(json.loads(file.read_text("utf-8")))
            except (OSError, ValueError, TypeError, KeyError):
                LOGGER.warning("Ignoring unreadable session file %s", file.name)
                continue
            if not unfinished_only or record.resumable:
                records.append(record)
        records.sort(key=lambda item: item.updated, reverse=True)
        return records


def check_resumable(record: SessionRecord) -> tuple[list[str], str]:
    """(existing images, problem). `problem` is empty when the session can be resumed."""
    if not os.path.isdir(record.session_dir):
        return [], tr(
            'The capture folder no longer exists:\n{session_dir}'
        , session_dir=record.session_dir)
    images = scan_session_images(record.session_dir, record.extension)
    if not images:
        return [], tr("No captured pages were found in the capture folder.")
    return images, ""
