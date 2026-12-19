"""A color picker built into BookScreenshot (no operating-system dialog)."""

from __future__ import annotations

import colorsys
import tkinter as tk
from collections.abc import Callable
from tkinter import ttk
from typing import TYPE_CHECKING

from PIL import Image, ImageTk

from ..i18n import tr
from .widgets import PillButton, bring_to_front, set_dark_titlebar

if TYPE_CHECKING:  # pragma: no cover
    from .app import App

SWATCHES = (
    "#000000", "#404040", "#808080", "#bfbfbf", "#ffffff",
    "#c0392b", "#e67e22", "#f1c40f", "#27ae60", "#16a085",
    "#2980b9", "#4a58d4", "#8e44ad", "#d35400", "#7f8c8d",
)  # fmt: skip


def hex_to_hsv(color: str) -> tuple[float, float, float]:
    red, green, blue = (int(color[i : i + 2], 16) / 255 for i in (1, 3, 5))
    return colorsys.rgb_to_hsv(red, green, blue)


def hsv_to_hex(hue: float, saturation: float, value: float) -> str:
    red, green, blue = colorsys.hsv_to_rgb(hue, saturation, value)
    return f"#{round(red * 255):02x}{round(green * 255):02x}{round(blue * 255):02x}"


def parse_hex(text: str) -> str | None:
    """'#RRGGBB', 'RRGGBB' or '#RGB' -> '#rrggbb' (None if invalid)."""
    value = text.strip().lstrip("#").lower()
    if len(value) == 3 and all(c in "0123456789abcdef" for c in value):
        value = "".join(c * 2 for c in value)
    if len(value) == 6 and all(c in "0123456789abcdef" for c in value):
        return "#" + value
    return None


