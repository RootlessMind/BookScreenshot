"""The Output card's Expand / Collapse button, and the window being drawn before it shows."""

from __future__ import annotations

import sys
import tkinter as tk
import types
from unittest import mock

import pytest

from bookscreenshot import i18n
from bookscreenshot.gui import theme as t
from bookscreenshot.gui.widgets import ChevronButton, Fonts, PillButton, Themer


@pytest.fixture
def window():
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    yield root
    root.destroy()


def make_button(root, text="Collapse", up=True, command=lambda: None):
    button = ChevronButton(
        root, Themer(t.PALETTES["light"]), 1.0, text, command, up=up, font=Fonts(root).base
    )
    button.pack()
    root.update()
    return button


def chevron_points(button):
    lines = [i for i in button.find_all() if button.type(i) == "line"]
    assert len(lines) == 1
    return button.coords(lines[0])


def test_the_chevron_button_is_wider_than_a_plain_one_and_runs_its_command(window):
    calls = []
    button = make_button(window, command=lambda: calls.append(1))
    plain = PillButton(window, Themer(t.PALETTES["light"]), 1.0, "Collapse", lambda: None)
    assert button.winfo_reqwidth() > plain.winfo_reqwidth()
    button._invoke()
    assert calls == [1]


def test_the_chevron_points_up_to_collapse_and_down_to_expand(window):
    up = chevron_points(make_button(window, up=True))
    down = chevron_points(make_button(window, "Expand", up=False))
    assert up[3] < up[1]  # the tip is above the ends
    assert down[3] > down[1]  # the tip is below the ends


def test_the_chevron_comes_first_in_either_direction(window):
    button = make_button(window)
    assert chevron_points(button)[0] < button.winfo_width() / 2  # left of the label
    i18n.set_language("fa")
    try:
        button = make_button(window)
        assert chevron_points(button)[0] > button.winfo_width() / 2  # right of the label
    finally:
        i18n.set_language("en")


def make_app():
    if sys.platform != "win32":  # the app module imports Windows-only helpers
        fake = types.ModuleType("msvcrt")
        fake.kbhit = lambda: False
        fake.getwch = lambda: "\r"
        sys.modules.setdefault("msvcrt", fake)
        import ctypes

        ctypes.windll = mock.MagicMock()
    from bookscreenshot.gui.app import App

    try:
        app = App(None)
    except tk.TclError:
        pytest.skip("no display")
    app.shortcuts.listener = mock.MagicMock()
    return app


def test_the_window_is_drawn_before_it_is_shown_and_the_button_is_centered():
    app = make_app()
    try:
        shown = app.output_collapse if app.output_open else app.output_expand
        # nothing has run since the window was built: it must already be drawn, or a language
        # change would show empty boxes that fill in a moment later
        assert shown.find_all()
        assert app.root.winfo_ismapped()
        head = shown.master
        app.root.update()
        middle = shown.winfo_x() + shown.winfo_width() / 2
        assert abs(middle - head.winfo_width() / 2) <= 1
        was_open = app.output_open
        app.set_output_open(not was_open)
        other = app.output_collapse if app.output_open else app.output_expand
        assert other is not shown and other.winfo_manager() == "place"
        assert shown.winfo_manager() == ""  # only one button at a time
        app.set_output_open(was_open)
    finally:
        app._destroy_for_reload()


def test_expanding_makes_room_first_so_no_scroll_bar_flashes_in():
    from bookscreenshot.gui.widgets import ScrollFrame

    app = make_app()
    bars: list[bool] = []
    real = ScrollFrame._refresh

    def spy(self):
        before = self._bar_visible
        real(self)
        if self._bar_visible != before:
            bars.append(self._bar_visible)

    try:
        app.root.update()
        app.set_output_open(False)
        app.root.update()
        small = app.root.winfo_height()
        with mock.patch.object(ScrollFrame, "_refresh", spy):
            app.set_output_open(True)
            app.root.update()
        assert bars == []  # the bar never came and went
        big = app.root.winfo_height()
        assert big > small  # the window grew by what the card needs
        for _ in range(3):  # and going back and forth does not drift
            app.set_output_open(False)
            app.root.update()
            shut = app.root.winfo_height()
            app.set_output_open(True)
            app.root.update()
            assert app.root.winfo_height() == big
        assert shut < big
    finally:
        app._destroy_for_reload()
