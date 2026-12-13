import unicodedata

import pytest
from PIL import Image, ImageChops, ImageDraw, ImageFont, features

from bookscreenshot import rtl
from bookscreenshot import watermark as wm


def code_points(text):
    return [f"{ord(c):04X}" for c in text]


def test_forms_come_from_the_unicode_database():
    assert unicodedata.decomposition("\ufe98") == "<medial> 062A"
    assert len(rtl._FORMS) > 50 and len(rtl._LAM_ALEF) == 4


def test_seen_lam_alef_meem_joins_with_a_ligature():
    # seen(initial) + lam-alef(final ligature) + meem(isolated)
    assert code_points(rtl.shape("سلام")) == ["FEB3", "FEFC", "FEE1"]


def test_persian_letters_get_initial_medial_final_isolated_forms():
    # kaf(initial) teh(medial) alef(final, right-joining) beh(isolated)
    assert code_points(rtl.shape("کتاب")) == ["FB90", "FE98", "FE8E", "FE8F"]
    assert code_points(rtl.shape("پ")) == ["FB56"]  # a single letter stays isolated


def test_right_joining_letters_never_connect_to_the_next_letter():
    shaped = rtl.shape("دد")
    assert shaped == rtl.shape("د") * 2


def test_zwnj_breaks_joining_and_leaves_no_glyph():
    joined = rtl.to_visual("کتاب")
    split = rtl.to_visual("ک\u200cتاب")
    assert "\u200c" not in split and split != joined


def test_visual_order_reverses_a_right_to_left_word():
    assert code_points(rtl.to_visual("سلام")) == ["FEE1", "FEFC", "FEB3"]


def test_latin_stays_left_to_right_and_text_without_rtl_is_untouched():
    assert rtl.to_visual("Hello, world 123") == "Hello, world 123"
    visual = rtl.to_visual("abc کتاب")
    assert visual.startswith("abc ") and visual.endswith("\ufb90")


def test_numbers_stay_in_reading_order_inside_a_right_to_left_line():
    visual = rtl.to_visual("سال ۱۲۳")
    assert visual.startswith("۱۲۳ ")  # digits on the left, word on the right
    assert rtl.to_visual("سال 1,200").startswith("1,200 ")


def test_brackets_are_mirrored_in_right_to_left_text():
    visual = rtl.to_visual("(کتاب)")
    assert visual[0] == "(" and visual[-1] == ")"


def test_every_line_is_handled_separately():
    one, two = rtl.to_visual("سلام"), rtl.to_visual("کتاب")
    assert rtl.to_visual("سلام\nکتاب") == f"{one}\n{two}"


def test_marks_stay_attached_to_their_letter():
    text = "بَ"  # beh + fatha
    visual = rtl.to_visual(text)
    assert visual.endswith("\u064e") and len(visual) == 2


# ------------------------------------------------------- compare with a real shaping engine


def ink_mismatch(a, b):
    a, b = a.crop(a.getbbox()), b.crop(b.getbbox())
    width, height = max(a.width, b.width), max(a.height, b.height)
    first, second = Image.new("L", (width, height)), Image.new("L", (width, height))
    first.paste(a)
    second.paste(b)
    diff = ImageChops.difference(first, second).point(lambda v: 255 if v > 100 else 0)
    ink = first.point(lambda v: 255 if v > 100 else 0)
    return sum(diff.histogram()[255:]) / max(1, sum(ink.histogram()[255:])), (a.size, b.size)


