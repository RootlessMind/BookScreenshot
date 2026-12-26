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
        name = "collapse" if app.output_open else "expand"
        head = app.free.homes[f"capture.output.{name}"].master  # the button lies in a holder
        app.root.update()
        middle = shown.winfo_rootx() - head.winfo_rootx() + shown.winfo_width() / 2
        assert abs(middle - head.winfo_width() / 2) <= 1
        was_open = app.output_open
        app.set_output_open(not was_open)
        other = app.output_collapse if app.output_open else app.output_expand
        app.root.update()
        assert other is not shown and other.winfo_ismapped()
        assert not shown.winfo_ismapped()  # only one button at a time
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


def test_the_settings_page_builds():
    app = make_app()
    try:
        app.select_tab("settings")
        app.root.update()
        assert app.pages["settings"].winfo_children()
    finally:
        app.root.destroy()


def test_hidden_tabs_leave_the_bar_but_still_open():
    app = make_app()
    kept = app.prefs.get("hidden_tabs", [])
    try:
        keys = [k for k, _t in app.TAB_ITEMS]
        for key in keys[1:]:
            assert app.set_tab_hidden(key, True)
        app.root.update()
        assert not app.set_tab_hidden("capture", True)  # the last one stays
        assert not app.tabs.winfo_ismapped()  # one tab: not a tabbed window
        assert app.cog_button.winfo_ismapped()
        app.select_tab("watermarks")  # a button or shortcut still gets there
        app.root.update()
        assert app.tabs.winfo_ismapped()
        app.select_tab("capture")
        app._toggle_settings()
        assert app.current_tab == "settings"
        app._toggle_settings()
        assert app.current_tab == "capture"
        for key in keys:
            app.set_tab_hidden(key, False)
        app.root.update()
        assert app.tabs.winfo_ismapped() and not app.cog_button.winfo_ismapped()
    finally:
        app.prefs.set("hidden_tabs", kept)
        app.root.destroy()


def test_cards_can_be_moved_hidden_and_reset():
    app = make_app()
    kept = app.prefs.get("card_layout", {})
    try:
        app.prefs.set("card_layout", {})
        app.customize("capture")
        app.root.update()
        layout = app.layouts["capture"]
        left = next(cards for cards, _p in layout.columns if len(cards) == 2)
        profile, capture = left
        layout.move(capture, -1)
        layout.toggle("preview")
        app.end_customize()
        app.root.update()
        assert capture.winfo_y() < profile.winfo_y()
        preview = next(
            c for cards, _p in layout.columns for c in cards if c.layout_key == "preview"
        )
        assert not preview.winfo_manager() and not layout.strips
        layout.reset()
        app.root.update()
        assert preview.winfo_manager() and profile.winfo_y() < capture.winfo_y()
        app.customize("settings")
        app.layouts["settings"].toggle("tabs")  # it holds the way back
        app.root.update()
        tabs = next(c for c in app.layouts["settings"].columns[0][0] if c.layout_key == "tabs")
        assert tabs.winfo_manager()
        app.select_tab("screenshot")
        assert app.customize_bar is None
    finally:
        app.prefs.set("card_layout", kept)
        app.root.destroy()


def test_cards_move_to_my_tab_and_presets_bring_layouts_back():
    keep = ("mine", "layout_presets", "hidden_tabs", "card_layout")
    app = make_app()
    kept = {k: app.prefs.get(k) for k in keep}
    try:
        app.prefs.set("mine", ["capture.preview", "screenshot.after", "settings.about"])
        app.prefs.set("layout_presets", {})
        app.prefs.set("hidden_tabs", [])
    finally:
        app.root.destroy()
    app = make_app()
    try:
        app.root.update()
        assert app.current_tab == "mine"
        assert [c.layout_key for c, in zip(app.layouts["mine"].columns[0][0])] == [
            "capture.preview", "screenshot.after", "settings.about"
        ]
        app.save_preset("Work")
        app.apply_preset(None)
        assert app.reload_state is not None and app.prefs.get("mine") == []
        assert app.presets()["Work"]["mine"][0] == "capture.preview"
    finally:
        for key, value in kept.items():
            app.prefs.set(key, value if value is not None else [] if key != "card_layout" else {})
        try:
            app.root.destroy()
        except Exception:
            pass


