"""The optional OCR module: installer, worker process, runner and EPUB fix."""

from __future__ import annotations

import hashlib
import io
import json
import threading
import zipfile
from pathlib import Path

import pytest

from bookscreenshot.ocr import OcrModule, installer, outputs, runner
from bookscreenshot.ocr.module import FONT_FILE, MODEL_FILES

# -- a fake network --------------------------------------------------------------------


class FakeResponse:
    def __init__(self, data: bytes, url: str):
        self._io = io.BytesIO(data)
        self.url = url
        self.headers = {"Content-Length": str(len(data))}

    def read(self, size: int = -1) -> bytes:
        return self._io.read(size)

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


def wheel_bytes(top: str, dist: str) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(f"{top}/__init__.py", "")
        archive.writestr(f"{dist}.dist-info/METADATA", "")
    return buffer.getvalue()


class FakeNetwork:
    def __init__(self):
        self.files: dict[str, bytes] = {}
        self.json: dict[str, dict] = {}
        self.requested: list[str] = []

    def add_package(self, name: str, version: str, module: str) -> None:
        data = wheel_bytes(module.split(".")[0], f"{name.replace('-', '_')}-{version}")
        filename = f"{name.replace('-', '_')}-{version}-py3-none-any.whl"
        url = f"https://files.pythonhosted.org/{filename}"
        self.files[url] = data
        self.json[installer.PYPI_VERSION_JSON.format(name=name, version=version)] = {
            "urls": [
                {
                    "filename": filename,
                    "url": url,
                    "packagetype": "bdist_wheel",
                    "size": len(data),
                    "digests": {"sha256": hashlib.sha256(data).hexdigest()},
                }
            ]
        }

    def __call__(self, url: str, timeout: float = 0):
        self.requested.append(url)
        if url in self.json:
            return FakeResponse(json.dumps(self.json[url]).encode(), url)
        if url in self.files:
            return FakeResponse(self.files[url], url)
        raise AssertionError(f"unexpected request {url}")


@pytest.fixture
def network(monkeypatch):
    net = FakeNetwork()
    for name, version, module in installer.PACKAGES:
        net.add_package(name, version, module)
    font = b"font-bytes"
    net.files[installer.FONT_URL] = font
    monkeypatch.setattr(installer, "FONT_SHA256", hashlib.sha256(font).hexdigest())
    monkeypatch.setattr(installer, "FONT_SIZE", len(font))
    models: dict[str, bytes] = {}
    for name in MODEL_FILES:
        data = f"model {name}".encode()
        url = installer.MODEL_URL.format(repo=installer.MODEL_REPO, revision="v1.8.1", name=name)
        net.files[url] = data
        models[url] = data
    net.expected = lambda url: (hashlib.sha256(models[url]).hexdigest(), len(models[url]))
    return net


def install(module, network, opener=None, **options):
    messages: list[tuple[str, float | None]] = []
    settings = {
        "expected_for_model": network.expected,
        "local": lambda _name, _version, _site: None,
        "check": lambda _module: "checked",
        **options,
    }
    result = installer.install_ocr(
        module, lambda m, f: messages.append((m, f)), opener=opener or network, **settings
    )  # fmt: skip
    return result, messages


# -- installer ---------------------------------------------------------------------------


def test_a_fresh_install_downloads_checks_and_records_everything(tmp_path, network):
    module = OcrModule(tmp_path)
    assert not module.is_installed()
    result, messages = install(module, network)
    assert result.ok, result.message
    assert module.is_installed()
    assert (module.site / "ketab_ocr" / "__init__.py").is_file()
    assert (module.models / "book" / "layout.onnx").is_file()
    assert module.font_path() == module.fonts / FONT_FILE
    assert not (module.root / ".staging").exists()
    fractions = [f for _m, f in messages if f is not None]
    assert fractions == sorted(fractions) and fractions[-1] == 1.0


def test_packages_this_computer_has_are_copied_not_downloaded(tmp_path, network):
    def local(name, version, site):
        if name != "numpy":
            return None
        (site / f"numpy-{version}.dist-info").mkdir(parents=True)
        return ["numpy"]

    module = OcrModule(tmp_path)
    result, _ = install(module, network, local=local)
    assert result.ok, result.message
    assert not any("numpy" in url for url in network.requested)


