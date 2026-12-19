"""Add watermarks to an existing PDF (the original file is never changed).

The watermarks are laid over the selected pages as transparent pictures. Every other page,
and everything underneath the watermark (text, fonts, links, bookmarks), stays exactly as
it was, so the file does not grow much and the text stays selectable.

Uses the optional `pypdf` package (see `pdfsupport`). The rules, styles and rendering are the
same ones used when a PDF is made from screenshots (`watermark`).
"""

from __future__ import annotations

import logging
import os
import tempfile
import zlib
from collections.abc import Callable
from pathlib import Path

from PIL import Image

from . import watermark as wm
from .i18n import tr

LOGGER = logging.getLogger("bookscreenshot.watermark")

PIXELS_PER_POINT = 300 / 72  # watermarks are rendered at about 300 dpi
MAX_RENDER_WIDTH = 4000  # pixels; keeps very large pages from using too much memory

Progress = Callable[[str, float | None], None]


class PdfWatermarkError(Exception):
    """A problem the person can understand (shown as it is)."""


def import_pypdf():
    try:
        import pypdf
    except ImportError as exc:
        raise PdfWatermarkError(tr("The PDF component (pypdf) is not installed.")) from exc
    return pypdf


def to_user_space(rotation: int, width: float, height: float):
    """Map a point of the page as shown (origin bottom-left, size width x height) to the page's
    own coordinates, for a page displayed rotated by `rotation` degrees clockwise."""
    rotation %= 360
    unrotated_width = width if rotation in (0, 180) else height
    unrotated_height = height if rotation in (0, 180) else width

    def convert(u: float, v: float) -> tuple[float, float]:
        if rotation == 90:
            return unrotated_width - v, u
        if rotation == 180:
            return unrotated_width - u, unrotated_height - v
        if rotation == 270:
            return v, unrotated_height - u
        return u, v

    return convert


def layer_matrix(
    rotation: int, page_size: tuple[float, float], left: float, bottom: float, w: float, h: float
) -> tuple[float, float, float, float, float, float]:
    """PDF `cm` matrix that puts a w x h picture at (left, bottom) of the page as it is shown."""
    convert = to_user_space(rotation, *page_size)
    ox, oy = convert(left, bottom)
    ax, ay = convert(left + w, bottom)
    bx, by = convert(left, bottom + h)
    return (ax - ox, ay - oy, bx - ox, by - oy, ox, oy)


def _page_geometry(page) -> tuple[float, float, float, float, int]:
    """(origin x, origin y, shown width, shown height, rotation) of the visible page area."""
    box = page.cropbox
    x0, y0 = float(box.left), float(box.bottom)
    width, height = float(box.width), float(box.height)
    rotation = int(page.get("/Rotate", 0) or 0) % 360
    if rotation % 90:
        rotation = 0
    if rotation in (90, 270):
        width, height = height, width
    return x0, y0, width, height, rotation


def _image_objects(writer, layer: Image.Image):
    """The picture and its transparency as two PDF image objects."""
    from pypdf.generic import DecodedStreamObject, NameObject, NumberObject

    layer = layer.convert("RGBA")
    width, height = layer.size

    def stream(data: bytes, color_space: str) -> DecodedStreamObject:
        obj = DecodedStreamObject()
        obj.set_data(zlib.compress(data, 6))
        obj[NameObject("/Type")] = NameObject("/XObject")
        obj[NameObject("/Subtype")] = NameObject("/Image")
        obj[NameObject("/Width")] = NumberObject(width)
        obj[NameObject("/Height")] = NumberObject(height)
        obj[NameObject("/ColorSpace")] = NameObject(color_space)
        obj[NameObject("/BitsPerComponent")] = NumberObject(8)
        obj[NameObject("/Filter")] = NameObject("/FlateDecode")
        return obj

    mask = stream(layer.getchannel("A").tobytes(), "/DeviceGray")
    picture = stream(layer.convert("RGB").tobytes(), "/DeviceRGB")
    from pypdf.generic import NameObject as Name

    picture[Name("/SMask")] = writer._add_object(mask)
    return writer._add_object(picture)


def _overlay_page(writer, page, layers: list[tuple[Image.Image, tuple[float, ...]]]):
    """A blank page whose content draws every (layer, matrix) on top of `page`."""
    from pypdf import PageObject
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    box = page.cropbox
    overlay = PageObject.create_blank_page(None, float(box.right), float(box.top))
    xobjects = DictionaryObject()
    commands = []
    for index, (layer, matrix) in enumerate(layers):
        name = f"/BSWm{index}"
        xobjects[NameObject(name)] = _image_objects(writer, layer)
        numbers = " ".join(f"{value:.4f}" for value in matrix)
        commands.append(f"q {numbers} cm {name} Do Q")
    overlay[NameObject("/Resources")] = DictionaryObject({NameObject("/XObject"): xobjects})
    content = DecodedStreamObject()
    content.set_data("\n".join(commands).encode("ascii"))
    overlay[NameObject("/Contents")] = writer._add_object(content)
    return overlay