def test_whole_pages_move_to_my_tab():
    app = make_app()
    keys = ("mine", "hidden_tabs", "card_layout")
    kept = {k: app.prefs.get(k) for k in keys}
    pages = ["watermarks", "images", "ocr", "sessions"]
    try:
        app.prefs.set("mine", [f"{p}.page" for p in pages])
        app.prefs.set("hidden_tabs", [])
    finally:
        app.root.destroy()
    app = make_app()
    try:
        app.root.update()
        assert app.current_tab == "mine"
        assert not set(pages) & set(app.shown_tabs())
        for page in pages:
            assert app.tab_frames[page].winfo_height() > 80, page
        app.select_tab("capture")
        app.select_tab("watermarks")  # the button on the Capture card
        assert app.current_tab == "mine"
        app.customize("mine")
        app.root.update()
        assert len(app.layouts["mine"].strips) == 4
    finally:
        for key, value in kept.items():
            app.prefs.set(key, value if value is not None else [] if key != "card_layout" else {})
        app.root.destroy()


def test_single_items_can_be_hidden_moved_and_reset():
    app = make_app()
    keys = ("mine", "hidden_tabs", "card_layout")
    kept = {k: app.prefs.get(k) for k in keys}
    try:
        app.prefs.set("mine", [])
        app.prefs.set("card_layout", {})
        app.customize("capture")
        layout = app.layouts["capture"]
        keep, name = app.items["capture.output.keep"], app.items["capture.output.name"]
        layout.toggle_item(keep.name)
        layout.toggle_item(name.name)
        app.end_customize()
        app.root.update()
        assert not keep.body.winfo_manager() and keep.slot.winfo_height() <= 1
        assert not name.body.winfo_manager() and keep.strip is None
        app.customize("capture")
        layout.reset()
        app.end_customize()
        app.root.update()
        assert keep.body.winfo_ismapped() and name.body.winfo_ismapped()
        assert "items" not in app.prefs.get("card_layout")
        app.prefs.set(
            "mine", ["capture.output.pdf_name", "screenshot.options.folder", "settings.window.tray"]
        )
    finally:
        app.root.destroy()
    app = make_app()
    try:
        app.root.update()
        assert app.current_tab == "mine"
        for moved in app.prefs.get("mine"):
            item = app.items[moved]
            assert item.moved and app.on_my_tab(item.slot) and item.body.winfo_ismapped(), moved
        pdf = app.items["capture.output.pdf_name"]
        app.pdf_switch.set(False)
        app._on_pdf_toggled(False)
        app.root.update()
        assert not pdf.body.winfo_manager() and pdf.note_label.winfo_ismapped()
        app._on_pdf_toggled(True)
        app.root.update()
        assert pdf.body.winfo_ismapped() and pdf.note_label is None
        app.customize("mine")
        assert len(app.layouts["mine"].strips) == 3
    finally:
        for key, value in kept.items():
            app.prefs.set(key, value if value is not None else [] if key != "card_layout" else {})
        app.root.destroy()


def test_items_trade_places_inside_their_card_and_reset():
    app = make_app()
    kept = app.prefs.get("card_layout", {})

    def x(name):
        return app.items[name].slot.winfo_rootx()

    def y(name):
        return app.items[name].slot.winfo_rooty()

    column = ["capture.output." + k for k in ("watermark", "keep", "open", "ocr")]
    try:
        app.prefs.set("card_layout", {})
        app.customize("capture")
        app.root.update()
        layout = app.layouts["capture"]
        assert sorted(column, key=y) == column
        layout.move_item("capture.output.ocr", -1)
        layout.move_item("capture.output.ocr", -1)
        layout.move_item("capture.capture.pause", -1)
        app.end_customize()
        app.root.update()
        moved = [column[0], column[3], column[1], column[2]]
        assert sorted(column, key=y) == moved
        assert x("capture.capture.pause") < x("capture.capture.delay")
        app.pdf_switch.set(False)  # what has no use without a PDF goes, the rest stays
        app._on_pdf_toggled(False)
        app.root.update()
        assert app.items["capture.output.open"].body.winfo_ismapped()
        assert app.items["capture.output.ocr"].body.winfo_ismapped()
        app._on_pdf_toggled(True)
        app.customize("capture")
        layout.reset()
        app.end_customize()
        app.root.update()
        assert sorted(column, key=y) == column
        assert x("capture.capture.delay") < x("capture.capture.pause")
    finally:
        app.prefs.set("card_layout", kept)
        app.root.destroy()


