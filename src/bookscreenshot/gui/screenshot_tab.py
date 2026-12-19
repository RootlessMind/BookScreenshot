"""The Screenshot tab: one tile per way of taking a screenshot, plus a few quick options."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog
from typing import TYPE_CHECKING

from .. import hotkeys, sizing
from ..i18n import tr
from ..screenshots import output, screens, windows
from ..screenshots.modes import (
    AFTER_LABELS,
    AFTER_ORDER,
    DELAY_CHOICES,
    MODE_HINTS,
    MODE_ORDER,
    MODE_TITLES,
    WINDOW_MODES,
    Mode,
)
from .dropdown import ITEM, Dropdown, DropdownRow
from .fs import open_folder
from .path_box import PathBox
from .rtl_draw import UiLabel
from .shortcut_dialog import ShortcutDialog
from .widgets import Card, PillButton, ScrollFrame, Segmented, Switch

if TYPE_CHECKING:  # pragma: no cover
    from .app import App

COLUMNS = 4
AFTER_COLUMNS = 3


class Tile(tk.Frame):
    """A big button: a title and a short hint."""

    def __init__(self, parent: tk.Misc, app: App, title: str, hint: str, command):
        s = app.scale
        super().__init__(parent, bd=0, highlightthickness=1, cursor="hand2")
        self.app, self.command, self.enabled, self._hover = app, command, True, False
        self.title_label = UiLabel(self, text=title, font=app.fonts.bold, anchor="w", bd=0)
        self.hint_label = UiLabel(
            self, text=hint, font=app.fonts.small, anchor="w", justify="left", bd=0,
            wraplength=int(190 * s),
        )  # fmt: skip
        # the shortcut of this tile: a click on it changes the shortcut, not the screenshot
        self.chip = UiLabel(self, text="", font=app.fonts.small, anchor="w", bd=0, cursor="hand2")
        self.chip_role = "muted"
        self.chip.bind("<Enter>", lambda _e: self.chip.configure(fg=app.themer.p["accent"]))
        self.chip.bind("<Leave>", lambda _e: self.repaint())
        self.title_label.pack(fill="x", padx=int(14 * s), pady=(int(8 * s), 0))
        self.hint_label.pack(fill="x", padx=int(14 * s), pady=(int(1 * s), 0))
        # only the text itself is clickable (not the empty space to its right)
        self.chip.pack(anchor="w", padx=int(14 * s), pady=(int(2 * s), int(7 * s)))
        for widget in (self, self.title_label, self.hint_label):
            widget.bind("<Button-1>", self._click)
            widget.bind("<Enter>", lambda _e: self._set_hover(True))
            widget.bind("<Leave>", lambda _e: self._set_hover(False))
        app.themer.hook(lambda _palette: self.repaint())
        self.repaint()

    def set_hint(self, text: str) -> None:
        self.hint_label.configure(text=text)

    def set_shortcut(self, text: str, role: str, command) -> None:
        """Show the tile's shortcut ("Set shortcut" if none); `role` is a palette color name."""
        self.chip_role = role
        self.chip.configure(text=text)
        self.chip.bind("<Button-1>", lambda _e: (command(), "break")[1])
        self.repaint()

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = enabled
        self.repaint()

    def _set_hover(self, value: bool) -> None:
        self._hover = value
        self.repaint()

    def _click(self, _event: tk.Event) -> None:
        if self.enabled:
            self.command()

    def repaint(self) -> None:
        p = self.app.themer.p
        try:
            background = p["soft_hover"] if self._hover and self.enabled else p["soft"]
            self.configure(
                bg=background, highlightbackground=p["border"], highlightcolor=p["border"],
                cursor="hand2" if self.enabled else "arrow",
            )  # fmt: skip
            self.title_label.configure(bg=background, fg=p["text"] if self.enabled else p["muted"])
            self.hint_label.configure(bg=background, fg=p["muted"])
            self.chip.configure(bg=background, fg=p[self.chip_role])
        except tk.TclError:
            pass


