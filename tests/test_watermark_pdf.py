"""Watermarks on an existing PDF (overlay) and the optional pypdf installer."""

from __future__ import annotations

import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path

import pytest

from bookscreenshot import pdfsupport
from bookscreenshot import watermark as wm
from bookscreenshot import watermark_pdf as wp

pypdf = pytest.importorskip("pypdf")


def style(**kw) -> wm.WatermarkStyle:
    base = {"text": "Mark", "color": "#ff0000", "opacity": 100, "size": "large"}
    return wm.WatermarkStyle(**{**base, **kw})


def make_pdf(path, sizes=((400, 600),) * 3, rotate=None, cropbox=None):
    writer = pypdf.PdfWriter()
    for width, height in sizes:
        writer.add_blank_page(width, height)
    for index, angle in (rotate or {}).items():
        writer.pages[index].rotate(angle)
    for index, box in (cropbox or {}).items():
        writer.pages[index].cropbox = pypdf.generic.RectangleObject(box)
    writer.add_metadata({"/Title": "Original title"})
    with open(path, "wb") as handle:
        writer.write(handle)
    return path


# ---- geometry -------------------------------------------------------------------------------


def test_layer_matrix_for_every_rotation():
    # a 100x50 picture at the bottom-left corner of a page shown 400 wide and 600 high
    cases = {
        0: (100, 0, 0, 50, 0, 0),
        90: (0, 100, -50, 0, 600, 0),
        180: (-100, 0, 0, -50, 400, 600),
        270: (0, -100, 50, 0, 0, 400),
    }
    for rotation, expected in cases.items():
        assert wp.layer_matrix(rotation, (400, 600), 0, 0, 100, 50) == expected, rotation


def test_layer_matrix_keeps_the_picture_on_the_page_for_every_rotation():
    for rotation in (0, 90, 180, 270):
        unrotated = (400, 600) if rotation in (0, 180) else (600, 400)
        convert = wp.to_user_space(rotation, 400, 600)
        for u, v in ((0, 0), (400, 0), (0, 600), (400, 600)):
            x, y = convert(u, v)
            assert 0 <= x <= unrotated[0] and 0 <= y <= unrotated[1]


# ---- the new file -------------------------------------------------------------------------------


def test_watermark_is_added_to_a_copy_and_the_original_is_untouched(tmp_path):
    source = make_pdf(tmp_path / "book.pdf")
    before = source.read_bytes()
    rules = [
        wm.WatermarkRule(page="first", style=style()),
        wm.WatermarkRule(page="last", style=style()),
    ]
    result = wp.watermark_existing_pdf(source, tmp_path / "out.pdf", rules)
    assert result.ok and result.applied_pages == [1, 3] and not result.warnings
    assert source.read_bytes() == before
    out = pypdf.PdfReader(str(tmp_path / "out.pdf"))
    assert len(out.pages) == 3
    assert out.metadata.title == "Original title"
    first, middle = out.pages[0], out.pages[1]
    assert "/XObject" in first["/Resources"]
    assert "/XObject" not in middle.get("/Resources", {})  # an unselected page is not changed


def test_only_enabled_rules_apply_and_unselected_pages_stay_as_they_were(tmp_path):
    source = make_pdf(tmp_path / "book.pdf")
    rules = [
        wm.WatermarkRule(page="first", style=style(), enabled=False),
        wm.WatermarkRule(page="number", number=2, style=style()),
    ]
    result = wp.watermark_existing_pdf(source, tmp_path / "out.pdf", rules)
    assert result.applied_pages == [2]


def test_several_watermarks_on_one_page(tmp_path):
    source = make_pdf(tmp_path / "book.pdf")
    rules = [
        wm.WatermarkRule(page="first", style=style(position="top_left")),
        wm.WatermarkRule(page="first", style=style(position="bottom_right", text="Two")),
    ]
    assert wp.watermark_existing_pdf(source, tmp_path / "o.pdf", rules).applied_pages == [1]
    page = pypdf.PdfReader(str(tmp_path / "o.pdf")).pages[0]
    assert len(page["/Resources"]["/XObject"]) >= 2


