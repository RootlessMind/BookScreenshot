"""The Tk-free parts of the screenshot feature."""

from __future__ import annotations

import struct
from datetime import datetime

import pytest
from PIL import Image

from bookscreenshot import watermark as wm
from bookscreenshot.screenshots import clipboard, cropmath, modes, output, screens, windows


def test_modes_cover_everything_and_defaults_are_valid():
    assert set(modes.MODE_ORDER) == set(modes.Mode)
    for mode in modes.Mode:
        assert modes.MODE_TITLES[mode] and modes.MODE_HINTS[mode]
        assert modes.DEFAULT_AFTER[mode] in modes.After
    assert set(modes.AFTER_ORDER) == set(modes.After)
    assert all(modes.AFTER_LABELS[a] for a in modes.After)
    assert set(modes.WINDOW_MODES) == {modes.Mode.WINDOW, modes.Mode.CONTENT}


def test_after_for_reads_saved_choices_and_ignores_bad_ones():
    saved = {"region": "copy", "full": "nonsense", "window": 5}
    assert modes.after_for(modes.Mode.REGION, saved) == modes.After.COPY
    assert modes.after_for(modes.Mode.FULL, saved) == modes.DEFAULT_AFTER[modes.Mode.FULL]
    assert modes.after_for(modes.Mode.WINDOW, saved) == modes.DEFAULT_AFTER[modes.Mode.WINDOW]
    assert modes.after_for(modes.Mode.ALL, None) == modes.DEFAULT_AFTER[modes.Mode.ALL]


def test_monitor_geometry():
    left = screens.Monitor(1, -1920, 0, 1920, 1080)
    main = screens.Monitor(0, 0, 0, 2560, 1440, primary=True)
    assert main.bbox == (0, 0, 2560, 1440)
    assert screens.virtual_bounds([main, left]) == (-1920, 0, 2560, 1440)
    assert main.label == "Primary monitor · 2560 × 1440"
    assert left.label == "Monitor 2 · 1920 × 1080"


def test_clip_rect():
    bounds = (0, 0, 1000, 800)
    assert screens.clip_rect((100, 100, 300, 300), bounds) == (100, 100, 300, 300)
    assert screens.clip_rect((-50, -50, 100, 100), bounds) == (0, 0, 100, 100)
    assert screens.clip_rect((900, 700, 1200, 900), bounds) == (900, 700, 1000, 800)
    assert screens.clip_rect((1000, 0, 1200, 100), bounds) is None
    assert screens.clip_rect((10, 10, 10, 50), bounds) is None


def test_list_monitors_always_returns_one_primary_first(monkeypatch):
    monkeypatch.setattr(screens, "ImageGrab", type("G", (), {"grab": staticmethod(
        lambda *a, **k: Image.new("RGB", (640, 480)))}))
    found = screens.list_monitors()
    assert len(found) >= 1 and found[0].primary and found[0].index == 0


def test_window_at_picks_the_topmost_window_under_the_point():
    top = windows.WindowInfo(1, "Top", (100, 100, 400, 400), (101, 130, 399, 399))
    back = windows.WindowInfo(2, "Back", (0, 0, 800, 600), (1, 30, 799, 599))
    assert windows.window_at([top, back], 200, 200) is top
    assert windows.window_at([top, back], 500, 500) is back
    assert windows.window_at([top, back], 900, 900) is None
    assert windows.window_at([top, back], 400, 400) is back  # right/bottom edges are outside


def test_clipboard_bitmap_has_a_valid_header():
    image = Image.new("RGB", (7, 5), (10, 20, 30))
    data = clipboard.dib_bytes(image)
    size, width, height, planes, bits = struct.unpack("<IiiHH", data[:16])
    assert (size, width, abs(height), planes, bits) == (40, 7, 5, 1, 24)
    assert len(data) >= 40 + 5 * 24  # header plus padded rows


def test_folder_and_names(tmp_path, monkeypatch):
    assert output.default_folder().name == "Screenshots"
    assert output.resolve_folder("") == output.default_folder()
    assert output.resolve_folder(str(tmp_path)) == tmp_path
    assert output.timestamp_stem(datetime(2026, 12, 5, 9, 8, 7)) == "Screenshot_20261205_090807"
    first = output.unique_path(tmp_path, "shot", ".png")
    first.write_bytes(b"x")
    second = output.unique_path(tmp_path, "shot", ".png")
    assert (first.name, second.name) == ("shot.png", "shot_2.png")
    assert output.format_from_path("a/b.JPG") == "JPEG"
    assert output.format_from_path("x.png") == "PNG"
    assert output.format_from_path("x.bmp", default="PNG") == "PNG"


