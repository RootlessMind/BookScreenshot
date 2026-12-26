"""The OCR worker: runs in its own process, started by `runner.py`.

    BookScreenshot.exe --ocr-worker [options] SOURCE OUT        (packaged program)
    python -m bookscreenshot.ocr.worker [options] SOURCE OUT    (from source)

It reports progress as one JSON object per line in the file given by --progress. Nothing is
printed, because the packaged program has no console.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
import traceback
from pathlib import Path


class Reporter:
    def __init__(self, path: str | None):
        self.path = path

    def send(self, **event: object) -> None:
        if not self.path:
            return
        with open(self.path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(event, ensure_ascii=False) + "\n")


def prepare_environment(site: str) -> None:
    """Let the downloaded packages be imported and find their DLLs (Windows)."""
    if site and site not in sys.path:
        sys.path.insert(0, site)
    if sys.platform != "win32" or not site:
        return
    from ..downloads import candidate_python_dirs, find_python3_dll, python_dll_names

    folder = Path(site)
    bundle = getattr(sys, "_MEIPASS", None)
    directories = [folder, *folder.glob("*.libs"), *folder.glob("*/.libs")]
    if bundle:
        directories.append(Path(bundle))
    # downloaded extensions link against python3.dll, which a packaged program does not ship
    stable = python_dll_names()[0]
    if not (folder / stable).is_file():
        found = find_python3_dll(candidate_python_dirs())
        if found:
            try:
                (folder / stable).write_bytes(found.read_bytes())
            except OSError:
                pass
    for directory in directories:
        if directory.is_dir():
            try:
                os.add_dll_directory(str(directory))
            except (OSError, AttributeError):
                pass
            os.environ["PATH"] = str(directory) + os.pathsep + os.environ.get("PATH", "")


def selftest() -> int:
    import cv2
    import fontTools
    import numpy
    import onnxruntime
    import pikepdf
    import pyclipper  # noqa: F401
    import pypdfium2
    from ketab_ocr.book import convert  # noqa: F401

    print(
        json.dumps(
            {
                "numpy": numpy.__version__, "onnxruntime": onnxruntime.__version__,
                "opencv": cv2.__version__, "pikepdf": pikepdf.__version__,
                "pypdfium2": pypdfium2.version.PYPDFIUM_INFO.version if hasattr(
                    pypdfium2, "version") else "?", "fonttools": fontTools.version,
            }
        )
    )  # fmt: skip
    return 0


def thumbnails(source: Path, out: Path, first: int, count: int) -> None:
    """Small pictures of some PDF pages, for choosing picture pages: `<number>.png` in `out`."""
    import pypdfium2

    out.mkdir(parents=True, exist_ok=True)
    document = pypdfium2.PdfDocument(str(source))
    try:
        for index in range(first, min(first + count, len(document))):
            page = document[index]
            scale = 300 / max(1.0, *page.get_size())
            page.render(scale=scale).to_pil().convert("RGB").save(out / f"{index + 1}.png")
    finally:
        document.close()


def keep_as_picture(page, number: int, source: Path, out: Path) -> str:
    """Replace what was read on a page by the page itself, as a picture."""
    from ketab_ocr.book.page import Asset

    from ..imagepdf import list_images

    if source.is_dir():
        from PIL import Image

        with Image.open(list_images(source)[number - 1]) as original:
            image = original.convert("RGB")
    else:
        import pypdfium2

        document = pypdfium2.PdfDocument(str(source))
        image = document[number - 1].render(scale=2).to_pil().convert("RGB")
        document.close()
    name = f"{page.name}_00_picture.png"
    image.save(out / "assets" / name)
    page.assets = [Asset(label="picture", box=(0, 0, page.width, page.height), file=name,
                         score=1.0, text=False)]  # fmt: skip
    return name


def tidy(out: Path, formats: set[str], keep: bool) -> list[str]:
    """Delete what was not asked for; returns the files that remain."""
    from .outputs import embed_assets

    names = {"epub": "book.epub", "pdf": "searchable.pdf", "docx": "book.docx",
             "md": "book.md", "html": "book.html"}  # fmt: skip
    if not keep:
        for key, name in names.items():
            if key not in formats:
                (out / name).unlink(missing_ok=True)
        (out / "pages-input.pdf").unlink(missing_ok=True)
        shutil.rmtree(out / "pages", ignore_errors=True)
        shutil.rmtree(out / "book-pages", ignore_errors=True)
        embed_assets(out)  # book.md and book.html carry their own pictures
        shutil.rmtree(out / "assets", ignore_errors=True)
    return [str(out / n) for k, n in names.items() if k in formats and (out / n).is_file()]


def run(args: argparse.Namespace, report: Reporter) -> None:
    from ketab_ocr.book import convert, load_models
    from ketab_ocr.book.source import parse_page_range

    from .containers import SUFFIXES, extract_pages
    from .outputs import (
        fix_epub,
        images_to_pdf,
        replace_text_pages,
        write_logical_pdf,
    )

    source, out = Path(args.source), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    report.send(event="stage", message="Preparing the pages", fraction=0.0)
    if source.suffix.lower() in SUFFIXES:
        extract_pages(source, out / "book-pages")
        source = out / "book-pages"
    if source.is_dir():
        pdf = out / "pages-input.pdf"
        images_to_pdf(source, pdf)
    else:
        pdf = source
    pages = parse_page_range(args.pages) if args.pages else None
    formats = set(args.formats.split(","))
    pictures = set(parse_page_range(args.picture_pages)) if args.picture_pages else set()

    import pypdfium2

    document = pypdfium2.PdfDocument(str(pdf))
    total = len(document)
    document.close()
    numbers = sorted({p for p in pages if 1 <= p <= total}) if pages else range(1, total + 1)
    cover: list[str] = []
    if "pdf" in formats and not source.is_dir():
        prepared = out / "pages-input.pdf"
        if replace_text_pages(pdf, prepared, set(numbers)):
            pdf = prepared
    if pages is not None:
        total = len({p for p in pages if 1 <= p <= total})
    report.send(event="stage", message="Loading the reading models", fraction=0.04)
    models = load_models(model_dir=args.models)
    started = time.monotonic()

    def page_done(index: int, page: object) -> None:
        number = numbers[index]
        if number in pictures:
            name = keep_as_picture(page, number, source, out)
            if number == 1:
                cover.append(name)
        done = index + 1
        fraction = 0.08 + 0.82 * done / max(1, total)
        report.send(event="page", done=done, total=total, fraction=fraction,
                    seconds=time.monotonic() - started)  # fmt: skip

    result = convert(pdf, out, pages=pages, title=args.title, models=models, progress=page_done)
    report.send(event="stage", message="Writing the files", fraction=0.92)
    if "pdf" in formats and not args.visual_order:
        logical = write_logical_pdf(out)
        if logical:
            logical.replace(out / "searchable.pdf")
    font = Path(args.font) if args.font else None
    fix_epub(result.epub, font if font and font.is_file() else None, cover[0] if cover else None)
    files = tidy(out, formats, args.keep)
    report.send(event="done", files=files,
                pages=total, fraction=1.0)  # fmt: skip


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ocr-worker")
    parser.add_argument("source", nargs="?")
    parser.add_argument("out", nargs="?")
    parser.add_argument("--site", default="")
    parser.add_argument("--models", default="")
    parser.add_argument("--font", default="")
    parser.add_argument("--title", default="Book")
    parser.add_argument("--pages", default="")
    parser.add_argument("--progress", default="")
    parser.add_argument("--formats", default="epub")
    parser.add_argument("--picture-pages", default="1")
    parser.add_argument("--visual-order", action="store_true")
    parser.add_argument("--keep", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--thumbnails", default="", help="FIRST:COUNT, pages counted from 0")
    args = parser.parse_args(argv)
    prepare_environment(args.site)
    if args.selftest:
        return selftest()
    if args.thumbnails:
        first, count = map(int, args.thumbnails.split(":"))
        thumbnails(Path(args.source), Path(args.out), first, count)
        return 0
    report = Reporter(args.progress)
    try:
        if not args.source or not args.out:
            raise ValueError("A source and an output folder are needed.")
        run(args, report)
        return 0
    except Exception as exc:
        report.send(event="error", message=f"{type(exc).__name__}: {exc}",
                    detail=traceback.format_exc())  # fmt: skip
        return 1


if __name__ == "__main__":
    sys.exit(main())
