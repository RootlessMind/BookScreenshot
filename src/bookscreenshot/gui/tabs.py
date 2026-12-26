"""The row of tabs under the title: Capture, Watermarks, Images → PDF, Sessions, Settings."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable

from .rtl_draw import UiLabel
from .widgets import Fonts, Themer


class TabBar(tk.Frame):
    """Plain text tabs with an underline under the active one (own code, no ttk.Notebook)."""

    def __init__(
        self,
        parent: tk.Misc,
        themer: Themer,
        scale: float,
        fonts: Fonts,
        items: list[tuple[str, str]],
        on_select: Callable[[str], None],
        piece: Callable | None = None,  # makes a tab draggable
    ):
        super().__init__(parent, bd=0, highlightthickness=0)
        self.themer = themer
        self.on_select = on_select
        self.active = items[0][0] if items else ""
        self.locked_to: str | None = None  # while set, only that tab can be used
        self._labels: dict[str, tk.Label] = {}
        self._lines: dict[str, tk.Frame] = {}
        self._cells: dict[str, tk.Frame] = {}
        self._hover: str | None = None
        themer.track(self, bg="bg")
        row = tk.Frame(self, bd=0, highlightthickness=0)
        themer.track(row, bg="bg")
        row.pack(fill="x")
        self._row = row
        self._place = {"side": "left", "padx": (0, int(6 * scale))}
        self._holders: dict[str, tk.Misc] = {}
        for key, text in items:
            holder = tk.Frame(row, bd=0, highlightthickness=0) if piece else None
            cell = tk.Frame(
                parent if piece else row, bd=0, highlightthickness=0, cursor="hand2"
            )  # fmt: skip
            themer.track(cell, bg="bg")
            if holder is not None:
                themer.track(holder, bg="bg")
                holder.pack(side="left", padx=(0, int(6 * scale)))
                piece(f"header.tab.{key}", cell, holder)
            else:
                cell.pack(side="left", padx=(0, int(6 * scale)))
            self._holders[key] = holder or cell
            label = UiLabel(
                cell, text=text, font=fonts.base, bd=0,
                padx=int(14 * scale), pady=int(7 * scale),
            )  # fmt: skip
            themer.track(label, bg="bg")
            label.pack()
            line = tk.Frame(cell, height=max(2, int(2 * scale)), bd=0, highlightthickness=0)
            line.pack(fill="x")
            for widget in (cell, label):
                widget.bind("<Button-1>", lambda _e, k=key: self._click(k))
                widget.bind("<Enter>", lambda _e, k=key: self._set_hover(k))
                widget.bind("<Leave>", lambda _e: self._set_hover(None))
            self._cells[key], self._labels[key], self._lines[key] = cell, label, line
        self.rule = tk.Frame(self, height=1, bd=0, highlightthickness=0)
        self.rule.pack(fill="x")
        themer.hook(lambda _palette: self.repaint())
        self.repaint()

    # -- state ---------------------------------------------------------------------

    def set_active(self, key: str) -> None:
        self.active = key
        self.repaint()

    def show_only(self, keys: list[str]) -> None:
        """Show these tabs, in their usual order (`keys` is already in that order)."""
        packed = self._row.pack_slaves()
        if packed:  # the side and spacing as they are now, mirrored for right-to-left
            info = packed[0].pack_info()
            self._place = {"side": info["side"], "padx": info["padx"]}
        for cell in packed:
            cell.pack_forget()
        for key in keys:
            self._holders[key].pack(**self._place)

    def set_label(self, key: str, text: str) -> None:
        if key in self._labels:
            self._labels[key].configure(text=text)

    def lock_to(self, key: str | None) -> None:
        """Only `key` stays usable (e.g. while a capture runs); None unlocks everything."""
        self.locked_to = key
        self.repaint()

    def is_usable(self, key: str) -> bool:
        return self.locked_to is None or key == self.locked_to

    def _click(self, key: str) -> None:
        if self.is_usable(key) and key != self.active:
            self.on_select(key)

    def _set_hover(self, key: str | None) -> None:
        self._hover = key
        self.repaint()

    def repaint(self) -> None:
        p = self.themer.p
        try:
            for key, label in self._labels.items():
                if not self.is_usable(key):
                    color, cursor = p["border"], "arrow"
                elif key == self.active or key == self._hover:
                    color, cursor = p["text"], "hand2"
                else:
                    color, cursor = p["muted"], "hand2"
                label.configure(fg=color, bg=p["bg"])
                self._cells[key].configure(cursor=cursor)
                self._lines[key].configure(bg=p["accent"] if key == self.active else p["bg"])
            self.rule.configure(bg=p["border"])
        except tk.TclError:
            pass
