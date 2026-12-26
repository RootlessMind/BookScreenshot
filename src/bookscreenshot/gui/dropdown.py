"""A drop-down list drawn by the app itself (own code, no ttk.Combobox).

Used for the reader profiles: every row can have its own text color, groups are separated by
a line, and the list is built fresh in the current theme every time it opens, so nothing can be
left over from an earlier theme.
"""

from __future__ import annotations

import tkinter as tk
import weakref
from collections.abc import Callable
from dataclasses import dataclass
from tkinter import ttk

from ..i18n import is_rtl, side
from .rtl_draw import canvas_text, measure
from .theme import readable_on
from .widgets import Fonts, Themer, round_rect_points

ITEM, SEPARATOR, ACTION = "item", "separator", "action"


@dataclass
class DropdownRow:
    kind: str = ITEM  # ITEM and ACTION rows can be picked; a SEPARATOR is only a line
    text: str = ""
    color: str | None = None  # text color; made readable on the current theme automatically


class Dropdown(tk.Canvas):
    HEIGHT = 36
    ROW_HEIGHT = 30
    SEPARATOR_HEIGHT = 12
    MAX_HEIGHT = 440
    MIN_LIST_WIDTH = 200
    _open_lists: weakref.WeakSet = weakref.WeakSet()

    @classmethod
    def close_all(cls) -> None:
        for box in list(cls._open_lists):
            try:
                box.close()
            except tk.TclError:  # its window is already gone
                pass

    def __init__(
        self,
        parent: tk.Misc,
        themer: Themer,
        scale: float,
        fonts: Fonts,
        on_pick: Callable[[int], None],
        select_on_pick: bool = False,
    ):
        self.themer = themer
        self.select_on_pick = select_on_pick
        self.scale = scale
        self.fonts = fonts
        self.on_pick = on_pick
        self.rows: list[DropdownRow] = []
        self.selected: int | None = None
        self._hover: int | None = None
        self._popup: tk.Toplevel | None = None
        self._list: tk.Canvas | None = None
        self._row_items: list[tuple[int, int]] = []  # (rectangle id, text id) per row
        self._row_tops: list[int] = []
        super().__init__(
            parent, height=int(self.HEIGHT * scale), bd=0, highlightthickness=0,
            takefocus=True, cursor="hand2",
        )  # fmt: skip
        themer.track(self, bg="field")
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Button-1>", self._on_click)
        self.bind("<FocusIn>", lambda _e: self._draw())
        self.bind("<FocusOut>", lambda _e: self._draw())
        for key in ("<Return>", "<space>", "<Down>"):
            self.bind(key, lambda _e: self.open() or "break")

    # -- content ---------------------------------------------------------------------

    def set_rows(self, rows: list[DropdownRow], selected: int | None) -> None:
        self.rows = list(rows)
        self.selected = selected
        self.close()
        self._draw()

    def set_selected(self, index: int | None) -> None:
        self.selected = index
        self._draw()

    def retheme(self) -> None:
        self.configure(bg=self.themer.p["field"])
        self._draw()
        if self._popup is not None:
            self.close()  # a list that is open while the theme changes is simply closed

    def _row_color(self, row: DropdownRow, background: str) -> str:
        return readable_on(row.color, background) if row.color else self.themer.p["text"]

    # -- the closed field --------------------------------------------------------------

    def _draw(self) -> None:
        self.delete("all")
        width, height = self.winfo_width(), self.winfo_height()
        if width < 4 or height < 4:
            return
        p, s = self.themer.p, self.scale
        active = self._popup is not None or self.focus_get() is self
        self.create_rectangle(
            0, 0, width - 1, height - 1, outline=p["accent"] if active else p["border"],
            fill=p["field"], width=1,
        )  # fmt: skip
        if self.selected is not None and 0 <= self.selected < len(self.rows):
            row = self.rows[self.selected]
            canvas_text(
                self, width - int(34 * s) if is_rtl() else int(12 * s), height // 2, text=row.text,
                anchor=side("w"), font=self.fonts.base,
                fill=self._row_color(row, p["field"]),
            )  # fmt: skip
        cx, cy, size = int(18 * s) if is_rtl() else width - int(18 * s), height // 2, int(4 * s)
        self.create_line(
            cx - size, cy - size // 2, cx, cy + size // 2, cx + size, cy - size // 2,
            fill=p["muted"], width=max(1, int(1.5 * s)),
        )  # fmt: skip

    def _on_click(self, _event: tk.Event) -> None:
        self.focus_set()
        if self._popup is not None:
            self.close()
        else:
            self.open()

    # -- the open list -------------------------------------------------------------------

    def _selectable(self, index: int) -> bool:
        return 0 <= index < len(self.rows) and self.rows[index].kind != SEPARATOR

    def next_selectable(self, start: int | None, step: int) -> int | None:
        """The next pickable row after `start` going `step` (+1/-1) rows; wraps around."""
        count = len(self.rows)
        if not count:
            return None
        index = -1 if start is None and step > 0 else (count if start is None else start)
        for _ in range(count):
            index = (index + step) % count
            if self._selectable(index):
                return index
        return None

    def open(self) -> None:
        if self._popup is not None or not self.rows:
            return
        p, s = self.themer.p, self.scale
        self.update_idletasks()
        heights = [
            int((self.SEPARATOR_HEIGHT if row.kind == SEPARATOR else self.ROW_HEIGHT) * s)
            for row in self.rows
        ]
        tops, total = [], 0
        for height in heights:
            tops.append(total)
            total += height
        self._row_tops = tops
        x, y = self.winfo_rootx(), self.winfo_rooty() + self.winfo_height() - 1
        width = max(self.winfo_width(), int(self.MIN_LIST_WIDTH * s))
        room_below = self.winfo_screenheight() - y - int(16 * s)
        room_above = self.winfo_rooty() - int(16 * s)
        limit = int(self.MAX_HEIGHT * s)
        height = min(total + 2, limit, max(room_below, room_above))
        if height > room_below and room_above > room_below:
            y = self.winfo_rooty() - height + 1

        popup = tk.Toplevel(self)
        popup.withdraw()
        popup.overrideredirect(True)
        popup.configure(bg=p["border"])
        try:
            popup.attributes("-topmost", True)
        except tk.TclError:
            pass
        scroll = tk.Canvas(popup, bg=p["surface"], bd=0, highlightthickness=0)
        scroll.configure(scrollregion=(0, 0, width, total))
        needs_bar = total + 2 > height
        if needs_bar:
            bar = ttk.Scrollbar(
                popup, orient="vertical", command=scroll.yview, style="Thin.Vertical.TScrollbar"
            )
            scroll.configure(yscrollcommand=bar.set)
            bar.pack(side="right", fill="y", padx=(0, 1), pady=1)
        scroll.pack(side="left", fill="both", expand=True, padx=1, pady=1)
        self._popup, self._list = popup, scroll
        self._open_lists.add(self)
        self._hover = self.selected if self._selectable(self.selected or 0) else None
        self._draw_rows(width)

        scroll.bind("<Motion>", self._on_motion)
        scroll.bind("<Leave>", lambda _e: self._set_hover(None))
        scroll.bind("<Button-1>", self._on_row_click)
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            scroll.bind(sequence, self._on_wheel)
        popup.bind("<Up>", lambda _e: self._move(-1))
        popup.bind("<Down>", lambda _e: self._move(1))
        popup.bind("<Return>", lambda _e: self._pick(self._hover))
        popup.bind("<Escape>", lambda _e: self.close())
        popup.bind("<ButtonPress>", self._on_outside_click, add="+")
        popup.bind("<FocusOut>", lambda _e: self.after(60, self._close_if_unfocused))
        popup.geometry(f"{width}x{height}+{x}+{y}")
        popup.deiconify()
        popup.lift()
        try:
            popup.focus_force()
            popup.grab_set()
        except tk.TclError:
            pass
        self._scroll_to(self._hover)
        self._draw()

    def _draw_rows(self, width: int) -> None:
        canvas = self._list
        if canvas is None:
            return
        p, s = self.themer.p, self.scale
        canvas.delete("all")
        self._row_items = []
        for index, row in enumerate(self.rows):
            top = self._row_tops[index]
            if row.kind == SEPARATOR:
                mid = top + int(self.SEPARATOR_HEIGHT * s) // 2
                line = canvas.create_line(int(8 * s), mid, width, mid, fill=p["border"])
                self._row_items.append((line, line))
                continue
            bottom = top + int(self.ROW_HEIGHT * s)
            rect = canvas.create_rectangle(0, top, width, bottom, outline="", fill=p["surface"])
            text = canvas_text(
                canvas, width - int(12 * s) if is_rtl() else int(12 * s), (top + bottom) // 2,
                text=row.text, anchor=side("w"),
                font=self.fonts.bold if index == self.selected else self.fonts.base,
                fill=self._row_color(row, p["surface"]),
            )  # fmt: skip
            self._row_items.append((rect, text))
        self._paint_hover()

    def _paint_hover(self) -> None:
        canvas = self._list
        if canvas is None:
            return
        p = self.themer.p
        for index, row in enumerate(self.rows):
            if row.kind == SEPARATOR:
                continue
            rect, _text = self._row_items[index]
            hovered = index == self._hover
            canvas.itemconfigure(rect, fill=p["soft_hover"] if hovered else p["surface"])

    def _row_at(self, y: int) -> int | None:
        if self._list is None:
            return None
        canvas_y = self._list.canvasy(y)
        for index, top in enumerate(self._row_tops):
            bottom = top + int(
                (self.SEPARATOR_HEIGHT if self.rows[index].kind == SEPARATOR else self.ROW_HEIGHT)
                * self.scale
            )
            if top <= canvas_y < bottom:
                return index if self._selectable(index) else None
        return None

    def _set_hover(self, index: int | None) -> None:
        if index != self._hover:
            self._hover = index
            self._paint_hover()

    def _on_motion(self, event: tk.Event) -> None:
        self._set_hover(self._row_at(event.y))

    def _on_row_click(self, event: tk.Event) -> str:
        self._pick(self._row_at(event.y))
        return "break"  # the list may be gone now: its window must not handle this click too

    def _on_wheel(self, event: tk.Event) -> None:
        if self._list is None:
            return
        if getattr(event, "num", 0) == 4:
            steps = -2
        elif getattr(event, "num", 0) == 5:
            steps = 2
        else:
            steps = -2 if event.delta > 0 else 2
        self._list.yview_scroll(steps, "units")

    def _move(self, step: int) -> None:
        target = self.next_selectable(self._hover, step)
        if target is not None:
            self._set_hover(target)
            self._scroll_to(target)

    def _scroll_to(self, index: int | None) -> None:
        canvas = self._list
        if canvas is None or index is None or not self._row_tops:
            return
        total = canvas.cget("scrollregion").split()
        full = float(total[3]) if len(total) == 4 else 0
        view = canvas.winfo_height() or 1
        if full <= view:
            return
        top = self._row_tops[index]
        bottom = top + int(self.ROW_HEIGHT * self.scale)
        first = canvas.canvasy(0)
        if top < first:
            canvas.yview_moveto(top / full)
        elif bottom > first + view:
            canvas.yview_moveto((bottom - view) / full)

    def _on_outside_click(self, event: tk.Event) -> None:
        popup = self._popup
        if popup is None:
            return
        inside = (
            popup.winfo_rootx() <= event.x_root < popup.winfo_rootx() + popup.winfo_width()
            and popup.winfo_rooty() <= event.y_root < popup.winfo_rooty() + popup.winfo_height()
        )
        if not inside:
            self.close()

    def _close_if_unfocused(self) -> None:
        popup = self._popup
        if popup is None:
            return
        try:
            if popup.focus_displayof() is None:
                self.close()
        except tk.TclError:
            self.close()

    def _pick(self, index: int | None) -> None:
        if index is None or not self._selectable(index):
            return
        self.close()
        if self.select_on_pick:
            self.set_selected(index)
        self.on_pick(index)

    def close(self) -> None:
        popup, self._popup, self._list = self._popup, None, None
        self._row_items = []
        if popup is not None:
            try:
                popup.grab_release()
            except tk.TclError:
                pass
            try:
                popup.destroy()
            except tk.TclError:
                pass
            self.focus_set()
            self._draw()