def test_save_image_formats_and_unique_names(tmp_path):
    image = Image.new("RGBA", (40, 30), (255, 0, 0, 128))
    png = output.save_image(image, tmp_path / "new", "PNG", 95, "a")
    jpg = output.save_image(image, tmp_path / "new", "jpeg", 90, "a")
    again = output.save_image(image, tmp_path / "new", "PNG", 95, "a")
    assert [p.name for p in (png, jpg, again)] == ["a.png", "a.jpg", "a_2.png"]
    assert Image.open(png).size == (40, 30)
    assert Image.open(jpg).format == "JPEG" and Image.open(jpg).mode == "RGB"


def test_crop_to_stays_inside_the_picture():
    image = Image.new("RGB", (100, 80))
    assert output.crop_to(image, (10, 10, 60, 50)).size == (50, 40)
    assert output.crop_to(image, (-20, -20, 500, 500)).size == (100, 80)
    assert output.crop_to(image, (50, 50, 50, 70)) is image  # empty: unchanged
    assert output.crop_to(image, None) is image


def test_watermarks_use_every_ticked_rule_whatever_its_page_choice():
    image = Image.new("RGB", (300, 200), "white")
    style = wm.WatermarkStyle(text="X", color="#ff0000", opacity=100, size="large")
    ticked = wm.WatermarkRule(page="last", style=style)
    off = wm.WatermarkRule(page="first", style=style, enabled=False)
    assert output.apply_watermarks(image, [off]) is image
    marked = output.apply_watermarks(image, [off, ticked])
    assert marked is not image and marked.getextrema() != image.getextrema()
    assert image.getpixel((0, 0)) == (255, 255, 255)  # the original is untouched


BOUNDS = (0, 0, 1000, 800)


def test_cropmath_move_and_resize_stay_inside_and_keep_a_minimum():
    rect = (100, 100, 300, 250)
    assert cropmath.move_rect(rect, 50, 20, BOUNDS) == (150, 120, 350, 270)
    assert cropmath.move_rect(rect, -500, -500, BOUNDS) == (0, 0, 200, 150)
    assert cropmath.move_rect(rect, 5000, 5000, BOUNDS) == (800, 650, 1000, 800)
    assert cropmath.resize_rect(rect, "se", 40, 30, BOUNDS, 20) == (100, 100, 340, 280)
    assert cropmath.resize_rect(rect, "nw", -500, -500, BOUNDS, 20) == (0, 0, 300, 250)
    assert cropmath.resize_rect(rect, "e", -500, 0, BOUNDS, 20) == (100, 100, 120, 250)
    assert cropmath.resize_rect(rect, "s", 0, -500, BOUNDS, 20) == (100, 100, 300, 120)
    assert cropmath.resize_rect(rect, "n", 0, 9999, BOUNDS, 20) == (100, 230, 300, 250)


def test_cropmath_hit_testing_and_conversion():
    rect = (100, 100, 300, 250)
    assert cropmath.hit_test(rect, 100, 100, 8) == "nw"
    assert cropmath.hit_test(rect, 300, 175, 8) == "e"
    assert cropmath.hit_test(rect, 200, 175, 8) == "move"
    assert cropmath.hit_test(rect, 500, 500, 8) is None
    # any place along an edge can be grabbed, not only the handles
    assert cropmath.hit_test(rect, 140, 103, 8) == "n"
    assert cropmath.hit_test(rect, 260, 247, 8) == "s"
    assert cropmath.hit_test(rect, 96, 130, 8) == "w"
    assert cropmath.hit_test(rect, 305, 220, 8) == "e"
    assert cropmath.hit_test(rect, 140, 120, 8) == "move"  # further in than the edge reaches
    assert cropmath.hit_test(rect, 140, 90, 8) is None
    assert cropmath.hit_test((0, 0, 100, 4), 50, 2, 8) in ("n", "s")  # a thin crop stays grabbable
    assert cropmath.normalized(30, 40, 10, 5) == (10, 5, 30, 40)
    assert set(cropmath.handle_points(rect)) == set(cropmath.HANDLES)


def test_unsupported_platform_helpers_do_not_crash():
    if windows.is_supported():
        pytest.skip("Windows")
    assert windows.list_windows() == []
    with pytest.raises(clipboard.ClipboardError):
        clipboard.copy_image(Image.new("RGB", (2, 2)))
