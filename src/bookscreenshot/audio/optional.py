"""Optional additional audio formats through the `miniaudio` package.

miniaudio is never required: WAV works without it. When it is present (installed in
the app-managed folder `Modules/site-packages`, or in the active Python environment)
MP3, FLAC and OGG Vorbis files can be played too.
"""

from __future__ import annotations

import importlib
import io
import logging
import os
import shutil
import sys
import time
import wave
from dataclasses import dataclass
from pathlib import Path

LOGGER = logging.getLogger("bookscreenshot.audio")

MANAGED_SUBFOLDER = "site-packages"


def managed_packages_dir(modules_dir: Path) -> Path:
    """The folder BookScreenshot loads optional packages from."""
    return Path(modules_dir) / MANAGED_SUBFOLDER


NEGATIVE_CACHE_SECONDS = (
    3.0  # a "not installed" answer is re-checked soon, so installs show up at once
)


@dataclass
class SupportStatus:
    available: bool
    version: str | None = None
    error: str | None = None

    @property
    def dll_problem(self) -> bool:
        return bool(self.error and "DLL load failed" in self.error)


def python_dll_names() -> tuple[str, str]:
    """(python3.dll, python313.dll) for the running interpreter."""
    return "python3.dll", f"python{sys.version_info[0]}{sys.version_info[1]}.dll"


def candidate_python_dirs() -> list[Path]:
    """Folders where a matching Python installation may keep python3.dll."""
    tag = f"{sys.version_info[0]}{sys.version_info[1]}"
    found: list[Path] = []
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        found.append(Path(bundle))
    found += [Path(sys.base_prefix), Path(sys.exec_prefix), Path(sys.executable).parent]
    local = os.environ.get("LOCALAPPDATA")
    if local:
        found.append(Path(local) / "Programs" / "Python" / f"Python{tag}")
    for root in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"), "C:\\"):
        if root:
            found += [Path(root) / f"Python{tag}", Path(root) / "Python" / f"Python{tag}"]
    return found


def find_python3_dll(directories: list[Path]) -> Path | None:
    """First `python3.dll` that sits next to the *matching* `python3XX.dll`.

    python3.dll only forwards to python3XX.dll, so a copy from another Python version
    would point at the wrong runtime.
    """
    stable, versioned = python_dll_names()
    for directory in directories:
        if (directory / stable).is_file() and (directory / versioned).is_file():
            return directory / stable
    return None


def _tiny_wav() -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(8000)
        handle.writeframes(b"\x00\x00" * 800)
    return buffer.getvalue()


class OptionalAudioSupport:
    def __init__(self, managed_dir: Path):
        self.managed_dir = Path(managed_dir)
        self._status: SupportStatus | None = None
        self._checked_at = 0.0
        self._dll_handles: list[object] = []

    def activate(self) -> None:
        """Make packages in the managed folder importable (idempotent)."""
        path = str(self.managed_dir)
        if self.managed_dir.is_dir() and path not in sys.path:
            sys.path.append(path)
        self._prepare_dll_search()
        importlib.invalidate_caches()

    def _prepare_dll_search(self) -> None:
        """Let the downloaded extension find the DLLs it needs (Windows only).

        `_miniaudio.pyd` links against python3.dll, which a packaged executable does not
        ship. Put a copy next to the extension and allow the usual DLL folders.
        """
        if sys.platform != "win32" or not self.managed_dir.is_dir():
            return
        try:
            if not any(self.managed_dir.glob("_miniaudio*.pyd")):
                return
            self.ensure_python3_dll()
            directories = [self.managed_dir]
            bundle = getattr(sys, "_MEIPASS", None)
            if bundle:
                directories.append(Path(bundle))
            for directory in directories:
                if hasattr(os, "add_dll_directory") and directory.is_dir():
                    self._dll_handles.append(os.add_dll_directory(str(directory)))
        except Exception:
            LOGGER.warning("Could not prepare the DLL search path", exc_info=True)

    def ensure_python3_dll(self) -> bool:
        """Make sure python3.dll is in the managed folder (copied from a matching Python)."""
        stable, _versioned = python_dll_names()
        target = self.managed_dir / stable
        if target.is_file():
            return True
        source = find_python3_dll(candidate_python_dirs())
        if source is None:
            LOGGER.warning("python3.dll was not found; the downloaded audio component may not load")
            return False
        try:
            shutil.copy2(source, target)
            LOGGER.info("Copied %s to %s", source, target)
            return True
        except OSError:
            LOGGER.warning("Could not copy python3.dll", exc_info=True)
            return False

    def check(self, force: bool = False) -> SupportStatus:
        """Import miniaudio and decode a tiny WAV to prove it really works."""
        if self._status is not None and not force:
            fresh = time.monotonic() - self._checked_at < NEGATIVE_CACHE_SECONDS
            if self._status.available or fresh:
                return self._status
        self.activate()
        try:
            miniaudio = importlib.import_module("miniaudio")
            decoded = miniaudio.decode(_tiny_wav())
            if not decoded.nchannels or not len(decoded.samples):
                raise RuntimeError("miniaudio decoded no audio data")
            version = str(getattr(miniaudio, "__version__", "unknown"))
            self._status = SupportStatus(True, version)
        except Exception as exc:  # ImportError, cffi/ABI problems, decode errors...
            LOGGER.info("Additional audio support is not available: %s", exc)
            self._status = SupportStatus(False, None, f"{type(exc).__name__}: {exc}")
        self._checked_at = time.monotonic()
        return self._status

    @property
    def available(self) -> bool:
        return self.check().available
