"""The screenshot overlays, editor and tab (run under a virtual display)."""

from __future__ import annotations

import time
import tkinter as tk
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from bookscreenshot.gui import theme as t
from bookscreenshot.gui.widgets import Fonts, Themer
from bookscreenshot.screenshots import windows


@pytest.fixture
def stub_app():
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    themer = Themer(t.PALETTES["light"])
    app = SimpleNamespace(root=root, themer=themer, fonts=Fonts(root), scale=1.0)
    yield app
    root.destroy()


def pump(root, seconds=0.4):
    end = time.time() + seconds
    while time.time() < end:
        root.update()
        time.sleep(0.01)


def hover(canvas, x, y):
    canvas.event_generate("<Enter>", x=x, y=y)  # without it a synthetic Motion is not delivered
    canvas.event_generate("<Motion>", x=x, y=y)


def drag(canvas, start, end):
    canvas.event_generate("<ButtonPress-1>", x=start[0], y=start[1])
    canvas.event_generate("<B1-Motion>", x=end[0], y=end[1])
    canvas.event_generate("<ButtonRelease-1>", x=end[0], y=end[1])


def test_region_picker_returns_absolute_screen_coordinates(stub_app):
    from bookscreenshot.gui.picker import RegionPicker

    results = []
    frozen = Image.new("RGB", (600, 400), "white")
    picker = RegionPicker(stub_app, frozen, (-100, 20), lambda r: results.append(r))
    pump(stub_app.root, 0.2)
    drag(picker.canvas, (110, 50), (310, 250))
    pump(stub_app.root)
    assert results == [(10, 70, 210, 270)]  # canvas (110, 50)-(310, 250) plus the (-100, 20) origin


def test_region_picker_ignores_slips_clamps_and_cancels(stub_app):
    from bookscreenshot.gui.picker import RegionPicker

    results = []
    frozen = Image.new("RGB", (300, 200), "white")
    picker = RegionPicker(stub_app, frozen, (0, 0), results.append)
    pump(stub_app.root, 0.2)
    drag(picker.canvas, (50, 50), (52, 52))  # a 2 px slip
    pump(stub_app.root, 0.2)
    assert results == [] and picker.winfo_exists()
    drag(picker.canvas, (250, 150), (900, 900))  # dragged past the edge: clamped
    pump(stub_app.root)
    assert results == [(250, 150, 300, 200)]

    second = []
    picker = RegionPicker(stub_app, frozen, (0, 0), second.append)
    pump(stub_app.root, 0.2)
    picker.cancel()
    pump(stub_app.root)
    assert second == [None]


def test_window_picker_highlights_and_returns_the_clicked_window(stub_app):
    from bookscreenshot.gui.picker import WindowPicker

    top = windows.WindowInfo(1, "Notepad", (100, 100, 400, 300), (102, 130, 398, 298))
    back = windows.WindowInfo(2, "Desktop folder", (0, 0, 600, 400), (0, 30, 600, 400))
    for use_client, expected_rect in ((False, (100, 100, 400, 300)), (True, (102, 130, 398, 298))):
        results = []
        picker = WindowPicker(
            stub_app, Image.new("RGB", (600, 400), "white"), (0, 0), [top, back], use_client,
            results.append,
        )  # fmt: skip
        pump(stub_app.root, 0.2)
        hover(picker.canvas, 150, 150)
        pump(stub_app.root, 0.1)
        assert picker.hover is top
        shown = tuple(int(v) for v in picker.canvas.coords(picker.outline))
        assert shown == expected_rect
        hover(picker.canvas, 500, 350)
        pump(stub_app.root, 0.1)
        assert picker.hover is back
        picker.canvas.event_generate("<ButtonPress-1>", x=150, y=150)
        pump(stub_app.root)
        assert results == [top]


def test_window_picker_click_on_empty_desktop_does_nothing(stub_app):
    from bookscreenshot.gui.picker import WindowPicker

    results = []
    only = windows.WindowInfo(1, "Small", (10, 10, 50, 50), (10, 30, 50, 50))
    picker = WindowPicker(
        stub_app, Image.new("RGB", (300, 300), "white"), (0, 0), [only], False, results.append
    )  # fmt: skip
    pump(stub_app.root, 0.2)
    picker.canvas.event_generate("<ButtonPress-1>", x=200, y=200)
    pump(stub_app.root, 0.3)
    assert results == [] and picker.winfo_exists()
    picker.cancel()
    pump(stub_app.root)
    assert results == [None]


# ---- controller and editor ---------------------------------------------------------------------


class FakePrefs:
    def __init__(self, **values):
        self.values = dict(values)

    def get(self, key, default=None):
        return self.values.get(key, default)

    def set(self, key, value):
        self.values[key] = value


@pytest.fixture
def shot_app(stub_app, tmp_path):
    app = stub_app
    app.prefs = FakePrefs(shot_folder=str(tmp_path / "shots"), shot_hide_app=False)
    app.job = None
    app.watermark_rules = []
    app.is_dark = False

    def frame(parent, bg="surface", **kw):
        widget = tk.Frame(parent, **kw)
        app.themer.track(widget, bg=bg)
        return widget

    def label(parent, text="", role="text", bg="surface", font=None, **kw):
        widget = tk.Label(parent, text=text, font=font, **kw)
        app.themer.track(widget, bg=bg, fg="muted" if role == "muted" else "text")
        return widget

    app._frame, app._label = frame, label
    # what the Watermarks page (inside the editor) needs from the real app
    from tkinter import ttk

    from bookscreenshot.gui.widgets import configure_ttk

    configure_ttk(app.root, app.themer.p, app.fonts, app.scale)
    app.combos = []
    app.watermark_last_style = {}
    app.set_watermark_last_style = lambda style: setattr(app, "watermark_last_style", dict(style))
    app.snapshot = None
    app.shortcuts = SimpleNamespace(
        model=SimpleNamespace(get=lambda _id: None, master_enabled=lambda: True), problems={}
    )  # no shortcuts set, unless a test brings a real service
    app.tray_service = SimpleNamespace(restore=lambda: None)  # bringing the window back
    app.watermarks_changed = lambda rules: setattr(app, "watermark_rules", rules)
    app.current_profile = lambda: None
    app._screen = lambda: (1920, 1080)
    app._style_combos = lambda: None
    app.watermark_images_dir = lambda: str(tmp_path / "wm-images")
    support = SimpleNamespace(managed_dir=tmp_path, check=lambda **kwargs: None)
    app.audio = SimpleNamespace(support=support)

    def combo(parent, var, values):
        box = ttk.Combobox(parent, textvariable=var, values=values, state="readonly",
                           style="Field.TCombobox")  # fmt: skip
        app.combos.append(box)
        return box

    app._combo = combo
    from bookscreenshot.gui.card_items import CardItems
    from bookscreenshot.gui.my_tab import MyTab

    app.mine_body, app.moved_built = None, []
    app.moved_cards = lambda: []
    app.new_card = lambda *a, **k: MyTab.new_card(app, *a, **k)
    def add(_key, widget, home, **kw):
        tk.Pack.pack_configure(widget, in_=home, **kw)
        tk.Misc.tkraise(widget)
        return widget

    app.free = SimpleNamespace(
        add=add, add_card=lambda _card: None, add_scrollbar=lambda *_a: None,
        mirror_inside=lambda _card: None,
    )  # fmt: skip
    from types import MethodType

    from bookscreenshot.gui.app import App

    for method in ("_piece", "_words", "_shows_in"):
        setattr(app, method, MethodType(getattr(App, method), app))
    app.new_movable_card = lambda *a, **k: MyTab.new_movable_card(app, *a, **k)
    app.items = {}
    app.new_item = lambda *a, **k: CardItems.new_item(app, *a, **k)
    from bookscreenshot.gui.screenshot_flow import ScreenshotController

    app.screenshots = ScreenshotController(app)
    return app


def two_monitors():
    from bookscreenshot.screenshots import screens

    return [
        screens.Monitor(0, 0, 0, 800, 600, True),
        screens.Monitor(1, 800, 0, 640, 480),
    ]


def patch_screen(monkeypatch, grabbed):
    from bookscreenshot.screenshots import screens

    monkeypatch.setattr(screens, "list_monitors", two_monitors)

    def fake_grab(bbox=None):
        grabbed.append(bbox)
        width, height = (bbox[2] - bbox[0], bbox[3] - bbox[1]) if bbox else (10, 10)
        return Image.new("RGB", (width, height), (10, 120, 200))

    monkeypatch.setattr(screens, "grab", fake_grab)


def run_until(root, condition, seconds=3.0):
    end = time.time() + seconds
    while time.time() < end and not condition():
        root.update()
        time.sleep(0.02)
    return condition()


def test_full_screen_uses_the_chosen_monitor_and_saves(shot_app, tmp_path, monkeypatch):
    from bookscreenshot.screenshots.modes import Mode

    grabbed, messages = [], []
    patch_screen(monkeypatch, grabbed)
    controller = shot_app.screenshots
    controller.listeners.append(lambda text, path: messages.append((text, path)))
    shot_app.prefs.set("shot_monitor", 1)
    controller.take(Mode.FULL)
    assert controller.busy
    assert run_until(shot_app.root, lambda: not controller.busy)
    assert grabbed == [(800, 0, 1440, 480)]
    text, path = messages[-1]
    assert text.startswith("Saved Screenshot_") and path.parent == tmp_path / "shots"
    assert Image.open(path).size == (640, 480) and path.suffix == ".png"


def test_all_monitors_and_repeat_region_and_jpeg_quality(shot_app, monkeypatch):
    from bookscreenshot.screenshots.modes import Mode

    grabbed, messages = [], []
    patch_screen(monkeypatch, grabbed)
    controller = shot_app.screenshots
    controller.listeners.append(lambda text, path: messages.append((text, path)))
    shot_app.prefs.set("shot_format", "JPEG")
    shot_app.prefs.set("shot_quality", 80)
    controller.take(Mode.ALL)
    assert run_until(shot_app.root, lambda: not controller.busy)
    assert grabbed[-1] == (0, 0, 1440, 600)  # both monitors together
    assert messages[-1][1].suffix == ".jpg"

    controller.take(Mode.LAST)  # nothing remembered yet
    assert not controller.busy and "region" in messages[-1][0]
    shot_app.prefs.set("shot_last_region", [100, 50, 400, 300])
    controller.take(Mode.LAST)
    assert run_until(shot_app.root, lambda: not controller.busy)
    assert grabbed[-1] == (100, 50, 400, 300)
    shot_app.prefs.set("shot_last_region", [5000, 5000, 6000, 6000])  # on no screen any more
    controller.take(Mode.LAST)
    assert run_until(shot_app.root, lambda: not controller.busy)
    assert "no longer" in messages[-1][0]


def test_clipboard_choice_copies_and_saves_nothing(shot_app, tmp_path, monkeypatch):
    from bookscreenshot.screenshots import clipboard
    from bookscreenshot.screenshots.modes import Mode

    patch_screen(monkeypatch, [])
    copied = []
    monkeypatch.setattr(clipboard, "copy_image", copied.append)
    shot_app.prefs.set("shot_after", {"full": "copy"})
    controller = shot_app.screenshots
    messages = []
    controller.listeners.append(lambda text, path: messages.append(text))
    controller.take(Mode.FULL)
    assert run_until(shot_app.root, lambda: not controller.busy)
    assert len(copied) == 1 and copied[0].size == (800, 600)
    assert messages[-1] == "Copied to the clipboard"
    assert not (tmp_path / "shots").exists()

    def refuse(_image):
        raise clipboard.ClipboardError("The clipboard is in use by another program.")

    monkeypatch.setattr(clipboard, "copy_image", refuse)
    assert "in use" in controller.copy(Image.new("RGB", (4, 4)))


def test_ask_and_edit_choices_open_their_windows_and_free_the_controller(shot_app, monkeypatch):
    from bookscreenshot.gui.shot_editor import AfterShotDialog, ScreenshotEditor
    from bookscreenshot.screenshots.modes import Mode

    patch_screen(monkeypatch, [])
    controller = shot_app.screenshots
    shot_app.prefs.set("shot_after", {"full": "ask", "all": "edit"})
    controller.take(Mode.FULL)
    assert run_until(
        shot_app.root,
        lambda: any(isinstance(w, AfterShotDialog) for w in shot_app.root.winfo_children()),
    )
    dialog = next(w for w in shot_app.root.winfo_children() if isinstance(w, AfterShotDialog))
    assert controller.busy  # still waiting for an answer
    dialog.close()
    assert not controller.busy

    controller.take(Mode.ALL)
    assert run_until(
        shot_app.root,
        lambda: any(isinstance(w, ScreenshotEditor) for w in shot_app.root.winfo_children()),
    )
    editor = next(w for w in shot_app.root.winfo_children() if isinstance(w, ScreenshotEditor))
    editor.close()
    assert not controller.busy


def test_window_modes_are_refused_where_unsupported_and_busy_blocks_a_second_start(
    shot_app, monkeypatch
):
    from bookscreenshot.screenshots import windows
    from bookscreenshot.screenshots.modes import Mode

    controller = shot_app.screenshots
    messages = []
    controller.listeners.append(lambda text, path: messages.append(text))
    monkeypatch.setattr(windows, "is_supported", lambda: False)
    controller.take(Mode.WINDOW)
    assert not controller.busy and "Windows" in messages[-1]
    controller.busy = True
    controller.take(Mode.FULL)  # ignored while another screenshot is in progress
    assert messages[-1].startswith("Capturing a window")
    controller.busy = False
    shot_app.job = object()  # a book capture is running
    controller.take(Mode.FULL)
    assert not controller.busy


def test_saving_problems_are_reported_not_raised(shot_app, tmp_path):
    blocker = tmp_path / "file.txt"
    blocker.write_text("x")
    shot_app.prefs.set("shot_folder", str(blocker))  # a file where the folder should be
    controller = shot_app.screenshots
    message = controller.save(Image.new("RGB", (5, 5)))
    assert message.startswith("Could not save")


def make_editor(shot_app, image=None, rules=None):
    from bookscreenshot.gui.shot_editor import ScreenshotEditor

    shot_app.watermark_rules = rules or []
    image = image or Image.new("RGB", (400, 300), "white")
    editor = ScreenshotEditor(shot_app, image, shot_app.screenshots, lambda: None)
    pump(shot_app.root, 0.3)
    return editor


def test_editor_crops_and_resets(shot_app):
    editor = make_editor(shot_app)
    assert editor.final_image().size == (400, 300)
    editor.crop = (50.0, 40.0, 250.0, 190.0)
    assert editor.final_image().size == (200, 150)
    editor._reset()
    assert editor.final_image().size == (400, 300)
    editor.close()


