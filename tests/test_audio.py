import io
import json
import sys
import threading
import time
import urllib.error
import zipfile
from pathlib import Path

import pytest

from bookscreenshot.audio import installer
from bookscreenshot.audio.backend import AudioFileError, Prepared
from bookscreenshot.audio.events import SoundEvent
from bookscreenshot.audio.library import SoundLibrary
from bookscreenshot.audio.manager import AudioManager
from bookscreenshot.audio.optional import OptionalAudioSupport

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


def make_library(dirs, extra=False):
    default, custom = dirs
    return SoundLibrary(default, custom, extra_formats_available=lambda: extra)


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
    assert not result.from_custom and result.needs_support == []


def test_mp3_needs_support_when_extra_formats_missing(dirs):
    library = make_library(dirs, extra=False)
    touch(dirs[1] / "capture_started" / "song.mp3")
    touch(dirs[1] / "capture_started" / "ding.wav")
    result = library.resolve(START)
    assert [p.name for p in result.files] == ["ding.wav"]  # unsupported never blocks supported
    assert [p.name for p in result.needs_support] == ["song.mp3"]
    assert START in library.scan_needing_support()


def test_only_unsupported_custom_files_fall_back_to_default(dirs):
    library = make_library(dirs, extra=False)
    touch(dirs[1] / "capture_started" / "song.flac")
    result = library.resolve(START)
    assert not result.from_custom
    assert result.files[0].name == "capture_started.wav"
    assert len(result.needs_support) == 1


def test_extra_formats_play_when_available(dirs):
    library = make_library(dirs, extra=True)
    for name in ("b.mp3", "a.flac", "c.ogg"):
        touch(dirs[1] / "capture_started" / name)
    result = library.resolve(START)
    assert [p.name for p in result.files] == ["a.flac", "b.mp3", "c.ogg"]
    assert library.scan_needing_support() == {}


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


# ---------------------------------------------------------------- installer helpers

WIN = "win_amd64"


def win_ok(tag):
    return tag == WIN


def test_wheel_compatibility_rules():
    ok = lambda name, py=(3, 13): installer.wheel_is_compatible(name, py, win_ok)  # noqa: E731
    assert ok("miniaudio-1.73-cp313-cp313-win_amd64.whl")
    assert not ok("miniaudio-1.73-cp312-cp312-win_amd64.whl")
    assert not ok("miniaudio-1.73-cp313-cp313-win32.whl")
    assert not ok("miniaudio-1.73-cp313-cp313-win_arm64.whl")
    assert not ok("miniaudio-1.73-cp313-cp313-manylinux_2_28_x86_64.whl")
    assert ok("pkg-1.0-cp39-abi3-win_amd64.whl")
    assert not ok("pkg-1.0-cp314-abi3-win_amd64.whl")
    assert ok("pkg-1.0-py3-none-any.whl")
    assert not ok("miniaudio-1.73.tar.gz")


def metadata(versions):
    return {"releases": {v: files for v, files in versions.items()}}


def wheel_info(name, version, tag="cp313-cp313-win_amd64", yanked=False):
    return {
        "filename": f"{name}-{version}-{tag}.whl",
        "packagetype": "bdist_wheel",
        "yanked": yanked,
    }


def test_pick_wheel_prefers_pinned_then_newest():
    meta = metadata(
        {
            "1.72": [wheel_info("m", "1.72")],
            "1.73": [wheel_info("m", "1.73")],
            "1.74": [wheel_info("m", "1.74")],
        }
    )
    assert installer.pick_wheel(meta, "1.73", (3, 13), win_ok)[0] == "1.73"
    assert installer.pick_wheel(meta, "9.9", (3, 13), win_ok)[0] == "1.74"
    meta["releases"]["1.73"] = [wheel_info("m", "1.73", yanked=True)]
    assert installer.pick_wheel(meta, "1.73", (3, 13), win_ok)[0] == "1.74"


def test_pick_wheel_none_available():
    meta = metadata({"1.0": [wheel_info("m", "1.0", tag="cp312-cp312-win_amd64")]})
    with pytest.raises(installer.InstallError):
        installer.pick_wheel(meta, None, (3, 13), win_ok)


# ---------------------------------------------------------------- installer end to end (fake PyPI)

import hashlib  # noqa: E402


