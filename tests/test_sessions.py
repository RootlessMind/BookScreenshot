import json
from pathlib import Path

import pytest

from bookscreenshot import sessions as ss

PROFILE = {"name": "P", "crop": [0, 0, 100, 100], "turn": [1, 1], "activate": [2, 2]}


@pytest.fixture
def store(tmp_path):
    return ss.SessionStore(tmp_path / "sessions")


def new(store, tmp_path, total=10, fmt="JPEG", name="Book"):
    return store.create(name, str(tmp_path / "cap"), total, fmt, PROFILE, {"delay_ms": 300})


def test_create_writes_a_readable_file(store, tmp_path):
    record = new(store, tmp_path)
    loaded = store.load(record.id)
    assert loaded == record and loaded.status == ss.IN_PROGRESS and loaded.captured == 0
    assert loaded.profile["name"] == "P" and loaded.settings == {"delay_ms": 300}


def test_progress_and_finish_are_persisted(store, tmp_path):
    record = new(store, tmp_path)
    store.update_progress(record, 4)
    assert store.load(record.id).captured == 4
    store.finish(record, ss.CANCELLED)
    again = store.load(record.id)
    assert again.status == ss.CANCELLED and again.resumable and again.remaining == 6
    store.finish(record, ss.FAILED, "boom")
    assert store.load(record.id).last_error == "boom"


def test_only_unfinished_sessions_are_listed_newest_first(store, tmp_path):
    a = new(store, tmp_path, name="A")
    b = new(store, tmp_path, name="B")
    done = new(store, tmp_path, name="Done")
    store.update_progress(a, 3)
    store.update_progress(b, 5)
    store.update_progress(done, 10)
    store.finish(done, ss.COMPLETED)
    full = new(store, tmp_path, name="Full")
    store.update_progress(full, 10)
    store.finish(full, ss.CANCELLED)  # nothing left to capture: not resumable
    names = [r.name for r in store.list()]
    assert names == ["B", "A"] and len(store.list(unfinished_only=False)) == 4


def test_in_progress_means_interrupted(store, tmp_path):
    record = new(store, tmp_path)
    store.update_progress(record, 2)
    assert store.load(record.id).interrupted
    store.finish(record, ss.CANCELLED)
    assert not store.load(record.id).interrupted


def test_corrupt_and_foreign_files_are_ignored(store, tmp_path):
    record = new(store, tmp_path)
    (store.directory / "broken.json").write_text("{ not json", "utf-8")
    (store.directory / "other.json").write_text(json.dumps({"hello": "world"}), "utf-8")
    (store.directory / "notes.txt").write_text("x", "utf-8")
    assert [r.id for r in store.list(unfinished_only=False)] == [record.id]
    assert store.load("broken") is None and store.load("missing") is None


def test_unknown_fields_are_tolerated(store, tmp_path):
    record = new(store, tmp_path)
    path = store.directory / f"{record.id}.json"
    data = json.loads(path.read_text("utf-8"))
    data["future_field"] = 123
    path.write_text(json.dumps(data), "utf-8")
    assert store.load(record.id).id == record.id


def test_delete_removes_only_the_record(store, tmp_path):
    (tmp_path / "cap").mkdir()
    shot = tmp_path / "cap" / "page_0001.jpg"
    shot.write_bytes(b"x")
    record = new(store, tmp_path)
    store.delete(record.id)
    store.delete(record.id)  # second delete is harmless
    assert store.load(record.id) is None and shot.exists()


def test_writes_are_atomic_no_temp_files_left(store, tmp_path):
    record = new(store, tmp_path)
    for i in range(5):
        store.update_progress(record, i)
    assert sorted(p.suffix for p in store.directory.iterdir()) == [".json"]


def test_scan_images_and_next_page(tmp_path):
    folder = tmp_path / "cap"
    folder.mkdir()
    for name in (
        "page_0001.jpg",
        "page_0002.jpg",
        "page_0004.jpg",
        "page_0003.png",
        "notes.txt",
        "page_x.jpg",
    ):
        (folder / name).write_bytes(b"x")
    images = ss.scan_session_images(folder, ".jpg")
    assert [Path(p).name for p in images] == [
        "page_0001.jpg",
        "page_0002.jpg",
        "page_0004.jpg",
    ]
    assert ss.next_page_number(images) == 5  # continues after the highest page, even with a gap
    assert ss.next_page_number([]) == 1
    assert ss.scan_session_images(tmp_path / "nope", ".jpg") == []


def test_check_resumable_messages(store, tmp_path):
    record = new(store, tmp_path, total=3)
    assert "no longer exists" in ss.check_resumable(record)[1]
    folder = tmp_path / "cap"
    folder.mkdir()
    assert "No captured pages" in ss.check_resumable(record)[1]
    (folder / "page_0001.jpg").write_bytes(b"x")
    images, problem = ss.check_resumable(record)
    assert problem == "" and len(images) == 1
    for n in (2, 3):
        (folder / f"page_{n:04d}.jpg").write_bytes(b"x")
    assert ss.check_resumable(record)[1] == ""  # all pages present: still allowed (restart/extend)