class ColorPicker(tk.Toplevel):
    """Saturation/brightness square, hue bar, hex field and a few quick swatches."""

    SIZE = 200

    def __init__(
        self, app: App, color: str, on_pick: Callable[[str], None],
        parent: tk.Misc | None = None,
    ):  # fmt: skip
        host = parent.winfo_toplevel() if parent is not None else app.root
        super().__init__(host)
        self.app = app
        self.on_pick = on_pick
        s = app.scale
        self.size = int(self.SIZE * s)
        self.hue, self.sat, self.val = hex_to_hsv(parse_hex(color) or "#808080")
        self._square_photo: ImageTk.PhotoImage | None = None
        self._hue_photo: ImageTk.PhotoImage | None = None
        self._updating = False
        self.title(tr("Color"))
        self.transient(host)
        self.resizable(False, False)
        self.configure(bg=app.themer.p["bg"])
        app.themer.track(self, bg="bg")

        body = app._frame(self, bg="bg")
        body.pack(padx=int(22 * s), pady=int(18 * s))
        top = app._frame(body, bg="bg")
        top.pack()
        self.square = tk.Canvas(
            top, width=self.size, height=self.size, highlightthickness=1, bd=0, cursor="crosshair"
        )  # fmt: skip
        app.themer.track(self.square, highlightbackground="border", bg="bg")
        self.square.pack(side="left")
        self.bar = tk.Canvas(
            top, width=int(24 * s), height=self.size, highlightthickness=1, bd=0,
            cursor="sb_v_double_arrow",
        )  # fmt: skip
        app.themer.track(self.bar, highlightbackground="border", bg="bg")
        self.bar.pack(side="left", padx=(int(12 * s), 0))
        for widget, handler in ((self.square, self._on_square), (self.bar, self._on_bar)):
            widget.bind("<ButtonPress-1>", handler)
            widget.bind("<B1-Motion>", handler)

        row = app._frame(body, bg="bg")
        row.pack(fill="x", pady=(int(14 * s), 0))
        self.swatch = tk.Canvas(
            row, width=int(34 * s), height=int(34 * s), highlightthickness=1, bd=0
        )
        app.themer.track(self.swatch, highlightbackground="border")
        self.swatch.pack(side="left")
        self.hex_var = tk.StringVar()
        entry = ttk.Entry(
            row, textvariable=self.hex_var, width=10, style="Field.TEntry", font=app.fonts.base
        )
        entry.pack(side="left", padx=(10, 0))
        entry.bind("<KeyRelease>", self._on_hex)
        entry.bind("<Return>", lambda _e: self._ok())

        grid = app._frame(body, bg="bg")
        grid.pack(fill="x", pady=(int(12 * s), 0))
        for index, color_hex in enumerate(SWATCHES):
            chip = tk.Canvas(
                grid,
                width=int(24 * s),
                height=int(24 * s),
                highlightthickness=1,
                bd=0,
                cursor="hand2",
            )
            app.themer.track(chip, highlightbackground="border")
            chip.configure(bg=color_hex)
            chip.grid(row=index // 8, column=index % 8, padx=2, pady=2)
            chip.bind("<ButtonPress-1>", lambda _e, c=color_hex: self._set_hex(c))

        self._chip_area = app._frame(body, bg="bg")
        self._chip_area.pack(fill="x")
        tools = app._frame(body, bg="bg")
        tools.pack(fill="x", pady=(int(12 * s), 0))
        PillButton(
            tools, app.themer, s, tr("Pick from screen"), self._eyedrop, font=app.fonts.small,
            parent_bg="bg", height=30,
        ).pack(side="left")  # fmt: skip
        PillButton(
            tools, app.themer, s, tr("Save this color"), self._save_current, font=app.fonts.small,
            parent_bg="bg", height=30,
        ).pack(side="left", padx=(8, 0))  # fmt: skip

        buttons = app._frame(body, bg="bg")
        buttons.pack(fill="x", pady=(int(16 * s), 0))
        PillButton(
            buttons, app.themer, s, tr("Use color"), self._ok, kind="primary", font=app.fonts.bold,
            parent_bg="bg", min_width=100,
        ).pack(side="right")  # fmt: skip
        PillButton(
            buttons, app.themer, s, tr("Cancel"), self.destroy, font=app.fonts.base, parent_bg="bg",
        ).pack(side="right", padx=(0, 8))  # fmt: skip

        self.bind("<Escape>", lambda _e: self.destroy())
        self._draw_hue_bar()
        self._refresh()
        self._rebuild_chips()
        self.update_idletasks()
        root = host
        x = root.winfo_rootx() + max(0, (root.winfo_width() - self.winfo_reqwidth()) // 2)
        y = root.winfo_rooty() + max(0, (root.winfo_height() - self.winfo_reqheight()) // 3)
        self.geometry(f"+{x}+{y}")
        set_dark_titlebar(self, app.is_dark)
        bring_to_front(self)

    # -- drawing -----------------------------------------------------------------

    def _draw_hue_bar(self) -> None:
        size = self.size
        image = Image.new("RGB", (1, size))
        image.putdata([_rgb(colorsys.hsv_to_rgb(1 - y / (size - 1), 1, 1)) for y in range(size)])
        self._hue_photo = ImageTk.PhotoImage(image.resize((int(24 * self.app.scale), size)))
        self.bar.create_image(0, 0, anchor="nw", image=self._hue_photo)

    def _draw_square(self) -> None:
        steps = 64  # computed small, scaled up: smooth enough and fast to redraw
        image = Image.new("RGB", (steps, steps))
        image.putdata(
            [
                _rgb(colorsys.hsv_to_rgb(self.hue, x / (steps - 1), 1 - y / (steps - 1)))
                for y in range(steps)
                for x in range(steps)
            ]
        )
        self._square_photo = ImageTk.PhotoImage(
            image.resize((self.size, self.size), Image.Resampling.BILINEAR)
        )
        self.square.delete("all")
        self.square.create_image(0, 0, anchor="nw", image=self._square_photo)
        x, y = self.sat * (self.size - 1), (1 - self.val) * (self.size - 1)
        r = max(5, int(5 * self.app.scale))
        self.square.create_oval(x - r, y - r, x + r, y + r, outline="#ffffff", width=2)
        self.square.create_oval(x - r - 1, y - r - 1, x + r + 1, y + r + 1, outline="#000000")

    def _refresh(self, from_hex: bool = False) -> None:
        color = hsv_to_hex(self.hue, self.sat, self.val)
        self._draw_square()
        self.bar.delete("marker")
        y = (1 - self.hue) * (self.size - 1)
        self.bar.create_rectangle(
            0, y - 2, int(24 * self.app.scale), y + 2, outline="#ffffff", width=2, tags="marker"
        )
        self.swatch.configure(bg=color)
        if not from_hex:
            self.hex_var.set(color)

    # -- input -------------------------------------------------------------------

    def _on_square(self, event: tk.Event) -> None:
        self.sat = max(0.0, min(1.0, event.x / (self.size - 1)))
        self.val = max(0.0, min(1.0, 1 - event.y / (self.size - 1)))
        self._refresh()

    def _on_bar(self, event: tk.Event) -> None:
        self.hue = max(0.0, min(1.0, 1 - event.y / (self.size - 1)))
        self._refresh()

    def _on_hex(self, _event: tk.Event) -> None:
        color = parse_hex(self.hex_var.get())
        if color:
            self.hue, self.sat, self.val = hex_to_hsv(color)
            self._refresh(from_hex=True)

    def _set_hex(self, color: str) -> None:
        self.hue, self.sat, self.val = hex_to_hsv(color)
        self._refresh()

    def _current_hex(self) -> str:
        return parse_hex(self.hex_var.get()) or hsv_to_hex(self.hue, self.sat, self.val)

    def _ok(self) -> None:
        color = self._current_hex()
        self.app.remember_color(color)
        self.on_pick(color)
        self.destroy()

    # -- recent and saved colors ---------------------------------------------------

    def _chip_row(self, title: str, colors: list[str], removable: bool) -> None:
        app, s = self.app, self.app.scale
        app._label(self._chip_area, title, role="muted", bg="bg", font=app.fonts.small).pack(
            anchor="w", pady=(int(10 * s), 0)
        )  # fmt: skip
        row = app._frame(self._chip_area, bg="bg")
        row.pack(fill="x", pady=(3, 0))
        if not colors:
            app._label(
                row, tr("none yet") if removable else tr("none yet: colors you use appear here"),
                role="muted", bg="bg", font=app.fonts.small,
            ).pack(anchor="w")  # fmt: skip
        for index, color_hex in enumerate(colors):
            chip = tk.Canvas(
                row, width=int(22 * s), height=int(22 * s), highlightthickness=1, bd=0,
                cursor="hand2", bg=color_hex,
            )  # fmt: skip
            app.themer.track(chip, highlightbackground="border")
            chip.grid(row=index // 10, column=index % 10, padx=2, pady=2)
            chip.bind("<ButtonPress-1>", lambda _e, c=color_hex: self._set_hex(c))
            if removable:  # right-click removes a saved color
                chip.bind("<ButtonPress-3>", lambda _e, c=color_hex: self._forget(c))

    def _rebuild_chips(self) -> None:
        for child in self._chip_area.winfo_children():
            child.destroy()
        self._chip_row(tr("Recent colors"), self.app.colors["recent"], removable=False)
        self._chip_row(
            tr("Saved colors (right-click one to remove it)"), self.app.colors["saved"], True
        )

    def _save_current(self) -> None:
        self.app.save_color(self._current_hex())
        self._rebuild_chips()

    def _forget(self, color: str) -> None:
        self.app.forget_color(color)
        self._rebuild_chips()

    # -- eyedropper -------------------------------------------------------------------

    def _eyedrop(self) -> None:
        self.withdraw()
        self.after(250, self._start_eyedrop)  # let this window disappear from the screenshot

    def _end_eyedrop(self, color: str | None) -> None:
        overlay = getattr(self, "_overlay", None)
        if overlay is not None:
            overlay.destroy()
            self._overlay = None
        self.deiconify()
        bring_to_front(self)
        if color:
            self._set_hex(color)

    def _start_eyedrop(self) -> None:
        try:
            shot = self.app.grab_screen().convert("RGB")
        except Exception:
            self._end_eyedrop(None)
            return
        overlay = tk.Toplevel(self.app.root)
        self._overlay = overlay
        overlay.overrideredirect(True)
        overlay.attributes("-topmost", True)
        width, height = overlay.winfo_screenwidth(), overlay.winfo_screenheight()
        overlay.geometry(f"{width}x{height}+0+0")
        canvas = tk.Canvas(overlay, width=width, height=height, highlightthickness=0, bd=0,
                           cursor="crosshair")  # fmt: skip
        canvas.pack()
        photo = ImageTk.PhotoImage(
            shot.resize((width, height)) if shot.size != (width, height) else shot
        )
        canvas.create_image(0, 0, anchor="nw", image=photo)
        canvas.image = photo  # keep a reference

        def pixel(event: tk.Event) -> str:
            x = max(0, min(shot.width - 1, int(event.x * shot.width / width)))
            y = max(0, min(shot.height - 1, int(event.y * shot.height / height)))
            return "#{:02x}{:02x}{:02x}".format(*shot.getpixel((x, y)))

        def move(event: tk.Event) -> None:
            color = pixel(event)
            canvas.delete("hint")
            x, y = event.x + 18, event.y + 18
            if x > width - 130:
                x = event.x - 130
            if y > height - 40:
                y = event.y - 40
            canvas.create_rectangle(
                x, y, x + 112, y + 28, fill="#202020", outline="#ffffff", tags="hint"
            )
            canvas.create_rectangle(
                x + 4, y + 4, x + 24, y + 24, fill=color, outline="#ffffff", tags="hint"
            )
            canvas.create_text(x + 32, y + 14, text=color, anchor="w", fill="#ffffff", tags="hint")

        canvas.bind("<Motion>", move)
        canvas.bind("<ButtonPress-1>", lambda e: self._end_eyedrop(pixel(e)))
        canvas.bind("<ButtonPress-3>", lambda _e: self._end_eyedrop(None))
        overlay.bind("<Escape>", lambda _e: self._end_eyedrop(None))
        overlay.focus_force()
        canvas.focus_set()


def _rgb(triple: tuple[float, float, float]) -> tuple[int, int, int]:
    return round(triple[0] * 255), round(triple[1] * 255), round(triple[2] * 255)
