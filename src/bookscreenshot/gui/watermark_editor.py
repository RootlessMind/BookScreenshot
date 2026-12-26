"""Editor for PDF watermarks: a list of watermarks, a form, and a live preview."""

from __future__ import annotations

import copy
import os
import queue
import threading
import tkinter as tk
from collections.abc import Callable
from dataclasses import asdict
from tkinter import filedialog, ttk
from typing import TYPE_CHECKING

from PIL import Image, ImageDraw, ImageTk

from .. import watermark as wm
from ..i18n import is_rtl, tr
from .colorpicker import ColorPicker
from .dialogs import Dialog
from .path_box import PathBox
from .rtl_draw import RtlList
from .rtl_text import RtlTextBox
from .widgets import (
    Card,
    PillButton,
    ScrollFrame,
    Segmented,
    Switch,
    round_rect_points,
)

if TYPE_CHECKING:  # pragma: no cover
    from .app import App

PAGE_OPTIONS = [("first", "First"), ("middle", "Middle"), ("last", "Last"), ("number", "Page…")]
KIND_OPTIONS = [("text", "Text"), ("image", "Image")]
SIZE_OPTIONS = [("small", "Small"), ("medium", "Medium"), ("large", "Large"), ("custom", "Custom")]
CHECKED, UNCHECKED = "☑", "☐"
# A new watermark starts from the last *look*; its content (text, image, type) is not remembered.
NOT_REMEMBERED = ("text", "image_path", "kind")


