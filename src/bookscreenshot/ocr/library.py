"""Finds the books in what the person picked: image folders, PDFs, book files, or a folder."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from ..imagepdf import list_images
from .containers import SUFFIXES, inspect

_OUTPUT = re.compile(r" - OCR( \d+)?$")  # our own results are not books


@dataclass
class Source:
    path: Path
    is_pdf: bool
    pages: int  # 0 if the file could not be opened
    selected: bool = True
    is_container: bool = False  # EPUB, CBZ, DjVu and so on
    problem: str = ""  # why a book file has no pages

    @property
    def is_file(self) -> bool:
        return self.is_pdf or self.is_container


@dataclass
class Book:
    name: str
    sources: list[Source] = field(default_factory=list)
    picture_pages: str = "1"


def _pdf_pages(path: Path) -> int:
    try:
        import pikepdf

        with pikepdf.open(path) as pdf:
            return len(pdf.pages)
    except Exception:  # damaged or locked: the worker reports why
        return 0


def _key(name: str) -> str:
    return re.sub(r"[\W_]+", "", name).casefold()


def pdf_book(path: Path) -> Book:
    return Book(path.stem, [Source(path, True, _pdf_pages(path))])


def container_book(path: Path) -> Book:
    pages, problem = inspect(path)
    return Book(path.stem, [Source(path, False, pages, is_container=True, problem=problem)])


def file_book(path: Path) -> Book:
    return container_book(path) if path.suffix.lower() in SUFFIXES else pdf_book(path)


def find_books(folder: str | Path) -> list[Book]:
    """Books in `folder` and in the folders directly inside it.

    A PDF and an image folder are taken to be one book when they have the same name, or when
    the PDF lies in or beside the only image folder with as many pages. Then the pictures are
    ticked and the PDF is not.
    """
    folder = Path(folder)
    try:
        inside = sorted(p for p in folder.iterdir() if p.is_dir() and not _OUTPUT.search(p.name))
    except OSError:
        return []
    folders, pdfs = [], []
    for directory in [folder, *inside]:
        images = list_images(directory)
        if images:
            folders.append((directory, len(images)))
        try:
            kinds = (".pdf",) if _OUTPUT.search(directory.name) else (".pdf", *SUFFIXES)
            pdfs += sorted(
                p for p in directory.iterdir() if p.is_file() and p.suffix.lower() in kinds
            )
        except OSError:
            continue
    books = [Book(d.name, [Source(d, False, count)]) for d, count in folders]
    alone = []
    for path in pdfs:
        source = file_book(path).sources[0]
        pages = source.pages
        match = next((b for b in books if _key(b.name) == _key(path.stem)), None)
        if match is None:
            near = [
                b for b in books
                if b.sources[0].pages == pages
                and path.parent in (b.sources[0].path, b.sources[0].path.parent)
            ]  # fmt: skip
            match = near[0] if len(near) == 1 else None
        if match:
            source.selected = False
            match.sources.append(source)
        else:
            alone.append(Book(path.stem, [source]))
    return books + alone
