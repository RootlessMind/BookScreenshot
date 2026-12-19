import string
import tkinter as tk
from tkinter import font as tkfont
from types import SimpleNamespace

import pytest

from bookscreenshot import i18n, rtl
from bookscreenshot.gui import rtl_draw
from bookscreenshot.gui.dropdown import LanguageMenu
from bookscreenshot.gui.theme import PALETTES
from bookscreenshot.gui.widgets import Fonts, Segmented, Themer


def test_english_is_unchanged_and_persian_reads_right_to_left():
    try:
        i18n.set_language("en")
        assert i18n.tr("Capture") == "Capture" and i18n.side("left") == "left"
        i18n.set_language("fa")
        assert i18n.tr("Capture") == "اسکن"
        assert i18n.tr("PDF in  {path}", path="C:\\a_1").endswith("\nC:\\a_1")
        assert i18n.side("left") == "right"
    finally:
        i18n.set_language("en")


def test_translations_keep_the_same_placeholders():
    def names(text):
        return {part[1] for part in string.Formatter().parse(text) if part[1]}

    assert i18n.SPANISH.keys() == i18n.PERSIAN.keys()
    assert i18n.CHINESE.keys() == i18n.PERSIAN.keys()
    assert i18n.ARABIC.keys() == i18n.PERSIAN.keys()
    for table in (i18n.PERSIAN, i18n.SPANISH, i18n.CHINESE, i18n.ARABIC):
        for english, translated in table.items():
            assert names(english) == names(translated), english


def test_arabic_reads_right_to_left_and_translates_the_interface():
    try:
        i18n.set_language("ar")
        assert i18n.is_rtl() and i18n.side("left") == "right"
        assert i18n.tr("Capture") == "الالتقاط"
        assert i18n.tr("Page {number}", number=7) == "الصفحة 7"
        assert i18n.tr("Screenshots in  {path}", path="C:\\a_1") == "تُحفظ اللقطات هنا:\nC:\\a_1"
        i18n.set_language("zh")  # a left-to-right language is not mirrored
        assert not i18n.is_rtl()
    finally:
        i18n.set_language("en")


def test_arabic_shows_only_two_reader_names_in_arabic():
    try:
        i18n.set_language("ar")
        assert i18n.shown_name("EPUB/Text (customized)") == "نصي (EPUB) (مخصص)"
        assert i18n.shown_name("Fidibo") == "Fidibo"  # an Iranian brand: Latin letters stay
        i18n.set_language("fa")
        assert i18n.shown_name("Fidibo") == "فیدیبو"
        i18n.set_language("en")
        assert i18n.shown_name("Fidibo") == "Fidibo"
    finally:
        i18n.set_language("en")


def test_every_arabic_text_is_really_arabic():
    """No leftover English: each text has an Arabic letter, unless it is only names and symbols."""
    import re

    arabic = re.compile("[\u0621-\u064a]")
    same_as_english = [
        key for key, value in i18n.ARABIC.items()
        if not arabic.search(value) and value == key and re.search("[A-Za-z]{4,}", key)
    ]  # fmt: skip
    assert same_as_english == []
    assert sum(1 for value in i18n.ARABIC.values() if arabic.search(value)) > 590


def test_arabic_only_letters_are_joined_and_ligatured():
    def drawn(text):
        return "".join(cell.glyph for cell in rtl.layout_line(text, force_rtl=True)[0])

    # lam + alef with hamza below (in "الإعدادات") becomes one ligature, not two letters
    assert "\ufef9" in drawn("الإعدادات") or "\ufefa" in drawn("الإعدادات")
    assert "\ufefb" in drawn("لا") or "\ufefc" in drawn("لا")
    # teh marbuta and alef maksura are drawn in their joined forms (no raw letters left over)
    shaped = drawn("مكتبة") + drawn("الأولى")
    assert "ة" not in shaped and "ى" not in shaped and "أ" not in shaped


def test_the_words_for_the_free_space_prompt_are_translated_everywhere():
    # space_prompt shows tr("capture") or tr("screenshot") inside a sentence
    for table in (i18n.PERSIAN, i18n.SPANISH, i18n.CHINESE, i18n.ARABIC):
        for word in ("capture", "screenshot"):
            assert table[word] != word, word


def test_a_tanween_follows_its_alef_in_every_language():
    """Written as consonant + tanween + alef, the mark lands on the letter before the alef."""
    for table in (i18n.PERSIAN, i18n.SPANISH, i18n.CHINESE, i18n.ARABIC):
        assert not [text for text in table.values() if "\u064b\u0627" in text]


def test_words_are_placed_right_to_left():
    cells, base = rtl.layout_line("PDF بساز", force_rtl=True)
    drawn = "".join(cell.glyph for cell in cells)
    assert base == 1 and drawn.endswith("PDF")  # the first word is the rightmost one


def test_drawn_text_accepts_color_names_only_tk_knows():
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    try:
        # "gray50" stands in for Windows names such as "SystemButtonText": Pillow knows neither
        assert rtl_draw.render(root, "اسکن", "TkDefaultFont", "gray50").width() > 1
    finally:
        root.destroy()


def test_a_version_number_stays_in_one_piece_in_a_right_to_left_line():
    cells, _ = rtl.layout_line("App v1.0.0 RC1 · دسامبر", force_rtl=True)
    assert "".join(cell.glyph for cell in cells).endswith("App v1.0.0 RC1")


def test_both_brackets_of_a_pair_face_the_same_way():
    def drawn(text):
        return "".join(cell.glyph for cell in rtl.layout_line(text, force_rtl=True)[0])

    assert "PDF (pypdf 7.2.0)" in drawn("جزء PDF (pypdf 7.2.0) نصب شد.")


def test_a_damaged_language_file_falls_back_to_english(tmp_path, monkeypatch):
    monkeypatch.setattr(i18n, "LANGUAGES", tmp_path)
    assert i18n._load("fa") == {}  # missing
    (tmp_path / "fa.json").write_text("{ broken", encoding="utf-8")
    assert i18n._load("fa") == {}
    monkeypatch.setitem(i18n.SPANISH, "Page {number}", "Página {numero}")
    try:
        i18n.set_language("es")
        assert i18n.tr("Page {number}", number=3) == "Page 3"
    finally:
        i18n.set_language("en")


def test_uneven_segments_fit_their_labels_and_take_the_right_clicks():
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    try:
        themer = Themer(PALETTES["light"])
        options = [("a", "A"), ("b", "A much longer label"), ("c", "C")]
        chosen: list[str] = []
        font = tkfont.nametofont("TkDefaultFont")
        control = Segmented(root, themer, 1.0, options, "a", chosen.append, font, even=False)
        widths = [right - left for left, right in zip(control.edges, control.edges[1:])]
        assert widths[1] > widths[0] and widths[1] > widths[2]
        for value, left, right in zip("abc", control.edges, control.edges[1:]):
            for x in (left, right - 1):
                control.value = ""
                control._on_click(SimpleNamespace(x=x))
                assert chosen[-1] == value
    finally:
        root.destroy()


def test_the_language_menu_reports_only_a_different_language():
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    try:
        chosen: list[str] = []
        menu = LanguageMenu(
            root, Themer(PALETTES["light"]), 1.0, Fonts(root),
            [("en", "English"), ("es", "Español")], "en", chosen.append,
        )  # fmt: skip
        menu._pick(0)
        assert chosen == []
        menu._pick(1)
        assert chosen == ["es"]
        assert menu.selected == 0  # the rebuilt window shows the new one; a refusal keeps this
    finally:
        root.destroy()