def test_item_order_is_kept_after_a_restart_and_on_my_tab():
    app = make_app()
    keys = ("mine", "hidden_tabs", "card_layout")
    kept = {k: app.prefs.get(k) for k in keys}
    order = [
        "screenshot.options.back", "screenshot.options.monitor",
        "settings.capture.ask", "settings.capture.finish",
    ]  # fmt: skip
    try:
        app.prefs.set("mine", ["settings.capture"])  # a whole card, items and all
        app.prefs.set("hidden_tabs", [])
        app.prefs.set("card_layout", {"items": {"order": order}})
    finally:
        app.root.destroy()
    app = make_app()
    try:
        for tab, first, second in (
            ("screenshot", order[0], order[1]),
            ("mine", order[2], order[3]),
        ):
            app.select_tab(tab)
            app.root.update()
            assert app.items[first].slot.winfo_rooty() < app.items[second].slot.winfo_rooty()
    finally:
        for key, value in kept.items():
            app.prefs.set(key, value if value is not None else [] if key != "card_layout" else {})
        app.root.destroy()


def test_single_labels_and_boxes_can_be_dragged_and_reset():
    app = make_app()
    kept = app.prefs.get("card_layout", {})

    def where(key):
        widget = app.free.widgets[key]  # in its card: the Customize bar shifts the whole page
        card = app.free._card(key, "capture.capture")
        return widget.winfo_rootx() - card.winfo_rootx(), widget.winfo_rooty() - card.winfo_rooty()

    def drag(widget, dx, dy):
        x, y = widget.winfo_rootx() + 2, widget.winfo_rooty() + 2
        widget.event_generate("<ButtonPress-1>", rootx=x, rooty=y)
        widget.event_generate("<B1-Motion>", rootx=x + dx, rooty=y + dy, state=0x100)
        widget.event_generate("<ButtonRelease-1>", rootx=x + dx, rooty=y + dy)
        app.root.update()

    label, box = "capture.capture.delay.label", "capture.capture.delay.box"
    try:
        app.prefs.set("card_layout", {})
        app.select_tab("capture")
        app.customize("capture", pieces=True)
        app.root.update()
        start, other = where(label), where(box)
        drag(app.free.widgets[label], 40, 40)
        moved = where(label)
        assert moved != start
        now = where(box)  # nothing else shifts (a scroll bar may narrow the cards a little)
        assert abs(now[0] - other[0]) <= 8 and now[1] == other[1]
        app.end_customize()
        app.root.update()
        assert where(label) == moved  # Done changes nothing: it was dragged as it looks
        app.customize("capture")  # moving cards keeps what was dragged
        app.root.update()
        assert where(label)[0] != where(box)[0]
        app.customize("capture", pieces=True)
        app.root.update()
        assert where(label) == moved
        app.end_customize()
        app.root.destroy()
        app = make_app()
        app.select_tab("capture")
        app.root.update()
        assert where(label) == moved  # kept after a restart
        app.customize("capture")
        app.layouts["capture"].reset()
        app.root.update()
        assert where(label)[0] == where(box)[0]
        assert "free" not in app.prefs.get("card_layout", {})
    finally:
        app.prefs.set("card_layout", kept)
        app.root.destroy()


