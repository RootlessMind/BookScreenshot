"""Finds the sound files to play for an event (custom files first, else the default)."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

from .events import SoundEvent

LOGGER = logging.getLogger("bookscreenshot.audio")

# Played by the built-in winsound backend.
BUILTIN_EXTENSIONS = (".wav",)
# Decoded by the miniaudio package (verified: miniaudio 1.73).
EXTRA_EXTENSIONS = (".mp3", ".flac", ".ogg")


@dataclass
class Resolution:
    """What to play for one event."""

    files: list[Path] = field(default_factory=list)
    from_custom: bool = False


def _sort_key(path: Path) -> tuple[str, str]:
    return (path.name.casefold(), path.name)


class SoundLibrary:
    def __init__(self, default_dir: Path, custom_dir: Path):
        self.default_dir = Path(default_dir)
        self.custom_dir = Path(custom_dir)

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

    def playable(self, event: SoundEvent) -> list[Path]:
        """The custom files of an event that are audio files we know."""
        known = BUILTIN_EXTENSIONS + EXTRA_EXTENSIONS
        return [p for p in self._custom_candidates(event) if p.suffix.lower() in known]

    def resolve(self, event: SoundEvent, use_custom: bool = True) -> Resolution:
        """Custom files replace the default completely; defaults and custom never mix.

        With `use_custom=False` the default sound is used even if custom files exist.
        """
        playable = self.playable(event) if use_custom else []
        if playable:
            return Resolution(playable, True)
        default = self.default_file(event)
        files = [default] if default.is_file() else []
        if not files:
            LOGGER.warning("Default sound is missing: %s", default)
        return Resolution(files, False)
