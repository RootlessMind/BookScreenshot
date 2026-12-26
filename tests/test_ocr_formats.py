"""Page pictures out of CBZ, CBR, MOBI, XPS, CHM and DjVu files; the license list."""

from __future__ import annotations

import io
import shutil
import struct
import subprocess
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from bookscreenshot.ocr import containers, installer, library


def picture(shade: int, fmt: str = "JPEG", size=(400, 600)) -> bytes:
    buffer = io.BytesIO()
    Image.new("L", size, shade).save(buffer, fmt)
    return buffer.getvalue()


def shades(folder: Path) -> list[int]:
    found = []
    for path in sorted(folder.iterdir()):
        with Image.open(path) as image:
            found.append(round(image.convert("L").getpixel((5, 5)) / 10) * 10)
    return found


def read(tmp_path: Path, path: Path) -> list[int]:
    out = tmp_path / "pages"
    shutil.rmtree(out, ignore_errors=True)
    containers.extract_pages(path, out)
    assert containers.inspect(path) == (len(list(out.iterdir())), "")
    return shades(out)


def test_cbz_and_a_zipped_cbr_are_read_in_natural_order(tmp_path):
    for name in ("a.cbz", "a.cbr"):
        with zipfile.ZipFile(tmp_path / name, "w") as z:
            z.writestr("p10.jpg", picture(200))
            z.writestr("p2.png", picture(100, "PNG"))
            z.writestr("__MACOSX/p1.jpg", picture(0))
            z.writestr("note.txt", "x")
        assert read(tmp_path, tmp_path / name) == [100, 200]


@pytest.mark.skipif(not shutil.which("bsdtar"), reason="needs bsdtar")
def test_a_cbr_that_is_not_a_zip_is_unpacked_by_tar(tmp_path):
    (tmp_path / "1.jpg").write_bytes(picture(50))
    path = tmp_path / "کتاب.cbr"
    subprocess.run(["bsdtar", "-cf", str(path), "-C", str(tmp_path), "1.jpg"], check=True)
    assert read(tmp_path, path) == [50]


def mobi(path: Path, encryption: int = 0) -> None:
    header = struct.pack(">HHLHHHH", 1, 0, 100, 1, 4096, encryption, 0) + bytes(100)
    records = [header, b"<html/>", picture(60), picture(160), picture(90, size=(50, 80))]
    head = bytes(60) + b"BOOKMOBI" + bytes(8) + struct.pack(">H", len(records))
    offset, table = len(head) + 8 * len(records), b""
    for record in records:
        table += struct.pack(">LL", offset, 0)
        offset += len(record)
    path.write_bytes(head + table + b"".join(records))


def test_mobi_pictures_are_read_and_drm_is_refused(tmp_path):
    mobi(tmp_path / "a.azw3")
    assert read(tmp_path, tmp_path / "a.azw3") == [60, 160]  # the thumbnail is left out
    assert not containers.has_text(tmp_path / "a.azw3")
    mobi(tmp_path / "locked.mobi", encryption=2)
    assert containers.inspect(tmp_path / "locked.mobi") == (0, containers.PROTECTED)


def test_xps_takes_the_largest_picture_of_each_page_in_page_order(tmp_path):
    ns = 'xmlns="http://schemas.microsoft.com/xps/2005/06"'
    with zipfile.ZipFile(tmp_path / "a.xps", "w") as z:
        z.writestr("FixedDocSeq.fdseq", f'<S {ns}><DocumentReference Source="/D/1.fdoc"/></S>')
        z.writestr(
            "D/1.fdoc",
            f'<D {ns}><PageContent Source="Pages/b.fpage"/>'
            '<PageContent Source="Pages/a.fpage"/></D>',
        )
        for name, shade in (("b", 30), ("a", 130)):
            z.writestr(
                f"D/Pages/{name}.fpage",
                f'<P {ns}><ImageBrush ImageSource="/R/logo.png"/>'
                f'<ImageBrush ImageSource="../../R/{name}.jpg"/></P>',
            )
            z.writestr(f"R/{name}.jpg", picture(shade))
        z.writestr("R/logo.png", picture(250, "PNG", (40, 40)))
    assert read(tmp_path, tmp_path / "a.xps") == [30, 130]


def test_chm_pictures_follow_the_table_of_contents(tmp_path, monkeypatch):
    def fake(path, work):  # hh.exe is only on Windows
        folder = work / "files"
        (folder / "img").mkdir(parents=True)
        (folder / "toc.hhc").write_text(
            '<param name="Local" value="two.htm"><param name="Local" value="one.htm">'
        )
        for name, shade in (("one", 40), ("two", 140)):
            (folder / f"{name}.htm").write_text(f'<body><img src="img/{name}.jpg"></body>')
            (folder / "img" / f"{name}.jpg").write_bytes(picture(shade))
        return folder

    monkeypatch.setattr(containers, "decompile_chm", fake)
    (tmp_path / "a.chm").write_bytes(b"ITSF")
    assert read(tmp_path, tmp_path / "a.chm") == [140, 40]
    assert not containers.has_text(tmp_path / "a.chm")


@pytest.mark.skipif(not shutil.which("c44"), reason="needs DjVuLibre")
def test_djvu_is_rendered_by_djvulibre(tmp_path):
    for number, shade in ((1, 70), (2, 170)):
        (tmp_path / f"{number}.jpg").write_bytes(picture(shade))
        subprocess.run(["c44", f"{number}.jpg", f"{number}.djvu"], cwd=tmp_path, check=True)
    subprocess.run(["djvm", "-c", "a.djvu", "1.djvu", "2.djvu"], cwd=tmp_path, check=True)
    assert read(tmp_path, tmp_path / "a.djvu") == [70, 170]


def test_djvu_without_djvulibre_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(containers, "djvu_program", lambda _name: None)
    (tmp_path / "a.djvu").write_bytes(b"x")
    book = library.file_book(tmp_path / "a.djvu")
    assert (book.sources[0].pages, book.sources[0].problem) == (0, containers.NEEDS_DJVU)


def test_every_downloaded_part_has_a_license_shown():
    entries = installer.license_entries()
    names = [name for name, _terms, _url in entries]
    for name, version, _module in installer.PACKAGES:
        assert f"{name} {version}" in names
    assert any("reading models" in name for name in names)
    assert any("Vazirmatn" in name for name in names)
    assert all(url.startswith("https://") for _name, _terms, url in entries)
