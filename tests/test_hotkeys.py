import pytest

from bookscreenshot import hotkeys
from bookscreenshot.config_manager import ConfigManager
from bookscreenshot.hotkeys import Combo, Shortcuts, parse, problem
from bookscreenshot.paths import AppPaths


def test_combinations_are_written_and_read_the_same_way():
    combo = parse("ctrl + alt + f1")
    assert combo == Combo("F1", frozenset({"CTRL", "ALT"}))
    assert str(combo) == "CTRL+ALT+F1" and combo.display == "Ctrl + Alt + F1"
    assert str(parse("SHIFT+CTRL+A")) == "CTRL+SHIFT+A"  # always in the same order
    assert parse("PrintScreen") == Combo("PRINTSCREEN") and Combo("PRINTSCREEN").display == (
        "Print Screen"
    )
    assert str(parse("ctrl+numpadadd")) == "CTRL+NUMPADADD"
    assert parse("ctrl+numpadadd").display == "Ctrl + Numpad +"


@pytest.mark.parametrize("text", ["", "ctrl+", "ctrl+alt", "win+a", "ctrl+nokey", "a+b", "+", None])
def test_unusable_text_is_not_a_shortcut(text):
    assert parse(text) is None


def test_one_key_is_allowed_only_where_it_cannot_break_typing():
    for key in ("F1", "F9", "F24", "PRINTSCREEN", "PAUSE", "SCROLLLOCK"):
        assert problem(Combo(key)) is None
    for key in ("A", "5", "SPACE", "ENTER", "ESC", "LEFT", "DELETE", "HOME", "NUMPAD1", "TAB"):
        assert "on its own" in problem(Combo(key))  # needs Ctrl, Alt or Shift
        assert problem(Combo(key, frozenset({"CTRL"}))) is None
    assert problem(Combo("NOTAKEY")) is not None


def test_windows_key_codes_follow_the_standard_table():
    assert hotkeys.VK["A"] == 0x41 and hotkeys.VK["Z"] == 0x5A and hotkeys.VK["0"] == 0x30
    assert hotkeys.VK["F1"] == 0x70 and hotkeys.VK["F12"] == 0x7B and hotkeys.VK["F24"] == 0x87
    assert hotkeys.VK["PRINTSCREEN"] == 0x2C and hotkeys.VK["NUMPAD0"] == 0x60
    assert hotkeys.VK_NAMES[0x70] == "F1"
    assert len(set(hotkeys.VK.values())) == len(hotkeys.VK)  # no two keys share a code


def test_pressed_keys_are_recognized_whatever_the_keyboard_layout():
    # Windows: the key code decides, so a Persian layout (keysym is a Persian letter) still
    # gives the physical key
    persian_a = hotkeys.combo_from_event(0x41, "Arabic_sheen", 0x4 | 0x20000, windows=True)
    assert persian_a == Combo("A", frozenset({"CTRL", "ALT"}))
    assert hotkeys.combo_from_event(0x7A, "F11", 0, windows=True) == Combo("F11")
    assert hotkeys.combo_from_event(0x2C, "Print", 0x1, windows=True) == Combo(
        "PRINTSCREEN", frozenset({"SHIFT"})
    )
    # elsewhere the key name decides
    assert hotkeys.combo_from_event(0, "F5", 0x4, windows=False) == Combo("F5", frozenset({"CTRL"}))
    assert hotkeys.combo_from_event(0, "a", 0x8, windows=False) == Combo("A", frozenset({"ALT"}))
    assert hotkeys.combo_from_event(0, "Prior", 0, windows=False) == Combo("PAGEUP")
    assert hotkeys.combo_from_event(0, "KP_7", 0, windows=False) == Combo("NUMPAD7")
    # a modifier on its own is not a shortcut yet
    for keysym in ("Control_L", "Shift_R", "Alt_L"):
        assert hotkeys.combo_from_event(0x11, keysym, 0, windows=True) is None


def test_every_action_has_a_valid_default_and_no_two_share_one():
    assert len(hotkeys.ACTIONS) == 9 and {a.id for a in hotkeys.ACTIONS} >= {
        "shot_full", "shot_all", "shot_region", "shot_window", "shot_content", "shot_last",
        "shot_delayed", "capture_start", "capture_stop",
    }
    seen = set()
    for action in hotkeys.ACTIONS:
        combo = parse(action.default)
        assert combo is not None and problem(combo) is None, action.id
        assert str(combo) not in seen
        seen.add(str(combo))
    assert hotkeys.ACTION_BY_ID["shot_region"].mode.value == "region"
    assert hotkeys.ACTION_BY_ID["capture_start"].mode is None
    # no default is Ctrl+Shift+2 (Persian half-space) or a letter/digit with Ctrl+Alt (AltGr)
    assert all(a.default.startswith("CTRL+ALT+F") for a in hotkeys.ACTIONS)


@pytest.fixture
def shortcuts(tmp_path):
    config, logs = tmp_path / "config", tmp_path / "logs"
    paths = AppPaths(
        base=tmp_path, config=config, logs=logs, captures=tmp_path / "Captures",
        sessions=tmp_path / "sessions", modules=tmp_path / "Modules",
        settings_file=config / "settings.json", shortcuts_file=config / "shortcuts.json",
        profiles_file=config / "profiles.json", log_file=logs / "BookScreenshot.log",
    )  # fmt: skip
    return Shortcuts(ConfigManager(paths)), paths


def test_shortcuts_start_with_the_defaults_and_are_saved_when_changed(shortcuts):
    model, paths = shortcuts
    assert model.master_enabled() is True
    assert model.get("shot_region") == parse("CTRL+ALT+F3")
    model.set("shot_region", parse("F8"))
    model.set("shot_full", None)  # switched off
    assert model.get("shot_region") == Combo("F8") and model.get("shot_full") is None
    again = Shortcuts(ConfigManager(paths))  # read back from the file
    assert again.get("shot_region") == Combo("F8") and again.get("shot_full") is None
    again.reset("shot_full")
    assert again.get("shot_full") == parse("CTRL+ALT+F1")
    again.set_master_enabled(False)
    assert Shortcuts(ConfigManager(paths)).master_enabled() is False
    again.reset_all()
    assert again.get("shot_region") == parse("CTRL+ALT+F3")


def test_a_combination_used_twice_is_found(shortcuts):
    model, _paths = shortcuts
    other = model.taken_by(parse("CTRL+ALT+F3"))
    assert other is not None and other.id == "shot_region"
    assert model.taken_by(parse("CTRL+ALT+F3"), except_action="shot_region") is None
    assert model.taken_by(parse("F8")) is None


def test_broken_entries_in_the_file_are_ignored(shortcuts):
    model, _paths = shortcuts
    model._entries()["shot_full"] = {"enabled": True, "combination": "A"}  # a bare letter
    model._entries()["shot_all"] = {"enabled": True, "combination": "ctrl+nonsense"}
    model._entries()["shot_region"] = "garbage"
    assert model.get("shot_full") is None and model.get("shot_all") is None
    assert model.get("shot_region") is None and model.get("no_such_action") is None