def test_editor_drag_resizes_and_moves_the_crop(shot_app):
    editor = make_editor(shot_app, Image.new("RGB", (400, 300), "white"))
    k, (ox, oy) = editor.scale_k, editor.offset
    assert k == pytest.approx(1.0)
    # drag a new rectangle in the picture
    drag(editor.canvas, (ox + 40, oy + 30), (ox + 240, oy + 180))
    pump(shot_app.root, 0.2)
    assert editor.final_image().size == (200, 150)
    # drag the south-east corner outwards by 50 x 20
    left, top, right, bottom = editor._canvas_rect()
    drag(editor.canvas, (right, bottom), (right + 50, bottom + 20))
    pump(shot_app.root, 0.2)
    assert editor.final_image().size == (250, 170)
    # move it by dragging inside
    before = editor.crop
    drag(editor.canvas, (ox + 100, oy + 100), (ox + 120, oy + 110))
    pump(shot_app.root, 0.2)
    assert editor.crop[0] == pytest.approx(before[0] + 20)
    assert editor.crop[1] == pytest.approx(before[1] + 10)
    # a tiny drag outside resets to the whole picture
    drag(editor.canvas, (ox + 380, oy + 290), (ox + 381, oy + 291))
    pump(shot_app.root, 0.2)
    editor.close()


def test_editor_watermarks_follow_the_toggle(shot_app):
    from bookscreenshot import watermark as wm

    style = wm.WatermarkStyle(text="MARK", color="#ff0000", opacity=100, size="large")
    rule = wm.WatermarkRule(page="last", style=style)
    editor = make_editor(shot_app, rules=[rule])
    plain = editor.final_image()
    assert plain.getextrema() == ((255, 255), (255, 255), (255, 255))
    editor.marks_switch.set(True)
    editor._on_marks(True)
    marked = editor.final_image()
    assert marked.getextrema() != plain.getextrema()
    assert shot_app.prefs.get("shot_watermark") is True
    editor.crop = (0.0, 0.0, 200.0, 150.0)
    assert editor.final_image().size == (200, 150)  # cropped first, then watermarked
    editor._on_marks(False)
    assert editor.final_image().getextrema() == plain.getextrema()
    editor.close()

    shot_app.prefs.set("shot_watermark", False)
    none = make_editor(shot_app, rules=[])
    assert none.marks_on is False
    assert none.final_image().getextrema() == plain.getextrema()
    none.close()


def all_widgets(widget):
    for child in widget.winfo_children():
        yield child
        yield from all_widgets(child)


def test_editor_is_the_watermarks_page_without_the_pdf_button(shot_app):
    from bookscreenshot.gui.shot_editor import ShotWatermarkPage

    editor = make_editor(shot_app)
    assert isinstance(editor.page, ShotWatermarkPage)
    texts = {getattr(w, "text", None) for w in all_widgets(editor)}
    assert "Add to an existing PDF…" not in texts
    assert {"Add another watermark", "Copy", "Remove", "Clear all", "Import…", "Export…"} <= texts
    assert {"Save", "Save as…", "Done", "Reset crop"} <= texts
    assert editor.page.page_seg.master.winfo_manager() == ""  # a picture has no pages
    editor.close()


def test_editing_watermarks_in_the_editor_is_saved_at_once(shot_app):
    from bookscreenshot import watermark as wm

    style = wm.WatermarkStyle(text="KEEP", color="#000000", opacity=100)
    editor = make_editor(shot_app, rules=[wm.WatermarkRule(page="first", style=style)])
    page = editor.page
    page.text_widget.set_text("")
    page.text_widget.insert_text("CHANGED")  # typed in the box: the model and the app follow
    pump(shot_app.root, 0.4)
    assert editor.rules[0].style.text == "CHANGED"
    assert shot_app.watermark_rules[0].style.text == "CHANGED"  # stored without any Save
    page._add()
    assert len(shot_app.watermark_rules) == 2
    page._remove()
    assert len(shot_app.watermark_rules) == 1
    page._on_use_toggled(False)
    assert shot_app.watermark_rules[0].enabled is False
    editor.close()


def test_watermarks_tab_saves_every_change_and_has_no_save_buttons(shot_app):
    from bookscreenshot import watermark as wm
    from bookscreenshot.gui.watermark_editor import WatermarkPage

    shot_app.watermark_rules = []
    saves = []
    shot_app.watermarks_changed = lambda rules: (saves.append(rules), setattr(
        shot_app, "watermark_rules", rules))  # fmt: skip
    page = WatermarkPage(shot_app.root, shot_app, [], shot_app.watermarks_changed)
    page.pack(fill="both", expand=True)
    pump(shot_app.root, 0.2)
    texts = {getattr(w, "text", None) for w in all_widgets(page)}
    assert not ({"Save", "Discard changes"} & texts)
    assert {"Add to an existing PDF…", "Reset to default", "Add another watermark"} <= texts
    page._add()
    assert len(saves) == 1 and len(saves[0]) == 1
    page._autosave()  # nothing changed since: nothing is written again
    assert len(saves) == 1
    page._edit(opacity=40)
    assert saves[-1][0].style.opacity == 40
    # a change made elsewhere (the screenshot editor) shows up when the tab is opened again
    other = wm.WatermarkRule(page="last", style=wm.WatermarkStyle(text="ELSEWHERE"))
    shot_app.watermark_rules = [other]
    page.on_show()
    assert [r.style.text for r in page.rules] == ["ELSEWHERE"]
    page.destroy()


def test_reset_to_default_sits_in_the_top_row_of_the_form(shot_app):
    editor = make_editor(shot_app)
    buttons = {w.text: w for w in all_widgets(editor) if hasattr(w, "text")}
    assert buttons["Reset to default"].master is buttons["Add another watermark"].master
    editor.close()


def test_adding_a_watermark_in_the_editor_shows_it_on_the_picture(shot_app):
    shot_app.prefs.set("shot_watermark", False)
    editor = make_editor(shot_app, rules=[])
    plain = editor.final_image()
    editor.page._add()
    editor.page.text_widget.set_text("")
    editor.page.text_widget.insert_text("NEW MARK")
    pump(shot_app.root, 0.5)
    assert editor.marks_on and editor.marks_switch.get()  # switched on so it can be seen
    assert shot_app.prefs.get("shot_watermark") is True
    assert editor.final_image().getextrema() != plain.getextrema()
    assert editor._marked is not None
    editor.close()


def test_ctrl_c_copies_the_picture_except_while_typing(shot_app, monkeypatch):
    editor = make_editor(shot_app)
    copied = []
    monkeypatch.setattr(editor, "_copy", lambda: copied.append(True))
    editor.page.text_widget.focus_force()
    pump(shot_app.root, 0.1)
    assert editor._copy_key(None) is None and not copied  # typing: leave the text copy alone
    editor.canvas.focus_force()
    pump(shot_app.root, 0.1)
    assert editor._copy_key(None) == "break" and copied
    editor.close()


def make_page(shot_app, monkeypatch):
    import sys
    import types
    from unittest import mock

    if sys.platform != "win32":  # the app module imports Windows-only helpers
        fake = types.ModuleType("msvcrt")
        fake.kbhit = lambda: False
        fake.getwch = lambda: "\r"
        sys.modules.setdefault("msvcrt", fake)
        import ctypes

        ctypes.windll = mock.MagicMock()
    from bookscreenshot.gui.screenshot_tab import ScreenshotPage
    from bookscreenshot.screenshots import screens

    one = [screens.Monitor(0, 0, 0, 800, 600, True)]
    monkeypatch.setattr(screens, "list_monitors", lambda: one)
    page = ScreenshotPage(shot_app.root, shot_app)
    page.pack(fill="both", expand=True)
    pump(shot_app.root, 0.2)
    return page


def test_screenshot_tab_holds_the_saving_options(shot_app, monkeypatch, tmp_path):
    from bookscreenshot.gui import settings_window
    from bookscreenshot.screenshots.modes import MODE_ORDER, Mode

    assert not hasattr(settings_window.SettingsPage, "_build_screenshots")  # moved to the tab
    page = make_page(shot_app, monkeypatch)
    prefs = shot_app.prefs

    # what happens after each way of taking a screenshot: one choice per mode
    assert set(page.after_boxes) == set(MODE_ORDER)
    page.after_boxes[Mode.REGION].on_pick(2)
    assert prefs.get("shot_after")["region"] in {"save", "ask", "copy", "edit"}
    before = dict(prefs.get("shot_after"))
    page.after_boxes[Mode.FULL].on_pick(0)
    assert prefs.get("shot_after")["region"] == before["region"]  # other modes are kept

    # format and JPEG quality (the quality choice is only shown for JPEG)
    assert page.quality_box.pack_info()["in"].winfo_manager() == ""
    page._on_format("JPEG")
    assert prefs.get("shot_format") == "JPEG"
    assert page.quality_box.pack_info()["in"].winfo_manager() == "pack"
    page._on_quality(2)
    assert prefs.get("shot_quality") == 90
    page._on_format("PNG")
    assert page.quality_box.pack_info()["in"].winfo_manager() == ""

    # folder: Browse… and Default
    chosen = tmp_path / "mine"
    monkeypatch.setattr("tkinter.filedialog.askdirectory", lambda **kw: str(chosen))
    page._browse_folder()
    assert prefs.get("shot_folder") == str(chosen) and page._folder_text.get() == str(chosen)
    page._default_folder()
    assert prefs.get("shot_folder") == "" and page._folder_text.get().startswith("Default (")
    page.destroy()


# ------------------------------------------------------------------ the right-to-left text box


def make_box(shot_app, width=300):
    import tkinter as tk

    from bookscreenshot.gui.rtl_text import RtlTextBox

    holder = tk.Frame(shot_app.root, width=width, height=120)
    holder.pack_propagate(False)
    holder.pack(side="top")
    changes = []
    box = RtlTextBox(holder, shot_app, changes.append)
    box.pack(fill="x")
    pump(shot_app.root, 0.2)
    box.changes = changes
    return box


def key(box, keysym="", char="", state=0, keycode=0):
    from types import SimpleNamespace

    return box._on_key(SimpleNamespace(keysym=keysym, char=char, state=state, keycode=keycode))


def caret_x(box):
    return box._edge(box.rows[box._row_of(box.cursor)], box.cursor, box.lead)


PERSIAN = "کتاب"


def test_box_types_persian_letters_whatever_the_keyboard_sends(shot_app):
    box = make_box(shot_app)
    box.insert_text("كي ٣")  # Arabic kaf, yeh and digit, as an old Persian layout sends them
    assert box.get_text() == "کی ۳" and box.changes[-1] == "کی ۳"
    box.set_text("ياسمين")
    assert box.get_text() == "یاسمین"  # also when text is loaded
    box.destroy()


def test_box_edits_like_a_text_box(shot_app):
    box = make_box(shot_app)
    for char in "ab":
        assert key(box, char, char) == "break"
    key(box, "Return", "\r")
    key(box, "c", "c")
    assert box.get_text() == "ab\nc" and box.cursor == 4
    key(box, "BackSpace", "\x08")
    assert box.get_text() == "ab\n"
    key(box, "a", "a", state=0x4)  # Ctrl+A selects everything...
    key(box, "x", "x")  # ...and typing replaces it
    assert box.get_text() == "x"
    key(box, "z", "z", state=0x4)  # undo
    assert box.get_text() == "ab\n"
    key(box, "y", "y", state=0x4)  # redo
    assert box.get_text() == "x"
    key(box, "Home")
    key(box, "Delete")
    assert box.get_text() == ""
    assert key(box, "Escape") is None and key(box, "Tab", "\t") is None  # not ours
    assert key(box, "s", "s", state=0x4) is None  # Ctrl+S belongs to the window
    box.destroy()


def test_box_half_space_copy_paste_and_limit(shot_app):
    from bookscreenshot.gui.rtl_text import MAX_LENGTH

    box = make_box(shot_app)
    box.set_text("می")
    key(box, "2", "\u200c", state=0x5)  # Ctrl+Shift+2 sends the half-space
    box.insert_text("خواهم")
    assert box.get_text() == "می\u200cخواهم"
    key(box, "a", "a", state=0x4)
    key(box, "c", "c", state=0x4)
    assert shot_app.root.clipboard_get() == "می\u200cخواهم"
    key(box, "Right")  # the selection ends, the cursor goes to the right end (start of text)
    assert box.anchor is None
    key(box, "End")
    key(box, "v", "v", state=0x4)
    assert box.get_text() == "می\u200cخواهم" * 2
    box.set_text("x" * (MAX_LENGTH + 20))
    assert len(box.get_text()) == MAX_LENGTH
    box.insert_text("more")
    assert len(box.get_text()) == MAX_LENGTH
    box.destroy()


def test_box_shortcuts_work_with_a_persian_keyboard_layout_on_windows(shot_app, monkeypatch):
    from types import SimpleNamespace

    from bookscreenshot.gui import rtl_text

    monkeypatch.setattr(rtl_text, "sys", SimpleNamespace(platform="win32"))
    box = make_box(shot_app)
    box.set_text(PERSIAN)
    key(box, "Arabic_something", "", state=0x4, keycode=0x41)  # Ctrl+A: the "A" key, Persian layout
    assert box._selection() == (0, 4)
    key(box, "Arabic_something", "", state=0x4, keycode=0x43)  # Ctrl+C: the "C" key
    assert shot_app.root.clipboard_get() == PERSIAN
    box.destroy()


def test_arrow_keys_move_the_way_they_point_on_screen(shot_app):
    box = make_box(shot_app)
    for text in (PERSIAN, "abc", "abc " + PERSIAN, PERSIAN + " abc " + PERSIAN, "a (کتاب) 12"):
        box.set_text(text)
        box._move_to(0, False)
        # start at the left-most place on screen
        while True:
            before = caret_x(box)
            key(box, "Left")
            if caret_x(box) >= before:
                break
        seen = [caret_x(box)]
        for _ in range(3 * len(text) + 3):
            key(box, "Right")
            x = caret_x(box)
            if x == seen[-1]:
                break
            assert x > seen[-1], (text, seen, x)  # Right never goes left
            seen.append(x)
        assert len(seen) >= len(text) // 2, text  # it did walk across the text
        right_end = seen[-1]
        for _ in range(3 * len(text) + 3):
            key(box, "Left")
            if caret_x(box) >= right_end:
                break
            right_end = caret_x(box)
        assert caret_x(box) <= seen[0] + 0.5, text  # and Left walks back to the left end
    box.destroy()


def test_persian_cursor_runs_from_the_logical_end_on_the_left(shot_app):
    box = make_box(shot_app)
    box.set_text(PERSIAN)  # the cursor is after the last typed letter: the left end on screen
    left = caret_x(box)
    key(box, "Right")
    assert box.cursor == 3 and caret_x(box) > left  # one letter to the right
    key(box, "Home")
    assert box.cursor == 0 and caret_x(box) > box._room() / 2  # the start is on the right side
    key(box, "End")
    assert box.cursor == 4
    box.set_text("abc")
    box._move_to(0, False)
    key(box, "Right")
    assert box.cursor == 1
    box.destroy()


