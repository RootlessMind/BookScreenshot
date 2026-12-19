"""Right-to-left text (Arabic, Persian...) without any third-party package.

Pillow's basic layout draws characters left to right with no joining, so Persian comes out
reversed and with separated letters. `to_visual` turns logical text into the string to draw
left to right: letters are replaced by their joined presentation forms (initial / medial /
final / isolated, plus lam-alef ligatures) and the line is reordered for display.
The joining forms come from the Unicode database bundled with Python (`unicodedata`).
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass

_FORMS: dict[str, dict[str, str]] = {}  # base letter -> {"isolated": ..., "final": ...}
_LAM_ALEF: dict[str, dict[str, str]] = {}  # alef variant -> {"isolated": ..., "final": ...}
LAM = "\u0644"
ALEF_VARIANTS = ("\u0622", "\u0623", "\u0625", "\u0627")
TATWEEL = "\u0640"
ZWNJ, ZWJ = "\u200c", "\u200d"
_MIRROR = {"(": ")", ")": "(", "[": "]", "]": "[", "{": "}", "}": "{", "<": ">", ">": "<",
           "«": "»", "»": "«"}  # fmt: skip
_NUMBER_JOINERS = set(",.:/+-%٫٬")


def _build_tables() -> None:
    for code in list(range(0xFB50, 0xFE00)) + list(range(0xFE70, 0xFF00)):
        char = chr(code)
        parts = unicodedata.decomposition(char).split()
        if len(parts) < 2 or not parts[0].startswith("<"):
            continue
        tag = parts[0].strip("<>")
        if tag not in ("isolated", "final", "initial", "medial"):
            continue
        bases = [chr(int(part, 16)) for part in parts[1:]]
        if len(bases) == 1:
            _FORMS.setdefault(bases[0], {})[tag] = char
        elif len(bases) == 2 and bases[0] == LAM and bases[1] in ALEF_VARIANTS:
            _LAM_ALEF.setdefault(bases[1], {})[tag] = char


_build_tables()


def has_rtl(text: str) -> bool:
    return any(unicodedata.bidirectional(char) in ("R", "AL") for char in text)


def _is_mark(char: str) -> bool:
    return unicodedata.bidirectional(char) == "NSM" or unicodedata.category(char) == "Mn"


def _joins_forward(char: str) -> bool:
    """Can `char` connect to the letter after it? (dual-joining letters and tatweel)"""
    return char == TATWEEL or char == ZWJ or "initial" in _FORMS.get(char, {})


def _joins_backward(char: str) -> bool:
    """Can `char` connect to the letter before it?"""
    return char == TATWEEL or char == ZWJ or "final" in _FORMS.get(char, {})


def shape(text: str) -> str:
    """Replace Arabic-script letters by their joined forms (logical order is kept)."""
    return "".join(shape_list(text))


def shape_list(text: str) -> list[str]:
    """Like `shape`, one entry per typed character: its joined form, or "" for a letter that a
    lam-alef ligature has absorbed."""
    chars = list(text)
    out: list[str] = []
    count = len(chars)
    for index, char in enumerate(chars):
        if _is_mark(char) and out:
            out.append(char)  # marks are transparent: they do not affect joining
            continue
        if char in ("\0",):  # consumed by a ligature
            out.append("")
            continue
        prev_index = next((i for i in range(index - 1, -1, -1) if not _is_mark(chars[i])), None)
        next_index = next((i for i in range(index + 1, count) if not _is_mark(chars[i])), None)
        joined_prev = (
            prev_index is not None
            and chars[prev_index] != "\0"
            and _joins_forward(chars[prev_index])
            and _joins_backward(char)
        )
        if char == LAM and next_index is not None and chars[next_index] in ALEF_VARIANTS:
            forms = _LAM_ALEF.get(chars[next_index], {})
            wanted = "final" if joined_prev else "isolated"
            if wanted in forms:
                out.append(forms[wanted])
                chars[next_index] = "\0"
                continue
        joined_next = (
            next_index is not None and _joins_forward(char) and _joins_backward(chars[next_index])
        )
        forms = _FORMS.get(char)
        if not forms:
            out.append(char)
            continue
        if joined_prev and joined_next and "medial" in forms:
            out.append(forms["medial"])
        elif joined_prev and "final" in forms:
            out.append(forms["final"])
        elif joined_next and "initial" in forms:
            out.append(forms["initial"])
        else:
            out.append(forms.get("isolated", char))
    return out


# ---------------------------------------------------------------------------
# Bidirectional ordering (a compact version of the Unicode algorithm)
# ---------------------------------------------------------------------------


def _kind(char: str) -> str:
    bidi = unicodedata.bidirectional(char)
    if bidi in ("R", "AL"):
        return "R"
    if bidi == "L":
        return "L"
    if bidi in ("EN", "AN"):
        return "N"
    return "O"  # neutral / separator / mark (marks follow their base)


def _face_brackets(chars: list[str], kinds: list[str], base_dir: str) -> None:
    """Give both halves of a bracket pair the same direction (Unicode bidi rule N0)."""
    opened: list[int] = []
    pairs: list[tuple[int, int]] = []
    for i, char in enumerate(chars):
        if char in "([{":
            opened.append(i)
        elif char in ")]}":
            partner = "([{"[")]}".index(char)]
            for k in range(len(opened) - 1, -1, -1):
                if chars[opened[k]] == partner:
                    pairs.append((opened[k], i))
                    del opened[k:]
                    break
    facing = {"R": "R", "N": "R", "L": "L"}
    for start, end in sorted(pairs):
        inside = {facing[k] for k in kinds[start + 1 : end] if k in facing}
        if not inside:
            continue
        if base_dir in inside:
            direction = base_dir
        else:  # only the other direction inside: follow what comes before the pair
            before = (facing[k] for k in reversed(kinds[:start]) if k in facing)
            direction = next(before, base_dir)
        kinds[start] = kinds[end] = direction


def _levels(chars: list[str], base: int) -> list[int]:
    """Embedding level of every character (0 = left-to-right, 1 = right-to-left, 2 = number
    or Latin text inside a right-to-left line)."""
    kinds = [_kind(c) for c in chars]
    for i in range(1, len(chars) - 1):  # keep a separator inside a number ("1,200")
        if kinds[i] == "O" and chars[i] in _NUMBER_JOINERS and kinds[i - 1] == "N" == kinds[i + 1]:
            kinds[i] = "N"
    base_dir = "R" if base else "L"
    last = base_dir  # digits that follow Latin text belong to it ("v1.0.0 RC1")
    for i, kind in enumerate(kinds):
        if kind in ("R", "L"):
            last = kind
        elif kind == "N" and last == "L":
            kinds[i] = "L"
    _face_brackets(chars, kinds, base_dir)
    # numbers behave like right-to-left text when neutrals decide which way to face
    flow = ["R" if k in ("R", "N") else "L" if k == "L" else "" for k in kinds]
    levels = [0] * len(chars)
    previous_strong = base_dir
    for i, kind in enumerate(kinds):
        if kind == "R":
            levels[i], previous_strong = 1, "R"
        elif kind == "L":
            levels[i], previous_strong = (2 if base else 0), "L"
        elif kind == "N":
            levels[i] = 2 if (base or previous_strong == "R") else 0
    i = 0
    while i < len(chars):  # neutrals: between two equal directions they join them
        if kinds[i] != "O":
            i += 1
            continue
        j = i
        while j < len(chars) and kinds[j] == "O":
            j += 1
        left = flow[i - 1] if i > 0 else base_dir
        right = flow[j] if j < len(chars) else base_dir
        direction = left if left == right else base_dir
        level = 1 if direction == "R" else (2 if base else 0)
        for k in range(i, j):
            levels[k] = level
        i = j
    return levels


def _reorder(chars: list, levels: list[int]) -> list:
    result = list(chars)
    lv = list(levels)
    if not lv:
        return result
    highest, lowest_odd = max(lv), min((x for x in lv if x % 2), default=None)
    if lowest_odd is None:
        return result
    for level in range(highest, lowest_odd - 1, -1):
        i = 0
        while i < len(result):
            if lv[i] >= level:
                j = i
                while j < len(result) and lv[j] >= level:
                    j += 1
                result[i:j] = result[i:j][::-1]
                lv[i:j] = lv[i:j][::-1]
                i = j
            else:
                i += 1
    return result


@dataclass
class Cell:
    """One thing drawn on a line: a letter with its marks (or a ligature), or a zero-width mark."""

    glyph: str  # what to draw ("" for a zero-width character such as the half-space)
    start: int  # the typed characters it stands for: line[start:end]
    end: int
    level: int  # 0 = left-to-right, odd = right-to-left


def layout_line(line: str, force_rtl: bool = False) -> tuple[list[Cell], int]:
    """The cells of one line in display order (left to right) and the line's base direction
    (1 = right-to-left). `to_visual` draws exactly these glyphs, so what an editor shows and
    what is drawn on the picture cannot differ."""
    count = len(line)
    glyphs = [""] * count
    absorbed = [False] * count
    right_to_left = has_rtl(line)
    if right_to_left:
        keep = [i for i, char in enumerate(line) if char != ZWJ]  # ZWJ only lets letters join
        joined = shape_list("".join("\u200b" if line[i] == ZWNJ else line[i] for i in keep))
        for position, i in enumerate(keep):
            if joined[position] == "":
                absorbed[i] = True
            elif joined[position] != "\u200b":
                glyphs[i] = joined[position]
    else:
        for i, char in enumerate(line):
            glyphs[i] = "" if char in (ZWNJ, ZWJ) else char
    # [glyph, start, end]: a letter keeps its marks, half-spaces and absorbed letters with it
    clusters: list[list] = []
    for i in range(count):
        glyph = glyphs[i]
        if (absorbed[i] or not glyph or _is_mark(glyph[0])) and clusters:
            clusters[-1][0] += glyph
            clusters[-1][2] = i + 1
        else:
            clusters.append([glyph, i, i + 1])
    first = next(
        (_kind(c[0][0]) for c in clusters if c[0] and _kind(c[0][0]) in ("L", "R")), "L"
    )
    base = 1 if (right_to_left and (force_rtl or first == "R")) else 0
    levels = [0] * len(clusters)
    if right_to_left:
        real = [k for k, c in enumerate(clusters) if c[0]]
        for k, level in zip(real, _levels([clusters[k][0][0] for k in real], base), strict=True):
            levels[k] = level
        carried = next((levels[k] for k in real), base)
        for k, cluster in enumerate(clusters):  # zero-width marks stay beside their neighbor
            if cluster[0]:
                carried = levels[k]
            else:
                levels[k] = carried
    cells: list[Cell] = []
    for index in _reorder(list(range(len(clusters))), levels):
        glyph, start, end = clusters[index]
        if levels[index] % 2 and glyph and glyph[0] in _MIRROR:
            glyph = _MIRROR[glyph[0]] + glyph[1:]
        cells.append(Cell(glyph, start, end, levels[index]))
    return cells, base


def _line_to_visual(line: str) -> str:
    if not has_rtl(line):
        return line
    return "".join(cell.glyph for cell in layout_line(line)[0])


def to_visual(text: str) -> str:
    """Text ready to be drawn left to right (line by line; unchanged if it has no RTL)."""
    if not has_rtl(text):
        return text
    return "\n".join(_line_to_visual(line) for line in text.split("\n"))


_TO_PERSIAN = {"\u064a": "\u06cc", "\u0649": "\u06cc", "\u0643": "\u06a9"}
_TO_ARABIC = {"\u06cc": "\u064a", "\u06a9": "\u0643"}
for _i in range(10):
    _TO_PERSIAN[chr(0x0660 + _i)] = chr(0x06F0 + _i)  # Arabic-Indic -> Persian digits
    _TO_ARABIC[chr(0x06F0 + _i)] = chr(0x0660 + _i)


def script_table(mode: str) -> dict[str, str] | None:
    """The letters to swap for "persian" or "arabic"; None for "auto" (keep what was typed)."""
    return _TO_PERSIAN if mode == "persian" else _TO_ARABIC if mode == "arabic" else None


def normalize_script(text: str, mode: str) -> str:
    """Use Persian ("persian") or Arabic ("arabic") letter shapes and digits; "auto" keeps the
    characters exactly as typed."""
    table = script_table(mode)
    return text.translate(str.maketrans(table)) if table else text