@pytest.mark.skipif(not features.check("raqm"), reason="no reference shaping engine here")
@pytest.mark.parametrize("text", ["سلام دنیا", "این یک آزمایش است", "کتاب ملی"])
def test_output_matches_a_real_shaping_engine(text):
    path = wm.find_font_file(wm.RTL_FONT_CANDIDATES)
    if not path:
        pytest.skip("no Arabic-capable font installed")

    def render(engine, value, **kw):
        image = Image.new("L", (900, 140), 0)
        font = ImageFont.truetype(path, 64, layout_engine=engine)
        ImageDraw.Draw(image).text((20, 20), value, font=font, fill=255, **kw)
        return image

    reference = render(ImageFont.Layout.RAQM, text, direction="rtl")
    ours = render(ImageFont.Layout.BASIC, rtl.to_visual(text))
    naive = render(ImageFont.Layout.BASIC, text)
    ours_error, (ref_size, our_size) = ink_mismatch(reference, ours)
    assert abs(ref_size[0] - our_size[0]) <= 4 and abs(ref_size[1] - our_size[1]) <= 2
    assert ours_error < 0.35 and ours_error < ink_mismatch(reference, naive)[0] / 3


# ---------------------------------------------------------------- watermark integration


def test_persian_watermark_is_shaped_not_reversed():
    path = wm.find_font_file(wm.RTL_FONT_CANDIDATES)
    if not path:
        pytest.skip("no Arabic-capable font installed")
    style = wm.WatermarkStyle(text="سلام دنیا", size="custom", size_percent=40)
    layer = wm.render_layer(style, 1000)
    assert layer is not None and 300 < layer.width < 520


def test_custom_font_is_used_and_a_bad_font_falls_back(tmp_path):
    path = wm.find_font_file()
    if not path:
        pytest.skip("no font installed")
    good = wm.render_layer(wm.WatermarkStyle(text="Hello", font_path=path), 800)
    bad = wm.render_layer(
        wm.WatermarkStyle(text="Hello", font_path=str(tmp_path / "nope.ttf")), 800
    )
    assert good is not None and bad is not None  # a missing font never breaks the PDF


def test_font_path_survives_settings_round_trip():
    rule = wm.WatermarkRule(
        "first", 1, wm.WatermarkStyle(text="x", font_path="C:/Windows/Fonts/arial.ttf")
    )
    assert wm.rule_from_dict(wm.rule_to_dict(rule)).style.font_path.endswith("arial.ttf")


def test_installed_fonts_lists_usable_files():
    fonts = wm.installed_fonts(refresh=True)
    assert all(isinstance(name, str) and name and path for name, path in fonts)
    assert [n.casefold() for n, _p in fonts] == sorted(n.casefold() for n, _p in fonts)


# ------------------------------------------------------------------ layout_line (text box)


def test_layout_line_puts_persian_letters_in_display_order():
    cells, base = rtl.layout_line("کتاب")
    assert base == 1 and [cell.start for cell in cells] == [3, 2, 1, 0]
    cells, base = rtl.layout_line("abc کتاب")
    assert base == 0 and [cell.start for cell in cells] == [0, 1, 2, 3, 7, 6, 5, 4]


def test_layout_line_keeps_ligatures_marks_and_half_spaces_with_their_letter():
    cells, _base = rtl.layout_line("لا")
    assert [(cell.start, cell.end) for cell in cells] == [(0, 2)]  # lam + alef: one glyph
    cells, _base = rtl.layout_line("سَلام")
    assert any(cell.end - cell.start == 2 for cell in cells)  # the vowel mark stays with its letter
    cells, _base = rtl.layout_line("می\u200cخواهم")
    assert sum(cell.end - cell.start for cell in cells) == 8
    assert all(cell.glyph for cell in cells)  # the half-space sits inside a letter's cell


def test_layout_line_covers_every_character_once_and_matches_to_visual():
    import random

    random.seed(11)
    pool = list("کتابیسمنلاآأإهو ءئؤ") + list("abcXYZ 0123 ()«»,.:-") + [
        "\u200c", "\u200d", "\u064e", "۱", "لا",
    ]  # fmt: skip
    for _ in range(3000):
        line = "".join(random.choice(pool) for _ in range(random.randint(0, 14)))
        cells, _base = rtl.layout_line(line)
        covered = sorted(i for cell in cells for i in range(cell.start, cell.end))
        assert covered == list(range(len(line))), line
        if rtl.has_rtl(line):
            assert "".join(cell.glyph for cell in cells) == rtl.to_visual(line), line
