"""Non-blocking audio manager: one worker thread, one sequence at a time."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable

from .backend import PlaybackBackend
from .events import SoundEvent
from .library import SoundLibrary

LOGGER = logging.getLogger("bookscreenshot.audio")

TAIL_SECONDS = 0.05  # small gap so a file is not cut at its very end


class AudioManager:
    """`notify()` returns immediately; a worker thread plays the event's files in order.

    A new `notify()` stops the current audio at once and discards what is left of the
    previous sequence. Nothing here can raise into the caller.
    """

    def __init__(
        self,
        library: SoundLibrary,
        backend: PlaybackBackend,
        enabled: Callable[[], bool] = lambda: False,
        event_enabled: Callable[[SoundEvent], bool] = lambda _event: True,
        volume: Callable[[SoundEvent], float] = lambda _event: 1.0,
        use_custom: Callable[[SoundEvent], bool] = lambda _event: True,
        on_needs_support: Callable[[list], None] | None = None,
    ):
        self._library = library
        self._backend = backend
        self._enabled = enabled
        self._event_enabled = event_enabled
        self._volume = volume
        self._use_custom = use_custom
        self._on_needs_support = on_needs_support
        self._cond = threading.Condition()
        self._token = threading.Event()
        self._pending: tuple[threading.Event, SoundEvent] | None = None
        self._thread: threading.Thread | None = None
        self._closed = False

    # -- public API -------------------------------------------------------------

    def notify(self, event: SoundEvent) -> None:
        try:
            if not self._enabled() or not self._event_enabled(event):
                return
            with self._cond:
                if self._closed:
                    return
                self._ensure_thread()
                self._token.set()  # cancels the sequence that is playing, if any
                self._token = threading.Event()
                self._pending = (self._token, event)
                self._safe_stop()
                self._cond.notify_all()
        except Exception:
            LOGGER.exception("Audio notification failed for %s", event)

    def stop(self) -> None:
        """Stop whatever is playing (used when notifications are turned off)."""
        try:
            with self._cond:
                self._token.set()
                self._pending = None
                self._safe_stop()
        except Exception:
            LOGGER.exception("Could not stop audio")

    def shutdown(self) -> None:
        try:
            with self._cond:
                self._closed = True
                self._token.set()
                self._pending = None
                self._safe_stop()
                self._cond.notify_all()
            self._backend.close()
        except Exception:
            LOGGER.exception("Audio shutdown failed")

    # -- internals ----------------------------------------------------------------

    def _ensure_thread(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(
                target=self._run, name="BookScreenshotAudio", daemon=True
            )
            self._thread.start()

    def _safe_stop(self) -> None:
        try:
            self._backend.stop()
        except Exception:
            LOGGER.warning("Audio backend could not stop playback", exc_info=True)

    def _run(self) -> None:
        while True:
            with self._cond:
                while self._pending is None and not self._closed:
                    self._cond.wait()
                if self._closed:
                    return
                assert self._pending is not None
                token, event = self._pending
                self._pending = None
            try:
                self._play_sequence(token, event)
            except Exception:
                LOGGER.exception("Audio sequence failed for %s", event)

    def _play_sequence(self, token: threading.Event, event: SoundEvent) -> None:
        if token.is_set():
            return
        resolution = self._library.resolve(event, self._use_custom(event))
        if resolution.needs_support and self._on_needs_support is not None:
            try:  # a custom file was found that this system cannot play yet
                self._on_needs_support(resolution.needs_support)
            except Exception:
                LOGGER.warning("Support notice callback failed", exc_info=True)
        volume = max(0.0, min(1.0, self._volume(event)))
        if volume <= 0.0:
            return
        for path in resolution.files:
            if token.is_set():
                return
            prepared = None
            try:
                prepared = self._backend.prepare(path, volume)  # may decode: can take a moment
                with self._cond:
                    if token.is_set():  # interrupted while preparing: never start it
                        return
                    self._backend.play(prepared)
                if prepared.is_finished is not None:  # streaming: finished when the device says so
                    while not token.wait(0.05):
                        if prepared.is_finished():
                            break
                else:
                    token.wait(prepared.duration + TAIL_SECONDS)
            except Exception as exc:
                LOGGER.warning("Could not play %s: %s", path, exc)
                continue  # a bad file must not stop the rest of the sequence
            finally:
                if prepared is not None and prepared.cleanup is not None:
                    try:
                        prepared.cleanup()
                    except Exception:
                        pass