class LanguageMenu(Dropdown):
    """The language button in the header: a globe, the current language and the list."""

    HEIGHT = 32
    MIN_LIST_WIDTH = 0  # the names are short: the list is as wide as the button

    def __init__(
        self,
        parent: tk.Misc,
        themer: Themer,
        scale: float,
        fonts: Fonts,
        languages: list[tuple[str, str]],
        current: str,
        on_pick: Callable[[str], None],
    ):
        codes = [code for code, _name in languages]

        def picked(index: int) -> None:
            if codes[index] != current:
                on_pick(codes[index])

        super().__init__(parent, themer, scale, fonts, picked)
        longest = max(measure(parent, name, fonts.bold) for _code, name in languages)
        self.configure(width=longest + int(68 * scale), bg=themer.p["bg"])
        self._hovering = False
        self.bind("<Enter>", lambda _e: self._set_hovering(True))
        self.bind("<Leave>", lambda _e: self._set_hovering(False))
        self.set_rows([DropdownRow(ITEM, name) for _code, name in languages], codes.index(current))

    def retheme(self) -> None:
        super().retheme()
        self.configure(bg=self.themer.p["bg"])

    def _set_hovering(self, value: bool) -> None:
        self._hovering = value
        self._draw()

    def _draw(self) -> None:
        self.delete("all")
        width, height = self.winfo_width(), self.winfo_height()
        if width < 4 or height < 4 or self.selected is None:
            return
        p, s = self.themer.p, self.scale
        active = self._popup is not None or self.focus_get() is self
        fill = p["soft_hover" if getattr(self, "_hovering", False) else "soft"]
        self.create_polygon(
            round_rect_points(1, 1, width - 1, height - 1, int(9 * s)), smooth=True, fill=fill,
            outline=p["accent"] if active else fill,
        )  # fmt: skip

        def place(x: float) -> float:  # measured from the side the language starts on
            return width - x if is_rtl() else x

        line = max(1, round(1.3 * s))
        cx, cy, r = place(int(18 * s)), height // 2, 7.5 * s
        for half in (r, 0.45 * r):  # the globe and its meridians
            self.create_oval(cx - half, cy - r, cx + half, cy + r, outline=p["text"], width=line)
        self.create_line(cx - r, cy, cx + r, cy, fill=p["text"], width=line)
        canvas_text(
            self, place(int(32 * s)), cy, text=self.rows[self.selected].text, anchor=side("w"),
            font=self.fonts.small, fill=p["text"],
        )  # fmt: skip
        ax, size = place(width - int(15 * s)), int(4 * s)
        self.create_line(
            ax - size, cy - size // 2, ax, cy + size // 2, ax + size, cy - size // 2,
            fill=p["muted"], width=max(1, int(1.5 * s)),
        )  # fmt: skip