def test_a_copied_folder_installs_without_internet(tmp_path, network):
    import urllib.error

    def offline(*_args, **_kwargs):
        raise urllib.error.URLError("offline")

    first = OcrModule(tmp_path / "a" / "Modules")
    assert install(first, network, search=[])[0].ok
    second = OcrModule(tmp_path / "b")
    result, _ = install(second, network, opener=offline, expected_for_model=offline,
                        source=first.root.parent, search=[])  # fmt: skip
    assert result.ok, result.message
    assert second.is_installed()


def test_a_folder_made_for_another_python_is_not_used(tmp_path, network):
    module = OcrModule(tmp_path)
    assert install(module, network, search=[])[0].ok
    marker = module.read_marker()
    module.write_marker({**marker, "python": "3.1 other"})
    assert not module.is_installed() and module.made_for() == "3.1 other"


def test_a_file_that_fails_its_check_undoes_the_whole_install(tmp_path, network):
    wrong = next(url for url in network.files if url.endswith("lines.onnx"))
    original = network.expected
    network.expected = lambda url: (
        ("0" * 64, len(network.files[url])) if url == wrong else original(url)
    )
    module = OcrModule(tmp_path)
    result, _ = install(module, network)
    assert not result.ok and "integrity" in result.message
    assert not module.root.exists()


def test_a_wheel_from_another_host_is_refused(tmp_path, network):
    key = next(iter(network.json))
    network.json[key]["urls"][0]["url"] = "https://evil.example/x.whl"
    result, _ = install(OcrModule(tmp_path), network)
    assert not result.ok and "unexpected address" in result.message


def test_models_fall_back_to_main_when_the_tag_is_missing(tmp_path, network):
    import urllib.error

    tagged = {url for url in network.files if "/resolve/v1.8.1/" in url}
    for url in tagged:
        network.files[url.replace("/v1.8.1/", "/main/")] = network.files[url]

    def opener(url, timeout=0):
        if url in tagged:
            raise urllib.error.HTTPError(url, 404, "not found", {}, None)
        return network(url, timeout)

    expected = network.expected
    network.expected = lambda url: expected(url.replace("/main/", "/v1.8.1/"))
    result, _ = install(OcrModule(tmp_path), network, opener=opener)
    assert result.ok, result.message


def test_the_module_is_not_ready_when_a_model_file_is_missing(tmp_path, network):
    module = OcrModule(tmp_path)
    install(module, network)
    (module.models / "book" / "tables.onnx").unlink()
    assert not module.is_installed()


# -- the EPUB fix --------------------------------------------------------------------------


def make_epub(path: Path) -> None:
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip")
        z.writestr("OEBPS/style.css", "body{direction:rtl}")
        z.writestr("OEBPS/content.opf", "<package><manifest></manifest></package>")
        z.writestr(
            "OEBPS/p0.xhtml",
            '<html dir="rtl"><body><p>سلام</p><div class="x"><h3>t</h3></div></body></html>',
        )


def test_epub_blocks_are_marked_right_to_left_and_the_font_goes_inside(tmp_path):
    epub, font = tmp_path / "b.epub", tmp_path / "f.ttf"
    make_epub(epub)
    font.write_bytes(b"x")
    outputs.fix_epub(epub, font)
    outputs.fix_epub(epub, font)  # again: nothing is added twice
    with zipfile.ZipFile(epub) as z:
        assert z.namelist()[0] == "mimetype" and z.infolist()[0].compress_type == 0
        page = z.read("OEBPS/p0.xhtml").decode()
        for tag in ('<p dir="rtl">', '<h3 dir="rtl">', '<div dir="rtl" class="x">'):
            assert tag in page
        assert page.count('dir="rtl"') == 5  # html, body, p, div, h3
        assert z.read("OEBPS/style.css").count(b"rtl-fix") == 1
        assert z.namelist().count("OEBPS/fonts/persian.ttf") == 1
        assert z.read("OEBPS/content.opf").count(b"persian-font") == 1


def test_without_a_font_the_epub_is_still_right_to_left(tmp_path):
    epub = tmp_path / "b.epub"
    make_epub(epub)
    outputs.fix_epub(epub, None)
    with zipfile.ZipFile(epub) as z:
        assert b"persian.ttf" not in b"".join(z.read(n) for n in z.namelist() if n.endswith(".css"))
        assert '<p dir="rtl">' in z.read("OEBPS/p0.xhtml").decode()


# -- the runner with a fake process -----------------------------------------------------------


