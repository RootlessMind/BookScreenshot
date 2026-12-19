"""Drawing text with vowel marks (the Persian and Arabic harakat) on the right letter.

A font draws a mark relative to its own origin and expects the program to move it over the
letter; without a full shaping engine the mark lands beside the letter, usually on its
neighbor. Here every mark is centered over the letter it belongs to instead, and kept a clear
gap above (or, for kasra, below) the letter and its dots, whatever the font was built for.
On a lam-alef ligature the mark belongs to the alef, the left part of that one glyph.
"""

from __future__ import annotations

import unicodedata

from PIL import Image, ImageDraw, ImageFont

LINE_SPACING = 4  # the gap between lines (Pillow's default for multi-line text)
MARK_GAP = 0.08  # the clear space between a letter and its mark, as a part of the font size
ALEF_SIDE = 0.15  # on a lam-alef ligature: where the alef is, from the left edge of its ink
LAM_ALEF = frozenset(chr(c) for c in range(0xFEF5, 0xFEFD))  # the ligature glyphs (all forms)
SHADDA = "\u0651"
BELOW = frozenset("\u064d\u0650\u0655\u0656\u065c\u065f")  # kasratan, kasra, hamza below…
ABOVE = frozenset(chr(c) for c in (*range(0x064B, 0x065F), 0x0670)) - BELOW


def is_mark(char: str) -> bool:
    return unicodedata.category(char).startswith("M")


def has_marks(text: str) -> bool:
    return any(is_mark(char) for char in text)


def _ink_span(font: ImageFont.FreeTypeFont, char: str) -> tuple[float, float] | None:
    """The left and right edge of what a character really draws (not of its advance width,
    which is what `getbbox` reports)."""
    mask, (offset_x, _offset_y) = font.getmask2(char, mode="L")
    box = mask.getbbox()
    if box is None:
        return None
    return offset_x + box[0], offset_x + box[2]


def _ink_center(font: ImageFont.FreeTypeFont, char: str) -> float | None:
    """The horizontal middle of what a character really draws."""
    span = _ink_span(font, char)
    return None if span is None else (span[0] + span[1]) / 2


def mark_x(font: ImageFont.FreeTypeFont, pen: float, base: str, mark: str) -> float:
    """Where to draw `mark` (its origin) so it sits in the middle of `base` drawn at `pen`; on a
    lam-alef ligature, over its alef."""
    span = _ink_span(font, base)
    mark_center = _ink_center(font, mark)
    if span is None:
        base_center = font.getlength(base) / 2
    elif base in LAM_ALEF:
        base_center = span[0] + (span[1] - span[0]) * ALEF_SIDE
    else:
        base_center = (span[0] + span[1]) / 2
    if mark_center is None:
        return pen
    return pen + base_center - mark_center


def mark_places(
    font: ImageFont.FreeTypeFont, base: str, marks: str
) -> list[tuple[str, float, float]]:  # fmt: skip
    """Where each mark goes, as (mark, x, y) from the letter's origin. A mark keeps the height
    the font gave it unless it would touch the letter, its dots or an earlier mark; then it
    moves away (up, or down for a mark below). Shadda goes first, so a vowel sits on top of it."""
    size = int(font.size)
    gap = max(1, round(size * MARK_GAP))
    taken = Image.new("L", (size * 5, size * 5), 0)  # everything drawn so far
    pen = ImageDraw.Draw(taken)
    left, top = size * 2, size * 2  # where the letter's origin is on that canvas
    pen.text((left, top), base, font=font, fill=255)
    places = []
    for mark in sorted(marks, key=lambda char: char != SHADDA):
        x, y = mark_x(font, 0.0, base, mark), 0.0
        alone = Image.new("L", taken.size, 0)
        ImageDraw.Draw(alone).text((left + x, top), mark, font=font, fill=255)
        box = alone.getbbox()
        if box and (mark in ABOVE or mark in BELOW):
            under = taken.crop((box[0] - gap, 0, box[2] + gap, taken.height)).getbbox()
            if under and mark in ABOVE:
                y = min(0, under[1] - gap - box[3])
            elif under:
                y = max(0, under[3] + gap - box[1])
        pen.text((left + x, top + y), mark, font=font, fill=255)
        places.append((mark, x, y))
    return places


def extra_room(text: str, font: ImageFont.FreeTypeFont) -> tuple[int, int]:
    """How far moved marks can reach (above, below) what Pillow measures for `text`, so that
    nothing is cut off. `below` includes the space added between lines."""
    if not has_marks(text) or not isinstance(font, ImageFont.FreeTypeFont):
        return 0, 0
    above = below = 0.0
    for line in text.split("\n"):
        for cluster in _clusters(line):
            for _mark, _x, y in mark_places(font, cluster[0], cluster[1:]):
                above, below = max(above, -y), max(below, y)
    up, down = int(above + 0.999), int(below + 0.999)
    return up, down + (up + down) * text.count("\n")


def draw_cluster(
    draw: ImageDraw.ImageDraw, xy: tuple[float, float], glyphs: str, font: ImageFont.FreeTypeFont,
    fill,
) -> float:  # fmt: skip
    """Draw a letter with its marks; returns how far the pen moved (the marks add no width)."""
    x, y = xy
    if not glyphs:
        return 0.0
    base, marks = glyphs[0], glyphs[1:]
    draw.text((x, y), base, font=font, fill=fill)
    if marks:
        for mark, dx, dy in mark_places(font, base, marks):
            draw.text((x + dx, y + dy), mark, font=font, fill=fill)
    return float(font.getlength(base))


def _clusters(line: str) -> list[str]:
    clusters: list[str] = []
    for char in line:
        if is_mark(char) and clusters:
            clusters[-1] += char
        else:
            clusters.append(char)
    return clusters


def line_width(line: str, font: ImageFont.FreeTypeFont) -> float:
    return sum(float(font.getlength(cluster[0])) for cluster in _clusters(line))


def draw_text(
    draw: ImageDraw.ImageDraw, xy: tuple[float, float], text: str, font: ImageFont.FreeTypeFont,
    fill, align: str = "center",
) -> None:  # fmt: skip
    """Like `ImageDraw.multiline_text`, but with every mark centered over its letter. Text
    without marks is handed to Pillow unchanged."""
    if not has_marks(text) or not isinstance(font, ImageFont.FreeTypeFont):
        draw.multiline_text(xy, text, font=font, fill=fill, align=align)
        return
    x0, y0 = xy
    lines = text.split("\n")
    step = draw.textbbox((0, 0), "A", font=font)[3] + LINE_SPACING
    widest = max(line_width(line, font) for line in lines)
    step += sum(extra_room(text.replace("\n", ""), font))  # moved marks don't reach other lines
    for number, line in enumerate(lines):
        width = line_width(line, font)
        offset = (widest - width) / 2 if align == "center" else 0.0
        pen = x0 + offset
        for cluster in _clusters(line):
            pen += draw_cluster(draw, (pen, y0 + number * step), cluster, font, fill)
