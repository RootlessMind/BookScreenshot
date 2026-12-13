import hashlib
import os

import pytest
from PIL import Image, ImageChops, ImageStat

from bookscreenshot import watermark as wm


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def text_rule(page="first", number=1, **style):
    defaults = dict(
        kind="text", text="Sample", color="#000000", opacity=100, position="bottom_right"
    )
    defaults.update(style)
    return wm.WatermarkRule(page, number, wm.WatermarkStyle(**defaults))


def white(w=400, h=600):
    return Image.new("RGB", (w, h), "white")


def changed_box(a, b):
    return ImageChops.difference(a, b).getbbox()


# ---------------------------------------------------------------- page selection


@pytest.mark.parametrize(
    ("page", "number", "total", "expected"),
    [
        ("first", 1, 200, 1), ("last", 1, 200, 200), ("middle", 1, 200, 100),
        ("middle", 1, 201, 101), ("middle", 1, 1, 1), ("middle", 1, 2, 1),
        ("number", 57, 200, 57), ("number", 201, 200, None), ("number", 0, 200, None),
        ("first", 1, 0, None),
    ],
)  # fmt: skip
def test_resolve_page(page, number, total, expected):
    assert wm.resolve_page(wm.WatermarkRule(page, number), total) == expected


def test_rules_by_page_combines_selectors_and_allows_several_per_page():
    rules = [text_rule("first"), text_rule("middle"), text_rule("last"), text_rule("number", 100),
             text_rule("number", 999)]  # fmt: skip
    grouped = wm.rules_by_page(rules, 200)
    assert sorted(grouped) == [1, 100, 200]
    assert len(grouped[100]) == 2  # middle + explicit 100: both drawn
    assert sorted(wm.rules_by_page([text_rule("first"), text_rule("last")], 1)) == [1]


# ---------------------------------------------------------------- settings are forgiving


def test_style_from_dict_clamps_and_defaults():
    style = wm.style_from_dict(
        {"opacity": 5, "size": "gigantic", "rotation": 999, "color": "red", "position": "nowhere",
         "margin_percent": 90, "size_percent": "abc", "kind": "video", "text": "x" * 900}
    )  # fmt: skip
    assert style.opacity == wm.MIN_OPACITY and style.size == "medium"
    assert style.rotation == 180 and style.color == "#808080" and style.position == "bottom_right"
    assert style.margin_percent == wm.MAX_MARGIN_PERCENT and style.size_percent == 20.0
    assert style.kind == "text" and len(style.text) == 500
    assert wm.style_from_dict({"opacity": 500}).opacity == wm.MAX_OPACITY
    assert wm.style_from_dict(None) == wm.WatermarkStyle()


def test_rule_round_trip_and_bad_lists():
    rule = text_rule("number", 42, text="© Me", rotation=-30, size="custom", size_percent=44)
    assert wm.rule_from_dict(wm.rule_to_dict(rule)) == rule
    assert wm.rules_from_list("nonsense") == []
    assert len(wm.rules_from_list([{"page": "last"}, 5, None])) == 1
    assert wm.rule_from_dict({"page": "weird", "number": -9}).page == "first"


def test_describe_rule():
    assert wm.describe_rule(text_rule("last", text="Hello")).startswith("Last page · Hello")
    assert wm.describe_rule(text_rule("number", 7)).startswith("Page 7")


# ---------------------------------------------------------------- placement


@pytest.mark.parametrize(
    ("position", "expected"),
    [
        ("top_left", (10, 10)), ("top_right", (290, 10)), ("bottom_left", (10, 490)),
        ("bottom_right", (290, 490)), ("center", (150, 250)), ("top", (150, 10)),
        ("bottom", (150, 490)), ("left", (10, 250)), ("right", (290, 250)),
    ],
)  # fmt: skip
def test_placement(position, expected):
    assert wm.placement(position, (100, 100), (400, 600), 10) == expected


def test_placement_centers_a_layer_larger_than_the_page():
    x, y = wm.placement("top_left", (500, 700), (400, 600), 10)
    assert (x, y) == (-50, -50)


# ---------------------------------------------------------------- rendering


def test_text_watermark_only_touches_its_corner_and_not_the_input():
    page = white()
    before = page.tobytes()
    out = wm.apply_rules(page, [text_rule(position="bottom_right")])
    assert page.tobytes() == before and out.mode == "RGB" and out.size == page.size
    left, top, right, bottom = changed_box(page, out)
    assert left > 200 and top > 400 and right <= 400 - 11 and bottom <= 600 - 11  # honors margin


