"""Settings window: appearance and sounds."""

from __future__ import annotations

import logging
import queue
import threading
import tkinter as tk
from tkinter import ttk
from typing import TYPE_CHECKING

from .. import (
    COPYRIGHT,
    DESCRIPTION,
    ISSUES_URL,
    LICENSE_NAME,
    RELEASE_DATE,
    RELEASES_URL,
    REPO_URL,
    display_version,
    hotkeys,
)
from ..audio import SoundEvent
from ..downloads import InstallResult
from ..i18n import is_rtl, tr
from .card_layout import TITLES as CARD_TITLES
from .dialogs import LinkField, open_link
from .dropdown import ITEM, Dropdown, DropdownRow
from .free_move import stage
from .fs import open_folder
from .my_tab import WHOLE_PAGES
from .shortcut_dialog import ShortcutDialog
from .widgets import (
    CopyIcon,
    PillButton,
    ScrollFrame,
    Segmented,
    Slider,
    Switch,
    bring_to_front,
    seconds_only,
    set_dark_titlebar,
)

if TYPE_CHECKING:  # pragma: no cover
    from .app import App

LOGGER = logging.getLogger("bookscreenshot.gui")

EVENT_LABELS = {
    SoundEvent.CAPTURE_STARTED: "Capture started",
    SoundEvent.CAPTURE_PAUSED: "Capture paused",
    SoundEvent.CAPTURE_RESUMED: "Capture resumed",
    SoundEvent.CAPTURE_COMPLETED: "Capture finished",
    SoundEvent.CAPTURE_FAILED: "Capture failed",
    SoundEvent.PDF_GENERATED: "PDF created",
}


# the screenshot shortcuts are shown on the Screenshot tab, beside their buttons
SETTINGS_ACTIONS = [a for a in hotkeys.ACTIONS if a.mode is None]


def _release_date() -> str:
    month, day, year = RELEASE_DATE.replace(",", "").split()
    return tr("{month} {day}, {year}", month=tr(month), day=day, year=year)


