import pytest

from bookscreenshot.gui import geometry as g
from bookscreenshot.gui import theme as t


def test_resolve_theme_follows_system_by_default():
    assert t.resolve_theme("system", "dark") == "dark"
    assert t.resolve_theme("system", "light") == "light"


def test_resolve_theme_manual_override_wins():
    assert t.resolve_theme("light", "dark") == "light"
    assert t.resolve_theme("dark", "light") == "dark"


def test_resolve_theme_rejects_garbage():
    assert t.normalize_preference("neon") == "system"
    assert t.normalize_preference(None) == "system"
    assert t.resolve_theme("neon", "dark") == "dark"


def test_palettes_have_same_keys():
    assert t.PALETTES["light"].keys() == t.PALETTES["dark"].keys()


def test_clamp_rect_keeps_inside_screen():
    assert g.clamp_rect((-10, -10, 5000, 5000), 1920, 1080) == (0, 0, 1920, 1080)
    left, top, right, bottom = g.clamp_rect((100, 100, 100, 100), 1920, 1080)
    assert right > left and bottom > top


def test_clamp_rect_swaps_reversed_corners():
    assert g.clamp_rect((500, 400, 100, 50), 1920, 1080) == (100, 50, 500, 400)


def test_clamp_point_is_strictly_inside():
    assert g.clamp_point((1920, 1080), 1920, 1080) == (1919, 1079)
    assert g.clamp_point((-4, -4), 1920, 1080) == (0, 0)


def test_move_rect_preserves_size_and_stops_at_edges():
    assert g.move_rect((10, 10, 110, 60), -50, -50, 1920, 1080) == (0, 0, 100, 50)
    assert g.move_rect((1800, 1000, 1900, 1070), 500, 500, 1920, 1080) == (1820, 1010, 1920, 1080)


def test_resize_rect_each_handle():
    r = (100, 100, 300, 300)
    assert g.resize_rect(r, "e", 50, 99, 1920, 1080) == (100, 100, 350, 300)
    assert g.resize_rect(r, "w", -50, 99, 1920, 1080) == (50, 100, 300, 300)
    assert g.resize_rect(r, "n", 99, -40, 1920, 1080) == (100, 60, 300, 300)
    assert g.resize_rect(r, "se", 10, 20, 1920, 1080) == (100, 100, 310, 320)
    assert g.resize_rect(r, "nw", 10, 20, 1920, 1080) == (110, 120, 300, 300)


def test_resize_rect_cannot_invert_or_leave_screen():
    r = (100, 100, 300, 300)
    left, top, right, bottom = g.resize_rect(r, "e", -1000, 0, 1920, 1080)
    assert right > left
    assert g.resize_rect(r, "se", 5000, 5000, 1920, 1080) == (100, 100, 1920, 1080)


def test_validity_matches_legacy_rules():
    assert g.is_valid_crop((0, 0, 1920, 1080), 1920, 1080)
    assert not g.is_valid_crop((0, 0, 1921, 1080), 1920, 1080)
    assert not g.is_valid_crop((10, 10, 10, 50), 1920, 1080)
    assert g.is_valid_point((0, 0), 1920, 1080)
    assert not g.is_valid_point((1920, 0), 1920, 1080)


def test_view_transform_round_trip():
    tr = g.ViewTransform(1920, 1080, 960, 600, margin=10)
    assert tr.scale <= 1.0
    for point in [(0, 0), (960, 540), (1919, 1079)]:
        vx, vy = tr.to_view(*point)
        sx, sy = tr.to_screen(vx, vy)
        assert round(sx) == point[0] and round(sy) == point[1]


def test_view_transform_never_upscales():
    assert g.ViewTransform(800, 600, 4000, 4000).scale == 1.0


def test_hit_test_handles_move_and_outside():
    tr = g.ViewTransform(1000, 1000, 1000, 1000)
    rect = (200, 200, 800, 800)
    assert g.hit_test(rect, tr, 200, 200, 8) == "nw"
    assert g.hit_test(rect, tr, 800, 800, 8) == "se"
    assert g.hit_test(rect, tr, 500, 200, 8) == "n"
    assert g.hit_test(rect, tr, 500, 500, 8) == "move"
    assert g.hit_test(rect, tr, 50, 50, 8) is None