class FakeProcess:
    def __init__(self, script, progress_file, returncode=0, hang=False):
        self.script, self.progress_file, self.returncode_value = script, progress_file, returncode
        self.hang, self.terminated, self.polls = hang, False, 0

    def poll(self):
        self.polls += 1
        if self.terminated:
            return -15
        if self.hang:
            return None
        if self.polls == 1:
            with open(self.progress_file, "a", encoding="utf-8") as f:
                for event in self.script:
                    f.write(json.dumps(event) + "\n")
            return None
        self.returncode = self.returncode_value
        return self.returncode

    def terminate(self):
        self.terminated = True

    def wait(self, timeout=None):
        return 0

    def kill(self):
        self.terminated = True


def fake_popen(script, **options):
    def popen(command, **_kw):
        return FakeProcess(script, command[command.index("--progress") + 1], **options)

    return popen


def run_fake(tmp_path, script, **options):
    out = tmp_path / "out"
    out.mkdir()
    messages: list = []
    result = runner.run_ocr(
        OcrModule(tmp_path), tmp_path, out, title="T",
        progress=lambda m, f: messages.append((m, f)),
        popen=fake_popen(script, **options), cancel=options.pop("cancel", None),
    )  # fmt: skip
    return result, messages, out


def test_the_runner_reports_pages_and_the_result(tmp_path):
    script = [
        {"event": "page", "done": 3, "total": 10, "fraction": 0.3, "seconds": 30},
        {"event": "done", "files": ["a.pdf"], "pages": 10},
    ]
    result, messages, out = run_fake(tmp_path, script)
    assert result.ok and result.files == ["a.pdf"]
    assert messages[0][0].startswith("Reading page 3 of 10") and "left" in messages[0][0]
    assert out.exists()


def test_a_worker_error_is_shown_and_leaves_no_folder(tmp_path):
    script = [{"event": "error", "message": "ValueError: boom"}]
    result, _, out = run_fake(tmp_path, script, returncode=1)
    assert not result.ok and "boom" in result.message and not out.exists()


def test_a_crash_without_a_message_still_fails_cleanly(tmp_path):
    result, _, out = run_fake(tmp_path, [], returncode=3)
    assert not result.ok and not out.exists()


def test_canceling_stops_the_worker_and_removes_the_folder(tmp_path):
    cancel = threading.Event()
    cancel.set()
    out = tmp_path / "out"
    out.mkdir()
    process = FakeProcess([], "", hang=True)
    result = runner.run_ocr(
        OcrModule(tmp_path), tmp_path, out, title="T", cancel=cancel, popen=lambda *a, **k: process
    )  # fmt: skip
    assert result.canceled and process.terminated and not out.exists()


# -- the real worker process, with the recognition replaced by a stand-in -------------------------

STAND_IN = """
import sys
import ketab_ocr.book as b
from ketab_ocr.book.page import Line, Page
class R:
    crops = {}
    def __init__(self, name, src):
        line = Line(box=(100, 100, 800, 160), text="سلام دنیا", visual="ایند مالس")
        self.page = Page(name=name, width=2000, height=2200, source=src, order=[0],
                         pairs=[], assets=[], lines=[line])
b.load_models = lambda **kw: "stand-in models"
sys.modules["ketab_ocr.book.convert"].analyze_page = lambda m, name, image, src: R(name, src)
"""


def test_the_real_worker_makes_all_the_files_from_a_folder_of_pictures(tmp_path, monkeypatch):
    pytest.importorskip("ketab_ocr")
    pil = pytest.importorskip("PIL.Image")
    pdfium = pytest.importorskip("pypdfium2")
    (tmp_path / "hook").mkdir()
    (tmp_path / "hook" / "sitecustomize.py").write_text(STAND_IN, encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "hook"))
    shots = tmp_path / "shots"
    shots.mkdir()
    for number in (10, 2, 1):
        pil.new("RGB", (400, 600), "white").save(shots / f"page_{number}.png")
    out = tmp_path / "out"
    messages: list = []
    result = runner.run_ocr(
        OcrModule(tmp_path / "Modules"), shots, out, title="Test",
        formats=("epub", "pdf", "docx", "md"),
        progress=lambda m, f: messages.append((m, f)),
    )  # fmt: skip
    assert result.ok, result.message
    names = {Path(f).name for f in result.files}
    assert names == {
        "searchable.pdf",
        "book.epub",
        "book.docx",
        "book.md",
    }
    assert not (out / "pages").exists() and not (out / "pages-input.pdf").exists()
    assert len(pdfium.PdfDocument(out / "searchable.pdf")) == 3
    text = pdfium.PdfDocument(out / "searchable.pdf")[1].get_textpage().get_text_range()
    # reading order by default: PDFium turns it around, the reader this is for does not
    assert "ایند مالس" in text
    assert any(m.startswith("Reading page 3 of 3") for m, _ in messages)
    with zipfile.ZipFile(out / "book.epub") as z:
        cover = z.read("OEBPS/p0000.xhtml").decode()
        assert "<figure>" in cover and "سلام" not in cover
        assert 'properties="cover-image"' in z.read("OEBPS/content.opf").decode()
        assert 'dir="rtl"' in z.read("OEBPS/p0001.xhtml").decode()


