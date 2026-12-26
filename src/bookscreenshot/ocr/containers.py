"""Page pictures out of book files: EPUB, CBZ, CBR, MOBI/AZW3, XPS, CHM and DjVu.

The reading works on pictures, so only those are taken; typed text in a file is not rendered.
Nothing here is third-party code. CBR and CHM are unpacked by programs that are part of Windows
(`tar.exe`, `hh.exe`). DjVu needs DjVuLibre (GPL), which the person installs themselves.
"""

from __future__ import annotations

import io
import os
import posixpath
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree

from PIL import Image

from ..imagepdf import IMAGE_EXTENSIONS, natural_key
from . import epub

SUFFIXES = (".epub", ".cbz", ".cbr", ".mobi", ".azw3", ".azw", ".xps", ".oxps", ".chm",
            ".djvu", ".djv")  # fmt: skip
DJVULIBRE_PAGE = "https://djvu.sourceforge.net/"
DJVULIBRE_LICENSE = "https://www.gnu.org/licenses/old-licenses/gpl-2.0.html"

NO_PICTURES = "No page pictures were found in this file."
PROTECTED = "This book is protected (DRM) and cannot be read."
NEEDS_DJVU = "DjVu files need DjVuLibre, which is not installed."
DAMAGED = "This file could not be opened."

_MIN_SIDE = 300  # anything smaller is an ornament or a thumbnail, not a page
_MOBI_MARKUP_PER_PICTURE = 700  # more than this and the book has text of its own


class ContainerError(ValueError):
    """Why a file gives no pages; the message is one of the constants above."""


def _quiet() -> dict:
    return {"creationflags": 0x08000000} if sys.platform == "win32" else {}  # no console


def _run(command: list[str]) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(command, capture_output=True, timeout=1800, **_quiet())
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ContainerError(DAMAGED) from exc


def _natural_path(name: str) -> list:
    return [natural_key(part) for part in name.replace("\\", "/").split("/")]


def _is_page_name(name: str) -> bool:
    base = posixpath.basename(name)
    return base.lower().endswith(IMAGE_EXTENSIONS) and not base.startswith(".") and (
        "__MACOSX" not in name
    )


def _size(data: bytes) -> tuple[int, int]:
    try:
        with Image.open(io.BytesIO(data)) as image:
            return image.size
    except (OSError, Image.DecompressionBombError):
        return (0, 0)


# -- zip: CBZ (and CBR files that are really zips) -----------------------------------------


def _zip_names(book: zipfile.ZipFile) -> list[str]:
    return sorted((n for n in book.namelist() if _is_page_name(n)), key=_natural_path)


def _cbz(path: Path) -> Iterator[bytes]:
    with zipfile.ZipFile(path) as book:
        for name in _zip_names(book):
            yield book.read(name)


# -- CBR ----------------------------------------------------------------------------------


def tar_program() -> str | None:
    """Windows' own tar (it reads RAR); elsewhere bsdtar."""
    if sys.platform == "win32":
        system = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "tar.exe"
        return str(system) if system.is_file() else None
    return shutil.which("bsdtar")


def _files_under(folder: Path) -> list[Path]:
    found = [p for p in folder.rglob("*") if p.is_file() and not p.is_symlink()]
    return sorted(found, key=lambda p: _natural_path(p.relative_to(folder).as_posix()))


def _unpack(path: Path, command, work: Path) -> Path:
    """Copy `path` to a plain name (outside programs trip on some paths) and unpack it."""
    copy = work / ("book" + path.suffix.lower())
    shutil.copyfile(path, copy)
    target = work / "files"
    target.mkdir()
    _run(command(str(copy), str(target)))  # exit codes are unreliable: look at what came out
    if not _files_under(target):
        raise ContainerError(DAMAGED)
    return target


def _cbr(path: Path) -> Iterator[bytes]:
    if zipfile.is_zipfile(path):
        yield from _cbz(path)
        return
    tar = tar_program()
    if not tar:
        raise ContainerError(DAMAGED)
    with tempfile.TemporaryDirectory(prefix="bookscreenshot-cbr-") as temp:
        files = _unpack(path, lambda book, out: [tar, "-xf", book, "-C", out], Path(temp))
        for file in _files_under(files):
            if _is_page_name(file.name):
                yield file.read_bytes()


# -- MOBI and AZW3 ------------------------------------------------------------------------


def _records(data: bytes) -> list[bytes]:
    if data[60:68] not in (b"BOOKMOBI", b"TEXtREAd"):
        raise ContainerError(DAMAGED)
    count = struct.unpack_from(">H", data, 76)[0]
    starts = [struct.unpack_from(">L", data, 78 + 8 * i)[0] for i in range(count)]
    return [data[a:b] for a, b in zip(starts, [*starts[1:], len(data)], strict=True)]


