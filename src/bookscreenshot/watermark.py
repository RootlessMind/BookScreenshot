"""PDF watermarks.

Watermarks are drawn only into the generated PDF. Screenshot files are only ever read:
each selected page is composited in memory and handed to img2pdf, every other page is
embedded untouched. Positions, sizes and margins are percentages of the page, so a
watermark looks the same on pages of different size.
"""

from __future__ import annotations

import io
import logging
import math
import os
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from . import rtl, textdraw
from .i18n import tr

LOGGER = logging.getLogger("bookscreenshot.watermark")

POSITIONS = (
    "top_left", "top", "top_right",
    "left", "center", "right",
    "bottom_left", "bottom", "bottom_right",
)  # fmt: skip
PAGE_CHOICES = ("first", "middle", "last", "number")
SIZE_PRESETS = {"small": 12.0, "medium": 20.0, "large": 35.0}  # % of page width
SIZE_CHOICES = ("small", "medium", "large", "custom")
KINDS = ("text", "image")

DEFAULT_OPACITY = 35
MIN_OPACITY, MAX_OPACITY = 10, 100
MIN_SIZE_PERCENT, MAX_SIZE_PERCENT = 5.0, 100.0
MAX_MARGIN_PERCENT = 25.0
IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp")

FONT_CANDIDATES = (
    "segoeui.ttf", "tahoma.ttf", "arial.ttf",  # Windows (all cover Latin + Arabic script)
    "DejaVuSans.ttf", "LiberationSans-Regular.ttf", "NotoSans-Regular.ttf",  # Linux
    "Arial Unicode.ttf", "Helvetica.ttc",  # macOS
)  # fmt: skip
FONT_DIRECTORIES = (
    "C:/Windows/Fonts", "/usr/share/fonts/truetype/dejavu", "/usr/share/fonts/truetype/liberation",
    "/usr/share/fonts/truetype/noto", "/Library/Fonts", "/System/Library/Fonts",
)  # fmt: skip


@dataclass
class WatermarkStyle:
    kind: str = "text"  # "text" | "image"
    text: str = ""
    color: str = "#808080"
    image_path: str = ""
    font_path: str = ""  # empty = automatic (a font that suits the text)
    position: str = "bottom_right"
    opacity: int = DEFAULT_OPACITY  # percent
    size: str = "medium"
    size_percent: float = 20.0  # used when size == "custom"
    rotation: float = 0.0  # degrees, counter-clockwise
    margin_percent: float = 3.0


@dataclass
class WatermarkRule:
    """One watermark on one selected page. Several rules may target the same page."""

    page: str = "first"  # "first" | "middle" | "last" | "number"
    number: int = 1  # used when page == "number"
    style: WatermarkStyle = field(default_factory=WatermarkStyle)
    enabled: bool = True  # only enabled watermarks are applied when the PDF is made


@dataclass
class WatermarkResult:
    ok: bool
    applied_pages: list[int] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Settings <-> dict (forgiving: bad values fall back to defaults)
