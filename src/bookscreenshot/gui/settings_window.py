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
from ..audio import SoundEvent, installer
from ..i18n import is_rtl, tr
from .dialogs import LinkField, open_link
from .fs import open_folder
from .shortcut_dialog import ShortcutDialog
from .widgets import (
    Card,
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
        self.body = scroller.inner
        self._build_appearance()
        self._build_capture()
        self._build_window()
        self._build_shortcuts()
        self._build_backup()
        self._build_sounds()
        self._build_storage()
        self._build_about()
        app.audio.support.check(force=True)  # pick up an install done outside the app
        self.refresh()
        app.themer.hook(
            lambda _palette: self.refresh()
        )  # re-applies status colors on theme change

    def on_show(self) -> None:
        self.create_folder_switch.set(not self.app.is_prompt_hidden("create_folder"))
        self.app.audio.support.check(force=True)  # pick up an install done outside the app
        self.refresh()
        self._refresh_shortcuts()

    # -- helpers ----------------------------------------------------------------

    def _section(self, title: str) -> tk.Frame:
        s = self.app.scale
        card = Card(self.body, self.app.themer, s, pad=18)
        card.pack(fill="x", pady=(0, int(14 * s)), padx=(0, int(10 * s)))
        self.app._label(card.body, title, font=self.app.fonts.heading).pack(anchor="w")
        return card.body

    def _row(self, parent: tk.Misc, text: str, hint: str = "") -> tk.Frame:
        s = self.app.scale
        row = self.app._frame(parent)
        row.pack(fill="x", pady=(int(12 * s), 0))
        left = self.app._frame(row)
        left.pack(side="left", fill="x", expand=True)
        self.app._label(left, text).pack(anchor="w")
        if hint:
            self.app._label(
                left, hint, role="muted", font=self.app.fonts.small, justify="left",
                wraplength=int(360 * s),
            ).pack(anchor="w", pady=(2, 0))  # fmt: skip
        return row

    # -- appearance -----------------------------------------------------------------

    def _build_appearance(self) -> None:
        app, s = self.app, self.app.scale
        body = self._section(tr("Appearance"))
        row = self._row(
            body, tr("Switch themes instantly"),
            tr("Skip the fade when changing between light and dark."),
        )  # fmt: skip
        self.instant_switch = Switch(row, app.themer, s, app.fade_instant, self._on_instant_changed)
        self.instant_switch.pack(side="right")

        row = self._row(
            body, tr("Fade duration (seconds)"),
            tr("The window fades out and back in while the colors change. 0 switches instantly."),
        )  # fmt: skip
        self.fade_var = tk.StringVar(value=f"{app.fade_seconds:g}")
        self.fade_spin = ttk.Spinbox(
            row, from_=0, to=30, increment=1, textvariable=self.fade_var, width=6,
            style="Field.TSpinbox", validate="key", validatecommand=seconds_only(self),
            font=app.fonts.base,
        )  # fmt: skip
        self.fade_spin.pack(side="right")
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
        body = self._section(tr("Capture"))
        row = self._row(
            body, tr("When a capture finishes"),
            tr("Show the result screen, or go straight to a new capture with a one-line summary."),
        )  # fmt: skip
        Segmented(
            row, app.themer, s, [("result", tr("Show result")), ("new", tr("New capture"))],
            app.after_finish, app.set_after_finish, app.fonts.small,
        ).pack(side="right")  # fmt: skip
        row = self._row(
            body, tr("Stop when the mouse rests in a screen corner"),
            tr("Hold the pointer in any corner for a moment to stop, like pressing Esc."),
        )  # fmt: skip
        Switch(row, app.themer, s, app.corner_stop, app.set_corner_stop).pack(side="right")
        row = self._row(
            body, tr("Keep the computer awake while capturing"),
            tr("Stops Windows from sleeping or turning the screen off in the middle of a capture."),
        )  # fmt: skip
        Switch(row, app.themer, s, app.keep_awake, app.set_keep_awake).pack(side="right")
        row = self._row(
            body, tr("Bring this window back when a capture finishes"),
            tr("If this is off, the window stays where it is and a small notice appears instead."),
        )  # fmt: skip
        Switch(
            row, app.themer, s, app.finish_bring_back, app.set_finish_bring_back
        ).pack(side="right")  # fmt: skip
        row = self._row(
            body, tr("Ask before creating a folder"),
            tr("When you type a folder that doesn’t exist, ask first. If this is off, it is "
               "created without asking."),
        )  # fmt: skip
        self.create_folder_switch = Switch(
            row, app.themer, s, not app.is_prompt_hidden("create_folder"),
            lambda value: app.set_prompt_hidden("create_folder", not value),
        )  # fmt: skip
        self.create_folder_switch.pack(side="right")

    # -- window ----------------------------------------------------------------------

    def _build_window(self) -> None:
        app, s = self.app, self.app.scale
        body = self._section(tr("Window"))
        row = self._row(
            body, tr("Minimize to the system tray"),
            tr("The close button hides the window in the tray, an icon by the clock, instead of "
            "quitting; click the icon to bring the window back, or choose Quit in its menu. "
            "The minimize button still minimizes to the taskbar. Screenshots and captures that "
            "hide this window use the tray too."),
        )  # fmt: skip
        Switch(
            row, app.themer, s, bool(app.prefs.get("tray_minimize", False)),
            lambda value: app.prefs.set("tray_minimize", bool(value)),
        ).pack(side="right")  # fmt: skip

    # -- shortcuts ------------------------------------------------------------------

    def _build_shortcuts(self) -> None:
        app, s = self.app, self.app.scale
        service = app.shortcuts
        body = self._section(tr("Shortcuts"))
        hint = (
            tr("They work in any program, also while this window is minimized or hidden. "
            "The screenshot shortcuts are on the Screenshot tab.")
        )
        if not service.available:
            hint += tr(" (Windows only.)")
        row = self._row(body, tr("Use shortcuts anywhere"), hint)
        self._shortcut_master = Switch(
            row, app.themer, s, service.model.master_enabled(), self._on_shortcuts_master
        )  # fmt: skip
        self._shortcut_master.pack(side="right")
        self._shortcut_buttons: dict[str, PillButton] = {}
        self._shortcut_notes: dict[str, tk.Label] = {}
        for action in SETTINGS_ACTIONS:
            holder = app._frame(body)
            holder.pack(fill="x")
            line = self._row(holder, tr(action.label))
            button = PillButton(
                line, app.themer, s, "", lambda a=action.id: self._change_shortcut(a),
                font=app.fonts.base, height=30, min_width=int(170 * s),
            )  # fmt: skip
            button.pack(side="right")
            self._shortcut_buttons[action.id] = button
            self._shortcut_notes[action.id] = app._label(
                holder, "", role="danger", font=app.fonts.small, justify="left",
                wraplength=int(520 * s),
            )  # fmt: skip
        footer = app._frame(body)
        footer.pack(fill="x", pady=(int(14 * s), 0))
        PillButton(
            footer, app.themer, s, tr("Reset all to defaults"), self._reset_shortcuts,
            font=app.fonts.base, height=30,
        ).pack(side="left")  # fmt: skip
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
        body = self._section(tr("Backup"))
        row = self._row(
            body, tr("Export or import settings"),
            tr("One file with your settings, custom profiles and shortcuts, for a new computer or "
            "a fresh install. Importing restarts the program."),
        )  # fmt: skip
        PillButton(
            row, app.themer, s, tr("Import…"), lambda: app.import_settings(self),
            font=app.fonts.base, height=32,
        ).pack(side="right")  # fmt: skip
        PillButton(
            row, app.themer, s, tr("Export…"), lambda: app.export_settings(self),
            font=app.fonts.base, height=32,
        ).pack(side="right", padx=(0, int(8 * s)))  # fmt: skip

    # -- sounds ---------------------------------------------------------------------

    def _build_sounds(self) -> None:
        app, s = self.app, self.app.scale
        body = self._section(tr("Sounds"))
        row = self._row(
            body, tr("Play notification sounds"),
            tr("Short sounds when a capture starts, pauses, resumes, finishes or fails, and when "
            "a PDF is ready."),
        )  # fmt: skip
        self.audio_switch = Switch(row, app.themer, s, app.audio_enabled, self._on_audio_toggled)
        self.audio_switch.pack(side="right")

        master = self.app._frame(body)
        master.pack(fill="x", pady=(int(14 * s), 0))
        self.app._label(master, tr("Master volume")).pack(side="left")
        self.master_label = self.app._label(master, "", role="muted", font=app.fonts.small, width=5)
        self.master_label.pack(side="right")
        Slider(
            master, app.themer, s, app.audio_settings.master_volume,
            command=self._on_master, on_release=self._on_master_released, width=200,
        ).pack(side="right")  # fmt: skip
        self.master_label.configure(text=f"{app.audio_settings.master_volume}%")

        self.app._label(
            body, tr("Each notification"), role="muted", font=app.fonts.small
        ).pack(anchor="w", pady=(int(14 * s), 0))  # fmt: skip
        self.event_labels: dict[SoundEvent, tk.Label] = {}
        for event, label in EVENT_LABELS.items():
            label = tr(label)
            item = app.audio_settings.event(event)
            line = self.app._frame(body)
            line.pack(fill="x", pady=(int(8 * s), 0))
            Switch(
                line, app.themer, s, item.enabled,
                lambda value, e=event: self._on_event_toggled(e, value),
            ).pack(side="left")  # fmt: skip
            self.app._label(line, label, font=app.fonts.base).pack(side="left", padx=(10, 0))
            value_label = self.app._label(
                line, f"{item.volume}%", role="muted", font=app.fonts.small, width=5
            )  # fmt: skip
            value_label.pack(side="right")
            self.event_labels[event] = value_label
            Slider(
                line, app.themer, s, item.volume,
                command=lambda v, e=event: self._on_event_volume(e, v),
                on_release=lambda v, e=event: self._on_event_released(e),
                width=150,
            ).pack(side="right")  # fmt: skip
            source = self.app._frame(body)
            source.pack(fill="x", pady=(int(2 * s), 0), padx=(int(50 * s), 0))
            custom_count = len(app.audio.library.classify(event)[0])
            Segmented(
                source, app.themer, s, [("default", tr("Default")), ("custom", tr("Custom"))],
                "custom" if item.use_custom else "default",
                lambda value, e=event: self._on_event_source(e, value), app.fonts.small, height=26,
            ).pack(side="left")  # fmt: skip
            note = (
                tr("{count} custom files", count=custom_count)
                if custom_count
                else tr("no custom files: the default plays")
            )
            self.app._label(source, note, role="muted", font=app.fonts.small).pack(
                side="left", padx=(10, 0)
            )  # fmt: skip

        self.app._label(
            body,
            tr("Your own sounds: put audio files in the folder named after an event. They replace "
            "that event’s default sound and play in alphabetical order. A new event interrupts "
            "the previous sound."),
            role="muted", font=app.fonts.small, justify="left", wraplength=int(480 * s),
        ).pack(anchor="w", pady=(int(14 * s), 0))  # fmt: skip
        folder_row = self.app._frame(body)
        folder_row.pack(fill="x", pady=(int(8 * s), 0))
        self.folder_var = tk.StringVar(value=str(app.audio.custom_root))
        entry = ttk.Entry(
            folder_row, textvariable=self.folder_var, state="readonly", style="Field.TEntry",
            font=app.fonts.small,
        )  # fmt: skip
        entry.pack(side="left", fill="x", expand=True)
        PillButton(
            folder_row, app.themer, s, tr("Open folder"), self._open_custom_folder,
            font=app.fonts.base, height=32,
        ).pack(side="left", padx=(int(8 * s), 0))  # fmt: skip

        row = self._row(
            body, tr("Offer additional audio support"),
            tr("Ask about installing MP3/FLAC support when a custom sound needs it."),
        )  # fmt: skip
        Switch(
            row, app.themer, s, not app.is_prompt_hidden("unsupported_audio"),
            self._on_prompt_toggled,
        ).pack(side="right")  # fmt: skip

        self.support_label = self.app._label(
            body, "", font=app.fonts.small, justify="left", wraplength=int(480 * s)
        )  # fmt: skip
        self.support_label.pack(anchor="w", pady=(int(16 * s), 0))
        buttons = self.app._frame(body)
        buttons.pack(fill="x", pady=(int(8 * s), 0))
        self.install_button = PillButton(
            buttons, app.themer, s, tr("Install additional audio support"), self._on_install,
            font=app.fonts.base,
        )  # fmt: skip
        self.install_button.pack(side="left")
        PillButton(
            buttons, app.themer, s, tr("Manual installation instructions"), self._on_manual,
            font=app.fonts.base,
        ).pack(side="left", padx=(int(8 * s), 0))  # fmt: skip

    def _on_master(self, value: int) -> None:
        self.app.set_audio_master(value, persist=False)
        self.master_label.configure(text=f"{value}%")

    def _on_master_released(self, _value: int) -> None:
        self.app.set_audio_master(self.app.audio_settings.master_volume)
        self.app.audio.notify(SoundEvent.CAPTURE_COMPLETED)  # lets you hear the new level

    def _on_event_source(self, event: SoundEvent, value: str) -> None:
        self.app.set_audio_event(event, use_custom=(value == "custom"))
        self.app.audio.notify(event)  # lets you hear which one is now chosen

    def _on_prompt_toggled(self, value: bool) -> None:
        self.app.set_prompt_hidden("unsupported_audio", not value)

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

    def refresh(self) -> None:
        """Update the additional-audio-support status line and button."""
        status = self.app.audio.support.check()
        if status.available:
            self.support_label.configure(
                text=tr(
                "Additional audio support: installed (miniaudio {version}). "
                "MP3, FLAC and OGG files can be used.", version=status.version,
            ),
                fg=self.app.themer.p["ok"],
            )  # fmt: skip
            self.install_button.set_text(tr("Additional audio support installed"))
            self.install_button.set_enabled(False)
        else:
            self.support_label.configure(
                text=tr("Additional audio support: not installed. WAV files work without it; "
                "install it to use MP3, FLAC and OGG files."),
                fg=self.app.themer.p["muted"],
            )  # fmt: skip
            self.install_button.set_text(tr("Install additional audio support"))
            self.install_button.set_enabled(True)

    def _on_install(self) -> None:
        self.app.confirm_and_install_audio_support(parent=self, on_finished=self.refresh)

    def _on_manual(self) -> None:
        self.app.show_manual_audio_instructions()

    # -- storage --------------------------------------------------------------------

    def _build_storage(self) -> None:
        app, s = self.app, self.app.scale
        body = self._section(tr("Temporary files"))
        self.app._label(
            body,
            tr("BookScreenshot keeps everything inside its own folder. Reduced-volume copies of "
            "sounds are cached in the cache folder; nothing is written elsewhere."),
            role="muted", font=app.fonts.small, justify="left", wraplength=int(480 * s),
        ).pack(anchor="w", pady=(int(6 * s), 0))  # fmt: skip
        self.storage_label = self.app._label(body, "", font=app.fonts.small, justify="left")
        self.storage_label.pack(anchor="w", pady=(int(10 * s), 0))
        row = self.app._frame(body)
        row.pack(fill="x", pady=(int(8 * s), 0))
        PillButton(
            row, app.themer, s, tr(
                "Clear audio cache"
            ), self._clear_audio_cache, font=app.fonts.base  # fmt: skip
        ).pack(side="left")  # fmt: skip
        PillButton(
            row, app.themer, s, tr("Clear other temporary files"), self._clear_other_temp,
            font=app.fonts.base,
        ).pack(side="left", padx=(int(8 * s), 0))  # fmt: skip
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
        body = self._section(tr("About"))
        joiner = "\n" if is_rtl() else " · "  # a date after Latin text would split
        app._label(
            body, f"{display_version()}{joiner}{_release_date()}", font=app.fonts.bold,
            justify="left",
        ).pack(anchor="w", pady=(int(10 * s), 0))  # fmt: skip
        app._label(body, tr(DESCRIPTION), role="muted", font=app.fonts.small).pack(anchor="w")
        table = app._frame(body)
        table.pack(anchor="w")
        for index, (title, text, url) in enumerate((
            (tr("Source code"), "github.com/RootlessMind/BookScreenshot", REPO_URL),
            (tr("Downloads"), tr("Releases on GitHub"), RELEASES_URL),
            (tr("Report a problem"), tr("Open an issue on GitHub"), ISSUES_URL),
            (tr("License"), LICENSE_NAME, None),
            (tr("Copyright"), COPYRIGHT.removeprefix("Copyright "), None),
        )):  # fmt: skip
            gap = (int(10 * s), 0)
            app._label(table, title, role="muted").grid(
                row=index, column=0, sticky="w", padx=(0, int(32 * s)), pady=gap
            )
            cell = app._frame(table)
            cell.grid(row=index, column=1, sticky="w", pady=gap)
            if url and url.endswith(text):  # the address itself: select it to copy it
                link = LinkField(cell, app, url, text=text, bg="surface", in_row=True)
            elif url:
                link = app._label(cell, text, role="accent", font=app.fonts.base)
                link.configure(cursor="hand2")
                link.bind("<Button-1>", lambda _e, u=url: self.open_link(u))
            else:
                link = app._label(cell, text)
            link.pack(side="left")
            if url and not url.endswith(text):  # a caption that hides the address
                CopyIcon(cell, app.themer, s, url).pack(side="left", padx=(int(8 * s), 0))

    def open_link(self, url: str) -> None:
        """Open a web address in the person's browser."""
        open_link(url)


class InstallDialog(tk.Toplevel):
    """Shows installation progress and the final result."""

    def __init__(
        self,
        app: App,
        on_finished=None,
        *,
        title: str = "Install additional audio support",
        work=None,
        on_closed=None,
        parent: tk.Misc | None = None,
    ):
        """Progress window for a background job.

        `work(progress)` returns an `InstallResult`; without it the optional audio component is
        installed. `on_closed(ok)` runs when the window is closed after the job finished.
        """
        super().__init__(parent or app.root)
        self.app = app
        self.on_finished = on_finished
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
            if self._work_function is not None:
                result = self._work_function(report)
            else:
                result = installer.install_optional_audio(self.app.audio.support, report)
        except Exception as exc:  # defensive: the installer already catches its own errors
            LOGGER.exception("Audio support installation crashed")
            result = installer.InstallResult(False, tr("Installation failed: {error}", error=exc))
        self._queue.put(("done", result))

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

    def _show_result(self, result: installer.InstallResult) -> None:
        self._finished = True
        self._result_ok = result.ok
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
        if self.on_finished:
            self.on_finished()
        if self._work_function is None:
            self.app.after_audio_support_changed(result.ok)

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
