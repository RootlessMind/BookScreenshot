"""Crop / click-point editor.

The reader is shown as a frozen snapshot of the screen, so nothing has to be drawn
on top of the real desktop. The crop rectangle can be dragged, resized from any
edge or corner, drawn anew, nudged with the arrow keys or typed in as numbers.
The "next page" and "activate" points work the same way.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import ttk
from typing import TYPE_CHECKING, Any

from PIL import Image, ImageTk

from ..i18n import mirror, tr
from . import geometry as geo
from .colorpicker import ColorPicker
from .inputs import normalize_hex, reader_color
from .rtl_draw import UiLabel, canvas_text, measure
from .rtl_text import RtlEntry
from .widgets import (
    Card,
    PillButton,
    ScrollFrame,
    Segmented,
    bring_to_front,
    digits_only,
    has_focus,
    set_dark_titlebar,
)

if TYPE_CHECKING:  # pragma: no cover
    from .app import App

DIM_STRENGTH = 0.42
FIELD_NAMES = (
    "left", "top", "right", "bottom", "turn_x", "turn_y", "activate_x", "activate_y",
)  # fmt: skip


class CropEditor(tk.Toplevel):
    def __init__(
        self,
        app: App,
        profile: dict[str, Any],
        screen_size: tuple[int, int],
        snapshot: Image.Image | None,
        title: str,
        on_save: Callable[[dict[str, Any]], str | None],
        name_editable: bool = True,
    ):
        super().__init__(app.root)
        self.app = app
        self.themer = app.themer
        self.fonts = app.fonts
        self.scale = app.scale
        self.on_save = on_save
        self.W, self.H = screen_size
        self.snapshot = snapshot
        self.name_editable = name_editable
        p = self.themer.p

        self.title(title)
        self.configure(bg=p["bg"])
        self.themer.track(self, bg="bg")
        self.transient(app.root)
        self.minsize(int(900 * self.scale), int(560 * self.scale))
        width = min(int(1220 * self.scale), self.winfo_screenwidth() - 60)
        height = min(int(780 * self.scale), self.winfo_screenheight() - 110)
        x = max(0, (self.winfo_screenwidth() - width) // 2)
        y = max(0, (self.winfo_screenheight() - height) // 2 - 20)
        self.geometry(f"{width}x{height}+{x}+{y}")
        self.protocol("WM_DELETE_WINDOW", self._cancel)

        # ---- state --------------------------------------------------------
        self.crop: geo.Rect = geo.clamp_rect(tuple(profile["crop"]), self.W, self.H)  # type: ignore[arg-type]
        self.turn: geo.Point = geo.clamp_point(tuple(profile["turn"]), self.W, self.H)  # type: ignore[arg-type]
        self.activate: geo.Point = geo.clamp_point(tuple(profile["activate"]), self.W, self.H)  # type: ignore[arg-type]
        self.initial = (self.crop, self.turn, self.activate)
        self.tool = "crop"
        self._drag: dict[str, Any] | None = None
        self._hover: str | None = None
        self._updating = False
        self._redraw_pending = False
        self._transform = geo.ZoomTransform(self.W, self.H, 100, 100)
        self.zoom = 1.0
        self.zoom_center: tuple[float, float] | None = None
        self._base_origin = (0, 0)
        self._rgb: Image.Image | None = None  # the snapshot converted once, reused while zooming
        self._pan: tuple[float, float] | None = None
        self._base: Image.Image | None = None
        self._dim: Image.Image | None = None
        self._photo: ImageTk.PhotoImage | None = None
        self._pill_text: str | None = None

        self._build(profile)
        self.bind("<Escape>", self._on_escape)
        self.after(10, lambda: set_dark_titlebar(self, self.app.is_dark))  # later changes: App
        self.themer.hook(self._on_theme)
        self._sync_fields()
        self.canvas.focus_set()
        mirror(self)
        self._fit_panel()

    # ------------------------------------------------------------------ layout

    def _fit_panel(self) -> None:
        """Widen the side panel to its contents: a fixed width cut them off."""
        panel, scroller, buttons = self._panel
        self.update_idletasks()
        need = max(scroller.inner.winfo_reqwidth(), buttons.winfo_reqwidth())
        panel.configure(width=max(int(318 * self.scale), need + int(20 * self.scale)))

    def _label(self, parent: tk.Misc, text: str, muted: bool = True, font: Any = None) -> tk.Label:
        label = UiLabel(parent, text=text, font=font or self.fonts.small, anchor="w")
        self.themer.track(label, bg="surface", fg="muted" if muted else "text")
        return label

    def _build(self, profile: dict[str, Any]) -> None:
        s = self.scale
        outer = tk.Frame(self)
        self.themer.track(outer, bg="bg")
        outer.pack(fill="both", expand=True, padx=int(20 * s), pady=int(18 * s))
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(0, weight=1)

        # -- left: toolbar + canvas + hint
        left = tk.Frame(outer)
        self.themer.track(left, bg="bg")
        left.grid(row=0, column=0, sticky="nsew", padx=(0, int(18 * s)))
        left.rowconfigure(1, weight=1)
        left.columnconfigure(0, weight=1)

        bar = tk.Frame(left)
        self.themer.track(bar, bg="bg")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, int(10 * s)))
        self.tool_switch = Segmented(
            bar, self.themer, s,
            [(
                "crop", tr("Crop area")
            ), ("turn", tr("Next-page button")), ("activate", tr("Activation point"))],  # fmt: skip
            "crop", self._set_tool, self.fonts.small, parent_bg="bg",
        )  # fmt: skip
        self.tool_switch.pack(side="left")
        self.retake_button = PillButton(
            bar, self.themer, s, tr("Retake snapshot"), self._retake, font=self.fonts.small,
            parent_bg="bg", height=32,
        )  # fmt: skip
        self.retake_button.pack(side="right")
        zoom_group = tk.Frame(bar)
        self.themer.track(zoom_group, bg="bg")
        zoom_group.pack(side="right", padx=(0, int(10 * s)))
        for text, command in ((tr("Fit"), self._zoom_fit), ("+", lambda: self._zoom_step(1.4)),
                              ("−", lambda: self._zoom_step(1 / 1.4))):  # fmt: skip
            PillButton(
                zoom_group, self.themer, s, text, command, font=self.fonts.small, parent_bg="bg",
                height=32, min_width=34,
            ).pack(side="right", padx=(4, 0))  # fmt: skip
        self.zoom_label = UiLabel(zoom_group, text="100%", font=self.fonts.small, width=6)
        self.themer.track(self.zoom_label, bg="bg", fg="muted")
        self.zoom_label.pack(side="right")

        self.canvas = tk.Canvas(left, highlightthickness=0, bd=0, takefocus=True)
        self.themer.track(self.canvas, bg="bg")
        self.canvas.grid(row=1, column=0, sticky="nsew")
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_motion)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.canvas.bind("<Motion>", self._on_hover)
        self.canvas.bind("<Leave>", lambda _e: self._set_hover(None))
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.canvas.bind(sequence, self._on_wheel)
        for button in ("2", "3"):  # middle or right button drags the picture
            self.canvas.bind(f"<ButtonPress-{button}>", self._pan_start)
            self.canvas.bind(f"<B{button}-Motion>", self._pan_move)
            self.canvas.bind(f"<ButtonRelease-{button}>", self._pan_end)
        for key in ("plus", "equal", "KP_Add"):
            self.canvas.bind(f"<{key}>", lambda _e: self._zoom_step(1.4))
        for key in ("minus", "KP_Subtract"):
            self.canvas.bind(f"<{key}>", lambda _e: self._zoom_step(1 / 1.4))
        self.canvas.bind("<Key-0>", lambda _e: self._zoom_fit())
        for key, dx, dy in (("Left", -1, 0), ("Right", 1, 0), ("Up", 0, -1), ("Down", 0, 1)):
            self.canvas.bind(f"<{key}>", lambda _e, a=dx, b=dy: self._nudge(a, b, 1))
            self.canvas.bind(f"<Shift-{key}>", lambda _e, a=dx, b=dy: self._nudge(a, b, 10))

        hint = UiLabel(
            left,
            text=(
                tr("Drag to draw or adjust the crop · wheel or +/− to zoom · right-drag to move "
                "around · ← ↑ → ↓ nudge 1 px (Shift: 10 px)")
            ),
            font=self.fonts.small, anchor="w",
        )  # fmt: skip
        self.themer.track(hint, bg="bg", fg="muted")
        hint.grid(row=2, column=0, sticky="ew", pady=(int(10 * s), 0))

        # -- right: fields + buttons
        right = tk.Frame(outer, width=int(318 * s))
        self.themer.track(right, bg="bg")
        right.grid(row=0, column=1, sticky="ns")
        right.grid_propagate(False)
        right.rowconfigure(0, weight=1)
        right.columnconfigure(0, weight=1)

        scroller = ScrollFrame(right, self.themer)
        scroller.grid(row=0, column=0, sticky="nsew")
        card = Card(scroller.inner, self.themer, s, pad=16)
        card.pack(fill="x", padx=(0, int(2 * s)))
        body = card.body
        body.columnconfigure(0, weight=1, uniform="f")
        body.columnconfigure(1, weight=1, uniform="f")

        self.name_var = tk.StringVar(value=str(profile.get("name", "")))
        self.reader_var = tk.StringVar(value=str(profile.get("reader", "Custom")))
        self.delay_var = tk.StringVar(value=str(int(profile.get("delay_ms", 300))))
        row = 0
        self._label(body, tr("Profile name")).grid(row=row, column=0, columnspan=2, sticky="w")
        name_entry = RtlEntry(body, self.app, self.name_var)  # Persian names are fine
        name_entry.grid(row=row + 1, column=0, columnspan=2, sticky="ew", pady=(2, 10))
        if not self.name_editable:
            name_entry.set_enabled(False)
        self._label(body, tr("Reader application")).grid(
            row=row + 2, column=0, columnspan=2, sticky="w"
        )
        ttk.Entry(
            body, textvariable=self.reader_var, style="Field.TEntry", font=self.fonts.base
        ).grid(row=row + 3, column=0, columnspan=2, sticky="ew", pady=(2, 10))

        # Color of this profile in the profile list (empty = the reader app's own color).
        self.color_value = normalize_hex(profile.get("color")) or ""
        self._label(body, tr("Profile color")).grid(row=row + 4, column=0, columnspan=2, sticky="w")
        holder = tk.Frame(body)
        self.themer.track(holder, bg="surface")
        holder.grid(row=row + 5, column=0, columnspan=2, sticky="ew", pady=(2, 14))
        size = int(26 * s)
        self.color_swatch = tk.Canvas(
            holder, width=size, height=size, highlightthickness=1, bd=0, cursor="hand2"
        )
        self.themer.track(self.color_swatch, highlightbackground="border")
        self.color_swatch.pack(side="left")
        self.color_swatch.bind("<Button-1>", lambda _e: self._pick_color())
        self.color_text = self._label(holder, "")
        self.color_text.pack(side="left", padx=(int(10 * s), 0))
        PillButton(
            holder, self.themer, s, tr("Default"), self._reset_color,
            font=self.fonts.small, height=26, parent_bg="surface",
        ).pack(side="right")  # fmt: skip
        self.reader_var.trace_add("write", lambda *_a: self._show_color())
        self._show_color()
        row = 6

        self.vars: dict[str, tk.StringVar] = {n: tk.StringVar() for n in FIELD_NAMES}
        self.spins: dict[str, ttk.Spinbox] = {}

        def add_pair(r: int, first: tuple[str, str], second: tuple[str, str]) -> None:
            for column, (key, text) in enumerate((first, second)):
                cell = tk.Frame(body)
                self.themer.track(cell, bg="surface")
                cell.grid(
                    row=r, column=column, sticky="ew",
                    padx=(0, int(6 * s)) if column == 0 else (int(6 * s), 0), pady=(0, 8),
                )  # fmt: skip
                self._label(cell, text).pack(anchor="w")
                limit = self.W if key in ("left", "right", "turn_x", "activate_x") else self.H
                spin = ttk.Spinbox(
                    cell,
                    from_=0,
                    to=limit,
                    textvariable=self.vars[key],
                    style="Field.TSpinbox",
                    width=7,
                    validate="key",
                    validatecommand=digits_only(self),
                    font=self.fonts.base,
                )
                spin.pack(fill="x", pady=(2, 0))
                spin.bind("<FocusOut>", lambda _e: self._sync_fields())
                spin.bind("<Return>", lambda _e: self._sync_fields())
                self.spins[key] = spin
                self.vars[key].trace_add("write", lambda *_a, k=key: self._on_field(k))

        def section(r: int, text: str) -> int:
            title = self._label(body, text, muted=False, font=self.fonts.bold)
            title.grid(row=r, column=0, columnspan=2, sticky="w", pady=(4, 6))
            return r + 1

        row = section(row, tr("Crop area"))
        add_pair(row, ("left", tr("Left")), ("top", tr("Top")))
        add_pair(row + 1, ("right", tr("Right")), ("bottom", tr("Bottom")))
        self.size_label = self._label(body, "")
        self.size_label.grid(row=row + 2, column=0, columnspan=2, sticky="w", pady=(0, 10))
        row += 3
        row = section(row, tr("Next-page button"))
        add_pair(row, ("turn_x", "X"), ("turn_y", "Y"))
        row = section(row + 1, tr("Activation point"))
        add_pair(row, ("activate_x", "X"), ("activate_y", "Y"))
        self._label(body, tr("Clicked to bring the reader to the front.")).grid(
            row=row + 1, column=0, columnspan=2, sticky="w", pady=(0, 10)
        )
        row += 2
        self._label(
            body, tr("Page-turn delay (ms)")
        ).grid(row=row, column=0, columnspan=2, sticky="w")  # fmt: skip
        delay = ttk.Spinbox(
            body, from_=0, to=60000, increment=50, textvariable=self.delay_var,
            style="Field.TSpinbox", width=8, validate="key", validatecommand=digits_only(self),
            font=self.fonts.base,
        )  # fmt: skip
        delay.grid(row=row + 1, column=0, columnspan=2, sticky="ew", pady=(2, 0))

        self.error_label = UiLabel(
            right, text="", font=self.fonts.small, anchor="w", justify="left",
            wraplength=int(300 * s),
        )  # fmt: skip
        self.themer.track(self.error_label, bg="bg", fg="danger")
        self.error_label.grid(row=1, column=0, sticky="ew", pady=(8, 0))

        buttons = tk.Frame(right)
        self._panel = (right, scroller, buttons)
        self.themer.track(buttons, bg="bg")
        buttons.grid(row=2, column=0, sticky="ew", pady=(10, 0))
        PillButton(
            buttons, self.themer, s, tr("Save"), self._save, kind="primary", font=self.fonts.bold,
            parent_bg="bg", min_width=96,
        ).pack(side="right")  # fmt: skip
        PillButton(
            buttons, self.themer, s, tr(
                "Cancel"
            ), self._cancel, font=self.fonts.base, parent_bg="bg",  # fmt: skip
        ).pack(side="right", padx=(0, 8))  # fmt: skip
        PillButton(
            buttons, self.themer, s, tr("Reset"), self._reset, font=self.fonts.base, parent_bg="bg",
        ).pack(side="left")  # fmt: skip

    # ------------------------------------------------------------- field sync

    def _field_values(self) -> dict[str, int | None]:
        out: dict[str, int | None] = {}
        for key, var in self.vars.items():
            text = var.get().strip()
            out[key] = int(text) if text.isdigit() else None
        return out

    def _on_field(self, key: str) -> None:
        if self._updating:
            return
        value = self._field_values()[key]
        if value is None:
            return
        if key in ("left", "top", "right", "bottom"):
            self.crop = geo.set_edge(self.crop, key, value, self.W, self.H)
        elif key.startswith("turn"):
            x, y = self.turn
            self.turn = geo.clamp_point(
                (value, y) if key == "turn_x" else (x, value), self.W, self.H
            )
        else:
            x, y = self.activate
            self.activate = geo.clamp_point(
                (value, y) if key == "activate_x" else (x, value), self.W, self.H
            )
        self._sync_fields(skip=key)
        self._schedule_redraw()

    def _sync_fields(self, skip: str | None = None) -> None:
        """Write the state into the number fields (except the one being typed in)."""
        self._updating = True
        try:
            values = {
                "left": self.crop[0], "top": self.crop[1],
                "right": self.crop[2], "bottom": self.crop[3],
                "turn_x": self.turn[0], "turn_y": self.turn[1],
                "activate_x": self.activate[0], "activate_y": self.activate[1],
            }  # fmt: skip
            for key, value in values.items():
                if key != skip and self.vars[key].get() != str(value):
                    self.vars[key].set(str(value))
            self.size_label.configure(
                text=f"{self.crop[2] - self.crop[0]} × {self.crop[3] - self.crop[1]} px"
            )
        finally:
            self._updating = False

    # ---------------------------------------------------------------- drawing

    def _on_theme(self, _palette: dict[str, str]) -> None:
        """Called when the theme changes."""
        try:
            if self.snapshot is None:  # only the placeholder color depends on the theme
                self._rebuild_images()
            self._schedule_redraw()
        except tk.TclError:
            pass

    def _on_canvas_configure(self, _event: tk.Event) -> None:
        self._rebuild_images()
        self._schedule_redraw()

    def _snapshot_rgb(self) -> Image.Image | None:
        if self.snapshot is None:
            return None
        if self._rgb is None or self._rgb.size != self.snapshot.size:
            self._rgb = self.snapshot.convert("RGB")
        return self._rgb

    def _rebuild_images(self) -> None:
        """Prepare the visible part of the screen at the current zoom (bounded by the view size)."""
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        if width < 10 or height < 10:
            return
        margin = int(2 * self.scale)
        self._transform = geo.ZoomTransform(
            self.W, self.H, width, height, margin=margin, zoom=self.zoom, center=self.zoom_center
        )
        view = self._transform
        self.zoom, self.zoom_center = view.zoom, view.center
        left, top, right, bottom = view.visible_screen_rect()
        x0, y0 = view.to_view(left, top)
        x1, y1 = view.to_view(right, bottom)
        size = (max(1, round(x1 - x0)), max(1, round(y1 - y0)))
        self._base_origin = (round(x0), round(y0))
        rgb = self._snapshot_rgb()
        if rgb is not None:
            method = Image.Resampling.NEAREST if view.scale >= 3 else Image.Resampling.BILINEAR
            base = rgb.crop((left, top, right, bottom)).resize(size, method)
        else:
            base = Image.new("RGB", size, self.themer.p["soft"])
        self._base = base
        self._dim = Image.blend(base, Image.new("RGB", size, (0, 0, 0)), DIM_STRENGTH)
        self.zoom_label.configure(text=f"{round(view.scale * 100)}%")

    # -- zoom and pan ---------------------------------------------------------------

    def _apply_zoom(self, zoom: float, view_point: tuple[float, float]) -> None:
        self.zoom, self.zoom_center = geo.zoom_about(self._transform, view_point, zoom)
        self._rebuild_images()
        self._schedule_redraw()

    def _zoom_step(self, factor: float, view_point: tuple[float, float] | None = None) -> None:
        if view_point is None:
            view_point = (self.canvas.winfo_width() / 2, self.canvas.winfo_height() / 2)
        self._apply_zoom(self.zoom * factor, view_point)

    def _zoom_fit(self) -> None:
        self.zoom, self.zoom_center = 1.0, None
        self._rebuild_images()
        self._schedule_redraw()

    def _on_wheel(self, event: tk.Event) -> str:
        up = getattr(event, "num", 0) == 4 or getattr(event, "delta", 0) > 0
        self._zoom_step(1.25 if up else 1 / 1.25, (event.x, event.y))
        return "break"

    def _pan_start(self, event: tk.Event) -> None:
        self.canvas.focus_set()
        self._pan = (event.x, event.y)
        self.canvas.configure(cursor="fleur")

    def _pan_move(self, event: tk.Event) -> None:
        if self._pan is None or self.zoom <= 1.0:
            return
        dx, dy = event.x - self._pan[0], event.y - self._pan[1]
        self._pan = (event.x, event.y)
        cx, cy = self._transform.center
        scale = self._transform.scale
        self.zoom_center = (cx - dx / scale, cy - dy / scale)
        self._rebuild_images()
        self._schedule_redraw()

    def _pan_end(self, _event: tk.Event) -> None:
        self._pan = None
        self.canvas.configure(cursor="arrow")

    def _schedule_redraw(self) -> None:
        if not self._redraw_pending:
            self._redraw_pending = True
            self.after_idle(self._redraw)

    def _redraw(self) -> None:
        self._redraw_pending = False
        if not self.winfo_exists() or self._base is None or self._dim is None:
            return
        p, s, view = self.themer.p, self.scale, self._transform
        canvas = self.canvas
        canvas.delete("all")

        x0, y0 = view.to_view(*self.crop[:2])
        x1, y1 = view.to_view(*self.crop[2:])
        ox, oy = self._base_origin
        bw, bh = self._base.size
        box = (
            int(max(0, round(x0 - ox))), int(max(0, round(y0 - oy))),
            int(min(bw, round(x1 - ox))), int(min(bh, round(y1 - oy))),
        )  # fmt: skip
        frame = self._dim.copy()
        if box[2] > box[0] and box[3] > box[1]:
            frame.paste(self._base.crop(box), box[:2])
        self._photo = ImageTk.PhotoImage(frame)
        canvas.create_image(ox, oy, anchor="nw", image=self._photo)
        canvas.create_rectangle(ox - 1, oy - 1, ox + bw, oy + bh, outline=p["border"], width=1)

        if self.snapshot is None:
            canvas_text(canvas, ox + bw / 2, oy + bh / 2, fill=p["muted"], font=self.fonts.base,
                text=tr("No snapshot yet. Show your reader, then press “Retake snapshot”."),
                width=bw * 0.8, justify="center",
            )  # fmt: skip

        canvas.create_rectangle(x0, y0, x1, y1, outline=p["accent"], width=max(2, int(2 * s)))
        if self.tool == "crop":
            half = max(4, int(4 * s))
            mx, my = (x0 + x1) / 2, (y0 + y1) / 2
            for hx, hy in (
                (x0, y0), (mx, y0), (x1, y0), (x1, my), (x1, y1), (mx, y1), (x0, y1), (x0, my),
            ):  # fmt: skip
                canvas.create_rectangle(
                    hx - half, hy - half, hx + half, hy + half,
                    fill=p["accent"], outline=p["surface"], width=1,
                )  # fmt: skip

        self._draw_marker(self.turn, p["mark_turn"], tr("Next page"), "turn")
        self._draw_marker(self.activate, p["mark_activate"], tr("Activate"), "activate")

        if self._pill_text:
            self._draw_pill(x0, y0, self._pill_text, p["accent"], p["accent_text"], above=True)

    def _draw_marker(self, point: geo.Point, color: str, label: str, name: str) -> None:
        s, canvas = self.scale, self.canvas
        vx, vy = self._transform.to_view(*point)
        r = max(7, int(7 * s))
        canvas.create_oval(
            vx - r, vy - r, vx + r, vy + r, fill=color, outline="#ffffff", width=max(2, int(2 * s))
        )  # fmt: skip
        dot = max(2, int(2 * s))
        canvas.create_oval(vx - dot, vy - dot, vx + dot, vy + dot, fill="#ffffff", outline="")
        if self.tool == name or self._hover == name:
            self._draw_pill(vx + r + 6 * s, vy - 10 * s, label, color, "#ffffff", above=False)

    def _draw_pill(
        self, x: float, y: float, text: str, fill: str, fg: str, above: bool
    ) -> None:  # fmt: skip
        s, canvas = self.scale, self.canvas
        font = self.fonts.small_bold
        w = measure(canvas, text, font) + int(14 * s)
        h = int(20 * s)
        top = y - h - 4 * s if above else y
        if top < 2:
            top = y + 6 * s if above else 2
        left = max(2, min(x, canvas.winfo_width() - w - 2))
        canvas.create_rectangle(left, top, left + w, top + h, fill=fill, outline="")
        canvas_text(canvas, left + w / 2, top + h / 2, text=text, fill=fg, font=font)

    # ------------------------------------------------------------ interaction

    def _set_tool(self, value: str) -> None:
        self.tool = value
        self._schedule_redraw()
        self.canvas.focus_set()

    def _marker_at(self, vx: float, vy: float) -> str | None:
        tolerance = max(11, 11 * self.scale)
        best, best_dist = None, tolerance
        for name, point in (("turn", self.turn), ("activate", self.activate)):
            mx, my = self._transform.to_view(*point)
            dist = max(abs(vx - mx), abs(vy - my))
            if dist <= best_dist:
                best, best_dist = name, dist
        return best

    def _screen_point(self, event: tk.Event) -> tuple[float, float]:
        return self._transform.to_screen(event.x, event.y)

    def _on_press(self, event: tk.Event) -> None:
        self.canvas.focus_set()
        sx, sy = self._screen_point(event)
        marker = self._marker_at(event.x, event.y)
        if marker:
            self.tool = marker
            self.tool_switch.set_value(marker)
            self._drag = {"kind": "marker", "name": marker}
        elif self.tool == "crop":
            hit = geo.hit_test(self.crop, self._transform, event.x, event.y, max(8, 8 * self.scale))
            if hit == "move":
                self._drag = {"kind": "move", "start": (sx, sy), "rect": self.crop}
            elif hit:
                self._drag = {"kind": "resize", "handle": hit, "start": (sx, sy), "rect": self.crop}
            else:
                anchor = geo.clamp_point((sx, sy), self.W, self.H)
                self._drag = {"kind": "draw", "anchor": anchor}
        else:
            self._drag = {"kind": "marker", "name": self.tool}
            self._apply_marker(self.tool, sx, sy)
        self._schedule_redraw()

    def _apply_marker(self, name: str, sx: float, sy: float) -> None:
        point = geo.clamp_point((sx, sy), self.W, self.H)
        if name == "turn":
            self.turn = point
        else:
            self.activate = point
        self._sync_fields()

    def _on_motion(self, event: tk.Event) -> None:
        if not self._drag:
            return
        sx, sy = self._screen_point(event)
        kind = self._drag["kind"]
        if kind == "marker":
            self._apply_marker(self._drag["name"], sx, sy)
        elif kind == "move":
            dx, dy = sx - self._drag["start"][0], sy - self._drag["start"][1]
            self.crop = geo.move_rect(self._drag["rect"], dx, dy, self.W, self.H)
        elif kind == "resize":
            dx, dy = sx - self._drag["start"][0], sy - self._drag["start"][1]
            self.crop = geo.resize_rect(
                self._drag["rect"], self._drag["handle"], dx, dy, self.W, self.H
            )
        elif kind == "draw":
            ax, ay = self._drag["anchor"]
            cx, cy = geo.clamp_point((sx, sy), self.W, self.H)
            self.crop = geo.clamp_rect(geo.normalize_rect(ax, ay, cx, cy), self.W, self.H)
        if kind in ("move", "resize", "draw"):
            self._pill_text = f"{self.crop[2] - self.crop[0]} × {self.crop[3] - self.crop[1]}"
            self._sync_fields()
        self._schedule_redraw()

    def _on_release(self, _event: tk.Event) -> None:
        self._drag = None
        self._pill_text = None
        self._schedule_redraw()

    def _set_hover(self, name: str | None) -> None:
        if name != self._hover:
            self._hover = name
            self._schedule_redraw()

    def _on_hover(self, event: tk.Event) -> None:
        if self._drag:
            return
        marker = self._marker_at(event.x, event.y)
        self._set_hover(marker)
        cursor = "arrow"
        if marker:
            cursor = "hand2"
        elif self.tool == "crop":
            hit = geo.hit_test(self.crop, self._transform, event.x, event.y, max(8, 8 * self.scale))
            cursor = {
                "move": "fleur", "n": "sb_v_double_arrow", "s": "sb_v_double_arrow",
                "e": "sb_h_double_arrow", "w": "sb_h_double_arrow", "nw": "size_nw_se",
                "se": "size_nw_se", "ne": "size_ne_sw", "sw": "size_ne_sw",
            }.get(hit or "", "crosshair")  # fmt: skip
        else:
            cursor = "crosshair"
        self._set_cursor(cursor)

    def _set_cursor(self, name: str) -> None:
        for candidate in (name, "sizing", "fleur", "arrow"):
            try:
                self.canvas.configure(cursor=candidate)
                return
            except tk.TclError:
                continue

    def _nudge(self, dx: int, dy: int, amount: int) -> str:
        if self.tool == "crop":
            self.crop = geo.move_rect(self.crop, dx * amount, dy * amount, self.W, self.H)
        elif self.tool == "turn":
            self.turn = geo.clamp_point(
                (self.turn[0] + dx * amount, self.turn[1] + dy * amount), self.W, self.H
            )
        else:
            self.activate = geo.clamp_point(
                (self.activate[0] + dx * amount, self.activate[1] + dy * amount), self.W, self.H
            )
        self._sync_fields()
        self._schedule_redraw()
        return "break"

    # ----------------------------------------------------------------- actions

    def _retake(self) -> None:
        def done(image: Image.Image | None) -> None:
            if image is not None:
                self.snapshot = image
                self._rgb = None
                self._rebuild_images()
                self._schedule_redraw()
            if self.winfo_exists():
                bring_to_front(self)

        self.app.take_snapshot(hide=[self], seconds=2, on_done=done)

    def _reset(self) -> None:
        self.crop, self.turn, self.activate = self.initial
        self._sync_fields()
        self._schedule_redraw()

    def _effective_color(self) -> str:
        return self.color_value or reader_color(self.reader_var.get()) or "#808080"

    def _show_color(self) -> None:
        self.color_swatch.configure(bg=self._effective_color())
        self.color_text.configure(
            text=self.color_value if self.color_value else tr("Same as the reader app")
        )

    def _pick_color(self) -> None:
        def picked(color: str) -> None:
            self.color_value = normalize_hex(color) or ""
            self._show_color()

        ColorPicker(self.app, self._effective_color(), picked)

    def _reset_color(self) -> None:
        self.color_value = ""
        self._show_color()

    def _dirty(self) -> bool:
        return (self.crop, self.turn, self.activate) != self.initial

    def _on_escape(self, _event: tk.Event) -> None:
        if has_focus(self.canvas) and not self._dirty():
            self._cancel()

    def _cancel(self) -> None:
        self.themer.unhook(self._on_theme)
        self.destroy()

    def _save(self) -> None:
        name = self.name_var.get().strip()
        if not name:
            self.error_label.configure(text=tr("Please give this profile a name."))
            return
        delay_text = self.delay_var.get().strip()
        if not delay_text.isdigit():
            self.error_label.configure(text=tr("The page-turn delay must be a whole number."))
            return
        if not geo.is_valid_crop(self.crop, self.W, self.H):
            self.error_label.configure(text=tr("The crop area does not fit this screen."))
            return
        result = {
            "name": name,
            "reader": self.reader_var.get().strip() or "Custom",
            "turn": list(self.turn),
            "activate": list(self.activate),
            "crop": list(self.crop),
            "delay_ms": int(delay_text),
        }
        if self.color_value:
            result["color"] = self.color_value
        problem = self.on_save(result)
        if problem:
            self.error_label.configure(text=problem)
            return
        self._cancel()
