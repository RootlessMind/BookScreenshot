"""The OCR tab, and how the books are found."""

from __future__ import annotations

import time

import pytest
from PIL import Image

from bookscreenshot.gui import ocr_flow
from bookscreenshot.gui.ocr_options import OptionsDialog
from bookscreenshot.gui.ocr_page import OcrPage
from bookscreenshot.gui.settings_window import InstallDialog
from bookscreenshot.ocr import library, runner

from .test_output_card import make_app
from .test_screenshots_gui import shot_app, stub_app  # noqa: F401  (the fixtures)


def pictures(folder, count=2):
    folder.mkdir(parents=True)
    for number in range(1, count + 1):
        Image.new("RGB", (8, 8)).save(folder / f"{number}.png")


def pdf(path, count=2):
    images = [Image.new("RGB", (8, 8)) for _ in range(count)]
    images[0].save(path, save_all=True, append_images=images[1:])


def test_books_are_found_and_doubles_are_noticed(tmp_path):
    pictures(tmp_path / "one")
    pictures(tmp_path / "two", 3)
    pictures(tmp_path / "one - OCR")
    pdf(tmp_path / "one.pdf")
    pdf(tmp_path / "other.pdf", 5)
    books = {b.name: b for b in library.find_books(tmp_path)}
    assert set(books) == {"one", "two", "other"}
    assert [(s.is_pdf, s.selected) for s in books["one"].sources] == [(False, True), (True, False)]


def test_a_folder_of_pictures_with_its_pdf_inside_is_one_book(tmp_path):
    pictures(tmp_path / "shots")
    pdf(tmp_path / "shots" / "My title.pdf")
    (book,) = library.find_books(tmp_path / "shots")
    assert len(book.sources) == 2


def wait_for(app, condition, seconds=5.0):
    end = time.time() + seconds
    while time.time() < end:
        app.root.update()
        if condition():
            return True
        time.sleep(0.02)
    return False


def windows(app, kind):
    return [w for w in app.root.winfo_children() if isinstance(w, kind)]


@pytest.fixture
def app():
    """A whole application."""
    application = make_app()
    yield application
    application._closing = True
    application._destroy_for_reload()


@pytest.fixture
def tab(shot_app, tmp_path, monkeypatch):  # noqa: F811
    shot_app.pdf_dir = ""
    monkeypatch.setattr(ocr_flow.OcrModule, "is_installed", lambda self: True)
    monkeypatch.setattr(ocr_flow, "open_folder", lambda _path: None)
    pictures(tmp_path / "lib" / "a")
    pictures(tmp_path / "lib" / "b")
    page = OcrPage(shot_app.root, shot_app)
    page.pack()
    page.add_books(library.find_books(tmp_path / "lib"))
    page.add_books(library.find_books(tmp_path / "lib"))  # adding twice changes nothing
    shot_app.root.update()
    return page


def test_books_are_read_one_by_one_and_a_failure_does_not_stop_them(
    shot_app, tab, monkeypatch  # noqa: F811
):
    seen = []

    def fake(module, source, out, **kwargs):
        seen.append((source.name, kwargs["picture_pages"], kwargs["formats"]))
        return runner.OcrResult(source.name != "a", "boom")

    monkeypatch.setattr(runner, "run_ocr", fake)
    tab._start()
    (options,) = windows(shot_app, OptionsDialog)
    options._start()
    assert wait_for(shot_app, lambda: windows(shot_app, InstallDialog))
    (dialog,) = windows(shot_app, InstallDialog)
    assert wait_for(shot_app, lambda: dialog._finished)
    assert seen == [("a", "1", ("epub",)), ("b", "1", ("epub",))]
    assert "a: boom" in dialog.status.cget("text")
    dialog.destroy()


def test_bad_picture_pages_are_not_accepted(shot_app, tab):  # noqa: F811
    tab.pages_vars[0].set("one")
    tab._start()
    assert not windows(shot_app, OptionsDialog)


def test_a_second_read_gets_its_own_folder(tmp_path):
    (tmp_path / "Book - OCR").mkdir()
    assert ocr_flow.unique_folder(str(tmp_path), "Book - OCR").endswith("Book - OCR 2")


