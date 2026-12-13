import json
import sys

import pytest

from bookscreenshot import settings_transfer as st
from bookscreenshot.config_manager import ConfigManager
from bookscreenshot.paths import AppPaths


def make_config(tmp_path):
    config, logs = tmp_path / "config", tmp_path / "logs"
    paths = AppPaths(
        base=tmp_path, config=config, logs=logs, captures=tmp_path / "Captures",
        sessions=tmp_path / "sessions", modules=tmp_path / "Modules",
        settings_file=config / "settings.json", shortcuts_file=config / "shortcuts.json",
        profiles_file=config / "profiles.json", log_file=logs / "BookScreenshot.log",
    )  # fmt: skip
    return ConfigManager(paths)


def test_everything_survives_an_export_and_an_import(tmp_path):
    source = make_config(tmp_path / "old")
    settings = source.load_settings()
    settings.update(theme="dark", keep_awake=False, shot_folder="D:/Shots", note="Persian: کتاب")
    source.save_settings(settings)
    source.save_custom_profiles([{"name": "My reader", "crop": [0, 0, 100, 100]}])
    shortcuts = source.load_shortcuts()
    shortcuts["shortcuts"]["shot_full"]["combination"] = "F8"
    source.save_shortcuts(shortcuts)

    file = tmp_path / "export.json"
    st.write_export(file, st.build_export(source, "BookScreenshot v1"))
    assert json.loads(file.read_text(encoding="utf-8"))["marker"] == st.MARKER
    assert "کتاب" in file.read_text(encoding="utf-8")  # readable, not \u-escaped

    data, problem = st.read_import(file)
    assert problem == "" and data["program"] == "BookScreenshot v1"
    assert st.describe(data) == ["settings", "1 custom profile", "shortcuts"]

    target = make_config(tmp_path / "new")
    st.apply_import(target, data)
    assert target.load_settings()["theme"] == "dark"
    assert target.load_settings()["keep_awake"] is False
    assert target.load_settings()["note"] == "Persian: کتاب"
    assert target.load_custom_profiles() == [{"name": "My reader", "crop": [0, 0, 100, 100]}]
    assert target.load_shortcuts()["shortcuts"]["shot_full"]["combination"] == "F8"


def test_importing_keeps_a_copy_of_what_it_replaces(tmp_path):
    config = make_config(tmp_path)
    settings = config.load_settings()
    settings["theme"] = "light"
    config.save_settings(settings)
    data = {"settings": {"theme": "dark"}}
    backup = st.apply_import(config, data)
    assert backup is not None and backup.parent.name == "backups"
    assert json.loads((backup / "settings.json").read_text(encoding="utf-8"))["theme"] == "light"
    assert config.load_settings()["theme"] == "dark"
    assert config.load_custom_profiles() == []  # sections not in the file are left alone


@pytest.mark.parametrize(
    ("content", "words"),
    [
        (None, "could not be found"),
        ("not json at all", "not valid JSON"),
        ('["a list"]', "not a BookScreenshot settings file"),
        ('{"marker": "something else", "format": 1}', "not a BookScreenshot settings file"),
        (json.dumps({"marker": st.MARKER, "format": 99, "settings": {}}), "newer version"),
        (json.dumps({"marker": st.MARKER, "settings": {}}), "no readable version"),
        (json.dumps({"marker": st.MARKER, "format": True, "settings": {}}), "no readable version"),
        (json.dumps({"marker": st.MARKER, "format": 1, "settings": "x"}), "contains no settings"),
    ],
)
def test_a_bad_file_is_refused_with_a_reason(tmp_path, content, words):
    path = tmp_path / "bad.json"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    data, problem = st.read_import(path)
    assert data is None and words in problem


def test_only_well_formed_sections_are_used(tmp_path):
    path = tmp_path / "partial.json"
    path.write_text(
        json.dumps(
            {
                "marker": st.MARKER, "format": 1, "settings": {"theme": "dark"},
                "shortcuts": ["wrong type"], "custom_profiles": [{"name": "ok"}, "junk", 5],
            }
        ),
        encoding="utf-8",
    )
    data, problem = st.read_import(path)
    assert problem == "" and "shortcuts" not in data
    assert data["custom_profiles"] == [{"name": "ok"}]
    assert st.describe(data) == ["settings", "1 custom profile"]


def test_the_restart_command_starts_the_program_the_way_it_was_started(monkeypatch):
    monkeypatch.setattr(sys, "orig_argv", ["python", "-m", "bookscreenshot"], raising=False)
    assert st.restart_command() == ["python", "-m", "bookscreenshot"]
    monkeypatch.delattr(sys, "orig_argv")
    assert st.restart_command()[0] == sys.executable


def test_a_restarted_exe_unpacks_its_own_copy(monkeypatch):
    monkeypatch.setenv("KEPT", "yes")
    env = st.restart_environment()
    assert env["PYINSTALLER_RESET_ENVIRONMENT"] == "1" and env["KEPT"] == "yes"


def test_a_packaged_program_restarts_its_own_exe(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "argv", ["old name", "--flag"])
    assert st.restart_command() == [sys.executable, "--flag"]