def _mobi(path: Path) -> tuple[list[bytes], int]:
    """The pictures in record order, and the length of the book's text with its markup."""
    records = _records(path.read_bytes())
    header = records[0] if records else b""
    if len(header) < 16:
        raise ContainerError(DAMAGED)
    if struct.unpack_from(">H", header, 12)[0]:
        raise ContainerError(PROTECTED)
    seen, pictures = set(), []
    for record in records[1:]:
        if record.startswith((b"\xff\xd8\xff", b"\x89PNG", b"GIF8")) and record not in seen:
            seen.add(record)
            pictures.append(record)
    return pictures, struct.unpack_from(">L", header, 4)[0]


# -- XPS ----------------------------------------------------------------------------------


def _xml(book: zipfile.ZipFile, name: str) -> ElementTree.Element:
    return ElementTree.fromstring(book.read(name))


def _part(base: str, link: str) -> str:
    link = unquote(link)
    joined = link if link.startswith("/") else posixpath.join(posixpath.dirname(base), link)
    return posixpath.normpath(joined).lstrip("/")


def _xps(path: Path) -> Iterator[bytes]:
    """The largest picture of each page, in page order."""
    with zipfile.ZipFile(path) as book:
        names = set(book.namelist())
        sequence = next((n for n in names if n.lower().endswith(".fdseq")), None)
        if sequence is None:
            raise ContainerError(DAMAGED)
        documents = [
            _part(sequence, e.get("Source"))
            for e in _xml(book, sequence).iter()
            if e.tag.endswith("DocumentReference")
        ]
        for document in documents:
            for content in _xml(book, document).iter():
                if not content.tag.endswith("PageContent"):
                    continue
                page = _part(document, content.get("Source"))
                best, area = None, 0
                for element in _xml(book, page).iter():
                    link = element.get("ImageSource", "")
                    # "{ColorConvertedBitmap /image /profile}" names the picture first
                    link = link.split()[1] if link.startswith("{") else link
                    name = _part(page, link) if link else ""
                    if name in names:
                        data = book.read(name)
                        width, height = _size(data)
                        if width * height > area:
                            best, area = data, width * height
                if best:
                    yield best


# -- CHM ----------------------------------------------------------------------------------


def hh_program() -> str | None:
    if sys.platform != "win32":
        return None
    hh = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "hh.exe"
    return str(hh) if hh.is_file() else None


def decompile_chm(path: Path, work: Path) -> Path:
    hh = hh_program()
    if not hh:
        raise ContainerError(DAMAGED)
    return _unpack(path, lambda book, out: [hh, "-decompile", out, book], work)


_CHM_TOPIC = re.compile(r"""name\s*=\s*["']?Local["']?\s+value\s*=\s*["']([^"'#]+)""", re.I)
_CHM_IMAGE = re.compile(r"""<img\b[^>]*?\ssrc\s*=\s*["']?([^"'\s>]+)""", re.I)


def _chm_pages(folder: Path) -> tuple[list[Path], int]:
    """The pictures in the order of the table of contents, and the letters of typed text."""
    files = _files_under(folder)
    by_name = {p.relative_to(folder).as_posix().casefold(): p for p in files}

    def find(base: str, link: str) -> Path | None:
        name = posixpath.join(posixpath.dirname(base), unquote(link).replace("\\", "/"))
        return by_name.get(posixpath.normpath(name).lstrip("/").casefold())

    order: list[Path] = []
    for contents in (p for p in files if p.suffix.lower() == ".hhc"):
        text = contents.read_bytes().decode("latin-1")
        order += [p for link in _CHM_TOPIC.findall(text) if (p := find("", link))]
    order += [p for p in files if p.suffix.lower() in (".htm", ".html")]
    pictures, letters = [], 0
    for chapter in dict.fromkeys(order):
        text = chapter.read_bytes().decode("latin-1")
        letters += len(re.sub(r"(?s)<(head|style|script)\b.*?</\1>|<[^>]*>|&\w+;|\s+", "", text))
        relative = chapter.relative_to(folder).as_posix()
        pictures += [p for link in _CHM_IMAGE.findall(text) if (p := find(relative, link))]
    if not pictures:
        pictures = [p for p in files if _is_page_name(p.name)]
    return list(dict.fromkeys(pictures)), letters


def _chm(path: Path) -> Iterator[bytes]:
    with tempfile.TemporaryDirectory(prefix="bookscreenshot-chm-") as temp:
        for picture in _chm_pages(decompile_chm(path, Path(temp)))[0]:
            yield picture.read_bytes()


# -- DjVu ---------------------------------------------------------------------------------