def test_a_piece_can_be_dragged_into_another_card():
    app = make_app()
    kept = app.prefs.get("card_layout", {})
    key = "capture.capture.turn.box"

    def card_of(name):
        return app.free._card(key, name)

    def inside(name):
        app.root.update()
        widget, card = app.free.widgets[key], card_of(name)
        x, y = widget.winfo_rootx(), widget.winfo_rooty()
        return (
            widget.winfo_ismapped()
            and card.winfo_rootx() <= x < card.winfo_rootx() + card.winfo_width()
            and card.winfo_rooty() <= y < card.winfo_rooty() + card.winfo_height()
        )

    try:
        app.prefs.set("card_layout", {})
        app.select_tab("capture")
        app.customize("capture", pieces=True)
        app.root.update()
        widget, target = app.free.widgets[key], card_of("capture.profile")
        before = target.winfo_height()
        x, y = widget.winfo_rootx() + 2, widget.winfo_rooty() + 2
        end_x = target.body.winfo_rootx() + 30
        end_y = target.body.winfo_rooty() + target.body.winfo_height() - 3  # its last line
        widget.event_generate("<ButtonPress-1>", rootx=x, rooty=y)
        widget.event_generate("<B1-Motion>", rootx=end_x, rooty=end_y, state=0x100)
        widget.event_generate("<ButtonRelease-1>", rootx=end_x, rooty=end_y)
        assert inside("capture.profile")
        assert target.winfo_height() > before  # it grew to hold its guest
        app.end_customize()
        app.root.destroy()
        app = make_app()
        app.select_tab("capture")
        assert inside("capture.profile")  # kept after a restart
        app.customize("capture")
        assert inside("capture.profile")  # moving cards: it stays where it was put
        app.end_customize()
        assert inside("capture.profile")
        app.customize("capture")
        app.layouts["capture"].toggle("capture")  # its home card hidden: the piece goes too
        app.end_customize()
        app.root.update()
        assert not app.free.widgets[key].winfo_ismapped()
        app.customize("capture")
        app.layouts["capture"].toggle("capture")
        app.layouts["capture"].toggle("profile")  # the card it sits in: back home
        app.end_customize()
        assert inside("capture.capture")
        app.customize("capture")
        app.layouts["capture"].reset()
        app.end_customize()
        assert inside("capture.capture")
        assert "free" not in app.prefs.get("card_layout", {})
    finally:
        app.prefs.set("card_layout", kept)
        app.root.destroy()


def test_every_capture_card_gives_up_pieces_and_a_dropped_one_covers_nothing():
    app = make_app()
    kept = app.prefs.get("card_layout", {})
    try:
        app.prefs.set("card_layout", {})
        app.select_tab("capture")
        app.customize("capture", pieces=True)
        app.root.update()
        for key in (
            "capture.profile.manage", "capture.preview.title", "capture.output.keep.text",
        ):  # fmt: skip
            widget = app.free.widgets[key]
            onto = app.free.widgets["capture.output.name.box"]  # right on top of another piece
            x, y = widget.winfo_rootx() + 2, widget.winfo_rooty() + 2
            to_x, to_y = onto.winfo_rootx() + 12, onto.winfo_rooty() + 6
            widget.event_generate("<ButtonPress-1>", rootx=x, rooty=y)
            widget.event_generate("<B1-Motion>", rootx=to_x, rooty=to_y, state=0x100)
            widget.event_generate("<ButtonRelease-1>", rootx=to_x, rooty=to_y)
            app.root.update()
            assert app.free.at[key][0] == "capture.output"
            left, top = widget.winfo_rootx(), widget.winfo_rooty()
            right, bottom = left + widget.winfo_width(), top + widget.winfo_height()
            for other, w in app.free.widgets.items():
                if other != key and not other.startswith("card:") and w.winfo_ismapped():
                    assert (
                        right <= w.winfo_rootx() or left >= w.winfo_rootx() + w.winfo_width()
                        or bottom <= w.winfo_rooty() or top >= w.winfo_rooty() + w.winfo_height()
                    ), (key, other)  # fmt: skip
        app.end_customize()
        app.set_output_open(False)
        app.root.update()
        card = app.free.widgets["capture.output.title"]
        guest = app.free.widgets["capture.profile.manage"]  # visiting Output: back home
        assert app.free.homes["capture.profile.manage"].winfo_rooty() == guest.winfo_rooty()
        assert card.winfo_ismapped()
        body = app.free._card("capture.profile.manage", "capture.profile").body
        assert not [f for f in app.free.fillers.values() if f.master.master.layout_key == "output"]
        assert body.winfo_ismapped()
        app.set_output_open(True)
        app.root.update()
        assert app.free.homes["capture.profile.manage"].winfo_rooty() != guest.winfo_rooty()
        app.customize("capture")
        app.layouts["capture"].reset()
        app.end_customize()
    finally:
        app.prefs.set("card_layout", kept)
        app.root.destroy()