def test_refuses_to_replace_the_original(tmp_path):
    source = make_pdf(tmp_path / "book.pdf")
    rules = [wm.WatermarkRule(page="first", style=style())]
    with pytest.raises(wp.PdfWatermarkError, match="different name"):
        wp.watermark_existing_pdf(source, source, rules)
    assert pypdf.PdfReader(str(source)).metadata.title == "Original title"


def test_problems_are_explained(tmp_path):
    source = make_pdf(tmp_path / "book.pdf", sizes=((300, 300),))
    rule = wm.WatermarkRule(page="number", number=9, style=style())
    with pytest.raises(wp.PdfWatermarkError, match="applies"):
        wp.watermark_existing_pdf(source, tmp_path / "o.pdf", [rule])
    with pytest.raises(wp.PdfWatermarkError, match="could not be found"):
        wp.watermark_existing_pdf(tmp_path / "missing.pdf", tmp_path / "o.pdf", [rule])
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"not a pdf at all")
    with pytest.raises(wp.PdfWatermarkError, match="could not be read"):
        wp.watermark_existing_pdf(bad, tmp_path / "o.pdf", [rule])
    assert not (tmp_path / "o.pdf").exists()  # nothing half-written is left behind


def test_an_empty_text_watermark_is_reported_not_silently_ignored(tmp_path):
    source = make_pdf(tmp_path / "book.pdf")
    rule = wm.WatermarkRule(page="first", style=style(text="  "))
    with pytest.raises(wp.PdfWatermarkError, match="No watermark"):
        wp.watermark_existing_pdf(source, tmp_path / "o.pdf", [rule])


# ---- what the person actually sees -------------------------------------------------------------


def red_box(image):
    """Bounding box of the strongly red pixels, or None."""
    rgb = image.convert("RGB")
    xs, ys = [], []
    pixels = rgb.load()
    for y in range(rgb.height):
        for x in range(rgb.width):
            r, g, b = pixels[x, y]
            if r > 200 and g < 80 and b < 80:
                xs.append(x)
                ys.append(y)
    return (min(xs), min(ys), max(xs), max(ys)) if xs else None


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_watermark_lands_in_the_right_corner_as_shown(tmp_path, rotation):
    pdfium = pytest.importorskip("pypdfium2")
    source = make_pdf(tmp_path / "book.pdf", sizes=((400, 600),), rotate={0: rotation})
    rule = wm.WatermarkRule(page="first", style=style(position="top_left", size="medium"))
    wp.watermark_existing_pdf(source, tmp_path / "o.pdf", [rule])
    page = pdfium.PdfDocument(str(tmp_path / "o.pdf"))[0]
    image = page.render(scale=1).to_pil()
    box = red_box(image)
    assert box is not None
    assert box[2] < image.width * 0.6 and box[3] < image.height * 0.3  # top-left of what is shown


def test_cropbox_offset_is_respected(tmp_path):
    pdfium = pytest.importorskip("pypdfium2")
    source = make_pdf(tmp_path / "book.pdf", sizes=((500, 500),), cropbox={0: [50, 50, 450, 350]})
    rule = wm.WatermarkRule(page="first", style=style(position="bottom_right", size="medium"))
    wp.watermark_existing_pdf(source, tmp_path / "o.pdf", [rule])
    image = pdfium.PdfDocument(str(tmp_path / "o.pdf"))[0].render(scale=1).to_pil()
    box = red_box(image)
    assert box and box[0] > image.width * 0.4 and box[1] > image.height * 0.6