def _render_for_page(
    rules: list[wm.WatermarkRule], page_size: tuple[float, float]
) -> list[tuple[Image.Image, tuple[float, float, float, float]]]:
    """[(picture, (left, bottom, width, height) in points on the page as shown)] for each rule."""
    width_pt, height_pt = page_size
    scale = min(PIXELS_PER_POINT, MAX_RENDER_WIDTH / max(width_pt, 1.0))
    width_px, height_px = max(1, round(width_pt * scale)), max(1, round(height_pt * scale))
    placed = []
    for rule in rules:
        layer = wm.render_layer(rule.style, width_px)
        if layer is None:
            continue
        margin = width_px * rule.style.margin_percent / 100.0
        x, y = wm.placement(rule.style.position, layer.size, (width_px, height_px), margin)
        w_pt, h_pt = layer.width / scale, layer.height / scale
        left = x / scale
        bottom = height_pt - (y + layer.height) / scale
        placed.append((layer, (left, bottom, w_pt, h_pt)))
    return placed


def watermark_existing_pdf(
    source: str | os.PathLike,
    destination: str | os.PathLike,
    rules: list[wm.WatermarkRule],
    progress: Progress = lambda _message, _fraction: None,
) -> wm.WatermarkResult:
    """Write a copy of `source` with the (enabled) `rules` applied; `source` is only read."""
    pypdf = import_pypdf()
    source, destination = Path(source), Path(destination)
    if not source.is_file():
        raise PdfWatermarkError(tr("The PDF could not be found."))
    try:
        same = destination.exists() and os.path.samefile(source, destination)
    except OSError:
        same = False
    if same or source.resolve() == destination.resolve():
        raise PdfWatermarkError(
            tr("The new file must have a different name or folder: the original is never replaced.")
        )

    progress(tr("Opening the PDF…"), 0.05)
    try:
        reader = pypdf.PdfReader(str(source))
        if reader.is_encrypted:
            try:
                opened = reader.decrypt("")
            except Exception as exc:  # missing crypto package, unsupported scheme...
                raise PdfWatermarkError(
                    tr("This PDF is password-protected and cannot be opened here.")
                ) from exc
            if not opened:
                raise PdfWatermarkError(tr(
                    'This PDF is password-protected and cannot be opened here.'
                ))
        total = len(reader.pages)
    except PdfWatermarkError:
        raise
    except Exception as exc:
        raise PdfWatermarkError(tr(
            'This file could not be read as a PDF ({exc}).'
        , exc=exc)) from exc
    if total < 1:
        raise PdfWatermarkError(tr("This PDF has no pages."))

    selected = wm.rules_by_page(rules, total)
    result = wm.WatermarkResult(ok=False)
    if not selected:
        raise PdfWatermarkError(
            tr("None of the ticked watermarks applies to this PDF (pages: {total}).", total=total)
        )

    try:
        writer = pypdf.PdfWriter(clone_from=reader)
    except Exception as exc:
        raise PdfWatermarkError(tr('The PDF could not be prepared ({exc}).', exc=exc)) from exc

    count = len(selected)
    for done, (number, page_rules) in enumerate(sorted(selected.items())):
        progress(tr('Watermarking page {number}…', number=number), 0.15 + 0.7 * done / count)
        try:
            page = writer.pages[number - 1]
            x0, y0, width, height, rotation = _page_geometry(page)
            layers = []
            for layer, (left, bottom, w, h) in _render_for_page(page_rules, (width, height)):
                matrix = layer_matrix(rotation, (width, height), left, bottom, w, h)
                matrix = (*matrix[:4], matrix[4] + x0, matrix[5] + y0)
                layers.append((layer, matrix))
            if not layers:
                result.warnings.append(tr('Page {number}: nothing to draw.', number=number))
                continue
            page.merge_page(_overlay_page(writer, page, layers))
            result.applied_pages.append(number)
        except Exception as exc:
            LOGGER.exception("Watermark failed on PDF page %d", number)
            result.warnings.append(tr(
                'Page {number}: watermark skipped ({exc})'
            , number=number, exc=exc))

    if not result.applied_pages:
        raise PdfWatermarkError(tr("No watermark could be added. ") + " ".join(result.warnings))

    progress(tr("Saving the new PDF…"), 0.9)
    destination.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(suffix=".pdf", dir=str(destination.parent))
    try:
        with os.fdopen(handle, "wb") as output:
            writer.write(output)
        os.replace(temporary, destination)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    progress("Done", 1.0)
    result.ok = True
    return result
