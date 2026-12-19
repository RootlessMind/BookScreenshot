"""Persian interface text, drawn by the app itself.

Windows joins the letters in a Tk label but can place the words left to right, so right-to-left
text is drawn as a picture with the same engine the text boxes use (`rtl`, `textdraw`).
"""

from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from typing import Any

from PIL import Image, ImageDraw, ImageFont, ImageTk

from .. import rtl, textdraw
from .. import watermark as wm
from ..i18n import is_rtl

_FONTS: dict[tuple[int, bool], ImageFont.FreeTypeFont] = {}


def _needs_drawing(text: str) -> bool:
    return is_rtl() and rtl.has_rtl(text)


def _font(widget: tk.Misc, font: Any) -> ImageFont.FreeTypeFont:
    spec = tkfont.Font(root=widget, font=font).actual()
    size, bold = int(spec["size"]), spec["weight"] == "bold"
    pixels = -size if size < 0 else round(size * widget.winfo_fpixels("1i") / 72)
    if (pixels, bold) not in _FONTS:
        names = (("segoeuib.ttf", "tahomabd.ttf", "DejaVuSans-Bold.ttf") if bold
                 else ("segoeui.ttf", "tahoma.ttf", "DejaVuSans.ttf"))  # fmt: skip
        for name in names:
            try:
                loaded = ImageFont.truetype(name, pixels, layout_engine=ImageFont.Layout.BASIC)
                break
            except OSError:
                continue
        else:
            loaded = wm.load_font(pixels, "", True)
        _FONTS[pixels, bold] = loaded
    return _FONTS[pixels, bold]


def _visual(line: str) -> str:
    if not rtl.has_rtl(line):
        return line  # a path or a number keeps its own order
    return "".join(cell.glyph for cell in rtl.layout_line(line, force_rtl=True)[0])


def _width(line: str, font: ImageFont.FreeTypeFont) -> float:
    return textdraw.line_width(_visual(line), font)


def _wrap(text: str, font: ImageFont.FreeTypeFont, limit: int) -> list[str]:
    lines: list[str] = []
    for paragraph in text.split("\n"):
        line = ""
        for word in paragraph.split(" "):
            longer = f"{line} {word}" if line else word
            if limit and line and _width(longer, font) > limit:
                lines.append(line)
                line = word
            else:
                line = longer
        lines.append(line)
    return lines


