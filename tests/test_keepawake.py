import sys

from bookscreenshot import keepawake
from bookscreenshot.keepawake import (
    ES_CONTINUOUS,
    ES_DISPLAY_REQUIRED,
    ES_SYSTEM_REQUIRED,
    KeepAwake,
)


def test_the_flags_are_the_ones_windows_documents():
    assert ES_CONTINUOUS == 0x80000000
    assert ES_SYSTEM_REQUIRED == 0x1 and ES_DISPLAY_REQUIRED == 0x2


def test_a_capture_keeps_the_system_and_the_screen_awake_and_then_lets_go():
    calls = []

    def api(flags):
        calls.append(flags)
        return True

    with KeepAwake(True, api) as awake:
        assert awake.active is True
        assert calls == [ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED]
    assert awake.active is False
    assert calls[-1] == ES_CONTINUOUS  # the normal sleep rules are back


def test_it_lets_go_even_if_the_capture_fails():
    calls = []
    try:
        with KeepAwake(True, lambda flags: calls.append(flags) or True):
            raise RuntimeError("the capture broke")
    except RuntimeError:
        pass
    assert calls[-1] == ES_CONTINUOUS


def test_when_switched_off_nothing_is_changed():
    calls = []
    with KeepAwake(False, lambda flags: calls.append(flags) or True) as awake:
        assert awake.active is False
    assert calls == []


def test_a_refusal_from_windows_does_not_stop_the_capture():
    with KeepAwake(True, lambda flags: False) as awake:
        assert awake.active is False  # it carries on, just without the protection


def test_elsewhere_the_real_call_does_nothing():
    if sys.platform != "win32":
        assert keepawake.set_state(ES_CONTINUOUS) is False
