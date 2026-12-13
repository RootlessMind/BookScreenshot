"""The screenshot modes and what can happen to a screenshot once it is taken."""

from __future__ import annotations

from enum import StrEnum


class Mode(StrEnum):
    FULL = "full"  # one monitor
    ALL = "all"  # every monitor in one picture
    REGION = "region"  # drag a rectangle
    WINDOW = "window"  # a window with its borders and title bar
    CONTENT = "content"  # the inside of a window only
    LAST = "last"  # the region used last time
    DELAYED = "delayed"  # the screen after a countdown (menus, tooltips)


class After(StrEnum):
    SAVE = "save"  # write the file straight away
    ASK = "ask"  # offer save / save as / copy / edit
    COPY = "copy"  # clipboard only, nothing is saved
    EDIT = "edit"  # open the editor (crop and watermarks)


MODE_ORDER = [
    Mode.FULL, Mode.ALL, Mode.REGION, Mode.WINDOW, Mode.CONTENT, Mode.LAST, Mode.DELAYED,
]  # fmt: skip

MODE_TITLES = {
    Mode.FULL: "Full screen",
    Mode.ALL: "All monitors",
    Mode.REGION: "Region",
    Mode.WINDOW: "Window",
    Mode.CONTENT: "Window content",
    Mode.LAST: "Repeat last region",
    Mode.DELAYED: "Delayed",
}

MODE_HINTS = {
    Mode.FULL: "One monitor",
    Mode.ALL: "Every monitor in one picture",
    Mode.REGION: "Drag to select an area",
    Mode.WINDOW: "With borders and title bar",
    Mode.CONTENT: "Inside of the window only",
    Mode.LAST: "Same area as last time",
    Mode.DELAYED: "Full screen after a countdown",
}

AFTER_ORDER = [After.SAVE, After.ASK, After.COPY, After.EDIT]
AFTER_LABELS = {
    After.SAVE: "Save immediately",
    After.ASK: "Ask me",
    After.COPY: "Copy to clipboard",
    After.EDIT: "Open the editor",
}

DEFAULT_AFTER = {
    Mode.FULL: After.SAVE,
    Mode.ALL: After.SAVE,
    Mode.REGION: After.EDIT,
    Mode.WINDOW: After.SAVE,
    Mode.CONTENT: After.SAVE,
    Mode.LAST: After.SAVE,
    Mode.DELAYED: After.SAVE,
}

# modes that need the Windows window list
WINDOW_MODES = (Mode.WINDOW, Mode.CONTENT)
DELAY_CHOICES = (3, 5, 10)


def after_for(mode: Mode, saved: object) -> After:
    """The chosen action for `mode` from the saved settings (a dict), else the default."""
    if isinstance(saved, dict):
        try:
            return After(saved.get(mode.value))
        except ValueError:
            pass
    return DEFAULT_AFTER[mode]
