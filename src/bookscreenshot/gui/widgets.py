"""Small themed Tk widgets used by the BookScreenshot interface."""

from __future__ import annotations

import math
import re
import sys
import tkinter as tk
from collections.abc import Callable
from tkinter import font as tkfont
from tkinter import ttk
from typing import Any

from ..i18n import is_rtl, tr
from .rtl_draw import UiLabel, canvas_text, measure
from .theme import blend_colors

# ----------------------------------------------------------------------------
# Theme plumbing
# ----------------------------------------------------------------------------


class Themer:
    """Holds the active palette and re-applies it to every tracked widget."""

    def __init__(self, palette: dict[str, str]):
        self.p = palette
        self._items: list[tuple[tk.Misc, dict[str, str]]] = []
        self._hooks: list[Callable[[dict[str, str]], None]] = []

    def track(self, widget: tk.Misc, **options: str) -> tk.Misc:
        """Style `widget`; option values are palette keys (e.g. bg="surface")."""
        self._items.append((widget, options))
        self._apply_one(widget, options)
        return widget

    def hook(self, callback: Callable[[dict[str, str]], None]) -> None:
        self._hooks.append(callback)

    def unhook(self, callback: Callable[[dict[str, str]], None]) -> None:
        self._hooks = [item for item in self._hooks if item != callback]

    def _apply_one(self, widget: tk.Misc, options: dict[str, str]) -> None:
        if options:
            widget.configure(**{name: self.p[key] for name, key in options.items()})

    def apply(self, palette: dict[str, str]) -> None:
        self.p = palette
        alive: list[tuple[tk.Misc, dict[str, str]]] = []
        for widget, options in self._items:
            try:
                if not widget.winfo_exists():
                    continue
                self._apply_one(widget, options)
                retheme = getattr(widget, "retheme", None)
                if retheme:
                    retheme()
                alive.append((widget, options))
            except tk.TclError:
                continue
        self._items = alive
        for callback in list(self._hooks):
            try:
                callback(palette)
            except tk.TclError:
                self._hooks.remove(callback)


class Fonts:
    def __init__(self, root: tk.Misc):
        available = set(tkfont.families(root))
        family = "TkDefaultFont"
        for candidate in (
            "Segoe UI Variable Text",
            "Segoe UI",
            "SF Pro Text",
            "Helvetica Neue",
            "Inter",
            "DejaVu Sans",
            "Arial",
        ):
            if candidate in available:
                family = candidate
                break
        self.family = family
        for name in ("TkDefaultFont", "TkTextFont"):
            try:
                tkfont.nametofont(name, root=root).configure(family=family, size=10)
            except tk.TclError:
                pass

        def make(size: int, weight: str = "normal") -> tkfont.Font:
            return tkfont.Font(root=root, family=family, size=size, weight=weight)

        self.base = make(10)
        self.bold = make(10, "bold")
        self.small = make(9)
        self.small_bold = make(9, "bold")
        self.title = make(15, "bold")
        self.heading = make(12, "bold")
        self.big = make(24, "bold")


def ui_scale(root: tk.Misc) -> float:
    """Pixels per logical pixel (1.0 at 96 DPI)."""
    try:
        return max(1.0, float(root.winfo_fpixels("1i")) / 96.0)
    except tk.TclError:
        return 1.0


def has_focus(widget: tk.Misc) -> bool:
    try:
        return widget.focus_get() is widget
    except (KeyError, tk.TclError):
        return False


def round_rect_points(x0: float, y0: float, x1: float, y1: float, r: float) -> list[float]:
    return [
        x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r,
        x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1,
        x0, y1, x0, y1 - r, x0, y0 + r, x0, y0,
    ]  # fmt: skip