def test_opacity_changes_strength():
    page = white()
    strong = wm.apply_rules(page, [text_rule(opacity=100)])
    faint = wm.apply_rules(page, [text_rule(opacity=20)])

    def mean(img):
        return ImageStat.Stat(img.convert("L")).mean[0]

    assert mean(strong) < mean(faint) < mean(page)


def test_size_presets_scale_with_page_width():
    widths = {}
    for size in ("small", "medium", "large"):
        layer = wm.render_layer(wm.WatermarkStyle(text="Sample text", size=size), 1000)
        widths[size] = layer.width
    assert widths["small"] < widths["medium"] < widths["large"]
    assert 0.18 * 1000 < widths["medium"] < 0.30 * 1000
    custom = wm.render_layer(wm.WatermarkStyle(text="Sample", size="custom", size_percent=50), 1000)
    assert 0.45 * 1000 < custom.width < 0.65 * 1000


def test_rotation_enlarges_bounding_box():
    flat = wm.render_layer(wm.WatermarkStyle(text="Rotate me"), 1000)
    tilted = wm.render_layer(wm.WatermarkStyle(text="Rotate me", rotation=45), 1000)
    assert tilted.height > flat.height


def test_empty_text_and_missing_image_change_nothing():
    page = white()
    assert changed_box(page, wm.apply_rules(page, [text_rule(text="   ")])) is None
    missing = wm.WatermarkRule(
        "first", 1, wm.WatermarkStyle(kind="image", image_path="/no/such.png")
    )
    assert changed_box(page, wm.apply_rules(page, [missing])) is None


def test_image_watermark_blends_and_leaves_the_file_alone(tmp_path):
    logo = tmp_path / "logo.png"
    Image.new("RGBA", (50, 50), (255, 0, 0, 255)).save(logo)
    digest = sha(logo)
    rule = wm.WatermarkRule(
        "first", 1, wm.WatermarkStyle(kind="image", image_path=str(logo), position="center",
                                      opacity=50, size="custom", size_percent=25),
    )  # fmt: skip
    out = wm.apply_rules(white(), [rule])
    r, g, b = out.getpixel((200, 300))
    assert r == 255 and 100 < g < 160 and 100 < b < 160  # half-transparent red over white
    assert out.getpixel((5, 5)) == (255, 255, 255)
    assert sha(logo) == digest


def test_transparent_png_keeps_transparency(tmp_path):
    logo = tmp_path / "t.png"
    img = Image.new("RGBA", (40, 40), (0, 0, 0, 0))
    img.paste((0, 0, 255, 255), (10, 10, 30, 30))
    img.save(logo)
    style = wm.WatermarkStyle(
        kind="image", image_path=str(logo), position="center", opacity=100,
        size="custom", size_percent=40,
    )  # fmt: skip
    rule = wm.WatermarkRule("first", 1, style)
    out = wm.apply_rules(white(), [rule])
    assert out.getpixel((200, 300)) == (0, 0, 255)
    corner = wm.placement("center", wm.render_layer(rule.style, 400).size, (400, 600), 0)
    assert out.getpixel((corner[0] + 1, corner[1] + 1)) == (255, 255, 255)  # transparent corner


def test_right_to_left_text_renders_without_error():
    assert wm.has_rtl("سلام") and not wm.has_rtl("hello")
    layer = wm.render_layer(wm.WatermarkStyle(text="کتاب نمونه"), 800)
    assert layer is not None and layer.width > 10


# ---------------------------------------------------------------- PDF


class Capture:
    def __init__(self):
        self.inputs = None

    def __call__(self, inputs):
        self.inputs = list(inputs)
        return b"%PDF-fake"


def make_pages(tmp_path, count=5, fmt="JPEG"):
    paths = []
    for i in range(1, count + 1):
        path = tmp_path / f"page_{i:04d}.{'jpg' if fmt == 'JPEG' else 'png'}"
        Image.new("RGB", (300, 400), (200, 220, 240)).save(path, fmt)
        paths.append(str(path))
    return paths


def test_only_selected_pages_are_rewritten_and_sources_are_untouched(tmp_path):
    paths = make_pages(tmp_path)
    digests = [sha(p) for p in paths]
    capture = Capture()
    result = wm.build_pdf(
        paths, str(tmp_path / "out.pdf"), [text_rule("first"), text_rule("last")], capture
    )
    assert result.ok and result.applied_pages == [1, 5] and not result.warnings
    assert isinstance(capture.inputs[0], bytes) and isinstance(capture.inputs[4], bytes)
    assert (
        capture.inputs[1:4] == paths[1:4]
    )  # untouched pages are passed through as the original files
    assert [sha(p) for p in paths] == digests
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(
        [*(f"page_{i:04d}.jpg" for i in range(1, 6)), "out.pdf"]
    )


