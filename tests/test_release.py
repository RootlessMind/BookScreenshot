"""tools/make_release.py: the GitHub zip is named after the version and holds one folder."""

from __future__ import annotations

import importlib.util
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load_script():
    spec = importlib.util.spec_from_file_location("make_release", ROOT / "tools/make_release.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fake_build(dist: Path, stem: str) -> None:
    folder = dist / stem
    (folder / "_internal" / "sounds").mkdir(parents=True)
    (folder / f"{stem}.exe").write_bytes(b"exe")
    (folder / "_internal" / "python313.dll").write_bytes(b"dll")
    (folder / "_internal" / "sounds" / "start.wav").write_bytes(b"wav")


def test_zip_is_named_after_the_version_and_holds_one_folder_of_the_same_name(tmp_path):
    release = load_script()
    import bookscreenshot

    stem = bookscreenshot.executable_stem()
    assert bookscreenshot.__version__ in stem
    fake_build(tmp_path, stem)
    target = release.make_zip(tmp_path, stem)
    assert target.name == f"{stem}.zip"
    with zipfile.ZipFile(target) as archive:
        names = archive.namelist()
    assert {name.split("/")[0] for name in names} == {stem}  # nothing at the root
    assert f"{stem}/{stem}.exe" in names and f"{stem}/_internal/sounds/start.wav" in names


def test_files_made_by_running_the_program_are_left_out(tmp_path):
    release = load_script()
    fake_build(tmp_path, "App-1")
    for name in ("config", "logs", "Captures"):
        (tmp_path / "App-1" / name).mkdir()
        (tmp_path / "App-1" / name / "x.txt").write_text("mine")
    with zipfile.ZipFile(release.make_zip(tmp_path, "App-1")) as archive:
        assert not [n for n in archive.namelist() if n.split("/")[1] in release.RUNTIME_FOLDERS]


def test_zipping_without_a_build_says_so(tmp_path):
    release = load_script()
    with pytest.raises(SystemExit):
        release.make_zip(tmp_path, "Missing-1")


def test_the_release_date_matches_the_changelog():
    from datetime import datetime

    import bookscreenshot

    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    phase = f"-{bookscreenshot.__phase__.lower()}" if bookscreenshot.__phase__ else ""
    version = (bookscreenshot.__version__ + phase).replace("-rc", "-rc.")
    day = datetime.strptime(bookscreenshot.RELEASE_DATE, "%B %d, %Y").date().isoformat()
    assert f"## [{version}] - {day}" in changelog


def test_names_for_a_candidate_and_for_the_final_release(monkeypatch):
    import bookscreenshot

    monkeypatch.setattr(bookscreenshot, "__version__", "1.0.0")
    monkeypatch.setattr(bookscreenshot, "__phase__", "RC1")
    assert bookscreenshot.display_version() == "BookScreenshot v1.0.0 RC1"
    assert bookscreenshot.executable_stem() == "BookScreenshot-1.0.0-rc1"
    monkeypatch.setattr(bookscreenshot, "__phase__", "")  # the final release
    assert bookscreenshot.display_version() == "BookScreenshot v1.0.0"
    assert bookscreenshot.executable_stem() == "BookScreenshot-1.0.0"  # no trailing hyphen
