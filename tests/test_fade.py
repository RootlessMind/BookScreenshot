"""The transparent theme fade (gui/fade.py), driven by a fake clock and fake windows."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest  # noqa: E402

from bookscreenshot.gui import fade as fade_mod  # noqa: E402


class Clock:
    """Runs scheduled callbacks in time order; a timer only fires on `grain` boundaries."""

    def __init__(self, grain: float = 0.0156):
        self.now, self.grain, self.queue, self.next_id = 0.0, grain, {}, 1

    def __call__(self) -> float:
        return self.now

    def after(self, ms, fn, *args):
        due = self.now + ms / 1000
        due = -(-due // self.grain) * self.grain
        self.queue[self.next_id] = (due, fn, args)
        self.next_id += 1
        return self.next_id - 1

    def cancel(self, job):
        self.queue.pop(job, None)

    def run(self, until=None, hook=None):
        steps = 0
        while self.queue:
            job = min(self.queue, key=lambda j: self.queue[j][0])
            due, fn, args = self.queue.pop(job)
            if until is not None and due > until:
                self.queue[job] = (due, fn, args)
                self.now = until
                return
            self.now = due
            fn(*args)
            steps += 1
            if hook:
                hook(steps)


class Win:
    def __init__(self, clock=None, viewable=True, bad=False):
        self.clock, self.alpha, self.history = clock, 1.0, []
        self.kids, self.viewable, self.bad = [], viewable, bad

    def attributes(self, name, value):
        if self.bad:
            raise RuntimeError("no alpha here")
        self.alpha = value
        self.history.append(value)

    def winfo_toplevel(self):
        return self

    def winfo_viewable(self):
        return self.viewable

    def winfo_children(self):
        return self.kids

    def after(self, ms, fn, *args):
        return self.clock.after(ms, fn, *args)

    def after_cancel(self, job):
        self.clock.cancel(job)


class Plain(Win):
    """A button inside a window: not a Toplevel."""

    def winfo_toplevel(self):
        return None


def make(grain=0.0156):
    clock = Clock(grain)
    root = Win(clock)
    return clock, root, fade_mod.WindowFader(root, clock)


def biggest_jump(values):
    return max(abs(a - b) for a, b in zip(values, values[1:], strict=False))


def test_fades_down_swaps_once_at_the_faintest_and_returns_to_fully_visible():
    clock, root, fader = make()
    seen = []
    fader.fade(1.5, lambda: seen.append(root.alpha))
    clock.run()
    assert seen == [pytest.approx(fade_mod.LOW)]
    assert root.alpha == 1.0 and fader.level == 1.0
    assert min(root.history) == pytest.approx(fade_mod.LOW)


@pytest.mark.parametrize("seconds", [0.5, 1.5, 5.0])
def test_lasts_what_the_setting_says_even_with_a_coarse_timer(seconds):
    clock, _, fader = make(grain=0.0156)
    fader.fade(seconds, lambda: None)
    clock.run()
    assert seconds <= clock.now <= seconds + 0.2


def test_popups_fade_with_the_main_window_and_nested_ones_are_found():
    clock, root, fader = make()
    popup, nested, hidden = Win(clock), Win(clock), Win(clock, viewable=False)
    inner = Plain(clock)
    inner.kids = [nested]
    popup.kids = [inner]
    root.kids = [popup, hidden]
    fader.fade(1.0, lambda: None)
    clock.run()
    for window in (popup, nested, hidden):
        assert min(window.history) == pytest.approx(fade_mod.LOW)
        assert window.alpha == 1.0


def test_a_window_opened_during_the_fade_joins_it_and_ends_fully_visible():
    clock, root, fader = make()
    late = Win(clock)

    def hook(step):
        if step == 5:
            root.kids.append(late)

    fader.fade(1.0, lambda: None)
    clock.run(hook=hook)
    assert late.history and late.alpha == 1.0


def test_changing_again_while_fading_out_keeps_going_without_a_jump():
    clock, root, fader = make()
    calls = []
    fader.fade(1.5, lambda: calls.append("first"))
    clock.run(until=0.3)
    assert 0.15 < root.alpha < 1.0
    fader.fade(1.5, lambda: calls.append("second"))
    clock.run()
    assert calls == ["second"]
    assert biggest_jump(root.history) < 0.1 and root.alpha == 1.0


def test_changing_back_before_the_swap_never_swaps_and_turns_round_smoothly():
    clock, root, fader = make()
    calls = []
    fader.fade(1.5, lambda: calls.append("swap"))
    clock.run(until=0.3)
    fader.fade(1.5, None)
    clock.run()
    assert calls == [] and root.alpha == 1.0
    assert biggest_jump(root.history) < 0.1


def test_changing_while_fading_in_starts_a_new_fade_from_where_it_is():
    clock, root, fader = make()
    calls = []
    fader.fade(1.5, lambda: calls.append("one"))
    clock.run(until=1.0)
    assert calls == ["one"] and root.alpha < 1.0
    fader.fade(1.5, lambda: calls.append("two"))
    clock.run()
    assert calls == ["one", "two"] and root.alpha == 1.0
    assert biggest_jump(root.history) < 0.1


def test_an_error_in_the_swap_still_ends_fully_visible():
    clock, root, fader = make()

    def boom():
        raise RuntimeError("colors failed")

    fader.fade(1.0, boom)
    clock.run()
    assert root.alpha == 1.0 and fader.level == 1.0


def test_finish_applies_the_new_colors_now_and_stop_does_not():
    clock, root, fader = make()
    calls = []
    fader.fade(5.0, lambda: calls.append("swap"))
    clock.run(until=0.5)
    fader.finish()
    assert calls == ["swap"] and root.alpha == 1.0 and not clock.queue
    fader.fade(5.0, lambda: calls.append("again"))
    clock.run(until=0.5)
    fader.stop()
    assert calls == ["swap"] and root.alpha == 1.0 and not clock.queue


def test_not_possible_when_nothing_is_showing_or_alpha_is_unsupported():
    _, root, fader = make()
    assert fader.possible()
    root.viewable = False
    assert not fader.possible()
    root.viewable, root.bad = True, True
    assert not fader.possible()


def test_one_window_that_refuses_alpha_does_not_stop_the_others():
    clock, root, fader = make()
    root.kids = [Win(clock, bad=True)]
    fader.fade(0.5, lambda: None)
    clock.run()
    assert root.alpha == 1.0


def test_seconds_field_accepts_one_decimal_only():
    tk = pytest.importorskip("tkinter")
    from bookscreenshot.gui.widgets import seconds_only

    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    name = seconds_only(root)[0]
    texts = ["", "1", "1.", "1.5", "30", ".5", "1.55", "123", "a"]
    accepted = [t for t in texts if str(root.tk.call(name, t)) in ("1", "True", "true")]
    root.destroy()
    assert accepted == ["", "1", "1.", "1.5", "30", ".5"]
