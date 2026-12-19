"""A text box that edits Persian, Arabic and mixed text the way it reads.

Tk's own text box has no right-to-left support: Persian letters pile up in the wrong order and
do not join. This box keeps the typed text in logical order and draws it with `rtl.layout_line`,
the same engine that draws the watermark itself, so the box and the picture always agree. The
cursor moves the way the arrow key points on screen, even inside right-to-left text.
"""

from __future__ import annotations

import sys
import tkinter as tk
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from PIL import Image, ImageDraw, ImageFont, ImageTk

from .. import rtl, textdraw
from .. import watermark as wm
from ..i18n import is_rtl
from .widgets import zero_width_char

if TYPE_CHECKING:
    from .app import App

MAX_LENGTH = 500
UNDO_LIMIT = 200
SHIFT, CONTROL, ALT = 0x1, 0x4, 0x20000  # Tk key-state bits (the ALT bit is the Windows one)
SAME_PLACE = 0.5  # px: two cursor stops closer than this are the same place on screen


def _chinese_font(like: Any) -> Any:
    """Microsoft YaHei (part of Windows) at the size of `like`, or `like` if it is missing."""
    for name in ("msyh.ttc", "NotoSansCJK-Regular.ttc"):
        try:
            return ImageFont.truetype(name, like.size)
        except OSError:
            continue
    return like

@dataclass
class Row:
    """One line as it is shown: its cells in display order and where they sit."""

    start: int  # the typed characters of this row: text[start:end]
    end: int
    cells: list[rtl.Cell]
    base: int  # 1 when the row reads right to left
    widths: list[float]
    lefts: list[float]

    @property
    def right(self) -> float:
        return (self.lefts[-1] + self.widths[-1]) if self.cells else 0.0