def test_mouse_places_the_cursor_and_selects(shot_app):
    from types import SimpleNamespace

    box = make_box(shot_app)
    box.set_text(PERSIAN)
    row = box.rows[0]
    middle_y = box.pad_y + box.line_height // 2
    right_edge = row.lefts[-1] + row.widths[-1] - 1  # Persian: the right edge is the start
    left_edge = row.lefts[0] + 1
    box._on_press(SimpleNamespace(x=right_edge, y=middle_y, state=0))
    assert box.cursor == 0
    box._on_drag(SimpleNamespace(x=left_edge, y=middle_y, state=0))
    assert box._selection() == (0, 4) and box.selected_text() == PERSIAN
    box._on_release(SimpleNamespace(x=left_edge, y=middle_y, state=0))
    box._on_press(SimpleNamespace(x=left_edge, y=middle_y, state=0))
    box._on_release(SimpleNamespace(x=left_edge, y=middle_y, state=0))
    assert box.cursor == 4 and box._selection() is None  # a plain click selects nothing
    box.destroy()


def test_box_draws_text_selection_and_cursor(shot_app):
    box = make_box(shot_app)
    palette = shot_app.themer.p

    def colors(image):
        return {color for _count, color in image.getcolors(100000)}

    empty = box.render()
    assert colors(empty) == {tuple(int(palette["field"][i : i + 2], 16) for i in (1, 3, 5))}
    box.set_text(PERSIAN)
    assert len(colors(box.render())) > 2  # letters drawn (with smoothing)
    box.select_all()
    accent = tuple(int(palette["accent"][i : i + 2], 16) for i in (1, 3, 5))
    assert accent in colors(box.render())  # the selection is highlighted
    box.destroy()


def test_box_wraps_long_text_and_scrolls_to_the_cursor(shot_app):
    box = make_box(shot_app, width=170)
    box.set_text("کتاب خوب " * 16)  # enough rows with narrow fonts too
    assert len(box.rows) > 3
    room = box._room()
    assert all(row.right <= box.pad_x + room + 1 for row in box.rows)  # nothing sticks out
    assert [row.start for row in box.rows][0] == 0 and box.rows[-1].end == len(box.get_text())
    assert box.top > 0  # the cursor is at the end: the last rows are shown
    box._move_to(0, False)
    assert box.top == 0
    key(box, "Down")
    assert box._row_of(box.cursor) == 1
    box.destroy()


def test_program_changes_are_silent_but_typing_reports(shot_app):
    box = make_box(shot_app)
    box.set_text("abc")
    assert box.changes == []
    key(box, "d", "d")
    assert box.changes == ["abcd"]
    box.destroy()


def test_watermark_form_uses_the_new_box_and_has_no_letters_choice(shot_app):
    from bookscreenshot.gui.rtl_text import RtlTextBox

    editor = make_editor(shot_app)
    assert isinstance(editor.page.text_widget, RtlTextBox)
    assert not hasattr(editor.page, "script_seg")
    labels = {getattr(w, "cget", lambda _k: "")("text") for w in all_widgets(editor)
              if w.winfo_class() == "Label"}  # fmt: skip
    assert "Letters (Persian / Arabic)" not in labels
    editor.close()


def test_arrow_keys_never_jump_back_in_random_mixed_text(shot_app):
    import random

    random.seed(3)
    pool = list("کتابیسمنلاهو ") + list("abcXY 12") + ["(", ")", "\u200c", "لا"]
    box = make_box(shot_app, width=600)
    for _ in range(250):
        text = "".join(random.choice(pool) for _ in range(random.randint(1, 12)))
        box.set_text(text)
        stops = box._stops(box.rows[0])
        for direction, name in ((1, "Right"), (-1, "Left")):
            far = stops[0] if direction == 1 else stops[-1]  # start at the opposite end
            box._move_to(far[1], False, far[2])
            places = [caret_x(box)]
            for _step in range(len(text) + 4):
                key(box, name)
                x = caret_x(box)
                if abs(x - places[-1]) < 0.5:
                    break
                assert (x - places[-1]) * direction > 0, (text, name, places, x)
                places.append(x)
            end = stops[-1][0] if direction == 1 else stops[0][0]
            assert abs(places[-1] - end) < 0.5, (text, name, places)  # reached the far end
    box.destroy()


# ------------------------------------------------------------------ WebP, size estimate, space


def import_app_modules():
    import sys
    import types
    from unittest import mock

    if sys.platform != "win32":
        fake = types.ModuleType("msvcrt")
        fake.kbhit = lambda: False
        fake.getwch = lambda: "\r"
        sys.modules.setdefault("msvcrt", fake)
        import ctypes

        ctypes.windll = mock.MagicMock()


def test_screenshots_can_be_saved_as_webp(tmp_path):
    from bookscreenshot.screenshots import output

    picture = Image.new("RGB", (120, 80), (200, 30, 30))
    path = output.save_image(picture, tmp_path, "webp", 90)
    assert path.suffix == ".webp"
    with Image.open(path) as saved:
        assert saved.format == "WEBP" and saved.size == (120, 80)
    assert output.extension_for("WEBP") == ".webp" and output.extension_for("jpg") == ".jpg"
    assert output.format_from_path("x.WEBP") == "WEBP"
    assert output.normalize_format("nonsense") == "PNG"
    small = tmp_path / "q.webp"
    output.write_image(picture, small, "WEBP", 80)
    assert small.stat().st_size > 0


def test_webp_choice_is_remembered_and_shows_the_quality_list(shot_app, monkeypatch):
    page = make_page(shot_app, monkeypatch)
    page._on_format("WEBP")
    assert shot_app.screenshots.fmt() == "WEBP"
    assert page.quality_box.pack_info()["in"].winfo_manager() == "pack"  # WebP too
    page._on_format("PNG")
    assert page.quality_box.pack_info()["in"].winfo_manager() == ""
    page.destroy()


def test_screenshot_tab_shows_the_expected_size_and_free_space(shot_app, monkeypatch):
    page = make_page(shot_app, monkeypatch)
    page._on_format("PNG")
    png = page.size_label.cget("text")
    page._on_format("JPEG")
    page._on_quality(0)  # 100
    jpeg = page.size_label.cget("text")
    page._on_format("WEBP")
    webp = page.size_label.cget("text")
    for text in (png, jpeg, webp):
        assert text.startswith("A full-screen picture is about") and "free" in text
    assert png != jpeg != webp  # the format changes the number
    page.destroy()


def test_saving_a_screenshot_asks_when_the_drive_is_full(shot_app, monkeypatch, tmp_path):
    from bookscreenshot import sizing
    from bookscreenshot.gui import space_prompt

    shot_app.prefs.set("shot_folder", str(tmp_path / "shots"))
    shot_app.prefs.set("shot_format", "PNG")
    monkeypatch.setattr(sizing, "free_bytes", lambda folder: 1024)  # nearly full
    asked = []

    def decline(app, problems, what, parent=None):
        asked.append((problems, what))
        return False

    monkeypatch.setattr(space_prompt, "ask_and_wait", decline)
    controller = shot_app.screenshots
    picture = Image.new("RGB", (400, 300), "white")
    message = controller.save(picture)
    assert message == "Not saved: not enough free space." and asked
    assert not list((tmp_path / "shots").glob("*"))  # nothing was written
    monkeypatch.setattr(space_prompt, "ask_and_wait", lambda *a, **k: True)  # "Continue anyway"
    assert controller.save(picture).startswith("Saved")
    assert len(list((tmp_path / "shots").glob("*.png"))) == 1
    monkeypatch.setattr(sizing, "free_bytes", lambda folder: 10**12)  # plenty: no question
    monkeypatch.setattr(space_prompt, "ask_and_wait", lambda *a, **k: pytest.fail("asked"))
    assert controller.save(picture).startswith("Saved")


def test_capture_start_estimates_use_the_profile_page_size(tmp_path, monkeypatch):
    from types import SimpleNamespace

    import_app_modules()
    from bookscreenshot import sizing
    from bookscreenshot.gui.app import App
    from bookscreenshot.gui.engine import CaptureRequest

    stub = SimpleNamespace(
        _page_pixels=App._page_pixels,
        default_captures_dir=lambda: str(tmp_path),
    )
    assert App._page_pixels({"crop": (0, 0, 1080, 1599)}) == sizing.REFERENCE_PIXELS
    assert App._page_pixels({}) == sizing.REFERENCE_PIXELS  # no crop: a typical page
    assert App._page_pixels({"crop": ("a", 1, 2, 3)}) == sizing.REFERENCE_PIXELS

    def request(**changes):
        base = dict(
            profile={"crop": (0, 0, 1062, 1506)}, total_pages=1000, pause_pages=(), delay_ms=300,
            image_format="PNG", jpeg_quality=95, session_name="s", make_pdf=True, pdf_name="",
            keep_images=True, captures_dir=str(tmp_path), pdf_dir="",
        )
        return CaptureRequest(**{**base, **changes})

    monkeypatch.setattr(sizing, "free_bytes", lambda folder: 100 * 1024**2)  # 100 MB free
    problems = App._space_problems(stub, request(), 1000)  # about 1.5 GB of PNG and PDF
    assert len(problems) == 1 and problems[0].free == 100 * 1024**2
    few = App._space_problems(stub, request(total_pages=5), 5)
    assert few == []  # 5 PNG pages and their PDF fit in 100 MB
    monkeypatch.setattr(sizing, "free_bytes", lambda folder: 10**13)
    assert App._space_problems(stub, request(), 1000) == []
    # resuming: only the pages still to take count for pictures, the whole book for the PDF
    monkeypatch.setattr(sizing, "free_bytes", lambda folder: 700 * 1024**2)
    assert App._space_problems(stub, request(), 1000)  # 1000 pages: too much
    assert App._space_problems(stub, request(), 100, 1000) == []  # 100 left of 1000


def test_capture_engine_saves_webp_pages_and_builds_the_pdf(tmp_path, monkeypatch):
    from types import SimpleNamespace

    import_app_modules()
    from bookscreenshot.gui import engine as engine_module

    class Escape:
        esc = "esc"

    class Listener:
        def __init__(self, on_press=None):
            pass

        def start(self):
            pass

        def stop(self):
            pass

        def join(self, timeout=None):
            pass

    fake_gui = SimpleNamespace(
        screenshot=lambda: Image.new("RGB", (400, 300), (240, 240, 230)),
        size=lambda: (400, 300), position=lambda: (200, 150), FailSafeException=RuntimeError,
    )
    monkeypatch.setattr(engine_module, "pyautogui", fake_gui)
    monkeypatch.setattr(
        engine_module, "keyboard", SimpleNamespace(Key=Escape, Listener=Listener)
    )
    monkeypatch.setattr(engine_module.legacy, "bring_reader_to_front", lambda *a, **k: None)
    monkeypatch.setattr(engine_module.legacy, "safe_click", lambda *a, **k: None)
    monkeypatch.setattr(engine_module.legacy, "INITIAL_DELAY_SECONDS", 0)
    monkeypatch.setattr(engine_module.time, "sleep", lambda _s: None)

    request = engine_module.CaptureRequest(
        profile={"name": "t", "crop": (0, 0, 300, 200), "activate": (10, 10),
                 "turn": (390, 150)},
        total_pages=3, pause_pages=(), delay_ms=0, image_format="WEBP", jpeg_quality=90,
        session_name="webp_test", make_pdf=True, pdf_name="book", keep_images=True,
        captures_dir=str(tmp_path / "caps"), pdf_dir=str(tmp_path / "pdf"), corner_stop=False,
    )  # fmt: skip
    job = engine_module.CaptureJob(request, None)
    job._run()
    pages = sorted((tmp_path / "caps").rglob("page_*"))
    assert [p.name for p in pages] == ["page_0001.webp", "page_0002.webp", "page_0003.webp"]
    with Image.open(pages[0]) as first:
        assert first.format == "WEBP" and first.size == (300, 200)
    pdfs = list((tmp_path / "pdf").glob("*.pdf"))
    assert len(pdfs) == 1 and pdfs[0].stat().st_size > 0  # a PDF can be made from WebP pages
    assert job.result.captured == 3 and job.result.error is None


# ------------------------------------------------------------------ global shortcuts


class FakeListener:
    """Stands in for the Windows listener: a table of what is registered."""

    available = True

    def __init__(self):
        self.registered = {}
        self.refuse = {}  # str(combo) → reason
        self.calls = []

    def register(self, action_id, combo):
        self.calls.append(("register", action_id, str(combo)))
        if str(combo) in self.refuse:
            self.registered.pop(action_id, None)  # like the real one: the old key is released
            return self.refuse[str(combo)]
        self.registered[action_id] = str(combo)
        return None

    def unregister(self, action_id):
        self.calls.append(("unregister", action_id))
        self.registered.pop(action_id, None)

    def unregister_all(self):
        self.calls.append(("clear",))
        self.registered.clear()

    def stop(self):
        self.calls.append(("stop",))


def make_service(shot_app, tmp_path):
    from bookscreenshot.config_manager import ConfigManager
    from bookscreenshot.gui.shortcut_service import ShortcutService
    from bookscreenshot.hotkeys import Shortcuts
    from bookscreenshot.paths import AppPaths

    config, logs = tmp_path / "cfg", tmp_path / "logs"
    paths = AppPaths(
        base=tmp_path, config=config, logs=logs, captures=tmp_path / "Captures",
        sessions=tmp_path / "sessions", modules=tmp_path / "Modules",
        settings_file=config / "settings.json", shortcuts_file=config / "shortcuts.json",
        profiles_file=config / "profiles.json", log_file=logs / "BookScreenshot.log",
    )  # fmt: skip
    listener = FakeListener()
    shot_app.ran = []
    shot_app.run_shortcut = shot_app.ran.append
    return ShortcutService(shot_app, Shortcuts(ConfigManager(paths)), listener), listener


def test_service_registers_every_default_shortcut(shot_app, tmp_path):
    service, listener = make_service(shot_app, tmp_path)
    service.apply_all()
    assert len(listener.registered) == 9 and not service.problems
    assert listener.registered["shot_region"] == "CTRL+ALT+F3"
    service.set_master(False)  # switched off: nothing is registered
    assert listener.registered == {} and service.model.master_enabled() is False
    service.set_master(True)
    assert len(listener.registered) == 9


def test_service_notes_shortcuts_that_windows_refuses(shot_app, tmp_path):
    service, listener = make_service(shot_app, tmp_path)
    listener.refuse["CTRL+ALT+F3"] = "Another program is already using this shortcut."
    service.apply_all()
    assert service.problems == {"shot_region": "Another program is already using this shortcut."}
    assert "shot_region" not in listener.registered and len(listener.registered) == 8