def test_the_estimate_grows_with_what_is_kept():
    from bookscreenshot.ocr.estimate import estimate

    small = estimate(214, ("epub",), False, 400_000)
    big = estimate(214, ("epub", "pdf"), True, 400_000)
    assert small.final_bytes < 2_000_000 < big.final_bytes <= big.peak_bytes
    assert small.minutes == 5


def test_a_screenshot_is_read_beside_itself(shot_app, tmp_path, monkeypatch):  # noqa: F811
    from bookscreenshot.gui import ocr_after

    seen = []
    monkeypatch.setattr(ocr_flow.OcrModule, "is_installed", lambda self: True)
    monkeypatch.setattr(ocr_after, "read_books", lambda *a, **k: (seen.append(a), k["cleanup"]()))
    shot = tmp_path / "shot.png"
    Image.new("RGB", (8, 8)).save(shot)
    ocr_after.read_screenshot(shot_app, shot)
    ((*_, jobs, options),) = seen
    assert jobs[0].parent == str(tmp_path) and options["formats"] == ("md",)
    assert shot.exists() and not jobs[0].source.exists()


def test_after_capture_asks_for_picture_pages(shot_app, monkeypatch):  # noqa: F811
    from bookscreenshot.gui import ocr_after

    monkeypatch.setattr(ocr_flow.OcrModule, "is_installed", lambda self: True)
    chosen = []
    ocr_after.choose(shot_app, chosen.append, ask_pictures=True)
    (dialog,) = windows(shot_app, OptionsDialog)
    dialog.pictures.set("x")
    dialog._start()
    assert not chosen
    dialog.pictures.set("1, 4-5")
    dialog._start()
    assert chosen[0]["picture_pages"] == "1, 4-5"


def test_screenshot_switch_asks_what_to_create(app, monkeypatch):
    monkeypatch.setattr(ocr_flow.OcrModule, "is_installed", lambda self: True)
    app.select_tab("screenshot")
    page = app.pages["screenshot"]
    page._on_ocr(True)
    (dialog,) = windows(app, OptionsDialog)
    dialog.switches["docx"].set(True)
    dialog._start()
    assert app.screenshots.read_text
    assert app.screenshots.read_options["formats"] == ("epub", "docx")


def test_tab_contents_are_part_of_the_window_state(app, tmp_path):
    pictures(tmp_path / "book")
    app.select_tab("images")
    images = app.pages["images"]
    images.set_folder(str(tmp_path / "book"))
    images.name_var.set("Mine")
    images._set_out(str(tmp_path))
    app.select_tab("ocr")
    app.pages["ocr"].add_books(library.find_books(tmp_path / "book"))
    state = app._window_state()
    images.name_var.set("")
    images.pdf_dir = ""
    app.pages["ocr"]._clear()
    app._restore_window_state(state)
    assert images.name_var.get() == "Mine" and images.pdf_dir == str(tmp_path)
    assert [b.name for b in app.pages["ocr"].books] == ["book"]


def test_taking_a_screenshot_closes_open_lists(app):
    from bookscreenshot.gui.dropdown import Dropdown

    box = app.language_switch
    box.open()
    assert box._popup is not None
    Dropdown.close_all()
    assert box._popup is None


@pytest.mark.parametrize("mode_name", ["WINDOW", "CONTENT"])
def test_the_app_stays_on_screen_when_a_window_is_chosen(app, monkeypatch, mode_name):
    from bookscreenshot.gui import screenshot_flow

    hidden = []
    monkeypatch.setattr(screenshot_flow.windows, "is_supported", lambda: True)
    monkeypatch.setattr(app, "hide_window", lambda: hidden.append(True))
    monkeypatch.setattr(app.screenshots, "_run", lambda mode: None)
    app.screenshots.busy = False
    app.screenshots.take(getattr(screenshot_flow.Mode, mode_name))
    app.screenshots.busy = False
    assert not hidden


def test_the_help_button_and_f1_open_the_wiki(app, monkeypatch):
    import webbrowser

    opened = []
    monkeypatch.setattr(webbrowser, "open", opened.append)
    app.help_button.command()
    app.root.focus_force()
    app.root.update()
    app.root.event_generate("<F1>", when="now")
    assert opened == ["https://github.com/RootlessMind/BookScreenshot/wiki"] * 2