def build_wheel(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return buffer.getvalue()


GOOD_MINIAUDIO = b"""
from types import SimpleNamespace
__version__ = "1.73"
def decode(data):
    return SimpleNamespace(nchannels=1, samples=[0] * 10)
"""
BAD_MINIAUDIO = b"def decode(data):\n    raise RuntimeError('broken cffi')\n"


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakePyPI:
    def __init__(self, miniaudio_files, cffi_files=None, host="https://files.pythonhosted.org/p/"):
        self.blobs = {}
        self.json = {}
        self.fail = None
        for name, files in (
            ("miniaudio", miniaudio_files),
            ("cffi", cffi_files or {"cffi/__init__.py": b""}),
        ):
            data = build_wheel(files)
            filename = f"{name}-1.73-cp313-cp313-win_amd64.whl"
            url = f"{host}{filename}"
            self.blobs[url] = data
            self.json[f"https://pypi.org/pypi/{name}/json"] = {
                "releases": {
                    "1.73": [
                        {
                            "filename": filename,
                            "packagetype": "bdist_wheel",
                            "yanked": False,
                            "url": url,
                            "size": len(data),
                            "digests": {"sha256": hashlib.sha256(data).hexdigest()},
                        }
                    ]
                }
            }

    def __call__(self, url, timeout=None):
        if self.fail:
            raise self.fail
        if url in self.json:
            return FakeResponse(json.dumps(self.json[url]).encode())
        return FakeResponse(self.blobs[url])


@pytest.fixture
def isolated_imports():
    before_path = list(sys.path)
    yield
    sys.path[:] = before_path
    sys.modules.pop("miniaudio", None)


def run_install(tmp_path, pypi, **kw):
    support = OptionalAudioSupport(tmp_path / "Modules" / "site-packages")
    messages = []
    result = installer.install_optional_audio(
        support,
        lambda m, f: messages.append((m, f)),
        opener=pypi,
        python=(3, 13),
        platform_ok=win_ok,
        **kw,
    )
    return support, result, messages


GOOD_FILES = {
    "miniaudio.py": GOOD_MINIAUDIO,
    "_miniaudio.pyd": b"\0",
    "miniaudio-1.73.dist-info/METADATA": b"x",
}


def test_install_success_verifies_and_enables_formats(tmp_path, isolated_imports):
    support, result, messages = run_install(tmp_path, FakePyPI(GOOD_FILES))
    assert result.ok, result.message
    assert support.available and result.version == "1.73"
    assert (support.managed_dir / "miniaudio.py").exists()
    assert str(support.managed_dir) in sys.path
    assert messages[-1][1] == 1.0
    assert not (tmp_path / "Modules" / ".staging").exists()


def test_install_hash_mismatch_is_rejected_and_nothing_remains(tmp_path, isolated_imports):
    pypi = FakePyPI(GOOD_FILES)
    for url in pypi.blobs:
        pypi.blobs[url] = pypi.blobs[url] + b"tampered"
    support, result, _ = run_install(tmp_path, pypi)
    assert not result.ok and "integrity" in result.message.lower()
    assert not (support.managed_dir / "miniaudio.py").exists()
    assert "WAV" in result.message


def test_install_rolls_back_when_self_test_fails(tmp_path, isolated_imports):
    files = dict(GOOD_FILES, **{"miniaudio.py": BAD_MINIAUDIO})
    support, result, _ = run_install(tmp_path, FakePyPI(files))
    assert not result.ok
    assert not (support.managed_dir / "miniaudio.py").exists()
    assert not support.available


def test_install_network_failure_is_friendly(tmp_path, isolated_imports):
    pypi = FakePyPI(GOOD_FILES)
    pypi.fail = urllib.error.URLError("no route to host")
    support, result, _ = run_install(tmp_path, pypi)
    assert not result.ok and "PyPI" in result.message
    assert not support.available


def test_install_refuses_unexpected_download_host(tmp_path, isolated_imports):
    support, result, _ = run_install(tmp_path, FakePyPI(GOOD_FILES, host="https://evil.example/"))
    assert not result.ok and "unexpected address" in result.message
    assert not (support.managed_dir / "miniaudio.py").exists()


def test_install_rejects_path_traversal_in_wheel(tmp_path, isolated_imports):
    files = dict(GOOD_FILES, **{"../../escaped.txt": b"boom"})
    support, result, _ = run_install(tmp_path, FakePyPI(files))
    assert not result.ok and "unsafe" in result.message.lower()
    assert not (tmp_path / "escaped.txt").exists()
    assert not (tmp_path.parent / "escaped.txt").exists()


def test_manual_instructions_mention_exact_folder_and_commands(tmp_path):
    managed = tmp_path / "Modules" / "site-packages"
    text = installer.manual_instructions(managed, frozen=True)
    assert "python -m pip install miniaudio" in text
    assert f'--target "{managed}"' in text
    assert "pypi.org/project/miniaudio" in text
    assert "Settings" in text


def test_check_reports_missing_package_without_raising(tmp_path, isolated_imports):
    sys.modules.pop("miniaudio", None)
    support = OptionalAudioSupport(tmp_path / "nothing-here")
    status = support.check(force=True)
    if not status.available:  # (unless the dev machine has miniaudio installed globally)
        assert status.error