def test_choosing_a_new_shortcut_checks_the_rules_then_windows(shot_app, tmp_path):
    from bookscreenshot.hotkeys import parse

    service, listener = make_service(shot_app, tmp_path)
    service.apply_all()
    assert "on its own" in service.assign("shot_full", parse("A"))  # a bare letter
    assert "“Region” already uses" in service.assign("shot_full", parse("CTRL+ALT+F3"))
    listener.refuse["F8"] = "Another program is already using this shortcut."
    assert "Another program" in service.assign("shot_full", parse("F8"))
    assert listener.registered["shot_full"] == "CTRL+ALT+F1"  # the old shortcut still works
    assert str(service.model.get("shot_full")) == "CTRL+ALT+F1"  # and is still the saved one
    assert service.assign("shot_full", parse("F7")) is None  # one key is fine
    assert listener.registered["shot_full"] == "F7"
    assert str(service.model.get("shot_full")) == "F7"
    assert service.assign("shot_full", None) is None  # switched off
    assert "shot_full" not in listener.registered and service.model.get("shot_full") is None
    assert service.reset("shot_full") is None
    assert listener.registered["shot_full"] == "CTRL+ALT+F1"


def test_presses_reach_the_app_on_its_own_thread_of_control(shot_app, tmp_path):
    service, _listener = make_service(shot_app, tmp_path)
    service._polling = True
    service._pressed("shot_region")  # called by the listener thread: only queued
    service._pressed("capture_stop")
    assert shot_app.ran == []
    service._poll()
    assert shot_app.ran == ["shot_region", "capture_stop"]
    service.stop()
    assert service._polling is False


def make_dialog(shot_app, tmp_path, action="shot_full"):
    from bookscreenshot.gui.shortcut_dialog import ShortcutDialog

    service, listener = make_service(shot_app, tmp_path)
    service.apply_all()
    done = []
    dialog = ShortcutDialog(shot_app, service, action, lambda: done.append(True))
    pump(shot_app.root, 0.1)
    return dialog, service, listener, done


def press(dialog, keysym, state=0, keycode=0):
    from types import SimpleNamespace

    return dialog._on_key(SimpleNamespace(keysym=keysym, state=state, keycode=keycode))


def test_choosing_a_shortcut_in_the_window(shot_app, tmp_path):
    dialog, service, listener, done = make_dialog(shot_app, tmp_path)
    assert ("clear",) in listener.calls  # the old shortcuts are let go while choosing
    assert press(dialog, "Control_L") == "break" and not done  # a modifier alone: keep waiting
    press(dialog, "a")  # a bare letter is explained, the window stays
    assert "on its own" in dialog.message.cget("text") and not done
    press(dialog, "F5", state=0x4)  # Ctrl+F5
    assert done == [True] and str(service.model.get("shot_full")) == "CTRL+F5"
    assert listener.registered["shot_full"] == "CTRL+F5"  # all shortcuts are back afterward
    assert len(listener.registered) == 9


def test_the_window_refuses_a_shortcut_used_elsewhere_and_stays_open(shot_app, tmp_path):
    dialog, service, listener, done = make_dialog(shot_app, tmp_path)
    listener.refuse["F9"] = "Another program is already using this shortcut."
    press(dialog, "F9")
    assert dialog.message.cget("text").startswith("Another program") and not done
    assert dialog.shown.cget("text") == "F9"
    press(dialog, "F10", state=0x4 | 0x1)  # then a free one works
    assert done == [True] and str(service.model.get("shot_full")) == "CTRL+SHIFT+F10"


def test_the_window_can_switch_a_shortcut_off_or_restore_its_default(shot_app, tmp_path):
    dialog, service, _listener, done = make_dialog(shot_app, tmp_path, "shot_region")
    dialog._switch_off()
    assert service.model.get("shot_region") is None and done == [True]
    dialog2, service2, _l, done2 = make_dialog(shot_app, tmp_path, "shot_region")
    service2.model.set("shot_region", None)
    dialog2._default()
    assert str(service2.model.get("shot_region")) == "CTRL+ALT+F3" and done2 == [True]


def test_pressing_a_shortcut_starts_the_matching_action():
    from types import SimpleNamespace

    import_app_modules()
    from bookscreenshot.gui.app import App
    from bookscreenshot.screenshots.modes import Mode

    taken, calls = [], []
    stub = SimpleNamespace(
        screenshots=SimpleNamespace(take=lambda mode, restore=True: taken.append((mode, restore))),
        _on_start=lambda from_shortcut=False: calls.append(("start", from_shortcut)),
        _on_stop=lambda: calls.append(("stop",)),
    )
    App.run_shortcut(stub, "shot_region")
    App.run_shortcut(stub, "shot_delayed")
    assert taken == [(Mode.REGION, False), (Mode.DELAYED, False)]  # the window stays hidden
    App.run_shortcut(stub, "capture_start")
    App.run_shortcut(stub, "capture_stop")
    App.run_shortcut(stub, "no_such_action")
    assert calls == [("start", True), ("stop",)]


def test_a_capture_started_by_shortcut_explains_a_problem_in_a_small_window(
    shot_app, monkeypatch
):
    from types import SimpleNamespace

    import_app_modules()
    from bookscreenshot.gui import app as app_module
    from bookscreenshot.gui.app import App

    shown, errors = [], []
    monkeypatch.setattr(
        app_module, "NoticeWindow",
        lambda app, heading, text, *a, **k: shown.append((heading, text)),
    )
    root = shot_app.root
    stub = SimpleNamespace(
        job=None, screenshots=SimpleNamespace(busy=False), editor=None, root=root,
        _collect_request=lambda: (None, "Enter the number of pages."),
        _show_footer_error=errors.append,
    )
    App._on_start(stub, from_shortcut=True)
    # a small window, not the main window (which may be minimized or on another tab)
    assert shown == [("The capture cannot start", "Enter the number of pages.")] and errors == []
    shown.clear()
    App._on_start(stub, from_shortcut=False)  # from the Start button the footer is in view
    assert shown == [] and errors == ["Enter the number of pages."]
    stub.screenshots.busy = True  # while a screenshot is open nothing starts
    errors.clear()
    App._on_start(stub, from_shortcut=True)
    assert errors == [] and shown == []


def test_a_capture_is_shown_on_the_capture_tab_whichever_tab_it_started_from(
    shot_app, monkeypatch
):
    from types import SimpleNamespace

    import_app_modules()
    from bookscreenshot.gui import app as app_module
    from bookscreenshot.gui.app import App

    log = []
    monkeypatch.setattr(app_module, "CaptureJob", lambda request, sessions: object())
    stub = SimpleNamespace(
        job=None, sessions=None, root=shot_app.root,
        select_tab=lambda key: log.append(("tab", key)),
        _sync_tab_lock=lambda: log.append(("lock",)),
        _set_run_state=lambda *a: log.append(("state",)),
        show_view=lambda name: log.append(("view", name)),
        hide_window=lambda: log.append(("hide",)),
        _start_job=lambda: None, _poll_job=lambda: None,
    )
    request = SimpleNamespace(profile={"name": "p"}, resume=None, total_pages=3)
    App._launch_job(stub, request)
    assert log[:2] == [("tab", "capture"), ("lock",)]  # the tab first, then the others dim
    assert ("view", "run") in log

    # the result or the new-capture screen is also shown on the Capture tab
    tabs = []
    bare = SimpleNamespace(select_tab=tabs.append)
    with pytest.raises(AttributeError):  # (the rest of the function needs the whole window)
        App._show_result(bare, SimpleNamespace(captured=0, error=None))
    assert tabs == ["capture"]
    stopped = []
    early = SimpleNamespace(
        job=SimpleNamespace(cancel=lambda: None, is_alive=lambda: False), root=shot_app.root,
        _sync_tab_lock=lambda: None, select_tab=stopped.append, show_view=stopped.append,
    )
    App._on_stop(early)  # stopped before the worker began
    assert stopped == ["capture", "setup"] and early.job is None


def test_the_notice_window_is_centered_on_top_and_closes_once(shot_app):
    from bookscreenshot.gui.notice import NoticeWindow

    closed = []
    window = NoticeWindow(
        shot_app, "Heading", "Something to say.", on_close=lambda: closed.append(1)
    )
    pump(shot_app.root, 0.2)
    width, height = window.winfo_reqwidth(), window.winfo_reqheight()
    x, y = (int(v) for v in window.wm_geometry().split("+")[1:])
    assert (x, y) == (
        (window.winfo_screenwidth() - width) // 2, (window.winfo_screenheight() - height) // 2
    )
    assert window.attributes("-topmost") and window.message.cget("text") == "Something to say."
    window.close()
    window.close()
    assert closed == [1]
    timed = NoticeWindow(shot_app, "Short", "Goes away.", seconds=0.1)
    pump(shot_app.root, 0.4)
    assert not timed.winfo_exists()  # closed by itself


# ------------------------------------------------------------------ minimize to tray


class FakeTray:
    available = True

    def __init__(self, works=True):
        self.works, self.calls = works, []

    def show(self):
        self.calls.append("show")
        return self.works

    def hide(self):
        self.calls.append("hide")

    def stop(self):
        self.calls.append("stop")


def fake_window_manager(root):
    """The test display has no window manager, so minimizing does not change the state.
    This makes root.state(), iconify(), withdraw() and deiconify() behave like Windows."""
    box = {"state": "normal"}
    root.state = lambda *a: box["state"]
    root.iconify = lambda: box.update(state="iconic")
    root.withdraw = lambda: box.update(state="withdrawn")
    root.deiconify = lambda: box.update(state="normal")
    return box


def make_tray_service(shot_app, works=True):
    import queue
    from types import SimpleNamespace

    from bookscreenshot.gui.tray_service import TrayService

    shot_app.job = None
    shot_app.shortcuts = SimpleNamespace(presses=queue.Queue())
    shot_app.closed, shot_app.ran = [], []
    shot_app._on_close = lambda: shot_app.closed.append(True)
    shot_app.run_shortcut = shot_app.ran.append
    fake = FakeTray(works)
    service = TrayService(shot_app, "BookScreenshot", None, lambda *args: fake)
    return service, fake


def test_tray_menu_numbers_match_the_entries_in_order():
    from bookscreenshot import tray
    from bookscreenshot.gui.tray_service import tray_menu

    names = tray.number_menu(tray_menu())
    assert list(names) == list(range(1000, 1000 + len(names)))
    assert list(names.values()) == [
        "show", "shot_full", "shot_all", "shot_region", "shot_window", "shot_content",
        "shot_last", "shot_delayed", "quit",
    ]
    assert tray.number_menu([None, ("a", "A"), (None, "Sub", [("b", "B"), None]), ("c", "C")]) == {
        1000: "a", 1001: "b", 1002: "c",
    }
    assert tray.create_tray("x", None, [], lambda _n: None).available is (
        __import__("sys").platform == "win32"
    )


def test_hiding_the_window_uses_the_tray_when_switched_on_else_the_taskbar(shot_app):
    from types import SimpleNamespace

    import_app_modules()
    from bookscreenshot.gui.app import App

    service, fake = make_tray_service(shot_app)
    root = shot_app.root
    state = fake_window_manager(root)
    stub = SimpleNamespace(tray_service=service, root=root)
    App.hide_window(stub)  # switched off: minimized to the taskbar, like always
    assert state["state"] == "iconic" and fake.calls == []
    root.deiconify()
    shot_app.prefs.set("tray_minimize", True)
    App.hide_window(stub)  # switched on: gone from the taskbar, icon in the tray
    assert state["state"] == "withdrawn" and fake.calls == ["show"] and service.shown
    service.restore()  # a click on the icon
    assert state["state"] == "normal"
    service._on_map(SimpleNamespace(widget=root))
    assert fake.calls == ["show", "hide"] and service.shown is False
    shot_app.prefs.set("tray_minimize", False)


def test_if_the_tray_icon_cannot_be_shown_the_window_is_minimized_normally(shot_app):
    from types import SimpleNamespace

    import_app_modules()
    from bookscreenshot.gui.app import App

    service, fake = make_tray_service(shot_app, works=False)
    root = shot_app.root
    state = fake_window_manager(root)
    shot_app.prefs.set("tray_minimize", True)
    App.hide_window(SimpleNamespace(tray_service=service, root=root))
    assert fake.calls == ["show"] and state["state"] == "iconic" and not service.shown
    shot_app.prefs.set("tray_minimize", False)


def test_the_close_button_goes_to_the_tray_when_switched_on_and_quits_otherwise(shot_app):
    from types import SimpleNamespace

    import_app_modules()
    from bookscreenshot.gui.app import App

    service, fake = make_tray_service(shot_app)
    root = shot_app.root
    state = fake_window_manager(root)
    closed = []

    def stub(job=None):
        return SimpleNamespace(
            tray_service=service, job=job, root=root, _on_close=lambda: closed.append(True)
        )

    App._on_window_close(stub())  # switched off: the close button quits
    assert closed == [True] and state["state"] == "normal"
    closed.clear()
    shot_app.prefs.set("tray_minimize", True)
    App._on_window_close(stub())  # switched on: it hides in the tray instead
    assert closed == [] and state["state"] == "withdrawn" and fake.calls == ["show"]
    root.deiconify()
    running = SimpleNamespace(is_alive=lambda: True)
    App._on_window_close(stub(running))  # a capture is running: the usual stopping flow
    assert closed == [True]
    closed.clear()
    service.tray = FakeTray(works=False)  # no tray icon possible: closing quits as before
    App._on_window_close(stub())
    assert closed == [True]
    shot_app.prefs.set("tray_minimize", False)


def test_tray_clicks_are_queued_and_then_acted_on(shot_app):
    service, _fake = make_tray_service(shot_app)
    service._clicked("show")  # on the tray's thread
    assert shot_app.shortcuts.presses.get_nowait() == "tray:show"
    root = shot_app.root
    fake_window_manager(root)
    root.withdraw()
    service.handle("show")
    assert root.state() == "normal"
    service.handle("quit")
    service.handle("shot_region")
    assert shot_app.closed == [True] and shot_app.ran == ["shot_region"]
    service.stop()


# ------------------------------------------------------------------ rotating the display


def test_display_mode_structure_has_the_size_windows_expects():
    import ctypes

    from bookscreenshot import displayrot

    assert ctypes.sizeof(displayrot.DEVMODEW) == 220  # DEVMODEW is 220 bytes on every system
    offsets = {f: getattr(displayrot.DEVMODEW, f).offset for f, *_ in displayrot.DEVMODEW._fields_}
    assert offsets["dmFields"] == 72 and offsets["dmDisplayOrientation"] == 84
    assert offsets["dmPelsWidth"] == 172 and offsets["dmPelsHeight"] == 176
    assert offsets["dmDisplayFrequency"] == 184 and offsets["dmPanningHeight"] == 216


def test_rotation_swaps_between_landscape_and_portrait():
    from bookscreenshot import displayrot as d

    assert d.next_orientation(d.DMDO_DEFAULT) == d.DMDO_90
    assert d.next_orientation(d.DMDO_180) == d.DMDO_90
    assert d.next_orientation(d.DMDO_90) == d.DMDO_DEFAULT
    assert d.next_orientation(d.DMDO_270) == d.DMDO_DEFAULT
    assert d.swapped_size(1920, 1080, d.DMDO_DEFAULT, d.DMDO_90) == (1080, 1920)
    assert d.swapped_size(1080, 1920, d.DMDO_90, d.DMDO_DEFAULT) == (1920, 1080)
    assert d.swapped_size(1920, 1080, d.DMDO_DEFAULT, d.DMDO_180) == (1920, 1080)
    assert d.swapped_size(1080, 1920, d.DMDO_90, d.DMDO_270) == (1080, 1920)
    assert d.describe(d.DMDO_90) == "portrait" and d.describe(d.DMDO_DEFAULT) == "landscape"
    assert d.change_text(d.DISP_CHANGE_SUCCESSFUL) is None
    assert "restart" in d.change_text(d.DISP_CHANGE_RESTART)
    assert "could not rotate" in d.change_text(-2)
    assert (d.DM_DISPLAYORIENTATION, d.DM_PELSWIDTH, d.DM_PELSHEIGHT) == (0x80, 0x80000, 0x100000)


