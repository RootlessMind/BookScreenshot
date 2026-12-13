"""Notification events. The value is also the folder / file name for the event."""

from __future__ import annotations

from enum import StrEnum


class SoundEvent(StrEnum):
    CAPTURE_STARTED = "capture_started"
    CAPTURE_PAUSED = "capture_paused"
    CAPTURE_RESUMED = "capture_resumed"
    CAPTURE_COMPLETED = "capture_completed"
    CAPTURE_FAILED = "capture_failed"
    PDF_GENERATED = "pdf_generated"
