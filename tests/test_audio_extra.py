import sys
import time
import types
import wave
from pathlib import Path

import pytest

from bookscreenshot import downloads
from bookscreenshot.audio import service
from bookscreenshot.audio.backend import AudioFileError, scale_wav
from bookscreenshot.audio.events import SoundEvent
from bookscreenshot.audio.library import SoundLibrary
from bookscreenshot.audio.manager import AudioManager
from bookscreenshot.audio.settings import AudioSettings, settings_from_dict

START = SoundEvent.CAPTURE_STARTED


def write_wav(path, samples=(1000, -1000, 20000, -20000), width=2, rate=8000, channels=1):
    import struct

    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(width)
        handle.setframerate(rate)
        if width == 2:
            handle.writeframes(struct.pack(f"<{len(samples)}h", *samples))
        elif width == 1:
            handle.writeframes(bytes(samples))
        else:
            handle.writeframes(b"\0" * width * len(samples))
    return path


def read_samples(path):
    import struct

    with wave.open(str(path), "rb") as handle:
        raw = handle.readframes(handle.getnframes())
        return list(struct.unpack(f"<{len(raw) // 2}h", raw))


# ---------------------------------------------------------------- settings


def test_defaults_and_effective_volume():
    settings = AudioSettings()
    assert all(settings.is_enabled(event) for event in SoundEvent)
    assert settings.volume_for(START) == 1.0
    settings.master_volume = 50
    settings.event(START).volume = 50
    assert settings.volume_for(START) == pytest.approx(0.25)


def test_settings_loader_is_forgiving_and_round_trips():
    assert settings_from_dict(None).master_volume == 100
    assert settings_from_dict("junk").master_volume == 100
    loaded = settings_from_dict(
        {"master_volume": 250, "events": {"capture_started": {"enabled": False, "volume": -5},
                                          "capture_failed": "bad", "unknown": {}}}
    )  # fmt: skip
    assert loaded.master_volume == 100
    assert not loaded.is_enabled(START) and loaded.event(START).volume == 0
    assert loaded.is_enabled(SoundEvent.CAPTURE_FAILED)
    assert settings_from_dict(loaded.to_dict()) == loaded


# ---------------------------------------------------------------- volume scaling


def test_scale_wav_halves_16bit_samples(tmp_path):
    source = write_wav(tmp_path / "a.wav")
    duration = scale_wav(source, tmp_path / "b.wav", 0.5)
    assert read_samples(tmp_path / "b.wav") == [500, -500, 10000, -10000]
    assert duration == pytest.approx(4 / 8000)
    scale_wav(source, tmp_path / "c.wav", 0.0)
    assert read_samples(tmp_path / "c.wav") == [0, 0, 0, 0]


def test_scale_wav_8bit_keeps_silence_centered(tmp_path):
    source = write_wav(tmp_path / "a.wav", samples=(128, 255, 0, 128), width=1)
    scale_wav(source, tmp_path / "b.wav", 0.5)
    with wave.open(str(tmp_path / "b.wav")) as handle:
        assert list(handle.readframes(4)) == [128, 192, 64, 128]


def test_scale_wav_rejects_other_widths(tmp_path):
    source = write_wav(tmp_path / "a.wav", samples=(0, 0), width=3)
    with pytest.raises(AudioFileError):
        scale_wav(source, tmp_path / "b.wav", 0.5)


# ---------------------------------------------------------------- winsound backend (faked module)


@pytest.fixture
def backend_factory(monkeypatch):
    fake = types.SimpleNamespace(SND_FILENAME=1, SND_ASYNC=2, SND_NODEFAULT=4, SND_PURGE=8,
                                 PlaySound=lambda *a: None)  # fmt: skip
    monkeypatch.setitem(sys.modules, "winsound", fake)
    from bookscreenshot.audio.backend import WinsoundBackend

    return WinsoundBackend


def test_full_volume_plays_the_original_file(backend_factory, tmp_path):
    prepared = backend_factory(cache_dir=tmp_path / "c").prepare(write_wav(tmp_path / "a.wav"), 1.0)
    assert prepared.path == str(tmp_path / "a.wav") and prepared.cleanup is None


def test_non_wav_without_decoder_is_a_clean_error(backend_factory, tmp_path):
    (tmp_path / "a.mp3").write_bytes(b"x")
    with pytest.raises(AudioFileError):
        backend_factory().prepare(tmp_path / "a.mp3", 1.0)