def configure_ttk(root: tk.Misc, p: dict[str, str], fonts: Fonts, scale: float) -> None:
    style = ttk.Style(root)
    if "clam" in style.theme_names():
        style.theme_use("clam")
    pad = (int(8 * scale), int(6 * scale))
    style.configure(
        ".", background=p["surface"], foreground=p["text"], font=fonts.base, borderwidth=0
    )

    flat = {
        "fieldbackground": p["field"],
        "foreground": p["text"],
        "background": p["field"],
        "bordercolor": p["border"],
        "lightcolor": p["field"],
        "darkcolor": p["field"],
        "insertcolor": p["text"],
        "arrowcolor": p["muted"],
        "selectbackground": p["accent"],
        "selectforeground": p["accent_text"],
        "padding": pad,
        "borderwidth": 1,
        "relief": "flat",
    }
    focus_map = {
        "bordercolor": [("focus", p["accent"]), ("hover", p["muted"])],
        "lightcolor": [("focus", p["field"])],
        "darkcolor": [("focus", p["field"])],
    }
    style.configure("Field.TEntry", **flat)
    style.map("Field.TEntry", **focus_map, fieldbackground=[("disabled", p["soft"])])

    style.configure("Field.TSpinbox", **flat, arrowsize=int(12 * scale))
    style.map(
        "Field.TSpinbox",
        **focus_map,
        background=[("active", p["soft_hover"]), ("!active", p["field"])],
    )

    style.configure("Field.TCombobox", **flat, arrowsize=int(14 * scale))
    style.map(
        "Field.TCombobox",
        **focus_map,
        fieldbackground=[("readonly", p["field"]), ("disabled", p["soft"])],
        selectbackground=[("readonly", p["field"])],
        selectforeground=[("readonly", p["text"])],
        background=[("active", p["soft_hover"]), ("!active", p["field"])],
        foreground=[("disabled", p["muted"])],
    )

    style.configure(
        "Slim.Horizontal.TProgressbar",
        troughcolor=p["soft"],
        background=p["accent"],
        bordercolor=p["soft"],
        lightcolor=p["accent"],
        darkcolor=p["accent"],
        thickness=int(8 * scale),
    )
    style.layout(
        "Thin.Vertical.TScrollbar",
        [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
            ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})],
    )  # fmt: skip
    style.configure(
        "Thin.Vertical.TScrollbar",
        troughcolor=p["bg"],
        background=p["border"],
        bordercolor=p["bg"],
        lightcolor=p["border"],
        darkcolor=p["border"],
        gripcount=0,
        width=int(10 * scale),
    )
    style.map("Thin.Vertical.TScrollbar", background=[("active", p["muted"])])


def style_combobox_popdown(combo: ttk.Combobox, p: dict[str, str], font: tkfont.Font) -> None:
    """Color the drop-down list of a ttk.Combobox (ttk has no style option for it)."""
    try:
        popdown = combo.tk.call("ttk::combobox::PopdownWindow", str(combo))
        listbox = f"{popdown}.f.l"
        combo.tk.call(
            listbox, "configure",
            "-background", p["surface"], "-foreground", p["text"],
            "-selectbackground", p["accent"], "-selectforeground", p["accent_text"],
            "-borderwidth", 0, "-highlightthickness", 0, "-relief", "flat",
            "-font", str(font),
        )  # fmt: skip
        combo.tk.call(f"{popdown}.f", "configure", "-background", p["border"])
    except tk.TclError:
        pass


# ----------------------------------------------------------------------------
# Window helpers
# ----------------------------------------------------------------------------