# ---------------------------------------------------------------------------


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _number(value: Any, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def normalize_color(value: Any, default: str = "#808080") -> str:
    text = str(value or "").strip()
    if len(text) == 7 and text.startswith("#"):
        try:
            int(text[1:], 16)
            return text.lower()
        except ValueError:
            pass
    return default


def style_from_dict(data: dict[str, Any] | None) -> WatermarkStyle:
    data = data or {}
    base = WatermarkStyle()
    kind = data.get("kind", base.kind)
    position = data.get("position", base.position)
    size = data.get("size", base.size)
    return WatermarkStyle(
        kind=kind if kind in KINDS else base.kind,
        text=str(data.get("text", ""))[:500],
        color=normalize_color(data.get("color"), base.color),
        image_path=str(data.get("image_path", "")),
        font_path=str(data.get("font_path", "")),
        position=position if position in POSITIONS else base.position,
        opacity=int(_clamp(_number(data.get("opacity"), base.opacity), MIN_OPACITY, MAX_OPACITY)),
        size=size if size in SIZE_CHOICES else base.size,
        size_percent=_clamp(
            _number(data.get("size_percent"), base.size_percent), MIN_SIZE_PERCENT, MAX_SIZE_PERCENT
        ),
        rotation=_clamp(_number(data.get("rotation"), 0.0), -180.0, 180.0),
        margin_percent=_clamp(
            _number(data.get("margin_percent"), base.margin_percent), 0.0, MAX_MARGIN_PERCENT
        ),
    )


def rule_from_dict(data: dict[str, Any]) -> WatermarkRule:
    page = data.get("page", "first")
    return WatermarkRule(
        page=page if page in PAGE_CHOICES else "first",
        number=max(1, int(_number(data.get("number"), 1))),
        enabled=bool(data.get("enabled", True)),
        style=style_from_dict(data.get("style")),
    )


def rule_to_dict(rule: WatermarkRule) -> dict[str, Any]:
    return asdict(rule)


def rules_from_list(items: Any) -> list[WatermarkRule]:
    if not isinstance(items, list):
        return []
    return [rule_from_dict(item) for item in items if isinstance(item, dict)]


def describe_rule(rule: WatermarkRule) -> str:
    page = {"first": "First page", "middle": "Middle page", "last": "Last page"}.get(
        rule.page, tr("Page {number}")
    )
    page = tr(page, number=rule.number)
    style = rule.style
    what = (
        style.text.strip().splitlines() or [tr("(empty text)")]
    )[0] if style.kind == "text" else (  # fmt: skip
        Path(style.image_path).name or tr("(no image)")
    )  # fmt: skip
    if len(what) > 24:
        what = what[:23] + "…"
    return f"{page} · {what}" if rule.enabled else f"{page} · {what} {tr('(off)')}"


# ---------------------------------------------------------------------------
# Which pages get a watermark
# ---------------------------------------------------------------------------


def resolve_page(rule: WatermarkRule, total: int) -> int | None:
    """1-based page number the rule applies to for a PDF of `total` pages, or None."""
    if total < 1:
        return None
    if rule.page == "first":
        return 1
    if rule.page == "middle":
        return (total + 1) // 2  # 200 pages -> 100, 201 -> 101
    if rule.page == "last":
        return total
    return rule.number if 1 <= rule.number <= total else None


def rules_by_page(rules: list[WatermarkRule], total: int) -> dict[int, list[WatermarkRule]]:
    pages: dict[int, list[WatermarkRule]] = {}
    for rule in rules:
        if not rule.enabled:
            continue
        page = resolve_page(rule, total)
        if page is not None:
            pages.setdefault(page, []).append(rule)
    return pages


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def has_rtl(text: str) -> bool:
    return rtl.has_rtl(text)


RTL_FONT_CANDIDATES = (
    "arial.ttf", "tahoma.ttf", "times.ttf", "segoeui.ttf",  # Windows (Arabic presentation forms)
    "DejaVuSans.ttf", "NotoSansArabic-Regular.ttf", "NotoNaskhArabic-Regular.ttf",
    "Arial Unicode.ttf",
)  # fmt: skip
FONT_EXTENSIONS = (".ttf", ".otf", ".ttc")
_font_list: list[tuple[str, str]] | None = None


def installed_fonts(refresh: bool = False) -> list[tuple[str, str]]:
    """[(display name, file path)] of fonts found on this computer, sorted by name."""
    global _font_list
    if _font_list is not None and not refresh:
        return _font_list
    directories = list(FONT_DIRECTORIES)
    local = os.environ.get("LOCALAPPDATA")
    if local:
        directories.append(os.path.join(local, "Microsoft", "Windows", "Fonts"))
    found: dict[str, str] = {}
    for directory in directories:
        try:
            entries = sorted(os.listdir(directory))
        except OSError:
            continue
        for name in entries:
            if not name.lower().endswith(FONT_EXTENSIONS):
                continue
            path = os.path.join(directory, name)
            try:
                family, style = ImageFont.truetype(path, 12).getname()
            except Exception:
                continue  # not a usable font
            label = family if style in ("Regular", "Book", "Roman") else f"{family} {style}"
            found.setdefault(label, path)
    _font_list = sorted(found.items(), key=lambda item: item[0].casefold())
    return _font_list


def find_font_file(candidates: tuple[str, ...] = FONT_CANDIDATES) -> str | None:
    for directory in FONT_DIRECTORIES:
        for name in candidates:
            path = os.path.join(directory, name)
            if os.path.isfile(path):
                return path
    return None


def _load_font(
    size: int, font_path: str = "", right_to_left: bool = False
) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    path = font_path if font_path and os.path.isfile(font_path) else None
    if path is None:
        path = find_font_file(RTL_FONT_CANDIDATES if right_to_left else FONT_CANDIDATES)
    try:
        if path:
            # BASIC layout: the shaping has already been done by rtl.to_visual
            engine = ImageFont.Layout.BASIC if right_to_left else ImageFont.Layout.BASIC
            return ImageFont.truetype(path, size, layout_engine=engine)
        return ImageFont.load_default(size)
    except Exception:
        return ImageFont.load_default()


load_font = _load_font  # for other modules (the text box draws with the same font)

DEFAULT_FONT_FILE = "arial.ttf"  # new watermarks use Arial: it has Persian letters on Windows
_BOX_CANDIDATES = ("\u25a1", "\u25af", "\u25ab", "#", "?")  # a hollow square, then stand-ins
_glyph_cache: dict[tuple[str, str], bool] = {}
_probe_cache: dict[str, bytes] = {}


def default_font_path() -> str:
    """The file of the font new watermarks start with ("" = automatic, where Arial is absent)."""
    return find_font_file((DEFAULT_FONT_FILE,)) or ""


def _glyph_picture(font: ImageFont.FreeTypeFont, char: str) -> bytes:
    picture = Image.new("L", (96, 96), 0)
    ImageDraw.Draw(picture).text((8, 8), char, font=font, fill=255)
    return picture.tobytes()


def missing_glyphs(font_path: str, text: str) -> set[str]:
    """The characters of `text` that the font has no letter for (it would draw a blank or a
    box for them). Spaces and line breaks are never counted."""
    font = _load_font(40, font_path, True)
    if not isinstance(font, ImageFont.FreeTypeFont):
        return set()
    key = str(getattr(font, "path", ""))
    if key not in _probe_cache:
        _probe_cache[key] = _glyph_picture(font, "\uffff")  # what an unknown character looks like
    missing = set()
    for char in set(text):
        if char.isspace() or char == "\n":
            continue
        known = _glyph_cache.get((key, char))
        if known is None:
            known = _glyph_cache[(key, char)] = _glyph_picture(font, char) != _probe_cache[key]
        if not known:
            missing.add(char)
    return missing


def font_shows_text(font_path: str, text: str) -> bool:
    """False when the font lacks letters that this watermark text needs (as it will be drawn)."""
    text = rtl.normalize_script(text.strip("\n"), "persian")
    if not text.strip():
        return True
    if rtl.has_rtl(text):
        text = rtl.to_visual(text)
    return not missing_glyphs(font_path, text)


def _boxes_for_missing(text: str, font_path: str, missing: set[str]) -> str:
    """Show a hollow box for every letter the font lacks, so the watermark never looks empty."""
    box = next(
        (c for c in _BOX_CANDIDATES if not missing_glyphs(font_path, c)), _BOX_CANDIDATES[-1]
    )
    return "".join(
        ("" if unicodedata.category(c).startswith("M") else box) if c in missing else c
        for c in text
    )


def _hex_rgb(color: str) -> tuple[int, int, int]:
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


def target_width(style: WatermarkStyle, page_width: int) -> float:
    percent = style.size_percent if style.size == "custom" else SIZE_PRESETS.get(style.size, 20.0)
    return max(8.0, page_width * percent / 100.0)


def _text_layer(style: WatermarkStyle, page_width: int) -> Image.Image | None:
    text = style.text.strip("\n")
    if not text.strip():
        return None
    text = rtl.normalize_script(text, "persian")  # ي ك and Arabic digits become ی ک and ۰-۹
    right_to_left = rtl.has_rtl(text)
    if right_to_left:
        text = rtl.to_visual(text)  # joined letters, display order
    missing = missing_glyphs(style.font_path, text)
    if missing:  # the font has no such letters: draw boxes instead of nothing
        text = _boxes_for_missing(text, style.font_path, missing)
    probe = ImageDraw.Draw(Image.new("L", (1, 1)))

    def measure(size: int) -> tuple[int, int, int, int]:
        font = _load_font(size, style.font_path, right_to_left)
        return probe.multiline_textbbox((0, 0), text, font=font, align="center")

    left, _top, right, _bottom = measure(100)
    width_at_100 = max(1, right - left)
    size = int(_clamp(100 * target_width(style, page_width) / width_at_100, 8, 1500))
    font = _load_font(size, style.font_path, right_to_left)
    left, top, right, bottom = probe.multiline_textbbox((0, 0), text, font=font, align="center")
    pad = max(2, size // 8)
    # multi-line text measures in floats: round up so nothing is clipped
    above, below = textdraw.extra_room(text, font)
    size_wh = (math.ceil(right - left) + 2 * pad, math.ceil(bottom - top) + above + below + 2 * pad)
    layer = Image.new("RGBA", size_wh, (0, 0, 0, 0))
    textdraw.draw_text(
        ImageDraw.Draw(layer), (pad - left, pad - top + above), text, font,
        (*_hex_rgb(style.color), 255), "center",
    )  # fmt: skip
    return layer


_image_cache: dict[tuple[str, float], Image.Image] = {}


def _image_layer(style: WatermarkStyle, page_width: int) -> Image.Image | None:
    path = style.image_path
    if not path or not os.path.isfile(path):
        return None
    width = max(1, int(round(target_width(style, page_width))))
    key = (f"{path}|{os.path.getmtime(path)}", width)
    cached = _image_cache.get(key)
    if cached is None:
        with Image.open(path) as source:
            rgba = source.convert("RGBA")
        height = max(1, int(round(rgba.height * width / rgba.width)))
        cached = rgba.resize((width, height), Image.Resampling.LANCZOS)
        if len(_image_cache) > 8:
            _image_cache.clear()
        _image_cache[key] = cached
    return cached.copy()


def render_layer(style: WatermarkStyle, page_width: int) -> Image.Image | None:
    """The watermark as a transparent RGBA picture, rotated and with opacity applied."""
    layer = (
        _text_layer(style, page_width) if style.kind == "text" else _image_layer(style, page_width)
    )
    if layer is None:
        return None
    if abs(style.rotation) > 0.01:
        layer = layer.rotate(style.rotation, expand=True, resample=Image.Resampling.BICUBIC)
    opacity = int(_clamp(style.opacity, MIN_OPACITY, MAX_OPACITY))
    alpha = layer.getchannel("A").point(lambda value: value * opacity // 100)
    layer.putalpha(alpha)
    return layer


def placement(
    position: str, layer_size: tuple[int, int], page_size: tuple[int, int], margin: float
) -> tuple[int, int]:
    """Top-left corner for a layer at `position`, keeping `margin` pixels from the edges."""
    lw, lh = layer_size
    pw, ph = page_size
    horizontal = (
        "left" if position.endswith("left") else "right" if position.endswith("right") else "center"
    )
    vertical = (
        "top"
        if position.startswith("top")
        else "bottom"
        if position.startswith("bottom")
        else "center"
    )  # noqa: E501
    if position == "left":
        horizontal, vertical = "left", "center"
    elif position == "right":
        horizontal, vertical = "right", "center"
    x = {"left": margin, "center": (pw - lw) / 2, "right": pw - lw - margin}[horizontal]
    y = {"top": margin, "center": (ph - lh) / 2, "bottom": ph - lh - margin}[vertical]
    if lw >= pw - 2 * margin:
        x = (pw - lw) / 2
    if lh >= ph - 2 * margin:
        y = (ph - lh) / 2
    return int(round(x)), int(round(y))


def apply_rules(image: Image.Image, rules: list[WatermarkRule]) -> Image.Image:
    """Return a new RGB image with the given watermarks drawn on it (input is untouched)."""
    base = image.convert("RGBA")
    width, height = base.size
    for rule in rules:
        layer = render_layer(rule.style, width)
        if layer is None:
            continue
        margin = width * rule.style.margin_percent / 100.0
        x, y = placement(rule.style.position, layer.size, (width, height), margin)
        base.paste(layer, (x, y), layer)
    return base.convert("RGB")


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------


def _plain_input(path: str) -> Any:
    """What to hand to img2pdf for a page without a watermark.

    PNG / JPEG pages are embedded exactly as they are. Formats img2pdf cannot take (WebP, GIF)
    and images with transparency are converted to an RGB PNG in memory; the file is not touched.
    """
    try:
        with Image.open(path) as image:
            kind, mode = image.format, image.mode
            if kind in ("PNG", "JPEG", "BMP", "TIFF") and mode in ("RGB", "L", "1", "CMYK"):
                return path
            image.load()
            if mode in ("RGBA", "LA", "P", "PA") or "transparency" in image.info:
                rgba = image.convert("RGBA")
                flat = Image.new("RGB", rgba.size, (255, 255, 255))
                flat.paste(rgba, mask=rgba.getchannel("A"))
            else:
                flat = image.convert("RGB")
            buffer = io.BytesIO()
            flat.save(buffer, "PNG")
            return buffer.getvalue()
    except Exception:
        LOGGER.warning("Could not inspect %s; embedding it as it is", path, exc_info=True)
        return path


def build_pdf(
    image_paths: list[str],
    pdf_path: str,
    rules: list[WatermarkRule],
    converter: Any = None,
) -> WatermarkResult:
    """Write a PDF of `image_paths`, watermarking only the pages the rules select.

    Unselected pages are embedded exactly as they are. If a watermark cannot be rendered
    the page is embedded without it and a warning is returned; screenshots are never
    modified. `converter` is `img2pdf.convert` (injectable for tests).
    """
    if converter is None:
        import img2pdf

        converter = img2pdf.convert

    result = WatermarkResult(ok=False)
    selected = rules_by_page(rules, len(image_paths))
    inputs: list[Any] = []
    for number, path in enumerate(image_paths, start=1):
        page_rules = selected.get(number)
        if not page_rules:
            inputs.append(_plain_input(path))
            continue
        try:
            with Image.open(path) as source:
                source.load()
                dpi = source.info.get("dpi")
                marked = apply_rules(source, page_rules)
            buffer = io.BytesIO()
            marked.save(buffer, "PNG", **({"dpi": dpi} if dpi else {}))
            inputs.append(buffer.getvalue())
            result.applied_pages.append(number)
        except Exception as exc:
            LOGGER.exception("Watermark failed on page %d", number)
            result.warnings.append(tr(
                'Page {number}: watermark skipped ({exc})'
            , number=number, exc=exc))
            inputs.append(path)

    with open(pdf_path, "wb") as output:
        output.write(converter(inputs))
    result.ok = True
    return result


# ---------------------------------------------------------------------------
# Sharing a watermark as a single file
# ---------------------------------------------------------------------------

EXPORT_KIND = "bookscreenshot-watermark"
EXPORT_VERSION = 1
MAX_EMBEDDED_IMAGE_BYTES = 5 * 1024 * 1024


def export_rule(rule: WatermarkRule, path: str) -> None:
    """Write one watermark to `path` (JSON). An image watermark carries its picture along; the
    font is not exported because fonts differ between computers."""
    import base64
    import json

    data = rule_to_dict(rule)
    data["style"]["font_path"] = ""
    document: dict[str, Any] = {"kind": EXPORT_KIND, "version": EXPORT_VERSION, "rule": data}
    image = rule.style.image_path
    if rule.style.kind == "image" and image and os.path.isfile(image):
        if os.path.getsize(image) > MAX_EMBEDDED_IMAGE_BYTES:
            raise ValueError(tr("The watermark image is too large to export (limit 5 MB)."))
        with open(image, "rb") as handle:
            document["image"] = {
                "name": os.path.basename(image),
                "data": base64.b64encode(handle.read()).decode("ascii"),
            }
    data["style"]["image_path"] = ""
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(document, handle, indent=2, ensure_ascii=False)


def import_rule(path: str, images_dir: str) -> WatermarkRule:
    """Read a watermark file made by `export_rule`. Embedded images are saved in `images_dir`."""
    import base64
    import binascii
    import json

    with open(path, encoding="utf-8") as handle:
        document = json.load(handle)
    if not isinstance(document, dict) or document.get("kind") != EXPORT_KIND:
        raise ValueError(tr("This is not a BookScreenshot watermark file."))
    rule = rule_from_dict(document.get("rule") or {})
    embedded = document.get("image")
    if isinstance(embedded, dict) and embedded.get("data"):
        try:
            raw = base64.b64decode(embedded["data"], validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError(tr("The watermark image inside the file is damaged.")) from exc
        name = os.path.basename(str(embedded.get("name") or "watermark.png")) or "watermark.png"
        stem, ext = os.path.splitext(name)
        if ext.lower() not in IMAGE_EXTENSIONS:
            raise ValueError(tr("The embedded watermark image has an unsupported type."))
        os.makedirs(images_dir, exist_ok=True)
        target, counter = os.path.join(images_dir, name), 1
        while os.path.exists(target):
            counter += 1
            target = os.path.join(images_dir, f"{stem} ({counter}){ext}")
        with open(target, "wb") as handle:
            handle.write(raw)
        rule.style.kind, rule.style.image_path = "image", target
    return rule