def test_no_rules_means_no_rewriting(tmp_path):
    paths = make_pages(tmp_path, 3)
    capture = Capture()
    result = wm.build_pdf(paths, str(tmp_path / "o.pdf"), [], capture)
    assert capture.inputs == paths and result.applied_pages == []


def test_a_failing_watermark_still_produces_the_pdf_with_a_warning(tmp_path, monkeypatch):
    paths = make_pages(tmp_path, 3)

    def boom(image, rules):
        raise RuntimeError("font exploded")

    monkeypatch.setattr(wm, "apply_rules", boom)
    capture = Capture()
    result = wm.build_pdf(paths, str(tmp_path / "o.pdf"), [text_rule("first")], capture)
    assert result.ok and result.applied_pages == [] and "Page 1" in result.warnings[0]
    assert capture.inputs == paths  # fell back to the plain page


def test_real_pdf_has_every_page(tmp_path):
    pypdf = pytest.importorskip("pypdf")
    paths = make_pages(tmp_path, 4, "PNG")
    out = tmp_path / "book.pdf"
    result = wm.build_pdf(
        paths, str(out), [text_rule("middle", text="Draft"), text_rule("number", 4)]
    )
    assert result.ok and result.applied_pages == [2, 4]
    assert len(pypdf.PdfReader(str(out)).pages) == 4


# ------------------------------------------------------- per-watermark switch, script, sharing


def test_disabled_watermarks_are_skipped_when_the_pdf_is_made():
    on, off = text_rule("first"), text_rule("last")
    off.enabled = False
    assert sorted(wm.rules_by_page([on, off], 10)) == [1]
    assert wm.describe_rule(off).endswith("(off)") and not wm.describe_rule(on).endswith("(off)")


def test_enabled_flag_round_trips_and_defaults_to_on():
    rule = text_rule("first")
    rule.enabled = False
    assert wm.rule_from_dict(wm.rule_to_dict(rule)).enabled is False
    assert wm.rule_from_dict({"page": "first"}).enabled is True


def test_old_script_setting_in_saved_watermarks_is_ignored():
    style = wm.style_from_dict({"text": "x", "script": "arabic"})
    assert style.text == "x" and not hasattr(style, "script")


def test_normalize_script_switches_letter_shapes_and_digits():
    from bookscreenshot import rtl

    arabic_typed = "كتاب ياسمين ٣"
    assert rtl.normalize_script(arabic_typed, "persian") == "کتاب یاسمین ۳"
    assert rtl.normalize_script("کتاب یاسمین ۳", "arabic") == arabic_typed
    assert rtl.normalize_script(arabic_typed, "auto") == arabic_typed
    assert rtl.normalize_script("Hello 123", "persian") == "Hello 123"


def test_watermark_text_always_uses_persian_letters():
    path = wm.find_font_file(wm.RTL_FONT_CANDIDATES)
    if not path:
        pytest.skip("no Arabic-capable font installed")
    arabic_typed = wm.render_layer(wm.WatermarkStyle(text="ي", size="custom", size_percent=30), 800)
    persian = wm.render_layer(wm.WatermarkStyle(text="ی", size="custom", size_percent=30), 800)
    assert arabic_typed.tobytes() == persian.tobytes()  # ي is drawn as ی


def test_export_and_import_a_text_watermark(tmp_path):
    rule = text_rule(
        "number", 7, text="© Me\nsecond line", position="top", opacity=55, font_path="C:/x.ttf"
    )
    rule.enabled = False
    wm.export_rule(rule, str(tmp_path / "mine.bswm"))
    loaded = wm.import_rule(str(tmp_path / "mine.bswm"), str(tmp_path / "images"))
    assert (loaded.page, loaded.number, loaded.enabled) == ("number", 7, False)
    assert loaded.style.text == "© Me\nsecond line" and loaded.style.opacity == 55
    assert loaded.style.font_path == ""  # fonts are machine-specific


def test_export_and_import_an_image_watermark_carries_the_picture(tmp_path):
    logo = tmp_path / "logo.png"
    Image.new("RGBA", (20, 20), (255, 0, 0, 255)).save(logo)
    rule = wm.WatermarkRule("first", 1, wm.WatermarkStyle(kind="image", image_path=str(logo)))
    wm.export_rule(rule, str(tmp_path / "logo.bswm"))
    first = wm.import_rule(str(tmp_path / "logo.bswm"), str(tmp_path / "imgs"))
    second = wm.import_rule(str(tmp_path / "logo.bswm"), str(tmp_path / "imgs"))
    assert open(first.style.image_path, "rb").read() == logo.read_bytes()
    assert first.style.image_path != second.style.image_path  # never overwrites an earlier import
    assert sha(logo) == sha(first.style.image_path)


