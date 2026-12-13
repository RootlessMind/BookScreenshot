"""Ties the audio pieces together for the application."""

from __future__ import annotations

import importlib
import logging
import shutil
import sys
import threading
from collections.abc import Callable
from pathlib import Path

from .backend import (
    HybridBackend,
    MiniaudioBackend,
    PlaybackBackend,
    WinsoundBackend,
    clear_directory,
    directory_size,
)
from .events import SoundEvent
from .library import SoundLibrary
from .manager import AudioManager
from .optional import OptionalAudioSupport, managed_packages_dir
from .settings import AudioSettings

LOGGER = logging.getLogger("bookscreenshot.audio")


def _has_all_defaults(folder: Path) -> bool:
    return all((folder / f"{event.value}.wav").is_file() for event in SoundEvent)


def bundled_defaults_dir() -> Path | None:
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle and (Path(bundle) / "sounds" / "default").is_dir():
        return Path(bundle) / "sounds" / "default"
    return None


def ensure_default_sounds(base: Path) -> None:
    """Put the default sounds (and their license) in sounds/default next to the app.

    That way users can find, listen to and copy them. Only missing files are written.
    """
    target = Path(base) / "sounds" / "default"
    source = bundled_defaults_dir()
    if source is None or source.resolve() == target.resolve():
        return
    try:
        target.mkdir(parents=True, exist_ok=True)
        for item in source.iterdir():
            if item.is_file() and not (target / item.name).exists():
                shutil.copy2(item, target / item.name)
    except OSError:
        LOGGER.warning("Could not copy the default sounds to %s", target, exc_info=True)


def find_default_sounds_dir(base: Path) -> Path:
    """The folder next to the app if it is complete, else the copy bundled in the exe."""
    local = Path(base) / "sounds" / "default"
    if _has_all_defaults(local):
        return local
    return bundled_defaults_dir() or local


class AudioService:
    def __init__(
        self,
        base: Path,
        modules_dir: Path,
        enabled: Callable[[], bool] = lambda: False,
        backend: PlaybackBackend | None = None,
        default_dir: Path | None = None,
        settings: Callable[[], AudioSettings] | None = None,
    ):
        self.base = Path(base)
        self._support_notice = threading.Event()
        if default_dir is None:
            ensure_default_sounds(self.base)
        self.support = OptionalAudioSupport(managed_packages_dir(modules_dir))
        self.support.activate()
        self.library = SoundLibrary(
            default_dir or find_default_sounds_dir(self.base),
            self.base / "sounds" / "user_custom",
            extra_formats_available=lambda: self.support.available,
        )
        self._enabled = enabled
        self.cache_dir = self.base / "cache" / "audio"  # inside the app folder: stays portable
        if backend is None:
            win = None
            try:
                win = WinsoundBackend(cache_dir=self.cache_dir)
            except Exception:  # not Windows
                LOGGER.info("winsound is not available on this system")
            mini = MiniaudioBackend(lambda: importlib.import_module("miniaudio"))
            backend = HybridBackend(mini, win, lambda: self.support.available)
        current = settings or AudioSettings
        self.manager = AudioManager(
            self.library, backend, enabled,
            event_enabled=lambda event: current().is_enabled(event),
            volume=lambda event: current().volume_for(event),
            use_custom=lambda event: current().uses_custom(event),
            on_needs_support=lambda _files: self._support_notice.set(),
        )  # fmt: skip
        try:
            self.library.ensure_user_dirs()
        except Exception:
            LOGGER.warning("Could not prepare the custom sounds folders", exc_info=True)

    @property
    def custom_root(self) -> Path:
        return self.library.custom_dir

    def cache_size(self) -> int:
        return directory_size(self.cache_dir)

    def clear_cache(self) -> tuple[int, int]:
        """Delete cached reduced-volume copies. Returns (files, bytes freed)."""
        self.manager.stop()
        return clear_directory(self.cache_dir)

    def take_support_notice(self) -> bool:
        """True once after a custom file needing additional support was met while playing."""
        if self._support_notice.is_set():
            self._support_notice.clear()
            return True
        return False

    def notify(self, event: SoundEvent) -> None:
        self.manager.notify(event)

    def stop(self) -> None:
        self.manager.stop()

    def shutdown(self) -> None:
        self.manager.shutdown()