def render(widget: tk.Misc, text: str, font: Any, color: str, limit: int = 0,
           pad: tuple[int, int] = (0, 0), center: bool = False) -> Any:  # fmt: skip
    """`text` as a picture with a clear background, its lines aligned to the right."""
    # Tk knows color names that Pillow does not (Windows: "SystemButtonText")
    red, green, blue = (part >> 8 for part in widget.winfo_rgb(color))
    color = f"#{red:02x}{green:02x}{blue:02x}"
    face = _font(widget, font)
    lines = _wrap(text, face, limit)
    step = sum(face.getmetrics())
    above, below = textdraw.extra_room(text.replace("\n", " "), face)
    width = max(1, int(max(_width(line, face) for line in lines)) + 2)
    image = Image.new("RGBA", (width, step * len(lines) + above + below), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    for number, line in enumerate(lines):
        x = width - 1 - _width(line, face)
        if center:
            x = (width - _width(line, face)) / 2
        textdraw.draw_text(draw, (x, above + number * step), _visual(line), face, color)
    padded = Image.new("RGBA", (width + 2 * pad[0], image.height + 2 * pad[1]), (0, 0, 0, 0))
    padded.paste(image, pad)
    return ImageTk.PhotoImage(padded, master=widget)


def measure(widget: tk.Misc, text: str, font: tkfont.Font) -> int:
    if not _needs_drawing(text):
        return font.measure(text)
    return int(_width(text, _font(widget, font))) + 2


def canvas_text(canvas: tk.Canvas, x: float, y: float, **options: Any) -> int:
    """`canvas.create_text` that also gets right-to-left text right."""
    text = str(options.get("text", ""))
    if not _needs_drawing(text):
        return canvas.create_text(x, y, **options)
    key = (text, options["fill"], str(options["font"]))
    photos = canvas.__dict__.setdefault("_rtl_photos", {})
    if key not in photos:
        photos[key] = render(canvas, text, options["font"], options["fill"])
    return canvas.create_image(x, y, image=photos[key], anchor=options.get("anchor", "center"))


class UiLabel(tk.Label):
    """A `tk.Label` that draws right-to-left text itself."""

    def __init__(self, parent: tk.Misc, **options: Any):
        super().__init__(parent)
        self._text = ""
        self._photo: Any = None
        self.configure(**options)

    def configure(self, cnf=None, **kwargs):  # type: ignore[override]
        if isinstance(cnf, str) or (cnf is None and not kwargs):
            return super().configure(cnf)
        kwargs = {**(cnf or {}), **kwargs}
        if "text" in kwargs:
            self._text = str(kwargs["text"])
        super().configure(**kwargs)
        if is_rtl() and {"text", "fg", "font", "wraplength", "justify"} & kwargs.keys():
            if rtl.has_rtl(self._text):
                limit = self.winfo_pixels(super().cget("wraplength"))
                # Tk ignores padx and pady around a picture: they are drawn into it
                pad = (self.winfo_pixels(super().cget("padx")),
                       self.winfo_pixels(super().cget("pady")))  # fmt: skip
                self._photo = render(
                    self, self._text, super().cget("font"), str(super().cget("fg")), limit, pad,
                    center=str(super().cget("justify")) == "center",
                )  # fmt: skip
                super().configure(image=self._photo, text="")
            else:
                self._photo = None
                super().configure(image="", text=self._text)
        return None

    config = configure

    def cget(self, key: str):  # type: ignore[override]
        return self._text if key == "text" else super().cget(key)


class RtlList(tk.Canvas):
    """The few `tk.Listbox` features the watermark list uses, for right-to-left rows.

    A row is a check mark, two spaces and its text; the mark goes at the right.
    """

    def __init__(self, parent: tk.Misc, font: Any, **options: Any):
        super().__init__(parent, width=240, height=280, bd=0, highlightthickness=1)
        self._font, self._rows, self._selected = font, [], None
        self._colors = {"fg": "#000000", "selectbackground": "#cccccc",
                        "selectforeground": "#000000"}  # fmt: skip
        self.bind("<Button-1>", self._click)
        self.bind("<Configure>", lambda _e: self._paint())
        self.bind("<MouseWheel>", lambda e: self.yview_scroll(-1 if e.delta > 0 else 1, "units"))

    def configure(self, cnf=None, **kwargs):  # type: ignore[override]
        for name in self._colors.keys() & kwargs.keys():
            self._colors[name] = kwargs.pop(name)
        result = super().configure(cnf, **kwargs) if cnf or kwargs else None
        if hasattr(self, "_rows"):
            self._paint()
        return result

    config = configure

    def _step(self) -> int:
        return tkfont.Font(root=self, font=self._font).metrics("linespace") + 8

    def _paint(self) -> None:
        super().delete("all")
        step, width = self._step(), self.winfo_width()
        for number, row in enumerate(self._rows):
            top, chosen = number * step, number == self._selected
            if chosen:
                self.create_rectangle(
                    0, top, width, top + step, width=0, fill=self._colors["selectbackground"]
                )  # fmt: skip
            color = self._colors["selectforeground" if chosen else "fg"]
            mark, _, text = row.partition("  ")
            middle = top + step // 2
            self.create_text(width - 8, middle, text=mark, anchor="e", font=self._font,
                             fill=color)  # fmt: skip
            canvas_text(self, width - 30, middle, text=text, anchor="e", font=self._font,
                        fill=color)  # fmt: skip
        super().configure(
            scrollregion=(0, 0, width, max(self.winfo_height(), step * len(self._rows))),
            yscrollincrement=step,
        )  # fmt: skip

    def _click(self, event: tk.Event) -> None:
        if self._rows:
            self._selected = self.nearest(event.y)
            self._paint()
            self.event_generate("<<ListboxSelect>>")

    def delete(self, first: int, last: Any = None) -> None:  # type: ignore[override]
        if last == "end":
            del self._rows[first:]
        else:
            del self._rows[first]
        self._selected = None
        self._paint()

    def insert(self, index: Any, row: str) -> None:  # type: ignore[override]
        self._rows.insert(len(self._rows) if index == "end" else index, row)
        self._paint()

    def selection_set(self, index: int) -> None:
        self._selected = index
        self._paint()

    def curselection(self) -> tuple[int, ...]:
        return () if self._selected is None else (self._selected,)

    def nearest(self, y: int) -> int:
        return max(0, min(len(self._rows) - 1, int(self.canvasy(y) // self._step())))

    def bbox(self, index: int) -> tuple[int, int, int, int]:  # type: ignore[override]
        return (0, index * self._step(), self.winfo_width(), self._step())