def test_set_edge_limits_each_edge():
    r = (100, 100, 300, 300)
    assert g.set_edge(r, "left", 150, 1920, 1080) == (150, 100, 300, 300)
    assert g.set_edge(r, "left", 999, 1920, 1080) == (298, 100, 300, 300)
    assert g.set_edge(r, "right", 5000, 1920, 1080) == (100, 100, 1920, 300)
    assert g.set_edge(r, "right", 0, 1920, 1080) == (100, 100, 102, 300)
    assert g.set_edge(r, "top", -5, 1920, 1080) == (100, 0, 300, 300)
    assert g.set_edge(r, "bottom", 2000, 1920, 1080) == (100, 100, 300, 1080)


def test_blend_colors_endpoints_and_midpoint():
    assert t.blend_colors("#000000", "#ffffff", 0) == "#000000"
    assert t.blend_colors("#000000", "#ffffff", 1) == "#ffffff"
    assert t.blend_colors("#000000", "#ffffff", 0.5) == "#808080"
    assert t.blend_colors("#102030", "#102030", 0.3) == "#102030"


def test_ease_is_monotonic_and_bounded():
    values = [t.ease(i / 20) for i in range(21)]
    assert values[0] == 0 and values[-1] == 1
    assert values == sorted(values)
    assert t.ease(-1) == 0 and t.ease(2) == 1


def test_fade_seconds_normalized():
    assert t.normalize_fade_seconds(None) == t.FADE_DEFAULT_SECONDS
    assert t.normalize_fade_seconds("abc") == t.FADE_DEFAULT_SECONDS
    assert t.normalize_fade_seconds(-4) == 0
    assert t.normalize_fade_seconds(999) == t.FADE_MAX_SECONDS
    assert t.normalize_fade_seconds("7.5") == 7.5


