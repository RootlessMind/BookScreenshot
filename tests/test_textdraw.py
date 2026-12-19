import os

import pytest
from PIL import Image, ImageChops, ImageDraw, ImageFont

from bookscreenshot import rtl, textdraw

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
pytestmark = pytest.mark.skipif(not os.path.isfile(FONT), reason="the test font is missing")

FATHA, KASRA, SHADDA = "\u064e", "\u0650", "\u0651"


def font(size=80):
    return ImageFont.truetype(FONT, size, layout_engine=ImageFont.Layout.BASIC)


def ink(glyphs, size=80):
    """The picture of a letter (with its marks) drawn the way the program draws it."""
    image = Image.new("L", (size * 2, size * 2), 0)
    textdraw.draw_cluster(ImageDraw.Draw(image), (size // 2, size // 4), glyphs, font(size), 255)
    return image


def center_x(image, rows):
    box = image.crop((0, rows[0], image.width, rows[1])).getbbox()
    return None if box is None else (box[0] + box[2]) / 2


@pytest.mark.parametrize("base", ["ا", "ب", "س", "م", "ک"])
def test_a_mark_sits_in_the_middle_of_its_own_letter(base):
    plain = ink(base)
    marked = ink(base + FATHA)
    added = ImageChops.difference(marked, plain).getbbox()  # what the mark added
    assert added is not None  # the fatha is there...
    letter = plain.getbbox()
    mark_middle, letter_middle = (added[0] + added[2]) / 2, (letter[0] + letter[2]) / 2
    assert abs(mark_middle - letter_middle) <= 3  # ...in the middle of the letter


def test_marks_do_not_change_the_width_of_the_text():
    f = font()
    assert textdraw.line_width("کتاب", f) == textdraw.line_width("کتَاب" + KASRA, f)
    assert textdraw.draw_cluster(
        ImageDraw.Draw(Image.new("L", (200, 200))), (0, 0), "ب" + FATHA + SHADDA, f, 255
    ) == pytest.approx(f.getlength("ب"))  # the pen moves by the letter alone


def test_text_without_marks_is_drawn_exactly_as_before():
    f = font(60)
    first = Image.new("L", (500, 200), 0)
    second = Image.new("L", (500, 200), 0)
    text = rtl.to_visual("کتابخانه ملی") + "\nabc"
    textdraw.draw_text(ImageDraw.Draw(first), (10, 10), text, f, 255, "center")
    ImageDraw.Draw(second).multiline_text((10, 10), text, font=f, fill=255, align="center")
    assert first.tobytes() == second.tobytes()


def test_text_with_marks_on_several_lines_keeps_the_lines_centered():
    f = font(50)
    with_marks = Image.new("L", (600, 260), 0)
    without = Image.new("L", (600, 260), 0)
    second = rtl.to_visual("ملی کتابخانه")
    textdraw.draw_text(
        ImageDraw.Draw(with_marks), (10, 10), rtl.to_visual("کتَاب") + "\n" + second, f, 255
    )
    ImageDraw.Draw(without).multiline_text(
        (10, 10), rtl.to_visual("کتاب") + "\n" + second, font=f, fill=255, align="center"
    )
    line_two = (0, 100, 600, 220)
    assert with_marks.crop(line_two).getbbox() == without.crop(line_two).getbbox()  # same place
    first_a = with_marks.crop((0, 0, 600, 90)).getbbox()
    first_b = without.crop((0, 0, 600, 90)).getbbox()
    assert abs((first_a[0] + first_a[2]) / 2 - (first_b[0] + first_b[2]) / 2) <= 3
    assert textdraw.has_marks("کتَاب") and not textdraw.has_marks("کتاب")


def alone(glyph, dx=0.0, dy=0.0, size=80):
    image = Image.new("L", (size * 4, size * 4), 0)
    ImageDraw.Draw(image).text((size + dx, size + dy), glyph, font=font(size), fill=255)
    return image


@pytest.mark.parametrize("base", list("ابپتثجچخذزشضغفقکگلنیآ") + ["\ufe91", "\ufedf"])
@pytest.mark.parametrize("marks", list("\u064b\u064c\u064d\u064e\u064f\u0650\u0651\u0652") + [
    FATHA + SHADDA, SHADDA + KASRA])  # fmt: skip
def test_marks_never_touch_their_letter_or_each_other(base, marks):
    taken = alone(base)
    for mark, dx, dy in textdraw.mark_places(font(), base, marks):
        drawn = alone(mark, dx, dy)
        box = drawn.getbbox()
        column = taken.crop((box[0], 0, box[2], taken.height))
        assert column.crop((0, box[1] - 3, column.width, box[3] + 3)).getbbox() is None
        taken = ImageChops.lighter(taken, drawn)


def test_a_vowel_typed_before_shadda_still_sits_on_top_of_it():
    places = textdraw.mark_places(font(), "ب", FATHA + SHADDA)
    assert [mark for mark, _x, _y in places] == [SHADDA, FATHA]


def test_a_mark_on_a_lam_alef_ligature_sits_over_the_alef_not_the_middle():
    f = font()
    glyphs = "".join(c.glyph for c in rtl.layout_line("ثلا", force_rtl=True)[0])
    ligature = next(char for char in glyphs if char in textdraw.LAM_ALEF)  # lam + alef, one glyph
    left, right = textdraw._ink_span(f, ligature)
    middle = (left + right) / 2
    tanween = "\u064b"
    x = textdraw.mark_x(f, 0.0, ligature, tanween) + textdraw._ink_center(f, tanween)
    assert x < left + (right - left) * 0.3 and x < middle  # over the alef side, the left part
    # an ordinary letter keeps its mark in the middle
    alef = rtl.shape("ا")
    box = textdraw._ink_span(f, alef)
    centered = textdraw.mark_x(f, 0.0, alef, tanween) + textdraw._ink_center(f, tanween)
    assert abs(centered - (box[0] + box[1]) / 2) < 1
