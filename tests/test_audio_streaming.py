import sys
import threading
import time
import types
from array import array
from pathlib import Path

import pytest

from bookscreenshot.audio import backend as be
from bookscreenshot.audio.events import SoundEvent
from bookscreenshot.audio.library import SoundLibrary
from bookscreenshot.audio.manager import AudioManager
from bookscreenshot.audio.settings import AudioSettings, settings_from_dict

START = SoundEvent.CAPTURE_STARTED


def primed(chunks):
    """A primed generator like miniaudio.stream_file: send(frames) -> next chunk."""

    def run():
        _ = yield array("h")
        for chunk in chunks:
            _ = yield chunk  # the device sends the requested frame count back in

    g = run()
    next(g)
    return g


def drain(stream):
    out = []
    while True:
        try:
            chunk = stream.send(1024)
        except StopIteration:
            return out
        out.append(list(chunk))


# ---------------------------------------------------------------- volume stream


def test_volume_stream_scales_each_chunk_and_ends_with_the_source():
    source = primed([array("h", [1000, -1000]), array("h", [20000, -20000])])
    assert drain(be.volume_stream(source, 0.5)) == [[500, -500], [10000, -10000]]


def test_volume_stream_at_full_volume_passes_data_through():
    chunk = array("h", [1, 2, 3])
    assert drain(be.volume_stream(primed([chunk]), 1.0)) == [[1, 2, 3]]


def test_volume_stream_stops_on_an_empty_chunk():
    assert drain(be.volume_stream(primed([array("h", [5]), array("h"), array("h", [9])]), 1.0)) == [
        [5]
    ]


def test_volume_stream_is_primed_for_the_device():
    stream = be.volume_stream(primed([array("h", [4])]), 1.0)
    assert list(stream.send(256)) == [4]  # the device sends the frame count straight away


# ------------------------------------------------------------ miniaudio backend (fake package)


class FakeDevice:
    instances = []

    def __init__(self, **kwargs):
        self.running = False
        self.generator = None
        self.closed = False
        FakeDevice.instances.append(self)

    def start(self, generator):
        self.generator, self.running = generator, True

    def pump(self):
        """What the sound card does: ask for more audio until the stream ends."""
        while self.running:
            try:
                self.generator.send(1024)
            except StopIteration:
                self.running = False

    def close(self):
        self.closed, self.running = True, False


def fake_module(chunks=None, fail_stream=False, fail_device=False):
    def stream_file(path, fmt, channels, rate):
        if fail_stream:
            raise RuntimeError("failed to init decoder")
        return primed(list(chunks or [array("h", [100, 200])]))

    def device_factory(**kwargs):
        if fail_device:
            raise RuntimeError("no sound device")
        return FakeDevice(**kwargs)

    sample = types.SimpleNamespace(SIGNED16="s16")
    return types.SimpleNamespace(
        stream_file=stream_file, PlaybackDevice=device_factory, SampleFormat=sample
    )


@pytest.fixture(autouse=True)
def reset_devices():
    FakeDevice.instances.clear()


def test_streaming_plays_any_format_without_creating_files(tmp_path, monkeypatch):
    monkeypatch.setattr(be, "DRAIN_SECONDS", 0.0)
    song = tmp_path / "long.mp3"
    song.write_bytes(b"x")
    backend = be.MiniaudioBackend(lambda: fake_module())
    prepared = backend.prepare(song, 0.5)
    backend.play(prepared)
    device = FakeDevice.instances[0]
    assert not prepared.is_finished() and device.running
    device.pump()
    assert prepared.is_finished()
    prepared.cleanup()
    assert device.closed
    assert [p.name for p in tmp_path.iterdir()] == ["long.mp3"]  # nothing was written anywhere


def test_streaming_applies_volume(tmp_path):
    f = tmp_path / "a.flac"
    f.write_bytes(b"x")
    backend = be.MiniaudioBackend(lambda: fake_module([array("h", [1000, -1000])]))
    prepared = backend.prepare(f, 0.25)
    backend.play(prepared)
    device = FakeDevice.instances[0]
    assert list(device.generator.send(1024)) == [250, -250]


def test_stop_closes_the_device(tmp_path):
    f = tmp_path / "a.ogg"
    f.write_bytes(b"x")
    backend = be.MiniaudioBackend(lambda: fake_module())
    backend.play(backend.prepare(f))
    backend.stop()
    assert FakeDevice.instances[0].closed