def test_light_palette_text_contrast_is_readable():
    def lum(c):
        r, g, b = [int(c[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        f = lambda v: v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4  # noqa: E731
        return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)

    def ratio(a, b):
        hi, lo = sorted((lum(a), lum(b)), reverse=True)
        return (hi + 0.05) / (lo + 0.05)

    for name, p in t.PALETTES.items():
        assert ratio(p["text"], p["surface"]) >= 7, name
        assert ratio(p["muted"], p["surface"]) >= 4.0, name
        assert ratio(p["accent_text"], p["accent"]) >= 4.5, name


from bookscreenshot.gui import inputs  # noqa: E402


def test_pause_pages_parse_variants():
    assert inputs.parse_pause_pages("", 100) == ((), "")
    assert inputs.parse_pause_pages("   ", 100) == ((), "")
    assert inputs.parse_pause_pages("50, 120, 300", 400) == ((50, 120, 300), "")
    assert inputs.parse_pause_pages("300 50;120,50", 400) == ((50, 120, 300), "")  # sorted, unique
    assert inputs.parse_pause_pages("7", 8) == ((7,), "")
    assert inputs.parse_pause_pages("0", 100) == ((), "")  # old "0 = never" habit still works
    assert inputs.parse_pause_pages("0, 30", 100) == ((30,), "")


def test_pause_pages_reject_bad_input():
    assert inputs.parse_pause_pages("abc", 100)[1]
    assert inputs.parse_pause_pages("10, x", 100)[1]
    assert inputs.parse_pause_pages("-5", 100)[1]
    assert inputs.parse_pause_pages("1.5", 100)[1]


def test_pause_pages_must_be_below_total():
    pages, error = inputs.parse_pause_pages("50, 100", 100)
    assert pages == () and "100" in error
    assert inputs.parse_pause_pages("99", 100) == ((99,), "")


from bookscreenshot.gui import colorpicker as cp  # noqa: E402


def test_color_conversions_round_trip():
    for color in ("#000000", "#ffffff", "#808080", "#c0392b", "#4a58d4", "#00ff7f"):
        assert cp.hsv_to_hex(*cp.hex_to_hsv(color)) == color


def test_parse_hex_accepts_common_forms_only():
    assert cp.parse_hex("#ABCDEF") == "#abcdef"
    assert cp.parse_hex("abc") == "#aabbcc"
    assert cp.parse_hex("  #12ab9f ") == "#12ab9f"
    for bad in ("", "#12", "#12345", "#gggggg", "red", "#1234567"):
        assert cp.parse_hex(bad) is None


def test_dynamic_turn_x_matches_the_measured_ketabrah_values():
    landscape = lambda total, page: inputs.dynamic_turn_x(930, -2, total, page)  # noqa: E731
    portrait = lambda total, page: inputs.dynamic_turn_x(510, -2, total, page)  # noqa: E731
    measured = [  # (book pages, current page, landscape X, portrait X), from the reader itself
        (5, 1, 930, 510), (9, 9, 930, 510),
        (50, 1, 928, 508), (99, 9, 928, 508),
        (50, 10, 926, 506), (99, 99, 926, 506),
        (500, 1, 924, 504), (100, 9, 924, 504), (999, 9, 924, 504),
        (500, 10, 922, 502), (999, 99, 922, 502),
        (500, 100, 920, 500), (999, 999, 920, 500),
    ]  # fmt: skip
    for total, page, x_land, x_port in measured:
        assert landscape(total, page) == x_land, (total, page)
        assert portrait(total, page) == x_port, (total, page)


def test_dynamic_turn_x_continues_the_pattern_for_bigger_books():
    # not measured yet: the same one-step-per-state walk
    expected = {(1000, 1): 918, (1000, 10): 916, (1000, 100): 914, (1000, 1000): 912,
                (10000, 1): 910, (10000, 10000): 902}  # fmt: skip
    for (total, page), x in expected.items():
        assert inputs.dynamic_turn_x(930, -2, total, page) == x


def test_dynamic_turn_x_never_uses_fewer_digits_than_the_page_shown():
    # a page number beyond the stated total still counts its own digits
    assert inputs.dynamic_turn_x(930, -2, 9, 120) == inputs.dynamic_turn_x(930, -2, 120, 120)


def test_compose_name_modes():
    assert inputs.compose_name("Book", "Ketabrah PDF", "off") == "Book"
    assert inputs.compose_name("Book", "Ketabrah PDF", "before") == "Ketabrah PDF - Book"
    assert inputs.compose_name("Book", "Ketabrah PDF", "after") == "Book - Ketabrah PDF"
    assert inputs.compose_name("Book", "", "after") == "Book"
    assert inputs.compose_name("", "Ketabrah PDF", "before") == "Ketabrah PDF"
    assert inputs.compose_name("  Book ", " P ", "after") == "Book - P"


def test_zoom_one_matches_the_plain_fitted_view():
    plain = g.ViewTransform(1920, 1080, 900, 600, margin=4)
    zoomed = g.ZoomTransform(1920, 1080, 900, 600, margin=4)
    assert zoomed.scale == pytest.approx(plain.scale)
    assert zoomed.offset_x == pytest.approx(plain.offset_x)
    assert zoomed.offset_y == pytest.approx(plain.offset_y)
    assert (zoomed.width, zoomed.height) == (plain.width, plain.height)


def test_zoom_multiplies_the_scale_and_round_trips_points():
    tr = g.ZoomTransform(1920, 1080, 900, 600, zoom=4, center=(500, 300))
    assert tr.scale == pytest.approx(tr.fit_scale * 4)
    for point in [(500, 300), (0, 0), (1919, 1079), (1000, 700)]:
        vx, vy = tr.to_view(*point)
        sx, sy = tr.to_screen(vx, vy)
        assert (round(sx), round(sy)) == point


def test_zoomed_view_never_shows_empty_space_beyond_the_screen():
    for center in [(0, 0), (1920, 1080), (-500, 2000), (960, 540)]:
        tr = g.ZoomTransform(1920, 1080, 900, 600, zoom=6, center=center)
        assert tr.offset_x <= 0 and tr.offset_y <= 0
        assert tr.offset_x + tr.width >= 900 - 1e-6 and tr.offset_y + tr.height >= 600 - 1e-6
        left, top, right, bottom = tr.visible_screen_rect()
        assert 0 <= left < right <= 1920 and 0 <= top < bottom <= 1080


def test_zoom_is_clamped_to_its_range():
    assert g.ZoomTransform(100, 100, 50, 50, zoom=0.1).zoom == g.MIN_ZOOM
    assert g.ZoomTransform(100, 100, 50, 50, zoom=999).zoom == g.MAX_ZOOM


def test_zoom_about_keeps_the_pixel_under_the_cursor_in_place():
    tr = g.ZoomTransform(1920, 1080, 900, 600)
    cursor = (700.0, 200.0)
    screen_point = tr.to_screen(*cursor)
    for zoom in (2.0, 5.0, 12.0):
        new_zoom, center = g.zoom_about(tr, cursor, zoom)
        zoomed = g.ZoomTransform(1920, 1080, 900, 600, zoom=new_zoom, center=center)
        vx, vy = zoomed.to_view(*screen_point)
        assert abs(vx - cursor[0]) < 1.5 and abs(vy - cursor[1]) < 1.5
        tr = zoomed  # zoom in stages, like a mouse wheel
        screen_point = zoomed.to_screen(*cursor)


def test_zoom_out_to_one_recenters_the_whole_screen():
    tr = g.ZoomTransform(1920, 1080, 900, 600, zoom=8, center=(100, 100))
    zoom, center = g.zoom_about(tr, (450.0, 300.0), 1.0)
    back = g.ZoomTransform(1920, 1080, 900, 600, zoom=zoom, center=center)
    assert back.zoom == 1.0 and back.offset_x >= 0 and back.width <= 900


def test_visible_rect_at_zoom_one_is_the_whole_screen():
    assert g.ZoomTransform(1920, 1080, 900, 600).visible_screen_rect() == (0, 0, 1920, 1080)


def test_filter_profiles_hides_and_removes():
    from bookscreenshot.gui.inputs import filter_profiles, profile_key

    entries = [("builtin", {"name": "A"}), ("builtin", {"name": "B"}), ("custom", {"name": "B"})]
    shown = filter_profiles(entries, {profile_key("builtin", "B")}, set())
    assert [(k, p["name"]) for k, p in shown] == [("builtin", "A"), ("custom", "B")]
    shown = filter_profiles(entries, set(), {profile_key("builtin", "A")})
    assert [(k, p["name"]) for k, p in shown] == [("builtin", "B"), ("custom", "B")]


def test_engine_uses_the_last_page_crop_only_on_the_books_last_page():
    import sys
    import types
    from types import SimpleNamespace
    from unittest import mock

    import pytest

    if sys.platform != "win32":
        fake = types.ModuleType("msvcrt")
        fake.kbhit = lambda: False
        fake.getwch = lambda: "\r"
        sys.modules.setdefault("msvcrt", fake)
        import ctypes

        ctypes.windll = mock.MagicMock()
    try:
        from bookscreenshot.gui.engine import CaptureJob as CaptureEngine
    except Exception as exc:  # no display / platform support
        pytest.skip(f"capture module unavailable here: {exc}")

    profile = {"crop": (0, 67, 1062, 1573), "last_page_crop": (0, 363, 1062, 1869)}

    def crop(page, total_pages=10, book_total=0, start=1):
        request = SimpleNamespace(
            profile=profile, total_pages=total_pages, book_total_pages=book_total,
            book_start_page=start,
        )
        return CaptureEngine._crop_for(SimpleNamespace(request=request), page)

    assert crop(9) == (0, 67, 1062, 1573)
    assert crop(10) == (0, 363, 1062, 1869)  # last page of a whole-book capture
    assert crop(10, book_total=300) == (0, 67, 1062, 1573)  # only part of the book
    assert crop(10, book_total=19, start=10) == (0, 363, 1062, 1869)  # reader page 19 of 19


def test_moving_turn_x_follows_the_recalibrated_ketabrah_rule():
    land = {"starts": (932, 928, 925), "step": -3, "extra_step": -3}
    port = {"starts": (512, 508, 505), "step": -3, "extra_step": -3}
    # (book pages, current page, landscape x, portrait x)
    cases = [
        (9, 1, 932, 512), (9, 9, 932, 512),
        (99, 1, 928, 508), (99, 9, 928, 508), (99, 10, 925, 505), (99, 99, 925, 505),
        (999, 1, 925, 505), (999, 9, 925, 505), (999, 10, 922, 502), (999, 99, 922, 502),
        (999, 100, 919, 499), (999, 999, 919, 499),
        (1000, 1, 922, 502), (1000, 10, 919, 499), (1000, 100, 916, 496), (1000, 1000, 913, 493),
    ]  # fmt: skip
    for total, page, x_land, x_port in cases:
        assert inputs.moving_turn_x(land, total, page) == x_land, (total, page)
        assert inputs.moving_turn_x(port, total, page) == x_port, (total, page)


def test_moving_turn_x_still_reads_old_saved_profiles():
    assert inputs.moving_turn_x({"x0": 930, "step": -2}, 500, 10) == 922


def test_moving_turn_x_uses_the_pages_own_digits_if_beyond_the_total():
    land = {"starts": (932, 928, 925), "step": -3, "extra_step": -3}
    assert inputs.moving_turn_x(land, 9, 120) == inputs.moving_turn_x(land, 120, 120)


def test_ctrl_shift_zero_width_characters_can_be_typed():
    import tkinter as tk
    from tkinter import ttk
    from types import SimpleNamespace

    import pytest

    from bookscreenshot.gui import widgets

    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    try:
        widgets.enable_zero_width_typing(root)
        for tag in ("TEntry", "Entry", "Text"):
            assert root.bind_class(tag, "<Control-Key>")
        entry, text = ttk.Entry(root), tk.Text(root)

        def press(widget, char, state=0x5, keycode=0):
            event = SimpleNamespace(widget=widget, char=char, state=state, keycode=keycode)
            return widgets._insert_zero_width(event)

        entry.insert(0, "abc")
        entry.icursor(1)
        assert press(entry, "\u200c") == "break"
        assert entry.get() == "a\u200cbc"
        entry.selection_range(0, 2)  # selected text is replaced, like normal typing
        press(entry, "\u200c")
        assert entry.get() == "\u200cbc"
        text.insert("1.0", "xy")
        text.mark_set("insert", "1.1")
        assert press(text, "\u200c") == "break"
        assert text.get("1.0", "end-1c") == "x\u200cy"
        # any other Ctrl key is left alone (still types nothing, as before)
        assert press(entry, "\x18", state=0x4) is None
        assert press(entry, "", state=0x4) is None
        assert entry.get() == "\u200cbc"
    finally:
        root.destroy()


def test_shift_moving_moves_every_position_and_keeps_the_original():
    moving = {"starts": (932, 928, 925), "step": -3, "extra_step": -3}
    shifted = inputs.shift_moving(moving, -4)
    assert shifted["starts"] == [928, 924, 921] and shifted["step"] == -3
    assert moving["starts"] == (932, 928, 925)
    assert inputs.shift_moving({"x0": 930, "step": -2}, 2) == {"x0": 932, "step": -2}
    # a recalibrated profile follows the same rule, just moved
    assert inputs.moving_turn_x(shifted, 50, 1) == 924
    assert inputs.moving_turn_x(shifted, 50, 10) == 921


def test_profile_colors_and_grouping():
    from bookscreenshot.gui import theme

    assert inputs.normalize_hex("28C5CC") == "#28c5cc"
    assert inputs.normalize_hex("#fa0") == "#ffaa00"
    assert inputs.normalize_hex("nope") is None and inputs.normalize_hex(None) is None
    assert inputs.profile_color({"reader": "Fidibo"}) == "#28c5cc"
    assert inputs.profile_color({"reader": "Ketabrah"}) == "#75a751"
    assert inputs.profile_color({"reader": "Taaghche"}) != inputs.profile_color(
        {"reader": "Fidibo"}
    )
    assert inputs.profile_color({"reader": "Fidibo", "color": "#123456"}) == "#123456"
    assert inputs.profile_color({"reader": "Fidibo", "color": "junk"}) == "#28c5cc"
    assert inputs.profile_color({"reader": "Custom"}) is None

    entries = [
        ("builtin", {"name": "B2", "reader": "Beta"}),
        ("builtin", {"name": "A1", "reader": "Alpha"}),
        ("custom", {"name": "B1", "reader": "beta"}),
        ("builtin", {"name": "C", "reader": "Gamma"}),
    ]
    ordered = sorted(entries, key=inputs.profile_sort_key)
    assert [e[1]["name"] for e in ordered] == ["A1", "B1", "B2", "C"]
    assert inputs.profile_rows(ordered) == [
        ("entry", 0), ("separator", None), ("entry", 1), ("entry", 2),
        ("separator", None), ("entry", 3),
    ]  # fmt: skip
    assert inputs.profile_rows([]) == []

    assert theme.contrast_ratio("#000000", "#ffffff") == pytest.approx(21)
    light, dark = "#fffdf8", "#1f1f1d"
    for color in ("#28c5cc", "#f08a24", "#75a751"):
        assert theme.contrast_ratio(theme.readable_on(color, light), light) >= 3
        assert theme.contrast_ratio(theme.readable_on(color, dark), dark) >= 3
    assert theme.readable_on("#28c5cc", dark) == "#28c5cc"  # already readable: unchanged


def test_tab_bar_selects_and_locks():
    import tkinter as tk

    from bookscreenshot.gui import tabs
    from bookscreenshot.gui.widgets import Fonts, Themer

    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    try:
        chosen = []
        themer = Themer(t.PALETTES["light"])
        bar = tabs.TabBar(
            root, themer, 1.0, Fonts(root), [("a", "A"), ("b", "B"), ("c", "C")], chosen.append
        )
        bar.pack()
        assert bar.active == "a"
        bar._click("b")
        assert chosen == ["b"]
        bar._click("a")  # already the active tab: nothing happens
        assert chosen == ["b"]
        bar.set_active("b")
        bar.lock_to("a")
        bar._click("c")
        assert chosen == ["b"]  # locked: other tabs ignore clicks
        assert bar.is_usable("a") and not bar.is_usable("c")
        bar.lock_to(None)
        bar._click("c")
        assert chosen == ["b", "c"]
        bar.set_label("c", "C (2)")
        assert bar._labels["c"].cget("text") == "C (2)"
    finally:
        root.destroy()


def test_dropdown_rows_colors_and_theme_changes():
    import tkinter as tk

    from bookscreenshot.gui.dropdown import ACTION, ITEM, SEPARATOR, Dropdown, DropdownRow
    from bookscreenshot.gui.widgets import Fonts, Themer

    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    try:
        themer = Themer(t.PALETTES["dark"])
        picked = []
        box = Dropdown(root, themer, 1.0, Fonts(root), picked.append)
        box.pack(fill="x")
        rows = [
            DropdownRow(ITEM, "A", "#28c5cc"), DropdownRow(ITEM, "B", "#75a751"),
            DropdownRow(SEPARATOR), DropdownRow(ITEM, "C"), DropdownRow(ACTION, "+ New"),
        ]  # fmt: skip
        box.set_rows(rows, 0)
        root.update()

        # keyboard order skips the separator and wraps around
        assert box.next_selectable(1, 1) == 3 and box.next_selectable(3, -1) == 1
        assert box.next_selectable(4, 1) == 0 and box.next_selectable(0, -1) == 4

        def fills():
            canvas = box._list
            return [
                canvas.itemcget(rect, "fill")
                for index, (rect, _t) in enumerate(box._row_items)
                if rows[index].kind != SEPARATOR
            ]

        box.open()
        root.update()
        assert box._popup is not None
        assert set(fills()) <= {t.PALETTES["dark"]["surface"], t.PALETTES["dark"]["soft_hover"]}
        text_fill = box._list.itemcget(box._row_items[0][1], "fill")
        assert t.contrast_ratio(text_fill, t.PALETTES["dark"]["surface"]) >= 3

        # a theme change closes an open list; the next one is built in the new theme
        themer.apply(t.PALETTES["light"])
        assert box._popup is None
        box.open()
        root.update()
        assert set(fills()) <= {t.PALETTES["light"]["surface"], t.PALETTES["light"]["soft_hover"]}
        text_fill = box._list.itemcget(box._row_items[0][1], "fill")
        assert t.contrast_ratio(text_fill, t.PALETTES["light"]["surface"]) >= 3

        # separators cannot be picked; items and actions can
        box._pick(2)
        assert picked == [] and box._popup is not None
        box._pick(4)
        assert picked == [4] and box._popup is None
        box.set_selected(1)
        assert box.selected == 1
    finally:
        root.destroy()