def sample_page(
    size: tuple[int, int], snapshot: Image.Image | None, crop: tuple[int, int, int, int] | None
) -> Image.Image:
    """A page to preview on: the reader snapshot's crop if available, else a plain sample."""
    if snapshot is not None and crop is not None:
        try:
            return snapshot.convert("RGB").crop(crop)
        except Exception:
            pass
    width, height = size
    page = Image.new("RGB", (width, height), (250, 247, 240))
    draw = ImageDraw.Draw(page)
    y = int(height * 0.08)
    while y < height * 0.92:
        right = width * (0.9 if (y // 14) % 5 else 0.6)
        draw.rectangle((width * 0.1, y, right, y + 5), fill=(205, 200, 190))
        y += 14
    return page


class PositionGrid(tk.Canvas):
    """3x3 picker for where the watermark sits on the page."""

    def __init__(self, master: tk.Misc, app: App, value: str, command: Callable[[str], None]):
        s = app.scale
        self.app = app
        self.command = command
        self.value = value
        self.cell = int(34 * s)
        super().__init__(
            master, width=self.cell * 3 + 2, height=self.cell * 3 + 2, highlightthickness=0, bd=0,
            bg=app.themer.p["surface"], cursor="hand2",
        )  # fmt: skip
        self.bind("<ButtonPress-1>", self._on_click)
        app.themer.track(self)
        self._draw()

    def set(self, value: str) -> None:
        self.value = value
        self._draw()

    def _on_click(self, event: tk.Event) -> None:
        col = max(0, min(2, (event.x - 1) // self.cell))
        row = max(0, min(2, (event.y - 1) // self.cell))
        self.value = wm.POSITIONS[row * 3 + col]
        self._draw()
        self.command(self.value)

    def _draw(self) -> None:
        self.delete("all")
        p = self.app.themer.p
        gap = max(2, int(3 * self.app.scale))
        for index, name in enumerate(wm.POSITIONS):
            row, col = divmod(index, 3)
            x0, y0 = 1 + col * self.cell + gap // 2, 1 + row * self.cell + gap // 2
            x1, y1 = x0 + self.cell - gap, y0 + self.cell - gap
            selected = name == self.value
            self.create_polygon(
                round_rect_points(x0, y0, x1, y1, 6), smooth=True,
                fill=p["accent"] if selected else p["soft"],
                outline=p["accent"] if selected else p["border"],
            )  # fmt: skip

    def retheme(self) -> None:
        self.configure(bg=self.app.themer.p["surface"])
        self._draw()


class WatermarkPage(tk.Frame):
    """The Watermarks tab: the list of watermarks and a form. Every change is saved at once."""

    AUTO_FONT = "Automatic"
    # The Screenshot editor reuses this page with the PDF-only parts switched off.
    SHOW_PDF_TOOLS = True
    LIST_HINT = "Tick the ones to use when the PDF is made."

    def __init__(
        self,
        parent: tk.Misc,
        app: App,
        rules: list[wm.WatermarkRule],
        on_save: Callable[[list[wm.WatermarkRule]], None],
    ):
        self.AUTO_FONT = tr("Automatic")  # in the language of this window
        super().__init__(parent)
        self.app = app
        self.on_save = on_save  # called with a copy of the list after every change
        self.rules = copy.deepcopy(rules)
        self._saved_state = self._state(self.rules)
        self.index: int | None = None
        self._loading = False
        self.font_path = ""
        self._font_map: dict[str, str] = {}
        self._fonts_queue: queue.Queue = queue.Queue()
        self._preview_job: str | None = None
        self._photo: ImageTk.PhotoImage | None = None
        self.configure(bg=app.themer.p["bg"])
        app.themer.track(self, bg="bg")
        self.is_stage = True  # its pieces can be dragged on the page
        self._make_sample()
        self._build()
        self._refresh_list()
        if self.rules:
            self._select(0)
        else:
            self._load_form(None)
        app.themer.hook(self._on_theme)
        threading.Thread(
            target=lambda: self._fonts_queue.put(wm.installed_fonts()), daemon=True
        ).start()  # scanning fonts can take a moment: do it in the background
        self.after(150, self._poll_fonts)

    # ------------------------------------------------------------------ tab behavior

    @staticmethod
    def _state(rules: list[wm.WatermarkRule]) -> list[dict]:
        return [asdict(rule) for rule in rules]

    def _autosave(self) -> None:
        """Store the watermarks right away (nothing to save by hand, nothing to lose)."""
        state = self._state(self.rules)
        if state == self._saved_state:
            return
        self._saved_state = state
        self.on_save(copy.deepcopy(self.rules))

    def _make_sample(self) -> None:
        """The sample page behind the preview: the chosen profile's area of the last snapshot."""
        app = self.app
        profile = app.current_profile()
        crop = tuple(profile["crop"]) if profile else None
        size = (crop[2] - crop[0], crop[3] - crop[1]) if crop else (580, 850)
        screen = app._screen()
        snapshot = (
            app.snapshot if app.snapshot is not None and app.snapshot.size == screen else None
        )
        page = sample_page(size, snapshot, crop)  # type: ignore[arg-type]
        scale = min(1.0, 520.0 / page.height)
        self.sample = page.resize(
            (max(1, int(page.width * scale)), max(1, int(page.height * scale)))
        )

    def on_show(self) -> None:
        self.sync()
        self._make_sample()
        self._schedule_preview()

    def sync(self) -> None:
        """Pick up changes made elsewhere (for example in the screenshot editor)."""
        latest = self.app.watermark_rules
        if self._state(latest) == self._state(self.rules):
            return
        self.rules = copy.deepcopy(latest)
        self._saved_state = self._state(self.rules)
        self.error.configure(text="")
        keep = min(self.index, len(self.rules) - 1) if self.index is not None else 0
        self._select(keep if self.rules else None)

    # ------------------------------------------------------------------ layout

    def _put(self, key: str, home: tk.Misc, build, **pack):
        """`build(master)`, shown in `home`; on the Watermarks tab it can be dragged."""
        if self.SHOW_PDF_TOOLS:  # not in the screenshot editor, which reuses this page
            return self.app._piece(f"watermarks.{key}", home, build, **pack)
        widget = build(home)
        widget.pack(**pack)
        return widget

    def _say(self, key: str, home: tk.Misc, text: str, pack: dict | None = None, **style):
        """A small muted line (unless `style` says otherwise), which can be dragged."""
        style = {"role": "muted", "font": self.app.fonts.small, **style}
        return self._put(key, home, lambda m: self.app._label(m, text, **style), **(pack or {}))

    def _button(self, parent, text, command, kind="secondary", parent_bg="bg", height=30, **kw):
        return PillButton(
            parent, self.app.themer, self.app.scale, text, command, kind=kind,
            font=self.app.fonts.small if kind != "primary" else self.app.fonts.bold,
            parent_bg=parent_bg, height=height, **kw,
        )  # fmt: skip

    def _build(self) -> None:
        app, s = self.app, self.app.scale
        outer = app._frame(self, bg="bg")
        outer.pack(fill="both", expand=True, padx=int(28 * s), pady=int(10 * s))
        outer.columnconfigure(2, weight=1)
        outer.rowconfigure(0, weight=1)

        # -- list of watermarks
        left = app._frame(outer, bg="bg")
        left.grid(row=0, column=0, sticky="ns", padx=(0, int(16 * s)))
        self._say("title", left, tr("Watermarks"), {"anchor": "w"},
                  role="text", bg="bg", font=app.fonts.heading)  # fmt: skip
        self._say(
            "hint", left, tr(self.LIST_HINT), {"anchor": "w", "pady": (2, int(8 * s))},
            bg="bg", justify="left", wraplength=int(230 * s),
        )  # fmt: skip

        def button(key, home, text, command, kind="secondary", **pack):
            self._put(key, home, lambda m: self._button(m, text, command, kind=kind), **pack)

        row = app._frame(left, bg="bg")
        row.pack(fill="x", pady=(0, int(6 * s)))
        beside = {"side": "left", "padx": (0, 6)}
        button("copy", row, tr("Copy"), self._duplicate, **beside)
        button("remove", row, tr("Remove"), self._remove, "danger", **beside)
        button("clear", row, tr("Clear all"), self._clear_all, "danger", side="left")
        row = app._frame(left, bg="bg")
        row.pack(fill="x", pady=(0, int(8 * s)))
        button("import", row, tr("Import…"), self._import, **beside)
        button("export", row, tr("Export…"), self._export, side="left")
        if self.SHOW_PDF_TOOLS:
            row = app._frame(left, bg="bg")
            row.pack(fill="x", pady=(0, int(8 * s)))
            button("pdf", row, tr("Add to an existing PDF…"), self._add_to_existing_pdf,
                   side="left")  # fmt: skip

        def listbox(master):
            if is_rtl():
                return RtlList(master, app.fonts.base)
            return tk.Listbox(
                master, width=28, height=14, activestyle="none", exportselection=False,
                relief="flat", bd=0, highlightthickness=1, font=app.fonts.base,
            )  # fmt: skip

        self.listbox = self._put("list", left, listbox, fill="both", expand=True)
        app.themer.track(
            self.listbox, bg="surface", fg="text", selectbackground="accent",
            selectforeground="accent_text", highlightbackground="border", highlightcolor="border",
        )  # fmt: skip
        self.listbox.bind("<<ListboxSelect>>", self._on_list_select)
        self.listbox.bind("<Button-1>", self._on_list_click, add="+")

        # -- form
        middle = app._frame(outer, bg="bg")
        middle.grid(row=0, column=1, sticky="ns", padx=(0, int(16 * s)))
        middle.configure(width=int(380 * s))
        middle.grid_propagate(False)
        middle.rowconfigure(0, weight=1)
        middle.columnconfigure(0, weight=1)
        scroller = ScrollFrame(middle, app.themer)
        scroller.grid(row=0, column=0, sticky="nsew")
        card = Card(scroller.inner, app.themer, s, pad=16)
        card.pack(fill="x", padx=(0, int(4 * s)))
        self.form = card.body
        self._build_form(self.form)

        # -- preview + buttons
        right = app._frame(outer, bg="bg")
        right.grid(row=0, column=2, sticky="nsew")
        right.rowconfigure(0, weight=1)
        right.columnconfigure(0, weight=1)
        self._build_right(right)

    def _build_right(self, right: tk.Frame) -> None:
        app, s = self.app, self.app.scale
        def cell(row: int, **grid) -> tk.Frame:
            frame = app._frame(right, bg="bg")
            frame.grid(row=row, column=0, **grid)
            return frame

        picture = cell(0, sticky="nsew")
        self.preview = self._put(
            "preview.picture", picture,
            lambda m: tk.Canvas(m, highlightthickness=0, bd=0), fill="both", expand=True,
        )  # fmt: skip
        app.themer.track(self.preview, bg="bg")
        self.preview.bind("<Configure>", lambda _e: self._schedule_preview(), add="+")
        self.caption = self._say(
            "preview.caption", cell(1, sticky="w", pady=(int(8 * s), 0)),
            tr("Preview of the selected watermark on a sample page"), bg="bg",
        )  # fmt: skip
        self.error = self._say(
            "preview.error", cell(2, sticky="w", pady=(int(6 * s), 0)), "",
            role="danger", bg="bg", justify="left",
        )  # fmt: skip
        self.caption_saved = self._say(
            "preview.saved", cell(3, sticky="w", pady=(int(4 * s), 0)),
            tr("Changes are saved automatically."), bg="bg",
        )  # fmt: skip

    def _build_form(self, f: tk.Frame) -> None:
        app, s = self.app, self.app.scale
        font = app.fonts
        digits = (self.register(lambda v: v == "" or v.isdigit()), "%P")
        signed = (self.register(lambda v: v in ("", "-") or v.lstrip("-").isdigit()), "%P")

        def spin(parent, var, low, high, step=1, width=6, vcmd=digits):
            box = ttk.Spinbox(
                parent, from_=low, to=high, increment=step, textvariable=var, width=width,
                style="Field.TSpinbox", validate="key", validatecommand=vcmd, font=font.base,
            )  # fmt: skip
            box.bind("<FocusOut>", lambda _e: self._load_form(self.current()))
            box.bind("<Return>", lambda _e: self._load_form(self.current()))
            return box

        self.vars = {
            "number": tk.StringVar(), "text": tk.StringVar(), "color": tk.StringVar(),
            "image": tk.StringVar(), "opacity": tk.StringVar(), "size_percent": tk.StringVar(),
            "rotation": tk.StringVar(), "margin": tk.StringVar(),
        }  # fmt: skip
        for var in self.vars.values():
            var.trace_add("write", lambda *_a: self._on_change())

        # the most visible control: it is always at the top
        top = app._frame(f)
        top.pack(fill="x", pady=(0, 12))
        self._put("reset", top, lambda m: self._button(
            m, tr("Reset to default"), self._reset_defaults, parent_bg="surface", height=40
        ), side="right", padx=(8, 0))  # fmt: skip
        self._put("add", top, lambda m: self._button(
            m, tr("Add another watermark"), self._add, kind="primary", parent_bg="surface",
            height=40,
        ), side="left", fill="x", expand=True)  # fmt: skip

        use_row = app._frame(f)
        use_row.pack(fill="x", pady=(0, 10))
        self._say("use.text", use_row, tr("Use this watermark"), {"side": "left"}, role="text")
        self.use_switch = self._put(
            "use.switch", use_row,
            lambda m: Switch(m, app.themer, s, True, self._on_use_toggled), side="right",
        )  # fmt: skip

        row = app._frame(f)
        if self.SHOW_PDF_TOOLS:  # a single picture has no pages: the row stays unseen
            self._say("page.label", f, tr("Show on page"), {"anchor": "w"})
            row.pack(fill="x", pady=(3, 10))
        self.page_seg = self._put("page.switch", row, lambda m: Segmented(
            m, app.themer, s, [(v, tr(t)) for v, t in PAGE_OPTIONS], "first", self._on_page,
            font.small, even=False,  # leaves room for the page number box
        ), side="left")  # fmt: skip
        self.number_spin = self._put(
            "page.number", row, lambda m: spin(m, self.vars["number"], 1, 100000, width=6),
            side="left", padx=(8, 0),
        )  # fmt: skip

        self._say("type.label", f, tr("Type"), {"anchor": "w"})
        self.kind_seg = self._put("type.switch", f, lambda m: Segmented(
            m, app.themer, s, [(v, tr(t)) for v, t in KIND_OPTIONS], "text", self._on_kind,
            font.small,
        ), anchor="w", pady=(3, 10))  # fmt: skip

        # -- text watermark
        self.text_box = app._frame(f)
        self.text_box.pack(fill="x")
        box = self.text_box
        self._say("text.label", box, tr("Text (Enter starts a new line)"), {"anchor": "w"})
        self.text_widget = self._put(
            "text.box", box, lambda m: RtlTextBox(m, app, self._text_changed),
            fill="x", pady=(3, 6),
        )  # fmt: skip
        self._say("color.label", box, tr("Color"), {"anchor": "w"})
        color_row = app._frame(box)
        color_row.pack(fill="x", pady=(3, 4))
        self.swatch = self._put("color.swatch", color_row, lambda m: tk.Canvas(
            m, width=int(34 * s), height=int(30 * s), highlightthickness=1, bd=0,
            cursor="hand2",
        ), side="left")  # fmt: skip
        app.themer.track(self.swatch, highlightbackground="border")
        self.swatch.bind("<Button-1>", lambda _e: self._pick_color())
        self._put("color.box", color_row, lambda m: ttk.Entry(
            m, textvariable=self.vars["color"], style="Field.TEntry", font=font.base, width=10,
        ), side="left", padx=(8, 8))  # fmt: skip
        self._say("color.help", color_row, tr("Click the box to choose"), {"side": "left"})
        self._say("font.label", box, tr("Font"), {"anchor": "w", "pady": (8, 0)})
        font_row = app._frame(box)
        font_row.pack(fill="x", pady=(3, 0))
        self.font_var = tk.StringVar(value=self.AUTO_FONT)
        self.font_combo = self._put(
            "font.list", font_row, lambda m: app._combo(m, self.font_var, [self.AUTO_FONT]),
            side="left", fill="x", expand=True,
        )  # fmt: skip
        self.font_combo.bind("<<ComboboxSelected>>", self._on_font_selected)
        self._put("font.browse", font_row, lambda m: self._button(
            m, tr("Browse…"), self._browse_font, parent_bg="surface"
        ), side="left", padx=(8, 0))  # fmt: skip
        hint = app._frame(box) if self.SHOW_PDF_TOOLS else None  # shown only when needed

        def warning(master):
            return app._label(
                master, "", role="danger", font=font.small, justify="left",
                wraplength=int(330 * s),
            )  # fmt: skip

        if hint is None:
            self.font_hint = warning(box)
        else:
            self.font_hint = app._shows_in(
                app._piece("watermarks.font.warning", hint, warning), hint
            )

        # -- image watermark
        self.image_box = app._frame(f)
        self._say("image.label", self.image_box, tr("Image (PNG, JPG or WebP)"), {"anchor": "w"})
        image_row = app._frame(self.image_box)
        image_row.pack(fill="x", pady=(3, 0))
        image_text = tk.StringVar()  # what is typed; "image" changes only once it is entered
        self.vars["image"].trace_add(
            "write", lambda *_a: image_text.set(self.vars["image"].get())
        )
        self.image_path_box = self._put("image.box", image_row, lambda m: PathBox(
            m, app, image_text, shown=self.vars["image"].get,
            apply=lambda path: self._edit(image_path=path), kind="file",
        ), side="left", fill="x", expand=True)  # fmt: skip
        self._put("image.browse", image_row, lambda m: self._button(
            m, tr("Browse…"), self._browse, parent_bg="surface"
        ), side="left", padx=(8, 0))  # fmt: skip

        self.position_home = app._frame(f)  # the text or image part is put before it
        self.position_home.pack(fill="x", pady=(12, 0))
        self._say("position.label", self.position_home, tr("Position"), {"anchor": "w"})
        self.position_grid = self._put(
            "position.grid", f,
            lambda m: PositionGrid(m, app, "bottom_right", self._on_position),
            anchor="w", pady=(4, 0),
        )  # fmt: skip

        self._say("size.label", f, tr("Size"), {"anchor": "w", "pady": (12, 0)})
        self.size_seg = self._put("size.switch", f, lambda m: Segmented(
            m, app.themer, s, [(v, tr(t)) for v, t in SIZE_OPTIONS], "medium", self._on_size,
            font.small,
        ), anchor="w", pady=(3, 0))  # fmt: skip
        custom_row = app._frame(f)
        custom_row.pack(fill="x", pady=(6, 0))
        self.size_spin = self._put(
            "size.number", custom_row,
            lambda m: spin(m, self.vars["size_percent"], 5, 100, width=5), side="left",
        )  # fmt: skip
        self._say("size.help", custom_row, tr("% of the page width (Custom)"),
                  {"side": "left", "padx": (8, 0)})  # fmt: skip

        grid = app._frame(f)
        grid.pack(fill="x", pady=(12, 0))
        for column, (key, label, low, high, step, vcmd) in enumerate(
            [("opacity", tr("Opacity %"), wm.MIN_OPACITY, 100, 5, digits),
             ("rotation", tr("Rotation °"), -180, 180, 5, signed),
             ("margin", tr("Margin %"), 0, 25, 1, digits)]
        ):  # fmt: skip
            cell = app._frame(grid)
            cell.grid(row=0, column=column, sticky="w", padx=(0, 10))
            self._say(f"{key}.label", cell, label, {"anchor": "w"})
            self._put(
                f"{key}.box", cell,
                lambda m, v=self.vars[key], lo=low, hi=high, st=step, c=vcmd: spin(
                    m, v, lo, hi, st, width=6, vcmd=c
                ),
                pady=(3, 0),
            )  # fmt: skip

    # ------------------------------------------------------------------ state

    def leave_check(self, retry) -> bool:
        return self.image_path_box.commit(retry)

    def current(self) -> wm.WatermarkRule | None:
        if self.index is None or self.index >= len(self.rules):
            return None
        return self.rules[self.index]

    def _list_label(self, rule: wm.WatermarkRule) -> str:
        return f"{CHECKED if rule.enabled else UNCHECKED}  {wm.describe_rule(rule)}"

    def _refresh_list(self) -> None:
        self.listbox.delete(0, "end")
        for rule in self.rules:
            self.listbox.insert("end", self._list_label(rule))
        if self.index is not None and self.index < len(self.rules):
            self.listbox.selection_set(self.index)

    def _select(self, index: int | None) -> None:
        self.index = index
        self._refresh_list()
        self._load_form(self.current())

    def _on_list_select(self, _event: tk.Event) -> None:
        selection = self.listbox.curselection()
        if selection and selection[0] != self.index:
            self.index = selection[0]
            self._load_form(self.current())

    def _on_list_click(self, event: tk.Event) -> None:
        """Clicking the tick box in front of a row switches that watermark on or off."""
        index = self.listbox.nearest(event.y)
        bbox = self.listbox.bbox(index) if self.rules else None
        if bbox and index < len(self.rules) and (
            self.listbox.winfo_width() - event.x if is_rtl() else event.x
        ) <= int(30 * self.app.scale):
            self.rules[index].enabled = not self.rules[index].enabled
            self.index = index
            self._refresh_list()
            self._load_form(self.current())
            self._autosave()

    def _remembered(self) -> dict:
        """The look new watermarks start from."""
        look = dict(self.app.watermark_last_style)
        if not look.get("font_path"):
            look["font_path"] = wm.default_font_path()  # Arial, where it is installed
        return look

    def _new_rule(self) -> wm.WatermarkRule:
        remembered = self._remembered()
        remembered.update(text="Watermark")
        return wm.WatermarkRule("first", 1, wm.style_from_dict(remembered))

    def _add(self) -> None:
        self.rules.append(self._new_rule())
        self._select(len(self.rules) - 1)
        self._autosave()

    def _duplicate(self) -> None:
        rule = self.current()
        if rule is not None:
            self.rules.append(copy.deepcopy(rule))
            self._select(len(self.rules) - 1)
            self._autosave()

    def _remove(self) -> None:
        if self.index is None:
            return
        del self.rules[self.index]
        self._select(min(self.index, len(self.rules) - 1) if self.rules else None)
        self._autosave()

    def _clear_all(self) -> None:
        if not self.rules:
            return

        def answered(key: str) -> None:
            if key == "clear" and self.winfo_exists():
                self.rules.clear()
                self._select(None)
                self._autosave()

        count = len(self.rules)
        Dialog(
            self.app, tr("Remove all watermarks"),
            tr('This removes all {n} watermarks from the list.', n=count),
            [(tr("Cancel"), "no", "secondary"), (tr("Remove all"), "clear", "primary")],
            default="no", cancel="no", heading=tr("Remove every watermark?"), on_result=answered,
            parent=self,
        )  # fmt: skip

    def _reset_defaults(self) -> None:
        def answered(key: str) -> None:
            if key != "reset" or not self.winfo_exists():
                return
            self._set_last_style({})
            target = self._ensure_rule()
            keep = target.style
            target.style = wm.WatermarkStyle(
                text=keep.text, kind=keep.kind, image_path=keep.image_path,
                font_path=wm.default_font_path(),
            )
            self._select(self.index)
            self._autosave()

        Dialog(
            self.app, tr("Reset to default"),
            tr("Position, size, opacity, rotation, margin, color and font go back to "
            "their defaults. The text or image, the page and your saved colors stay."),
            [(tr("Cancel"), "no", "secondary"), (tr("Reset"), "reset", "primary")],
            default="no", cancel="no", heading=tr("Reset this watermark?"), on_result=answered,
            parent=self,
        )  # fmt: skip

    def _load_form(self, rule: wm.WatermarkRule | None) -> None:
        """Show `rule` in the form (an empty list shows the remembered look, ready to edit)."""
        self._loading = True
        try:
            if rule is None:
                style = wm.style_from_dict(self._remembered())
            else:
                style = rule.style
            self.page_seg.set_value(rule.page if rule else "first")
            self.kind_seg.set_value(style.kind)
            self.size_seg.set_value(style.size)
            self.position_grid.set(style.position)
            self.use_switch.set(rule.enabled if rule else True)
            self.font_path = style.font_path
            self.font_var.set(self._font_label(style.font_path))
            if self.text_widget.get_text() != style.text:
                self.text_widget.set_text(style.text)
            values = {
                "number": str(rule.number if rule else 1), "text": style.text, "color": style.color,
                "image": style.image_path, "opacity": str(style.opacity),
                "size_percent": f"{style.size_percent:g}", "rotation": f"{style.rotation:g}",
                "margin": f"{style.margin_percent:g}",
            }  # fmt: skip
            for key, value in values.items():
                if self.vars[key].get() != value:
                    self.vars[key].set(value)
        finally:
            self._loading = False
        self._update_visibility(style, rule)
        self._update_font_hint()
        self._schedule_preview()

    def _update_visibility(self, style: wm.WatermarkStyle, rule: wm.WatermarkRule | None) -> None:
        self.number_spin.configure(state="normal" if rule and rule.page == "number" else "disabled")
        self.size_spin.configure(state="normal" if style.size == "custom" else "disabled")
        self.text_box.pack_forget()
        self.image_box.pack_forget()
        target = self.text_box if style.kind == "text" else self.image_box
        target.pack(fill="x", before=self.position_home)
        self.swatch.configure(bg=style.color)

    # ------------------------------------------------------------------ edits

    def _ensure_rule(self) -> wm.WatermarkRule:
        """Editing any option with an empty list creates a watermark from the form as shown."""
        rule = self.current()
        if rule is not None:
            return rule
        v = {key: var.get().strip() for key, var in self.vars.items()}
        style = wm.style_from_dict(
            {
                "kind": self.kind_seg.value, "text": self.text_widget.get_text(),
                "color": v["color"], "image_path": v["image"],
                "font_path": self.font_path, "position": self.position_grid.value,
                "opacity": v["opacity"] or None, "size": self.size_seg.value,
                "size_percent": v["size_percent"] or None,
                "rotation": v["rotation"] if v["rotation"] not in ("", "-") else 0,
                "margin_percent": v["margin"] or None,
            }
        )  # fmt: skip
        number = int(v["number"]) if v["number"].isdigit() and int(v["number"]) > 0 else 1
        rule = wm.WatermarkRule(self.page_seg.value, number, style, self.use_switch.get())
        self.rules.append(rule)
        self.index = len(self.rules) - 1
        self._refresh_list()
        return rule

    def _remember(self, style: wm.WatermarkStyle) -> None:
        """New watermarks start from the last look you used (also after clearing the list)."""
        data = {k: v for k, v in asdict(style).items() if k not in NOT_REMEMBERED}
        self._set_last_style(data)

    def _set_last_style(self, data: dict) -> None:
        self.app.set_watermark_last_style(data)

    def _on_change(self) -> None:
        if self._loading:
            return
        rule = self._ensure_rule()
        v = {key: var.get().strip() for key, var in self.vars.items()}
        data = asdict(rule.style)
        data.update(
            text=self.text_widget.get_text(), color=v["color"], image_path=v["image"],
            opacity=v["opacity"] or rule.style.opacity,
            size_percent=v["size_percent"] or rule.style.size_percent,
            rotation=v["rotation"] if v["rotation"] not in ("", "-") else rule.style.rotation,
            margin_percent=v["margin"] or rule.style.margin_percent,
        )  # fmt: skip
        rule.style = wm.style_from_dict(data)
        if v["number"].isdigit():
            rule.number = max(1, int(v["number"]))
        self._remember(rule.style)
        self._update_visibility(rule.style, rule)
        self._update_list_label()
        self._update_font_hint()
        self._schedule_preview()
        self._autosave()

    def _text_changed(self, text: str) -> None:
        """The person typed in the text box: mirror it into the form model."""
        self.vars["text"].set(text)
        self._on_change()

    def _update_list_label(self) -> None:
        if self.index is None:
            return
        self.listbox.delete(self.index)
        self.listbox.insert(self.index, self._list_label(self.rules[self.index]))
        self.listbox.selection_set(self.index)

    def _edit(self, **changes) -> None:
        rule = self._ensure_rule()
        for key, value in changes.items():
            if key == "page":
                rule.page = value
            elif key == "enabled":
                rule.enabled = value
            else:
                setattr(rule.style, key, value)
        self._remember(rule.style)
        self._load_form(rule)
        self._update_list_label()
        self._autosave()

    def _on_page(self, value: str) -> None:
        self._edit(page=value)

    def _on_kind(self, value: str) -> None:
        self._edit(kind=value)

    def _on_size(self, value: str) -> None:
        self._edit(size=value)

    def _on_position(self, value: str) -> None:
        self._edit(position=value)

    def _on_use_toggled(self, value: bool) -> None:
        if self._loading:
            return
        self._edit(enabled=bool(value))

    def _pick_color(self) -> None:
        current = self.current()
        color = current.style.color if current else wm.normalize_color(self.vars["color"].get())
        ColorPicker(self.app, color, lambda picked: self._edit(color=picked), parent=self)

    # -- font panel --------------------------------------------------------------

    def _font_label(self, path: str) -> str:
        if not path:
            return self.AUTO_FONT
        for name, known in self._font_map.items():
            if known == path:
                return name
        return os.path.basename(path)

    def _poll_fonts(self) -> None:
        try:
            fonts = self._fonts_queue.get_nowait()
        except queue.Empty:
            if self.winfo_exists():
                self.after(150, self._poll_fonts)
            return
        self._font_map = dict(fonts)
        self.font_combo.configure(values=[self.AUTO_FONT, *self._font_map])
        self.font_var.set(self._font_label(self.font_path))
        self.app._style_combos()

    def _on_font_selected(self, _event: tk.Event) -> None:
        name = self.font_var.get()
        self._edit(font_path="" if name == self.AUTO_FONT else self._font_map.get(name, ""))

    def _browse_font(self) -> None:
        path = filedialog.askopenfilename(
            parent=self.winfo_toplevel(), title=tr("Choose a font file"),
            filetypes=[(tr("Fonts"), "*.ttf *.otf *.ttc"), (tr("All files"), "*.*")],
        )  # fmt: skip
        if path:
            self._edit(font_path=path)

    def _browse(self) -> None:
        path = filedialog.askopenfilename(
            parent=self.winfo_toplevel(), title=tr("Choose a watermark image"),
            filetypes=[(tr("Images"), "*.png *.jpg *.jpeg *.webp"), (tr("All files"), "*.*")],
        )  # fmt: skip
        if path:
            self._edit(image_path=path)

    # -- sharing ------------------------------------------------------------------

    def _export(self) -> None:
        rule = self.current()
        if rule is None:
            self.error.configure(text=tr("Select a watermark to export."))
            return
        path = filedialog.asksaveasfilename(
            parent=self.winfo_toplevel(), title=tr("Export watermark"), defaultextension=".bswm",
            filetypes=[(tr("BookScreenshot watermark"), "*.bswm")],
            initialfile=((rule.style.text.strip().splitlines() or [""])[0][:30]) or "watermark",
        )  # fmt: skip
        if not path:
            return
        try:
            wm.export_rule(rule, path)
            self.error.configure(text="")
        except (OSError, ValueError) as exc:
            self.error.configure(text=tr('Could not export: {error}', error=exc))

    def _import(self) -> None:
        paths = filedialog.askopenfilenames(
            parent=self.winfo_toplevel(), title=tr("Import watermarks"),
            filetypes=[(tr("BookScreenshot watermark"), "*.bswm"), (tr("All files"), "*.*")],
        )  # fmt: skip
        problems = []
        for path in paths:
            try:
                self.rules.append(wm.import_rule(path, self.app.watermark_images_dir()))
            except (OSError, ValueError) as exc:
                problems.append(f"{os.path.basename(path)}: {exc}")
        if paths:
            self._select(len(self.rules) - 1 if self.rules else None)
            self._autosave()
        self.error.configure(text="\n".join(problems))

    # ------------------------------------------------------------------ preview

    def _on_theme(self, _palette: dict[str, str]) -> None:
        try:
            self.swatch.configure(highlightbackground=self.app.themer.p["border"])
            self._schedule_preview()
        except tk.TclError:
            pass

    def _schedule_preview(self) -> None:
        if self._preview_job is None:
            self._preview_job = self.after(100, self._draw_preview)

    def _draw_preview(self) -> None:
        self._preview_job = None
        if not self.winfo_exists():
            return
        self._draw_page_preview()

    def _draw_page_preview(self) -> None:
        canvas = self.preview
        canvas.delete("all")
        width, height = canvas.winfo_width(), canvas.winfo_height()
        if width < 20 or height < 20:
            return
        rule = self.current()
        try:
            image = wm.apply_rules(self.sample, [rule] if rule else [])
        except Exception:
            image = self.sample
        scale = min(width / image.width, height / image.height, 1.5)
        shown = image.resize((max(1, int(image.width * scale)), max(1, int(image.height * scale))))
        self._photo = ImageTk.PhotoImage(shown)
        x, y = (width - shown.width) // 2, (height - shown.height) // 2
        canvas.create_image(x, y, anchor="nw", image=self._photo)
        canvas.create_rectangle(
            x, y, x + shown.width - 1, y + shown.height - 1, outline=self.app.themer.p["border"]
        )  # fmt: skip

    def _update_font_hint(self) -> None:
        """Say so when the chosen font has no letters for the text (they would be boxes)."""
        rule = self.current()
        text = self.text_widget.get_text()
        shows = (
            rule is None
            or rule.style.kind != "text"
            or wm.font_shows_text(self.font_path, text)
        )
        if shows:
            self.font_hint.pack_forget()
            return
        self.font_hint.configure(
            text=tr("This font has no letters for this text, so boxes are shown instead. "
            "Choose a font that supports Persian, such as Arial.")
        )
        self.font_hint.pack(anchor="w", pady=(6, 0))

    # ------------------------------------------------------------------ save

    def _first_problem(self, only_ticked: bool = False) -> tuple[int, str] | None:
        """(index, message) of the first watermark that is not complete, if any."""
        for number, rule in enumerate(self.rules, start=1):
            if only_ticked and not rule.enabled:
                continue
            style = rule.style
            if style.kind == "text" and not style.text.strip():
                return number - 1, tr('Watermark {n} has no text.', n=number)
            if style.kind == "image" and not style.image_path:
                return number - 1, tr('Watermark {n}: choose an image.', n=number)
        return None

    # -- watermarking an existing PDF -------------------------------------------------

    def _add_to_existing_pdf(self) -> None:
        """Copy a chosen PDF with the ticked watermarks added; the original is never changed."""

        problem = self._first_problem(only_ticked=True)
        if problem:
            self._select(problem[0])
            self.error.configure(text=problem[1])
            return
        if not any(rule.enabled for rule in self.rules):
            self.error.configure(text=tr("Tick at least one watermark in the list first."))
            return
        self.error.configure(text="")
        self._choose_pdf_and_run()

    def _choose_pdf_and_run(self) -> None:
        from ..downloads import InstallResult
        from ..watermark_pdf import PdfWatermarkError, watermark_existing_pdf
        from .settings_window import InstallDialog

        source = filedialog.askopenfilename(
            parent=self.winfo_toplevel(), title=tr("Choose the PDF to watermark"),
            filetypes=[(tr("PDF files"), "*.pdf"), (tr("All files"), "*.*")],
        )  # fmt: skip
        if not source:
            return
        stem = os.path.splitext(os.path.basename(source))[0]
        destination = filedialog.asksaveasfilename(
            parent=self.winfo_toplevel(), title=tr("Save the watermarked copy as"),
            defaultextension=".pdf",
            filetypes=[(tr("PDF files"), "*.pdf")], initialdir=os.path.dirname(source),
            initialfile=f"{stem} - watermarked.pdf",
        )  # fmt: skip
        if not destination:
            return
        rules = [r for r in copy.deepcopy(self.rules) if r.enabled]

        def work(report) -> InstallResult:
            try:
                result = watermark_existing_pdf(source, destination, rules, report)
            except PdfWatermarkError as exc:
                return InstallResult(False, str(exc))
            except Exception as exc:  # keep the app alive whatever the PDF contains
                return InstallResult(
                    False, tr('The PDF could not be watermarked: {error}', error=exc)
                )  # fmt: skip
            pages = ", ".join(str(n) for n in result.applied_pages)
            message = tr(
                'Saved {path}\nWatermark added to page(s) {pages}.', path=destination, pages=pages
            )  # fmt: skip
            if result.warnings:
                message += "\n" + "\n".join(result.warnings)
            return InstallResult(True, message)

        InstallDialog(
            self.app, title=tr("Watermark a PDF"), parent=self.winfo_toplevel(), work=work
        )  # fmt: skip
