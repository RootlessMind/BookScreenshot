"""Keyboard shortcuts: what the keys are called, which are allowed, and the default set.

Nothing here talks to Windows. The code that registers shortcuts with the system is in
`winhotkeys.py`; the window for choosing one is in `gui/shortcut_dialog.py`.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from typing import Any

from .i18n import tr
from .screenshots.modes import MODE_ORDER, MODE_TITLES, Mode

MODIFIER_ORDER = ("CTRL", "ALT", "SHIFT")

# Virtual-key codes (the codes Windows uses) for every key a shortcut may use.
VK: dict[str, int] = {}
for _n in range(26):
    VK[chr(ord("A") + _n)] = 0x41 + _n
for _n in range(10):
    VK[str(_n)] = 0x30 + _n
    VK[f"NUMPAD{_n}"] = 0x60 + _n
for _n in range(1, 25):
    VK[f"F{_n}"] = 0x6F + _n
VK.update(
    {
        "PRINTSCREEN": 0x2C, "PAUSE": 0x13, "SCROLLLOCK": 0x91, "INSERT": 0x2D, "DELETE": 0x2E,
        "HOME": 0x24, "END": 0x23, "PAGEUP": 0x21, "PAGEDOWN": 0x22,
        "LEFT": 0x25, "UP": 0x26, "RIGHT": 0x27, "DOWN": 0x28,
        "TAB": 0x09, "SPACE": 0x20, "ENTER": 0x0D, "ESC": 0x1B, "BACKSPACE": 0x08,
        "NUMPADMULTIPLY": 0x6A, "NUMPADADD": 0x6B, "NUMPADSUBTRACT": 0x6D,
        "NUMPADDECIMAL": 0x6E, "NUMPADDIVIDE": 0x6F,
        ";": 0xBA, "=": 0xBB, ",": 0xBC, "-": 0xBD, ".": 0xBE, "/": 0xBF, "`": 0xC0,
        "[": 0xDB, "\\": 0xDC, "]": 0xDD, "'": 0xDE,
    }
)  # fmt: skip
VK_NAMES = {code: name for name, code in VK.items()}

# Keys that may be a shortcut on their own. Any other key would stop working everywhere
# (a letter, Enter, the arrows...) while the shortcut is registered, so it needs Ctrl, Alt or Shift.
SINGLE_KEYS = frozenset(
    {f"F{n}" for n in range(1, 25)} | {"PRINTSCREEN", "PAUSE", "SCROLLLOCK"}
)

# Tk's names for keys, used where the key code is no help (not on Windows).
TK_KEYSYMS = {
    "Print": "PRINTSCREEN", "Pause": "PAUSE", "Scroll_Lock": "SCROLLLOCK", "Insert": "INSERT",
    "Delete": "DELETE", "Home": "HOME", "End": "END", "Prior": "PAGEUP", "Next": "PAGEDOWN",
    "Left": "LEFT", "Up": "UP", "Right": "RIGHT", "Down": "DOWN", "Tab": "TAB",
    "space": "SPACE", "Return": "ENTER", "Escape": "ESC", "BackSpace": "BACKSPACE",
    "KP_Multiply": "NUMPADMULTIPLY", "KP_Add": "NUMPADADD", "KP_Subtract": "NUMPADSUBTRACT",
    "KP_Decimal": "NUMPADDECIMAL", "KP_Divide": "NUMPADDIVIDE", "semicolon": ";", "equal": "=",
    "comma": ",", "minus": "-", "period": ".", "slash": "/", "grave": "`",
    "bracketleft": "[", "backslash": "\\", "bracketright": "]", "apostrophe": "'",
}  # fmt: skip
MODIFIER_KEYSYMS = frozenset(
    {"Control_L", "Control_R", "Shift_L", "Shift_R", "Alt_L", "Alt_R", "Meta_L", "Meta_R",
     "Super_L", "Super_R", "Caps_Lock", "Num_Lock", "ISO_Level3_Shift", "Win_L", "Win_R"}
)  # fmt: skip

# Tk's modifier bits: Shift and Control everywhere, Alt is 0x20000 on Windows and 0x8 elsewhere.
TK_SHIFT, TK_CONTROL = 0x1, 0x4


@dataclass(frozen=True)
class Combo:
    """A key with the modifiers held down with it, e.g. Ctrl+Alt+F1."""

    key: str
    modifiers: frozenset[str] = frozenset()

    def __str__(self) -> str:  # the form stored in shortcuts.json: CTRL+ALT+F1
        return "+".join([m for m in MODIFIER_ORDER if m in self.modifiers] + [self.key])

    @property
    def display(self) -> str:
        """For people: Ctrl + Alt + F1."""
        words = [m.capitalize() for m in MODIFIER_ORDER if m in self.modifiers]
        return " + ".join([*words, pretty_key(self.key)])


def pretty_key(key: str) -> str:
    names = {
        "PRINTSCREEN": "Print Screen", "SCROLLLOCK": "Scroll Lock", "PAGEUP": "Page Up",
        "PAGEDOWN": "Page Down", "ESC": "Esc", "ENTER": "Enter", "BACKSPACE": "Backspace",
        "INSERT": "Insert", "DELETE": "Delete", "HOME": "Home", "END": "End", "PAUSE": "Pause",
        "TAB": "Tab", "SPACE": "Space", "LEFT": "Left", "UP": "Up", "RIGHT": "Right",
        "DOWN": "Down",
    }  # fmt: skip
    symbols = {"MULTIPLY": "*", "ADD": "+", "SUBTRACT": "-", "DECIMAL": ".", "DIVIDE": "/"}
    if key.startswith("NUMPAD"):
        return "Numpad " + symbols.get(key[6:], key[6:])
    return names.get(key, key)


def parse(text: str) -> Combo | None:
    """"ctrl+alt+f1" → Combo; None when it is empty or not a usable shortcut."""
    parts = [part.strip().upper() for part in str(text or "").replace(" ", "").split("+")]
    parts = [part for part in parts if part]
    if not parts:
        return None
    key, mods = parts[-1], set(parts[:-1])
    if key not in VK or not mods <= set(MODIFIER_ORDER):
        return None
    return Combo(key, frozenset(mods))


def problem(combo: Combo) -> str | None:
    """Why this cannot be a shortcut (None if it can)."""
    if combo.key not in VK:
        return tr("That key cannot be used for a shortcut.")
    if not combo.modifiers and combo.key not in SINGLE_KEYS:
        return (
            tr("That key on its own would stop working in every other program. "
            "Hold Ctrl, Alt or Shift with it, or use a function key, Print Screen, "
            "Pause or Scroll Lock.")
        )
    return None


def key_from_event(keycode: int, keysym: str, windows: bool | None = None) -> str | None:
    """The key a Tk key event stands for. On Windows the key code is used, so the answer does
    not depend on the keyboard layout (a Persian layout gives Persian letters as keysyms)."""
    if windows is None:
        windows = sys.platform == "win32"
    if keysym in MODIFIER_KEYSYMS:
        return None
    if windows:
        name = VK_NAMES.get(int(keycode))
        if name is not None:
            return name
    if keysym in TK_KEYSYMS:
        return TK_KEYSYMS[keysym]
    if len(keysym) == 1 and keysym.upper() in VK:
        return keysym.upper()
    if keysym.startswith("KP_") and keysym[3:].isdigit():
        return "NUMPAD" + keysym[3:]
    if keysym.startswith("F") and keysym[1:].isdigit() and keysym.upper() in VK:
        return keysym.upper()
    return None


def combo_from_event(
    keycode: int, keysym: str, state: int, windows: bool | None = None
) -> Combo | None:  # fmt: skip
    """The shortcut the person just pressed (None while only modifiers are down)."""
    if windows is None:
        windows = sys.platform == "win32"
    key = key_from_event(keycode, keysym, windows)
    if key is None:
        return None
    alt_bit = 0x20000 if windows else 0x8
    modifiers = set()
    if state & TK_CONTROL:
        modifiers.add("CTRL")
    if state & alt_bit:
        modifiers.add("ALT")
    if state & TK_SHIFT:
        modifiers.add("SHIFT")
    return Combo(key, frozenset(modifiers))


# ------------------------------------------------------------------------------ the actions


@dataclass(frozen=True)
class Action:
    id: str
    label: str
    default: str  # the default shortcut, "" for none
    mode: Mode | None = None  # the screenshot mode it takes, if it is a screenshot


ACTIONS: list[Action] = [
    Action(f"shot_{mode.value}", MODE_TITLES[mode], default, mode)
    for mode, default in zip(
        MODE_ORDER,
        ("CTRL+ALT+F1", "CTRL+ALT+F2", "CTRL+ALT+F3", "CTRL+ALT+F4", "CTRL+ALT+F5",
         "CTRL+ALT+F6", "CTRL+ALT+F7"),  # fmt: skip
        strict=True,
    )
] + [
    Action("capture_start", "Start a book capture", "CTRL+ALT+F9"),
    Action("capture_stop", "Stop the book capture", "CTRL+ALT+F10"),
]
ACTION_BY_ID = {action.id: action for action in ACTIONS}


def default_shortcuts() -> dict[str, dict[str, Any]]:
    """The shortcuts.json entries of a fresh install (every one global and switched on)."""
    return {
        action.id: {"enabled": bool(action.default), "combination": action.default,
                    "scope": "global"}
        for action in ACTIONS
    }  # fmt: skip


class Shortcuts:
    """The shortcuts the person has set, read from and saved to shortcuts.json."""

    def __init__(self, config: Any):
        self._config = config
        self._data: dict[str, Any] = config.load_shortcuts()

    def _entries(self) -> dict[str, Any]:
        return self._data.setdefault("shortcuts", {})

    def master_enabled(self) -> bool:
        return bool(self._data.get("global_enabled", True))

    def set_master_enabled(self, value: bool) -> None:
        self._data["global_enabled"] = bool(value)
        self._save()

    def get(self, action_id: str) -> Combo | None:
        entry = self._entries().get(action_id)
        if not isinstance(entry, dict) or not entry.get("enabled", True):
            return None
        combo = parse(str(entry.get("combination", "")))
        return combo if combo is not None and problem(combo) is None else None

    def set(self, action_id: str, combo: Combo | None) -> None:
        self._entries()[action_id] = {
            "enabled": combo is not None, "combination": str(combo) if combo else "",
            "scope": "global",
        }  # fmt: skip
        self._save()

    def reset(self, action_id: str) -> None:
        self._entries()[action_id] = dict(default_shortcuts()[action_id])
        self._save()

    def reset_all(self) -> None:
        self._entries().update(default_shortcuts())
        self._save()

    def all(self) -> dict[str, Combo]:
        """Every action that has a usable shortcut."""
        return {a.id: c for a in ACTIONS if (c := self.get(a.id)) is not None}

    def taken_by(self, combo: Combo, except_action: str | None = None) -> Action | None:
        """The other action that already uses this combination, if any."""
        for action_id, other in self.all().items():
            if action_id != except_action and other == combo:
                return ACTION_BY_ID[action_id]
        return None

    def _save(self) -> None:
        self._config.save_shortcuts(self._data)
