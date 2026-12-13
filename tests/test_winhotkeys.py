import queue

from bookscreenshot import winhotkeys
from bookscreenshot.hotkeys import VK, Combo, parse
from bookscreenshot.winhotkeys import (
    MOD_ALT,
    MOD_CONTROL,
    MOD_NOREPEAT,
    MOD_SHIFT,
    WM_HOTKEY,
    HotkeyListener,
)


class FakeApi:
    """Stands in for Windows: a message queue and a table of taken shortcuts."""

    def __init__(self):
        self.messages = queue.Queue()
        self.registered = {}
        self.taken = set()  # (modifiers without repeat, vk) that another program owns

    def thread_id(self):
        return 4242

    def prepare_queue(self):
        pass

    def register(self, hotkey_id, modifiers, vk):
        if (modifiers & ~MOD_NOREPEAT, vk) in self.taken:
            return winhotkeys.ERROR_HOTKEY_ALREADY_REGISTERED
        self.registered[hotkey_id] = (modifiers, vk)
        return 0

    def unregister(self, hotkey_id):
        self.registered.pop(hotkey_id, None)

    def wait_message(self):
        return self.messages.get(timeout=5)

    def post(self, thread, message):
        assert thread == 4242
        self.messages.put((message, 0))

    def press(self, hotkey_id):
        self.messages.put((WM_HOTKEY, hotkey_id))


def make_listener():
    pressed = queue.Queue()
    api = FakeApi()
    return HotkeyListener(pressed.put, api), api, pressed


def test_modifiers_become_windows_flags():
    assert winhotkeys.modifier_flags(parse("F1")) == MOD_NOREPEAT
    assert winhotkeys.modifier_flags(parse("ctrl+alt+f1")) == (
        MOD_CONTROL | MOD_ALT | MOD_NOREPEAT
    )
    assert winhotkeys.modifier_flags(parse("shift+a")) == MOD_SHIFT | MOD_NOREPEAT
    assert (MOD_ALT, MOD_CONTROL, MOD_SHIFT) == (1, 2, 4)  # the values Windows documents


def test_a_registered_shortcut_reports_each_press_with_its_action():
    listener, api, pressed = make_listener()
    try:
        assert listener.register("shot_full", parse("CTRL+ALT+F1")) is None
        assert listener.register("capture_stop", parse("F10")) is None
        assert sorted(api.registered.values()) == sorted(
            [(MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK["F1"]), (MOD_NOREPEAT, VK["F10"])]
        )
        ids = {vk: hid for hid, (_m, vk) in api.registered.items()}
        api.press(ids[VK["F10"]])
        api.press(ids[VK["F1"]])
        assert [pressed.get(timeout=3), pressed.get(timeout=3)] == ["capture_stop", "shot_full"]
        api.press(999)  # a press nobody registered is ignored
        assert pressed.empty()
    finally:
        listener.stop()


def test_a_shortcut_owned_by_another_program_is_refused_with_a_reason():
    listener, api, _pressed = make_listener()
    try:
        api.taken.add((MOD_CONTROL | MOD_ALT, VK["F3"]))
        problem = listener.register("shot_region", parse("CTRL+ALT+F3"))
        assert problem == "Another program is already using this shortcut."
        assert api.registered == {}
        assert winhotkeys.error_text(5).startswith("Windows would not accept")
    finally:
        listener.stop()


def test_changing_and_removing_shortcuts_frees_the_old_one():
    listener, api, _pressed = make_listener()
    try:
        listener.register("shot_full", parse("F8"))
        listener.register("shot_full", parse("F9"))  # the same action: the old key is released
        assert [vk for _m, vk in api.registered.values()] == [VK["F9"]]
        listener.register("shot_all", parse("F7"))
        listener.unregister("shot_full")
        assert [vk for _m, vk in api.registered.values()] == [VK["F7"]]
        listener.unregister_all()
        assert api.registered == {}
        listener.unregister("never_registered")  # harmless
    finally:
        listener.stop()


def test_stopping_releases_everything_and_ends_the_thread():
    listener, api, _pressed = make_listener()
    listener.register("shot_full", parse("F8"))
    thread = listener._thread
    listener.stop()
    assert api.registered == {} and not thread.is_alive()
    listener.stop()  # a second stop does nothing


def test_unknown_keys_are_refused_before_windows_is_asked():
    listener, api, _pressed = make_listener()
    try:
        assert "cannot be used" in listener.register("x", Combo("NOT-A-KEY"))
        assert api.registered == {}
    finally:
        listener.stop()


def test_where_there_are_no_global_shortcuts_the_listener_says_so():
    listener = winhotkeys.UnsupportedListener(lambda _a: None)
    assert listener.available is False
    assert "Windows only" in listener.register("shot_full", parse("F8"))
    listener.unregister_all()
    listener.stop()
    import sys

    if sys.platform != "win32":
        assert isinstance(
            winhotkeys.create_listener(lambda _a: None), winhotkeys.UnsupportedListener
        )