def test_without_windows_nothing_is_rotated():
    import sys

    from bookscreenshot import displayrot as d

    if sys.platform != "win32":
        assert d.available() is False and d.orientation() is None
        assert "Windows only" in d.rotate(d.DMDO_90)


def test_the_rotate_button_asks_before_keeping_and_goes_back_otherwise(shot_app, monkeypatch):
    from types import SimpleNamespace

    import_app_modules()
    from bookscreenshot import displayrot
    from bookscreenshot.gui import app as app_module
    from bookscreenshot.gui.app import App

    log, answers = [], {}
    state = {"now": 0}

    def fake_rotate(target, persist=False):
        log.append(("rotate", target, persist))
        state["now"] = target
        return None

    def fake_confirm(app, now, before, seconds, on_result):
        answers.update(now=now, before=before, seconds=seconds, on_result=on_result)

    monkeypatch.setattr(displayrot, "orientation", lambda: state["now"])
    monkeypatch.setattr(displayrot, "rotate", fake_rotate)
    monkeypatch.setattr(app_module, "RotateConfirm", fake_confirm)
    stub = SimpleNamespace(
        job=None, root=shot_app.root, redetect_display=lambda: log.append(("redetect",)),
        _say=lambda heading, text: log.append(("say", text)),
    )

    App.rotate_display(stub)  # landscape → portrait, then the question
    assert log == [("rotate", 1, False)]
    assert (answers["now"], answers["before"], answers["seconds"]) == ("portrait", "landscape", 15)
    answers["on_result"]("revert")  # "Go back" (or no answer in time)
    assert log[-1] == ("rotate", 0, False) and state["now"] == 0
    log.clear()
    App.rotate_display(stub)
    answers["on_result"]("keep")  # "Keep": Windows is told to remember it
    assert log == [("rotate", 1, False), ("rotate", 1, True)]
    pump(shot_app.root, 0.05)

    log.clear()  # a refusal from Windows is explained and nothing else happens
    monkeypatch.setattr(displayrot, "rotate", lambda t, persist=False: "Windows said no.")
    App.rotate_display(stub)
    assert log == [("say", "Windows said no.")]
    monkeypatch.setattr(displayrot, "orientation", lambda: None)  # unknown orientation
    log.clear()
    App.rotate_display(stub)
    assert len(log) == 1 and log[0][0] == "say"
    stub.job = SimpleNamespace(is_alive=lambda: True)  # not while a capture runs
    log.clear()
    App.rotate_display(stub)
    assert log == []


def make_confirm(shot_app, seconds=3):
    from bookscreenshot.gui.rotate_dialog import RotateConfirm

    results = []
    dialog = RotateConfirm(shot_app, "portrait", "landscape", seconds, results.append)
    pump(shot_app.root, 0.1)
    return dialog, results


def position_of(window):
    """The "+x+y" of a window's geometry (no window manager runs on the test display)."""
    return tuple(int(v) for v in window.wm_geometry().split("+")[1:])


