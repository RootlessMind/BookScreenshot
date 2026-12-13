"""Finds the sound files to play for an event (custom files first, else the default)."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from .events import SoundEvent

LOGGER = logging.getLogger("bookscreenshot.audio")

# Played by the built-in winsound backend.
BUILTIN_EXTENSIONS = (".wav",)
# Decoded by the optional miniaudio package (verified: miniaudio 1.73).
EXTRA_EXTENSIONS = (".mp3", ".flac", ".ogg")


@dataclass
class Resolution:
    """What to play for one event."""

    files: list[Path] = field(default_factory=list)
    from_custom: bool = False
    needs_support: list[Path] = field(default_factory=list)


def _sort_key(path: Path) -> tuple[str, str]:
    return (path.name.casefold(), path.name)


class SoundLibrary:
    def __init__(
        self,
        default_dir: Path,
        custom_dir: Path,
        extra_formats_available: Callable[[], bool] = lambda: False,
    ):
        self.default_dir = Path(default_dir)
        self.custom_dir = Path(custom_dir)
        self._extra_available = extra_formats_available

    # -- folders --------------------------------------------------------------

    def custom_folder(self, event: SoundEvent) -> Path:
        return self.custom_dir / event.value

    def ensure_user_dirs(self) -> None:
        """Create sounds/user_custom/<event>/ for every event."""
        for event in SoundEvent:
            try:
                self.custom_folder(event).mkdir(parents=True, exist_ok=True)
            except OSError:
                LOGGER.warning("Could not create %s", self.custom_folder(event), exc_info=True)

    def default_file(self, event: SoundEvent) -> Path:
        return self.default_dir / f"{event.value}.wav"

    # -- selection --------------------------------------------------------------

    def _custom_candidates(self, event: SoundEvent) -> list[Path]:
        folder = self.custom_folder(event)
        try:
            if not folder.is_dir():
                return []
            return sorted((p for p in folder.iterdir() if p.is_file()), key=_sort_key)
        except OSError:
            LOGGER.warning("Could not read %s", folder, exc_info=True)
            return []

    def classify(self, event: SoundEvent) -> tuple[list[Path], list[Path]]:
        """Return (playable custom files, files that need additional audio support)."""
        extra = self._extra_available()
        playable: list[Path] = []
        needs_support: list[Path] = []
        for path in self._custom_candidates(event):
            suffix = path.suffix.lower()
            if suffix in BUILTIN_EXTENSIONS or (extra and suffix in EXTRA_EXTENSIONS):
                playable.append(path)
            elif suffix in EXTRA_EXTENSIONS:
                needs_support.append(path)
            # anything else is not an audio format we know: ignored
        return playable, needs_support

    def resolve(self, event: SoundEvent, use_custom: bool = True) -> Resolution:
        """Custom files replace the default completely; defaults and custom never mix.

        With `use_custom=False` the default sound is used even if custom files exist.
        """
        playable, needs_support = self.classify(event)
        if not use_custom:
            playable = []
        if playable:
            return Resolution(playable, True, needs_support)
        default = self.default_file(event)
        files = [default] if default.is_file() else []
        if not files:
            LOGGER.warning("Default sound is missing: %s", default)
        return Resolution(files, False, needs_support)

    def scan_needing_support(self) -> dict[SoundEvent, list[Path]]:
        """Custom files that cannot be played until additional audio support is installed."""
        found: dict[SoundEvent, list[Path]] = {}
        for event in SoundEvent:
            _playable, needs_support = self.classify(event)
            if needs_support:
                found[event] = needs_support
        return found
