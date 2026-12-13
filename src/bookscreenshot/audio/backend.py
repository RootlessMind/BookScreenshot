"""Playback backends.

* With the optional `miniaudio` package every file (WAV, MP3, FLAC, OGG) is *streamed* to the
  sound card in small chunks, like an ordinary player: no temporary files, and memory use
  stays tiny however long the file is. Volume is applied to each chunk as it plays.
* Without it, WAV files are played by the built-in `winsound` module (no dependencies).
  Reduced-volume copies of a WAV are cached inside the application folder.
"""

from __future__ import annotations

import hashlib
import logging
import shutil
import sys
import time
import wave
from array import array
from collections.abc import Callable, Generator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

LOGGER = logging.getLogger("bookscreenshot.audio")

DRAIN_SECONDS = 0.4  # let the sound card play out its last buffer before the device is closed
MAX_SCALED_WAV_BYTES = 25 * 1024 * 1024  # larger WAVs are played at full volume without miniaudio


class AudioFileError(Exception):
    """The file cannot be played (corrupt, unsupported or unreadable)."""


@dataclass
class Prepared:
    """A file ready to play."""

    path: str
    duration: float = 0.0
    cleanup: Callable[[], None] | None = None
    is_finished: Callable[[], bool] | None = None  # streaming: poll until True
    source: Path | None = None
    volume: float = 1.0
    owner: Any = field(default=None, repr=False)


class PlaybackBackend(Protocol):
    def prepare(self, path: Path, volume: float = 1.0) -> Prepared: ...
    def play(self, prepared: Prepared) -> None: ...
    def stop(self) -> None: ...
    def close(self) -> None: ...


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def wav_duration(path: Path) -> float:
    """Duration of a PCM WAV file; raises AudioFileError if it is not plain PCM."""
    try:
        with wave.open(str(path), "rb") as handle:
            rate = handle.getframerate()
            if rate <= 0:
                raise AudioFileError(f"Invalid sample rate in {path.name}")
            return handle.getnframes() / rate
    except (wave.Error, EOFError, OSError) as exc:
        raise AudioFileError(f"{path.name}: {exc}") from exc


def scale_wav(source: Path, target: Path, volume: float) -> float:
    """Write a copy of a PCM WAV at `volume` (0..1). Supports 8- and 16-bit audio."""
    volume = max(0.0, min(1.0, volume))
    try:
        with wave.open(str(source), "rb") as reader:
            channels, width, rate = (
                reader.getnchannels(),
                reader.getsampwidth(),
                reader.getframerate(),
            )
            frames = reader.readframes(reader.getnframes())
    except (wave.Error, EOFError, OSError) as exc:
        raise AudioFileError(f"{source.name}: {exc}") from exc
    if width == 2:
        samples = array("h")
        samples.frombytes(frames)
        if sys.byteorder == "big":
            samples.byteswap()
        scaled = array("h", (int(round(value * volume)) for value in samples))
        if sys.byteorder == "big":
            scaled.byteswap()
        data = scaled.tobytes()
    elif width == 1:  # unsigned, silence at 128
        data = bytes(max(0, min(255, int(round(128 + (value - 128) * volume)))) for value in frames)
    else:
        raise AudioFileError(f"{source.name}: {8 * width}-bit audio cannot be volume-adjusted")
    with wave.open(str(target), "wb") as writer:
        writer.setnchannels(channels)
        writer.setsampwidth(width)
        writer.setframerate(rate)
        writer.writeframes(data)
    return len(frames) / (channels * width * rate) if rate else 0.0


def volume_stream(source: Generator, volume: float) -> Generator:
    """A primed generator that scales the samples of another primed generator.

    Works on one small chunk at a time, so it never holds more than that in memory.
    """
    volume = max(0.0, min(1.0, volume))

    def run() -> Generator:
        frames = yield b""  # priming value
        while True:
            try:
                chunk = source.send(frames)
            except StopIteration:
                return
            if not len(chunk):
                return
            if volume < 0.999 and getattr(chunk, "typecode", None):
                chunk = array(chunk.typecode, (int(value * volume) for value in chunk))
            frames = yield chunk

    stream = run()
    next(stream)
    return stream


# ---------------------------------------------------------------------------
# winsound (WAV only, no dependencies)
# ---------------------------------------------------------------------------


class WinsoundBackend:
    def __init__(self, cache_dir: Path | None = None):
        import winsound  # ImportError off Windows

        self._winsound = winsound
        self.cache_dir = Path(cache_dir) if cache_dir else None

    def _scaled_copy(self, path: Path, volume: float) -> tuple[Path, float]:
        """A reduced-volume copy of `path`, cached so each file/volume is converted once."""
        if self.cache_dir is None:
            raise AudioFileError("No cache folder for volume-adjusted sounds.")
        stat = path.stat()
        if stat.st_size > MAX_SCALED_WAV_BYTES:
            raise AudioFileError(f"{path.name} is too large to volume-adjust without miniaudio")
        key = hashlib.sha1(
            f"{path.resolve()}|{stat.st_mtime_ns}|{stat.st_size}|{round(volume * 100)}".encode()
        ).hexdigest()[:20]
        target = self.cache_dir / f"{key}.wav"
        if target.is_file():
            return target, wav_duration(target)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        partial = target.with_suffix(".part")
        try:
            duration = scale_wav(path, partial, volume)
            partial.replace(target)
        finally:
            partial.unlink(missing_ok=True)
        return target, duration

    def prepare(self, path: Path, volume: float = 1.0) -> Prepared:
        if path.suffix.lower() != ".wav":
            raise AudioFileError(f"{path.name} needs additional audio support.")
        duration = wav_duration(path)
        if volume < 0.999:
            try:
                copy, duration = self._scaled_copy(path, volume)
                return Prepared(str(copy), duration, source=path, volume=volume, owner=self)
            except AudioFileError:
                LOGGER.info("Playing %s at full volume (it cannot be adjusted here)", path.name)
        return Prepared(str(path), duration, source=path, volume=volume, owner=self)

    def play(self, prepared: Prepared) -> None:
        ws = self._winsound
        ws.PlaySound(prepared.path, ws.SND_FILENAME | ws.SND_ASYNC | ws.SND_NODEFAULT)

    def stop(self) -> None:
        ws = self._winsound
        ws.PlaySound(None, ws.SND_PURGE)

    def close(self) -> None:
        self.stop()