# ---------------------------------------------------------------- manager


class Recorder:
    def __init__(self):
        self.calls = []

    def prepare(self, path, volume=1.0):
        from bookscreenshot.audio.backend import Prepared

        self.calls.append(("prepare", path.name, round(volume, 3)))
        return Prepared(str(path), 0.02)

    def play(self, prepared):
        self.calls.append(("play", Path(prepared.path).name))

    def stop(self):
        pass

    def close(self):
        pass


def library(tmp_path):
    default = tmp_path / "d"
    default.mkdir(exist_ok=True)
    for event in SoundEvent:
        (default / f"{event.value}.wav").write_bytes(b"x")
    return SoundLibrary(default, tmp_path / "c")


def wait(predicate, timeout=2.0):
    end = time.time() + timeout
    while time.time() < end:
        if predicate():
            return True
        time.sleep(0.01)
    return False


def test_disabled_event_is_silent_but_others_play(tmp_path):
    backend = Recorder()
    manager = AudioManager(library(tmp_path), backend, lambda: True,
                           event_enabled=lambda e: e != START)  # fmt: skip
    manager.notify(START)
    manager.notify(SoundEvent.CAPTURE_PAUSED)
    assert wait(lambda: ("play", "capture_paused.wav") in backend.calls)
    assert not any("capture_started" in str(c) for c in backend.calls)
    manager.shutdown()


def test_volume_reaches_the_backend_and_zero_is_silent(tmp_path):
    backend = Recorder()
    volumes = {START: 0.4, SoundEvent.CAPTURE_PAUSED: 0.0}
    manager = AudioManager(library(tmp_path), backend, lambda: True,
                           volume=lambda e: volumes.get(e, 1.0))  # fmt: skip
    manager.notify(START)
    assert wait(lambda: ("prepare", "capture_started.wav", 0.4) in backend.calls)
    manager.notify(SoundEvent.CAPTURE_PAUSED)
    time.sleep(0.2)
    assert not any("capture_paused" in str(c) for c in backend.calls)
    manager.shutdown()


# ---------------------------------------------------------------- default sounds on disk


def test_default_sounds_are_copied_next_to_the_app_without_overwriting(tmp_path, monkeypatch):
    bundle = tmp_path / "bundle"
    source = bundle / "sounds" / "default"
    source.mkdir(parents=True)
    for event in SoundEvent:
        (source / f"{event.value}.wav").write_bytes(b"bundled")
    (source / "LICENSE.txt").write_text("CC0")
    base = tmp_path / "app"
    target = base / "sounds" / "default"
    target.mkdir(parents=True)
    (target / "pdf_generated.wav").write_bytes(b"mine")  # a user's own edit
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle), raising=False)
    service.ensure_default_sounds(base)
    assert sorted(p.name for p in target.iterdir()) == sorted(
        [*(f"{e.value}.wav" for e in SoundEvent), "LICENSE.txt"]
    )
    assert (target / "pdf_generated.wav").read_bytes() == b"mine"
    assert (target / "capture_started.wav").read_bytes() == b"bundled"
    assert service.find_default_sounds_dir(base) == target


def test_find_default_falls_back_to_the_bundle_when_local_copy_is_incomplete(tmp_path, monkeypatch):
    bundle = tmp_path / "bundle" / "sounds" / "default"
    bundle.mkdir(parents=True)
    base = tmp_path / "app"
    (base / "sounds" / "default").mkdir(parents=True)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "bundle"), raising=False)
    assert service.find_default_sounds_dir(base) == bundle


# ---------------------------------------------------------------- python3.dll


def test_find_python3_dll_requires_the_matching_runtime(tmp_path, monkeypatch):
    monkeypatch.setattr(downloads, "python_dll_names", lambda: ("python3.dll", "python313.dll"))
    wrong, right, none = tmp_path / "wrong", tmp_path / "right", tmp_path / "none"
    for folder in (wrong, right, none):
        folder.mkdir()
    (wrong / "python3.dll").write_bytes(b"x")  # forwarder without its python313.dll
    (wrong / "python312.dll").write_bytes(b"x")
    (right / "python3.dll").write_bytes(b"x")
    (right / "python313.dll").write_bytes(b"x")
    assert downloads.find_python3_dll([none, wrong, right]) == right / "python3.dll"
    assert downloads.find_python3_dll([none, wrong]) is None