def test_the_rotate_question_is_in_the_middle_of_the_screen(shot_app, monkeypatch):
    dialog, _results = make_confirm(shot_app)
    width, height = dialog.winfo_reqwidth(), dialog.winfo_reqheight()
    screen_w, screen_h = dialog.winfo_screenwidth(), dialog.winfo_screenheight()
    assert position_of(dialog) == ((screen_w - width) // 2, (screen_h - height) // 2)
    # the screen changes size after the rotation: it moves to the middle of the new screen
    monkeypatch.setattr(dialog, "winfo_screenwidth", lambda: 1080)
    monkeypatch.setattr(dialog, "winfo_screenheight", lambda: 1920)
    dialog.center()
    assert position_of(dialog) == ((1080 - width) // 2, (1920 - height) // 2)
    dialog._answer("keep")


def test_the_rotate_question_counts_down_and_goes_back_at_zero(shot_app):
    dialog, results = make_confirm(shot_app, seconds=3)
    assert "in 3 seconds" in dialog.countdown.cget("text")
    assert "landscape" in dialog.countdown.cget("text")
    dialog._tick()
    assert "in 2 seconds" in dialog.countdown.cget("text")
    dialog._tick()
    assert "in 1 second " in dialog.countdown.cget("text")  # singular
    assert results == []
    dialog._tick()  # time is up: the display goes back
    assert results == ["revert"]
    dialog._tick()  # nothing more happens after the answer
    dialog._answer("keep")
    assert results == ["revert"]


def test_the_rotate_question_can_be_answered_once(shot_app):
    dialog, results = make_confirm(shot_app, seconds=15)
    dialog._answer("keep")
    dialog._answer("revert")
    assert results == ["keep"]
    dialog2, results2 = make_confirm(shot_app, seconds=15)
    dialog2._answer("revert")
    assert results2 == ["revert"]


# ------------------------------------------------------------------ word and line selection


def test_double_click_selects_a_word_and_triple_click_a_line(shot_app):
    from types import SimpleNamespace

    box = make_box(shot_app, width=500)
    text = "کتاب خوب، می\u200cخواهم abc 123\nخط دوم"
    box.set_text(text)
    y_first = box.pad_y + box.line_height // 2
    y_second = box.pad_y + box.line_height + box.line_height // 2

    def click_on(index, double=False, triple=False):
        row = box.rows[box._row_of(index)]
        cell = next(c for c in row.cells if c.start <= index < c.end)
        k = row.cells.index(cell)
        x = row.lefts[k] + row.widths[k] / 2
        y = y_second if text.index("\n") < index else y_first
        event = SimpleNamespace(x=x, y=y, state=0)
        (box._on_triple if triple else box._on_double)(event)

    click_on(text.index("خوب") + 1, double=True)  # a Persian word, not the comma after it
    assert box.selected_text() == "خوب"
    click_on(text.index("می") + 1, double=True)  # a half-space stays inside its word
    assert box.selected_text() == "می\u200cخواهم"
    click_on(text.index("abc") + 1, double=True)
    assert box.selected_text() == "abc"
    click_on(text.index("123") + 1, double=True)  # digits count as a word
    assert box.selected_text() == "123"
    click_on(text.index("،"), double=True)  # punctuation is selected on its own
    assert box.selected_text() == "،"
    click_on(text.index("کتاب") + 1, triple=True)  # the whole first line, not the second
    assert box.selected_text() == text.split("\n")[0]
    click_on(text.index("دوم") + 1, triple=True)
    assert box.selected_text() == "خط دوم"
    assert box.word_span(0) == (0, 4) and box.line_span(len(text)) == (
        text.index("\n") + 1, len(text),
    )
    box.set_text("")
    assert box.word_span(0) == (0, 0)  # nothing to select in an empty box
    box.destroy()


# ------------------------------------------------------------------ region in the editor


def test_a_region_screenshot_opens_the_editor_on_the_whole_screen_with_the_area_marked(
    shot_app, monkeypatch
):
    from bookscreenshot.screenshots.modes import Mode

    controller = shot_app.screenshots
    shot_app.prefs.set("shot_after", {"region": "edit"})
    opened = []
    monkeypatch.setattr(
        controller, "open_editor",
        lambda image, on_closed=None, initial_crop=None, region_origin=None: opened.append(
            (image, initial_crop, region_origin)
        ),
    )
    screen = Image.new("RGB", (800, 600), "white")
    controller._frozen, controller._frozen_origin = screen, (100, 50)  # a screen at 100,50
    controller._region_chosen((200, 150, 500, 400))
    image, crop, origin = opened[0]
    assert origin == (100, 50)  # where that picture sits on the screen
    assert image.size == (800, 600)  # the whole screen, not just the chosen piece
    assert crop == (100.0, 100.0, 400.0, 350.0)  # the area, in the picture's own coordinates
    assert shot_app.prefs.get("shot_last_region") == [200, 150, 500, 400]
    assert controller._frozen is None

    # other after-actions still get only the chosen piece
    shot_app.prefs.set("shot_after", {"region": "copy"})
    delivered = []
    monkeypatch.setattr(controller, "_deliver", lambda img, mode: delivered.append((img, mode)))
    controller._frozen, controller._frozen_origin = screen, (100, 50)
    controller._region_chosen((200, 150, 500, 400))
    assert delivered[0][0].size == (300, 250) and delivered[0][1] is Mode.REGION
    assert len(opened) == 1


def test_the_editor_can_widen_a_region_and_reset_goes_back_to_it(shot_app):
    from bookscreenshot.gui.shot_editor import ScreenshotEditor

    shot_app.watermark_rules = []
    editor = ScreenshotEditor(
        shot_app, Image.new("RGB", (800, 600), "white"), shot_app.screenshots, lambda: None,
        initial_crop=(100.0, 100.0, 400.0, 350.0),
    )
    pump(shot_app.root, 0.3)
    assert editor.final_image().size == (300, 250)
    editor.crop = (0.0, 0.0, 800.0, 600.0)  # widened to the whole screen
    assert editor.final_image().size == (800, 600)
    editor._reset()
    assert editor.final_image().size == (300, 250)  # back to the area that was chosen
    editor.close()


def test_the_last_region_is_the_area_as_finally_adjusted_in_the_editor(shot_app):
    from bookscreenshot.gui.shot_editor import ScreenshotEditor

    shot_app.watermark_rules = []
    shot_app.prefs.set("shot_last_region", [200, 150, 500, 400])  # the area first chosen
    editor = ScreenshotEditor(
        shot_app, Image.new("RGB", (800, 600), "white"), shot_app.screenshots, lambda: None,
        initial_crop=(100.0, 100.0, 400.0, 350.0), region_origin=(100, 50),
    )
    pump(shot_app.root, 0.3)
    assert editor.screen_region() == (200, 150, 500, 400)
    editor.crop = (50.0, 20.0, 700.0, 500.0)  # widened in the editor
    assert editor.screen_region() == (150, 70, 800, 550)  # in screen coordinates
    editor.close()
    assert shot_app.prefs.get("shot_last_region") == [150, 70, 800, 550]  # "Repeat last region"

    other = ScreenshotEditor(  # an editor not opened from a region leaves it alone
        shot_app, Image.new("RGB", (800, 600), "white"), shot_app.screenshots, lambda: None
    )
    pump(shot_app.root, 0.2)
    other.crop = (0.0, 0.0, 10.0, 10.0)
    assert other.screen_region() is None
    other.close()
    assert shot_app.prefs.get("shot_last_region") == [150, 70, 800, 550]


# ------------------------------------------------------------------ shortcuts on the tiles


def page_with_service(shot_app, tmp_path, monkeypatch):
    service, listener = make_service(shot_app, tmp_path)
    shot_app.shortcuts = service
    service.apply_all()
    return make_page(shot_app, monkeypatch), service, listener


def test_every_tile_shows_its_own_shortcut_and_a_click_changes_it(shot_app, tmp_path, monkeypatch):
    from bookscreenshot.gui import screenshot_tab
    from bookscreenshot.hotkeys import parse
    from bookscreenshot.screenshots.modes import Mode

    page, service, _listener = page_with_service(shot_app, tmp_path, monkeypatch)
    shown = {mode: tile.chip.cget("text") for mode, tile in page.tiles.items()}
    assert shown[Mode.FULL] == "Ctrl+Alt+F1" and shown[Mode.REGION] == "Ctrl+Alt+F3"
    assert shown[Mode.DELAYED] == "Ctrl+Alt+F7" and len(set(shown.values())) == 7
    service.assign("shot_region", None)  # switched off: the tile says how to set one
    service.assign("shot_full", parse("F8"))
    page._refresh_shortcuts()
    assert page.tiles[Mode.REGION].chip.cget("text") == "Set shortcut"
    assert page.tiles[Mode.FULL].chip.cget("text") == "F8"
    service.problems["shot_all"] = "Another program is already using this shortcut."
    page._refresh_shortcuts()
    assert page.tiles[Mode.ALL].chip_role == "danger"  # a shortcut that does not work is red
    opened = []
    monkeypatch.setattr(screenshot_tab, "ShortcutDialog", lambda *args: opened.append(args[2]))
    page.tiles[Mode.REGION].chip.event_generate("<Button-1>")
    pump(shot_app.root, 0.1)
    assert opened == ["shot_region"]  # the click on the shortcut opens its window
    page.destroy()


def test_settings_keeps_only_the_capture_shortcuts(shot_app):
    from bookscreenshot.gui import settings_window

    assert [a.id for a in settings_window.SETTINGS_ACTIONS] == ["capture_start", "capture_stop"]


def test_the_window_comes_back_after_a_screenshot_only_when_asked(shot_app):
    from types import SimpleNamespace

    restored = []
    shot_app.tray_service = SimpleNamespace(restore=lambda: restored.append(True))
    controller = shot_app.screenshots
    assert controller.bring_back() is True  # on unless it is switched off
    shot_app.prefs.set("shot_bring_back", False)
    controller._bring_window_back()
    assert restored == []
    shot_app.prefs.set("shot_bring_back", True)
    assert controller.bring_back() is True
    controller._bring_window_back()
    assert restored == [True]


def test_the_picture_taken_brings_the_window_back_before_anything_opens(shot_app, monkeypatch):
    from types import SimpleNamespace

    from bookscreenshot.screenshots.modes import Mode

    order = []
    shot_app.tray_service = SimpleNamespace(restore=lambda: order.append("window"))
    shot_app.prefs.set("shot_bring_back", True)
    shot_app.prefs.set("shot_after", {"region": "edit", "full": "copy"})
    controller = shot_app.screenshots
    monkeypatch.setattr(controller, "open_editor", lambda *a, **k: order.append("editor"))
    controller._frozen, controller._frozen_origin = Image.new("RGB", (100, 100)), (0, 0)
    controller._region_chosen((10, 10, 50, 50))
    assert order == ["window", "editor"]  # the editor opens on top of the window
    order.clear()
    monkeypatch.setattr(controller, "copy", lambda img: order.append("copied") or "Copied")
    controller._deliver(Image.new("RGB", (10, 10)), Mode.FULL)
    assert order == ["window", "copied"]


def test_the_bring_back_switch_is_saved(shot_app, tmp_path, monkeypatch):
    page, _service, _listener = page_with_service(shot_app, tmp_path, monkeypatch)
    assert page.back_switch.get() is True  # on by default
    page._on_bring_back(False)
    assert shot_app.prefs.get("shot_bring_back") is False
    page._on_bring_back(True)
    assert shot_app.prefs.get("shot_bring_back") is True
    page.destroy()


def test_only_the_shortcut_text_is_clickable_not_the_space_beside(shot_app, tmp_path, monkeypatch):
    from bookscreenshot.gui import screenshot_tab
    from bookscreenshot.screenshots.modes import Mode

    page, _service, _listener = page_with_service(shot_app, tmp_path, monkeypatch)
    page.pack(fill="both", expand=True)
    shot_app.root.geometry("1000x700")
    pump(shot_app.root, 0.3)
    tile = page.tiles[Mode.FULL]
    chip = tile.chip
    assert chip.winfo_width() < tile.winfo_width() // 2  # the label is as wide as its text
    assert chip.pack_info()["fill"] == "none"
    opened = []
    monkeypatch.setattr(screenshot_tab, "ShortcutDialog", lambda *args: opened.append(args[2]))
    taken = []
    monkeypatch.setattr(page.controller, "take", lambda mode, **kw: taken.append(mode))
    tile.event_generate("<Button-1>", x=tile.winfo_width() - 8, y=chip.winfo_y() + 4)
    pump(shot_app.root, 0.1)
    assert opened == [] and taken == [Mode.FULL]  # beside the text: the screenshot button
    page.destroy()


def test_the_capture_thread_keeps_the_computer_awake_only_while_it_runs(tmp_path, monkeypatch):
    from bookscreenshot import keepawake
    from bookscreenshot.gui import engine as engine_module

    seen = []
    monkeypatch.setattr(keepawake, "set_state", lambda flags: seen.append(flags) or True)
    monkeypatch.setattr(
        engine_module, "KeepAwake",
        lambda enabled: keepawake.KeepAwake(enabled, lambda flags: seen.append(flags) or True),
    )
    request = engine_module.CaptureRequest(
        profile={}, total_pages=1, pause_pages=(), delay_ms=0, image_format="PNG",
        jpeg_quality=90, session_name="s", make_pdf=False, pdf_name="", keep_images=True,
    )
    job = engine_module.CaptureJob(request, None)
    monkeypatch.setattr(job, "_run", lambda: seen.append("running"))
    job.run()
    assert seen == [
        keepawake.ES_CONTINUOUS | keepawake.ES_SYSTEM_REQUIRED | keepawake.ES_DISPLAY_REQUIRED,
        "running", keepawake.ES_CONTINUOUS,
    ]
    seen.clear()
    request.keep_awake = False
    engine_module.CaptureJob(request, None).run()  # (its _run fails harmlessly: no profile)
    assert not any(isinstance(x, int) for x in seen)  # switched off: Windows is not told


def run_fake_capture(tmp_path, monkeypatch, **request_changes):
    """A 3-page capture with a pretend screen; returns the list of page-turn actions."""
    from types import SimpleNamespace

    import_app_modules()
    from bookscreenshot.gui import engine as engine_module

    class Listener:
        def __init__(self, on_press=None):
            pass

        def start(self):
            pass

        def stop(self):
            pass

        def join(self, timeout=None):
            pass

    turns = []
    fake_gui = SimpleNamespace(
        screenshot=lambda: Image.new("RGB", (400, 300), (240, 240, 230)),
        size=lambda: (400, 300), position=lambda: (200, 150), FailSafeException=RuntimeError,
        press=lambda key: turns.append(("key", key)),
    )
    monkeypatch.setattr(engine_module, "pyautogui", fake_gui)
    monkeypatch.setattr(
        engine_module, "keyboard",
        SimpleNamespace(Key=SimpleNamespace(esc="esc"), Listener=Listener),
    )
    monkeypatch.setattr(engine_module.legacy, "bring_reader_to_front", lambda *a, **k: None)
    monkeypatch.setattr(
        engine_module.legacy, "safe_click", lambda x, y: turns.append(("click", (x, y)))
    )
    monkeypatch.setattr(engine_module.legacy, "INITIAL_DELAY_SECONDS", 0)
    monkeypatch.setattr(engine_module.time, "sleep", lambda _s: None)
    fields = dict(
        profile={"name": "t", "crop": (0, 0, 300, 200), "activate": (10, 10), "turn": (390, 150)},
        total_pages=3, pause_pages=(), delay_ms=0, image_format="JPEG", jpeg_quality=90,
        session_name="turn_test", make_pdf=False, pdf_name="", keep_images=True,
        captures_dir=str(tmp_path / "caps"), pdf_dir="", corner_stop=False, keep_awake=False,
    )  # fmt: skip
    fields.update(request_changes)
    request = engine_module.CaptureRequest(**fields)
    job = engine_module.CaptureJob(request, None)
    job._run()
    assert job.result.captured == 3 and job.result.error is None
    return turns


def test_pages_are_turned_by_clicking_unless_a_key_is_chosen(tmp_path, monkeypatch):
    turns = run_fake_capture(tmp_path, monkeypatch)
    assert turns == [("click", (390, 150))] * 2  # between the 3 pages, no key presses


def test_pages_can_be_turned_with_an_arrow_key(tmp_path, monkeypatch):
    for key in ("left", "right", "up", "down"):
        turns = run_fake_capture(tmp_path / key, monkeypatch, turn_key=key)
        assert turns == [("key", key)] * 2  # no mouse click at all


def test_an_unknown_key_falls_back_to_clicking(tmp_path, monkeypatch):
    turns = run_fake_capture(tmp_path, monkeypatch, turn_key="enter")
    assert turns == [("click", (390, 150))] * 2


def test_the_app_remembers_how_pages_are_turned():
    from types import SimpleNamespace

    import_app_modules()
    from bookscreenshot.gui.app import App

    saved = {}
    stub = SimpleNamespace(
        turn_mode="click", turn_key="left", prefs=SimpleNamespace(set=saved.__setitem__)
    )
    assert App.effective_turn_key(stub) == ""  # clicking: no key
    App.set_turn_mode(stub, "key")
    assert App.effective_turn_key(stub) == "left" and saved["turn_mode"] == "key"
    App.set_turn_key(stub, "right")  # the reversed direction
    assert App.effective_turn_key(stub) == "right" and saved["turn_key"] == "right"
    App.set_turn_key(stub, "enter")  # not an arrow key: ignored
    assert stub.turn_key == "right"
    App.set_turn_mode(stub, "nonsense")
    assert App.effective_turn_key(stub) == ""


def test_the_turn_key_and_keep_awake_are_kept_in_the_session_for_resuming():
    import_app_modules()
    from bookscreenshot.gui.engine import TURN_KEYS, request_from_session
    from bookscreenshot.sessions import SessionRecord

    assert TURN_KEYS == ("left", "right", "up", "down")

    def record(**settings):
        return SessionRecord(
            id="a", name="n", status="stopped", created="", updated="", session_dir="d",
            total_pages=10, captured=4, image_format="JPEG", profile={"name": "p"},
            settings=settings,
        )  # fmt: skip

    resumed = request_from_session(record(turn_key="right", keep_awake=False), start_page=5)
    assert resumed.turn_key == "right" and resumed.keep_awake is False
    old = request_from_session(record())  # sessions saved before these options existed
    assert old.turn_key == "" and old.keep_awake is True
    assert request_from_session(record(turn_key="enter")).turn_key == ""  # not an arrow key


def test_png_with_a_short_delay_shows_a_warning(shot_app):
    import tkinter as tk
    from types import SimpleNamespace

    import_app_modules()
    from bookscreenshot.gui import app as app_module
    from bookscreenshot.gui.app import App

    hint = shot_app._label(shot_app.root, "", role="danger")
    stub = SimpleNamespace(png_hint=hint, delay_var=tk.StringVar(value="300"), format="PNG")
    App._update_png_hint(stub)
    assert "raise the page-turn delay" in hint.cget("text") and hint.winfo_manager() == "pack"
    assert str(app_module.PNG_SAFE_DELAY_MS) in hint.cget("text")
    stub.delay_var.set(str(app_module.PNG_SAFE_DELAY_MS))  # long enough: no warning
    App._update_png_hint(stub)
    assert hint.winfo_manager() == ""
    stub.delay_var.set("100")
    stub.format = "JPEG"  # other formats save quickly: no warning
    App._update_png_hint(stub)
    assert hint.winfo_manager() == ""
    stub.format, stub.delay_var = "PNG", tk.StringVar(value="")  # an empty box: the default delay
    App._update_png_hint(stub)
    assert hint.winfo_manager() == "pack"


def test_a_finished_capture_brings_the_window_back_or_shows_a_notice(shot_app, monkeypatch):
    from types import SimpleNamespace

    import_app_modules()
    from bookscreenshot.gui import app as app_module
    from bookscreenshot.gui.app import App

    fronted, notices, restored = [], [], []
    monkeypatch.setattr(app_module, "bring_to_front", lambda widget: fronted.append(widget))
    monkeypatch.setattr(
        app_module, "NoticeWindow",
        lambda app, title, text, button, second=None: notices.append((title, text, second)),
    )
    stub = SimpleNamespace(
        root=shot_app.root, finish_bring_back=True,
        tray_service=SimpleNamespace(restore=lambda: restored.append(True)),
    )
    lines = ["12 of 12 pages captured.", "PDF created: book.pdf", "", "Screenshots kept.", "x"]
    App._announce_finish(stub, "Capture complete", lines)  # the usual: the window comes back
    assert fronted == [shot_app.root] and notices == []
    stub.finish_bring_back = False  # switched off: a small notice, the window stays put
    App._announce_finish(stub, "Capture complete", lines)
    assert len(fronted) == 1 and len(notices) == 1
    title, text, second = notices[0]
    assert title == "Capture complete"
    assert text == "12 of 12 pages captured.\nPDF created: book.pdf\nScreenshots kept."
    assert second[0] == "Show window"
    second[1]()
    assert restored == [True]  # "Show window" brings the window back


def test_the_notice_can_offer_a_second_choice(shot_app):
    from bookscreenshot.gui.notice import NoticeWindow

    chosen = []
    window = NoticeWindow(
        shot_app, "Done", "All finished.", second=("Show window", lambda: chosen.append("show"))
    )
    pump(shot_app.root, 0.1)
    buttons = {w.text: w for w in all_widgets(window) if hasattr(w, "text")}
    assert set(buttons) == {"OK", "Show window"}
    buttons["Show window"].command()
    assert chosen == ["show"] and not window.winfo_exists()  # it closes, then acts


def test_importing_settings_asks_first_then_replaces_and_restarts(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace

    import_app_modules()
    from bookscreenshot import settings_transfer
    from bookscreenshot.gui import app as app_module
    from bookscreenshot.gui.app import App

    good = tmp_path / "good.json"
    good.write_text(
        json.dumps({"marker": settings_transfer.MARKER, "format": 1, "settings": {"x": 1}}),
        encoding="utf-8",
    )
    said, dialogs, applied, restarted = [], [], [], []
    monkeypatch.setattr(
        settings_transfer, "apply_import", lambda config, data: applied.append(data)
    )
    monkeypatch.setattr(
        app_module, "Dialog",
        lambda app, title, text, buttons, **kw: dialogs.append((text, kw["on_result"])),
    )
    stub = SimpleNamespace(
        job=None, root=None, _say=lambda heading, text: said.append(text),
        restart=lambda: restarted.append(True),
    )
    stub._finish_import = lambda data: App._finish_import(stub, data)
    monkeypatch.setattr(app_module.filedialog, "askopenfilename", lambda **kw: "")
    App.import_settings(stub)  # canceled in the file window: nothing happens
    assert said == [] and dialogs == []
    monkeypatch.setattr(app_module.filedialog, "askopenfilename", lambda **kw: str(tmp_path / "no"))
    App.import_settings(stub)
    assert "could not be found" in said[-1] and dialogs == []
    monkeypatch.setattr(app_module.filedialog, "askopenfilename", lambda **kw: str(good))
    App.import_settings(stub)
    assert "replaces your current settings" in dialogs[0][0] and applied == []  # asks first
    dialogs[0][1]("no")
    assert applied == [] and restarted == []
    dialogs[0][1]("go")
    assert applied[0]["settings"] == {"x": 1} and restarted == [True]
    stub.job = SimpleNamespace(is_alive=lambda: True)  # never while a capture runs
    dialogs.clear()
    App.import_settings(stub)
    assert dialogs == []


def test_exporting_settings_writes_the_chosen_file(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace

    import_app_modules()
    from bookscreenshot import settings_transfer
    from bookscreenshot.gui import app as app_module
    from bookscreenshot.gui.app import App

    said = []
    stub = SimpleNamespace(root=None, _say=lambda heading, text: said.append(text))
    target = tmp_path / "out.json"
    monkeypatch.setattr(app_module.filedialog, "asksaveasfilename", lambda **kw: str(target))
    monkeypatch.setattr(
        settings_transfer, "build_export",
        lambda config, program: {"marker": settings_transfer.MARKER, "format": 1, "settings": {}},
    )
    App.export_settings(stub)
    assert json.loads(target.read_text(encoding="utf-8"))["format"] == 1
    assert str(target) in said[-1]
    monkeypatch.setattr(app_module.filedialog, "asksaveasfilename", lambda **kw: "")
    said.clear()
    App.export_settings(stub)  # canceled
    assert said == []
    monkeypatch.setattr(
        app_module.filedialog, "asksaveasfilename", lambda **kw: str(tmp_path / "no" / "x.json")
    )
    App.export_settings(stub)  # a folder that does not exist: explained, no crash
    assert "could not be written" in said[-1]


# ------------------------------------------------------------------ one-line name box


def make_entry(shot_app, text="", width=300):
    import tkinter as tk

    from bookscreenshot.gui.rtl_text import RtlEntry

    holder = tk.Frame(shot_app.root, width=width, height=60)
    holder.pack_propagate(False)
    holder.pack(side="top")
    variable = tk.StringVar(value=text)
    entry = RtlEntry(holder, shot_app, variable)
    entry.pack(fill="x")
    pump(shot_app.root, 0.2)
    return entry, variable


def test_a_name_box_and_its_variable_follow_each_other(shot_app):
    entry, variable = make_entry(shot_app, "Capture_1")
    assert entry.get_text() == "Capture_1"
    entry.insert_text("کتاب")  # typed: the variable gets it
    assert variable.get() == "Capture_1کتاب"
    variable.set("نام تازه")  # changed by the program: the box shows it
    assert entry.get_text() == "نام تازه"
    variable.set("كي")  # Arabic letters become Persian in the box and in the variable
    assert entry.get_text() == "کی" and variable.get() == "کی"
    entry.destroy()


def test_a_name_box_stays_on_one_line_and_has_a_limit(shot_app):
    entry, variable = make_entry(shot_app)
    entry.insert_text("a\nb\r\nc")  # a pasted line break becomes a space
    assert entry.get_text() == "a b c" and len(entry.rows) == 1
    assert key(entry, "Return", "\r") is None  # Enter is left to the window (its default button)
    assert key(entry, "Up") is None and key(entry, "Down") is None
    entry.set_text("x" * 300)
    assert len(entry.get_text()) == entry.NAME_LENGTH
    assert variable.get() == "" or len(variable.get()) <= entry.NAME_LENGTH
    entry.destroy()


def test_a_disabled_name_box_does_not_react(shot_app):
    entry, variable = make_entry(shot_app, "Fidibo EPUB/Text")
    entry.set_enabled(False)
    assert key(entry, "a", "a") is None and entry.get_text() == "Fidibo EPUB/Text"
    entry._on_double(type("E", (), {"x": 20, "y": 10, "state": 0})())
    assert entry.selected_text() == ""
    palette = shot_app.themer.p
    assert entry._text_color(palette) == palette["muted"]
    entry.set_enabled(True)
    assert entry._text_color(palette) == palette["text"]
    key(entry, "b", "b")
    assert variable.get() == "Fidibo EPUB/Textb"
    entry.destroy()


def test_a_long_name_scrolls_sideways_to_keep_the_cursor_in_view(shot_app):
    entry, _variable = make_entry(shot_app, width=200)
    entry.set_text("Persian and English name that is much longer than the box is wide " * 2)
    assert entry.scroll_x > 0  # the end of the name is shown
    x = entry._edge(entry.rows[0], entry.cursor, entry.lead)
    assert 0 <= x <= entry.winfo_width()
    entry._move_to(0, False)  # Home: back to the start
    assert entry.scroll_x == 0
    entry.set_text("کوتاه")  # a short name needs no scrolling
    assert entry.scroll_x == 0
    entry.destroy()


def test_the_double_click_in_a_name_box_selects_a_word_and_triple_the_whole_name(shot_app):
    from types import SimpleNamespace

    entry, _variable = make_entry(shot_app, "کتاب خوب")
    row = entry.rows[0]
    middle = entry.pad_y + entry.line_height // 2
    first = SimpleNamespace(x=row.lefts[-1] + row.widths[-1] / 2, y=middle, state=0)
    entry._on_double(first)
    assert entry.selected_text() == "کتاب"
    entry._on_triple(first)
    assert entry.selected_text() == "کتاب خوب"
    entry.destroy()


def test_persian_names_make_persian_files_and_a_pdf(tmp_path, monkeypatch):
    run_fake_capture(
        tmp_path, monkeypatch, session_name="کتاب‌خانه ملی", make_pdf=True, pdf_name="کتاب من",
        pdf_dir=str(tmp_path / "pdf"), image_format="PNG",
    )
    folders = [p.name for p in (tmp_path / "caps").iterdir()]
    assert any("کتاب‌خانه ملی" in name for name in folders)  # the half-space is kept
    pdf = tmp_path / "pdf" / "کتاب من.pdf"
    assert pdf.exists() and pdf.stat().st_size > 0


# ------------------------------------------------------------------ zoom in the editor


def make_zoom_editor(shot_app, size=(2400, 1600)):
    from bookscreenshot.gui.shot_editor import ScreenshotEditor

    shot_app.watermark_rules = []
    image = Image.new("RGB", size, "white")
    ImageDraw.Draw(image).rectangle((size[0] // 2 - 40, size[1] // 2 - 40, size[0] // 2 + 40,
                                     size[1] // 2 + 40), fill="red")  # fmt: skip
    editor = ScreenshotEditor(shot_app, image, shot_app.screenshots, lambda: None)
    pump(shot_app.root, 0.4)
    return editor


def test_zoom_enlarges_around_the_pointer_and_keeps_that_point_still(shot_app):
    editor = make_zoom_editor(shot_app)
    start = editor.scale_k
    assert editor.zoom == 1.0 and start == editor.fit_k < 1.0
    at = (editor.canvas.winfo_width() * 0.3, editor.canvas.winfo_height() * 0.4)
    before = editor._to_image(*at)
    editor.zoom_by(4.0, at)  # (big enough that the picture is larger than the window both ways)
    assert editor.scale_k == pytest.approx(start * 4.0)
    after = editor._to_image(*at)
    assert after[0] == pytest.approx(before[0], abs=1.5)  # the point under the pointer stayed
    assert after[1] == pytest.approx(before[1], abs=1.5)
    assert editor.zoom_label.cget("text") == f"{round(editor.scale_k * 100)}%"
    editor.close()


def test_zoom_has_limits_and_returns_to_fit_and_to_actual_size(shot_app):
    from bookscreenshot.gui.shot_editor import MAX_SCALE

    editor = make_zoom_editor(shot_app)
    fit = editor.fit_k
    editor.zoom_by(10_000)
    assert editor.scale_k == MAX_SCALE  # never enlarged without end
    editor.zoom_by(1 / 10_000)
    assert editor.scale_k == pytest.approx(fit)  # never smaller than the whole picture
    editor.zoom_actual()
    assert editor.scale_k == pytest.approx(1.0) and editor.zoom_label.cget("text") == "100%"
    editor.zoom_fit()
    assert editor.zoom == 1.0 and editor.scale_k == pytest.approx(fit)
    editor.close()


def test_only_the_visible_part_is_drawn_so_big_zooms_stay_fast(shot_app):
    editor = make_zoom_editor(shot_app, (6000, 4000))
    editor.zoom_by(10_000)  # as far as it goes
    from bookscreenshot.gui.shot_editor import MAX_SCALE

    slack = 2 * MAX_SCALE  # a partly visible picture pixel at each edge is drawn whole
    assert editor.photo.width() <= editor.canvas.winfo_width() + slack
    assert editor.photo.height() <= editor.canvas.winfo_height() + slack
    editor.close()


def test_an_enlarged_picture_can_be_moved_but_not_lost(shot_app):
    editor = make_zoom_editor(shot_app)
    editor._pan_to(-500, -500)  # a fitted picture does not move
    centered = editor.offset
    editor.zoom_actual()
    zoomed_offset = editor.offset
    editor._pan_to(zoomed_offset[0] - 300, zoomed_offset[1] - 200)
    assert editor.offset != zoomed_offset
    editor._pan_to(-10**6, -10**6)  # dragged far away: it stops at the edge, with a margin
    width, height = editor.canvas.winfo_width(), editor.canvas.winfo_height()
    assert editor.offset[0] == pytest.approx(width - editor.image.width * editor.scale_k - 16)
    assert editor.offset[1] == pytest.approx(height - editor.image.height * editor.scale_k - 16)
    editor._pan_to(10**6, 10**6)
    assert editor.offset == (16.0, 16.0)
    editor.zoom_fit()
    assert editor.offset == centered  # fitted again: centered as before
    editor.close()


def test_the_crop_frame_and_the_result_stay_right_while_zoomed(shot_app):
    editor = make_zoom_editor(shot_app)
    editor.zoom_by(3.0, (300, 200))
    editor.crop = (1000.0, 700.0, 1400.0, 1000.0)
    left, top, right, bottom = editor._canvas_rect()
    back = editor._to_image(left, top), editor._to_image(right, bottom)
    assert back[0] == pytest.approx((1000.0, 700.0)) and back[1] == pytest.approx((1400.0, 1000.0))
    assert editor.final_image().size == (400, 300)  # zoom never changes what is saved
    editor._reset()
    editor.zoom_fit()
    assert editor.final_image().size == (2400, 1600)
    editor.close()


def test_ctrl_wheel_zooms_and_the_wheel_moves_the_picture(shot_app, monkeypatch):
    from types import SimpleNamespace

    editor = make_zoom_editor(shot_app)
    canvas = editor.canvas
    monkeypatch.setattr(editor, "winfo_containing", lambda x, y: canvas)

    def wheel(delta, state=0):
        x, y = canvas.winfo_rootx() + 100, canvas.winfo_rooty() + 100
        editor._on_wheel(SimpleNamespace(x_root=x, y_root=y, delta=delta, num=0, state=state))

    start = editor.scale_k
    wheel(120, state=0x4)  # Ctrl + wheel up: closer
    assert editor.scale_k > start
    closer = editor.scale_k
    wheel(-120, state=0x4)
    assert editor.scale_k < closer
    editor.zoom_by(4.0)
    ox, oy = editor.offset
    wheel(-120)  # the wheel moves the enlarged picture up and down
    assert editor.offset[1] < oy and editor.offset[0] == ox
    wheel(-120, state=0x1)  # with Shift: sideways
    assert editor.offset[0] < ox
    monkeypatch.setattr(editor, "winfo_containing", lambda x, y: None)  # the pointer is elsewhere
    before = editor.scale_k
    wheel(120, state=0x4)
    assert editor.scale_k == before
    editor.close()


def test_editor_help_opens_once_and_closes_without_closing_the_editor(shot_app):
    editor = make_editor(shot_app)
    editor.show_help()
    first = editor.help_window
    editor.show_help()
    assert editor.help_window is first
    text = first.box.get("1.0", "end")
    assert "Ctrl and scroll" in text and "asks first" in text and "without asking" in text
    pump(shot_app.root, 0.3)
    first.box.focus_force()
    first.box.event_generate("<Escape>")
    pump(shot_app.root, 0.3)
    assert not first.winfo_exists() and editor.winfo_exists()
    editor.show_help()
    assert editor.help_window is not first
    editor.close()


@pytest.mark.parametrize(
    "button, switch, shows", [(True, True, True), (True, False, False), (False, True, False)]
)
def test_only_a_button_click_shows_the_window_again(shot_app, monkeypatch, button, switch, shows):
    from types import SimpleNamespace

    from bookscreenshot.gui import screenshot_flow

    shown = []
    shot_app.tray_service = SimpleNamespace(restore=lambda: shown.append("taken"))
    monkeypatch.setattr(screenshot_flow, "bring_to_front", lambda _w: shown.append("closed"))
    shot_app.prefs.set("shot_bring_back", switch)
    controller = shot_app.screenshots
    controller._restore, controller._was_visible = button, True
    controller._bring_window_back()  # the picture is taken
    controller._done()  # the editor or the question is closed
    assert shown == (["taken", "closed"] if shows else [])


def test_a_cancelled_button_screenshot_still_shows_the_window(shot_app, monkeypatch):
    from bookscreenshot.gui import screenshot_flow

    shown = []
    monkeypatch.setattr(screenshot_flow, "bring_to_front", lambda _w: shown.append(True))
    shot_app.prefs.set("shot_bring_back", False)
    controller = shot_app.screenshots
    controller._restore, controller._was_visible = True, True
    controller._finish_without_picture("Screenshot canceled.")
    assert shown == [True]


def test_page_turning_is_chosen_on_the_capture_tab(shot_app):
    import tkinter as tk
    import types
    from types import MethodType

    from bookscreenshot.gui.app import App

    for name in (
        "_build_turn_controls", "_piece", "_on_turn_mode", "_show_turn_key_row",
        "_show_dynamic_fields",
        "set_turn_mode", "set_turn_key", "effective_turn_key",
    ):  # fmt: skip
        setattr(shot_app, name, MethodType(getattr(App, name), shot_app))
    shot_app.turn_mode, shot_app.turn_key = "click", "left"
    body = tk.Frame(shot_app.root)
    shot_app.dynamic_row = tk.Frame(body)
    shot_app.free = types.SimpleNamespace(
        add=lambda _key, w, home, **kw: w.pack(in_=home, **kw) or w
    )
    shot_app._build_turn_controls(body)
    assert not shot_app.turn_key_box.winfo_manager()
    shot_app._on_turn_mode("key")
    assert shot_app.turn_key_box.winfo_manager() and shot_app.effective_turn_key() == "left"
    shot_app._show_dynamic_fields(True)  # the optional fields stay above the turn controls
    assert body.pack_slaves() == [shot_app.dynamic_row, shot_app.turn_box]
    shot_app._on_turn_mode("click")
    assert not shot_app.turn_key_box.winfo_manager() and shot_app.effective_turn_key() == ""
    body.destroy()


# ---- Done asks before closing a picture that was neither saved nor copied -------------------


def watch_done_question(monkeypatch):
    from bookscreenshot.gui import shot_editor

    asked = []
    monkeypatch.setattr(shot_editor, "Dialog", lambda *a, **k: asked.append((a, k)))
    return asked


def fake_saving(editor, works=True):
    def action(*_a, **_k):
        editor.controller.last_ok = works
        return "Saved x.png" if works else "Could not save"

    editor.controller.save = action
    editor.controller.save_as = action
    editor.controller.copy = action


def test_done_asks_when_the_picture_was_not_kept(shot_app, monkeypatch):
    asked = watch_done_question(monkeypatch)
    editor = make_editor(shot_app)
    editor.done()
    assert len(asked) == 1 and editor.winfo_exists()
    buttons = asked[0][0][3]
    assert [key for _label, key, _kind in buttons] == ["save", "close", "stay"]
    assert asked[0][1]["default"] == "save" and asked[0][1]["cancel"] == "stay"
    editor.close()


def test_done_answers_close_stay_and_save(shot_app, monkeypatch):
    watch_done_question(monkeypatch)
    editor = make_editor(shot_app)
    editor._done_answer("stay")
    assert editor.winfo_exists()
    fake_saving(editor, works=False)
    editor._done_answer("save")
    assert editor.winfo_exists()  # the save failed: stay and let the message be seen
    fake_saving(editor, works=True)
    editor._done_answer("save")
    assert not editor.winfo_exists()
    other = make_editor(shot_app)
    other._done_answer("close")
    assert not other.winfo_exists()


@pytest.mark.parametrize("action", ["_save", "_save_as", "_copy"])
def test_done_does_not_ask_after_saving_or_copying(shot_app, monkeypatch, action):
    asked = watch_done_question(monkeypatch)
    editor = make_editor(shot_app)
    fake_saving(editor)
    getattr(editor, action)()
    editor.done()
    assert asked == [] and not editor.winfo_exists()


def test_done_asks_again_after_a_change_or_a_failed_save(shot_app, monkeypatch):
    asked = watch_done_question(monkeypatch)
    editor = make_editor(shot_app)
    fake_saving(editor)
    editor._save()
    editor.crop = (50.0, 40.0, 250.0, 190.0)
    editor.done()
    assert len(asked) == 1
    editor._save()
    editor.done()
    assert len(asked) == 1 and not editor.winfo_exists()
    other = make_editor(shot_app)
    fake_saving(other, works=False)
    other._save()
    other.done()
    assert len(asked) == 2
    other.close()


def test_escape_and_the_window_close_button_do_not_ask(shot_app, monkeypatch):
    asked = watch_done_question(monkeypatch)
    editor = make_editor(shot_app)
    editor.event_generate("<Escape>")
    pump(shot_app.root, 0.1)
    assert asked == [] and not editor.winfo_exists()
    other = make_editor(shot_app)
    other.close()
    assert asked == [] and not other.winfo_exists()


# ---- the Output card's folder buttons, the Settings page without folders, About ------------


def test_folder_button_is_square_and_runs_its_command(shot_app):
    from bookscreenshot.gui.widgets import FolderButton

    calls = []
    button = FolderButton(
        shot_app.root, shot_app.themer, shot_app.scale, lambda: calls.append("browse"), height=34
    )
    button.pack()
    shot_app.root.update()
    assert button.winfo_width() == button.winfo_height() == round(34 * shot_app.scale)
    button._invoke()
    assert calls == ["browse"]
    button.destroy()


def folder_stub(tmp_path, **fields):
    from types import SimpleNamespace

    import_app_modules()
    from bookscreenshot.gui.app import App

    chosen = []
    stub = SimpleNamespace(
        captures_dir="", pdf_dir="", root=None, default_captures_dir=lambda: str(tmp_path),
        set_folder=lambda kind, path: chosen.append((kind, path)), **fields,
    )
    return App, stub, chosen


def test_folder_buttons_choose_the_screenshot_and_pdf_folders(tmp_path, monkeypatch):
    import os
    from tkinter import filedialog

    App, stub, chosen = folder_stub(tmp_path)
    asked = []

    def ask(**kwargs):
        asked.append(kwargs)
        return "C:/Books/Persian"

    monkeypatch.setattr(filedialog, "askdirectory", ask)
    App.pick_folder(stub, "captures")
    App.pick_folder(stub, "pdf")
    path = os.path.normpath("C:/Books/Persian")
    assert chosen == [("captures", path), ("pdf", path)]
    assert asked[0]["initialdir"] == str(tmp_path)  # starts at the default Captures folder
    assert "screenshots" in asked[0]["title"] and "PDF" in asked[1]["title"]
    stub.captures_dir = "D:/Mine"
    App.pick_folder(stub, "pdf")
    assert asked[2]["initialdir"] == "D:/Mine"  # the PDF dialog starts where the pictures go
    monkeypatch.setattr(filedialog, "askdirectory", lambda **kwargs: "")  # canceled
    App.pick_folder(stub, "captures")
    assert len(chosen) == 3


def test_where_lines_name_the_folders_and_offer_the_default_only_when_one_is_chosen(tmp_path):
    from types import SimpleNamespace

    App, stub, _ = folder_stub(tmp_path)

    class Link:
        shown = False

        def pack(self, **_kw):
            self.shown = True

        def pack_forget(self):
            self.shown = False

    stub.name_var = SimpleNamespace(get=lambda: " Book ")
    stub._full_name = lambda name: name
    stub.saved_label = SimpleNamespace(configure=lambda text: setattr(stub, "shots_text", text))
    stub.pdf_saved_label = SimpleNamespace(configure=lambda text: setattr(stub, "pdf_text", text))
    stub.shots_reset, stub.pdf_reset = Link(), Link()
    stub._update_estimate = lambda: None
    stub._output_ready = True
    App._update_saved_label(stub)
    assert "Book" in stub.shots_text and str(tmp_path) in stub.shots_text
    assert stub.pdf_text == "PDF next to the screenshots"
    assert not stub.shots_reset.shown and not stub.pdf_reset.shown
    stub.captures_dir, stub.pdf_dir = "D:/Mine", "E:/PDFs"
    App._update_saved_label(stub)
    assert stub.shots_text.startswith("Screenshots in") and "D:/Mine" in stub.shots_text
    assert "E:/PDFs" in stub.pdf_text and stub.shots_reset.shown and stub.pdf_reset.shown
    stub._output_ready = False  # still being built: nothing happens
    stub.shots_text = ""
    App._update_saved_label(stub)
    assert stub.shots_text == ""


def test_turning_the_pdf_off_hides_its_cells_and_turning_it_on_brings_them_back(tmp_path):
    App, stub, _ = folder_stub(tmp_path)
    log = []

    class Cell:
        def __init__(self, name):
            self.name = name

        def set_note(self, note):
            log.append(("hide" if note else "show", self.name))

    stub._update_estimate = lambda: None
    stub.items = {f"capture.output.{k}": Cell(k) for k in ("pdf_name", "watermark", "keep")}
    App._on_pdf_toggled(stub, False)
    assert log == [("hide", "pdf_name"), ("hide", "watermark"), ("hide", "keep")]
    log.clear()
    App._on_pdf_toggled(stub, True)
    assert log == [("show", "pdf_name"), ("show", "watermark"), ("show", "keep")]


def test_settings_no_longer_has_default_output_folders_and_about_opens_links(monkeypatch):
    import webbrowser
    from types import SimpleNamespace

    import_app_modules()
    import bookscreenshot
    from bookscreenshot.gui import settings_window

    window = settings_window.SettingsPage
    assert not any("folder" in name and name.startswith("_build") for name in dir(window))
    assert "github.com/RootlessMind/BookScreenshot" in bookscreenshot.REPO_URL
    assert bookscreenshot.ISSUES_URL.endswith("/issues")
    opened = []
    monkeypatch.setattr(webbrowser, "open", lambda url: opened.append(url))
    window.open_link(SimpleNamespace(), bookscreenshot.REPO_URL)
    assert opened == [bookscreenshot.REPO_URL]
    monkeypatch.setattr(webbrowser, "open", lambda url: (_ for _ in ()).throw(OSError("none")))
    window.open_link(SimpleNamespace(), bookscreenshot.REPO_URL)  # no browser: no crash


def test_a_long_save_path_is_shown_whole_from_its_beginning():
    import tkinter as tk
    import tkinter.font as tkfont
    from types import SimpleNamespace

    import_app_modules()
    from bookscreenshot.gui.rtl_text import RtlLabel

    root = tk.Tk()
    try:
        app = SimpleNamespace(
            scale=1.0,
            fonts=SimpleNamespace(small=tkfont.Font(root=root, size=9)),
            themer=SimpleNamespace(
                track=lambda *a, **k: None,
                p={"muted": "#888888", "surface": "#ffffff"},
            ),
        )
        path = "Screenshots in  C:\\Users\\Someone\\Downloads\\BookScreenshot-0.1.1-beta" * 3
        label = RtlLabel(root, app)
        label.configure(width=10)
        label.pack(fill="x")
        root.geometry("260x400")
        label.configure(text=path)
        root.update()
        assert len(label.rows) > 2 and label.top == 0
        assert label.rows[0].start == 0 and label.rows[-1].end == len(path)
        assert label.winfo_height() >= len(label.rows) * label.line_height
        label.configure(text="short")  # and it shrinks back
        root.update()
        assert len(label.rows) == 1 and label.winfo_height() < 2 * label.line_height + 8
    finally:
        root.destroy()


def test_dialog_links_open_on_click_and_can_be_selected_and_copied(shot_app, monkeypatch):
    import webbrowser
    from types import SimpleNamespace

    from bookscreenshot.gui import dialogs

    opened = []
    monkeypatch.setattr(webbrowser, "open", opened.append)
    url = "https://github.com/py-pdf/pypdf"
    dialog = dialogs.Dialog(
        shot_app, "Title", "Message", [("OK", "ok", "primary")], links=[("pypdf project", url)]
    )
    (field,) = dialog.links
    dialog.update()
    assert field.get() == url and str(field.cget("state")) == "readonly"
    click = SimpleNamespace(x=2, y=2)
    field._click(click)
    assert opened == [url]
    field.selection_range(0, 5)
    field._click(click)  # the end of a drag: text was selected, nothing opens
    assert opened == [url]
    monkeypatch.setattr(dialogs.sys, "platform", "win32")
    persian = SimpleNamespace(keycode=ord("C"), keysym="??")  # the key that is C in English
    assert field._control_key(persian) == "break"
    assert field.clipboard_get() == url[:5]
    field.selection_clear()
    field._control_key(persian)
    assert field.clipboard_get() == url
    assert field._enter(None) == "break" and opened == [url, url]
    assert dialog.winfo_exists()  # Enter on a link does not press the dialog's button
    dialog.destroy()


def test_about_links_can_be_copied(shot_app):
    from types import SimpleNamespace

    import bookscreenshot
    from bookscreenshot.gui.dialogs import LinkField
    from bookscreenshot.gui.settings_window import SettingsPage
    from bookscreenshot.gui.widgets import CopyIcon

    body = tk.Frame(shot_app.root)
    window = SimpleNamespace(app=shot_app, _section=lambda *_: body, open_link=lambda _: None)
    body.pack()
    SettingsPage._build_about(window)
    shot_app.root.update()

    def walk(widget):
        for child in widget.winfo_children():
            yield child
            yield from walk(child)

    widgets = list(walk(body))
    (field,) = [w for w in widgets if isinstance(w, LinkField)]
    assert field.url == bookscreenshot.REPO_URL and bookscreenshot.REPO_URL.endswith(field.get())
    copies = [w for w in widgets if isinstance(w, CopyIcon)]
    assert len(copies) == 2
    for icon, url in zip(copies, (bookscreenshot.RELEASES_URL, bookscreenshot.ISSUES_URL)):
        icon.event_generate("<Button-1>")
        shot_app.root.update()
        assert icon.clipboard_get() == url and icon.copied


def test_typed_folders_are_checked_and_created_only_after_a_yes(shot_app, tmp_path):
    from bookscreenshot.gui.dialogs import Dialog

    def dialogs():
        shot_app.root.update()
        return [w for w in shot_app.root.winfo_children() if isinstance(w, Dialog)]

    from bookscreenshot.gui.screenshot_tab import ScreenshotPage

    hidden: set[str] = set()
    shot_app.is_prompt_hidden = hidden.__contains__
    shot_app.set_prompt_hidden = lambda prompt, value: hidden.add(prompt)
    page = ScreenshotPage(shot_app.root, shot_app)
    page.pack(fill="both", expand=True)
    box = page.folder_box

    def type_in(text):
        page._folder_text.set(text)
        return box.commit()

    def saved():
        return str(shot_app.prefs.get("shot_folder", "") or "")

    shot_app.root.update()
    box.draw()  # the box really draws (a name clash with Tk once left it blank)
    assert box.find_all()
    # a folder that exists is taken as it is, also with the quotes of "Copy as path"
    assert type_in(f'"{tmp_path}"') and saved() == str(tmp_path) and box.text == str(tmp_path)

    # "No" keeps the old folder and creates nothing
    missing = tmp_path / "کتاب‌های من" / "书"
    assert not type_in(str(missing))
    (question,) = dialogs()
    question._choose("no")
    assert saved() == str(tmp_path) and not missing.exists() and box.text == str(tmp_path)

    # "Yes" creates it, letter for letter, then goes on with what was waiting
    went_on: list[bool] = []
    page._folder_text.set(str(missing))
    assert not box.commit(then=lambda: went_on.append(True))
    assert not box.commit() and len(dialogs()) == 1  # never two questions
    dialogs()[0]._choose("yes")
    assert missing.is_dir() and saved() == str(missing) and went_on == [True]

    # "Don't show this again": later folders are created without asking
    second, third = tmp_path / "second", tmp_path / "third"
    assert not type_in(str(second))
    (question,) = dialogs()
    question._check.toggle()
    question._choose("yes")
    assert type_in(str(third)) and third.is_dir() and not dialogs()

    # not a full path, or a file: a message, and nothing changes
    a_file = tmp_path / "a.txt"
    a_file.write_text("x")
    for wrong in ("books", str(a_file)):
        assert not type_in(wrong)
        (message,) = dialogs()
        message._choose("ok")
        assert saved() == str(third) and box.text == str(third)

    assert type_in("") and saved() == ""  # emptied: the default again
    assert box.text.startswith("Default (")
    assert box.cursor == 0 and box.scroll_x == 0  # a long address shows its beginning


def test_typed_images_folder_must_exist(shot_app, tmp_path):
    from bookscreenshot.gui.dialogs import Dialog
    from bookscreenshot.gui.images_pdf import ImagesPdfPage

    shot_app.pdf_dir, shot_app.watermark_enabled = "", False
    page = ImagesPdfPage(shot_app.root, shot_app)
    page.pack(fill="both", expand=True)
    page.folder_var.set(str(tmp_path / "nowhere"))
    assert not page.leave_check(lambda: None)
    shot_app.root.update()
    (message,) = [w for w in shot_app.root.winfo_children() if isinstance(w, Dialog)]
    message._choose("ok")
    assert not (tmp_path / "nowhere").exists() and page.folder_var.get() == ""
    Image.new("RGB", (8, 8)).save(tmp_path / "1.png")
    page.folder_var.set(str(tmp_path))
    assert page.leave_check(lambda: None) and len(page.images) == 1


def test_editor_crop_can_be_dragged_from_any_place_on_its_edges(shot_app):
    editor = make_editor(shot_app)
    editor.crop = (100.0, 80.0, 300.0, 220.0)
    editor._redraw()
    left, top, right, bottom = editor._canvas_rect()
    canvas = editor.canvas

    def drag(x, y, dx, dy):
        canvas.event_generate("<ButtonPress-1>", x=int(x), y=int(y))
        canvas.event_generate("<B1-Motion>", x=int(x + dx), y=int(y + dy))
        canvas.event_generate("<ButtonRelease-1>", x=int(x + dx), y=int(y + dy))
        shot_app.root.update()

    k = editor.scale_k
    drag(left + (right - left) * 0.3, top, 0, 20 * k)  # on the top edge, far from any handle
    assert editor.crop[1] == pytest.approx(100.0, abs=1.5) and editor.crop[0] == 100.0
    left, top, right, bottom = editor._canvas_rect()
    drag(left, top + (bottom - top) * 0.7, 30 * k, 0)  # on the left edge
    assert editor.crop[0] == pytest.approx(130.0, abs=1.5)
    left, top, right, bottom = editor._canvas_rect()
    drag((left + right) / 2, (top + bottom) / 2, 10 * k, 0)  # inside: moves it
    assert editor.crop[0] == pytest.approx(140.0, abs=1.5) and editor.crop[2] == pytest.approx(
        310.0, abs=1.5
    )

    editor._reset()  # nothing cropped: the picture's own edge can be dragged in too
    editor._redraw()
    left, top, right, bottom = editor._canvas_rect()
    drag(left + (right - left) * 0.4, bottom, 0, -60 * k)
    assert editor.crop[3] == pytest.approx(240.0, abs=1.5) and editor.crop[1] == 0
    editor.close()


def test_text_boxes_draw_chinese_in_a_font_that_has_it(shot_app, monkeypatch):
    from bookscreenshot.gui import rtl_text
    from bookscreenshot.gui.rtl_text import RtlEntry, RtlTextBox

    class Other:  # stands for Microsoft YaHei: the real font's measurements, another identity
        def __init__(self, like):
            self._like = like

        def __getattr__(self, name):
            return getattr(self._like, name)

    monkeypatch.setattr(rtl_text, "_chinese_font", lambda like: Other(like))
    for box in (
        RtlEntry(shot_app.root, shot_app, tk.StringVar()),  # the name boxes
        RtlTextBox(shot_app.root, shot_app),  # the watermark text box
    ):
        usual = box.font
        box.set_text("abc")
        assert box.font is usual
        box.set_text("截图 abc")
        assert isinstance(box.font, Other)
        box.set_text("کتاب")
        assert box.font is usual  # and back, for text without Chinese
        box._commit("书", 1)  # typing goes through the same path
        assert isinstance(box.font, Other)
        box.destroy()