class SettingsPage(tk.Frame):
    """The Settings tab."""

    def __init__(self, parent: tk.Misc, app: App):
        super().__init__(parent)
        self.app = app
        s = app.scale
        self.configure(bg=app.themer.p["bg"])
        app.themer.track(self, bg="bg")

        scroller = ScrollFrame(self, app.themer)
        scroller.pack(fill="both", expand=True, padx=(int(22 * s), int(12 * s)), pady=int(16 * s))
        app.free.add_scrollbar(scroller, "scrollbar.settings")
        self.body = scroller.inner
        self._build_appearance()
        self._build_tabs_section()
        self._build_capture()
        self._build_window()
        self._build_shortcuts()
        self._build_backup()
        self._build_sounds()
        self._build_storage()
        self._build_about()

    def on_show(self) -> None:
        self.create_folder_switch.set(not self.app.is_prompt_hidden("create_folder"))
        self._refresh_shortcuts()

    # -- helpers ----------------------------------------------------------------

    def _section(self, title: str, key: str) -> tk.Frame:
        s = self.app.scale
        card, moved = self.app.new_card("settings", key, self.body, pad=18)
        if moved:
            self.app.pack_on_my_tab(card)
        else:
            card.pack(fill="x", pady=(0, int(14 * s)), padx=(0, int(10 * s)))
        self.app._words(
            f"settings.{key}.title", card.body, title, {"anchor": "w"}, font=self.app.fonts.heading
        )  # fmt: skip
        return card.body

    def _row(
        self, parent: tk.Misc, text: str, hint: str = "", item: str = "", key: str = ""
    ) -> tk.Frame:  # fmt: skip
        """A line with its text on the left; `item` ("card.item") lets it be hidden or moved."""
        s = self.app.scale
        if item:
            parent = self.app.new_item(f"settings.{item}", text, parent, top=12)
        row = self.app._frame(parent)
        row.pack(fill="x", pady=(0 if item else int(12 * s), 0))
        left = self.app._frame(row)
        left.pack(side="left", fill="x", expand=True)
        row.piece = f"settings.{item or key}"
        self.app._words(f"{row.piece}.text", left, text, {"anchor": "w"})
        if hint:
            self.app._words(
                f"{row.piece}.hint", left, hint, {"anchor": "w", "pady": (2, 0)},
                role="muted", font=self.app.fonts.small, justify="left", wraplength=int(360 * s),
            )  # fmt: skip
        return row

    def _control(self, row: tk.Frame, name: str, build, **pack):
        """The control at the side of a row; it can be dragged."""
        return self.app._piece(f"{row.piece}.{name}", row, build, **pack)

    # -- appearance -----------------------------------------------------------------

    def _build_tabs_section(self) -> None:
        app = self.app
        body = self._section(tr("Tabs"), "tabs")
        app._words(
            "settings.tabs.intro", body,
            tr("Turn a tab off to take it out of the window. Its features and shortcuts keep "
               "working. At least one tab stays."),
            {"anchor": "w"}, role="muted", font=app.fonts.small, justify="left",
            wraplength=int(480 * app.scale),
        )  # fmt: skip
        self.tab_switches: dict[str, Switch] = {}
        for key, title in app.TAB_ITEMS:
            row = self._row(body, tr(title), key=f"tabs.{key}")
            self.tab_switches[key] = self._control(row, "switch", lambda m, k=key: Switch(
                m, app.themer, app.scale, k in app.shown_tabs(),
                lambda on: self._on_tab_switch(k, on),
            ), side="right")  # fmt: skip
            if key in WHOLE_PAGES:
                self._control(row, "send", lambda m, k=key: PillButton(
                    m, app.themer, app.scale,
                    tr("Send back") if app.page_moved(k) else tr("To My tab"),
                    lambda: app.move_card("settings", f"{k}.page"),
                    font=app.fonts.small, height=28,
                ), side="right", padx=int(10 * app.scale))  # fmt: skip
            if key in CARD_TITLES and not app.page_moved(key):
                self._control(row, "customize", lambda m, k=key: PillButton(
                    m, app.themer, app.scale, tr("Customize"), lambda: app.customize(k),
                    font=app.fonts.small, height=28,
                ), side="right", padx=int(10 * app.scale))  # fmt: skip
        self._build_presets(body)

    def _build_presets(self, body) -> None:
        """Saved layouts: which tabs show, and where their cards are."""
        app, s = self.app, self.app.scale
        app._words("settings.tabs.presets.title", body, tr("Layout presets"),
                   {"anchor": "w", "pady": (int(16 * s), 0)})  # fmt: skip
        names = list(app.presets())
        now = app.layout_now()
        current = next((i + 1 for i, n in enumerate(names) if app.presets()[n] == now), None)
        if now == {"hidden_tabs": [], "card_layout": {}, "mine": []}:
            current = 0

        def picked(index: int) -> None:
            app.apply_preset(None if index == 0 else names[index - 1])

        row = app._frame(body)
        row.pack(fill="x", pady=(int(4 * s), 0))
        page = stage(row)

        def button(name: str, line: tk.Frame, text: str, command) -> None:
            app._piece(f"settings.tabs.presets.{name}", line, lambda m: PillButton(
                m, app.themer, s, text, command, font=app.fonts.small, height=30
            ), side="right", padx=(int(8 * s), 0))  # fmt: skip

        self.preset_menu = Dropdown(page, app.themer, s, app.fonts, picked)
        self.preset_menu.set_rows(
            [DropdownRow(ITEM, n) for n in [tr("Default layout"), *names]], current
        )
        app.free.add("settings.tabs.presets.list", self.preset_menu, row,
                     side="left", fill="x", expand=True)  # fmt: skip
        button("delete", row, tr("Delete"), self._delete_preset)
        row = app._frame(body)
        row.pack(fill="x", pady=(int(6 * s), 0))
        self.preset_name = tk.StringVar(value=names[current - 1] if current else "")
        app._piece("settings.tabs.presets.name", row,
                   lambda m: app._entry(m, self.preset_name), side="left", fill="x", expand=True)
        button("save", row, tr("Save preset"), self._save_preset)
        app._words(
            "settings.tabs.presets.help", body,
            tr("Type a name and save the layout you have now."), {"anchor": "w", "pady": (2, 0)},
            role="muted", font=app.fonts.small,
        )  # fmt: skip
        self.preset_body = body

    def _save_preset(self) -> None:
        name = self.preset_name.get().strip()[:40]
        if name:
            self.app.save_preset(name)
            self._refresh_presets()

    def _delete_preset(self) -> None:
        name = self.preset_name.get().strip()
        if name in self.app.presets():
            self.app.delete_preset(name)
            self._refresh_presets()

    def _refresh_presets(self) -> None:
        names = list(self.app.presets())
        now = self.app.layout_now()
        current = next((i + 1 for i, n in enumerate(names) if self.app.presets()[n] == now), None)
        self.preset_menu.on_pick = lambda i: self.app.apply_preset(None if i == 0 else names[i - 1])
        self.preset_menu.set_rows(
            [DropdownRow(ITEM, n) for n in [tr("Default layout"), *names]], current
        )

    def _on_tab_switch(self, key: str, on: bool) -> None:
        if not self.app.set_tab_hidden(key, not on):
            self.tab_switches[key].set(True)  # the last one stays

    def _build_appearance(self) -> None:
        app, s = self.app, self.app.scale
        body = self._section(tr("Appearance"), "appearance")
        row = self._row(
            body, tr("Switch themes instantly"),
            tr("Skip the fade when changing between light and dark."),
            item="appearance.instant",
        )  # fmt: skip
        self.instant_switch = self._control(row, "switch", lambda m: Switch(
            m, app.themer, s, app.fade_instant, self._on_instant_changed
        ), side="right")  # fmt: skip

        row = self._row(
            body, tr("Fade duration (seconds)"),
            tr("The window fades out and back in while the colors change. 0 switches instantly."),
            item="appearance.fade",
        )  # fmt: skip
        self.fade_var = tk.StringVar(value=f"{app.fade_seconds:g}")
        self.fade_spin = ttk.Spinbox(
            stage(row), from_=0, to=30, increment=1, textvariable=self.fade_var, width=6,
            style="Field.TSpinbox", validate="key", validatecommand=seconds_only(self),
            font=app.fonts.base,
        )  # fmt: skip
        app.free.add(f"{row.piece}.box", self.fade_spin, row, side="right")
        self.fade_var.trace_add("write", lambda *_a: self._on_fade_changed())
        self._update_fade_state()

    def _on_instant_changed(self, value: bool) -> None:
        self.app.set_fade_instant(value)
        self._update_fade_state()

    def _on_fade_changed(self) -> None:
        text = self.fade_var.get().strip()
        try:
            seconds = float(text)
        except ValueError:
            return  # empty, or only a dot so far
        self.app.set_fade_seconds(seconds)

    def _update_fade_state(self) -> None:
        state = "disabled" if self.app.fade_instant else "normal"
        self.fade_spin.configure(state=state)

    # -- capture --------------------------------------------------------------------

    def _build_capture(self) -> None:
        app, s = self.app, self.app.scale
        body = self._section(tr("Capture"), "capture")
        row = self._row(
            body, tr("When a capture finishes"),
            tr("Show the result screen, or go straight to a new capture with a one-line summary."),
            item="capture.finish",
        )  # fmt: skip
        self._control(row, "switch", lambda m: Segmented(
            m, app.themer, s, [("result", tr("Show result")), ("new", tr("New capture"))],
            app.after_finish, app.set_after_finish, app.fonts.small,
        ), side="right")  # fmt: skip
        row = self._row(
            body, tr("Stop when the mouse rests in a screen corner"),
            tr("Hold the pointer in any corner for a moment to stop, like pressing Esc."),
            item="capture.corner",
        )  # fmt: skip
        self._control(row, "switch", lambda m: Switch(
            m, app.themer, s, app.corner_stop, app.set_corner_stop
        ), side="right")  # fmt: skip
        row = self._row(
            body, tr("Keep the computer awake while capturing"),
            tr("Stops Windows from sleeping or turning the screen off in the middle of a capture."),
            item="capture.awake",
        )  # fmt: skip
        self._control(row, "switch", lambda m: Switch(
            m, app.themer, s, app.keep_awake, app.set_keep_awake
        ), side="right")  # fmt: skip
        row = self._row(
            body, tr("Bring this window back when a capture finishes"),
            tr("If this is off, the window stays where it is and a small notice appears instead."),
            item="capture.back",
        )  # fmt: skip
        self._control(row, "switch", lambda m: Switch(
            m, app.themer, s, app.finish_bring_back, app.set_finish_bring_back
        ), side="right")  # fmt: skip
        row = self._row(
            body, tr("Ask before creating a folder"),
            tr("When you type a folder that doesn’t exist, ask first. If this is off, it is "
               "created without asking."),
            item="capture.ask",
        )  # fmt: skip
        self.create_folder_switch = self._control(row, "switch", lambda m: Switch(
            m, app.themer, s, not app.is_prompt_hidden("create_folder"),
            lambda value: app.set_prompt_hidden("create_folder", not value),
        ), side="right")  # fmt: skip

    # -- window ----------------------------------------------------------------------

    def _build_window(self) -> None:
        app, s = self.app, self.app.scale
        body = self._section(tr("Window"), "window")
        row = self._row(
            body, tr("Minimize to the system tray"),
            tr("The close button hides the window in the tray, an icon by the clock, instead of "
            "quitting; click the icon to bring the window back, or choose Quit in its menu. "
            "The minimize button still minimizes to the taskbar. Screenshots and captures that "
            "hide this window use the tray too."),
            item="window.tray",
        )  # fmt: skip
        self._control(row, "switch", lambda m: Switch(
            m, app.themer, s, bool(app.prefs.get("tray_minimize", False)),
            lambda value: app.prefs.set("tray_minimize", bool(value)),
        ), side="right")  # fmt: skip

    # -- shortcuts ------------------------------------------------------------------

    def _build_shortcuts(self) -> None:
        app, s = self.app, self.app.scale
        service = app.shortcuts
        body = self._section(tr("Shortcuts"), "shortcuts")
        hint = (
            tr("They work in any program, also while this window is minimized or hidden. "
            "The screenshot shortcuts are on the Screenshot tab.")
        )
        if not service.available:
            hint += tr(" (Windows only.)")
        row = self._row(body, tr("Use shortcuts anywhere"), hint, item="shortcuts.anywhere")
        self._shortcut_master = self._control(row, "switch", lambda m: Switch(
            m, app.themer, s, service.model.master_enabled(), self._on_shortcuts_master
        ), side="right")  # fmt: skip
        self._shortcut_buttons: dict[str, PillButton] = {}
        self._shortcut_notes: dict[str, tk.Label] = {}
        for action in SETTINGS_ACTIONS:
            name = f"settings.shortcuts.{action.id.replace('.', '_')}"
            holder = app.new_item(name, tr(action.label), body)
            line = self._row(holder, tr(action.label), key=name.removeprefix("settings."))
            self._shortcut_buttons[action.id] = self._control(line, "keys", lambda m, a=action.id: (
                PillButton(m, app.themer, s, "", lambda: self._change_shortcut(a),
                           font=app.fonts.base, height=30, min_width=int(170 * s))
            ), side="right")  # fmt: skip
            noted = app._frame(holder)  # shown only while there is something to say
            note = app._words(
                f"{name}.note", noted, "", {"anchor": "w"}, role="danger", font=app.fonts.small,
                justify="left", wraplength=int(520 * s),
            )  # fmt: skip
            self._shortcut_notes[action.id] = app._shows_in(note, noted)
        footer = app._frame(body)
        footer.pack(fill="x", pady=(int(14 * s), 0))
        app._piece("settings.shortcuts.reset", footer, lambda m: PillButton(
            m, app.themer, s, tr("Reset all to defaults"), self._reset_shortcuts,
            font=app.fonts.base, height=30,
        ), side="left")  # fmt: skip
        self._refresh_shortcuts()

    def _refresh_shortcuts(self) -> None:
        service = self.app.shortcuts
        for action in SETTINGS_ACTIONS:
            combo = service.model.get(action.id)
            self._shortcut_buttons[action.id].set_text(combo.display if combo else tr("Not set"))
            note, reason = self._shortcut_notes[action.id], service.problems.get(action.id)
            if reason and service.model.master_enabled():
                note.configure(text=reason)
                note.pack(anchor="w", pady=(2, 0))
            else:
                note.pack_forget()

    def _on_shortcuts_master(self, value: bool) -> None:
        self.app.shortcuts.set_master(bool(value))
        self._refresh_shortcuts()

    def _change_shortcut(self, action_id: str) -> None:
        ShortcutDialog(self.app, self.app.shortcuts, action_id, self._refresh_shortcuts, self)

    def _reset_shortcuts(self) -> None:
        self.app.shortcuts.reset_all()
        self._refresh_shortcuts()

    # -- backup ----------------------------------------------------------------------

    def _build_backup(self) -> None:
        app, s = self.app, self.app.scale
        body = self._section(tr("Backup"), "backup")
        row = self._row(
            body, tr("Export or import settings"),
            tr("One file with your settings, custom profiles and shortcuts, for a new computer or "
            "a fresh install. Importing restarts the program."),
            item="backup.export",
        )  # fmt: skip
        self._control(row, "import", lambda m: PillButton(
            m, app.themer, s, tr("Import…"), lambda: app.import_settings(self),
            font=app.fonts.base, height=32,
        ), side="right")  # fmt: skip
        self._control(row, "export", lambda m: PillButton(
            m, app.themer, s, tr("Export…"), lambda: app.export_settings(self),
            font=app.fonts.base, height=32,
        ), side="right", padx=(0, int(8 * s)))  # fmt: skip

    # -- sounds ---------------------------------------------------------------------

    def _build_sounds(self) -> None:
        app, s = self.app, self.app.scale
        body = self._section(tr("Sounds"), "sounds")
        row = self._row(
            body, tr("Play notification sounds"),
            tr("Short sounds when a capture starts, pauses, resumes, finishes or fails, and when "
            "a PDF is ready."),
            item="sounds.play",
        )  # fmt: skip
        self.audio_switch = self._control(row, "switch", lambda m: Switch(
            m, app.themer, s, app.audio_enabled, self._on_audio_toggled
        ), side="right")  # fmt: skip

        master = self.app._frame(
            app.new_item("settings.sounds.volume", tr("Master volume"), body, top=14)
        )
        master.pack(fill="x")
        app._words("settings.sounds.volume.text", master, tr("Master volume"), {"side": "left"})
        self.master_label = app._words(
            "settings.sounds.volume.value", master, "", {"side": "right"},
            role="muted", font=app.fonts.small, width=5,
        )  # fmt: skip
        app._piece("settings.sounds.volume.slider", master, lambda m: Slider(
            m, app.themer, s, app.audio_settings.master_volume,
            command=self._on_master, on_release=self._on_master_released, width=200,
        ), side="right")  # fmt: skip
        self.master_label.configure(text=f"{app.audio_settings.master_volume}%")

        app._words(
            "settings.sounds.each", body, tr("Each notification"),
            {"anchor": "w", "pady": (int(14 * s), 0)}, role="muted", font=app.fonts.small,
        )  # fmt: skip
        self.event_labels: dict[SoundEvent, tk.Label] = {}
        for event, label in EVENT_LABELS.items():
            label = tr(label)
            item = app.audio_settings.event(event)
            box = app.new_item(f"settings.sounds.{event.name.lower()}", label, body, top=8)
            line = self.app._frame(box)
            line.pack(fill="x")
            name = f"settings.sounds.{event.name.lower()}"
            app._piece(f"{name}.switch", line, lambda m, e=event, it=item: Switch(
                m, app.themer, s, it.enabled,
                lambda value: self._on_event_toggled(e, value),
            ), side="left")  # fmt: skip
            app._words(f"{name}.text", line, label, {"side": "left", "padx": (10, 0)},
                       font=app.fonts.base)  # fmt: skip
            self.event_labels[event] = app._words(
                f"{name}.value", line, f"{item.volume}%", {"side": "right"},
                role="muted", font=app.fonts.small, width=5,
            )  # fmt: skip
            app._piece(f"{name}.slider", line, lambda m, e=event, it=item: Slider(
                m, app.themer, s, it.volume,
                command=lambda v: self._on_event_volume(e, v),
                on_release=lambda v: self._on_event_released(e),
                width=150,
            ), side="right")  # fmt: skip
            source = self.app._frame(box)
            source.pack(fill="x", pady=(int(2 * s), 0), padx=(int(50 * s), 0))
            custom_count = len(app.audio.library.playable(event))
            app._piece(f"{name}.source", source, lambda m, e=event, it=item: Segmented(
                m, app.themer, s, [("default", tr("Default")), ("custom", tr("Custom"))],
                "custom" if it.use_custom else "default",
                lambda value: self._on_event_source(e, value), app.fonts.small, height=26,
            ), side="left")  # fmt: skip
            note = (
                tr("{count} custom files", count=custom_count)
                if custom_count
                else tr("no custom files: the default plays")
            )
            app._words(f"{name}.note", source, note, {"side": "left", "padx": (10, 0)},
                       role="muted", font=app.fonts.small)  # fmt: skip

        app._words(
            "settings.sounds.own", body,
            tr("Your own sounds: put audio files in the folder named after an event. They replace "
            "that event’s default sound and play in alphabetical order. A new event interrupts "
            "the previous sound."),
            {"anchor": "w", "pady": (int(14 * s), 0)},
            role="muted", font=app.fonts.small, justify="left", wraplength=int(480 * s),
        )  # fmt: skip
        folder_row = self.app._frame(body)
        folder_row.pack(fill="x", pady=(int(8 * s), 0))
        self.folder_var = tk.StringVar(value=str(app.audio.custom_root))
        entry = ttk.Entry(
            stage(folder_row), textvariable=self.folder_var, state="readonly", style="Field.TEntry",
            font=app.fonts.small,
        )  # fmt: skip
        app.free.add("settings.sounds.folder.box", entry, folder_row,
                     side="left", fill="x", expand=True)  # fmt: skip
        app._piece("settings.sounds.folder.open", folder_row, lambda m: PillButton(
            m, app.themer, s, tr("Open folder"), self._open_custom_folder,
            font=app.fonts.base, height=32,
        ), side="left", padx=(int(8 * s), 0))  # fmt: skip

    def _on_master(self, value: int) -> None:
        self.app.set_audio_master(value, persist=False)
        self.master_label.configure(text=f"{value}%")

    def _on_master_released(self, _value: int) -> None:
        self.app.set_audio_master(self.app.audio_settings.master_volume)
        self.app.audio.notify(SoundEvent.CAPTURE_COMPLETED)  # lets you hear the new level

    def _on_event_source(self, event: SoundEvent, value: str) -> None:
        self.app.set_audio_event(event, use_custom=(value == "custom"))
        self.app.audio.notify(event)  # lets you hear which one is now chosen

    def _on_event_toggled(self, event: SoundEvent, value: bool) -> None:
        self.app.set_audio_event(event, enabled=value)

    def _on_event_volume(self, event: SoundEvent, value: int) -> None:
        self.app.set_audio_event(event, volume=value, persist=False)
        self.event_labels[event].configure(text=f"{value}%")

    def _on_event_released(self, event: SoundEvent) -> None:
        self.app.set_audio_event(event)  # saves
        self.app.audio.notify(event)  # lets you hear the new level

    def _on_audio_toggled(self, value: bool) -> None:
        self.app.set_audio_enabled(value)

    def _open_custom_folder(self) -> None:
        open_folder(self.app.audio.custom_root)

    # -- storage --------------------------------------------------------------------

    def _build_storage(self) -> None:
        app, s = self.app, self.app.scale
        body = self._section(tr("Temporary files"), "temporary")
        app._words(
            "settings.temporary.intro", body,
            tr("BookScreenshot keeps everything inside its own folder. Reduced-volume copies of "
            "sounds are cached in the cache folder; nothing is written elsewhere."),
            {"anchor": "w", "pady": (int(6 * s), 0)},
            role="muted", font=app.fonts.small, justify="left", wraplength=int(480 * s),
        )  # fmt: skip
        self.storage_label = app._words(
            "settings.temporary.sizes", body, "", {"anchor": "w", "pady": (int(10 * s), 0)},
            font=app.fonts.small, justify="left",
        )  # fmt: skip
        row = self.app._frame(body)
        row.pack(fill="x", pady=(int(8 * s), 0))
        for name, text, command, gap in (
            ("audio", tr("Clear audio cache"), self._clear_audio_cache, 0),
            ("other", tr("Clear other temporary files"), self._clear_other_temp, 8),
        ):
            app._piece(f"settings.temporary.{name}", row, lambda m, t=text, c=command: PillButton(
                m, app.themer, s, t, c, font=app.fonts.base
            ), side="left", padx=(int(gap * s), 0))  # fmt: skip
        self._update_storage()

    @staticmethod
    def _size_text(size: int) -> str:
        if size >= 1024 * 1024:
            return f"{size / 1024 / 1024:.1f} {tr('MB')}"
        return f"{size / 1024:.0f} {tr('KB')}"

    def _update_storage(self, message: str = "") -> None:
        audio = self._size_text(self.app.audio.cache_size())
        other = self._size_text(self.app.other_temp_size())
        text = tr("Audio cache: {audio}   ·   Other temporary files: {other}",
               audio=audio, other=other)
        self.storage_label.configure(text=f"{message}\n{text}" if message else text)

    def _clear_audio_cache(self) -> None:
        files, freed = self.app.clear_audio_cache()
        self._update_storage(
            tr("Removed {files} file(s), {size}.", files=files, size=self._size_text(freed))
        )  # fmt: skip

    def _clear_other_temp(self) -> None:
        files, freed = self.app.clear_other_temp()
        self._update_storage(
            tr("Removed {files} item(s), {size}.", files=files, size=self._size_text(freed))
        )  # fmt: skip

    # -- about ----------------------------------------------------------------------

    def _build_about(self) -> None:
        app, s = self.app, self.app.scale
        body = self._section(tr("About"), "about")
        joiner = "\n" if is_rtl() else " · "  # a date after Latin text would split
        app._words(
            "settings.about.version", body, f"{display_version()}{joiner}{_release_date()}",
            {"anchor": "w", "pady": (int(10 * s), 0)}, font=app.fonts.bold, justify="left",
        )  # fmt: skip
        app._words("settings.about.description", body, tr(DESCRIPTION), {"anchor": "w"},
                   role="muted", font=app.fonts.small)  # fmt: skip
        table = app._frame(body)
        table.pack(anchor="w")
        for index, (name, title, text, url) in enumerate((
            ("source", tr("Source code"), "github.com/RootlessMind/BookScreenshot", REPO_URL),
            ("downloads", tr("Downloads"), tr("Releases on GitHub"), RELEASES_URL),
            ("report", tr("Report a problem"), tr("Open an issue on GitHub"), ISSUES_URL),
            ("license", tr("License"), LICENSE_NAME, None),
            ("copyright", tr("Copyright"), COPYRIGHT.removeprefix("Copyright "), None),
        )):  # fmt: skip
            gap = (int(10 * s), 0)
            caption = app._frame(table)
            caption.grid(row=index, column=0, sticky="w", padx=(0, int(32 * s)), pady=gap)
            app._words(f"settings.about.{name}.label", caption, title, role="muted")
            cell = app._frame(table)
            cell.grid(row=index, column=1, sticky="w", pady=gap)
            page = stage(cell)
            if url and url.endswith(text):  # the address itself: select it to copy it
                link = LinkField(page, app, url, text=text, bg="surface", in_row=True)
            elif url:
                link = app._label(page, text, role="accent", font=app.fonts.base)
                link.configure(cursor="hand2")
                link.bind("<Button-1>", lambda _e, u=url: self.open_link(u))
            else:
                link = app._label(page, text)
            app.free.add(f"settings.about.{name}.value", link, cell, side="left")
            if url and not url.endswith(text):  # a caption that hides the address
                app.free.add(
                    f"settings.about.{name}.copy", CopyIcon(page, app.themer, s, url), cell,
                    side="left", padx=(int(8 * s), 0),
                )  # fmt: skip

    def open_link(self, url: str) -> None:
        """Open a web address in the person's browser."""
        open_link(url)