def test_opacity_makes_the_watermark_paler(tmp_path):
    pdfium = pytest.importorskip("pypdfium2")
    source = make_pdf(tmp_path / "book.pdf", sizes=((400, 600),))
    rule = wm.WatermarkRule(page="first", style=style(opacity=30, position="center"))
    wp.watermark_existing_pdf(source, tmp_path / "o.pdf", [rule])
    image = pdfium.PdfDocument(str(tmp_path / "o.pdf"))[0].render(scale=1).to_pil().convert("RGB")
    assert red_box(image) is None  # never fully red...
    assert image.getchannel('G').getextrema()[0] < 255  # ...but it is there


# ---- installing pypdf ---------------------------------------------------------------------------


def build_wheel(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return buffer.getvalue()


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


FAKE_PYPDF = b"""
__version__ = "7.2.0"
class PdfWriter:
    def add_blank_page(self, width, height):
        return object()
"""


class FakePyPI:
    def __init__(self, files=None, tamper=False):
        default = {"pypdf/__init__.py": FAKE_PYPDF, "pypdf-7.2.0.dist-info/METADATA": b"x"}
        data = build_wheel(files or default)
        self.filename = "pypdf-7.2.0-py3-none-any.whl"
        self.url = f"https://files.pythonhosted.org/p/{self.filename}"
        self.blob = data + (b"x" if tamper else b"")
        self.json = {
            "releases": {
                "7.2.0": [
                    {
                        "filename": self.filename, "packagetype": "bdist_wheel", "yanked": False,
                        "url": self.url, "size": len(data),
                        "digests": {"sha256": hashlib.sha256(data).hexdigest()},
                    }
                ]
            }
        }

    def __call__(self, url, timeout=None):
        if url == "https://pypi.org/pypi/pypdf/json":
            return FakeResponse(json.dumps(self.json).encode())
        return FakeResponse(self.blob)


@pytest.fixture
def isolated_pypdf():
    path, modules = list(sys.path), {k: v for k, v in sys.modules.items() if k.startswith("pypdf")}
    for key in modules:
        del sys.modules[key]
    # hide any pypdf of this environment so the managed folder is what gets tested
    sys.path[:] = [p for p in sys.path if not (Path(p or ".") / "pypdf" / "__init__.py").exists()]
    yield
    for key in [k for k in sys.modules if k.startswith("pypdf")]:
        del sys.modules[key]
    sys.modules.update(modules)
    sys.path[:] = path


def test_pypdf_install_succeeds_into_the_managed_folder(tmp_path, isolated_pypdf):
    managed = tmp_path / "Modules" / "site-packages"
    messages = []
    result = pdfsupport.install_pypdf(
        managed, lambda m, f: messages.append((m, f)), opener=FakePyPI(), python=(3, 13)
    )
    assert result.ok, result.message
    assert result.version == "7.2.0" and messages[-1][1] == 1.0
    assert (managed / "pypdf" / "__init__.py").exists()
    assert pdfsupport.is_available(managed)
    assert not (tmp_path / "Modules" / ".staging_pdf").exists()


def test_pypdf_install_rejects_a_tampered_download_and_leaves_nothing(tmp_path, isolated_pypdf):
    managed = tmp_path / "Modules" / "site-packages"
    result = pdfsupport.install_pypdf(managed, opener=FakePyPI(tamper=True), python=(3, 13))
    assert not result.ok and "integrity" in result.message.lower()
    assert not (managed / "pypdf").exists()


def test_pypdf_install_that_does_not_work_is_undone(tmp_path, isolated_pypdf):
    managed = tmp_path / "Modules" / "site-packages"
    broken = {"pypdf/__init__.py": b"raise RuntimeError('broken')\n"}
    result = pdfsupport.install_pypdf(managed, opener=FakePyPI(broken), python=(3, 13))
    assert not result.ok
    assert not (managed / "pypdf").exists()


def test_pypdf_install_reports_no_internet(tmp_path, isolated_pypdf):
    import urllib.error

    def offline(url, timeout=None):
        raise urllib.error.URLError("no route")

    result = pdfsupport.install_pypdf(tmp_path / "m", opener=offline, python=(3, 13))
    assert not result.ok and "internet" in result.message.lower()
