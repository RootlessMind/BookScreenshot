"""Finishing touches on the files the OCR writes (used by the worker)."""

from __future__ import annotations

import base64
import copy
import io
import re
import zipfile
from pathlib import Path

from ..imagepdf import list_images


def images_to_pdf(folder: Path, target: Path) -> int:
    """One PDF page per picture; returns how many. (A searchable PDF needs a PDF as input.)"""
    import img2pdf

    images = list_images(folder)
    if not images:
        raise ValueError("There are no pictures in that folder.")
    target.write_bytes(img2pdf.convert(images))
    return len(images)


_PICTURE_DPI = 300
_PICTURE_MAX_SIDE = 3500  # pixels


def replace_text_pages(source: Path, target: Path, pages: set[int] | None = None) -> bool:
    """A copy of `source` in which pages with their own text are pictures of themselves.

    ketab-ocr gives such pages no new text layer, although theirs may be poor or backwards,
    and removing their text objects would erase the visible words. Scanned pages are left as
    they are: ketab-ocr replaces their old text itself. False (nothing written) when no page
    among `pages` (all when None) needs it.
    """
    import pikepdf
    import pypdfium2
    from ketab_ocr.book.source import _is_scan, colour_or_gray

    document = pypdfium2.PdfDocument(str(source))
    try:
        document.init_forms()  # so that filled-in form fields are in the picture
        typed = []
        for index in range(len(document)):
            if pages is not None and index + 1 not in pages:
                continue
            page = document[index]
            width, height = page.get_size()
            if not _is_scan(page, width * height) and page.get_textpage().count_chars() > 0:
                typed.append(index)
        if not typed:
            return False
        with pikepdf.open(source) as pdf:
            for index in typed:
                page = document[index]
                scale = min(_PICTURE_DPI / 72, _PICTURE_MAX_SIDE / max(page.get_size()))
                image = colour_or_gray(page.render(scale=scale, may_draw_forms=True).to_pil())
                buffer = io.BytesIO()
                image.save(buffer, "PDF", resolution=72 * scale, quality=90)
                with pikepdf.open(buffer) as picture:
                    del pdf.pages[index]
                    pdf.pages.insert(index, picture.pages[0])
            pdf.save(target)
    finally:
        document.close()
    return True


def write_logical_pdf(out: Path) -> Path | None:
    """A second searchable PDF with each line stored in reading order.

    The OCR stores a line in the order it looks on the page, which most readers copy correctly.
    Some readers paste that backwards; this copy is for them.
    """
    from ketab_ocr.book.convert import load_pages
    from ketab_ocr.book.output.searchable_pdf import write_searchable_pdf

    pages = copy.deepcopy(load_pages(out))
    for page in pages:
        for line in page.lines:
            line.visual = line.text
    target = out / "searchable-logical.pdf"
    return target if write_searchable_pdf(pages, out / "pages", target) else None


def embed_assets(out: Path) -> None:
    """Put the pictures inside book.md and book.html, so they need no "assets" folder."""

    def data(match: re.Match) -> str:
        picture = out / "assets" / match.group(2)
        if not picture.is_file():
            return match.group(0)
        encoded = base64.b64encode(picture.read_bytes()).decode("ascii")
        return f"{match.group(1)}data:image/png;base64,{encoded}{match.group(3)}"

    for name, pattern in (("book.html", r'(src=")assets/([^"]+)(")'),
                          ("book.md", r"(\]\()assets/([^)]+)(\))")):
        path = out / name
        if path.is_file():
            path.write_text(re.sub(pattern, data, path.read_text("utf-8")), "utf-8")


_BLOCKS = "p,h1,h2,h3,h4,h5,h6,li,td,aside,blockquote"
_RTL_CSS = (
    "\n/* rtl-fix */\nbody,"
    + _BLOCKS
    + "{direction:rtl !important}\n"
    + _BLOCKS.replace("p,", "p:not(.orn),", 1)
    + "{text-align:right !important}\n"
)
_FONT_CSS = (
    '\n@font-face{font-family:"BookPersian";src:url(fonts/persian.ttf)}'
    '\nbody,h1,h2,h3,h4,p,td,li,span,aside{font-family:"BookPersian",serif}\n'
)
_ITEM = b'<item id="persian-font" href="fonts/persian.ttf" media-type="font/ttf"/>'
_TAG = re.compile(
    rb"<(body|p|h[1-6]|div|ol|ul|li|table|td|aside|blockquote)(?![^>]*\sdir=)(?=[\s>/])"
)


def fix_epub(epub: Path, font: Path | None, cover: str | None = None) -> None:
    """Mark every block right-to-left and put a Persian font inside the EPUB.

    Some readers ignore the direction set for the whole page, and their own fonts may not
    suit Persian. Safe to run again on a fixed file.
    """
    with zipfile.ZipFile(epub) as old:
        files = [(info, old.read(info)) for info in old.infolist()]
    add_font = font is not None and all(i.filename != "OEBPS/fonts/persian.ttf" for i, _ in files)
    temp = epub.with_suffix(".tmp")
    with zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED) as new:
        for info, data in files:  # same order, so "mimetype" stays first and uncompressed
            if info.filename.endswith(".xhtml"):
                data = _TAG.sub(rb'<\1 dir="rtl"', data)
            elif info.filename == "OEBPS/style.css":
                if b"/* rtl-fix */" not in data:
                    data += _RTL_CSS.encode()
                if add_font:
                    data += _FONT_CSS.encode()
            elif info.filename == "OEBPS/content.opf" and add_font:
                data = data.replace(b"</manifest>", _ITEM + b"</manifest>")
            if info.filename == "OEBPS/content.opf" and cover and b"cover-image" not in data:
                # tells the reader which picture to show in its library
                href = f'href="assets/{cover}"'.encode()
                data = data.replace(href, href + b' properties="cover-image"')
            new.writestr(info, data)
        if add_font:
            new.write(font, "OEBPS/fonts/persian.ttf")
    temp.replace(epub)
