"""After taking a screenshot: the small "what next?" window and the editor (crop + watermarks)."""

from __future__ import annotations

import copy
import hashlib
import math
import sys
import tkinter as tk
from collections.abc import Callable
from tkinter import ttk
from typing import TYPE_CHECKING

from PIL import Image, ImageTk

from ..i18n import mirror, tr
from ..screenshots import cropmath, output
from .dialogs import Dialog
from .editor_help import EditorHelp
from .watermark_editor import WatermarkPage
from .widgets import PillButton, Switch, bring_to_front, set_dark_titlebar

if TYPE_CHECKING:  # pragma: no cover
    from .screenshot_flow import ScreenshotController

HANDLE_SIZE = 9
MAX_SCALE = 16.0  # the most the picture is enlarged (1600 %)
ZOOM_STEP = 1.25
PAN_STEP = 80  # pixels the wheel moves a zoomed picture
MIN_CROP = 8  # picture pixels

if sys.platform == "win32":
    CURSORS = {
        "nw": "size_nw_se", "se": "size_nw_se", "ne": "size_ne_sw", "sw": "size_ne_sw",
        "n": "size_ns", "s": "size_ns", "e": "size_we", "w": "size_we", "move": "fleur",
    }  # fmt: skip
else:
    CURSORS = {
        "nw": "top_left_corner", "se": "bottom_right_corner", "ne": "top_right_corner",
        "sw": "bottom_left_corner", "n": "top_side", "s": "bottom_side", "e": "right_side",
        "w": "left_side", "move": "fleur",
    }  # fmt: skip


