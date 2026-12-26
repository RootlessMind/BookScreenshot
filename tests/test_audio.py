import threading
import time
from pathlib import Path

import pytest

from bookscreenshot.audio.backend import AudioFileError, Prepared
from bookscreenshot.audio.events import SoundEvent
from bookscreenshot.audio.library import SoundLibrary
from bookscreenshot.audio.manager import AudioManager

START = SoundEvent.CAPTURE_STARTED
PAUSE = SoundEvent.CAPTURE_PAUSED


def touch(path: Path, data: bytes = b"x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


@pytest.fixture
def dirs(tmp_path):
    default = tmp_path / "default"
    for event in SoundEvent:
        touch(default / f"{event.value}.wav")
    return default, tmp_path / "user_custom"


def make_library(dirs):
    default, custom = dirs
    return SoundLibrary(default, custom)


# ---------------------------------------------------------------- library


def test_user_folders_created_for_every_event(dirs):
    library = make_library(dirs)
    library.ensure_user_dirs()
    created = {p.name for p in dirs[1].iterdir()}
    assert created == {e.value for e in SoundEvent}
    assert dirs[1].name == "user_custom"


def test_default_used_when_custom_missing_or_empty(dirs):
    library = make_library(dirs)
    assert [p.name for p in library.resolve(START).files] == ["capture_started.wav"]
    library.ensure_user_dirs()
    result = library.resolve(START)
    assert not result.from_custom
    assert [p.name for p in result.files] == ["capture_started.wav"]


def test_custom_replaces_default_never_mixes(dirs):
    library = make_library(dirs)
    touch(dirs[1] / "capture_started" / "mine.wav")
    result = library.resolve(START)
    assert result.from_custom
    assert [p.name for p in result.files] == ["mine.wav"]
    # other events are untouched
    assert library.resolve(PAUSE).files[0].name == "capture_paused.wav"


def test_custom_files_sorted_alphabetically_case_insensitive(dirs):
    library = make_library(dirs)
    for name in ("third.wav", "Alpha.wav", "second.wav", "beta.WAV"):
        touch(dirs[1] / "capture_started" / name)
    names = [p.name for p in library.resolve(START).files]
    assert names == ["Alpha.wav", "beta.WAV", "second.wav", "third.wav"]


def test_non_audio_files_and_subfolders_are_ignored(dirs):
    library = make_library(dirs)
    folder = dirs[1] / "capture_started"
    touch(folder / "notes.txt")
    (folder / "sub").mkdir(parents=True)
    result = library.resolve(START)
    assert not result.from_custom


def test_missing_default_returns_no_files(tmp_path):
    library = SoundLibrary(tmp_path / "none", tmp_path / "c")
    assert library.resolve(START).files == []


# ---------------------------------------------------------------- manager


class FakeBackend:
    def __init__(self, durations=None, default=0.05):
        self.durations = durations or {}
        self.default = default
        self.calls = []
        self.lock = threading.Lock()
        self.bad = set()
        self.play_fails = set()
        self.prepare_gate = None  # name -> threading.Event to block prepare()
        self.prepare_started = threading.Event()

    def log(self, *entry):
        with self.lock:
            self.calls.append(entry)

    def prepare(self, path, volume=1.0):
        gate = (self.prepare_gate or {}).get(path.name)
        if gate is not None:
            self.prepare_started.set()
            gate.wait(5)
        if path.name in self.bad:
            raise AudioFileError("corrupt")
        return Prepared(str(path), self.durations.get(path.name, self.default))

    def play(self, prepared):
        name = Path(prepared.path).name
        if name in self.play_fails:
            raise RuntimeError("device error")
        self.log("play", name)

    def stop(self):
        self.log("stop")

    def close(self):
        self.log("close")

    def played(self):
        with self.lock:
            return [c[1] for c in self.calls if c[0] == "play"]


def wait_for(predicate, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end:
        if predicate():
            return True
        time.sleep(0.01)
    return False


def test_disabled_never_starts_thread_or_plays(dirs):
    backend = FakeBackend()
    manager = AudioManager(make_library(dirs), backend, enabled=lambda: False)
    manager.notify(START)
    time.sleep(0.1)
    assert backend.calls == [] and manager._thread is None


def test_plays_default_when_enabled(dirs):
    backend = FakeBackend()
    manager = AudioManager(make_library(dirs), backend, enabled=lambda: True)
    manager.notify(START)
    assert wait_for(lambda: backend.played() == ["capture_started.wav"])
    manager.shutdown()


def test_custom_files_play_sequentially_in_order_once(dirs):
    backend = FakeBackend(default=0.05)
    for name in ("c.wav", "a.wav", "b.wav"):
        touch(dirs[1] / "capture_started" / name)
    manager = AudioManager(make_library(dirs), backend, enabled=lambda: True)
    manager.notify(START)
    assert wait_for(lambda: len(backend.played()) == 3)
    time.sleep(0.3)  # no repeat, no shuffle
    assert backend.played() == ["a.wav", "b.wav", "c.wav"]
    manager.shutdown()


def test_long_custom_file_is_allowed_to_finish(dirs):
    backend = FakeBackend(durations={"long.wav": 0.4})
    touch(dirs[1] / "capture_started" / "long.wav")
    touch(dirs[1] / "capture_started" / "z_next.wav")
    manager = AudioManager(make_library(dirs), backend, enabled=lambda: True)
    start = time.time()
    manager.notify(START)
    assert wait_for(lambda: backend.played() == ["long.wav", "z_next.wav"])
    assert time.time() - start >= 0.4  # the second file waited for the first to end
    manager.shutdown()


def test_new_event_interrupts_and_discards_remaining_files(dirs):
    backend = FakeBackend(default=1.0)
    for name in ("1.wav", "2.wav", "3.wav"):
        touch(dirs[1] / "capture_started" / name)
    manager = AudioManager(make_library(dirs), backend, enabled=lambda: True)
    manager.notify(START)
    assert wait_for(lambda: backend.played() == ["1.wav"])
    started = time.time()
    manager.notify(PAUSE)
    assert wait_for(lambda: "capture_paused.wav" in backend.played())
    assert time.time() - started < 0.5  # did not wait for 1.wav to finish
    time.sleep(0.2)
    assert backend.played() == ["1.wav", "capture_paused.wav"]  # 2.wav / 3.wav discarded
    assert ("stop",) in backend.calls
    manager.shutdown()


def test_event_arriving_while_decoding_prevents_stale_playback(dirs):
    backend = FakeBackend()
    touch(dirs[1] / "capture_started" / "slow.wav")
    gate = threading.Event()
    backend.prepare_gate = {"slow.wav": gate}
    manager = AudioManager(make_library(dirs), backend, enabled=lambda: True)
    manager.notify(START)
    assert backend.prepare_started.wait(2)
    manager.notify(PAUSE)  # interrupts while "slow.wav" is still being prepared
    gate.set()
    assert wait_for(lambda: "capture_paused.wav" in backend.played())
    time.sleep(0.2)
    assert "slow.wav" not in backend.played()
    manager.shutdown()


def test_corrupt_file_is_skipped_and_sequence_continues(dirs):
    backend = FakeBackend()
    backend.bad.add("a.wav")
    touch(dirs[1] / "capture_started" / "a.wav")
    touch(dirs[1] / "capture_started" / "b.wav")
    manager = AudioManager(make_library(dirs), backend, enabled=lambda: True)
    manager.notify(START)
    assert wait_for(lambda: backend.played() == ["b.wav"])
    manager.notify(PAUSE)  # manager still healthy afterward
    assert wait_for(lambda: "capture_paused.wav" in backend.played())
    manager.shutdown()


def test_backend_play_error_does_not_crash(dirs):
    backend = FakeBackend()
    backend.play_fails.add("capture_started.wav")
    manager = AudioManager(make_library(dirs), backend, enabled=lambda: True)
    manager.notify(START)
    time.sleep(0.15)
    manager.notify(PAUSE)
    assert wait_for(lambda: "capture_paused.wav" in backend.played())
    manager.shutdown()


def test_enabled_callback_error_never_raises(dirs):
    def boom():
        raise RuntimeError("settings unreadable")

    manager = AudioManager(make_library(dirs), FakeBackend(), enabled=boom)
    manager.notify(START)  # must not raise


def test_missing_default_is_harmless(tmp_path):
    backend = FakeBackend()
    manager = AudioManager(SoundLibrary(tmp_path / "x", tmp_path / "y"), backend, lambda: True)
    manager.notify(START)
    time.sleep(0.1)
    assert backend.played() == []
    manager.shutdown()


def test_stop_and_shutdown(dirs):
    backend = FakeBackend(default=1.0)
    manager = AudioManager(make_library(dirs), backend, enabled=lambda: True)
    manager.notify(START)
    assert wait_for(lambda: backend.played())
    manager.stop()
    assert ("stop",) in backend.calls
    manager.shutdown()
    manager.notify(START)  # ignored after shutdown
    time.sleep(0.1)
    assert backend.played() == ["capture_started.wav"]