def test_a_new_play_replaces_the_previous_device(tmp_path):
    f = tmp_path / "a.mp3"
    f.write_bytes(b"x")
    backend = be.MiniaudioBackend(lambda: fake_module())
    backend.play(backend.prepare(f))
    backend.play(backend.prepare(f))
    assert [d.closed for d in FakeDevice.instances] == [True, False]


def test_bad_file_raises_a_clean_error_and_leaks_nothing(tmp_path):
    f = tmp_path / "bad.mp3"
    f.write_bytes(b"x")
    backend = be.MiniaudioBackend(lambda: fake_module(fail_stream=True))
    with pytest.raises(be.AudioFileError):
        backend.play(backend.prepare(f))
    assert FakeDevice.instances == []
    with pytest.raises(be.AudioFileError):
        backend.prepare(tmp_path / "missing.mp3")


# ---------------------------------------------------------------- winsound cache (no miniaudio)


@pytest.fixture
def winsound_backend(monkeypatch, tmp_path):
    played = []
    fake = types.SimpleNamespace(
        SND_FILENAME=1, SND_ASYNC=2, SND_NODEFAULT=4, SND_PURGE=8,
        PlaySound=lambda *a: played.append(a),
    )  # fmt: skip
    monkeypatch.setitem(sys.modules, "winsound", fake)
    backend = be.WinsoundBackend(cache_dir=tmp_path / "cache" / "audio")
    backend.played = played
    return backend


def make_wav(path, samples=(1000, -1000, 20000, -20000), rate=8000):
    import struct
    import wave

    with wave.open(str(path), "wb") as h:
        h.setnchannels(1)
        h.setsampwidth(2)
        h.setframerate(rate)
        h.writeframes(struct.pack(f"<{len(samples)}h", *samples))
    return path


def test_reduced_volume_copy_is_cached_inside_the_app_folder_and_reused(winsound_backend, tmp_path):
    source = make_wav(tmp_path / "a.wav")
    first = winsound_backend.prepare(source, 0.5)
    cached = Path(first.path)
    assert cached.parent == tmp_path / "cache" / "audio" and first.cleanup is None
    stamp = cached.stat().st_mtime_ns
    second = winsound_backend.prepare(source, 0.5)
    assert second.path == first.path and cached.stat().st_mtime_ns == stamp  # not converted again
    assert winsound_backend.prepare(source, 0.3).path != first.path  # another level, another copy
    assert winsound_backend.prepare(source, 1.0).path == str(source)  # full volume: the original


def test_editing_the_source_invalidates_its_cached_copy(winsound_backend, tmp_path):
    source = make_wav(tmp_path / "a.wav")
    before = winsound_backend.prepare(source, 0.5).path
    time.sleep(0.01)
    make_wav(source, samples=(5, 6, 7, 8, 9))
    assert winsound_backend.prepare(source, 0.5).path != before


def test_huge_wav_is_not_loaded_into_memory_to_adjust_volume(
    winsound_backend, tmp_path, monkeypatch
):
    source = make_wav(tmp_path / "big.wav")
    monkeypatch.setattr(be, "MAX_SCALED_WAV_BYTES", 10)
    prepared = winsound_backend.prepare(source, 0.5)
    assert prepared.path == str(source)  # plays at full volume instead of copying gigabytes


def test_winsound_refuses_other_formats(winsound_backend, tmp_path):
    (tmp_path / "a.mp3").write_bytes(b"x")
    with pytest.raises(be.AudioFileError):
        winsound_backend.prepare(tmp_path / "a.mp3", 1.0)


def test_clear_directory_reports_what_it_removed(tmp_path):
    folder = tmp_path / "cache"
    (folder / "sub").mkdir(parents=True)
    (folder / "a.wav").write_bytes(b"x" * 100)
    (folder / "sub" / "b.wav").write_bytes(b"y" * 50)
    assert be.directory_size(folder) == 150
    assert be.clear_directory(folder) == (2, 150)
    assert folder.is_dir() and list(folder.iterdir()) == []
    assert be.clear_directory(tmp_path / "missing") == (0, 0)


# ---------------------------------------------------------------- hybrid


