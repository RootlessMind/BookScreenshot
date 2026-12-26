"""Page pictures out of an EPUB, for books that are scans packed as EPUB."""

from __future__ import annotations

import io
import posixpath
import re
import zipfile
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree

from PIL import Image

_IMAGE = re.compile(r"""<(?:img|image)\b[^>]*?\s(?:src|(?:xlink:)?href)\s*=\s*["']([^"']+)["']""")
_MIN_SIDE = 300  # anything smaller is an ornament or an icon, not a page
_TEXT_PER_PAGE = 200  # more letters than this per picture: the person is warned


def _spine(book: zipfile.ZipFile) -> list[str]:
    """The names of the chapter files, in reading order."""
    container = ElementTree.fromstring(book.read("META-INF/container.xml"))
    opf = next(e.get("full-path") for e in container.iter() if e.tag.endswith("rootfile"))
    root = ElementTree.fromstring(book.read(opf))
    items = {e.get("id"): e.get("href") for e in root.iter() if e.tag.endswith("}item")}
    base = posixpath.dirname(opf)
    return [
        posixpath.normpath(posixpath.join(base, unquote(items[e.get("idref")])))
        for e in root.iter()
        if e.tag.endswith("}itemref") and e.get("idref") in items
    ]


def _pages(book: zipfile.ZipFile) -> tuple[list[str], int]:
    """The page pictures in reading order, and how many letters of real text there are."""
    names, known, letters = [], set(book.namelist()), 0
    for chapter in _spine(book):
        if chapter not in known:
            continue
        text = book.read(chapter).decode("utf-8", "replace")
        body = re.sub(r"(?s)<(head|style|script)\b.*?</\1>|<[^>]*>|&\w+;|\s+", "", text)
        letters += len(body)
        for link in _IMAGE.findall(text):
            name = posixpath.normpath(posixpath.join(posixpath.dirname(chapter), unquote(link)))
            if name not in known or name in names:
                continue
            try:
                with Image.open(io.BytesIO(book.read(name))) as image:
                    if max(image.size) >= _MIN_SIDE:
                        names.append(name)
            except OSError:  # SVG and other things Pillow does not read
                continue
    return names, letters


def has_text(path: Path) -> bool:
    """Whether the EPUB carries typed text of its own, and is not only page scans."""
    try:
        with zipfile.ZipFile(path) as book:
            names, letters = _pages(book)
    except Exception:  # damaged or locked: the worker reports why
        return False
    return letters > _TEXT_PER_PAGE * max(1, len(names))