# ---------------------------------------------------------------------------
# miniaudio (streams every supported format)
# ---------------------------------------------------------------------------


class MiniaudioBackend:
    """Streams audio files to a `miniaudio.PlaybackDevice`. `module` returns the package."""

    def __init__(self, module: Callable[[], Any]):
        self._module = module
        self._device: Any = None

    def prepare(self, path: Path, volume: float = 1.0) -> Prepared:
        if not path.is_file():
            raise AudioFileError(f"{path.name} was not found")
        return Prepared(str(path), 0.0, source=path, volume=volume, owner=self)

    def play(self, prepared: Prepared) -> None:
        self.stop()
        miniaudio = self._module()
        rate, channels = 44100, 2
        try:
            source = miniaudio.stream_file(
                prepared.path, miniaudio.SampleFormat.SIGNED16, channels, rate
            )
        except Exception as exc:
            raise AudioFileError(f"{Path(prepared.path).name}: {exc}") from exc
        stream = volume_stream(source, prepared.volume)
        device = miniaudio.PlaybackDevice(
            output_format=miniaudio.SampleFormat.SIGNED16, nchannels=channels, sample_rate=rate
        )
        try:
            device.start(stream)
        except Exception:
            device.close()
            raise
        self._device = device
        ended_at: list[float] = []

        def is_finished() -> bool:
            if device.running:
                return False
            if not ended_at:
                ended_at.append(time.monotonic())
            return time.monotonic() - ended_at[0] >= DRAIN_SECONDS

        def cleanup() -> None:
            self._close(device)

        prepared.is_finished = is_finished
        prepared.cleanup = cleanup

    def _close(self, device: Any) -> None:
        try:
            device.close()
        except Exception:
            LOGGER.debug("Could not close the audio device", exc_info=True)
        if self._device is device:
            self._device = None

    def stop(self) -> None:
        if self._device is not None:
            self._close(self._device)

    def close(self) -> None:
        self.stop()


# ---------------------------------------------------------------------------
# chooses between the two
# ---------------------------------------------------------------------------


class HybridBackend:
    """miniaudio when it is installed (any format, any length), else winsound for WAV."""

    def __init__(
        self,
        mini: MiniaudioBackend | None,
        win: WinsoundBackend | None,
        mini_available: Callable[[], bool],
    ):
        self._mini, self._win, self._available = mini, win, mini_available

    def _choose(self) -> Any:
        if self._mini is not None and self._available():
            return self._mini
        if self._win is not None:
            return self._win
        raise AudioFileError("No audio backend is available.")

    def prepare(self, path: Path, volume: float = 1.0) -> Prepared:
        return self._choose().prepare(path, volume)

    def play(self, prepared: Prepared) -> None:
        owner = prepared.owner
        try:
            owner.play(prepared)
        except Exception:
            # no usable sound device for the streaming backend: plain WAVs can still go to winsound
            if owner is self._mini and self._win is not None and prepared.source is not None:
                if prepared.source.suffix.lower() == ".wav":
                    fallback = self._win.prepare(prepared.source, prepared.volume)
                    prepared.path, prepared.owner = fallback.path, self._win
                    prepared.is_finished, prepared.cleanup = None, None
                    prepared.duration = fallback.duration
                    self._win.play(prepared)
                    return
            raise

    def stop(self) -> None:
        for backend in (self._mini, self._win):
            if backend is not None:
                try:
                    backend.stop()
                except Exception:
                    LOGGER.debug("stop failed", exc_info=True)

    def close(self) -> None:
        for backend in (self._mini, self._win):
            if backend is not None:
                backend.close()


def clear_directory(directory: Path) -> tuple[int, int]:
    """Delete everything inside `directory`; returns (files removed, bytes freed)."""
    files = freed = 0
    if not directory.is_dir():
        return 0, 0
    for item in directory.iterdir():
        try:
            if item.is_dir():
                size = sum(f.stat().st_size for f in item.rglob("*") if f.is_file())
                shutil.rmtree(item)
                files, freed = files + 1, freed + size
            else:
                size = item.stat().st_size
                item.unlink()
                files, freed = files + 1, freed + size
        except OSError:
            LOGGER.warning("Could not remove %s", item, exc_info=True)
    return files, freed


def directory_size(directory: Path) -> int:
    try:
        return sum(f.stat().st_size for f in directory.rglob("*") if f.is_file())
    except OSError:
        return 0