class RtlTextBox(tk.Canvas):
    """Multi-line text box (a few lines tall) with right-to-left editing."""

    handles_text_keys = True  # Ctrl+C, Ctrl+V... belong to this box while it has the focus
    FONT = "base"  # which of the app's fonts the text is drawn in
    PAD_X, PAD_Y = 8, 6  # the space around the text, before scaling
    BREAK_AFTER = " "  # a line that is too long may break after these characters

    def __init__(
        self, parent: tk.Misc, app: App, on_change: Callable[[str], None] | None = None,
        lines: int = 3,
    ):  # fmt: skip
        self.app = app
        s = app.scale
        self.pad_x, self.pad_y = int(self.PAD_X * s), int(self.PAD_Y * s)
        size = int(getattr(app.fonts, self.FONT).cget("size"))
        pixels = -size if size < 0 else round(size * parent.winfo_fpixels("1i") / 72)
        self.font = self.latin_font = wm.load_font(max(8, pixels), "", True)
        ascent, descent = self.font.getmetrics()
        self.glyph_height = ascent + descent
        roomy = 1.5 if lines > 1 else 1.3  # space for vowels stacked on tall letters
        self.line_height = max(self.glyph_height + 4, int(self.glyph_height * roomy))
        super().__init__(
            parent, height=lines * self.line_height + 2 * self.pad_y, highlightthickness=1, bd=0,
            takefocus=1, cursor="xterm",
        )  # fmt: skip
        app.themer.track(
            self, bg="field", highlightbackground="border", highlightcolor="accent"
        )  # fmt: skip
        self.on_change = on_change or (lambda _text: None)
        self.max_length = MAX_LENGTH
        self.scroll_x = 0.0  # a one-line box scrolls sideways to keep the cursor in view
        self.text = ""
        self.cursor = 0
        # Between right-to-left and left-to-right text one text position has two places on
        # screen; `lead` says whether the cursor stands before the next letter (True) or after
        # the previous one (False).
        self.lead = False
        self.anchor: int | None = None  # the other end of the selection
        self.rows: list[Row] = []
        self.top = 0  # first row shown
        self._undo: list[tuple[str, int]] = []
        self._redo: list[tuple[str, int]] = []
        self._widths: dict[str, float] = {}
        self._photo: ImageTk.PhotoImage | None = None
        self._draw_job: str | None = None
        self._relayout()

        self.bind("<KeyPress>", self._on_key)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<Double-ButtonPress-1>", self._on_double)
        self.bind("<Triple-ButtonPress-1>", self._on_triple)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Configure>", lambda _e: self.refresh())
        self.bind("<FocusIn>", lambda _e: self._schedule_draw())
        self.bind("<FocusOut>", lambda _e: self._schedule_draw())

    # -- text --------------------------------------------------------------------------

    def get_text(self) -> str:
        return self.text

    def set_text(self, text: str) -> None:
        """Replace the text (program, not person: no change is reported and undo restarts)."""
        self.text = self._clean(text)[: self.max_length]
        self.cursor, self.anchor, self.lead = len(self.text), None, False
        self._undo.clear()
        self._redo.clear()
        self.refresh()

    @staticmethod
    def _clean(text: str) -> str:
        """Persian letters and digits (ي ك and Arabic digits become ی ک and ۰-۹)."""
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        return rtl.normalize_script(text, "persian")

    def insert_text(self, text: str) -> None:
        """Type or paste `text` at the cursor (over the selection, if any)."""
        text = self._clean(text)
        if not text:
            return
        start, end = self._selection() or (self.cursor, self.cursor)
        room = self.max_length - (len(self.text) - (end - start))
        text = text[: max(0, room)]
        if not text:
            return
        self._commit(self.text[:start] + text + self.text[end:], start + len(text))

    def _selection(self) -> tuple[int, int] | None:
        if self.anchor is None or self.anchor == self.cursor:
            return None
        return min(self.anchor, self.cursor), max(self.anchor, self.cursor)

    def selected_text(self) -> str:
        span = self._selection()
        return self.text[span[0] : span[1]] if span else ""

    def _commit(self, text: str, cursor: int) -> None:
        self._undo.append((self.text, self.cursor))
        del self._undo[:-UNDO_LIMIT]
        self._redo.clear()
        self.text, self.cursor, self.anchor, self.lead = text, cursor, None, False
        self._changed()

    def _changed(self) -> None:
        self.refresh()
        self.on_change(self.text)

    def delete_backward(self) -> None:
        span = self._selection()
        if span:
            self._commit(self.text[: span[0]] + self.text[span[1] :], span[0])
        elif self.cursor > 0:
            self._commit(self.text[: self.cursor - 1] + self.text[self.cursor :], self.cursor - 1)

    def delete_forward(self) -> None:
        span = self._selection()
        if span:
            self._commit(self.text[: span[0]] + self.text[span[1] :], span[0])
        elif self.cursor < len(self.text):
            self._commit(self.text[: self.cursor] + self.text[self.cursor + 1 :], self.cursor)

    def undo(self) -> None:
        if self._undo:
            self._redo.append((self.text, self.cursor))
            self.text, self.cursor = self._undo.pop()
            self.anchor, self.lead = None, False
            self._changed()

    def redo(self) -> None:
        if self._redo:
            self._undo.append((self.text, self.cursor))
            self.text, self.cursor = self._redo.pop()
            self.anchor, self.lead = None, False
            self._changed()

    def select_all(self) -> None:
        self.anchor, self.cursor, self.lead = 0, len(self.text), False
        self.refresh()

    def copy(self) -> None:
        chosen = self.selected_text()
        if chosen:
            self.clipboard_clear()
            self.clipboard_append(chosen)

    def cut(self) -> None:
        if self._selection():
            self.copy()
            self.delete_backward()

    def paste(self) -> None:
        try:
            self.insert_text(self.clipboard_get())
        except tk.TclError:  # nothing (or no text) on the clipboard
            pass

    # -- layout ------------------------------------------------------------------------

    def _measure(self, glyph: str) -> float:
        width = self._widths.get(glyph)
        if width is None:
            width = self._widths[glyph] = float(self.font.getlength(glyph)) if glyph else 0.0
        return width

    def _room(self) -> float:
        border = 2 * int(self.cget("highlightthickness"))
        return max(20.0, self.winfo_width() - 2 * self.pad_x - border)

    def _relayout(self) -> None:
        room = self._room()
        rows: list[Row] = []
        offset = 0
        for line in self.text.split("\n"):
            rows.extend(self._wrap(line, offset, room))
            offset += len(line) + 1
        self.rows = rows
        self.top = min(self.top, max(0, len(rows) - 1))

    def _wrap(self, line: str, offset: int, room: float) -> list[Row]:
        """Break a line at spaces (or inside a word that is too long) to fit `room`."""
        if not line:
            return [self._row("", offset, room)]
        shaped = rtl.shape_list(line) if rtl.has_rtl(line) else list(line)
        widths = [
            0.0 if (char in (rtl.ZWNJ, rtl.ZWJ) or not glyph) else self._measure(glyph)
            for char, glyph in zip(line, shaped, strict=True)
        ]
        cuts = [0]
        used, last_space = 0.0, None
        for i, char in enumerate(line):
            if char != " " and used + widths[i] > room and i > cuts[-1]:
                cut = last_space if (last_space is not None and last_space > cuts[-1]) else i
                cuts.append(cut)
                used = sum(widths[cut:i])
                spaces = [k for k in range(cut, i) if line[k] in self.BREAK_AFTER]
                last_space = spaces[-1] + 1 if spaces else None
            used += widths[i]
            if char in self.BREAK_AFTER:
                last_space = i + 1
        cuts.append(len(line))
        return [
            self._row(line[a:b], offset + a, room) for a, b in zip(cuts, cuts[1:], strict=False)
        ]

    def _row(self, segment: str, start: int, room: float) -> Row:
        cells, base = rtl.layout_line(segment)
        for cell in cells:
            cell.start += start
            cell.end += start
        widths = [self._measure(cell.glyph) for cell in cells]
        total = sum(widths)
        right = base or (is_rtl() and isinstance(self, RtlLabel))  # paths line up too
        left = self.pad_x + (max(0.0, room - total) if right else 0.0) - self.scroll_x
        lefts, x = [], left
        for width in widths:
            lefts.append(x)
            x += width
        return Row(start, start + len(segment), cells, base, widths, lefts)

    def _row_of(self, position: int) -> int:
        rows = self.rows
        for k, row in enumerate(rows):
            if row.start <= position < row.end:
                return k
            if position == row.end:
                following = rows[k + 1] if k + 1 < len(rows) else None
                if following is not None and following.start == position:
                    continue  # a soft line break: this place is the start of the next row
                return k
        return len(rows) - 1

    def _edge(self, row: Row, position: int, lead: bool = False) -> float:
        """Where the cursor is drawn for text position `position` (an x in the box)."""

        def after_letter() -> float | None:  # the far side of the letter before the position
            for k, cell in enumerate(row.cells):
                if cell.start < position <= cell.end:
                    return row.lefts[k] + (0.0 if cell.level % 2 else row.widths[k])
            return None

        def before_letter() -> float | None:  # the near side of the letter that comes next
            ahead = [(cell.start, k) for k, cell in enumerate(row.cells) if cell.start >= position]
            if not ahead:
                return None
            k = min(ahead)[1]
            return row.lefts[k] + (row.widths[k] if row.cells[k].level % 2 else 0.0)

        order = (before_letter, after_letter) if lead else (after_letter, before_letter)
        for find in order:
            x = find()
            if x is not None:
                return x
        side = self.pad_x + self._room()
        return side if row.base else float(self.pad_x)

    def _stops(self, row: Row) -> list[tuple[float, int, bool]]:
        """The places the cursor can stand in a row, left to right: (x, position, lead)."""
        cells = row.cells
        if not cells:
            return [(self._edge(row, row.start), row.start, False)]

        def side(cell: rtl.Cell, left_edge: bool) -> tuple[int, bool]:
            """(text position, stands before the letter) at the left or right edge of a cell."""
            left_to_right = cell.level % 2 == 0
            if left_edge:
                return (cell.start, True) if left_to_right else (cell.end, False)
            return (cell.end, False) if left_to_right else (cell.start, True)

        first = side(cells[0], True)
        stops = [(row.lefts[0], *first)]
        for k in range(1, len(cells)):
            # between two letters of different direction the place has two meanings: the
            # paragraph's own direction decides which one the arrow keys stop at
            meaning = side(cells[k - 1], False) if row.base == 0 else side(cells[k], True)
            stops.append((row.lefts[k], *meaning))
        stops.append((row.right, *side(cells[-1], False)))
        return stops

    def _hit(self, x: float, y: float) -> int:
        """The text position under the mouse."""
        if not self.rows:
            return 0
        k = min(len(self.rows) - 1, max(0, self.top + int((y - self.pad_y) // self.line_height)))
        row = self.rows[k]
        real = [i for i, w in enumerate(row.widths) if w > 0] or list(range(len(row.cells)))
        if not real:
            return row.start
        first, last = real[0], real[-1]
        if x <= row.lefts[first]:
            cell = row.cells[first]
            return cell.start if cell.level % 2 == 0 else cell.end
        if x >= row.lefts[last] + row.widths[last]:
            cell = row.cells[last]
            return cell.end if cell.level % 2 == 0 else cell.start
        for i in real:
            left, width, cell = row.lefts[i], row.widths[i], row.cells[i]
            if left <= x < left + width:
                in_left_half = x < left + width / 2
                if cell.level % 2 == 0:
                    return cell.start if in_left_half else cell.end
                return cell.end if in_left_half else cell.start
        return row.start

    def _lead_at(self, position: int, x: float, y: float) -> bool:
        """Which of the two places of `position` is nearer to a point (see `lead`)."""
        k = min(len(self.rows) - 1, max(0, self.top + int((y - self.pad_y) // self.line_height)))
        near = [s for s in self._stops(self.rows[k]) if s[1] == position]
        if not near:
            return False
        return min(near, key=lambda stop: abs(stop[0] - x))[2]

    # -- cursor movement -----------------------------------------------------------------

    def _move_to(self, position: int, extend: bool, lead: bool = False) -> None:
        position = max(0, min(len(self.text), position))
        if extend:
            if self.anchor is None:
                self.anchor = self.cursor
        else:
            self.anchor = None
        self.cursor, self.lead = position, lead
        self.refresh()

    def _step(self, direction: int, extend: bool) -> None:
        """One step left (-1) or right (+1) on screen."""
        k = self._row_of(self.cursor)
        row = self.rows[k]
        x = self._edge(row, self.cursor, self.lead)
        stops = self._stops(row)
        here = [i for i, (sx, _p, _l) in enumerate(stops) if abs(sx - x) < SAME_PLACE]
        i = (here or [min(range(len(stops)), key=lambda n: abs(stops[n][0] - x))])[0]
        j = i + direction
        while 0 <= j < len(stops) and abs(stops[j][0] - x) < SAME_PLACE:
            j += direction
        if 0 <= j < len(stops):
            self._move_to(stops[j][1], extend, stops[j][2])
            return
        forward = (direction > 0) == (row.base == 0)  # the way the text runs
        if forward and k + 1 < len(self.rows):
            self._move_to(self.rows[k + 1].start, extend)
        elif not forward and k > 0:
            self._move_to(self.rows[k - 1].end, extend)
        else:
            self._move_to(self.cursor, extend, self.lead)

    def _vertical(self, direction: int, extend: bool) -> None:
        k = self._row_of(self.cursor)
        x = self._edge(self.rows[k], self.cursor, self.lead)
        target = k + direction
        if target < 0:
            self._move_to(0, extend)
        elif target >= len(self.rows):
            self._move_to(len(self.text), extend)
        else:
            row_y = self.pad_y + (target - self.top) * self.line_height + self.line_height // 2
            position = self._hit(x, row_y)
            self._move_to(position, extend, self._lead_at(position, x, row_y))

    def _line_edge(self, to_end: bool, extend: bool) -> None:
        row = self.rows[self._row_of(self.cursor)]
        if not to_end:
            self._move_to(row.start, extend)
            return
        k = self.rows.index(row)
        soft = k + 1 < len(self.rows) and self.rows[k + 1].start == row.end
        self._move_to(row.end - 1 if (soft and row.end > row.start) else row.end, extend)

    # -- keyboard ------------------------------------------------------------------------

    @staticmethod
    def _letter(event: tk.Event) -> str:
        """The key's letter, whatever the keyboard layout (Windows: from the virtual key)."""
        if sys.platform == "win32" and 0x41 <= int(event.keycode) <= 0x5A:
            return chr(int(event.keycode)).lower()
        keysym = str(event.keysym)
        return keysym.lower() if len(keysym) == 1 else ""

    def _on_key(self, event: tk.Event) -> str | None:
        state = int(event.state)
        shift = bool(state & SHIFT)
        ctrl, alt = bool(state & CONTROL), bool(state & ALT)
        keysym = str(event.keysym)
        if ctrl and not alt:
            half_space = zero_width_char(event)
            if half_space:
                self.insert_text(half_space)
                return "break"
            letter = self._letter(event)
            if letter == "z" and shift:
                letter = "y"
            actions = {
                "a": self.select_all, "c": self.copy, "x": self.cut, "v": self.paste,
                "z": self.undo, "y": self.redo,
            }  # fmt: skip
            if letter in actions:
                actions[letter]()
                return "break"
            if keysym in ("Home", "End"):
                self._move_to(0 if keysym == "Home" else len(self.text), shift)
                return "break"
            return None  # other Ctrl keys (Ctrl+S...) belong to the window
        if alt and not ctrl:
            return None
        if keysym in ("Left", "Right"):
            self._step(-1 if keysym == "Left" else 1, shift)
        elif keysym in ("Up", "Down"):
            self._vertical(-1 if keysym == "Up" else 1, shift)
        elif keysym in ("Home", "End"):
            self._line_edge(keysym == "End", shift)
        elif keysym == "BackSpace":
            self.delete_backward()
        elif keysym == "Delete":
            self.delete_forward()
        elif keysym in ("Return", "KP_Enter"):
            self.insert_text("\n")
        elif event.char and event.char >= " " and event.char != "\x7f":
            self.insert_text(event.char)
        else:
            return None  # Tab, Escape, function keys...: not ours
        return "break"

    # -- mouse ---------------------------------------------------------------------------

    def _on_press(self, event: tk.Event) -> None:
        self.focus_set()
        position = self._hit(event.x, event.y)
        lead = self._lead_at(position, event.x, event.y)
        if int(event.state) & SHIFT:
            self._move_to(position, True, lead)
        else:
            self._move_to(position, False, lead)
            self.anchor = position  # a drag from here selects

    @staticmethod
    def _kind(char: str) -> str:
        """"word" for letters and digits of any script (a half-space or a vowel mark stays inside
        its word), "space" for blanks, "other" for punctuation and symbols."""
        if char in (rtl.ZWNJ, rtl.ZWJ) or unicodedata.category(char).startswith(("L", "N", "M")):
            return "word"
        return "space" if char.isspace() else "other"

    def word_span(self, index: int) -> tuple[int, int]:
        """The word (or the run of blanks or punctuation) around the character at `index`."""
        text = self.text
        if not text:
            return 0, 0
        index = max(0, min(len(text) - 1, index))
        if text[index] == "\n":
            return index, index
        kind = self._kind(text[index])
        start = end = index
        while start > 0 and text[start - 1] != "\n" and self._kind(text[start - 1]) == kind:
            start -= 1
        while end + 1 < len(text) and text[end + 1] != "\n" and self._kind(text[end + 1]) == kind:
            end += 1
        return start, end + 1

    def line_span(self, index: int) -> tuple[int, int]:
        """The whole line (between two Enter presses) around `index`."""
        text = self.text
        index = max(0, min(len(text), index))
        start = text.rfind("\n", 0, index) + 1
        end = text.find("\n", index)
        return start, len(text) if end < 0 else end

    def _char_under(self, x: float, y: float) -> int:
        """The index of the character under the mouse (the nearest one beside the text)."""
        k = min(len(self.rows) - 1, max(0, self.top + int((y - self.pad_y) // self.line_height)))
        row = self.rows[k]
        real = [i for i, w in enumerate(row.widths) if w > 0]
        if not real:
            return min(row.start, max(0, len(self.text) - 1))
        for i in real:
            if row.lefts[i] <= x < row.lefts[i] + row.widths[i]:
                return row.cells[i].start
        nearest = real[0] if x < row.lefts[real[0]] else real[-1]
        return row.cells[nearest].start

    def _select_span(self, start: int, end: int) -> None:
        self.anchor, self.cursor, self.lead = start, end, False
        self.refresh()

    def _on_double(self, event: tk.Event) -> None:
        """Double click: select the word."""
        self.focus_set()
        self._select_span(*self.word_span(self._char_under(event.x, event.y)))

    def _on_triple(self, event: tk.Event) -> None:
        """Triple click: select the whole line."""
        self.focus_set()
        self._select_span(*self.line_span(self._char_under(event.x, event.y)))

    def _on_drag(self, event: tk.Event) -> None:
        if self.anchor is not None:
            self.cursor = self._hit(event.x, event.y)
            self.lead = self._lead_at(self.cursor, event.x, event.y)
            self.refresh()

    def _on_release(self, _event: tk.Event) -> None:
        if self.anchor == self.cursor:
            self.anchor = None

    # -- drawing -------------------------------------------------------------------------

    def _pick_font(self) -> None:
        """Segoe UI has no Chinese characters: text with them is drawn in a font that has."""
        chinese = any("\u3000" <= c <= "\u9fff" or "\uff00" <= c <= "\uffef" for c in self.text)
        font = _chinese_font(self.latin_font) if chinese else self.latin_font
        if font is not self.font:
            self.font = font
            self._widths.clear()  # the measured letter widths belong to the other font

    def refresh(self) -> None:
        self._pick_font()
        self._relayout()
        self._scroll_to_cursor()
        self._schedule_draw()

    def retheme(self) -> None:
        self._schedule_draw()

    def _text_color(self, palette: dict[str, str]) -> str:
        return palette["text"]

    def _background(self, palette: dict[str, str]) -> str:
        return palette["field"]

    def _visible_rows(self) -> int:
        return max(1, (self.winfo_height() - 2 * self.pad_y) // self.line_height)

    def _scroll_to_cursor(self) -> None:
        k, shown = self._row_of(self.cursor), self._visible_rows()
        if k < self.top:
            self.top = k
        elif k >= self.top + shown:
            self.top = k - shown + 1

    def _has_focus(self) -> bool:
        try:
            return self.focus_get() is self
        except (KeyError, tk.TclError):  # focus is in a pop-up list
            return False

    def _schedule_draw(self) -> None:
        if self._draw_job is None:
            self._draw_job = self.after_idle(self.draw)

    def draw(self) -> None:
        self._draw_job = None
        if not self.winfo_exists():
            return
        image = self.render()
        if image is None:
            return
        self._photo = ImageTk.PhotoImage(image)
        self.delete("all")
        self.create_image(0, 0, anchor="nw", image=self._photo)

    def render(self) -> Image.Image | None:
        """The picture of the box as it is now."""
        width, height = self.winfo_width(), self.winfo_height()
        if width < 4 or height < 4:
            return None
        p = self.app.themer.p
        image = Image.new("RGB", (width, height), self._background(p))
        pen = ImageDraw.Draw(image)
        span = self._selection()
        shown = self._visible_rows()
        offset = (self.line_height - self.glyph_height) // 2
        for number in range(self.top, min(len(self.rows), self.top + shown)):
            row = self.rows[number]
            y = self.pad_y + (number - self.top) * self.line_height
            for cell, left, cell_width in zip(row.cells, row.lefts, row.widths, strict=True):
                chosen = span is not None and cell.start < span[1] and cell.end > span[0]
                if chosen and cell_width > 0:
                    pen.rectangle(
                        (left, y, left + cell_width - 1, y + self.line_height - 1), fill=p["accent"]
                    )  # fmt: skip
                if cell.glyph:
                    textdraw.draw_cluster(
                        pen, (left, y + offset), cell.glyph, self.font,
                        p["accent_text"] if chosen else self._text_color(p),
                    )  # fmt: skip
        if self._has_focus():
            number = self._row_of(self.cursor)
            if self.top <= number < self.top + shown:
                x = round(self._edge(self.rows[number], self.cursor, self.lead))
                y = self.pad_y + (number - self.top) * self.line_height
                pen.rectangle((x, y + 1, x + 1, y + self.line_height - 2), fill=p["text"])
        return image


class RtlEntry(RtlTextBox):
    """A one-line right-to-left text box for names (capture, PDF and profile names).

    It works like a text field tied to a `StringVar`: what is typed is stored in the variable,
    and a change made to the variable shows in the box. Enter is left to the window (it
    cannot add a line), pasted line breaks become spaces, and a long name scrolls sideways."""

    NAME_LENGTH = 120

    def __init__(self, parent: tk.Misc, app: App, variable: tk.StringVar):
        self._var = variable
        self.enabled = True
        super().__init__(parent, app, self._typed, lines=1)
        self.max_length = self.NAME_LENGTH
        self._syncing = False
        self.set_text(variable.get())
        variable.trace_add("write", lambda *_args: self._from_variable())

    # -- the variable ----------------------------------------------------------------------

    def _typed(self, text: str) -> None:
        self._syncing = True
        try:
            self._var.set(text)
        finally:
            self._syncing = False

    def _from_variable(self) -> None:
        if self._syncing or not self.winfo_exists():
            return
        value = self._var.get()
        if value != self.text:
            self.set_text(value)
            if self.text != value:  # the box changed the letters (ي ك): the variable follows
                self._typed(self.text)

    def set_enabled(self, enabled: bool) -> None:
        """A disabled box shows its text grayed and does not react."""
        self.enabled = bool(enabled)
        self.configure(cursor="xterm" if self.enabled else "arrow", takefocus=int(self.enabled))
        self._schedule_draw()

    def _text_color(self, palette: dict[str, str]) -> str:
        return palette["text"] if self.enabled else palette["muted"]

    # -- one line -----------------------------------------------------------------------------

    @staticmethod
    def _clean(text: str) -> str:
        return RtlTextBox._clean(text).replace("\n", " ")

    def _relayout(self) -> None:
        self.rows = [self._row(self.text, 0, self._room())]
        self.top = 0

    def _scroll_to_cursor(self) -> None:
        """Slide the text sideways so the cursor is never out of sight."""
        room = self._room()
        total = sum(self.rows[0].widths)
        if total <= room:
            shift = self.scroll_x  # it fits: back to the start
        else:
            x = self._edge(self.rows[0], self.cursor, self.lead)
            low, high = float(self.pad_x), float(self.pad_x) + room
            shift = x - high if x > high else (x - low if x < low else 0.0)
        if shift:
            self.scroll_x = 0.0 if total <= room else max(0.0, self.scroll_x + shift)
            self._relayout()

    def _on_key(self, event: tk.Event) -> str | None:
        if not self.enabled:
            return None
        if str(event.keysym) in ("Return", "KP_Enter", "Up", "Down"):
            return None  # Enter belongs to the window; there is only one line to move in
        return super()._on_key(event)

    def _on_press(self, event: tk.Event) -> None:
        if self.enabled:
            super()._on_press(event)

    def _on_double(self, event: tk.Event) -> None:
        if self.enabled:
            super()._on_double(event)

    def _on_triple(self, event: tk.Event) -> None:
        if self.enabled:
            self.focus_set()
            self._select_span(0, len(self.text))  # one line: the whole name

    def _on_drag(self, event: tk.Event) -> None:
        if self.enabled:
            super()._on_drag(event)


class RtlLabel(RtlTextBox):
    """Text that is only shown (a path, a name), with the right-to-left order done properly.

    It looks like a plain label (no frame, the card's own background), cannot be edited or
    focused, and takes its text from `configure(text=...)` like a Tk label."""

    FONT = "small"
    PAD_X, PAD_Y = 0, 2
    BREAK_AFTER = " \\/"  # a long path breaks after a folder, not inside its name

    def __init__(
        self, parent: tk.Misc, app: App, text: str = "", role: str = "muted", lines: int = 2
    ):  # fmt: skip
        self._role = role
        super().__init__(parent, app, None, lines=lines)
        self.configure(highlightthickness=0, takefocus=0, cursor="arrow")
        app.themer.track(self, bg="surface")
        self.max_length = 2000
        self.set_text(text)

    def configure(self, cnf=None, **kwargs):  # type: ignore[override]
        if "text" in kwargs:
            self.set_text(str(kwargs.pop("text")))
        return super().configure(cnf, **kwargs) if (cnf or kwargs) else None

    def _relayout(self) -> None:
        """Grow to as many lines as the text needs, so a long path is always shown whole."""
        super()._relayout()
        if self.winfo_width() > 1:  # before that there is no real width to wrap to
            needed = max(1, len(self.rows)) * self.line_height + 2 * self.pad_y
            if int(tk.Canvas.cget(self, "height")) != needed:
                tk.Canvas.configure(self, height=needed)

    def _scroll_to_cursor(self) -> None:
        self.top = 0  # nothing to type here: the text always starts at its first line

    def _visible_rows(self) -> int:
        return max(1, len(self.rows))

    def cget(self, key: str):  # type: ignore[override]
        return self.text if key == "text" else super().cget(key)

    def _text_color(self, palette: dict[str, str]) -> str:
        return palette[self._role]

    def _background(self, palette: dict[str, str]) -> str:
        return palette["surface"]

    def _on_key(self, event: tk.Event) -> str | None:
        return None

    def _on_press(self, event: tk.Event) -> None:
        return None

    def _on_double(self, event: tk.Event) -> None:
        return None

    def _on_triple(self, event: tk.Event) -> None:
        return None

    def _on_drag(self, event: tk.Event) -> None:
        return None

    def _has_focus(self) -> bool:
        return False  # no cursor in a label