def test_import_rejects_foreign_or_damaged_files(tmp_path):
    (tmp_path / "x.bswm").write_text("{not json", "utf-8")
    (tmp_path / "y.bswm").write_text('{"kind": "something-else"}', "utf-8")
    (tmp_path / "z.bswm").write_text(
        '{"kind": "bookscreenshot-watermark", "rule": {}, '
        '"image": {"name": "a.png", "data": "@@@"}}',
        "utf-8",
    )
    for name in ("x", "y", "z"):
        with pytest.raises(ValueError):
            wm.import_rule(str(tmp_path / f"{name}.bswm"), str(tmp_path / "imgs"))


def test_import_cannot_write_outside_the_images_folder(tmp_path):
    import base64
    import json

    payload = {"kind": "bookscreenshot-watermark", "rule": {},
               "image": {"name": "../../evil.png",
                         "data": base64.b64encode(b"x").decode()}}  # fmt: skip
    (tmp_path / "evil.bswm").write_text(json.dumps(payload), "utf-8")
    rule = wm.import_rule(str(tmp_path / "evil.bswm"), str(tmp_path / "imgs"))
    assert os.path.dirname(rule.style.image_path) == str(tmp_path / "imgs")
    assert not (tmp_path / "evil.png").exists()


def test_multi_line_text_renders_and_is_taller_than_one_line():
    one = wm.render_layer(wm.WatermarkStyle(text="Line one", size="custom", size_percent=30), 1000)
    two = wm.render_layer(
        wm.WatermarkStyle(text="Line one\nLine two", size="custom", size_percent=30), 1000
    )
    assert one is not None and two is not None and two.height > one.height * 1.5


def test_multi_line_persian_text_renders():
    layer = wm.render_layer(wm.WatermarkStyle(text="کتاب‌خانه\nملی ایران"), 800)
    assert layer is not None and layer.height > 20


def test_multi_line_watermark_ends_up_in_the_page():
    page = white()
    rule = text_rule(text="Top\nBottom", position="center", size="large")
    assert changed_box(page, wm.apply_rules(page, [rule])) is not None


# ------------------------------------------------------------------ fonts without Persian letters

NO_PERSIAN_FONT = "/usr/share/fonts/opentype/inter/Inter-Regular.otf"  # Latin only
PERSIAN_FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


@pytest.fixture
def two_fonts():
    import os

    if not (os.path.isfile(NO_PERSIAN_FONT) and os.path.isfile(PERSIAN_FONT)):
        pytest.skip("the test fonts are not installed")


def test_a_font_without_persian_letters_is_detected(two_fonts):
    assert wm.font_shows_text(PERSIAN_FONT, "کتابخانه 123 abc")
    assert not wm.font_shows_text(NO_PERSIAN_FONT, "کتابخانه")
    assert wm.font_shows_text(NO_PERSIAN_FONT, "Library 123")  # Latin text is fine
    assert wm.font_shows_text(NO_PERSIAN_FONT, "")  # nothing to show is not a problem
    missing = wm.missing_glyphs(NO_PERSIAN_FONT, rtl_visual("کتاب abc"))
    assert missing and not any(c in missing for c in "abc ")


def rtl_visual(text):
    from bookscreenshot import rtl

    return rtl.to_visual(text)


def test_missing_letters_are_drawn_as_boxes_so_the_watermark_is_never_empty(two_fonts):
    style = wm.WatermarkStyle(
        text="کتاب", color="#000000", font_path=NO_PERSIAN_FONT, size="custom", size_percent=60
    )
    layer = wm.render_layer(style, 800)
    assert layer is not None
    assert layer.getchannel("A").getbbox() is not None  # something is drawn
    shown = wm.render_layer(
        wm.WatermarkStyle(text="کتاب", color="#000000", font_path=PERSIAN_FONT, size="custom",
                          size_percent=60), 800)  # fmt: skip
    assert layer.tobytes() != shown.tobytes()  # boxes are not the letters
    persian = rtl_visual("کتاب")
    missing = wm.missing_glyphs(NO_PERSIAN_FONT, persian)
    boxed = wm._boxes_for_missing("ab" + persian, NO_PERSIAN_FONT, missing)
    assert boxed.startswith("ab") and set(boxed[2:]) <= {"\u25a1", "\u25af", "\u25ab", "#", "?"}
    assert len(boxed) == 2 + len(rtl_visual("کتاب"))  # one box for each letter


def test_new_watermarks_start_with_arial_where_it_exists():
    path = wm.default_font_path()
    assert path == "" or path.lower().endswith("arial.ttf")