def test_the_real_worker_reports_a_missing_folder_as_an_error(tmp_path, monkeypatch):
    pytest.importorskip("ketab_ocr")
    result = runner.run_ocr(
        OcrModule(tmp_path / "Modules"), tmp_path / "nothing", tmp_path / "out", title="T"
    )
    assert not result.ok and not (tmp_path / "out").exists()


def test_canceling_a_download_keeps_what_was_finished(tmp_path, network):
    module, cancel = OcrModule(tmp_path), threading.Event()

    def opener(url, timeout=0):
        if url.endswith(MODEL_FILES[1]):
            cancel.set()
        return network(url, timeout)

    result, _ = install(module, network, opener=opener, cancel=cancel, search=[])
    assert not result.ok and (module.models / MODEL_FILES[0]).is_file()
    network.requested.clear()
    result, _ = install(module, network, search=[])
    assert result.ok, result.message
    assert not [u for u in network.requested if u.endswith(MODEL_FILES[0])]


def test_models_in_a_chosen_folder_are_not_downloaded(tmp_path, network):
    mine = tmp_path / "mine"
    for name in MODEL_FILES:
        (mine / "models" / name).parent.mkdir(parents=True, exist_ok=True)
        (mine / "models" / name).write_bytes(f"model {name}".encode())
    result, _ = install(OcrModule(tmp_path / "m"), network, source=mine, search=[])
    assert result.ok, result.message
    assert not [u for u in network.requested if u.endswith(".onnx")]


def _epub(path, pages=2, text="", size=(400, 600)):
    import io
    import zipfile

    from PIL import Image

    picture = io.BytesIO()
    Image.new("RGBA", size, (10, 20, 30, 255)).save(picture, "PNG")
    items = "".join(f'<item id="p{n}" href="p{n}.xhtml"/>' for n in range(pages))
    refs = "".join(f'<itemref idref="p{n}"/>' for n in reversed(range(pages)))
    with zipfile.ZipFile(path, "w") as book:
        book.writestr("META-INF/container.xml",
                      '<container><rootfiles><rootfile full-path="O/c.opf"/>'
                      "</rootfiles></container>")  # fmt: skip
        book.writestr("O/c.opf", '<package xmlns="http://www.idpf.org/2007/opf">'
                      f"<manifest>{items}</manifest><spine>{refs}</spine></package>")  # fmt: skip
        for n in range(pages):
            page = f'<html><body>{text}<img src="i/{n}.png"/></body></html>'
            book.writestr(f"O/p{n}.xhtml", page)
            book.writestr(f"O/i/{n}.png", picture.getvalue())


def test_epub_pages_are_extracted_in_reading_order(tmp_path):
    from bookscreenshot.ocr import containers, library

    _epub(tmp_path / "scan.epub", pages=3)
    assert containers.extract_pages(tmp_path / "scan.epub", tmp_path / "out") == 3
    assert [p.name for p in sorted((tmp_path / "out").iterdir())] == [
        "page_00001.png", "page_00002.png", "page_00003.png"
    ]  # fmt: skip
    (tmp_path / "lib").mkdir()
    _epub(tmp_path / "lib" / "scan.epub", pages=3)
    (book,) = library.find_books(tmp_path / "lib")
    assert book.sources[0].is_container and book.sources[0].pages == 3


def test_epub_text_is_noticed_and_no_pictures_is_refused(tmp_path):
    from bookscreenshot.ocr import containers, epub

    _epub(tmp_path / "text.epub", text="<p>" + "word " * 500 + "</p>")
    _epub(tmp_path / "icons.epub", size=(20, 20))
    _epub(tmp_path / "scan.epub")
    assert epub.has_text(tmp_path / "text.epub")
    assert not epub.has_text(tmp_path / "scan.epub")
    assert containers.extract_pages(tmp_path / "text.epub", tmp_path / "out") == 2
    with pytest.raises(ValueError):
        containers.extract_pages(tmp_path / "icons.epub", tmp_path / "none")