def test_footer_and_scrollbar_can_be_moved_and_reset():
    app = make_app()
    kept = app.prefs.get("card_layout", {})

    def drag(widget, to_x, to_y):
        x, y = widget.winfo_rootx() + 2, widget.winfo_rooty() + 2
        widget.event_generate("<ButtonPress-1>", rootx=x, rooty=y)
        widget.event_generate("<B1-Motion>", rootx=to_x, rooty=to_y, state=0x100)
        widget.event_generate("<ButtonRelease-1>", rootx=to_x, rooty=to_y)
        app.root.update()

    try:
        app.prefs.set("card_layout", {})
        app.select_tab("capture")
        app.root.geometry("1000x600")
        app.root.update()
        app.customize("capture", pieces=True)
        app.root.update()
        start = app.free.widgets["capture.footer.start"]
        card = app.free._card("capture.footer.start", "capture.profile")
        drag(start, card.body.winfo_rootx() + 40, card.body.winfo_rooty() + 20)
        assert app.free.at["capture.footer.start"][0] == "capture.profile"
        assert card.winfo_rooty() <= start.winfo_rooty() < card.winfo_rooty() + card.winfo_height()
        scroller = app.free.scrollers["scrollbar"]
        assert scroller.vbar.winfo_ismapped()
        drag(scroller.vbar, scroller.winfo_rootx(), scroller.winfo_rooty() + 20)
        assert scroller.vbar.winfo_rootx() == scroller.winfo_rootx()
        assert app.prefs.get("card_layout", {})["scrollbar"] == 0.0
        app.layouts["capture"].reset()
        app.root.update()
        assert scroller.vbar.winfo_rootx() > scroller.winfo_rootx()
        assert app.prefs.get("card_layout", {}) == {}
        app.end_customize()
    finally:
        app.prefs.set("card_layout", kept)
        app.root.destroy()


def test_cards_tabs_and_title_can_be_dragged_and_reset():
    app = make_app()
    kept = app.prefs.get("card_layout", {})

    def drag(widget, dx, dy):
        x, y = widget.winfo_rootx() + 3, widget.winfo_rooty() + 3
        widget.event_generate("<ButtonPress-1>", rootx=x, rooty=y)
        widget.event_generate("<B1-Motion>", rootx=x + dx, rooty=y + dy, state=0x100)
        widget.event_generate("<ButtonRelease-1>", rootx=x + dx, rooty=y + dy)
        app.root.update()

    def at(key):
        widget = app.free.widgets[key]
        app.root.update()
        return widget.winfo_x(), widget.winfo_rootx() - app.root.winfo_rootx(), widget.winfo_rooty()

    keys = ("card:capture.preview", "header.name", "header.tab.ocr", "header.theme")
    try:
        app.prefs.set("card_layout", {})
        app.select_tab("capture")
        app.customize("capture", pieces=True)
        app.root.update()
        start = {k: at(k) for k in keys}
        card = app.free.widgets["card:capture.preview"]
        legend = app.free.widgets["capture.preview.crop.label"]
        inside = legend.winfo_rooty() - card.winfo_rooty()
        drag(card, -200, 300)
        drag(app.free.widgets["header.name"], 250, 0)
        drag(app.free.widgets["header.tab.ocr"], 100, 300)
        drag(app.free.widgets["header.theme"], -300, 60)
        for key in keys:
            assert at(key) != start[key], key
        assert legend.winfo_rooty() - card.winfo_rooty() == inside  # a card takes its pieces
        assert app.current_tab == "capture"  # dragging a tab does not open it
        drag(app.free.widgets["header.help"], -200, 400)  # over a card: still the window's
        assert app.free.at["header.help"][0] == "window."
        where = at("header.help")[1:]
        app.select_tab("screenshot")
        app.root.update()
        assert at("header.help")[1:] == where
        app.select_tab("capture")
        app.customize("capture", pieces=True)
        app.root.update()
        app.end_customize()
        moved = {k: at(k)[1] for k in keys}
        app.root.destroy()
        app = make_app()
        app.select_tab("capture")
        app.root.update()
        assert {k: at(k)[1] for k in keys} == moved  # kept after a restart
        app.customize("capture")  # arranging cards keeps them too
        app.root.update()
        app.layouts["capture"].reset()
        app.end_customize()
        app.root.update()
        assert "free" not in app.prefs.get("card_layout", {})
        for key in keys:
            assert at(key)[1] == start[key][1], key
    finally:
        app.prefs.set("card_layout", kept)
        app.root.destroy()


