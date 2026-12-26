"""Interface language: English (the text in the code), Spanish, Chinese, Persian or Arabic
(the last two right to left)."""

from __future__ import annotations

import json
import tkinter as tk
from pathlib import Path
from tkinter import ttk

_SWAP = {"left": "right", "right": "left", "w": "e", "e": "w",
         "nw": "ne", "ne": "nw", "sw": "se", "se": "sw"}  # fmt: skip
_language = "en"
LANGUAGES = Path(__file__).with_name("languages")

def _load(code: str) -> dict[str, str]:
    """The texts in languages/<code>.json; a missing or broken file leaves the app in English."""
    try:
        data = json.loads((LANGUAGES / f"{code}.json").read_text(encoding="utf-8-sig"))
        return {key: value for key, value in data.items() if isinstance(value, str)}
    except (OSError, ValueError, AttributeError):
        return {}


PERSIAN, SPANISH, CHINESE, ARABIC = _load("fa"), _load("es"), _load("zh"), _load("ar")


def set_language(code: object) -> None:
    global _language
    _language = str(code) if code in ("es", "fa", "zh", "ar") else "en"


def language() -> str:
    return _language


def is_rtl() -> bool:
    return _language in ("fa", "ar")


def tr(text: str, **values: object) -> str:
    """`text` in the interface language (unchanged if it has no translation yet)."""
    tables = {"es": SPANISH, "fa": PERSIAN, "zh": CHINESE, "ar": ARABIC}
    translated = tables.get(_language, {}).get(text)
    if translated is None:
        return text.format(**values) if values else text
    if not values:
        return translated
    try:
        return translated.format(**values)
    except (AttributeError, IndexError, KeyError, TypeError, ValueError):  # edited {placeholder}
        return text.format(**values)


_NAMES = {
    "fa": (
        ("EPUB/Text", "متنی (EPUB)"), ("Fidibo", "فیدیبو"), ("Ketabrah", "کتابراه"),
        ("Taaghche", "طاقچه"), ("(customized)", "(تغییر داده‌شده)"),
    ),
    # Arabic: the reader names are Iranian brands and stay in Latin letters
    "ar": (("EPUB/Text", "نصي (EPUB)"), ("(customized)", "(مخصص)")),
}  # fmt: skip


def shown_name(name: str) -> str:
    """A profile name as shown on screen (the saved name never changes)."""
    for english, shown in _NAMES.get(_language, ()):
        name = name.replace(english, shown)
    return name


def side(name: str) -> str:
    """A packing side or anchor, mirrored for a right-to-left language."""
    return _SWAP.get(name, name) if is_rtl() else name


def _flip(tk_widget: tk.Misc, pad: object) -> object:
    if isinstance(pad, int):
        return pad
    parts = tk_widget.tk.splitlist(pad)
    return tuple(reversed(parts)) if len(parts) == 2 else pad


def mirror(widget: tk.Misc) -> None:
    """Mirror the layout of everything inside `widget` (does nothing left to right)."""
    if not is_rtl():
        return
    columns = widget.grid_size()[0]
    if columns > 1:
        keys = ("weight", "uniform", "minsize")
        setup = [widget.grid_columnconfigure(i) for i in range(columns)]
        for i, options in enumerate(reversed(setup)):
            widget.grid_columnconfigure(i, **{k: options[k] or ("" if k == "uniform" else 0)
                                              for k in keys})  # fmt: skip
    for child in widget.winfo_children():
        if not isinstance(child, tk.Toplevel):
            mirror_one(child, columns)


def mirror_one(child: tk.Misc, columns: int = 0) -> None:
    """Mirror one widget and what is inside it; `columns`: its parent's grid width."""
    if is_rtl():
        manager = child.winfo_manager()
        if manager == "pack":
            info = child.pack_info()
            child.pack_configure(
                side=side(info["side"]), anchor=side(info["anchor"]),
                padx=_flip(child, info["padx"]),
            )  # fmt: skip
        elif manager == "grid":
            info = child.grid_info()
            span = int(info["columnspan"])
            child.grid_configure(
                column=columns - int(info["column"]) - span,
                sticky=str(info["sticky"]).translate(str.maketrans("ew", "we")),
                padx=_flip(child, info["padx"]),
            )  # fmt: skip
        if isinstance(child, ttk.Combobox):
            child.configure(justify="right")
        elif isinstance(child, tk.Label):
            justify = str(child.cget("justify"))
            child.configure(
                anchor=side(str(child.cget("anchor"))),
                justify="right" if justify == "left" else justify,
            )
        mirror(child)