def set_dark_titlebar(window: tk.Wm, dark: bool) -> None:
    """Make the Windows title bar follow the theme (no-op elsewhere)."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        window.update_idletasks()  # type: ignore[attr-defined]
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id())  # type: ignore[attr-defined]
        value = ctypes.c_int(1 if dark else 0)
        for attribute in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (new / pre-20H1 id)
            result = ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value)
            )
            if result == 0:
                break
    except Exception:
        pass


def bring_to_front(window: tk.Wm) -> None:
    """Restore a window and give it focus without leaving it always-on-top."""

    def release() -> None:
        try:
            window.attributes("-topmost", False)  # type: ignore[attr-defined]
        except tk.TclError:
            pass

    try:
        window.deiconify()
        window.lift()  # type: ignore[attr-defined]
        window.attributes("-topmost", True)  # type: ignore[attr-defined]
        window.after(250, release)  # type: ignore[attr-defined]
        window.focus_force()  # type: ignore[attr-defined]
    except tk.TclError:
        pass


# ----------------------------------------------------------------------------
# Widgets
# ----------------------------------------------------------------------------


class Card(tk.Frame):
    """A rounded surface. Put content in `.body`."""

    def __init__(
        self, master: tk.Misc, themer: Themer, scale: float, pad: int = 18, radius: int = 12,
        pad_y: int | None = None,
    ):  # fmt: skip
        super().__init__(master, bg=themer.p["bg"])
        self.themer = themer
        self.radius = int(radius * scale)
        # The rounded background is a canvas placed behind the content frame, so the
        # card simply sizes itself to its content (no manual height bookkeeping).
        self._canvas = tk.Canvas(self, highlightthickness=0, bd=0, bg=themer.p["bg"])
        self._canvas.place(x=0, y=0, relwidth=1, relheight=1)
        self._canvas.bind("<Configure>", lambda e: self._draw(e.width, e.height))
        self.body = tk.Frame(self, bg=themer.p["surface"])
        themer.track(self.body, bg="surface")
        below = int((pad if pad_y is None else pad_y) * scale)
        self.body.pack(fill="both", expand=True, padx=int(pad * scale), pady=below)
        themer.track(self)

    def _draw(self, width: int, height: int) -> None:
        self._canvas.delete("all")
        if width < 4 or height < 4:
            return
        points = round_rect_points(1, 1, width - 1, height - 1, self.radius)
        self._canvas.create_polygon(
            points, smooth=True, fill=self.themer.p["surface"], outline=self.themer.p["border"],
            width=1,
        )  # fmt: skip

    def retheme(self) -> None:
        self.configure(bg=self.themer.p["bg"])
        self._canvas.configure(bg=self.themer.p["bg"])
        self._draw(self._canvas.winfo_width(), self._canvas.winfo_height())


class PillButton(tk.Canvas):
    """Rounded button. kind: "primary" or "secondary"."""

    _text_dx = 0.0  # how far a subclass moves the label from the center to make room

    def __init__(
        self, master: tk.Misc, themer: Themer, scale: float, text: str,
        command: Callable[[], None], kind: str = "secondary", font: tkfont.Font | None = None,
        parent_bg: str = "surface", height: int = 36, min_width: int = 0,
    ):  # fmt: skip
        self.themer = themer
        self.kind = kind
        self.command = command
        self.text = text
        self.font = font or tkfont.nametofont("TkDefaultFont")
        self.parent_bg = parent_bg
        self.radius = int(9 * scale)
        self.enabled = True
        self._hover = False
        self._pressed = False
        width = max(int(min_width * scale), measure(master, text, self.font) + int(32 * scale))
        super().__init__(
            master, width=width, height=int(height * scale), highlightthickness=0, bd=0,
            bg=themer.p[parent_bg], cursor="hand2", takefocus=True,
        )  # fmt: skip
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<FocusIn>", lambda _e: self._draw())
        self.bind("<FocusOut>", lambda _e: self._draw())
        self.bind("<space>", lambda _e: self._invoke())
        self.bind("<Return>", lambda _e: self._invoke())
        themer.track(self)

    def _set_hover(self, value: bool) -> None:
        self._hover = value
        if not value:
            self._pressed = False
        self._draw()

    def _on_press(self, _event: tk.Event) -> None:
        if self.enabled:
            self.focus_set()
            self._pressed = True
            self._draw()

    def _on_release(self, event: tk.Event) -> None:
        was_pressed = self._pressed
        self._pressed = False
        self._draw()
        inside = 0 <= event.x <= self.winfo_width() and 0 <= event.y <= self.winfo_height()
        if was_pressed and inside:
            self._invoke()

    def _invoke(self) -> None:
        if self.enabled:
            self.command()

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = enabled
        self.configure(cursor="hand2" if enabled else "arrow")
        self._draw()

    def set_text(self, text: str) -> None:
        self.text = text
        self._draw()

    def set_kind(self, kind: str) -> None:
        self.kind = kind
        self._draw()

    def _colors(self) -> tuple[str, str]:
        p = self.themer.p
        if not self.enabled:
            return p["soft"], p["muted"]
        if self.kind == "primary":
            return (p["accent_hover"] if self._hover else p["accent"]), p["accent_text"]
        if self.kind == "danger":  # destructive actions are tinted red
            tint = 0.30 if self._hover else 0.17
            return blend_colors(p[self.parent_bg], p["danger"], tint), p["danger"]
        if self.kind == "tonal":  # accent-tinted: clearly different from the gray buttons
            tint = 0.30 if self._hover else 0.18
            return blend_colors(p[self.parent_bg], p["accent"], tint), p["accent"]
        return (p["soft_hover"] if self._hover else p["soft"]), p["text"]

    def _draw(self) -> None:
        self.delete("all")
        width, height = self.winfo_width(), self.winfo_height()
        if width < 4 or height < 4:
            return
        fill, fg = self._colors()
        p = self.themer.p
        focused = has_focus(self)
        points = round_rect_points(1, 1, width - 1, height - 1, self.radius)
        self.create_polygon(
            points, smooth=True, fill=fill,
            outline=p["accent"] if focused else fill, width=2 if focused else 1,
        )  # fmt: skip
        offset = 1 if self._pressed else 0
        canvas_text(
            self, width / 2 + self._text_dx, height / 2 + offset, text=self.text, fill=fg,
            font=self.font,
        )  # fmt: skip

    def retheme(self) -> None:
        self.configure(bg=self.themer.p[self.parent_bg])
        self._draw()


class FolderButton(PillButton):
    """A square button with a folder drawn on it: it opens a Browse dialog."""

    def __init__(
        self, master: tk.Misc, themer: Themer, scale: float, command: Callable[[], None],
        height: int = 32, parent_bg: str = "surface",
    ):  # fmt: skip
        self._scale = scale
        super().__init__(
            master, themer, scale, "", command, height=height, parent_bg=parent_bg,
            min_width=height,
        )  # fmt: skip

    def _draw(self) -> None:
        super()._draw()
        width, height = self.winfo_width(), self.winfo_height()
        if width < 4 or height < 4:
            return
        _fill, color = self._colors()
        u = min(width, height) * 0.27  # half the width of the folder
        cx = width / 2
        cy = height / 2 + (1 if self._pressed else 0)
        left, right = cx - u, cx + u
        top, bottom = cy - 0.68 * u, cy + 0.72 * u
        outline = [
            left, bottom, left, top, left + 0.8 * u, top, left + 1.05 * u, top + 0.38 * u,
            right, top + 0.38 * u, right, bottom, left, bottom,
        ]  # fmt: skip
        self.create_line(
            *outline, fill=color, width=max(2, round(self._scale * 1.6)), joinstyle="round",
            capstyle="round",
        )  # fmt: skip


class ChevronButton(PillButton):
    """A tinted button with a chevron beside its label: down to expand, up to collapse."""

    def __init__(
        self, master: tk.Misc, themer: Themer, scale: float, text: str,
        command: Callable[[], None], up: bool, font: tkfont.Font | None = None,
        parent_bg: str = "surface", height: int = 28,
    ):  # fmt: skip
        self._scale = scale
        self.up = up
        self._chevron = int(11 * scale)  # width of the chevron
        self._gap = int(8 * scale)
        super().__init__(
            master, themer, scale, text, command, kind="tonal", font=font,
            parent_bg=parent_bg, height=height,
        )  # fmt: skip
        self.configure(width=int(self.cget("width")) + self._chevron + self._gap)

    def _draw(self) -> None:
        room = (self._chevron + self._gap) / 2
        self._text_dx = -room if is_rtl() else room  # the chevron leads, whichever the direction
        super()._draw()
        width, height = self.winfo_width(), self.winfo_height()
        if width < 4 or height < 4:
            return
        _fill, color = self._colors()
        text_width = measure(self, self.text, self.font)
        group = self._chevron + self._gap + text_width
        if is_rtl():
            cx = width / 2 + group / 2 - self._chevron / 2
        else:
            cx = width / 2 - group / 2 + self._chevron / 2
        cy = height / 2 + (1 if self._pressed else 0)
        half, rise = self._chevron / 2, self._chevron / 4
        tip = -rise if self.up else rise
        self.create_line(
            cx - half, cy - tip, cx, cy + tip, cx + half, cy - tip, fill=color,
            width=max(2, round(self._scale * 1.8)), joinstyle="round", capstyle="round",
        )  # fmt: skip


class SoundButton(PillButton):
    """A square button with a speaker drawn on it: sound waves when on, a cross when muted."""

    def __init__(
        self, master: tk.Misc, themer: Themer, scale: float, on: bool,
        command: Callable[[], None], height: int = 32, parent_bg: str = "surface",
    ):  # fmt: skip
        self._scale = scale
        self.on = on
        super().__init__(
            master, themer, scale, "", command, height=height, parent_bg=parent_bg,
            min_width=height,
        )  # fmt: skip

    def set_on(self, on: bool) -> None:
        self.on = on
        self._draw()

    def _draw(self) -> None:
        super()._draw()
        width, height = self.winfo_width(), self.winfo_height()
        if width < 4 or height < 4:
            return
        _fill, color = self._colors()
        u = min(width, height) * 0.27  # half the height of the speaker and its waves
        cx = width / 2
        cy = height / 2 + (1 if self._pressed else 0)
        line = max(2, round(self._scale * 1.6))
        speaker = [
            cx - u, cy - 0.4 * u, cx - 0.55 * u, cy - 0.4 * u, cx, cy - 0.9 * u,
            cx, cy + 0.9 * u, cx - 0.55 * u, cy + 0.4 * u, cx - u, cy + 0.4 * u,
        ]  # fmt: skip
        self.create_polygon(speaker, fill=color, outline=color)
        if self.on:
            for radius in (0.55 * u, 1.05 * u):
                self.create_arc(
                    cx - radius, cy - radius, cx + radius, cy + radius, start=-50, extent=100,
                    style="arc", outline=color, width=line,
                )  # fmt: skip
        else:
            for direction in (1, -1):
                self.create_line(
                    cx + 0.35 * u, cy - 0.38 * u * direction, cx + 1.1 * u,
                    cy + 0.38 * u * direction, fill=color, width=line, capstyle="round",
                )  # fmt: skip


class CogButton(PillButton):
    """A square button with a cog drawn on it: opens Settings when its tab is hidden."""

    def __init__(
        self, master: tk.Misc, themer: Themer, scale: float,
        command: Callable[[], None], height: int = 32, parent_bg: str = "surface",
    ):  # fmt: skip
        self._scale = scale
        super().__init__(
            master, themer, scale, "", command, height=height, parent_bg=parent_bg,
            min_width=height,
        )  # fmt: skip

    def _draw(self) -> None:
        super()._draw()
        width, height = self.winfo_width(), self.winfo_height()
        if width < 4 or height < 4:
            return
        fill, color = self._colors()
        u = min(width, height) * 0.29
        cx, cy = width / 2, height / 2 + (1 if self._pressed else 0)
        points = []
        for tooth in range(8):
            for turn, radius in ((-17, 0.72), (-9, 1.0), (9, 1.0), (17, 0.72)):
                angle = math.radians(tooth * 45 + turn)
                points += [cx + u * radius * math.cos(angle), cy + u * radius * math.sin(angle)]
        self.create_polygon(points, fill=color, outline=color)
        hole = 0.34 * u
        self.create_oval(cx - hole, cy - hole, cx + hole, cy + hole, fill=fill, outline=fill)


class CopyIcon(tk.Canvas):
    """Two overlapping sheets; a click copies `text` and shows a check mark for a moment."""

    def __init__(self, master: tk.Misc, themer: Themer, scale: float, text: str):
        self.themer, self.text = themer, text
        self.copied = False
        self._scale = scale
        self._hover = False
        self._timer = ""
        side = int(22 * scale)
        super().__init__(
            master, width=side, height=side, highlightthickness=0, bd=0, bg=themer.p["surface"],
            cursor="hand2",
        )  # fmt: skip
        self.bind("<Button-1>", lambda _e: self.copy())
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        themer.track(self)
        self._draw()

    def copy(self) -> None:
        self.clipboard_clear()
        self.clipboard_append(self.text)
        self.copied = True
        self._draw()
        if self._timer:
            self.after_cancel(self._timer)
        self._timer = self.after(1500, self._restore)

    def retheme(self) -> None:
        self.configure(bg=self.themer.p["surface"])
        self._draw()

    def _restore(self) -> None:
        self._timer, self.copied = "", False
        self._draw()

    def _set_hover(self, hover: bool) -> None:
        self._hover = hover
        self._draw()

    def _draw(self) -> None:
        self.delete("all")
        u = int(22 * self._scale) / 22
        color = self.themer.p["accent" if self._hover or self.copied else "muted"]
        line = max(1, round(1.4 * u))
        if self.copied:
            self.create_line(
                5 * u, 11 * u, 9 * u, 15 * u, 17 * u, 7 * u, fill=color, width=line + 1,
            )  # fmt: skip
            return
        self.create_rectangle(8 * u, 4 * u, 17 * u, 15 * u, outline=color, width=line)
        self.create_rectangle(
            4 * u, 7 * u, 13 * u, 18 * u, outline=color, width=line, fill=self.themer.p["surface"]
        )  # fmt: skip


class Segmented(tk.Canvas):
    """A compact single-choice control."""

    def __init__(
        self, master: tk.Misc, themer: Themer, scale: float, options: list[tuple[str, str]],
        value: str, command: Callable[[str], None], font: tkfont.Font, parent_bg: str = "surface",
        height: int = 32, even: bool = True,
    ):  # fmt: skip
        self.themer = themer
        self.options = options[::-1] if is_rtl() else options
        self.value = value
        self.command = command
        self.font = font
        self.parent_bg = parent_bg
        self.radius = int(8 * scale)
        self.inset = max(2, int(3 * scale))
        widths = [measure(master, label, self.font) for _v, label in self.options]
        if even:  # otherwise each segment is only as wide as its own label needs
            widths = [max(widths)] * len(widths)
        self.edges = [self.inset]  # where each segment starts, then where the last one ends
        for width in widths:
            self.edges.append(self.edges[-1] + width + int((26 if even else 14) * scale))
        super().__init__(
            master, width=self.edges[-1] + self.inset, height=int(height * scale),
            highlightthickness=0, bd=0, bg=themer.p[parent_bg], cursor="hand2", takefocus=True,
        )  # fmt: skip
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<ButtonPress-1>", self._on_click)
        self.bind("<FocusIn>", lambda _e: self._draw())
        self.bind("<FocusOut>", lambda _e: self._draw())
        self.bind("<Left>", lambda _e: self._step(-1))
        self.bind("<Right>", lambda _e: self._step(1))
        themer.track(self)

    def set_value(self, value: str) -> None:
        if value in [v for v, _l in self.options]:
            self.value = value
            self._draw()

    def _step(self, direction: int) -> None:
        values = [v for v, _l in self.options]
        index = max(0, min(len(values) - 1, values.index(self.value) + direction))  # as seen
        self._select(values[index])

    def _select(self, value: str) -> None:
        if value != self.value:
            self.value = value
            self._draw()
            self.command(value)

    def _on_click(self, event: tk.Event) -> None:
        self.focus_set()
        index = sum(event.x >= edge for edge in self.edges[1:-1])
        self._select(self.options[index][0])

    def _draw(self) -> None:
        self.delete("all")
        width, height = self.winfo_width(), self.winfo_height()
        if width < 4 or height < 4:
            return
        p = self.themer.p
        focused = has_focus(self)
        self.create_polygon(
            round_rect_points(1, 1, width - 1, height - 1, self.radius), smooth=True,
            fill=p["soft"], outline=p["accent"] if focused else p["soft"],
            width=2 if focused else 1,
        )  # fmt: skip
        for index, (value, label) in enumerate(self.options):
            x0, x1 = self.edges[index], self.edges[index + 1]
            selected = value == self.value
            if selected:
                self.create_polygon(
                    round_rect_points(
                        x0, self.inset, x1, height - self.inset, max(2, self.radius - 2)
                    ),
                    smooth=True, fill=p["surface"], outline=p["border"],
                )  # fmt: skip
            canvas_text(
                self, (x0 + x1) / 2, height / 2, text=label, font=self.font,
                fill=p["text"] if selected else p["muted"],
            )  # fmt: skip

    def retheme(self) -> None:
        self.configure(bg=self.themer.p[self.parent_bg])
        self._draw()


class Switch(tk.Canvas):
    """An on/off toggle."""

    def __init__(
        self, master: tk.Misc, themer: Themer, scale: float, value: bool,
        command: Callable[[bool], None] | None = None, parent_bg: str = "surface",
    ):  # fmt: skip
        self.themer = themer
        self.value = value
        self.command = command
        self.parent_bg = parent_bg
        super().__init__(
            master, width=int(40 * scale), height=int(22 * scale), highlightthickness=0, bd=0,
            bg=themer.p[parent_bg], cursor="hand2", takefocus=True,
        )  # fmt: skip
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<ButtonPress-1>", lambda _e: self.toggle())
        self.bind("<space>", lambda _e: self.toggle())
        self.bind("<FocusIn>", lambda _e: self._draw())
        self.bind("<FocusOut>", lambda _e: self._draw())
        themer.track(self)

    def get(self) -> bool:
        return self.value

    def set(self, value: bool) -> None:
        self.value = bool(value)
        self._draw()

    def toggle(self) -> None:
        self.focus_set()
        self.value = not self.value
        self._draw()
        if self.command:
            self.command(self.value)

    def _draw(self) -> None:
        self.delete("all")
        width, height = self.winfo_width(), self.winfo_height()
        if width < 8 or height < 8:
            return
        p = self.themer.p
        focused = has_focus(self)
        self.create_polygon(
            round_rect_points(1, 1, width - 1, height - 1, (height - 2) / 2), smooth=True,
            fill=p["accent"] if self.value else p["border"],
            outline=p["accent"] if focused else (p["accent"] if self.value else p["border"]),
            width=2 if focused else 1,
        )  # fmt: skip
        knob = height - 8
        x = width - 4 - knob if self.value != is_rtl() else 4
        self.create_oval(
            x, 4, x + knob, 4 + knob, fill=p["accent_text"] if self.value else p["surface"],
            outline="",
        )  # fmt: skip

    def retheme(self) -> None:
        self.configure(bg=self.themer.p[self.parent_bg])
        self._draw()


class ScrollFrame(tk.Frame):
    """A vertically scrolling container whose scrollbar only appears when needed."""

    def __init__(self, master: tk.Misc, themer: Themer):
        super().__init__(master, bg=themer.p["bg"])
        themer.track(self, bg="bg")
        self.canvas = tk.Canvas(self, highlightthickness=0, bd=0, bg=themer.p["bg"])
        themer.track(self.canvas, bg="bg")
        self.vbar = ttk.Scrollbar(
            self, orient="vertical", command=self.canvas.yview, style="Thin.Vertical.TScrollbar"
        )
        self.inner = tk.Frame(self.canvas, bg=themer.p["bg"])
        themer.track(self.inner, bg="bg")
        self._window = self.canvas.create_window(0, 0, anchor="nw", window=self.inner)
        self.canvas.configure(yscrollcommand=self.vbar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self._bar_visible = False
        self.room = 0  # how far down dragged cards reach
        self.bar_at: float | None = None  # where the person dragged the bar: 0 left, 1 right
        self.inner.bind("<Configure>", lambda _e: self._refresh())
        self.canvas.bind("<Configure>", self._on_canvas)
        self.bind_all("<MouseWheel>", self._on_wheel, add="+")
        self.bind_all("<Button-4>", self._on_wheel, add="+")
        self.bind_all("<Button-5>", self._on_wheel, add="+")

    def _on_canvas(self, event: tk.Event) -> None:
        self.canvas.itemconfigure(self._window, width=event.width)
        self._refresh()

    def _refresh(self) -> None:
        needed = max(self.inner.winfo_reqheight(), self.room)
        self.canvas.itemconfigure(self._window, height=needed if self.room else 0)
        self.canvas.configure(scrollregion=(0, 0, self.inner.winfo_reqwidth(), needed))
        should_show = needed > self.canvas.winfo_height() > 1
        if should_show and not self._bar_visible:
            self._put_bar()
            self._bar_visible = True
        elif not should_show and self._bar_visible:
            self.vbar.place_forget()
            self.vbar.pack_forget()
            self._bar_visible = False
            self.canvas.yview_moveto(0)

    def set_bar(self, where: float | None) -> None:
        """Move the scroll bar sideways; None puts it back in its own place."""
        if where == self.bar_at:
            return
        self.bar_at = where
        if self._bar_visible:
            self.vbar.place_forget()
            self.vbar.pack_forget()
            self._put_bar()

    def _put_bar(self) -> None:
        """At an edge the bar has its own room; in between it lies over the content."""
        where = self.bar_at
        if where is None or where >= 0.97:
            self.vbar.pack(side="right", fill="y", before=self.canvas)
        elif where <= 0.03:
            self.vbar.pack(side="left", fill="y", before=self.canvas)
        else:
            self.vbar.place(relx=where, rely=0, relheight=1, anchor="n")
            tk.Misc.tkraise(self.vbar)

    def _pointer_inside(self, event: tk.Event) -> bool:
        try:
            widget = self.winfo_containing(event.x_root, event.y_root)
        except (KeyError, tk.TclError):
            return False
        while widget is not None:
            if widget is self:
                return True
            widget = widget.master
        return False

    def _on_wheel(self, event: tk.Event) -> None:
        try:
            if not self._bar_visible or not self._pointer_inside(event):
                return
        except tk.TclError:
            return
        if getattr(event, "num", 0) == 4:
            steps = -1
        elif getattr(event, "num", 0) == 5:
            steps = 1
        else:
            steps = -1 if event.delta > 0 else 1
        self.canvas.yview_scroll(steps * 3, "units")


class CountdownToast(tk.Toplevel):
    """A small pill shown while waiting to grab a screenshot of the reader."""

    def __init__(
        self, root: tk.Misc, themer: Themer, fonts: Fonts, scale: float, seconds: int,
        on_done: Callable[[], None], text: str = "Capturing your screen in",
    ):  # fmt: skip
        super().__init__(root)
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        p = themer.p
        self.configure(bg=p["border"])
        text = tr(text)
        inner = UiLabel(
            self, bg=p["surface"], fg=p["text"], font=fonts.bold,
            padx=int(20 * scale), pady=int(10 * scale),
        )  # fmt: skip
        inner.pack(padx=1, pady=1)
        self._label = inner
        self._text = text
        self._remaining = max(0, seconds)
        self._on_done = on_done
        self._tick()

    def _place(self) -> None:
        self.update_idletasks()
        width, height = self.winfo_reqwidth(), self.winfo_reqheight()
        x = (self.winfo_screenwidth() - width) // 2
        y = self.winfo_screenheight() - height - int(96 * ui_scale(self))
        self.geometry(f"+{x}+{y}")

    def _tick(self) -> None:
        if self._remaining <= 0:
            self.withdraw()
            self._on_done()
            self.destroy()
            return
        self._label.configure(text=f"{self._text} {self._remaining}…")
        self._place()
        self._remaining -= 1
        self.after(1000, self._tick)


def digits_only(root: tk.Misc) -> tuple[Any, str]:
    """A Tk validate command that accepts only digits (or an empty string)."""
    return (root.register(lambda value: value == "" or value.isdigit()), "%P")


def seconds_only(root: tk.Misc) -> tuple[Any, str]:
    """A Tk validate command for seconds with at most one decimal, such as 1.5."""
    pattern = re.compile(r"\d{0,2}(\.\d?)?")
    return (root.register(lambda value: bool(pattern.fullmatch(value))), "%P")


class Slider(tk.Canvas):
    """A horizontal slider (0-100). `command(value)` while dragging, `on_release(value)` after."""

    def __init__(
        self, master: tk.Misc, themer: Themer, scale: float, value: int,
        command: Callable[[int], None] | None = None,
        on_release: Callable[[int], None] | None = None,
        parent_bg: str = "surface", width: int = 180,
    ):  # fmt: skip
        self.themer = themer
        self.value = int(value)
        self.command = command
        self.on_release = on_release
        self.parent_bg = parent_bg
        self.pad = int(10 * scale)
        self.scale_factor = scale
        super().__init__(
            master, width=int(width * scale), height=int(26 * scale), highlightthickness=0, bd=0,
            bg=themer.p[parent_bg], cursor="hand2", takefocus=True,
        )  # fmt: skip
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<ButtonPress-1>", self._on_drag)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", lambda _e: self.on_release and self.on_release(self.value))
        self.bind("<Left>", lambda _e: self._nudge(-5))
        self.bind("<Right>", lambda _e: self._nudge(5))
        self.bind("<FocusIn>", lambda _e: self._draw())
        self.bind("<FocusOut>", lambda _e: self._draw())
        themer.track(self)

    def set(self, value: int) -> None:
        self.value = max(0, min(100, int(value)))
        self._draw()

    def _nudge(self, step: int) -> None:
        self.set(self.value + step)
        if self.command:
            self.command(self.value)
        if self.on_release:
            self.on_release(self.value)

    def _on_drag(self, event: tk.Event) -> None:
        self.focus_set()
        span = max(1, self.winfo_width() - 2 * self.pad)
        self.value = int(round(max(0, min(100, (event.x - self.pad) / span * 100))))
        self._draw()
        if self.command:
            self.command(self.value)

    def _draw(self) -> None:
        self.delete("all")
        width, height = self.winfo_width(), self.winfo_height()
        if width < 8 or height < 8:
            return
        p = self.themer.p
        mid = height / 2
        track = max(3, int(4 * self.scale_factor))
        x0, x1 = self.pad, width - self.pad
        knob_x = x0 + (x1 - x0) * self.value / 100
        self.create_line(x0, mid, x1, mid, width=track, fill=p["border"], capstyle="round")
        if self.value > 0:
            self.create_line(x0, mid, knob_x, mid, width=track, fill=p["accent"], capstyle="round")
        r = max(6, int(7 * self.scale_factor))
        focused = has_focus(self)
        self.create_oval(
            knob_x - r, mid - r, knob_x + r, mid + r, fill=p["accent"],
            outline=p["surface"] if not focused else p["text"], width=2,
        )  # fmt: skip

    def retheme(self) -> None:
        self.configure(bg=self.themer.p[self.parent_bg])
        self._draw()


# ---- zero-width characters (Persian half-space) -------------------------------------------------

ZERO_WIDTH_CHARS = {
    "\u200c": "ZWNJ (half-space)", "\u200d": "ZWJ", "\u200e": "LRM", "\u200f": "RLM",
}  # fmt: skip
_VK_2 = 0x32  # Windows virtual-key code of the "2" key (Ctrl+Shift+2 = Persian half-space)


def zero_width_char(event: tk.Event) -> str:
    """The zero-width character this key press types ("" if it is not one)."""
    char = event.char if event.char in ZERO_WIDTH_CHARS else ""
    state = event.state
    shift, control, alt = bool(state & 0x1), bool(state & 0x4), bool(state & 0x20000)
    if (
        not char
        and sys.platform == "win32"
        and control and shift and not alt
        and not event.char
        and event.keycode == _VK_2
    ):
        char = "\u200c"
    return char


def _insert_zero_width(event: tk.Event) -> str | None:
    """Type the half-space (and other zero-width marks) that keyboards send with Ctrl+Shift.

    Tk ignores every Ctrl+key press in entry and text boxes, so the half-space typed with
    Ctrl+Shift+2 never arrived. Everything else keeps its normal behavior.
    """
    char = zero_width_char(event)
    if not char:
        return None
    widget = event.widget
    try:
        if isinstance(widget, tk.Text):
            if widget.tag_ranges("sel"):
                widget.delete("sel.first", "sel.last")
            widget.insert("insert", char)
        else:
            if widget.selection_present():
                widget.delete("sel.first", "sel.last")
            widget.insert("insert", char)
    except tk.TclError:
        return None
    return "break"


def enable_zero_width_typing(root: tk.Misc) -> None:
    """Make every entry and text box in the app accept Ctrl+Shift zero-width characters."""
    for tag in ("TEntry", "Entry", "Text"):
        root.bind_class(tag, "<Control-Key>", _insert_zero_width)