def _center(window: tk.Toplevel, width: int, height: int) -> None:
    x = max(0, (window.winfo_screenwidth() - width) // 2)
    y = max(0, (window.winfo_screenheight() - height) // 3)
    window.geometry(f"{width}x{height}+{x}+{y}")


class AfterShotDialog(tk.Toplevel):
    """Shown for "Ask me": a thumbnail and what can be done with the screenshot."""

    def __init__(
        self, app, image: Image.Image, controller: ScreenshotController,
        on_closed: Callable[[], None],
    ):  # fmt: skip
        super().__init__(app.root)
        self.app, self.image, self.controller, self._on_closed = app, image, controller, on_closed
        s = app.scale
        self.title(tr("Screenshot taken"))
        self.configure(bg=app.themer.p["bg"])
        app.themer.track(self, bg="bg")
        self.resizable(False, False)
        body = app._frame(self, bg="bg")
        body.pack(padx=int(22 * s), pady=int(18 * s))
        app._label(body, tr("Screenshot taken"), bg="bg", font=app.fonts.heading).pack(anchor="w")
        app._label(
            body, f"{image.width} × {image.height} px", role="muted", bg="bg",
            font=app.fonts.small,
        ).pack(anchor="w", pady=(2, int(10 * s)))  # fmt: skip
        thumb = image.copy()
        thumb.thumbnail((int(440 * s), int(280 * s)))
        self.photo = ImageTk.PhotoImage(thumb)
        frame = tk.Frame(body, bd=0, highlightthickness=1)
        app.themer.track(frame, highlightbackground="border", bg="surface")
        frame.pack(anchor="w")
        tk.Label(frame, image=self.photo, bd=0).pack()
        self.status = app._label(body, "", role="muted", bg="bg", font=app.fonts.small)
        self.status.pack(anchor="w", pady=(int(8 * s), 0))
        row = app._frame(body, bg="bg")
        row.pack(fill="x", pady=(int(10 * s), 0))
        for text, command, kind in (
            (tr("Discard"), self.close, "secondary"), (tr("Edit…"), self._edit, "secondary"),
            (tr("Copy"), self._copy, "secondary"), (tr("Save as…"), self._save_as, "secondary"),
            (tr("Save"), self._save, "primary"),
        ):  # fmt: skip
            PillButton(
                row, app.themer, s, text, command, kind=kind, font=app.fonts.base,
                height=34, parent_bg="bg",
            ).pack(side="right", padx=(int(6 * s), 0))  # fmt: skip
        self.bind("<Escape>", lambda _e: self.close())
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.update_idletasks()
        _center(self, self.winfo_reqwidth(), self.winfo_reqheight())
        set_dark_titlebar(self, app.is_dark)
        bring_to_front(self)
        mirror(self)

    def _say(self, text: str) -> None:
        self.status.configure(text=text)

    def _save(self) -> None:
        self._say(self.controller.save(self.image))

    def _save_as(self) -> None:
        message = self.controller.save_as(self.image, self)
        if message:
            self._say(message)

    def _copy(self) -> None:
        self._say(self.controller.copy(self.image))

    def _edit(self) -> None:
        image, controller = self.image, self.controller
        self.close(notify=False)
        controller.open_editor(image, on_closed=self._on_closed)

    def close(self, notify: bool = True) -> None:
        self.destroy()
        if notify:
            self._on_closed()


class ShotWatermarkPage(WatermarkPage):
    """The Watermarks page (list and form) with the crop picture in place of the sample page.

    These are the same watermarks as in the Watermarks tab and every change is saved at once.
    Parts that only make sense for a PDF are left out.
    """

    SHOW_PDF_TOOLS = False
    LIST_HINT = "Tick the ones to put on this screenshot. Changes are saved automatically."

    def __init__(self, parent: tk.Misc, app, rules, editor: ScreenshotEditor):
        self.editor = editor
        super().__init__(parent, app, rules, on_save=app.watermarks_changed)

    def _make_sample(self) -> None:
        self.sample = Image.new("RGB", (1, 1))  # the screenshot itself is the preview

    def _build_right(self, right: tk.Frame) -> None:
        self.editor.build_stage(right)
        self.error = self.editor.error

    def _draw_page_preview(self) -> None:
        self.editor.rules_changed()

    # Any change to the watermarks here switches "Add my watermarks" on, so it is seen at once.
    def _add(self) -> None:
        super()._add()
        self.editor.watermarks_touched()

    def _duplicate(self) -> None:
        super()._duplicate()
        self.editor.watermarks_touched()

    def _on_change(self) -> None:
        super()._on_change()
        if not self._loading:
            self.editor.watermarks_touched()

    def _edit(self, **changes) -> None:
        super()._edit(**changes)
        self.editor.watermarks_touched()

    def _on_list_click(self, event: tk.Event) -> None:
        super()._on_list_click(event)
        self.editor.watermarks_touched()


class ScreenshotEditor(tk.Toplevel):
    """Crop a screenshot and add watermarks: the Watermarks page with the picture on the right."""

    def __init__(
        self, app, image: Image.Image, controller: ScreenshotController,
        on_closed: Callable[[], None], initial_crop: cropmath.Rect | None = None,
        region_origin: tuple[int, int] | None = None,
    ):  # fmt: skip
        super().__init__(app.root)
        self.app, self.image, self.controller, self._on_closed = app, image, controller, on_closed
        s = app.scale
        self.title(tr("Edit screenshot"))
        self.configure(bg=app.themer.p["bg"])
        app.themer.track(self, bg="bg")
        whole = (0.0, 0.0, float(image.width), float(image.height))
        # a Region screenshot opens with its chosen area marked on the whole screen
        # where the picture sits on the screen, for a Region screenshot: the area chosen when
        # the editor is closed becomes the "last region"
        self.region_origin = region_origin
        self.initial_crop: cropmath.Rect = initial_crop or whole
        self.crop: cropmath.Rect = self.initial_crop
        self.scale_k = 1.0
        self.offset = (0, 0)
        self.photo: ImageTk.PhotoImage | None = None
        self.zoom = 1.0  # 1 = the whole picture fits the window; larger = enlarged
        self.fit_k = 1.0
        self.focus = (image.width / 2, image.height / 2)  # the picture point in the window's middle
        self._pan: tuple[int, int, int, int] | None = None
        self._composite: Image.Image | None = None
        self._composite_key: tuple | None = None
        self.help_window: EditorHelp | None = None
        self._drag: tuple[str, float, float, cropmath.Rect] | None = None
        self._marks_job: str | None = None
        self.marks_on = bool(app.prefs.get("shot_watermark", False))
        self._marked: Image.Image | None = None
        self._kept: str | None = None  # fingerprint of the picture last saved or copied

        self.page = ShotWatermarkPage(self, app, copy.deepcopy(app.watermark_rules), self)
        self.page.pack(fill="both", expand=True)

        self.bind("<Escape>", lambda _e: self.close())
        self.bind("<Control-s>", lambda _e: self._save())
        self.bind("<Control-c>", self._copy_key)
        for sequence in ("<Control-plus>", "<Control-equal>", "<Control-KP_Add>"):
            self.bind(sequence, lambda _e: self.zoom_by(ZOOM_STEP))
        for sequence in ("<Control-minus>", "<Control-KP_Subtract>"):
            self.bind(sequence, lambda _e: self.zoom_by(1 / ZOOM_STEP))
        self.bind("<Control-Key-0>", lambda _e: self.zoom_fit())
        self.bind("<MouseWheel>", self._on_wheel)  # Windows
        self.bind("<Button-4>", self._on_wheel)  # elsewhere
        self.bind("<Button-5>", self._on_wheel)
        self.protocol("WM_DELETE_WINDOW", self.close)
        width = int(min(1500 * s, self.winfo_screenwidth() - 60))
        height = int(min(900 * s, self.winfo_screenheight() - 110))
        _center(self, width, height)
        self.minsize(int(min(1370 * s, width)), int(min(560 * s, height)))
        set_dark_titlebar(self, app.is_dark)
        bring_to_front(self)
        self.after(50, self._layout)
        mirror(self)

    @property
    def rules(self) -> list:
        """The watermarks shown in the editor (every change is also stored by the app)."""
        return self.page.rules

    # -- the right-hand side of the page ---------------------------------------------------

    def build_stage(self, right: tk.Frame) -> None:
        """The picture with its crop frame, and the buttons under it."""
        app, s = self.app, self.app.scale
        right.rowconfigure(0, weight=1)
        right.columnconfigure(0, weight=1)
        self.canvas = tk.Canvas(right, bd=0, highlightthickness=0, cursor="crosshair")
        app.themer.track(self.canvas, bg="soft")
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.error = app._label(
            right, "", role="danger", bg="bg", font=app.fonts.small, justify="left",
            wraplength=int(520 * s),
        )  # fmt: skip
        self.error.grid(row=1, column=0, sticky="w", pady=(int(4 * s), 0))

        tools = app._frame(right, bg="bg")
        tools.grid(row=2, column=0, sticky="ew", pady=(int(8 * s), 0))
        self.marks_switch = Switch(
            tools, app.themer, s, self.marks_on, self._on_marks, parent_bg="bg"
        )
        self.marks_switch.pack(side="left")
        app._label(tools, tr("Add my watermarks"), bg="bg", font=app.fonts.base).pack(
            side="left", padx=(int(8 * s), int(18 * s))
        )
        PillButton(
            tools, app.themer, s, tr("Reset crop"), self._reset, font=app.fonts.base, height=32,
            parent_bg="bg",
        ).pack(side="left")  # fmt: skip
        self.size_label = app._label(tools, "", role="muted", bg="bg", font=app.fonts.small)
        self.size_label.pack(side="left", padx=(int(14 * s), 0))
        # zoom, from the right: Fit, 100 %, +, the percentage, -
        for text, command, width in (
            (tr("Fit"), self.zoom_fit, 44), ("100%", self.zoom_actual, 56),
            ("+", lambda: self.zoom_by(ZOOM_STEP), 34),
        ):  # fmt: skip
            PillButton(
                tools, app.themer, s, text, command, font=app.fonts.base, height=32,
                parent_bg="bg", min_width=width,
            ).pack(side="right", padx=(int(4 * s), 0))  # fmt: skip
        self.zoom_label = app._label(
            tools, "100%", role="muted", bg="bg", font=app.fonts.small, width=5
        )  # fmt: skip
        self.zoom_label.pack(side="right", padx=(int(4 * s), 0))
        PillButton(
            tools, app.themer, s, "−", lambda: self.zoom_by(1 / ZOOM_STEP), font=app.fonts.base,
            height=32, parent_bg="bg", min_width=34,
        ).pack(side="right", padx=(int(4 * s), 0))  # fmt: skip

        actions = app._frame(right, bg="bg")
        actions.grid(row=3, column=0, sticky="ew", pady=(int(8 * s), 0))
        for text, command, kind in (
            (tr("Done"), self.done, "secondary"), (tr("Copy"), self._copy, "secondary"),
            (tr("Save as…"), self._save_as, "secondary"), (tr("Save"), self._save, "primary"),
        ):  # fmt: skip
            PillButton(
                actions, app.themer, s, text, command, kind=kind, font=app.fonts.base,
                height=34, parent_bg="bg",
            ).pack(side="right", padx=(int(6 * s), 0))  # fmt: skip
        PillButton(
            actions, app.themer, s, tr("Help"), self.show_help, font=app.fonts.base, height=34,
            parent_bg="bg",
        ).pack(side="left")  # fmt: skip
        self.status = app._label(actions, "", role="muted", bg="bg", font=app.fonts.small)
        self.status.pack(side="right", padx=(0, int(14 * s)))

        self.canvas.bind("<Configure>", lambda _e: self._layout())
        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._move)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self.canvas.bind("<Motion>", self._hover)
        for press, motion, release in (
            ("<ButtonPress-2>", "<B2-Motion>", "<ButtonRelease-2>"),
            ("<ButtonPress-3>", "<B3-Motion>", "<ButtonRelease-3>"),
        ):  # the middle or right button drags the enlarged picture around
            self.canvas.bind(press, self._pan_start)
            self.canvas.bind(motion, self._pan_move)
            self.canvas.bind(release, self._pan_end)

    # -- geometry ----------------------------------------------------------------------

    def _bounds(self) -> cropmath.Rect:
        return 0.0, 0.0, float(self.image.width), float(self.image.height)

    def _layout(self) -> None:
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        if width < 50 or height < 50:
            return
        margin = 16
        fit = min(
            (width - 2 * margin) / self.image.width, (height - 2 * margin) / self.image.height
        )
        self.fit_k = min(1.0, max(fit, 0.02))
        self.scale_k = min(MAX_SCALE, max(self.fit_k, self.fit_k * self.zoom))
        self.zoom = self.scale_k / self.fit_k
        fx, fy = self.focus
        self.offset = (
            self._clamp_axis(width / 2 - fx * self.scale_k, self.image.width, width),
            self._clamp_axis(height / 2 - fy * self.scale_k, self.image.height, height),
        )
        self._redraw()

    def _clamp_axis(self, offset: float, picture: int, window: int) -> float:
        """Keep the picture on screen: centered when it is smaller than the window, otherwise
        not dragged further than a small margin past its edge."""
        length = picture * self.scale_k
        if length <= window - 32:
            return (window - length) / 2
        return min(16.0, max(window - length - 16.0, offset))

    def _set_focus_from_offset(self) -> None:
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        ox, oy = self.offset
        self.focus = ((width / 2 - ox) / self.scale_k, (height / 2 - oy) / self.scale_k)

    # -- zoom and pan ------------------------------------------------------------------------

    def zoom_by(self, factor: float, at: tuple[float, float] | None = None) -> None:
        """Enlarge (factor above 1) or shrink the picture, around a point of the window (the
        picture's middle if none is given): that point of the picture stays where it is."""
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        new_k = min(MAX_SCALE, max(self.fit_k, self.scale_k * factor))
        if new_k == self.scale_k:
            return
        cx, cy = at if at is not None else (width / 2, height / 2)
        px, py = self._to_image(cx, cy)
        self.scale_k = new_k
        self.zoom = new_k / self.fit_k
        ox, oy = cx - px * new_k, cy - py * new_k  # the point under the pointer stays put
        self.focus = ((width / 2 - ox) / new_k, (height / 2 - oy) / new_k)
        self._layout()

    def zoom_fit(self) -> None:
        self.zoom = 1.0
        self.focus = (self.image.width / 2, self.image.height / 2)
        self._layout()

    def zoom_actual(self) -> None:
        """One picture pixel for each screen pixel."""
        self.zoom = max(1.0, 1.0 / self.fit_k)
        self._layout()

    def _pan_start(self, event: tk.Event) -> None:
        self._pan = (event.x, event.y, *self.offset)
        self.canvas.configure(cursor="fleur")

    def _pan_move(self, event: tk.Event) -> None:
        if self._pan is None:
            return
        x0, y0, ox, oy = self._pan
        self._pan_to(ox + event.x - x0, oy + event.y - y0)

    def _pan_end(self, _event: tk.Event) -> None:
        self._pan = None
        self.canvas.configure(cursor="crosshair")

    def _pan_to(self, ox: float, oy: float) -> None:
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        self.offset = (
            self._clamp_axis(ox, self.image.width, width),
            self._clamp_axis(oy, self.image.height, height),
        )
        self._set_focus_from_offset()
        self._redraw()

    def _on_wheel(self, event: tk.Event) -> None:
        """Ctrl + wheel zooms around the pointer; the wheel moves an enlarged picture up and
        down, with Shift sideways. Only when the pointer is over the picture."""
        widget = self.winfo_containing(event.x_root, event.y_root)
        if widget is not self.canvas:
            return
        up = getattr(event, "num", 0) == 4 or getattr(event, "delta", 0) > 0
        x = event.x_root - self.canvas.winfo_rootx()
        y = event.y_root - self.canvas.winfo_rooty()
        state = int(event.state)
        if state & 0x4:  # Ctrl
            self.zoom_by(ZOOM_STEP if up else 1 / ZOOM_STEP, (x, y))
            return
        step = PAN_STEP if up else -PAN_STEP
        ox, oy = self.offset
        if state & 0x1:  # Shift
            self._pan_to(ox + step, oy)
        else:
            self._pan_to(ox, oy + step)

    def _canvas_rect(self) -> cropmath.Rect:
        ox, oy = self.offset
        left, top, right, bottom = (v * self.scale_k for v in self.crop)
        return ox + left, oy + top, ox + right, oy + bottom

    def _to_image(self, x: float, y: float) -> tuple[float, float]:
        ox, oy = self.offset
        return (x - ox) / self.scale_k, (y - oy) / self.scale_k

    # -- drawing -----------------------------------------------------------------------

    def _source(self) -> Image.Image:
        """The picture to show: with the watermarks on the cropped part when they are on."""
        if not (self.marks_on and self._marked is not None):
            return self.image
        key = (id(self._marked), self._crop_ints())
        if key != self._composite_key or self._composite is None:
            composite = self.image.copy()
            left, top, _right, _bottom = self._crop_ints()
            composite.paste(self._marked, (left, top))
            self._composite, self._composite_key = composite, key
        return self._composite

    def _redraw(self) -> None:
        c = self.canvas
        width, height = c.winfo_width(), c.winfo_height()
        if width < 50 or height < 50:
            return
        c.delete("all")
        k, (ox, oy) = self.scale_k, self.offset
        source = self._source()
        # only the visible part of the picture is cut out and resized (a big picture enlarged
        # many times would otherwise be far too large to build)
        x0, y0 = max(0, int(-ox / k)), max(0, int(-oy / k))
        x1 = min(self.image.width, math.ceil((width - ox) / k))
        y1 = min(self.image.height, math.ceil((height - oy) / k))
        if x1 <= x0 or y1 <= y0:
            return
        piece = source.crop((x0, y0, x1, y1))
        size = (max(1, round((x1 - x0) * k)), max(1, round((y1 - y0) * k)))
        resample = Image.LANCZOS if k < 1 else (Image.NEAREST if k >= 4 else Image.BILINEAR)
        self.photo = ImageTk.PhotoImage(piece.resize(size, resample))
        c.create_image(ox + x0 * k, oy + y0 * k, anchor="nw", image=self.photo)
        left, top, right, bottom = self._canvas_rect()
        vx0, vy0 = max(0.0, ox), max(0.0, oy)
        vx1 = min(float(width), ox + self.image.width * k)
        vy1 = min(float(height), oy + self.image.height * k)
        t, b = min(max(top, vy0), vy1), min(max(bottom, vy0), vy1)
        l_, r_ = min(max(left, vx0), vx1), min(max(right, vx0), vx1)
        for box in ((vx0, vy0, vx1, t), (vx0, b, vx1, vy1), (vx0, t, l_, b), (r_, t, vx1, b)):
            c.create_rectangle(*box, fill="black", stipple="gray50", outline="")
        accent = self.app.themer.p["accent"]
        c.create_rectangle(left, top, right, bottom, outline=accent, width=2)
        for x, y in cropmath.handle_points((left, top, right, bottom)).values():
            half = HANDLE_SIZE // 2
            c.create_rectangle(
                x - half, y - half, x + half, y + half, fill=accent, outline="white", width=1
            )  # fmt: skip
        left_i, top_i, right_i, bottom_i = self._crop_ints()
        self.size_label.configure(text=f"{right_i - left_i} × {bottom_i - top_i} px")
        self.zoom_label.configure(text=f"{round(k * 100)}%")

    def _is_whole_picture(self) -> bool:
        left, top, right, bottom = self.crop
        return (
            left <= 1 and top <= 1
            and right >= self.image.width - 1 and bottom >= self.image.height - 1
        )  # fmt: skip

    def _crop_ints(self) -> tuple[int, int, int, int]:
        left, top, right, bottom = self.crop
        return (
            max(0, round(left)), max(0, round(top)),
            min(self.image.width, round(right)), min(self.image.height, round(bottom)),
        )  # fmt: skip

    # -- mouse -------------------------------------------------------------------------

    def _hover(self, event: tk.Event) -> None:
        hit = cropmath.hit_test(self._canvas_rect(), event.x, event.y, HANDLE_SIZE + 2)
        self.canvas.configure(cursor=CURSORS.get(hit or "", "crosshair"))

    def _press(self, event: tk.Event) -> None:
        hit = cropmath.hit_test(self._canvas_rect(), event.x, event.y, HANDLE_SIZE + 2)
        x, y = self._to_image(event.x, event.y)
        if hit == "move" and self._is_whole_picture():
            hit = None  # nothing is cropped yet: dragging inside starts a new crop
        if hit is None:
            bounds = self._bounds()
            if not (bounds[0] <= x <= bounds[2] and bounds[1] <= y <= bounds[3]):
                return
            hit = "new"
            self.crop = (x, y, x, y)
        self._drag = (hit, x, y, self.crop)

    def _move(self, event: tk.Event) -> None:
        if self._drag is None:
            return
        mode, x0, y0, start = self._drag
        x, y = self._to_image(event.x, event.y)
        bounds = self._bounds()
        if mode == "new":
            cx = min(max(x, bounds[0]), bounds[2])
            cy = min(max(y, bounds[1]), bounds[3])
            self.crop = cropmath.normalized(x0, y0, cx, cy)
        elif mode == "move":
            self.crop = cropmath.move_rect(start, x - x0, y - y0, bounds)
        else:
            self.crop = cropmath.resize_rect(start, mode, x - x0, y - y0, bounds, MIN_CROP)
        self._redraw_light()

    def _release(self, _event: tk.Event) -> None:
        if self._drag is None:
            return
        self._drag = None
        left, top, right, bottom = self.crop
        if right - left < MIN_CROP or bottom - top < MIN_CROP:
            self._reset()
            return
        self._schedule_marks()
        self._redraw()

    def _redraw_light(self) -> None:
        """While dragging only the frame and shading move (the watermark preview waits)."""
        saved, self._marked = self._marked, None
        self._redraw()
        self._marked = saved

    # -- watermarks --------------------------------------------------------------------

    def _on_marks(self, value: bool) -> None:
        self.marks_on = bool(value)
        self.app.prefs.set("shot_watermark", self.marks_on)
        self._schedule_marks()
        self._redraw()

    def rules_changed(self) -> None:
        """The list or the form changed: show the new look on the picture."""
        self._schedule_marks()

    def watermarks_touched(self) -> None:
        """The person edited a watermark: if marks were off, switch them on so it shows."""
        if not self.marks_on and any(rule.enabled for rule in self.rules):
            self.marks_switch.set(True)
            self._on_marks(True)

    def _schedule_marks(self) -> None:
        if self._marks_job is not None:
            self.after_cancel(self._marks_job)
            self._marks_job = None
        if self.marks_on:
            self._marks_job = self.after(120, self._build_marks)
        else:
            self._marked = None

    def _build_marks(self) -> None:
        self._marks_job = None
        if not self.winfo_exists() or not self.marks_on:
            return
        cropped = output.crop_to(self.image, self._crop_ints())
        self._marked = output.apply_watermarks(cropped, self.rules)
        self._redraw()

    # -- results -----------------------------------------------------------------------

    def final_image(self) -> Image.Image:
        """The picture as it will be saved: cropped, then watermarked."""
        picture = output.crop_to(self.image, self._crop_ints())
        if self.marks_on:
            picture = output.apply_watermarks(picture, self.rules)
        return picture

    def _reset(self) -> None:
        """Back to the area the editor opened with (the whole picture, or the chosen region)."""
        self.crop = self.initial_crop
        self._schedule_marks()
        self._redraw()

    def show_help(self) -> None:
        """Open the help window, or bring the open one forward."""
        if self.help_window is not None and self.help_window.winfo_exists():
            bring_to_front(self.help_window)
        else:
            self.help_window = EditorHelp(self.app, self)

    def _say(self, text: str) -> None:
        self.status.configure(text=text)

    def _save(self) -> None:
        picture = self.final_image()
        self._say(self.controller.save(picture, self))
        self._remember_kept(picture)

    def _save_as(self) -> None:
        picture = self.final_image()
        message = self.controller.save_as(picture, self)
        if message:
            self._say(message)
        self._remember_kept(picture)

    def _copy(self) -> None:
        picture = self.final_image()
        self._say(self.controller.copy(picture))
        self._remember_kept(picture)

    @staticmethod
    def _fingerprint(picture: Image.Image) -> str:
        digest = hashlib.blake2b(picture.convert("RGB").tobytes(), digest_size=16)
        return f"{picture.size}{digest.hexdigest()}"

    def _remember_kept(self, picture: Image.Image) -> None:
        if self.controller.last_ok:
            self._kept = self._fingerprint(picture)

    def done(self) -> None:
        """The Done button: asks first if this picture was neither saved nor copied."""
        if self._kept == self._fingerprint(self.final_image()):
            self.close()
            return
        Dialog(
            self.app, "Close the screenshot?",
            "This picture has not been saved or copied, so closing it will lose it.",
            [("Save and close", "save", "primary"), ("Close without saving", "close", "secondary"),
             ("Keep editing", "stay", "secondary")],
            default="save", cancel="stay", parent=self, on_result=self._done_answer,
        )  # fmt: skip

    def _done_answer(self, answer: str) -> None:
        if answer == "close":
            self.close()
        elif answer == "save" and self.winfo_exists():
            self._save()
            if self.controller.last_ok:
                self.close()

    def _copy_key(self, _event: tk.Event) -> str | None:
        """Ctrl+C copies the picture, except while typing in a box (then it copies the text)."""
        focused = self.focus_get()
        if getattr(focused, "handles_text_keys", False) or isinstance(
            focused, tk.Text | tk.Entry | ttk.Entry | ttk.Spinbox | ttk.Combobox
        ):
            return None
        self._copy()
        return "break"

    def screen_region(self) -> tuple[int, int, int, int] | None:
        """The area of the screen that is cropped now (Region screenshots only)."""
        if self.region_origin is None:
            return None
        ox, oy = self.region_origin
        left, top, right, bottom = self._crop_ints()
        return ox + left, oy + top, ox + right, oy + bottom

    def close(self) -> None:
        region = self.screen_region()
        if region is not None:
            self.controller.remember_region(region)
        if self._marks_job is not None:
            self.after_cancel(self._marks_job)
        self.destroy()
        self._on_closed()