def djvu_program(name: str) -> str | None:
    """`ddjvu` or `djvused` of an installed DjVuLibre."""
    if sys.platform == "win32":
        for variable in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            base = os.environ.get(variable)
            for folder in ("DjVuLibre", r"Programs\DjVuLibre"):
                if base and (Path(base) / folder / f"{name}.exe").is_file():
                    return str(Path(base) / folder / f"{name}.exe")
    return shutil.which(name)


def _djvu_count(path: Path) -> int:
    program = djvu_program("djvused")
    if not program or not djvu_program("ddjvu"):
        raise ContainerError(NEEDS_DJVU)
    with tempfile.TemporaryDirectory(prefix="bookscreenshot-djvu-") as temp:
        copy = Path(temp) / "book.djvu"
        shutil.copyfile(path, copy)
        done = _run([program, "-e", "n", str(copy)])
    text = done.stdout.decode("ascii", "replace").strip()
    if done.returncode != 0 or not text.isdecimal():
        raise ContainerError(DAMAGED)
    return int(text)


def _djvu(path: Path) -> Iterator[bytes]:
    total = _djvu_count(path)
    render = djvu_program("ddjvu")
    with tempfile.TemporaryDirectory(prefix="bookscreenshot-djvu-") as temp:
        copy, page = Path(temp) / "book.djvu", Path(temp) / "page.ppm"
        shutil.copyfile(path, copy)
        for number in range(1, total + 1):
            done = _run([render, "-format=ppm", f"-page={number}", str(copy), str(page)])
            if done.returncode != 0 or not page.is_file():
                raise ContainerError(DAMAGED)
            buffer = io.BytesIO()
            with Image.open(page) as image:
                image.save(buffer, "JPEG", quality=92)
            page.unlink()
            yield buffer.getvalue()


# -- what the rest of the program calls ---------------------------------------------------


def _epub(path: Path) -> Iterator[bytes]:
    with zipfile.ZipFile(path) as book:
        for name in epub._pages(book)[0]:
            yield book.read(name)


def _pictures(path: Path) -> Iterator[bytes]:
    """The page pictures, in reading order."""
    suffix = path.suffix.lower()
    if suffix in (".mobi", ".azw3", ".azw"):
        found = iter(_mobi(path)[0])
    else:
        readers = {".epub": _epub, ".cbz": _cbz, ".cbr": _cbr, ".xps": _xps, ".oxps": _xps,
                   ".chm": _chm, ".djvu": _djvu, ".djv": _djvu}  # fmt: skip
        found = readers[suffix](path)
    keep_all = suffix in (".djvu", ".djv")
    for data in found:
        if keep_all or max(_size(data)) >= _MIN_SIDE:
            yield data


def inspect(path: Path) -> tuple[int, str]:
    """(number of page pictures, why there are none). Never raises."""
    suffix = path.suffix.lower()
    try:
        if suffix == ".cbz":
            with zipfile.ZipFile(path) as book:
                count = len(_zip_names(book))
        elif suffix in (".djvu", ".djv"):
            count = _djvu_count(path)
        else:
            count = sum(1 for _data in _pictures(path))
    except ContainerError as exc:
        return 0, str(exc)
    except Exception:  # damaged or locked
        return 0, DAMAGED
    return count, "" if count else NO_PICTURES


def has_text(path: Path) -> bool:
    """Whether the file carries typed text of its own, which is not read."""
    suffix = path.suffix.lower()
    try:
        if suffix == ".epub":
            return epub.has_text(path)
        if suffix in (".mobi", ".azw3", ".azw"):
            pictures, length = _mobi(path)
            return length > _MOBI_MARKUP_PER_PICTURE * max(1, len(pictures))
        if suffix == ".chm":
            with tempfile.TemporaryDirectory(prefix="bookscreenshot-chm-") as temp:
                pictures, letters = _chm_pages(decompile_chm(path, Path(temp)))
            return letters > 200 * max(1, len(pictures))
    except Exception:  # damaged or locked: the worker reports why
        return False
    return False


def extract_pages(path: Path, folder: Path) -> int:
    """Write the page pictures into `folder`, numbered in reading order."""
    folder.mkdir(parents=True, exist_ok=True)
    number = 0
    for data in _pictures(path):
        with Image.open(io.BytesIO(data)) as image:
            target = folder / f"page_{number + 1:05d}"
            if image.format == "JPEG" and image.mode in ("RGB", "L"):
                target.with_suffix(".jpg").write_bytes(data)
            else:  # transparency and rarer formats cannot go into a PDF as they are
                rgba = image.convert("RGBA")
                flat = Image.new("RGB", rgba.size, "white")
                flat.paste(rgba, mask=rgba)
                flat.save(target.with_suffix(".png"))
        number += 1
    if not number:
        raise ContainerError(NO_PICTURES)
    return number