class InstallDialog(tk.Toplevel):
    """Shows installation progress and the final result."""

    def __init__(
        self,
        app: App,
        *,
        title: str,
        work,
        on_closed=None,
        on_cancel=None,
        parent: tk.Misc | None = None,
    ):
        """Progress window for a background job.

        `work(progress)` returns an `InstallResult`. `on_closed(ok)` runs when the window is
        closed after the job finished.
        `on_cancel()`, if given, adds a Cancel button that asks the job to stop.
        """
        super().__init__(parent or app.root)
        self.app = app
        self.on_closed = on_closed
        self._work_function = work
        self._queue: queue.Queue = queue.Queue()
        s = app.scale
        self.title(tr(title))
        self.transient(parent or app.root)
        self.resizable(False, False)
        self.configure(bg=app.themer.p["bg"])
        app.themer.track(self, bg="bg")
        body = tk.Frame(self)
        app.themer.track(body, bg="bg")
        body.pack(padx=int(24 * s), pady=int(20 * s))
        self.status = app._label(
            body, tr("Starting…"), bg="bg", justify="left", wraplength=int(440 * s)
        )  # fmt: skip
        self.status.pack(anchor="w")
        self.bar = ttk.Progressbar(
            body, style="Slim.Horizontal.TProgressbar", length=int(440 * s), maximum=100,
            mode="determinate",
        )  # fmt: skip
        self.bar.pack(pady=(int(14 * s), 0))
        self.close_button = PillButton(
            body, app.themer, s, tr("Close"), self.destroy, kind="primary", font=app.fonts.bold,
            parent_bg="bg", min_width=96,
        )  # fmt: skip
        self._on_cancel = on_cancel
        self.cancel_button = None
        if on_cancel is not None:
            self.cancel_button = PillButton(
                body, app.themer, s, tr("Cancel"), self._cancel, font=app.fonts.base,
                parent_bg="bg", min_width=96,
            )  # fmt: skip
            self.cancel_button.pack(anchor="e", pady=(int(16 * s), 0))
        self.protocol("WM_DELETE_WINDOW", self._close_if_finished)
        self._finished = False
        self.update_idletasks()
        root = app.root
        x = root.winfo_rootx() + (root.winfo_width() - self.winfo_reqwidth()) // 2
        y = root.winfo_rooty() + (root.winfo_height() - self.winfo_reqheight()) // 3
        self.geometry(f"+{max(0, x)}+{max(0, y)}")
        set_dark_titlebar(self, app.is_dark)
        bring_to_front(self)
        try:
            self.grab_set()
        except tk.TclError:
            pass
        threading.Thread(target=self._work, name="BackgroundJob", daemon=True).start()
        self.after(80, self._poll)

    def _work(self) -> None:
        try:
            report = lambda m, f: self._queue.put(("progress", m, f))  # noqa: E731
            result = self._work_function(report)
        except Exception as exc:  # defensive: the installer already catches its own errors
            LOGGER.exception("Background job crashed")
            result = InstallResult(False, tr("Installation failed: {error}", error=exc))
        self._queue.put(("done", result))

    def _cancel(self) -> None:
        if self._on_cancel is not None and self.cancel_button is not None:
            self.cancel_button.set_enabled(False)
            self.status.configure(text=tr("Canceling…"))
            self._on_cancel()

    def _poll(self) -> None:
        try:
            while True:
                item = self._queue.get_nowait()
                if item[0] == "progress":
                    _kind, message, fraction = item
                    self.status.configure(text=message)
                    if fraction is not None:
                        self.bar.configure(value=fraction * 100)
                else:
                    self._show_result(item[1])
                    return
        except queue.Empty:
            pass
        except tk.TclError:
            return
        self.after(80, self._poll)

    def _show_result(self, result: InstallResult) -> None:
        self._finished = True
        self._result_ok = result.ok
        if self.cancel_button is not None:
            self.cancel_button.pack_forget()
        self.app.themer.hook(self._recolor_status)
        self.bar.configure(value=100 if result.ok else 0)
        self.status.configure(
            text=result.message, fg=self.app.themer.p["ok" if result.ok else "danger"]
        )
        self.close_button.pack(anchor="e", pady=(int(16 * self.app.scale), 0))
        self.close_button.focus_set()
        self.bind("<Return>", lambda _e: self.destroy())
        self.bind("<Escape>", lambda _e: self.destroy())
        self.bind("<Destroy>", self._on_destroy)

    def _recolor_status(self, palette: dict[str, str]) -> None:
        self.status.configure(fg=palette["ok" if self._result_ok else "danger"])

    def _on_destroy(self, event: tk.Event) -> None:
        if event.widget is self:
            try:
                self.grab_release()
            except tk.TclError:
                pass
            if self.on_closed:
                self.on_closed(self._result_ok)

    def _close_if_finished(self) -> None:
        if self._finished:
            self.destroy()