class ScreenshotPage(tk.Frame):
    """The Screenshot tab."""

    def __init__(self, parent: tk.Misc, app: App):
        super().__init__(parent)
        self.app = app
        self.controller = app.screenshots
        s = app.scale
        self.configure(bg=app.themer.p["bg"])
        app.themer.track(self, bg="bg")
        # the result of the last screenshot stays visible under everything else
        bar = app._frame(self, bg="bg")
        bar.pack(side="bottom", fill="x", padx=int(28 * s), pady=(0, int(10 * s)))
        scroller = ScrollFrame(self, app.themer)
        scroller.pack(
            fill="both", expand=True, padx=(int(28 * s), int(18 * s)), pady=(int(4 * s), int(8 * s))
        )  # fmt: skip
        outer = scroller.inner
        gap_right = int(10 * s)  # room beside the scroll bar

        # -- the ways to take a screenshot
        card = Card(outer, app.themer, s, pad=16)
        card.pack(fill="x", padx=(0, gap_right))
        body = card.body
        grid = app._frame(body)
        grid.pack(fill="x")
        for column in range(COLUMNS):
            grid.columnconfigure(column, weight=1, uniform="tiles")
        self.tiles: dict[Mode, Tile] = {}
        gap = int(10 * s)
        for position, mode in enumerate(MODE_ORDER):
            tile = Tile(
                grid, app, tr(MODE_TITLES[mode]), tr(MODE_HINTS[mode]), lambda m=mode: self._take(m)
            )  # fmt: skip
            row, column = divmod(position, COLUMNS)
            tile.grid(
                row=row, column=column, sticky="nsew",
                padx=(0 if column == 0 else gap // 2, 0 if column == COLUMNS - 1 else gap // 2),
                pady=(0 if row == 0 else gap, 0),
            )  # fmt: skip
            self.tiles[mode] = tile
            self._shortcut_ids = {
                a.mode: a.id for a in hotkeys.ACTIONS if a.mode is not None
            }  # which shortcut belongs to which tile
            if mode in WINDOW_MODES and not windows.is_supported():
                tile.set_hint(tr("Windows only"))
                tile.set_enabled(False)

        # -- options: what to capture on the left, where and how it is saved on the right
        options = Card(outer, app.themer, s, pad=16)
        options.pack(fill="x", pady=(int(12 * s), 0), padx=(0, gap_right))
        app._label(options.body, tr("Options"), font=app.fonts.heading).pack(anchor="w")
        columns = app._frame(options.body)
        columns.pack(fill="x", pady=(int(10 * s), 0))
        columns.columnconfigure(0, weight=1, uniform="options")
        columns.columnconfigure(1, weight=1, uniform="options")
        left = app._frame(columns)
        left.grid(row=0, column=0, sticky="new", padx=(0, int(18 * s)))
        right = app._frame(columns)
        right.grid(row=0, column=1, sticky="new", padx=(int(18 * s), 0))
        self._build_capture_options(left)
        self._build_save_options(right)

        # -- what happens afterward
        after = Card(outer, app.themer, s, pad=16)
        after.pack(fill="x", pady=(int(12 * s), 0), padx=(0, gap_right))
        self._build_after_options(after.body)

        # -- result of the last screenshot
        self.open_button = PillButton(
            bar, app.themer, s, tr("Open folder"), self._open_folder, font=app.fonts.base,
            height=32, parent_bg="bg",
        )  # fmt: skip
        self.open_button.pack(side="right")
        self.status = app._label(
            bar, self._default_status(), role="muted", bg="bg", font=app.fonts.small,
            justify="left", wraplength=int(700 * s),
        )  # fmt: skip
        self.status.pack(side="left", fill="x", expand=True)
        self._refresh_shortcuts()
        self.controller.listeners.append(self._on_status)
        self._load_monitors()
        self._refresh_hints()

    # -- the option groups ---------------------------------------------------------------

    def _build_capture_options(self, left: tk.Frame) -> None:
        app, s = self.app, self.app.scale
        app._label(left, tr("Monitor for “Full screen” and “Delayed”"), role="muted",
                   font=app.fonts.small).pack(anchor="w")  # fmt: skip
        self.monitors: list[screens.Monitor] = []
        self.monitor_box = Dropdown(left, app.themer, s, app.fonts, self._on_monitor)
        self.monitor_box.pack(fill="x", pady=(int(3 * s), 0))
        app._label(left, tr("Delay for “Delayed”"), role="muted", font=app.fonts.small).pack(
            anchor="w", pady=(int(12 * s), 0)
        )
        delay = self.controller.delay()
        choices = [(str(n), tr("{n} s", n=n)) for n in DELAY_CHOICES]
        if delay not in DELAY_CHOICES:
            choices.append((str(delay), tr("{n} s", n=delay)))
        self.delay_switch = Segmented(
            left, app.themer, s, choices, str(delay), self._on_delay, app.fonts.small
        )  # fmt: skip
        self.delay_switch.pack(anchor="w", pady=(int(3 * s), 0))
        toggle = app._frame(left)
        toggle.pack(fill="x", pady=(int(14 * s), 0))
        self.hide_switch = Switch(
            toggle, app.themer, s, self.controller.hide_app(), self._on_hide
        )  # fmt: skip
        self.hide_switch.pack(side="right")
        label = app._label(toggle, tr("Hide this window while taking the screenshot"))
        label.pack(side="left")
        label.bind("<Button-1>", lambda _e: self.hide_switch.toggle())
        back = app._frame(left)
        back.pack(fill="x", pady=(int(8 * s), 0))
        self.back_switch = Switch(
            back, app.themer, s, self.controller.bring_back(), self._on_bring_back
        )  # fmt: skip
        self.back_switch.pack(side="right")
        back_label = app._label(back, tr("Show this window again after the screenshot"))
        back_label.pack(side="left")
        back_label.bind("<Button-1>", lambda _e: self.back_switch.toggle())

    def _on_bring_back(self, value: bool) -> None:
        self.app.prefs.set("shot_bring_back", bool(value))

    def _build_save_options(self, right: tk.Frame) -> None:
        from .app import QUALITY_CHOICES

        app, s = self.app, self.app.scale
        controller = self.controller
        app._label(right, tr("Save screenshots in"), role="muted", font=app.fonts.small).pack(
            anchor="w"
        )
        row = app._frame(right)
        row.pack(fill="x", pady=(int(3 * s), 0))
        self._folder_text = tk.StringVar()
        self.folder_box = PathBox(
            row, app, self._folder_text, shown=self._folder_shown, apply=self._set_folder
        )
        self.folder_box.pack(side="left", fill="x", expand=True)
        PillButton(
            row, app.themer, s, tr("Browse…"), self._browse_folder, font=app.fonts.base, height=32
        ).pack(side="left", padx=(int(8 * s), 0))  # fmt: skip
        PillButton(
            row, app.themer, s, tr("Default"), self._default_folder, font=app.fonts.base, height=32
        ).pack(side="left", padx=(int(6 * s), 0))  # fmt: skip
        self._show_folder()

        app._label(right, tr("Picture format"), role="muted", font=app.fonts.small).pack(
            anchor="w", pady=(int(12 * s), 0)
        )
        row = app._frame(right)
        row.pack(fill="x", pady=(int(3 * s), 0))
        Segmented(
            row, app.themer, s, [("PNG", "PNG"), ("JPEG", "JPEG"), ("WEBP", "WebP")],
            controller.fmt(), self._on_format, app.fonts.small,
        ).pack(side="left")  # fmt: skip
        # the quality sits beside the format and is only shown for JPEG and WebP
        self.quality_box = Dropdown(
            row, app.themer, s, app.fonts, self._on_quality, select_on_pick=True
        )  # fmt: skip
        self.quality_box.configure(width=int(190 * s))
        nearest = min(QUALITY_CHOICES, key=lambda item: abs(item[0] - controller.quality()))
        self.quality_box.set_rows(
            [DropdownRow(ITEM, label) for _value, label in QUALITY_CHOICES],
            QUALITY_CHOICES.index(nearest),
        )
        self._update_quality_visibility(controller.fmt())
        self.size_label = app._label(
            right, "", role="muted", font=app.fonts.small, justify="left", wraplength=int(430 * s)
        )  # fmt: skip
        self.size_label.pack(anchor="w", pady=(int(8 * s), 0))
        self._update_size()

    def _build_after_options(self, body: tk.Frame) -> None:
        app, s = self.app, self.app.scale
        app._label(body, tr("After taking a screenshot"), font=app.fonts.heading).pack(anchor="w")
        app._label(
            body, tr("What happens to the picture, for each way of taking one."), role="muted",
            font=app.fonts.small,
        ).pack(anchor="w")  # fmt: skip
        columns = app._frame(body)
        columns.pack(fill="x", pady=(int(4 * s), 0))
        for column in range(AFTER_COLUMNS):
            columns.columnconfigure(column, weight=1, uniform="after")
        rows = [DropdownRow(ITEM, tr(AFTER_LABELS[a])) for a in AFTER_ORDER]
        per_column = -(-len(MODE_ORDER) // AFTER_COLUMNS)  # rounded up
        self.after_boxes: dict[Mode, Dropdown] = {}
        for position, mode in enumerate(MODE_ORDER):
            column, line_number = divmod(position, per_column)
            line = app._frame(columns)
            line.grid(
                row=line_number, column=column, sticky="ew",
                padx=(0 if column == 0 else int(10 * s), 0 if column == AFTER_COLUMNS - 1
                      else int(10 * s)),
                pady=(int(8 * s), 0),
            )  # fmt: skip
            app._label(line, tr(MODE_TITLES[mode])).pack(side="left")
            box = Dropdown(
                line, app.themer, s, app.fonts, lambda index, m=mode: self._on_after(m, index),
                select_on_pick=True,
            )  # fmt: skip
            box.configure(width=int(170 * s))
            box.pack(side="right")
            box.set_rows(rows, AFTER_ORDER.index(self.controller.after_choice(mode)))
            self.after_boxes[mode] = box

    # -- saving options ------------------------------------------------------------------

    def _show_folder(self) -> None:
        self._folder_text.set(self._folder_shown())

    def _folder_shown(self) -> str:
        configured = str(self.app.prefs.get("shot_folder", "") or "")
        return configured or tr('Default ({folder})', folder=output.default_folder())

    def _set_folder(self, folder: str) -> None:
        """An empty `folder` restores the default."""
        self.app.prefs.set("shot_folder", folder)
        self._show_folder()
        self._update_size()
        self._on_status(self._default_status(), None)

    def leave_check(self, retry) -> bool:
        return self.folder_box.commit(retry)

    def _browse_folder(self) -> None:
        current = self.controller.folder()
        chosen = filedialog.askdirectory(
            parent=self.winfo_toplevel(), title=tr("Choose a folder for screenshots"),
            initialdir=str(current) if current.exists() else None, mustexist=False,
        )  # fmt: skip
        if chosen:
            self._set_folder(chosen)

    def _default_folder(self) -> None:
        self._set_folder("")

    def _on_format(self, value: str) -> None:
        self.app.prefs.set("shot_format", value)
        self._update_quality_visibility(value)
        self._update_size()

    def _update_quality_visibility(self, value: str) -> None:
        if value in ("JPEG", "WEBP"):
            self.quality_box.pack(side="right")
        else:
            self.quality_box.pack_forget()

    def _on_quality(self, position: int) -> None:
        from .app import QUALITY_CHOICES

        self.app.prefs.set("shot_quality", QUALITY_CHOICES[position][0])
        self._update_size()

    def _on_after(self, mode: Mode, position: int) -> None:
        saved = dict(self.app.prefs.get("shot_after") or {})
        saved[mode.value] = AFTER_ORDER[position].value
        self.app.prefs.set("shot_after", saved)

    # -- helpers -------------------------------------------------------------------------

    def _default_status(self) -> str:
        return tr('Screenshots are saved in {path}', path=self.controller.folder())

    # -- the shortcut shown on each tile ---------------------------------------------------

    def _refresh_shortcuts(self) -> None:
        service = self.app.shortcuts
        for mode, tile in self.tiles.items():
            action_id = self._shortcut_ids[mode]
            combo = service.model.get(action_id)
            if combo is None:
                text, role = tr("Set shortcut"), "muted"
            else:
                text = combo.display.replace(" + ", "+")
                failed = action_id in service.problems and service.model.master_enabled()
                role = "danger" if failed else "muted"
            tile.set_shortcut(text, role, lambda a=action_id: self._change_shortcut(a))

    def _change_shortcut(self, action_id: str) -> None:
        ShortcutDialog(self.app, self.app.shortcuts, action_id, self._refresh_shortcuts, self)

    def on_show(self) -> None:
        self._load_monitors()
        self._refresh_hints()
        self._refresh_shortcuts()
        if self.controller.last_path is None:
            self.status.configure(text=self._default_status())

    def _load_monitors(self) -> None:
        self.monitors = screens.list_monitors()
        rows = [DropdownRow(ITEM, m.label) for m in self.monitors]
        chosen = min(self.controller.monitor_index(), len(self.monitors) - 1)
        self.monitor_box.set_rows(rows, chosen)

    def _update_size(self) -> None:
        """How big a full-screen picture is with the chosen format, and the room left."""
        label = getattr(self, "size_label", None)
        if label is None:
            return
        chosen = None
        if self.monitors:
            chosen = self.monitors[min(self.controller.monitor_index(), len(self.monitors) - 1)]
        pixels = chosen.width * chosen.height if chosen else 1920 * 1080
        controller = self.controller
        label.configure(
            text=sizing.picture_summary(
                controller.fmt(), controller.quality(), pixels, controller.folder()
            )
        )  # fmt: skip

    def _refresh_hints(self) -> None:
        self._update_size()
        if not self.monitors:
            return
        chosen = self.monitors[min(self.controller.monitor_index(), len(self.monitors) - 1)]
        if len(self.monitors) > 1:
            self.tiles[Mode.FULL].set_hint(f"{chosen.label.split(' · ')[0]} only")
        else:
            self.tiles[Mode.FULL].set_hint(tr(MODE_HINTS[Mode.FULL]))
        self.tiles[Mode.DELAYED].set_hint(
            tr('Full screen after {seconds} s', seconds=self.controller.delay())
        )  # fmt: skip

    def _take(self, mode: Mode) -> None:
        if not self.folder_box.commit(then=lambda: self._take(mode)):
            return
        self.controller.take(mode, restore=True)

    def _on_monitor(self, position: int) -> None:
        self.app.prefs.set("shot_monitor", position)
        self.monitor_box.set_selected(position)
        self._refresh_hints()

    def _on_delay(self, value: str) -> None:
        self.app.prefs.set("shot_delay", int(value))
        self._refresh_hints()

    def _on_hide(self, value: bool) -> None:
        self.app.prefs.set("shot_hide_app", bool(value))

    def _on_status(self, text: str, path: Path | None) -> None:
        try:
            if not self.winfo_exists():
                return
            self.status.configure(text=text)
        except tk.TclError:
            return

    def _open_folder(self) -> None:
        path = self.controller.last_path
        target = path.parent if path is not None else self.controller.folder()
        if not open_folder(target):
            self.status.configure(text=tr("Nothing has been saved in that folder yet."))