def test_settings_and_screenshot_pieces_can_be_dragged_without_stretching_the_card():
    app = make_app()
    kept = app.prefs.get("card_layout", {})
    try:
        app.prefs.set("card_layout", {})
        for tab, key, card_name in (
            ("settings", "settings.appearance.fade.box", "settings.appearance"),
            ("screenshot", "screenshot.options.delay.switch", "screenshot.options"),
        ):
            app.select_tab(tab)
            app.root.update()
            app.customize(tab, pieces=True)
            app.root.update()
            widget, card = app.free.widgets[key], app.free._card(key, card_name)
            before = card.winfo_height()
            x, y = widget.winfo_rootx() + 2, widget.winfo_rooty() + 2
            to_x, to_y = card.body.winfo_rootx() + 200, card.body.winfo_rooty() + 12
            widget.event_generate("<ButtonPress-1>", rootx=x, rooty=y)
            widget.event_generate("<B1-Motion>", rootx=to_x, rooty=to_y, state=0x100)
            widget.event_generate("<ButtonRelease-1>", rootx=to_x, rooty=to_y)
            app.root.update()
            assert app.free.at[key][0] == card_name
            assert card.winfo_height() < before + 120
            app.layouts[tab].reset()
            app.end_customize()
    finally:
        app.prefs.set("card_layout", kept)
        app.root.destroy()


def test_pieces_of_the_other_pages_can_be_dragged_and_reset():
    app = make_app()
    kept = app.prefs.get("card_layout", {})

    def where(key):
        widget = app.free.widgets[key]
        app.root.update()
        return widget.winfo_rootx(), widget.winfo_rooty()

    try:
        app.prefs.set("card_layout", {})
        for tab, key in (
            ("watermarks", "watermarks.list"),
            ("watermarks", "watermarks.preview.picture"), ("watermarks", "watermarks.type.label"),
            ("images", "images.title"), ("ocr", "ocr.list"), ("sessions", "sessions.title"),
        ):  # fmt: skip
            app.select_tab(tab)
            app.root.update()
            app.customize(tab)
            app.root.update()
            widget, start = app.free.widgets[key], where(key)
            size = widget.winfo_width(), widget.winfo_height()
            x, y = start[0] + 3, start[1] + 3
            widget.event_generate("<ButtonPress-1>", rootx=x, rooty=y)
            widget.event_generate("<B1-Motion>", rootx=x + 60, rooty=y + 80, state=0x100)
            widget.event_generate("<ButtonRelease-1>", rootx=x + 60, rooty=y + 80)
            assert where(key) != start, key
            assert key in app.prefs.get("card_layout", {})["free"], key
            assert abs(widget.winfo_height() - size[1]) <= 4, key  # it keeps its size
            app.free.reset(str(app.tab_frames[tab]))
            assert where(key) == start, key
            app.end_customize()
    finally:
        app.prefs.set("card_layout", kept)
        app.root.destroy()