def test_assets_go_into_the_text_files(tmp_path):
    from bookscreenshot.ocr.worker import tidy

    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "a.png").write_bytes(b"picture")
    (tmp_path / "book.md").write_text("![](assets/a.png)", "utf-8")
    (tmp_path / "book.html").write_text('<img src="assets/a.png"/>', "utf-8")
    tidy(tmp_path, {"md", "html"}, keep=False)
    assert not (tmp_path / "assets").exists()
    for name in ("book.md", "book.html"):
        assert "data:image/png;base64," in (tmp_path / name).read_text("utf-8")


def _typed_pdf(path: Path) -> None:
    """Page 1 has its own text, page 2 is a scan (one picture and nothing else)."""
    pikepdf = pytest.importorskip("pikepdf")
    image = pytest.importorskip("PIL.Image")
    buffer = io.BytesIO()
    image.new("L", (400, 600), 200).save(buffer, "PDF", resolution=72)
    pdf = pikepdf.Pdf.new()
    pdf.add_blank_page(page_size=(400, 600))
    page = pdf.pages[0]
    font = pikepdf.Dictionary(
        Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica
    )
    page.obj.Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font))
    page.obj.Contents = pdf.make_stream(
        b"BT /F1 24 Tf 40 500 Td (backwards text that is already in this file) Tj ET"
    )
    with pikepdf.open(buffer) as scan:
        pdf.pages.append(scan.pages[0])
        pdf.save(path)


def test_the_real_worker_replaces_the_text_of_a_typed_pdf(tmp_path, monkeypatch):
    pytest.importorskip("ketab_ocr")
    (tmp_path / "hook").mkdir()
    (tmp_path / "hook" / "sitecustomize.py").write_text(STAND_IN, encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "hook"))
    source = tmp_path / "typed.pdf"
    _typed_pdf(source)
    out = tmp_path / "out"
    result = runner.run_ocr(
        OcrModule(tmp_path / "Modules"), source, out, title="T", formats=("pdf",),
        picture_pages="",
    )  # fmt: skip
    assert result.ok, result.message
    assert [Path(f).name for f in result.files] == ["searchable.pdf"]
    texts = _pdf_texts(out / "searchable.pdf")
    assert len(texts) == 2
    assert all("ایند مالس" in t and "backwards" not in t for t in texts)
    assert not (out / "pages-input.pdf").exists()


def _pdf_texts(path: Path) -> list[str]:
    pdfium = pytest.importorskip("pypdfium2")
    document = pdfium.PdfDocument(str(path))
    try:
        return [document[i].get_textpage().get_text_range() for i in range(len(document))]
    finally:
        document.close()


def test_a_page_with_its_own_text_gets_a_new_text_layer(tmp_path):
    pytest.importorskip("ketab_ocr")
    from ketab_ocr.book.output.searchable_pdf import write_searchable_pdf
    from ketab_ocr.book.page import Line, Page
    from ketab_ocr.book.source import iter_pages

    source, prepared = tmp_path / "typed.pdf", tmp_path / "prepared.pdf"
    _typed_pdf(source)
    assert outputs.replace_text_pages(source, prepared)
    pages = []
    for item in iter_pages(prepared):
        assert item.source.scan and not item.source.has_text
        assert item.image.convert("L").getextrema()[0] < 255  # not a blank page
        line = Line(box=(100, 100, 600, 140), text="new reading", visual="new reading")
        pages.append(
            Page(item.name, *item.image.size, [line], [0], [], [], source=item.source)
        )
    assert write_searchable_pdf(pages, tmp_path, tmp_path / "searchable.pdf") == 2
    for text in _pdf_texts(tmp_path / "searchable.pdf"):
        assert text.strip() == "new reading"
    assert "backwards" in _pdf_texts(source)[0]  # the original is not touched


def test_pages_that_are_not_chosen_or_have_no_text_are_left_alone(tmp_path):
    pytest.importorskip("ketab_ocr")
    source = tmp_path / "typed.pdf"
    _typed_pdf(source)
    assert not outputs.replace_text_pages(source, tmp_path / "prepared.pdf", {2})
    assert not (tmp_path / "prepared.pdf").exists()


def test_the_build_leaves_out_everything_the_ocr_module_downloads():
    spec = (Path(__file__).parents[1] / "BookScreenshot.spec").read_text(encoding="utf-8")
    excludes = spec[spec.index("excludes=[") : spec.index("noarchive=")]
    for _name, _version, module in installer.PACKAGES:
        assert f"'{module.split('.')[0]}'" in excludes, module
