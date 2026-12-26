import hashlib
from pathlib import Path

import pytest
from PIL import Image

from bookscreenshot import imagepdf
from bookscreenshot import watermark as wm

pypdf = pytest.importorskip("pypdf")


def test_natural_order_treats_numbers_by_value():
    names = ["page_10.png", "page_2.png", "page_1.png", "Page_3.PNG", "a.png", "page_20.png"]
    assert sorted(names, key=imagepdf.natural_key) == [
        "a.png", "page_1.png", "page_2.png", "Page_3.PNG", "page_10.png", "page_20.png",
    ]  # fmt: skip


def test_list_images_filters_by_type_and_sorts(tmp_path):
    for name in ("p10.jpg", "p2.png", "p1.webp", "notes.txt", "z.PDF", "q.gif"):
        (tmp_path / name).write_bytes(b"x")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "deep.png").write_bytes(b"x")
    found = [Path(p).name for p in imagepdf.list_images(tmp_path)]
    assert found == ["p1.webp", "p2.png", "p10.jpg", "q.gif"]
    assert imagepdf.list_images(tmp_path / "missing") == []


def make(tmp_path):
    paths = []
    Image.new("RGB", (300, 400), (240, 240, 250)).save(tmp_path / "p1.jpg")
    Image.new("RGB", (300, 400), (250, 240, 240)).save(tmp_path / "p2.png")
    Image.new("RGBA", (300, 400), (0, 200, 0, 128)).save(tmp_path / "p3.png")  # transparency
    Image.new("RGB", (300, 400), (10, 10, 200)).save(tmp_path / "p4.webp")
    Image.new("P", (300, 400), 3).save(tmp_path / "p5.gif")
    for name in ("p1.jpg", "p2.png", "p3.png", "p4.webp", "p5.gif"):
        paths.append(str(tmp_path / name))
    return paths


def test_every_supported_format_makes_a_page_and_sources_stay_untouched(tmp_path):
    paths = make(tmp_path)
    digests = [hashlib.sha256(open(p, "rb").read()).hexdigest() for p in paths]
    out = tmp_path / "all.pdf"
    result = wm.build_pdf(paths, str(out), [])
    assert result.ok and len(pypdf.PdfReader(str(out)).pages) == 5
    assert [hashlib.sha256(open(p, "rb").read()).hexdigest() for p in paths] == digests


def test_plain_pngs_and_jpegs_are_embedded_without_re_encoding(tmp_path):
    paths = make(tmp_path)
    assert wm._plain_input(paths[0]) == paths[0]  # JPEG
    assert wm._plain_input(paths[1]) == paths[1]  # opaque PNG
    assert isinstance(wm._plain_input(paths[2]), bytes)  # transparency is flattened
    assert isinstance(wm._plain_input(paths[3]), bytes)  # WebP converted in memory
    assert isinstance(wm._plain_input(paths[4]), bytes)  # GIF converted in memory


def test_transparent_png_is_flattened_onto_white(tmp_path):
    path = tmp_path / "t.png"
    Image.new("RGBA", (10, 10), (0, 0, 0, 0)).save(path)
    data = wm._plain_input(str(path))
    import io

    assert Image.open(io.BytesIO(data)).convert("RGB").getpixel((5, 5)) == (255, 255, 255)


def test_watermarks_apply_to_user_images_too(tmp_path):
    paths = make(tmp_path)
    first = wm.WatermarkStyle(text="DRAFT", color="#000000", opacity=100)
    last = wm.WatermarkStyle(text="END", color="#ff0000")
    rules = [wm.WatermarkRule("first", 1, first), wm.WatermarkRule("last", 1, last)]
    result = wm.build_pdf(paths, str(tmp_path / "w.pdf"), rules)
    assert result.ok and result.applied_pages == [1, 5]
    assert len(pypdf.PdfReader(str(tmp_path / "w.pdf")).pages) == 5


def test_an_unreadable_image_does_not_crash_the_check(tmp_path):
    bad = tmp_path / "bad.png"
    bad.write_bytes(b"not an image")
    assert wm._plain_input(str(bad)) == str(bad)