def test_no_card_covers_its_own_pieces_after_customize():
    app = make_app()
    kept = app.prefs.get("card_layout", {})

    def covered():
        """Pieces on screen with something else drawn over their middle."""
        app.root.update()
        app.root.update()
        hidden = []
        root = app.root
        for key, widget in app.free.widgets.items():
            if key.startswith("card:") or not widget.winfo_ismapped():
                continue
            x = widget.winfo_rootx() + widget.winfo_width() // 2
            y = widget.winfo_rooty() + widget.winfo_height() // 2
            top = root.winfo_containing(x, y)
            # only what is inside the window can be asked about
            if top is not None and str(top).endswith(("card", "card2", "card3", "card4")):
                hidden.append(key)
            elif top is not None and ".!card" in str(top) and str(top) != str(widget):
                if not str(top).startswith(f"{widget}."):
                    hidden.append(key)
        return hidden

    try:
        app.prefs.set("card_layout", {})
        app.root.geometry("1100x900")
        for tab in ("capture", "screenshot", "settings"):
            app.select_tab(tab)
            assert covered() == [], (tab, "before")
            app.customize(tab)
            assert covered() == [], (tab, "moving cards")
            app.customize(tab, pieces=True)
            assert covered() == [], (tab, "moving pieces")
            app.end_customize()
            assert covered() == [], (tab, "after Done")
            name = next(k for k in app.free.widgets if k.startswith(f"card:{tab}."))
            card = app.free.widgets[name]  # and a dragged card takes its pieces to the front
            app.customize(tab, pieces=True)
            app.root.update()
            x, y = card.winfo_rootx() + 3, card.winfo_rooty() + 3
            card.event_generate("<ButtonPress-1>", rootx=x, rooty=y)
            card.event_generate("<B1-Motion>", rootx=x + 30, rooty=y + 30, state=0x100)
            own = [k for k in covered() if app.free._inside(app.free.widgets[k], card)]
            assert own == [], (tab, "while dragging a card")  # its neighbours may be under it
            card.event_generate("<ButtonRelease-1>", rootx=x + 30, rooty=y + 30)
            app.end_customize()
            assert covered() == [], (tab, "card dragged")
            app.customize(tab)
            app.layouts[tab].reset()
            app.end_customize()
            assert covered() == [], (tab, "after reset")
    finally:
        app.prefs.set("card_layout", kept)
        app.root.destroy()


def test_nothing_is_pressed_by_accident_while_customizing():
    app = make_app()
    kept = app.prefs.get("card_layout", {})

    def click(widget):
        widget.event_generate("<ButtonPress-1>", x=3, y=3)
        widget.event_generate("<ButtonRelease-1>", x=3, y=3)
        app.root.update()

    try:
        app.prefs.set("card_layout", {})
        app.select_tab("capture")
        app.root.update()
        keep = app.free.widgets["capture.output.keep.switch"]
        tab = app.free.widgets["header.tab.screenshot"]
        entry = app.free.widgets["capture.capture.delay.box"]
        before = keep.get()
        for pieces in (False, True):
            app.customize("capture", pieces=pieces)
            app.root.update()
            app.root.update()
            click(keep)
            assert keep.get() == before, pieces
            click(tab)
            assert app.current_tab == "capture", pieces
            entry.focus_force()
            text = entry.get()
            entry.event_generate("<KeyPress>", keysym="x")
            app.root.update()
            assert entry.get() == text, pieces
            app.end_customize()
            app.root.update()
        click(keep)
        assert keep.get() != before  # works again after Done
        keep.set(before)
        app.customize("capture")
        app.root.update()
        app.root.update()
        layout = app.layouts["capture"]
        arrows = [w for s in layout.strips for w in s.winfo_children()]
        assert arrows and all("EditLock" not in w.bindtags() for w in arrows)
        layout.toggle("preview")  # re-arranged: still locked, the strips still free
        app.root.update()
        app.root.update()
        assert "EditLock" in keep.bindtags()
        layout.toggle("preview")
        app.end_customize()
        assert "EditLock" not in keep.bindtags()
    finally:
        app.prefs.set("card_layout", kept)
        app.root.destroy()


def test_sending_a_page_from_settings_does_not_open_customize():
    app = make_app()
    asked = []
    app.rebuild = lambda change, customize=None, then="": asked.append(customize)
    try:
        for page in ("watermarks", "images", "ocr", "sessions"):
            app.move_card("settings", f"{page}.page")
        assert asked == [None] * 4
        app.move_card("settings", "settings.tabs")  # a card sent while arranging stays there
        assert asked[-1] == "settings"
    finally:
        app.root.destroy()