class StubBackend:
    def __init__(self, name, fail_play=False):
        self.name, self.fail_play, self.played = name, fail_play, []

    def prepare(self, path, volume=1.0):
        return be.Prepared(str(path), 0.01, source=path, volume=volume, owner=self)

    def play(self, prepared):
        if self.fail_play:
            raise RuntimeError("no device")
        self.played.append(prepared.path)

    def stop(self):
        pass

    def close(self):
        pass


def test_hybrid_uses_miniaudio_when_installed_else_winsound(tmp_path):
    mini, win, available = StubBackend("mini"), StubBackend("win"), [False]
    hybrid = be.HybridBackend(mini, win, lambda: available[0])
    f = tmp_path / "a.wav"
    hybrid.play(hybrid.prepare(f))
    assert win.played and not mini.played
    available[0] = True  # installed while the app is running
    hybrid.play(hybrid.prepare(f))
    assert mini.played


def test_hybrid_falls_back_to_winsound_for_wav_when_the_sound_device_fails(tmp_path):
    mini, win = StubBackend("mini", fail_play=True), StubBackend("win")
    hybrid = be.HybridBackend(mini, win, lambda: True)
    f = tmp_path / "a.wav"
    hybrid.play(hybrid.prepare(f))
    assert win.played == [str(f)]
    g = tmp_path / "a.mp3"
    with pytest.raises(RuntimeError):
        hybrid.play(hybrid.prepare(g))  # winsound cannot play MP3: the error is reported


# ------------------------------------------------------------ manager: streaming, per-event source


class FinishingBackend:
    def __init__(self):
        self.finish = threading.Event()
        self.calls = []

    def prepare(self, path, volume=1.0):
        p = be.Prepared(str(path), 0.0, is_finished=self.finish.is_set)
        return p

    def play(self, prepared):
        self.calls.append(("play", Path(prepared.path).name))

    def stop(self):
        self.calls.append(("stop",))

    def close(self):
        pass


def make_library(tmp_path):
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


def test_manager_waits_for_a_streaming_file_to_finish_before_the_next_one(tmp_path):
    lib = make_library(tmp_path)
    folder = lib.custom_folder(START)
    folder.mkdir(parents=True)
    (folder / "a.wav").write_bytes(b"x")
    (folder / "b.wav").write_bytes(b"x")
    backend = FinishingBackend()
    manager = AudioManager(lib, backend, lambda: True)
    manager.notify(START)
    assert wait(lambda: ("play", "a.wav") in backend.calls)
    time.sleep(0.3)
    assert ("play", "b.wav") not in backend.calls  # a.wav is still "playing"
    backend.finish.set()
    assert wait(lambda: ("play", "b.wav") in backend.calls)
    manager.shutdown()


def test_interrupting_a_streaming_file_stops_it_at_once(tmp_path):
    lib = make_library(tmp_path)
    backend = FinishingBackend()
    manager = AudioManager(lib, backend, lambda: True)
    manager.notify(START)
    assert wait(lambda: ("play", "capture_started.wav") in backend.calls)
    started = time.time()
    manager.notify(SoundEvent.CAPTURE_PAUSED)
    assert wait(lambda: ("play", "capture_paused.wav") in backend.calls)
    assert time.time() - started < 0.5 and ("stop",) in backend.calls
    manager.shutdown()


def test_default_can_be_chosen_even_when_custom_files_exist(tmp_path):
    lib = make_library(tmp_path)
    folder = lib.custom_folder(START)
    folder.mkdir(parents=True)
    (folder / "mine.wav").write_bytes(b"x")
    assert [p.name for p in lib.resolve(START, use_custom=True).files] == ["mine.wav"]
    assert [p.name for p in lib.resolve(START, use_custom=False).files] == ["capture_started.wav"]
    backend = FinishingBackend()
    backend.finish.set()
    manager = AudioManager(lib, backend, lambda: True, use_custom=lambda e: False)
    manager.notify(START)
    assert wait(lambda: ("play", "capture_started.wav") in backend.calls)
    assert ("play", "mine.wav") not in backend.calls
    manager.shutdown()


def test_use_custom_is_saved_and_loaded():
    settings = AudioSettings()
    settings.event(START).use_custom = False
    loaded = settings_from_dict(settings.to_dict())
    assert not loaded.uses_custom(START) and loaded.uses_custom(SoundEvent.PDF_GENERATED)
    assert settings_from_dict({"events": {"capture_started": {}}}).uses_custom(START)
