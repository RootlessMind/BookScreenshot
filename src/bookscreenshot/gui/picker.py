"""Full-screen overlays for choosing what to capture: a region or a window.

The screen is grabbed first and shown frozen and dimmed, so the overlay itself is never part of
the screenshot.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from typing import TYPE_CHECKING

from PIL import Image, ImageTk

from ..i18n import tr
from ..screenshots import windows
from ..screenshots.screens import Rect
from .rtl_draw import canvas_text

if TYPE_CHECKING:  # pragma: no cover
    from .app import App

MIN_REGION = 4  # pixels: a smaller drag is treated as a slip


class Overlay(tk.Toplevel):
    """A borderless window over the whole desktop showing a frozen picture of it."""

    HINT = ""

    def __init__(
        self, app: App, frozen: Image.Image, origin: tuple[int, int], on_done: Callable[..., None]
    ):
        super().__init__(app.root)
        self.app = app
        self.frozen = frozen
        self.origin = origin
        self._on_done = on_done
        self._finished = False
        width, height = frozen.size
        self.withdraw()
        self.overrideredirect(True)
        try:
            self.attributes("-topmost", True)
        except tk.TclError:
            pass
        self.geometry(f"{width}x{height}{origin[0]:+d}{origin[1]:+d}")
        self.canvas = tk.Canvas(
            self, width=width, height=height, bd=0, highlightthickness=0, cursor="crosshair",
            bg="black",
        )  # fmt: skip
        self.canvas.pack()
        self.photo = ImageTk.PhotoImage(frozen)
        self.canvas.create_image(0, 0, anchor="nw", image=self.photo)
        self.shades = [
            self.canvas.create_rectangle(0, 0, 0, 0, fill="black", stipple="gray50", outline="")
            for _ in range(4)
        ]
        self.outline = self.canvas.create_rectangle(0, 0, 0, 0, outline=app.themer.p["accent"],
                                                    width=2, state="hidden")  # fmt: skip
        self.badge_box = self.canvas.create_rectangle(0, 0, 0, 0, fill="#1f1f1d", outline="",
                                                      state="hidden")  # fmt: skip
        self.badge = self.canvas.create_text(0, 0, text="", fill="white", anchor="nw",
                                             font=app.fonts.small, state="hidden")  # fmt: skip
        self.set_selection(None)
        if self.HINT:
            self._hint(tr(self.HINT))
        self.bind("<Escape>", lambda _e: self.cancel())
        self.canvas.bind("<Button-3>", lambda _e: self.cancel())
        self.deiconify()
        self.lift()
        try:
            self.focus_force()
            self.grab_set()
        except tk.TclError:
            pass

    # -- drawing ---------------------------------------------------------------------

    def _hint(self, text: str) -> None:
        width = self.frozen.width
        pad = 10
        box = self.canvas.create_rectangle(0, 0, 0, 0, fill="#1f1f1d", outline="")
        item = canvas_text(
            self.canvas,
            width // 2, 24, text=text, fill="white", font=self.app.fonts.base
        )
        left, top, right, bottom = self.canvas.bbox(item)
        self.canvas.coords(box, left - pad, top - 6, right + pad, bottom + 6)
        self.canvas.tag_raise(item)
        self._hint_items = (box, item)

    def set_selection(self, rect: Rect | None, label: str = "") -> None:
        """Show `rect` (canvas coordinates) undimmed with an outline; None dims everything."""
        width, height = self.frozen.size
        c = self.canvas
        if rect is None:
            boxes = [(0, 0, width, height), (0, 0, 0, 0), (0, 0, 0, 0), (0, 0, 0, 0)]
            c.itemconfigure(self.outline, state="hidden")
            c.itemconfigure(self.badge_box, state="hidden")
            c.itemconfigure(self.badge, state="hidden")
        else:
            left, top, right, bottom = (int(v) for v in rect)
            boxes = [
                (0, 0, width, top), (0, bottom, width, height),
                (0, top, left, bottom), (right, top, width, bottom),
            ]  # fmt: skip
            c.coords(self.outline, left, top, right, bottom)
            c.itemconfigure(self.outline, state="normal")
            c.tag_raise(self.outline)
            if label:
                c.itemconfigure(self.badge, text=label, state="normal")
                x0, y0, x1, y1 = c.bbox(self.badge) or (0, 0, 0, 0)
                text_w, text_h = x1 - x0, y1 - y0
                x = left
                y = top - text_h - 10 if top > text_h + 14 else top + 4
                c.coords(self.badge, x + 6, y + 3)
                c.coords(self.badge_box, x, y, x + text_w + 12, y + text_h + 6)
                c.itemconfigure(self.badge_box, state="normal")
                c.tag_raise(self.badge_box)
                c.tag_raise(self.badge)
            else:
                c.itemconfigure(self.badge_box, state="hidden")
                c.itemconfigure(self.badge, state="hidden")
        for shade, box in zip(self.shades, boxes, strict=True):
            c.coords(shade, *box)
        if getattr(self, "_hint_items", None):
            for item in self._hint_items:
                c.tag_raise(item)

    # -- finishing -------------------------------------------------------------------

    def finish(self, result: object) -> None:
        if self._finished:
            return
        self._finished = True
        try:
            self.grab_release()
        except tk.TclError:
            pass
        root, done = self.app.root, self._on_done
        self.destroy()
        root.after(120, lambda: done(result))  # let the overlay disappear first

    def cancel(self) -> None:
        self.finish(None)


class RegionPicker(Overlay):
    """Drag a rectangle; releasing the mouse takes it. Esc or right-click cancels."""

    HINT = "Drag to select an area  ·  Esc to cancel"

    def __init__(self, app, frozen, origin, on_done):
        self._start: tuple[int, int] | None = None
        super().__init__(app, frozen, origin, on_done)
        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._drag)
        self.canvas.bind("<ButtonRelease-1>", self._release)

    def _rect(self, event: tk.Event) -> Rect:
        width, height = self.frozen.size
        x = min(max(event.x, 0), width)
        y = min(max(event.y, 0), height)
        sx, sy = self._start or (x, y)
        return min(sx, x), min(sy, y), max(sx, x), max(sy, y)

    def _press(self, event: tk.Event) -> None:
        self._start = (event.x, event.y)

    def _drag(self, event: tk.Event) -> None:
        if self._start is None:
            return
        left, top, right, bottom = self._rect(event)
        self.set_selection((left, top, right, bottom), f"{right - left} × {bottom - top}")

    def _release(self, event: tk.Event) -> None:
        if self._start is None:
            return
        left, top, right, bottom = self._rect(event)
        self._start = None
        if right - left < MIN_REGION or bottom - top < MIN_REGION:
            self.set_selection(None)
            return
        ox, oy = self.origin
        self.finish((left + ox, top + oy, right + ox, bottom + oy))  # absolute screen pixels


class WindowPicker(Overlay):
    """Point at a window (it lights up) and click. Esc or right-click cancels."""

    def __init__(self, app, frozen, origin, windows_list, use_client, on_done):
        self.windows = windows_list
        self.use_client = use_client
        self.hover: windows.WindowInfo | None = None
        self.HINT = (
            tr("Click a window to capture its content  ·  Esc to cancel")
            if use_client
            else tr("Click a window to capture it  ·  Esc to cancel")
        )
        super().__init__(app, frozen, origin, on_done)
        self.canvas.configure(cursor="hand2")
        self.canvas.bind("<Motion>", self._move)
        self.canvas.bind("<ButtonPress-1>", self._click)

    def _rect_of(self, window: windows.WindowInfo) -> Rect:
        return window.client if self.use_client else window.frame

    def _move(self, event: tk.Event) -> None:
        ox, oy = self.origin
        window = windows.window_at(self.windows, event.x + ox, event.y + oy)
        if window is self.hover:
            return
        self.hover = window
        if window is None:
            self.set_selection(None)
            return
        left, top, right, bottom = self._rect_of(window)
        width, height = self.frozen.size
        local = (
            max(0, left - ox), max(0, top - oy), min(width, right - ox), min(height, bottom - oy),
        )  # fmt: skip
        title = window.title if len(window.title) <= 48 else window.title[:47] + "…"
        self.set_selection(local, f"{title}  ·  {right - left} × {bottom - top}")

    def _click(self, event: tk.Event) -> None:
        self._move(event)
        if self.hover is not None:
            self.finish(self.hover)