@pytest.mark.parametrize("answer", ["yes", "no"])
def test_an_epub_with_text_asks_before_reading(shot_app, tmp_path, monkeypatch, answer):  # noqa: F811
    from bookscreenshot.gui import ocr_page

    from .test_ocr import _epub

    monkeypatch.setattr(ocr_flow.OcrModule, "is_installed", lambda self: True)
    asked = []
    monkeypatch.setattr(ocr_page, "Dialog", lambda *a, **k: asked.append((a, k)))
    _epub(tmp_path / "typed.epub", text="<p>" + "word " * 500 + "</p>")
    shot_app.pdf_dir = ""
    page = OcrPage(shot_app.root, shot_app)
    page.add_books([library.container_book(tmp_path / "typed.epub")])
    page._start()
    ((args, kwargs),) = asked
    assert "typed.epub" in args[2] and not windows(shot_app, OptionsDialog)
    kwargs["on_result"](answer)
    assert len(windows(shot_app, OptionsDialog)) == (answer == "yes")


def test_books_that_were_read_leave_the_list(shot_app, tmp_path):  # noqa: F811
    pictures(tmp_path / "one")
    pictures(tmp_path / "two", 3)
    pdf(tmp_path / "one.pdf")
    page = OcrPage(shot_app.root, shot_app)
    page.add_books(library.find_books(tmp_path))
    one, two = page.books
    one.sources[1].selected = True  # the pictures and the PDF are both ticked
    page.finished([one.sources[0].path])
    assert page.books == [one, two] and [s.selected for s in one.sources] == [False, True]
    page.finished([one.sources[1].path, two.sources[0].path])
    assert page.books == []


def test_books_that_were_read_leave_the_list(shot_app, tmp_path):  # noqa: F811
    pictures(tmp_path / "done")
    pictures(tmp_path / "failed")
    pictures(tmp_path / "half")
    pdf(tmp_path / "half" / "half.pdf")
    shot_app.pdf_dir = ""
    page = OcrPage(shot_app.root, shot_app)
    page.add_books(library.find_books(tmp_path))
    half = next(b for b in page.books if b.name == "half")
    half.sources[1].selected = True  # read both; only the pictures succeed
    page.finished([tmp_path / "done", tmp_path / "half"])
    assert sorted(b.name for b in page.books) == ["failed", "half"]
    assert [s.selected for s in half.sources] == [False, True]


def test_license_links_in_the_install_window_open(shot_app, monkeypatch):  # noqa: F811
    from bookscreenshot.gui import dialogs
    from bookscreenshot.ocr import installer

    opened = []
    monkeypatch.setattr(dialogs, "open_link", opened.append)
    window = dialogs.Dialog(
        shot_app, "OCR module", "x", [("Close", "ok", "primary")],
        entries=installer.license_entries(),
    )  # fmt: skip
    shot_app.root.update()
    assert [f.url for f in window.links] == [url for _n, _t, url in installer.LICENSES]
    window.links[0]._enter(None)
    window.destroy()
    assert opened == [installer.LICENSES[0][2]]


def test_reading_counts_in_the_capture_space_check(tmp_path, monkeypatch):
    from bookscreenshot import sizing

    monkeypatch.setattr(sizing, "free_bytes", lambda _folder: 10 * sizing.GB)
    small = sizing.CaptureEstimate(1, sizing.MB, 0, True)
    assert not sizing.check_space(small, tmp_path)
    assert sizing.check_space(small, tmp_path, extra=20 * sizing.GB)


def test_pdf_pages_get_thumbnails(tmp_path):
    pytest.importorskip("pypdfium2")
    from bookscreenshot.ocr import OcrModule, runner

    pages = [Image.new("RGB", (200, 300), "white") for _ in range(14)]
    pages[0].save(tmp_path / "book.pdf", save_all=True, append_images=pages[1:])
    thumbs = runner.PdfThumbnails(OcrModule(tmp_path), tmp_path / "book.pdf", 14)
    with Image.open(thumbs[12:24][-1]) as picture:
        assert max(picture.size) == 300
    assert len(thumbs[0:12]) == 12
