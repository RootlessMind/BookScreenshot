"""While Customize is open, the window's own buttons, switches and boxes do nothing.

Only the Customize controls (the bar and the strips) and scrolling keep working, so that nothing
is pressed or changed by accident. A locked widget gets the `LOCK` bind tag, which swallows clicks
and typing, and loses its class tag, so that a list or number box ignores the mouse wheel.
"""

from __future__ import annotations

import tkinter as tk

from .free_move import TAG

LOCK = "EditLock"
BLOCKED = (
    "<ButtonPress>", "<ButtonRelease>", "<Double-Button-1>", "<Triple-Button-1>",
    "<B1-Motion>", "<KeyPress>", "<KeyRelease>",
)  # fmt: skip
WHEEL = ("<MouseWheel>", "<Button-4>", "<Button-5>", "<ButtonRelease-4>", "<ButtonRelease-5>")


class EditLock:
    def __init__(self, root: tk.Misc):
        self.root = root
        self.saved: dict[str, tuple] = {}  # path: (widget, its bind tags, its cursor)
        for event in BLOCKED:
            root.bind_class(LOCK, event, lambda _e: "break")
        for event in WHEEL:  # let through: it scrolls the page
            root.bind_class(LOCK, event, lambda _e: None)

    def lock(self, *keep: tk.Misc) -> None:
        """Lock the window except the widgets in `keep` and anything marked `is_control`."""
        self.root.focus_set()  # a box that had the keyboard loses it
        self._walk(self.root, keep)

    def _walk(self, widget: tk.Misc, keep: tuple) -> None:
        for child in widget.winfo_children():
            if child in keep or getattr(child, "is_control", False):
                continue
            if isinstance(child, (tk.Toplevel, tk.Scrollbar)) or child.winfo_class() in (
                "Scrollbar", "TScrollbar",
            ):  # fmt: skip
                continue
            self._lock_one(child)
            self._walk(child, keep)

    def _lock_one(self, widget: tk.Misc) -> None:
        path = str(widget)
        tags = widget.bindtags()
        if LOCK in tags:
            return
        if path not in self.saved or self.saved[path][0] is not widget:
            try:
                cursor = str(widget.cget("cursor"))
            except tk.TclError:
                cursor = None
            plain = tuple(t for t in tags if t != TAG)
            self.saved[path] = (widget, plain, cursor)
        drag = (TAG,) if TAG in tags else ()  # a piece being arranged still drags
        widget.bindtags((*drag, LOCK, path, "all"))
        if not drag and self.saved[path][2] is not None:
            widget.configure(cursor="arrow")

    def unlock(self) -> None:
        for widget, tags, cursor in self.saved.values():
            if not widget.winfo_exists():
                continue
            widget.bindtags(tags)
            if cursor is not None:
                widget.configure(cursor=cursor)
        self.saved.clear()
