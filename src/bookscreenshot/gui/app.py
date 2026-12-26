"""BookScreenshot main window."""

from __future__ import annotations

# legacy_capture must be imported before Tk exists: it switches the process to
# per-monitor DPI awareness so screen coordinates are real pixels.
from .rtl_text import RtlEntry, RtlLabel

from .. import legacy_capture as legacy  # isort: skip

import logging
import os
import queue
import subprocess
import sys
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, ttk
from typing import Any

from PIL import Image, ImageTk

from .. import WIKI_URL, display_version, displayrot, hotkeys, settings_transfer, sizing
from .. import watermark as wm
from ..audio import AudioService, SoundEvent
from ..audio.settings import settings_from_dict
from ..hotkeys import Shortcuts
from ..i18n import is_rtl, language, mirror, set_language, shown_name, side, tr
from ..sessions import SessionRecord, SessionStore, check_resumable
from . import geometry as geo
from . import space_prompt
from .card_items import CardItems
from .card_layout import TITLES as CARD_TITLES
from .card_layout import CardLayout
from .crop_editor import CropEditor
from .dialogs import Dialog, open_link
from .dropdown import ACTION, ITEM, SEPARATOR, Dropdown, DropdownRow, LanguageMenu
from .edit_lock import EditLock
from .engine import TURN_KEYS, CaptureJob, CaptureRequest, CaptureResult, request_from_session
from .fade import WindowFader
from .free_move import FreeMove, stage
from .fs import open_folder
from .images_pdf import ImagesPdfPage
from .inputs import (
    compose_name,
    filter_profiles,
    moving_turn_x,
    parse_pause_pages,
    profile_color,
    profile_key,
    profile_rows,
    profile_sort_key,
    shift_moving,
)
from .my_tab import WHOLE_PAGES, MyTab
from .notice import NoticeWindow
from .ocr_after import choose as choose_ocr
from .ocr_after import estimate_line, peak_bytes, read_capture
from .ocr_page import OcrPage
from .profiles_dialog import open_profiles as show_profiles_dialog
from .rotate_dialog import RotateConfirm
from .rtl_draw import UiLabel
from .screenshot_flow import ScreenshotController
from .screenshot_tab import ScreenshotPage
from .sessions_dialog import ResumeDialog, SessionsPage
from .settings_window import SettingsPage
from .shortcut_service import ShortcutService
from .tabs import TabBar
from .theme import (
    FADE_DEFAULT_SECONDS,
    PALETTES,
    detect_system_theme,
    normalize_fade_seconds,
    normalize_preference,
    resolve_theme,
)
from .tray_service import TrayService
from .watermark_editor import WatermarkPage
from .widgets import (
    ChevronButton,
    CogButton,
    CountdownToast,
    FolderButton,
    Fonts,
    PillButton,
    ScrollFrame,
    Segmented,
    SoundButton,
    Switch,
    Themer,
    bring_to_front,
    configure_ttk,
    digits_only,
    enable_zero_width_typing,
    set_dark_titlebar,
    style_combobox_popdown,
    ui_scale,
)

LOGGER = logging.getLogger("bookscreenshot.gui")

QUALITY_CHOICES = [
    (100, "100 · maximum"),
    (95, "95 · very high"),
    (90, "90 · high"),
    (85, "85 · balanced"),
    (80, "80 · smaller files"),
]
NEW_PROFILE_LABEL = "+  New custom profile…"
SNAPSHOT_SECONDS = 2
MINIMIZE_SETTLE_MS = 450
THEME_POLL_MS = 2000
POLL_MS = 100
PNG_SAFE_DELAY_MS = 600  # below this, PNG captures may miss or repeat pages
ROTATE_SETTLE_MS = 1500  # Windows needs a moment before the new screen size can be read
ROTATE_REVERT_SECONDS = 15
PRELOAD_STEP_MS = 50
OPEN_FOLDER_DELAY_MS = 400  # lets this window come forward first; the folder then opens on top


def _icon_path() -> Path | None:
    candidates = []
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        candidates.append(Path(bundle) / "BookScreenshot.ico")
    candidates.append(legacy.APP_PATHS.base / "BookScreenshot.ico")
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


class Prefs:
    """Small read/write view of settings.json (keeps keys this app does not know about)."""

    def __init__(self, config: Any):
        self._config = config
        self._data: dict[str, Any] = dict(config.load_settings())

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._data[key] = value
        try:
            settings = self._config.load_settings()
            settings[key] = value
            self._config.save_settings(settings)
        except Exception:
            LOGGER.exception("Could not save setting %s", key)


class App(MyTab, CardItems):
    def __init__(self, state: dict[str, Any] | None = None) -> None:
        self.reload_state: dict[str, Any] | None = None  # set when the language changes
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title(display_version())
        self.root.report_callback_exception = self._report_callback_exception

        self.prefs = Prefs(legacy.CONFIG)
        set_language(self.prefs.get("language"))
        self.screenshots = ScreenshotController(self)
        self.shortcuts = ShortcutService(self, Shortcuts(legacy.CONFIG))
        self.preference = normalize_preference(self.prefs.get("theme"))
        self.system_theme = detect_system_theme()
        self.theme_name = resolve_theme(self.preference, self.system_theme)
        self.fade_seconds = normalize_fade_seconds(
            self.prefs.get("theme_fade_seconds", FADE_DEFAULT_SECONDS)
        )
        self.fade_instant = bool(self.prefs.get("theme_instant", False))
        self.audio_enabled = bool(self.prefs.get("audio_enabled", False))
        self._warning_role = "muted"
        self.sessions = SessionStore(legacy.APP_PATHS.sessions)
        self.captures_dir = str(self.prefs.get("captures_dir", "") or "")
        self.pdf_dir = str(self.prefs.get("pdf_dir", "") or "")
        self.corner_stop = bool(self.prefs.get("corner_stop", True))
        self.keep_awake = bool(self.prefs.get("keep_awake", True))
        self.finish_bring_back = bool(self.prefs.get("finish_bring_back", True))
        self.turn_mode = "key" if self.prefs.get("turn_mode") == "key" else "click"
        self.output_open = bool(self.prefs.get("output_open", False))  # collapsed to start with
        self._output_busy = False
        self._output_freed = 0  # how tall the Output card's content is; measured once it is built
        saved_key = str(self.prefs.get("turn_key", "left"))
        self.turn_key = saved_key if saved_key in TURN_KEYS else "left"
        self.hidden_profiles: set[str] = self._string_set(self.prefs.get("hidden_profiles"))
        self.removed_profiles: set[str] = self._string_set(self.prefs.get("removed_profiles"))
        after_finish = self.prefs.get("after_finish", "result")
        self.after_finish = after_finish if after_finish in ("result", "new") else "result"
        self.audio_settings = settings_from_dict(self.prefs.get("audio_settings"))
        self.hidden_prompts = {str(p) for p in (self.prefs.get("hidden_prompts") or [])}
        self._footer_note = ""
        self._last_screen: tuple[int, int] | None = None
        self._result_record: SessionRecord | None = None
        watermark_prefs = self.prefs.get("watermark") or {}
        self.watermark_rules = wm.rules_from_list(watermark_prefs.get("rules"))
        self.watermark_enabled = bool(watermark_prefs.get("enabled", False)) and bool(
            self.watermark_rules
        )
        last_style = self.prefs.get("watermark_last_style")
        self.watermark_last_style: dict[str, Any] = (
            dict(last_style) if isinstance(last_style, dict) else {}
        )
        saved_colors = self.prefs.get("colors")
        saved_colors = saved_colors if isinstance(saved_colors, dict) else {}
        self.colors: dict[str, list[str]] = {
            "recent": [c for c in saved_colors.get("recent", []) if isinstance(c, str)][:10],
            "saved": [c for c in saved_colors.get("saved", []) if isinstance(c, str)][:20],
        }
        self.themer = Themer(PALETTES[self.theme_name])
        self._shown_theme = self.theme_name  # the colors actually on screen
        self.fader = WindowFader(self.root)
        self.scale = ui_scale(self.root)
        self.fonts = Fonts(self.root)
        configure_ttk(self.root, self.themer.p, self.fonts, self.scale)
        enable_zero_width_typing(self.root)
        self.root.configure(bg=self.themer.p["bg"])
        self.themer.track(self.root, bg="bg")

        self.snapshot: Image.Image | None = None
        self.entries: list[tuple[str, dict[str, Any]]] = []
        self.profile_index: int | None = None
        self.job: CaptureJob | None = None
        self.editor: CropEditor | None = None
        self.combos: list[ttk.Combobox] = []
        self._preview_photo: ImageTk.PhotoImage | None = None
        self._closing = False
        self._footer_error = ""
        self.audio = AudioService(
            legacy.APP_PATHS.base,
            enabled=lambda: self.audio_enabled,
            settings=lambda: self.audio_settings,
        )

        self._set_window_geometry()
        icon = _icon_path()
        if icon is not None:
            try:
                self.root.iconbitmap(default=str(icon))
            except tk.TclError:
                pass

        self.tray_service = TrayService(self, display_version(), str(icon) if icon else None)
        self.free = FreeMove(self)
        self.edit_lock = EditLock(self.root)
        self._build_header()
        self._build_tabs()
        self.container = self.tab_frames["capture"]
        self.views: dict[str, tk.Frame] = {}
        self.items = {}
        self._build_my_tab()
        self._build_setup_view()
        self._build_run_view()
        self._build_result_view()
        self._refresh_profiles()
        self.show_view("setup")
        mirror(self.root)
        self.hidden_tabs = set(self.prefs.get("hidden_tabs", []) or [])
        self._before_settings = "capture"
        self._update_tab_bar()
        self._register_layout("capture", self.tab_frames["capture"])
        self._finish_my_tab()
        first = self.shown_tabs()[0]
        if first == "mine" or "capture" not in self.shown_tabs():
            self.select_tab(first)

        self.root.protocol("WM_DELETE_WINDOW", self._on_window_close)
        set_dark_titlebar(self.root, self.is_dark)
        self._style_combos()
        if state is not None:
            self._restore_window_state(state)
        self._show_window()
        self.root.after(THEME_POLL_MS, self._poll_system_theme)
        self.refresh_sessions_badge()
        self._last_screen = self._screen()
        self.root.after(PRELOAD_STEP_MS, self._preload_next_tab)

    # ------------------------------------------------------------- basics

    @property
    def is_dark(self) -> bool:
        return self.theme_name == "dark"

    def run(self) -> None:
        self.root.after(300, self.shortcuts.start)  # once the window is up
        self.root.mainloop()

    def run_shortcut(self, action_id: str) -> None:
        """A global shortcut was pressed (in any program, also while this window is hidden)."""
        if action_id.startswith("tray:"):
            self.tray_service.handle(action_id[5:])
            return
        action = hotkeys.ACTION_BY_ID.get(action_id)
        if action is None:
            return
        if action.mode is not None:
            # the screenshot keeps this window out of sight: it is not brought back afterward
            self.screenshots.take(action.mode, restore=False)
        elif action_id == "capture_start":
            self._on_start(from_shortcut=True)
        elif action_id == "capture_stop":
            self._on_stop()

    def _report_callback_exception(self, exc_type: Any, exc: BaseException, tb: Any) -> None:
        LOGGER.error("Unhandled interface error", exc_info=(exc_type, exc, tb))

    def _set_window_geometry(self, shorter: int = 0) -> None:
        s = self.scale
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        width = min(int(1080 * s), sw - 40)
        height = min(int(990 * s), sh - int(90 * s))  # tall enough to need no scroll bar
        height = max(height - shorter, min(int(560 * s), height))
        self.root.minsize(min(int(880 * s), width), min(int(560 * s), height))
        x = max(0, (sw - width) // 2)
        # high enough that the title bar and a tall window both stay above the taskbar
        y = max(0, min((sh - height) // 2 - 20, sh - height - int(80 * s)))
        self.root.geometry(f"{width}x{height}+{x}+{y}")

    def _show_window(self) -> None:
        """Show the window once everything is drawn: text and fields are drawn only after the
        window is mapped, and a language change builds the window again, so people would see
        empty boxes fill in. It is made see-through (when the system allows) while it draws."""
        try:
            self.root.attributes("-alpha", 0.0)
        except tk.TclError:
            pass
        self.root.deiconify()
        self.root.update()
        try:
            self.root.attributes("-alpha", 1.0)
        except tk.TclError:
            pass

    def _label(
        self, parent: tk.Misc, text: str = "", role: str = "text", bg: str = "surface",
        font: Any = None, **kwargs: Any,
    ) -> tk.Label:  # fmt: skip
        label = UiLabel(parent, text=text, font=font or self.fonts.base, anchor="w", **kwargs)
        self.themer.track(label, bg=bg, fg=role)
        return label

    def _frame(self, parent: tk.Misc, bg: str = "surface") -> tk.Frame:
        frame = tk.Frame(parent)
        self.themer.track(frame, bg=bg)
        return frame

    def _button(
        self, parent: tk.Misc, text: str, command: Any, kind: str = "secondary",
        parent_bg: str = "surface", height: int = 36, min_width: int = 0, bold: bool = False,
    ) -> PillButton:  # fmt: skip
        return PillButton(
            parent, self.themer, self.scale, text, command, kind=kind,
            font=self.fonts.bold if bold else self.fonts.base, parent_bg=parent_bg,
            height=height, min_width=min_width,
        )  # fmt: skip

    def _spin(
        self, parent: tk.Misc, var: tk.StringVar, low: int, high: int, increment: int = 1,
        width: int = 8,
    ) -> ttk.Spinbox:  # fmt: skip
        return ttk.Spinbox(
            parent, from_=low, to=high, increment=increment, textvariable=var,
            style="Field.TSpinbox", width=width, validate="key",
            validatecommand=digits_only(self.root), font=self.fonts.base,
        )  # fmt: skip

    def _entry(self, parent: tk.Misc, var: tk.StringVar) -> ttk.Entry:
        return ttk.Entry(parent, textvariable=var, style="Field.TEntry", font=self.fonts.base)

    def _combo(self, parent: tk.Misc, var: tk.StringVar, values: list[str]) -> ttk.Combobox:
        combo = ttk.Combobox(
            parent, textvariable=var, values=values, state="readonly", style="Field.TCombobox",
            font=self.fonts.base,
        )  # fmt: skip
        self.combos.append(combo)
        return combo

    def _style_combos(self) -> None:
        for combo in self.combos:
            style_combobox_popdown(combo, self.themer.p, self.fonts.base)

    def show_view(self, name: str) -> None:
        for view_name, frame in self.views.items():
            if view_name != name:
                frame.pack_forget()
        self.views[name].pack(fill="both", expand=True)

    # ------------------------------------------------------------- theme

    def _set_preference(self, value: str) -> None:
        self.preference = normalize_preference(value)
        self.prefs.set("theme", self.preference)
        self.system_theme = detect_system_theme()
        self._apply_theme()

    def set_fade_instant(self, value: bool) -> None:
        self.fade_instant = bool(value)
        self.prefs.set("theme_instant", self.fade_instant)
        if self.fade_instant:
            self._complete_fade_now()

    def set_fade_seconds(self, seconds: float) -> None:
        self.fade_seconds = normalize_fade_seconds(seconds)
        self.prefs.set("theme_fade_seconds", self.fade_seconds)
        if self.fade_seconds <= 0:
            self._complete_fade_now()

    def _complete_fade_now(self) -> None:
        """If a fade is running, jump straight to its final colors."""
        self.fader.finish()

    def _apply_theme(self) -> None:
        name = resolve_theme(self.preference, self.system_theme)
        if name == self.theme_name:
            return
        self.theme_name = name
        if self.fade_instant or self.fade_seconds <= 0 or not self.fader.possible():
            self.fader.stop()
            self._swap_theme()
        elif name == self._shown_theme:  # changed back before the colors were swapped
            self._sync_titlebars()
            self.fader.fade(self.fade_seconds, None)
        else:
            self.fader.fade(self.fade_seconds, self._swap_theme)

    def _swap_theme(self) -> None:
        self._shown_theme = self.theme_name
        self._paint(PALETTES[self.theme_name])
        self._finish_theme()

    def _paint(self, palette: dict[str, str]) -> None:
        configure_ttk(self.root, palette, self.fonts, self.scale)
        self.themer.apply(palette)
        try:
            self.profile_warning.configure(fg=palette[self._warning_role])
        except tk.TclError:
            pass
        self._update_footer()

    def _sync_titlebars(self) -> None:
        set_dark_titlebar(self.root, self.is_dark)
        for child in self.root.winfo_children():
            if isinstance(child, tk.Toplevel):
                set_dark_titlebar(child, self.is_dark)

    def _finish_theme(self) -> None:
        self._style_combos()
        self._sync_titlebars()
        self._refresh_preview()

    def _poll_system_theme(self) -> None:
        if self._closing:
            return
        try:
            if self.preference == "system":
                latest = detect_system_theme()
                if latest != self.system_theme:
                    self.system_theme = latest
                    self._apply_theme()
            self._check_display()
        finally:
            if not self._closing:
                try:
                    self.root.after(THEME_POLL_MS, self._poll_system_theme)
                except tk.TclError:
                    pass

    # ------------------------------------------------------------- header

    def _build_header(self) -> None:
        s = self.scale
        header = self._frame(self.root, bg="bg")
        header.pack(fill="x", padx=int(28 * s), pady=(int(18 * s), int(6 * s)))
        titles = self._frame(header, bg="bg")
        titles.pack(side="left")
        root = self.root

        def piece(key: str, widget: tk.Misc, home: tk.Misc, **pack: Any) -> Any:
            return self.free.add(f"header.{key}", widget, home, **pack)

        def held(key: str, widget: tk.Misc, **pack: Any) -> tk.Frame:
            holder = self._frame(header, bg="bg")
            holder.pack(side="right", **pack)
            piece(key, widget, holder)
            return holder

        piece("name", self._label(root, "BookScreenshot", bg="bg", font=self.fonts.title),
              titles, anchor="w")  # fmt: skip
        piece("description", self._label(
            root, tr("Capture book pages and turn them into a PDF"), role="muted", bg="bg",
            font=self.fonts.small,
        ), titles, anchor="w")  # fmt: skip
        self.theme_switch = Segmented(
            root, self.themer, s,
            [("system", tr("Auto")), ("light", tr("Light")), ("dark", tr("Dark"))],
            self.preference, self._set_preference, self.fonts.small, parent_bg="bg",
        )  # fmt: skip
        held("theme", self.theme_switch)
        self.language_switch = LanguageMenu(
            root, self.themer, s, self.fonts,
            [
                ("en", "English"), ("es", "Español"), ("zh", "简体中文"),
                ("fa", "فارسی"), ("ar", "العربية"),
            ],
            language(), self._set_language,
        )  # fmt: skip
        held("language", self.language_switch, padx=(0, int(8 * s)))
        self.sound_button = SoundButton(
            root, self.themer, s, self.audio_enabled,
            lambda: self.set_audio_enabled(not self.audio_enabled), parent_bg="bg",
        )  # fmt: skip
        self._sound_holder = held("sound", self.sound_button, padx=(0, int(8 * s)))
        self.cog_button = CogButton(root, self.themer, s, self._toggle_settings, parent_bg="bg")
        self._cog_holder = self._frame(header, bg="bg")
        piece("cog", self.cog_button, self._cog_holder)
        self._shows_in(self.cog_button, self._cog_holder)
        self.help_button = PillButton(
            root, self.themer, s, "؟" if is_rtl() else "?", self.open_help,
            font=self.fonts.bold, parent_bg="bg", height=32, min_width=32,
        )  # fmt: skip
        held("help", self.help_button, padx=(0, int(8 * s)))
        self.root.bind_all("<F1>", lambda _e: self.open_help())

    def open_help(self) -> None:
        """The guides, in the person's browser."""
        open_link(WIKI_URL)

    KEPT_FIELDS = (
        "pages_var", "delay_var", "pause_var", "name_var", "pdf_var", "book_total_var",
        "book_start_var", "quality",
    )  # fmt: skip

    def _set_language(self, code: str) -> None:
        """Switch at once: the window is closed and built again in the new language."""
        self.rebuild(lambda: self.prefs.set("language", code), then=tr(
            "Finish or stop the current task, then change the language."))

    def rebuild(self, change, customize: str | None = None, then: str = "") -> None:
        """Make `change` to the settings, then close the window and build it again."""
        images = self.pages.get("images")
        busy = (
            self.job is not None or self.screenshots.busy
            or (self.editor is not None and bool(self.editor.winfo_exists()))
            or getattr(images, "busy", False)
        )  # fmt: skip
        if busy:  # switching would close the window in the middle of the work
            NoticeWindow(
                self, tr("Please wait"),
                then or tr("Finish or stop the current task first."), tr("OK"),
            )  # fmt: skip
            return
        if not self._may_leave(lambda: self.rebuild(change, customize, then)):
            return
        change()
        self.reload_state = self._window_state()
        self.reload_state["customize"] = customize
        self._closing = True
        self.root.after_idle(self._destroy_for_reload)

    def _window_state(self) -> dict[str, Any]:
        """What the person has typed or chosen, to put back into the new window."""
        quality = [tr(label) for _v, label in QUALITY_CHOICES].index(self.quality_var.get())
        fields = {name: getattr(self, name).get() for name in self.KEPT_FIELDS[:-1]}
        fields["quality"] = quality
        profile = self.current_profile()
        return {
            "fields": fields,
            "profile": profile.get("name") if profile else None,
            "tab": self.current_tab,
            "geometry": self.root.geometry(),
            "zoomed": self.root.state() == "zoomed",
            "pdf": self.pdf_switch.get(),
            "keep": self.keep_switch.get(),
            "format": self.format,
            "ocr": self.capture_ocr,
            "shot_ocr": (self.screenshots.read_text, self.screenshots.read_options),
            "images": self.pages["images"].state() if "images" in self.pages else None,
            "books": self.pages["ocr"].books if "ocr" in self.pages else None,
        }

    def _restore_window_state(self, state: dict[str, Any]) -> None:
        if state["profile"]:
            self._refresh_profiles(state["profile"])
        self.pdf_switch.set(state["pdf"])
        self._on_pdf_toggled(state["pdf"])
        self.keep_switch.set(state["keep"])
        self.format_switch.set_value(state["format"])
        self._on_format_changed(state["format"])
        fields = dict(state["fields"])
        self.quality_var.set(tr(QUALITY_CHOICES[fields.pop("quality")][1]))
        if is_rtl():
            self.quality_box.set_selected(state["fields"]["quality"])
        for name, value in fields.items():
            getattr(self, name).set(value)
        self.root.geometry(state["geometry"])
        if state["zoomed"]:
            self.root.state("zoomed")
        self.capture_ocr = state.get("ocr")
        self.ocr_switch.set(self.capture_ocr is not None)
        self._update_estimate()
        self.screenshots.read_text, self.screenshots.read_options = state["shot_ocr"]
        if "screenshot" in self.pages:
            self.pages["screenshot"].ocr_switch.set(self.screenshots.read_text)
        for key, saved in (("images", "images"), ("ocr", "books")):
            if state[saved] is not None and key not in self.tab_frames:
                self._make_page(key)
        if state["images"] is not None:
            self.pages["images"].restore(state["images"])
        if state["books"] is not None:
            self.pages["ocr"].restore_books(state["books"])
        self.select_tab(state["tab"])
        if state.get("customize"):
            self.customize(state["customize"])

    def _destroy_for_reload(self) -> None:
        for timer in self.root.tk.splitlist(self.root.tk.call("after", "info")):
            # Only unschedule: `after_cancel` also deletes the command, and then a widget that
            # owns it cannot be destroyed, which left the old window frozen on screen
            self.root.tk.call("after", "cancel", timer)
        self._destroy()

    # ------------------------------------------------------------- tabs

    TAB_ITEMS = (
        ("capture", "Capture"),
        ("screenshot", "Screenshot"),
        ("watermarks", "Watermarks"),
        ("images", "Images → PDF"),
        ("ocr", "OCR"),
        ("sessions", "Sessions"),
        ("settings", "Settings"),
    )

    def _build_tabs(self) -> None:
        s = self.scale
        if self.moved_cards():
            self.TAB_ITEMS = (("mine", "My tab"), *App.TAB_ITEMS)
        self.tabs = TabBar(
            self.root, self.themer, s, self.fonts,
            [(k, tr(t)) for k, t in self.TAB_ITEMS], self.select_tab, piece=self.free.add,
        )  # fmt: skip
        self.tabs.pack(fill="x", padx=int(28 * s), pady=(0, int(8 * s)))
        self.tab_host = tk.Frame(self.root, bd=0, highlightthickness=0)
        self.themer.track(self.tab_host, bg="bg")
        self.tab_host.pack(fill="both", expand=True)
        self.tab_frames: dict[str, tk.Frame] = {}
        self.pages: dict[str, tk.Frame] = {}  # the tab pages built so far (all but Capture)
        self.current_tab = "capture"
        frame = tk.Frame(self.tab_host, bd=0, highlightthickness=0)
        self.themer.track(frame, bg="bg")
        frame.pack(fill="both", expand=True)
        self.tab_frames["capture"] = frame
        self.layouts: dict[str, CardLayout] = {}
        self.customize_bar: tk.Frame | None = None

    # -- hidden tabs: out of the tab bar only; shortcuts and buttons still open them --

    def shown_tabs(self) -> list[str]:
        """The tabs that are not hidden (never an empty list)."""
        keys = [k for k, _t in self.TAB_ITEMS if not self.page_moved(k)]
        return [k for k in keys if k not in self.hidden_tabs] or keys

    def set_tab_hidden(self, key: str, hidden: bool) -> bool:
        """Hide or show a tab; False if it is the last one and has to stay."""
        if hidden and self.shown_tabs() == [key]:
            return False
        if hidden:
            self.hidden_tabs.add(key)
        else:
            self.hidden_tabs.discard(key)
        self.prefs.set("hidden_tabs", sorted(self.hidden_tabs))
        self._update_tab_bar()
        return True

    def _update_tab_bar(self) -> None:
        """A hidden tab that is open stays in the bar until it is left. With one tab there is
        no bar at all, so the window does not look like a tabbed one."""
        shown = self.shown_tabs()
        listed = [k for k, _t in self.TAB_ITEMS if k in shown or k == self.current_tab]
        self.tabs.show_only(listed)
        if len(listed) < 2:
            self.tabs.pack_forget()
        elif not self.tabs.winfo_manager():
            self.tabs.pack(fill="x", padx=int(28 * self.scale), pady=(0, int(8 * self.scale)),
                           before=self.tab_host)  # fmt: skip
        if "settings" in shown:
            self.cog_button.pack_forget()
        elif not self._cog_holder.winfo_manager():
            beside = self._sound_holder.pack_info()
            self.cog_button.pack(after=self._sound_holder, side=beside["side"],
                                 padx=beside["padx"])  # fmt: skip
        self.root.after_idle(self.free.refresh)

    def customize(self, key: str, pieces: bool = False) -> None:
        """Open a tab with the controls for moving and hiding its cards."""
        self.end_customize()
        self.select_tab(key)
        if self.current_tab != key or self.job is not None:
            return
        if key == "capture":
            self.show_view("setup")
        layout = None if key in WHOLE_PAGES else self.layouts[key]  # pages: pieces only
        page = str(layout.root if layout else self.tab_frames[key])
        pieces = pieces or layout is None
        reset = layout.reset if layout else lambda: self.free.reset(page)
        bar = self._frame(self.root, bg="bg")
        bar.pack(fill="x", padx=int(28 * self.scale), pady=(0, int(4 * self.scale)),
                 before=self.tab_host)  # fmt: skip
        title = tr("Drag any piece") if pieces else tr("Moving and hiding cards")
        self._label(bar, title, bg="bg").pack(side="left")
        buttons = [
            (tr("Done"), self.end_customize, "primary"),
            (tr("Reset layout"), reset, "secondary"),
        ]
        if layout and self.free.has(page):
            other = tr("Move cards") if pieces else tr("Move pieces")
            buttons.append((other, lambda: self.customize(key, not pieces), "secondary"))
        for text, command, kind in buttons:
            self._button(bar, text, command, kind=kind, parent_bg="bg", height=30).pack(
                side="right", padx=int(4 * self.scale)
            )
        mirror(bar)
        self.customize_bar = bar
        if pieces:  # no card controls: the page looks exactly as it will afterwards
            self.free.set_editing(page)
        else:
            layout.set_editing(True)
        self.lock_for_editing()

    def lock_for_editing(self) -> None:
        """Nothing but the Customize controls reacts (again after the page is re-arranged)."""

        def lock() -> None:
            if self.customize_bar is not None:
                # Expand/Collapse stay: the choices inside Output are arranged too
                self.edit_lock.lock(self.customize_bar, self.output_expand, self.output_collapse)

        self.root.after_idle(lock)

    def end_customize(self) -> None:
        if self.customize_bar is None:
            return
        self.customize_bar.destroy()
        self.customize_bar = None
        self.edit_lock.unlock()  # before the pieces lose their drag tag
        self.free.set_editing("")
        for layout in self.layouts.values():
            if layout.editing:
                layout.set_editing(False)

    def _register_layout(self, key: str, root) -> None:
        self.layouts[key] = CardLayout(self, key, root)

    def _toggle_settings(self) -> None:
        """The cog: open Settings, or go back from it."""
        if self.current_tab != "settings":
            self._before_settings = self.current_tab
            self.select_tab("settings")
        else:
            back = self._before_settings
            self.select_tab(back if back in self.shown_tabs() else self.shown_tabs()[0])

    def _make_page(self, key: str) -> tk.Frame:
        host = self.page_host(key)
        self.tab_frames[key] = host
        if key == "watermarks":
            page: tk.Frame = WatermarkPage(
                host, self, list(self.watermark_rules), self.watermarks_changed
            )
        elif key == "screenshot":
            page = ScreenshotPage(host, self)
        elif key == "images":
            page = ImagesPdfPage(host, self)
        elif key == "ocr":
            page = OcrPage(host, self)
        elif key == "sessions":
            page = SessionsPage(host, self)
        else:
            page = SettingsPage(host, self)
        page.pack(fill="both", expand=True)
        mirror(page)
        self._mirror_moved(key)
        self.pages[key] = page
        if key in CARD_TITLES:
            self._register_layout(key, page)
        return host

    def _preload_next_tab(self) -> None:
        """Prepare one unopened page out of sight, so it is not seen drawing itself later.

        One page per step keeps the window responsive. A page opened before its turn is built
        by `select_tab`.
        """
        if self._closing:
            return
        key = next((k for k, _t in self.TAB_ITEMS if k not in self.tab_frames), None)
        if key is None:
            return
        if self.job is None:  # nothing may slow down a capture
            host = self._make_page(key)
            shown = getattr(self.pages[key], "on_show", None)
            if shown is not None:
                shown()
            # lay it out once underneath the page on screen, which creates and draws its widgets
            host.place(x=0, y=0, relwidth=1, relheight=1)
            host.lower()
            self.root.update_idletasks()
            if not self._closing and self.current_tab != key:
                host.place_forget()
        self.root.after(PRELOAD_STEP_MS, self._preload_next_tab)

    def _may_leave(self, retry) -> bool:
        """Ask the page or pages on screen whether they can be left now."""
        keys = [self.current_tab]
        if self.current_tab == "mine":
            keys = [source for source, _block in self.moved_built]
        for key in dict.fromkeys(keys):
            check = getattr(self.pages.get(key), "leave_check", None)
            if check is not None and not check(retry):
                return False
        return True

    def select_tab(self, key: str) -> None:
        """Show another tab."""
        if self.page_moved(key):
            key = "mine"
        if key == self.current_tab or key not in dict(self.TAB_ITEMS):
            return
        if self.job is not None and key != "capture":
            return  # a capture is running: only the Capture tab is usable
        if not self._may_leave(lambda: self.select_tab(key)):
            return
        if key != "capture" and key not in self.tab_frames:
            self._make_page(key)
        self.end_customize()
        self.tab_frames[self.current_tab].pack_forget()
        self.tab_frames[key].place_forget()
        self.tab_frames[key].pack(fill="both", expand=True)
        self.current_tab = key
        self.tabs.set_active(key)
        self.root.after_idle(self.free.refresh)  # a new page must not cover the top bar
        self._update_tab_bar()
        pages = [key]
        if key == "mine":
            pages = {source for source, _card in self.moved_built}
        for page in pages:
            shown = getattr(self.pages.get(page), "on_show", None)
            if shown is not None:
                shown()

    def _sync_tab_lock(self) -> None:
        """While a capture runs the other tabs are dimmed and cannot be opened."""
        if self.job is not None:
            self.end_customize()
        self.tabs.lock_to("capture" if self.job is not None else None)

    def refresh_sessions_badge(self) -> None:
        try:
            count = len(self.sessions.list())
        except Exception:
            count = 0
        self.tabs.set_label("sessions", f"{tr('Sessions')} ({count})" if count else tr("Sessions"))

    # ------------------------------------------------------------- setup view

    def _build_setup_view(self) -> None:
        s = self.scale
        view = self._frame(self.container, bg="bg")
        self.views["setup"] = view

        footer = self._frame(view, bg="bg")
        footer.pack(side="bottom", fill="x", padx=int(28 * s), pady=(int(6 * s), int(10 * s)))
        # children of the whole view, so that they can be dragged out of the footer
        self.footer_label = self.free.add("capture.footer.message", self._label(
            view, "", role="muted", bg="bg", font=self.fonts.small, justify="left",
            wraplength=int(620 * s),
        ), footer, side="left", fill="x", expand=True, padx=(0, int(12 * s)))  # fmt: skip
        self.start_button = self.free.add("capture.footer.start", self._button(
            view, tr("Start capture"), self._on_start, kind="primary", parent_bg="bg", height=42,
            min_width=170, bold=True,
        ), footer, side="right")  # fmt: skip

        scroller = ScrollFrame(view, self.themer)
        self.free.add_scrollbar(scroller)
        scroller.pack(fill="both", expand=True, padx=(int(28 * s), int(18 * s)))
        body = scroller.inner
        body.columnconfigure(0, weight=11, uniform="col")
        body.columnconfigure(1, weight=9, uniform="col")
        gap = int(10 * s)

        left = self._frame(body, bg="bg")
        left.grid(row=0, column=0, sticky="new", padx=(0, gap))
        right = self._frame(body, bg="bg")
        right.grid(row=0, column=1, sticky="new", padx=(0, int(10 * s)))
        bottom = self._frame(body, bg="bg")
        bottom.grid(
            row=1, column=0, columnspan=2, sticky="new", padx=(0, int(10 * s)),
            pady=(gap, int(2 * s)),
        )  # fmt: skip

        self._build_profile_card(left, gap)
        self._build_capture_card(left, 0)
        self._build_preview_card(right)
        self._build_output_card(bottom)

    def _card(self, parent: tk.Misc, key: str, pady: tuple[int, int] = (0, 0)) -> tk.Frame:
        card, moved = self.new_card("capture", key, parent, pad=16, pad_y=11)
        if moved:
            self.pack_on_my_tab(card)
        else:
            card.pack(fill="x", pady=pady)
        return card.body

    def _build_profile_card(self, parent: tk.Misc, gap: int) -> None:
        s = self.scale
        body = self._card(parent, "profile", pady=(0, gap))
        head = self._frame(body)
        head.pack(fill="x")
        self._piece(
            "capture.profile.title", head,
            lambda m: self._label(m, tr("Reader profile"), font=self.fonts.heading), side="left",
        )  # fmt: skip
        self.redetect_button = self._piece("capture.profile.redetect", head, lambda m: self._button(
            m, tr("Re-detect"), self.redetect_display, height=26, min_width=74
        ), side="right")  # fmt: skip
        if displayrot.available():
            self.rotate_button = self._piece("capture.profile.rotate", head, lambda m: self._button(
                m, tr("Rotate"), self.rotate_display, height=26, min_width=60
            ), side="right", padx=(0, int(6 * s)))  # fmt: skip
        self.display_label = self._piece(
            "capture.profile.display", head,
            lambda m: self._label(m, "", role="muted", font=self.fonts.small),
            side="right", padx=(0, int(10 * s)),
        )  # fmt: skip

        self._combo_rows: list[tuple[str, int | None]] = []
        self.profile_combo = self._piece(
            "capture.profile.list", body,
            lambda m: Dropdown(m, self.themer, s, self.fonts, self._on_profile_picked),
            fill="x", pady=(int(8 * s), int(8 * s)),
        )  # fmt: skip

        warning = self._frame(body)
        self.profile_warning = self._shows_in(self._piece(
            "capture.profile.warning", warning,
            lambda m: self._label(
                m, "", role="danger", font=self.fonts.small, justify="left",
                wraplength=int(430 * s),
            ),
            fill="x",
        ), warning)  # fmt: skip
        self.profile_actions = self._frame(body)
        self.profile_actions.pack(fill="x")
        self.adjust_button = self._piece(
            "capture.profile.adjust", self.profile_actions,
            lambda m: self._button(m, tr(tr("Adjust area & points…")), self._on_adjust),
            side="left",
        )  # fmt: skip
        self.manage_profiles_button = self._piece(
            "capture.profile.manage", self.profile_actions,
            lambda m: self._button(m, tr("Manage profiles…"), self.open_profiles),
            side="left", padx=(int(8 * s), 0),
        )  # fmt: skip
        self.profile_summary = self._piece(
            "capture.profile.summary", self.profile_actions,
            lambda m: self._label(m, "", role="muted", font=self.fonts.small), side="right",
        )  # fmt: skip

    def _piece(self, key: str, home: tk.Misc, build: Any, **pack: Any) -> Any:
        """A widget that Customize can drag anywhere: `build(master)` makes it, shown in `home`."""
        return self.free.add(key, build(stage(home)), home, **pack)

    def _words(
        self, key: str, home: tk.Misc, text: str, pack: dict | None = None, **style: Any
    ) -> Any:  # fmt: skip
        """A line of text that can be dragged."""
        return self._piece(key, home, lambda m: self._label(m, text, **style), **(pack or {}))

    def _shows_in(self, widget: tk.Misc, holder: tk.Misc) -> Any:
        """Showing or hiding `widget` shows or hides its `holder`, so that it can be dragged."""
        widget.pack, widget.pack_forget = holder.pack, holder.pack_forget
        widget.place, widget.place_forget = holder.place, holder.place_forget
        return widget

    def dynamic_row_or_none(self) -> tk.Frame | None:
        return getattr(self, "dynamic_row", None)

    def _field(
        self, parent: tk.Misc, column: int, text: str, widget_factory: Any, hint: str = "",
        item: str = "",
    ) -> None:  # fmt: skip
        s = self.scale
        place = {
            "row": 0, "column": column, "sticky": "new",
            "padx": (0 if column == 0 else int(10 * s), 0),
        }  # fmt: skip
        if item:
            cell = self.new_item(f"capture.capture.{item}", text, parent, grid=place, narrow=True)
        else:
            cell = self._frame(parent)
            cell.grid(**place)
        page = stage(cell)  # children of the whole page, so that they can be dragged over it
        key = f"capture.capture.{item or column}"
        if parent is self.dynamic_row_or_none():
            key = f"capture.capture.book{column}"
        label = self._label(page, text, role="muted", font=self.fonts.small)
        self.free.add(f"{key}.label", label, cell, anchor="w")
        widget = widget_factory(page)
        self.free.add(f"{key}.box", widget, cell, fill="x", pady=(int(3 * s), 0))
        if hint:
            note = self._label(
                page, hint, role="muted", font=self.fonts.small, justify="left",
                wraplength=int(175 * s),
            )  # fmt: skip
            self.free.add(f"{key}.hint", note, cell, anchor="w", pady=(3, 0))

    def _build_capture_card(self, parent: tk.Misc, gap: int) -> None:
        s = self.scale
        body = self._card(parent, "capture", pady=(0, gap))
        title = self._label(stage(body), tr("Capture"), font=self.fonts.heading)
        self.free.add("capture.capture.title", title, body, anchor="w")
        row = self._frame(body)
        row.pack(fill="x", pady=(int(8 * s), 0))
        for column in range(3):
            row.columnconfigure(column, weight=1, uniform="cap")

        self.pages_var = tk.StringVar(value="")
        self.delay_var = tk.StringVar(value=str(legacy.DEFAULT_DELAY_MS))
        default_pause = int(legacy.APP_SETTINGS.get("default_pause_after", 0) or 0)
        self.pause_var = tk.StringVar(value=str(default_pause) if default_pause > 0 else "")
        self._field(
            row, 0, tr("Pages to capture"), lambda p: self._spin(p, self.pages_var, 1, 100000)
        )  # fmt: skip
        self._field(
            row, 1, tr("Page-turn delay (ms)"),
            lambda p: self._spin(p, self.delay_var, 0, 60000, increment=50),
            item="delay",
        )  # fmt: skip
        self._field(
            row, 2, tr("Pause after pages"), lambda p: self._entry(p, self.pause_var),
            hint=tr("e.g. 50, 120, 300"), item="pause",
        )  # fmt: skip
        for var in (self.pages_var, self.delay_var, self.pause_var):
            var.trace_add("write", lambda *_a: self._clear_footer_error())
        self.book_total_var = tk.StringVar(value="")
        self.book_start_var = tk.StringVar(value="1")
        # a second row of the same three columns, shown only for readers whose button moves
        self.dynamic_row = self._frame(body)  # packed only when the profile needs it
        for column in range(3):
            self.dynamic_row.columnconfigure(column, weight=1, uniform="cap")
        self._field(
            self.dynamic_row, 0, tr("Book’s total pages (optional)"),
            lambda p: self._spin(p, self.book_total_var, 1, 100000),
        )  # fmt: skip
        self._field(
            self.dynamic_row, 1, tr("Reader’s page at the start"),
            lambda p: self._spin(p, self.book_start_var, 1, 100000),
        )  # fmt: skip
        hint_cell = self._frame(self.dynamic_row)
        hint_cell.grid(row=0, column=2, sticky="nw", padx=(int(10 * s), 0))
        self._dynamic_hint = self._piece(
            "capture.capture.book.hint", hint_cell,
            lambda m: self._label(
                m, tr("Empty total = the whole book."), role="muted", font=self.fonts.small,
                justify="left", wraplength=int(165 * s),
            ),
        )  # fmt: skip
        self._build_turn_controls(body)

    def _build_turn_controls(self, body: tk.Frame) -> None:
        """How pages are turned: a click, or an arrow key (with the key to use)."""
        s = self.scale
        self.turn_box = self._frame(body)  # the optional row above is packed before this one
        self.turn_box.pack(fill="x")
        box = self.new_item("capture.capture.turn", tr("Turn pages with"), self.turn_box, top=6)
        mode_row = self._frame(box)
        mode_row.pack(fill="x")
        page = stage(box)
        label = self._label(page, tr("Turn pages with"))
        self.free.add("capture.capture.turn.label", label, mode_row, side="left")
        self.turn_mode_switch = Segmented(
            page, self.themer, s, [("click", tr("Mouse click")), ("key", tr("Arrow key"))],
            self.turn_mode, self._on_turn_mode, self.fonts.small,
        )  # fmt: skip
        self.free.add("capture.capture.turn.box", self.turn_mode_switch, mode_row, side="right")

        self.turn_key_box = self._frame(box)  # shown only for the arrow key
        key_row = self._frame(self.turn_key_box)
        key_row.pack(fill="x", pady=(int(4 * s), 0))
        self._piece(
            "capture.capture.key.label", key_row,
            lambda m: self._label(m, tr("Next page key")), side="left",
        )  # fmt: skip
        self._piece(
            "capture.capture.key.arrows", key_row,
            lambda m: Segmented(
                m, self.themer, s,
                [("left", "←"), ("right", "→"), ("up", "↑"), ("down", "↓")],
                self.turn_key, self.set_turn_key, self.fonts.small,
            ),
            side="right",
        )  # fmt: skip
        self._piece(
            "capture.capture.key.help", self.turn_key_box,
            lambda m: self._label(
                m, tr("Choose ← for books read right to left, or → to reverse it."),
                role="muted", font=self.fonts.small, justify="left", wraplength=int(510 * s),
            ),
            anchor="w", pady=(int(2 * s), 0),
        )  # fmt: skip
        self._piece(
            "capture.capture.key.warning", self.turn_key_box,
            lambda m: self._label(
                m,
                tr("Arrow keys do not work in Ketabrah (or in some other readers). "
                   "Use Mouse click there."),
                role="danger", font=self.fonts.small, justify="left", wraplength=int(510 * s),
            ),
            anchor="w",
        )  # fmt: skip
        self._show_turn_key_row()

    def _on_turn_mode(self, value: str) -> None:
        self.set_turn_mode(value)
        self._show_turn_key_row()

    def _show_turn_key_row(self) -> None:
        if self.turn_mode == "key":
            self.turn_key_box.pack(fill="x")
        else:
            self.turn_key_box.pack_forget()

    def _build_output_card(self, parent: tk.Misc) -> None:
        """Two aligned halves on shared rows: the screenshots (left) and the PDF (right)."""
        s = self.scale
        body = self._card(parent, "output")
        head = self._frame(body)
        # as tall as the button, which is centered on the row (mirroring leaves it alone)
        head.configure(height=max(self.fonts.heading.metrics("linespace"), int(30 * s)))
        head.pack_propagate(False)
        head.pack(fill="x")
        self._piece(
            "capture.output.title", head,
            lambda m: self._label(m, tr("Output"), font=self.fonts.heading), side="left",
        )  # fmt: skip
        for name, label, is_open in (("expand", "Expand", True), ("collapse", "Collapse", False)):
            holder = self._frame(head)
            button = self._piece(
                f"capture.output.{name}", holder,
                lambda m, t=label, v=is_open: ChevronButton(
                    m, self.themer, s, tr(t), lambda: self.set_output_open(v),
                    up=not v, font=self.fonts.base,
                ),
            )  # fmt: skip
            setattr(self, f"output_{name}", self._shows_in(button, holder))
        grid = self.output_grid = self._frame(body)
        grid.columnconfigure(0, weight=11, uniform="out")
        grid.columnconfigure(1, weight=9, uniform="out")
        gap = int(14 * s)
        left_pad, right_pad = (0, gap), (gap, 0)

        def place(widget: tk.Misc, row: int, column: int, top: int = 0, **options: Any) -> None:
            pad = left_pad if column == 0 else right_pad
            widget.grid(
                row=row, column=column, sticky="new", padx=pad, pady=(int(top * s), 0), **options
            )

        # row 0: what each half is
        shots_head = self._frame(grid)
        shots_head.grid(row=0, column=0, sticky="w", padx=left_pad)
        self._piece("capture.output.shots_title", shots_head,
                    lambda m: self._label(m, tr("Screenshots"), font=self.fonts.bold))  # fmt: skip
        self.pdf_head = self._frame(grid)
        place(self.pdf_head, 0, 1)
        def item(key: str, title: str, parent: tk.Misc, **options: Any) -> tk.Frame:
            return self.new_item(f"capture.output.{key}", title, parent, **options)

        self.pdf_switch = self._switch_row(
            item("pdf", tr("Create a PDF"), self.pdf_head), tr("Create a PDF"),
            bool(legacy.APP_SETTINGS.get("create_pdf", True)),
            self._on_pdf_toggled, bold=True, key="capture.output.pdf",
        )  # fmt: skip

        # rows 1-3: the two names (same row, so the boxes line up), with where they will go
        self.name_var = tk.StringVar(value=self._default_session_name())
        self.pdf_var = tk.StringVar()
        small = self.fonts.small

        def name_block(column: int, key: str, title: str, variable: tk.StringVar, folder: str):
            pad = left_pad if column == 0 else right_pad
            box = item(key, title, grid, top=10,
                       grid={"row": 1, "column": column, "sticky": "new", "padx": pad})  # fmt: skip
            piece = f"capture.output.{key}"
            self._piece(f"{piece}.label", box,
                        lambda m: self._label(m, title, role="muted", font=small), fill="x")
            row = self._name_row(box, variable, lambda: self.pick_folder(folder), piece)
            row.pack(fill="x", pady=(int(3 * s), 0))
            label, reset, hint = self._where_row(box, lambda: self.set_folder(folder, ""), piece)
            hint.pack(fill="x", pady=(int(3 * s), 0))
            return label, reset

        self.saved_label, self.shots_reset = name_block(
            0, "name", tr("Capture name"), self.name_var, "captures"
        )
        self.pdf_saved_label, self.pdf_reset = name_block(
            1, "pdf_name", tr("PDF file name (empty = capture name)"), self.pdf_var, "pdf"
        )
        self.name_var.trace_add("write", lambda *_a: self._update_saved_label())
        self.pages_var.trace_add("write", lambda *_a: self._update_estimate())
        self.delay_var.trace_add("write", lambda *_a: self._update_png_hint())
        self.name_mode = str(self.prefs.get("name_profile_mode", "off"))
        if self.name_mode not in ("off", "before", "after"):
            self.name_mode = "off"

        # rows 4-6, left: how the pictures are saved. Format and quality share one row (quality
        # drops below the format when the window is too narrow, see _layout_options)
        left_low = self._frame(grid)
        place(left_low, 4, 0, top=12)
        right_low = self._frame(grid)
        place(right_low, 4, 1, top=12)
        self._options = self._frame(item("format", tr("Image format"), left_low))
        self._options.pack(fill="x")
        self._format_cell = self._frame(self._options)
        self._piece("capture.output.format.label", self._format_cell,
                    lambda m: self._label(m, tr("Image format"), role="muted", font=small),
                    anchor="w")  # fmt: skip
        configured = str(legacy.APP_SETTINGS.get("default_image_format", "JPEG")).upper()
        self.format = configured if configured in ("PNG", "JPEG", "WEBP") else "JPEG"
        self.format_switch = self._piece(
            "capture.output.format.switch", self._format_cell,
            lambda m: Segmented(
                m, self.themer, s, [("PNG", "PNG"), ("JPEG", "JPEG"), ("WEBP", "WebP")],
                self.format, self._on_format_changed, small,
            ),
            anchor="w", pady=(int(3 * s), 0),
        )  # fmt: skip
        self.quality_col = self._frame(self._options)
        self._piece("capture.output.quality.label", self.quality_col,
                    lambda m: self._label(m, tr("Quality"), role="muted", font=small), anchor="w")
        page = stage(self.quality_col)
        nearest = min(QUALITY_CHOICES, key=lambda item: abs(item[0] - legacy.JPEG_QUALITY_DEFAULT))
        self.quality_var = tk.StringVar(value=tr(nearest[1]))
        labels = [label for _v, label in QUALITY_CHOICES]
        if is_rtl():  # the system's combo box cannot show right-to-left text properly
            quality_box: tk.Widget = Dropdown(
                page, self.themer, s, self.fonts,
                lambda i: self.quality_var.set(tr(labels[i])), select_on_pick=True,
            )  # fmt: skip
            quality_box.set_rows(
                [DropdownRow(ITEM, tr(label)) for label in labels], labels.index(nearest[1])
            )  # fmt: skip
            quality_box.configure(width=int(170 * s))
            self.quality_box = quality_box
        else:
            quality_box = self._combo(page, self.quality_var, labels)
            quality_box.configure(width=max(15, *(len(tr(label)) for label in labels)))
        self.free.add("capture.output.quality.box", quality_box, self.quality_col,
                      fill="x", pady=(int(3 * s), 0))  # fmt: skip
        self.quality_var.trace_add("write", lambda *_a: self._update_estimate())
        self._layout_state: tuple[bool, bool] | None = None
        self._options.bind("<Configure>", lambda _e: self._layout_options())
        self._on_format_changed(self.format)
        mode_row = self._frame(
            item("profile_name", tr("Add the profile name"), left_low, top=10)
        )
        mode_row.pack(fill="x")
        self._piece("capture.output.profile_name.label", mode_row,
                    lambda m: self._label(m, tr("Add the profile name"), role="muted", font=small),
                    side="left")  # fmt: skip
        self._piece(
            "capture.output.profile_name.switch", mode_row,
            lambda m: Segmented(
                m, self.themer, s,
                [("off", tr("No")), ("before", tr("Before")), ("after", tr("After"))],
                self.name_mode, self._on_name_mode, small,
            ),
            side="right",
        )  # fmt: skip

        # rows 4-6, right: watermarks, keeping the pictures, opening the folder
        wm_body = item("watermark", tr("Watermark selected pages"), right_low)
        self.wm_switch = self._switch_row(
            wm_body, tr("Watermark selected pages"), self.watermark_enabled,
            self._on_wm_toggled, key="capture.output.watermark",
        )  # fmt: skip
        wm_row = self._frame(wm_body)
        wm_row.pack(fill="x", pady=(int(6 * s), 0))
        self.wm_edit_button = self._piece(
            "capture.output.watermark.edit", wm_row,
            lambda m: self._button(
                m, tr("Edit watermarks…"), self.open_watermark_editor, height=28
            ),
            side="right",
        )  # fmt: skip
        self.wm_summary = self._piece(
            "capture.output.watermark.summary", wm_row,
            lambda m: self._label(
                m, "", role="muted", font=small, justify="left", wraplength=int(190 * s)
            ),
            side="left", fill="x", expand=True,
        )  # fmt: skip
        self._update_wm_summary()

        self.keep_switch = self._switch_row(
            item("keep", tr("Keep the screenshots"), right_low, top=10), tr("Keep the screenshots"),
            bool(legacy.APP_SETTINGS.get("keep_screenshots", True)),
            lambda _value: self._update_estimate(), key="capture.output.keep",
        )  # fmt: skip
        self._switch_row(
            item("open", tr("Open the folder when finished"), right_low, top=10),
            tr("Open the folder when finished"),
            bool(self.prefs.get("open_output_folder", False)),
            lambda value: self.prefs.set("open_output_folder", bool(value)),
            key="capture.output.open",
        )  # fmt: skip

        self.capture_ocr: dict | None = None  # what to create after a capture
        self.ocr_switch = self._switch_row(
            item("ocr", tr("Read the text when finished (OCR)"), right_low, top=10),
            tr("Read the text when finished (OCR)"), False, self._on_capture_ocr,
            key="capture.output.ocr",
        )
        # size estimate and the PNG warning, under the left half
        notes = self._frame(left_low)
        notes.pack(fill="x", pady=(int(10 * s), 0))
        self.estimate_label = self._piece(
            "capture.output.estimate", notes,
            lambda m: self._label(
                m, "", role="muted", font=small, justify="left", wraplength=int(470 * s)
            ),
            fill="x",
        )  # fmt: skip
        # PNG pages take longer to save: a short page-turn delay can then miss or repeat pages
        holder = self._frame(notes)
        self.png_hint = self._shows_in(self._piece(
            "capture.output.png", holder,
            lambda m: self._label(
                m, "", role="danger", font=small, justify="left", wraplength=int(470 * s)
            ),
            fill="x",
        ), holder)  # fmt: skip

        self._output_ready = True
        self._update_saved_label()
        self._on_pdf_toggled(self.pdf_switch.get())
        shown = self.output_open
        self.output_open = True  # measure with the content in place: hidden, it is not laid out
        self._show_output()
        freed = self._output_freed = self._output_height()
        self.output_open = shown
        self._show_output()
        if not shown:  # the window starts as much shorter as the card's content is tall
            self._set_window_geometry(shorter=freed)

    def _output_height(self) -> int:
        """How tall the Output card's content is while shown: what hiding it frees."""
        self.root.update_idletasks()
        return int(self.output_grid.winfo_reqheight() + 8 * self.scale)

    def _show_output(self) -> None:
        """Show the card's content or only its title, with the button for the other state."""
        shown, hidden = (
            (self.output_collapse, self.output_expand) if self.output_open
            else (self.output_expand, self.output_collapse)
        )  # fmt: skip
        hidden.place_forget()
        shown.place(relx=0.5, rely=0.5, anchor="center")
        if self.output_open:
            self.output_grid.pack(fill="x", pady=(int(8 * self.scale), 0))
        else:
            self.output_grid.pack_forget()
        self.free.refresh()  # pieces dragged into or out of the card

    def set_output_open(self, value: bool) -> None:
        """Expand or collapse the Output card; the window grows or shrinks by what it frees.

        The window is made taller before the content appears (and shorter after it goes):
        showing it first makes a scroll bar flash in and the cards reflow around it."""
        if value == self.output_open or self._output_busy:  # a second click while it moves
            return
        self._output_busy = True
        try:
            resize = self.root.state() == "normal"
            if value:
                if resize:
                    self._resize_window(self._output_freed)  # room first, from the last measure
                self.output_open = True
                self._show_output()
                freed = self._output_height()  # now in place: correct the guess, if it was off
                if resize and freed != self._output_freed:
                    self._resize_window(freed - self._output_freed)
            else:
                freed = self._output_height()
                self.output_open = False
                self._show_output()
                if resize:
                    self._resize_window(-freed)
            self._output_freed = freed
            self.prefs.set("output_open", value)
        finally:
            self._output_busy = False

    def _resize_window(self, change: int) -> None:
        """Make the window `change` pixels taller (or shorter), staying on the screen."""
        s, root = self.scale, self.root
        top = root.winfo_y()
        new = root.winfo_height() + change
        new = max(int(560 * s), min(new, root.winfo_screenheight() - int(90 * s)))
        top = max(0, min(top, root.winfo_screenheight() - new - int(80 * s)))
        root.geometry(f"{root.winfo_width()}x{new}+{root.winfo_x()}+{top}")
        root.update()  # the new size must reach the scroll area before the content does

    def _name_row(
        self, parent: tk.Misc, variable: tk.StringVar, browse: Any, key: str
    ) -> tk.Frame:  # fmt: skip
        """A name box with a folder button beside it; the button is as tall as the box."""
        row = self._frame(parent)
        page = stage(row)
        entry = RtlEntry(page, self, variable)
        height = entry.winfo_reqheight() / self.scale
        button = FolderButton(page, self.themer, self.scale, browse, height=height)
        self.free.add(f"{key}.browse", button, row, side="right", padx=(int(8 * self.scale), 0))
        self.free.add(f"{key}.box", entry, row, side="left", fill="x", expand=True)
        return row

    def _where_row(
        self, parent: tk.Misc, reset: Any, key: str
    ) -> tuple[RtlLabel, tk.Label, tk.Frame]:  # fmt: skip
        """A line saying where files will go, with a tr("Use default") link for a chosen folder."""
        row = self._frame(parent)
        holder = self._frame(row)
        link = self._piece(
            f"{key}.default", holder,
            lambda m: self._label(m, tr("Use default"), role="accent", font=self.fonts.small),
        )  # fmt: skip
        self._shows_in(link, holder)
        link.configure(cursor="hand2")
        link.bind("<Button-1>", lambda _e: reset())
        label = RtlLabel(stage(row), self)  # shows Persian names in the right order
        label.configure(width=10)  # it grows to the free space; its own request must stay small
        self.free.add(f"{key}.where", label, row, side="left", fill="x", expand=True)
        return label, link, row

    def _layout_options(self) -> None:
        """Format and quality side by side; quality drops below the format when they do not
        fit next to each other."""
        s = self.scale
        jpeg = self.format in ("JPEG", "WEBP")  # the formats that have a quality setting
        gap = int(14 * s)
        needed = self._format_cell.winfo_reqwidth() + gap + self.quality_col.winfo_reqwidth()
        wide = self._options.winfo_width() >= needed
        state = (jpeg, wide)
        if state == self._layout_state:
            return
        self._layout_state = state
        for cell in (self._format_cell, self.quality_col):
            cell.grid_forget()
        self._options.columnconfigure(0, weight=0)
        self._format_cell.grid(row=0, column=0, sticky="n" + side("w"))
        if is_rtl():
            self._options.columnconfigure(0, weight=1)
        if jpeg and wide:
            self.quality_col.grid(row=0, column=1, sticky="new", padx=(gap, 0))
            self._options.columnconfigure(1, weight=1)
            if is_rtl():  # quality on the left, the format on the right
                self.quality_col.grid(column=0, padx=(0, gap))
                self._format_cell.grid(column=1, sticky="ne")
                self._options.columnconfigure(0, weight=1)
                self._options.columnconfigure(1, weight=0)
        elif jpeg:
            self.quality_col.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(int(8 * s), 0))

    def _switch_row(
        self, parent: tk.Misc, text: str, value: bool, command: Any, pad_top: int = 0,
        bold: bool = False, key: str = "",
    ) -> Switch:  # fmt: skip
        row = self._frame(parent)
        row.pack(fill="x", pady=(pad_top, 0))
        font = self.fonts.bold if bold else None
        if key:
            switch = self._piece(
                f"{key}.switch", row,
                lambda m: Switch(m, self.themer, self.scale, value, command), side="right",
            )  # fmt: skip
            label = self._piece(
                f"{key}.text", row, lambda m: self._label(m, text, font=font), side="left"
            )  # fmt: skip
        else:
            switch = Switch(row, self.themer, self.scale, value, command)
            switch.pack(side="right")
            label = self._label(row, text, font=font)
            label.pack(side="left")
        label.bind("<Button-1>", lambda _e: switch.toggle())
        return switch

    def _build_preview_card(self, parent: tk.Misc) -> None:
        s = self.scale
        body = self._card(parent, "preview")
        head = self._frame(body)
        head.pack(fill="x")
        self._piece(
            "capture.preview.title", head,
            lambda m: self._label(m, tr("Capture area"), font=self.fonts.heading), side="left",
        )  # fmt: skip
        self.preview = self._piece(
            "capture.preview.picture", body,
            lambda m: tk.Canvas(m, highlightthickness=0, bd=0, height=int(172 * s), cursor="hand2"),
            fill="x", pady=(int(8 * s), int(8 * s)),
        )  # fmt: skip
        self.themer.track(self.preview, bg="surface")
        self.preview.bind("<Configure>", lambda _e: self._refresh_preview())
        self.preview.bind("<Button-1>", lambda _e: self._on_adjust())
        self.legend: dict[str, tk.Label] = {}
        for key, color_key, title in (
            ("crop", "accent", tr("Crop")),
            ("turn", "mark_turn", tr("Next-page button")),
            ("activate", "mark_activate", tr("Activation point")),
        ):
            row = self._frame(body)
            row.pack(fill="x", pady=0)
            dot = self._piece(
                f"capture.preview.{key}.dot", row,
                lambda m: tk.Canvas(
                    m, width=int(10 * s), height=int(10 * s), highlightthickness=0, bd=0
                ),
                side="left", padx=(0, int(8 * s)),
            )  # fmt: skip
            self.themer.track(dot, bg="surface")
            oval = dot.create_oval(1, 1, int(10 * s) - 1, int(10 * s) - 1, outline="")
            self.themer.hook(
                lambda p, d=dot, o=oval, k=color_key: d.itemconfigure(o, fill=p[k])
                if d.winfo_exists()
                else None
            )  # fmt: skip
            dot.itemconfigure(oval, fill=self.themer.p[color_key])
            self._piece(
                f"capture.preview.{key}.label", row,
                lambda m, t=title: self._label(m, t, role="muted", font=self.fonts.small),
                side="left",
            )  # fmt: skip
            value = self._piece(
                f"capture.preview.{key}.value", row,
                lambda m: self._label(m, "", font=self.fonts.small), side="right",
            )  # fmt: skip
            self.legend[key] = value

    # ------------------------------------------------------------- profiles

    def _default_session_name(self) -> str:
        return datetime.now().strftime("Capture_%Y%m%d_%H%M%S")

    def _screen(self) -> tuple[int, int]:
        width, height, _scaling = legacy.get_screen_info()
        return int(width), int(height)

    @staticmethod
    def _string_set(value: Any) -> set[str]:
        return {str(item) for item in value} if isinstance(value, list) else set()

    def all_entries(self) -> list[tuple[str, dict[str, Any]]]:
        """Every profile for this display (built-in and custom) in alphabetical order, except
        default profiles the person deleted; hidden ones are still included."""
        width, height = self._screen()
        built_in = [("builtin", dict(item)) for item in legacy.PRESETS.get((width, height), [])]
        custom = [("custom", dict(item)) for item in legacy.load_custom_presets()]
        entries = filter_profiles(built_in + custom, set(), self.removed_profiles)
        return sorted(entries, key=profile_sort_key)

    def _load_entries(self) -> list[tuple[str, dict[str, Any]]]:
        return filter_profiles(self.all_entries(), self.hidden_profiles, set())

    def open_profiles(self) -> None:
        show_profiles_dialog(self)

    def _store_profile_lists(self) -> None:
        self.prefs.set("hidden_profiles", sorted(self.hidden_profiles))
        self.prefs.set("removed_profiles", sorted(self.removed_profiles))
        self._refresh_profiles(update_delay=False)

    def set_profile_hidden(self, key: str, hidden: bool) -> None:
        (self.hidden_profiles.add if hidden else self.hidden_profiles.discard)(key)
        self._store_profile_lists()

    def restore_removed_profiles(self) -> None:
        self.removed_profiles.clear()
        self._store_profile_lists()

    def confirm_delete_profile(
        self, kind: str, profile: dict[str, Any], on_done: Any = None
    ) -> None:  # fmt: skip
        name = str(profile.get("name", "Unnamed"))

        def answered(key: str) -> None:
            if key != "delete":
                return
            if kind == "custom":
                customs = [
                    dict(item) for item in legacy.load_custom_presets() if item.get("name") != name
                ]
                legacy.save_custom_presets(customs)
            else:
                self.removed_profiles.add(profile_key(kind, name))
            self.hidden_profiles.discard(profile_key(kind, name))
            self._store_profile_lists()
            if on_done:
                on_done()

        detail = (
            tr("This custom profile will be deleted permanently.")
            if kind == "custom"
            else tr("You can bring default profiles back with “Restore deleted defaults”.")
        )
        Dialog(
            self, "Delete profile", f"“{name}”\n\n{detail}",
            [("Cancel", "no", "secondary"), ("Delete", "delete", "primary")],
            default="no", cancel="no", heading="Delete this profile?", on_result=answered,
        )  # fmt: skip

    def _entry_label(self, kind: str, profile: dict[str, Any]) -> str:
        name = str(profile.get("name", "Unnamed"))
        text = shown_name(name)
        return f"{text}   ·   {tr('custom')}" if kind == "custom" else text

    def _refresh_profiles(self, select_name: str | None = None, update_delay: bool = True) -> None:
        self.entries = self._load_entries()
        labels = [self._entry_label(kind, profile) for kind, profile in self.entries]
        rows = profile_rows(self.entries)
        if self.entries:
            rows.append(("separator", None))
        rows.append(("new", None))
        self._combo_rows = rows
        drop_rows = []
        for row_kind, entry_index in rows:
            if row_kind == "entry" and entry_index is not None:
                color = profile_color(self.entries[entry_index][1])
                drop_rows.append(DropdownRow(ITEM, shown_name(labels[entry_index]), color))
            elif row_kind == "separator":
                drop_rows.append(DropdownRow(SEPARATOR))
            else:
                drop_rows.append(DropdownRow(ACTION, tr(NEW_PROFILE_LABEL)))
        self.profile_combo.set_rows(drop_rows, None)
        width, height = self._screen()
        self.display_label.configure(
            text=tr("Display {width} × {height}", width=width, height=height)
        )  # fmt: skip

        index: int | None = None
        if select_name is not None:
            for position, (_kind, profile) in enumerate(self.entries):
                if profile.get("name") == select_name:
                    index = position
        if index is None:
            if self.profile_index is not None and self.profile_index < len(self.entries):
                index = self.profile_index
            elif self.entries:
                index = 0
        self._select_profile(index, update_delay=update_delay and index is not None)

    def _select_profile(self, index: int | None, update_delay: bool = True) -> None:
        self.profile_index = index
        position = None
        for n, (row_kind, entry_index) in enumerate(self._combo_rows):
            if row_kind == "entry" and entry_index == index:
                position = n
        self.profile_combo.set_selected(position if index is not None else None)
        if index is not None:
            kind, profile = self.entries[index]
            if update_delay:
                self.delay_var.set(str(int(profile.get("delay_ms", legacy.DEFAULT_DELAY_MS))))
        self._update_profile_views()
        self._clear_footer_error()

    def current_profile(self) -> dict[str, Any] | None:
        if self.profile_index is None or self.profile_index >= len(self.entries):
            return None
        return self.entries[self.profile_index][1]

    def _profile_fits(self, profile: dict[str, Any] | None) -> bool:
        if profile is None:
            return False
        width, height = self._screen()
        return bool(legacy.validate_profile(profile, width, height))

    def _update_profile_views(self) -> None:
        profile = self.current_profile()
        if profile is None:
            self.profile_summary.configure(text="")
            width, height = self._screen()
            if (width, height) not in legacy.PRESETS:
                self._set_profile_warning(
                    tr(
                        "There are no built-in profiles for {width} × {height}. "
                        "Create a custom one to get started.", width=width, height=height,
                    ), "muted",
                )  # fmt: skip
            else:
                self._set_profile_warning(tr("Choose a profile to continue."), "muted")
            for label in self.legend.values():
                label.configure(text="–")
        else:
            left, top, right, bottom = profile["crop"]
            self.profile_summary.configure(
                text=tr("{width} × {height} px area", width=right - left, height=bottom - top)
            )
            if self._profile_fits(profile):
                self._set_profile_warning("", "muted")
            else:
                self._set_profile_warning(
                    tr("This profile doesn’t fit your current screen. Adjust it to continue."),
                    "danger",
                )  # fmt: skip
            self.legend["crop"].configure(text=f"{left}, {top} → {right}, {bottom}")
            self.legend["turn"].configure(text=f"{profile['turn'][0]}, {profile['turn'][1]}")
            self.legend["activate"].configure(
                text=f"{profile['activate'][0]}, {profile['activate'][1]}"
            )
        self.start_button.set_enabled(self._profile_fits(profile))
        if getattr(self, "mine_start", None) is not None:
            self.mine_start.set_enabled(self._profile_fits(profile))
        self._show_dynamic_fields(
            bool(profile and (profile.get("turn_dynamic") or profile.get("last_page_crop")))
        )
        if hasattr(self, "saved_label"):
            self._update_saved_label()
        self._refresh_preview()

    def _set_profile_warning(self, text: str, role: str) -> None:
        self._warning_role = role
        if text:
            self.profile_warning.configure(text=text, fg=self.themer.p[role])
            self.profile_warning.pack(fill="x", pady=(4, 0), before=self.profile_actions)
        else:
            self.profile_warning.pack_forget()

    def _show_dynamic_fields(self, show: bool) -> None:
        shown = bool(self.dynamic_row.winfo_manager())
        if show and not shown:
            self.dynamic_row.pack(
                fill="x", pady=(int(4 * self.scale), 0), before=self.turn_box
            )  # fmt: skip
        elif not show and shown:
            self.dynamic_row.pack_forget()

    def _on_profile_picked(self, position: int) -> None:
        row_kind, entry_index = (
            self._combo_rows[position] if 0 <= position < len(self._combo_rows) else ("", None)
        )
        if row_kind == "new":
            # Restore the previous selection; the editor decides what happens next.
            self._select_profile(self.profile_index, update_delay=False)
            self._open_editor(new=True)
            return
        if row_kind == "entry" and entry_index is not None:
            self._select_profile(entry_index)

    # ------------------------------------------------------------- preview

    def _refresh_preview(self) -> None:
        if not hasattr(self, "preview"):
            return
        canvas = self.preview
        canvas.delete("all")
        width, height = canvas.winfo_width(), canvas.winfo_height()
        if width < 20 or height < 20:
            return
        p, s = self.themer.p, self.scale
        screen_w, screen_h = self._screen()
        view = geo.ViewTransform(screen_w, screen_h, width, height, margin=int(2 * s))
        ox, oy = int(round(view.offset_x)), int(round(view.offset_y))
        size = (view.width, view.height)
        profile = self.current_profile()
        crop = tuple(profile["crop"]) if profile else None

        if self.snapshot is not None and self.snapshot.size == (screen_w, screen_h):
            base = self.snapshot.convert("RGB").resize(size, Image.Resampling.BILINEAR)
        else:
            base = Image.new("RGB", size, p["soft"])
        image = Image.blend(base, Image.new("RGB", size, (0, 0, 0)), 0.38) if crop else base
        if crop and geo.is_valid_crop(crop, screen_w, screen_h):  # type: ignore[arg-type]
            x0, y0 = view.to_view(crop[0], crop[1])
            x1, y1 = view.to_view(crop[2], crop[3])
            box = (
                max(0, int(round(x0 - ox))), max(0, int(round(y0 - oy))),
                min(size[0], int(round(x1 - ox))), min(size[1], int(round(y1 - oy))),
            )  # fmt: skip
            if box[2] > box[0] and box[3] > box[1]:
                image.paste(base.crop(box), box[:2])
        self._preview_photo = ImageTk.PhotoImage(image)
        canvas.create_image(ox, oy, anchor="nw", image=self._preview_photo)
        canvas.create_rectangle(ox, oy, ox + size[0] - 1, oy + size[1] - 1, outline=p["border"])
        if crop and geo.is_valid_crop(crop, screen_w, screen_h):  # type: ignore[arg-type]
            x0, y0 = view.to_view(crop[0], crop[1])
            x1, y1 = view.to_view(crop[2], crop[3])
            canvas.create_rectangle(x0, y0, x1, y1, outline=p["accent"], width=max(2, int(2 * s)))
        if profile:
            r = max(4, int(4 * s))
            for point, color in (
                (profile["turn"], p["mark_turn"]),
                (profile["activate"], p["mark_activate"]),
            ):
                if geo.is_valid_point(tuple(point), screen_w, screen_h):  # type: ignore[arg-type]
                    vx, vy = view.to_view(point[0], point[1])
                    canvas.create_oval(
                        vx - r, vy - r, vx + r, vy + r, fill=color, outline="#ffffff", width=1
                    )  # fmt: skip

    # ------------------------------------------------------------- snapshot

    def take_snapshot(self, hide: list[tk.Wm], seconds: int, on_done: Any) -> None:
        """Hide our windows, count down, grab the screen, then bring the windows back."""
        hidden: list[tk.Wm] = []
        for window in hide:
            try:
                window.withdraw()
                hidden.append(window)
            except tk.TclError:
                pass
        if self.root not in hidden:
            try:
                self.root.withdraw()
                hidden.append(self.root)
            except tk.TclError:
                pass

        def grab() -> None:
            image = None
            try:
                self.root.update()
                time.sleep(0.2)
                image = legacy.pyautogui.screenshot()
            except Exception:
                LOGGER.exception("Could not take a screen snapshot")
            finally:
                for window in sorted(hidden, key=lambda w: w is not self.root):
                    try:
                        window.deiconify()
                    except tk.TclError:
                        pass
                bring_to_front(self.root)
            if image is not None:
                self.snapshot = image
            on_done(image)
            self._refresh_preview()

        CountdownToast(self.root, self.themer, self.fonts, self.scale, seconds, grab)

    # ------------------------------------------------------------- editor

    def _on_adjust(self) -> None:
        if self.profile_index is None:
            self._open_editor(new=True)
        else:
            self._open_editor(new=False)

    def _open_editor(self, new: bool) -> None:
        if self.editor is not None and self.editor.winfo_exists():
            bring_to_front(self.editor)
            return
        width, height = self._screen()
        if new:
            kind = "new"
            profile: dict[str, Any] = {
                "name": "Custom Reader",
                "reader": "Custom",
                "crop": [
                    int(width * 0.2),
                    int(height * 0.08),
                    int(width * 0.8),
                    int(height * 0.92),
                ],
                "turn": [int(width * 0.96), int(height * 0.5)],
                "activate": [int(width * 0.5), int(height * 0.06)],
                "delay_ms": legacy.DEFAULT_DELAY_MS,
            }  # fmt: skip
        else:
            assert self.profile_index is not None
            kind, original = self.entries[self.profile_index]
            profile = dict(original)
            if kind == "builtin":
                profile["name"] = f"{original['name']} (customized)"

        # A moving next-page button is worked out from the page numbers, so the editor shows the
        # position that will really be clicked on the first page of the current capture; moving it
        # there shifts the whole profile (see _save_profile).
        anchor: tuple[dict[str, Any], int] | None = None
        moving = profile.get("turn_dynamic")
        if moving:
            shown = self._moving_turn_x_now(moving)
            profile["turn"] = [shown, int(profile["turn"][1])]
            anchor = (moving, shown)

        def launch(_image: Image.Image | None = None) -> None:
            if self.snapshot is not None and self.snapshot.size != (width, height):
                self.snapshot = None
            title = tr("New profile") if kind == "new" else tr("Adjust area & points")
            self.editor = CropEditor(
                self, profile, (width, height), self.snapshot, title,
                on_save=lambda result: self._save_profile(kind, profile, result, anchor),
            )  # fmt: skip
            set_dark_titlebar(self.editor, self.is_dark)
            bring_to_front(self.editor)

        if self.snapshot is None or self.snapshot.size != (width, height):
            self.take_snapshot(hide=[self.root], seconds=SNAPSHOT_SECONDS, on_done=launch)
        else:
            launch()

    def _moving_turn_x_now(self, moving: dict[str, Any]) -> int:
        """Where a moving next-page button is clicked on the first page of the current capture."""

        def number(var: tk.StringVar) -> int:
            text = var.get().strip()
            return int(text) if text.isdigit() else 0

        total = number(self.book_total_var) or number(self.pages_var) or 1
        start = max(1, number(self.book_start_var))
        return moving_turn_x(moving, total, start)

    def _save_profile(
        self,
        kind: str,
        source: dict[str, Any],
        result: dict[str, Any],
        anchor: tuple[dict[str, Any], int] | None = None,
    ) -> str | None:
        if anchor is not None:
            moving, shown = anchor
            delta = int(result["turn"][0]) - shown
            result = {**result, "turn_dynamic": shift_moving(moving, delta) if delta else moving}
        try:
            customs = [dict(item) for item in legacy.load_custom_presets()]
            names = [item.get("name") for item in customs]
            name = result["name"]
            if kind == "custom":
                original = source.get("name")
                if name != original and name in names:
                    return tr("A custom profile with this name already exists.")
                updated = {**source, **result, "custom": True}
                if "color" not in result:
                    updated.pop("color", None)  # "Default" was pressed
                position = names.index(original) if original in names else None
                if position is None:
                    customs.append(updated)
                else:
                    customs[position] = updated
            elif kind == "builtin":
                updated = {**source, **result, "custom": True}
                if "color" not in result:
                    updated.pop("color", None)
                if name in names:
                    customs[names.index(name)] = updated
                else:
                    customs.append(updated)
            else:  # new
                if name in names:
                    return tr("A custom profile with this name already exists.")
                customs.append({**result, "custom": True})
            legacy.save_custom_presets(customs)
        except Exception as exc:
            LOGGER.exception(tr("Could not save the profile"))
            return tr('Could not save the profile: {exc}', exc=exc)

        self._refresh_profiles(select_name=name, update_delay=True)
        return None

    # ------------------------------------------------------------- settings

    def _on_format_changed(self, value: str) -> None:
        self.format = value
        self._layout_state = None
        self._layout_options()
        self._update_estimate()

    def _on_pdf_toggled(self, enabled: bool) -> None:
        self._update_estimate()
        note = "" if enabled else tr("“Create a PDF” is off.")
        for key in ("pdf_name", "watermark", "keep"):
            self.items[f"capture.output.{key}"].set_note(note)

    def default_captures_dir(self) -> str:
        return str(legacy.CAPTURES_DIR)

    def _on_name_mode(self, value: str) -> None:
        self.name_mode = value
        self.prefs.set("name_profile_mode", value)
        self._update_saved_label()

    def _profile_label(self) -> str:
        profile = self.current_profile()
        return str(profile.get("name", "")) if profile else ""

    def _full_name(self, base: str) -> str:
        """`base` with the profile name added before/after it, made safe for file names."""
        return legacy.clean_name(compose_name(base, self._profile_label(), self.name_mode))

    def _update_saved_label(self) -> None:
        if not getattr(self, "_output_ready", False):
            return  # the Output card is still being built
        name = self._full_name(self.name_var.get().strip() or "Capture")
        root = self.captures_dir or self.default_captures_dir()
        shots = os.path.join(root, name)
        self.saved_label.configure(text=tr("Screenshots in  {path}", path=shots))
        self.pdf_saved_label.configure(
            text=tr("PDF in  {path}", path=self.pdf_dir)
            if self.pdf_dir else tr("PDF next to the screenshots")
        )
        for link, chosen in ((self.shots_reset, self.captures_dir), (self.pdf_reset, self.pdf_dir)):
            if chosen:
                link.pack(side=side("right"), padx=(0, 8) if is_rtl() else (8, 0))
            else:
                link.pack_forget()
        self._update_estimate()

    def _clear_footer_error(self) -> None:
        self._footer_error = ""
        self._footer_note = ""
        self._update_footer()

    def _show_footer_error(self, text: str) -> None:
        self._footer_error = text
        self._update_footer()

    def _update_footer(self) -> None:
        if self._footer_error:
            self.footer_label.configure(text=self._footer_error, fg=self.themer.p["danger"])
        elif self._footer_note:
            self.footer_label.configure(text=self._footer_note, fg=self.themer.p["ok"])
        else:
            self.footer_label.configure(
                text=tr("The window minimizes while capturing. Press Esc to stop."),
                fg=self.themer.p["muted"],
            )  # fmt: skip

    # ------------------------------------------------------------- run view

    def _build_run_view(self) -> None:
        s = self.scale
        view = self._frame(self.container, bg="bg")
        self.views["run"] = view
        holder = self._frame(view, bg="bg")
        holder.place(relx=0.5, rely=0.46, anchor="center")
        self.run_title = self._label(holder, tr("Capturing…"), bg="bg", font=self.fonts.big)
        self.run_title.pack()
        self.run_sub = self._label(
            holder, "", role="muted", bg="bg", justify="center", wraplength=int(520 * s)
        )  # fmt: skip
        self.run_sub.configure(anchor="center")
        self.run_sub.pack(pady=(int(6 * s), int(22 * s)))
        self.progress = ttk.Progressbar(
            holder, style="Slim.Horizontal.TProgressbar", length=int(420 * s),
            mode="determinate", maximum=100,
        )  # fmt: skip
        self.progress.pack()
        self.run_count = self._label(holder, "", role="muted", bg="bg", font=self.fonts.small)
        self.run_count.configure(anchor="center")
        self.run_count.pack(pady=(int(8 * s), int(24 * s)))
        buttons = self._frame(holder, bg="bg")
        buttons.pack()
        self.resume_button = self._button(
            buttons, tr("Resume"), self._on_resume, kind="primary", parent_bg="bg", height=40,
            min_width=130, bold=True,
        )  # fmt: skip
        self.stop_button = self._button(
            buttons, tr("Stop"), self._on_stop, parent_bg="bg", height=40, min_width=110
        )  # fmt: skip
        self.stop_button.pack(side="right")

    def _set_run_state(self, state: str, count: int = 0, total: int = 0) -> None:
        self.progress.configure(maximum=max(1, total), value=count)
        self.run_count.configure(
            text=tr("{count} of {total} pages", count=count, total=total) if total else ""
        )  # fmt: skip
        if state == "running":
            self.run_title.configure(text=tr("Capturing…"))
            self.run_sub.configure(
                text=tr("Press Esc to stop. Please keep your hands off the mouse.")
            )  # fmt: skip
            self.resume_button.pack_forget()
        elif state == "paused":
            self.run_title.configure(text=tr("Paused"))
            self.run_sub.configure(
                text=tr(
                    "Paused after {count} pages. Use the reader or other apps, then press Resume.",
                    count=count,
                )
            )  # fmt: skip
            self.resume_button.pack(side="left", padx=(0, 10))
        elif state == "stopping":
            self.run_title.configure(text=tr("Stopping…"))
            self.run_sub.configure(text=tr("Finishing the current page."))
            self.resume_button.pack_forget()
        self.stop_button.set_enabled(state != "stopping")
        self.resume_button.set_enabled(state == "paused")

    # ------------------------------------------------------------- size estimate

    def _quality_value(self) -> int:
        quality = 95
        for value, label in QUALITY_CHOICES:
            if tr(label) == self.quality_var.get():
                quality = value
        return quality

    @staticmethod
    def _page_pixels(profile: dict[str, Any] | None) -> int:
        """The size of one captured page in pixels (a typical page if there is no profile)."""
        try:
            left, top, right, bottom = (int(v) for v in (profile or {}).get("crop", ()))
            if right > left and bottom > top:
                return (right - left) * (bottom - top)
        except (TypeError, ValueError):
            pass
        return sizing.REFERENCE_PIXELS

    def _space_problems(
        self, request: CaptureRequest, remaining: int, total: int | None = None
    ) -> list[sizing.Shortfall]:  # fmt: skip
        """The drives that look too full for this capture (`remaining` pages still to take)."""
        pixels = self._page_pixels(request.profile)
        args = (request.image_format, request.jpeg_quality, pixels, request.make_pdf)
        pictures = sizing.estimate_capture(remaining, *args, request.keep_images)
        whole = sizing.estimate_capture(total or remaining, *args, request.keep_images)
        estimate = sizing.CaptureEstimate(
            remaining, pictures.images, whole.pdf, request.keep_images
        )
        folder = request.captures_dir or self.default_captures_dir()
        reading = 0
        if options := getattr(self, "capture_ocr", None):
            picture = sizing.page_bytes(request.image_format, request.jpeg_quality, pixels)
            reading = peak_bytes(options, total or remaining, picture)
        return sizing.check_space(estimate, folder, request.pdf_dir or None, reading)

    def _update_png_hint(self) -> None:
        """Warn when PNG is chosen with a short page-turn delay (see PNG_SAFE_DELAY_MS)."""
        hint = getattr(self, "png_hint", None)
        if hint is None or not hasattr(self, "format") or not hasattr(self, "delay_var"):
            return  # the window is still being built
        text = self.delay_var.get().strip()
        delay = int(text) if text.isdigit() else legacy.DEFAULT_DELAY_MS
        if self.format == "PNG" and delay < PNG_SAFE_DELAY_MS:
            hint.configure(
                text=tr(
                    "PNG pages are slower to save and the PDF takes longer. If pages come out "
                    "missed or repeated, raise the page-turn delay (try {ms} ms or more).",
                    ms=PNG_SAFE_DELAY_MS,
                )
            )
            hint.pack(fill="x", pady=(2, 0))
        else:
            hint.pack_forget()

    def _on_capture_ocr(self, on: bool) -> None:
        self.capture_ocr = None
        self.ocr_switch.set(False)  # on only once the choice is made
        self._update_estimate()
        if not on:
            return

        def chosen(options: dict) -> None:
            self.capture_ocr = options
            self.ocr_switch.set(True)
            self._update_estimate()

        choose_ocr(self, chosen, ask_pictures=True)

    def _update_estimate(self) -> None:
        """Show how big this capture will be and how much room the drive has."""
        self._update_png_hint()
        label = getattr(self, "estimate_label", None)
        if label is None or not hasattr(self, "keep_switch") or not hasattr(self, "pdf_switch"):
            return
        text = self.pages_var.get().strip()
        if not text.isdigit() or int(text) < 1:
            label.configure(text="", fg=self.themer.p["muted"])
            return
        estimate = sizing.estimate_capture(
            int(text), self.format, self._quality_value(),
            self._page_pixels(self.current_profile()),
            bool(self.pdf_switch.get()),
            bool(self.keep_switch.get()) or bool(getattr(self, "capture_ocr", None)),
        )  # fmt: skip
        summary, low = sizing.capture_summary(
            estimate, self.captures_dir or self.default_captures_dir(), self.pdf_dir or None
        )
        if getattr(self, "capture_ocr", None):
            picture = sizing.page_bytes(
                self.format, self._quality_value(), self._page_pixels(self.current_profile())
            )
            extra, full = estimate_line(
                self, self.capture_ocr, int(text), picture,
                self.captures_dir or self.default_captures_dir(),
            )  # fmt: skip
            summary, low = f"{summary}\n{extra}", low or full
        label.configure(text=summary, fg=self.themer.p["danger" if low else "muted"])

    def _collect_request(self) -> tuple[CaptureRequest | None, str]:
        profile = self.current_profile()
        if profile is None:
            return None, tr("Choose a reader profile first.")
        if not self._profile_fits(profile):
            return None, tr("This profile doesn’t fit your current screen. Adjust it first.")

        def number(var: tk.StringVar) -> int | None:
            text = var.get().strip()
            return int(text) if text.isdigit() else None

        pages = number(self.pages_var)
        if pages is None or pages < 1:
            return None, tr("Enter how many pages to capture (at least 1).")
        delay = number(self.delay_var)
        if delay is None:
            return None, tr("The page-turn delay must be a whole number of milliseconds.")
        pause_pages, pause_error = parse_pause_pages(self.pause_var.get(), pages)
        if pause_error:
            return None, pause_error

        rules: tuple[wm.WatermarkRule, ...] = ()
        if self.pdf_switch.get() and self.wm_switch.get():
            rules = tuple(self.watermark_rules)
            for rule in rules:
                path = rule.style.image_path
                if rule.enabled and rule.style.kind == "image" and not os.path.isfile(path):
                    return None, tr("Watermark image not found: {name}",
                              name=os.path.basename(path) or "-")
        quality = self._quality_value()
        session_name = self._full_name(self.name_var.get().strip() or self._default_session_name())
        pdf_typed = self.pdf_var.get().strip()
        pdf_name = self._full_name(pdf_typed) if pdf_typed else ""
        book_total = book_start = 0
        if profile.get("turn_dynamic") or profile.get("last_page_crop"):
            total_text = self.book_total_var.get().strip()
            start_text = self.book_start_var.get().strip()
            book_total = int(total_text) if total_text.isdigit() else pages
            book_start = int(start_text) if start_text.isdigit() and int(start_text) > 0 else 1
            if book_start - 1 + pages > book_total:
                return None, (
                    tr(
                        "The book has {total} pages, so starting at page {start} you can capture "
                        "at most {most} pages.", total=book_total, start=book_start,
                        most=max(0, book_total - book_start + 1),
                    )
                )
        request = CaptureRequest(
            profile=dict(profile), total_pages=pages, pause_pages=pause_pages, delay_ms=delay,
            image_format=self.format, jpeg_quality=quality, session_name=session_name,
            make_pdf=self.pdf_switch.get(), pdf_name=pdf_name,
            book_total_pages=book_total, book_start_page=max(1, book_start),
            keep_images=self.keep_switch.get() or self.capture_ocr is not None,
            watermark_rules=rules,
            captures_dir=self.captures_dir, pdf_dir=self.pdf_dir, corner_stop=self.corner_stop,
            keep_awake=self.keep_awake, turn_key=self.effective_turn_key(),
        )  # fmt: skip
        return request, ""

    def _on_start(self, from_shortcut: bool = False) -> None:
        if self.job is not None and self.job.is_alive():
            return
        if self.screenshots.busy:
            return  # a screenshot is being taken
        if self.editor is not None and self.editor.winfo_exists():
            bring_to_front(self.editor)
            return
        request, problem = self._collect_request()
        if request is None:
            if from_shortcut:
                # the Capture tab may not be in view (another tab, minimized, in the tray):
                # a small window says what is wrong without bringing the main window forward
                NoticeWindow(self, tr("The capture cannot start"), problem)
            else:
                self._show_footer_error(problem)
            return
        problems = self._space_problems(request, request.total_pages)
        if problems:  # the person may still go on
            space_prompt.ask(self, problems, "capture", lambda: self._launch_job(request))
            return
        self._launch_job(request)

    def _launch_job(self, request: CaptureRequest, start_count: int = 0) -> None:
        LOGGER.info(
            "Capture requested from the interface: profile=%s resume=%s",
            request.profile.get("name"), request.resume is not None,
        )  # fmt: skip
        self.job = CaptureJob(request, self.sessions)
        self.select_tab("capture")  # the capture is shown on its own tab, wherever it was started
        self._sync_tab_lock()
        self._set_run_state("running", start_count, request.total_pages)
        self.show_view("run")
        self.hide_window()
        self.root.after(MINIMIZE_SETTLE_MS, self._start_job)
        self.root.after(POLL_MS, self._poll_job)

    def _start_job(self) -> None:
        if self.job is not None and not self.job.is_alive() and not self.job.cancel_event.is_set():
            try:
                self.job.start()
            except RuntimeError:
                LOGGER.exception("Capture job could not be started")

    def _poll_job(self) -> None:
        job = self.job
        if job is None:
            return
        finished: CaptureResult | None = None
        while True:
            try:
                event = job.events.get_nowait()
            except queue.Empty:
                break
            try:
                kind = event[0]
                if kind == "progress":
                    _kind, count, total = event
                    self.progress.configure(maximum=max(1, total), value=count)
                    self.run_count.configure(
                        text=tr("{count} of {total} pages", count=count, total=total)
                    )  # fmt: skip
                elif kind == "started":
                    self.audio.notify(SoundEvent.CAPTURE_STARTED)
                elif kind == "paused":
                    self.audio.notify(SoundEvent.CAPTURE_PAUSED)
                    self._set_run_state("paused", event[1], job.request.total_pages)
                    bring_to_front(self.root)
                elif kind == "capture_complete":
                    self.audio.notify(SoundEvent.CAPTURE_COMPLETED)
                elif kind == "pdf_generated":
                    self.audio.notify(SoundEvent.PDF_GENERATED)
                elif kind == "failed":
                    self.audio.notify(SoundEvent.CAPTURE_FAILED)
                elif kind == "done":
                    finished = event[1]
            except tk.TclError:
                LOGGER.exception("Could not update the progress display")
        if finished is not None:
            self.job = None
            self._sync_tab_lock()
            if self._closing:
                self._destroy()
                return
            self._show_result(finished)
            return
        self.root.after(POLL_MS, self._poll_job)

    def _on_resume(self) -> None:
        job = self.job
        if job is None:
            return
        self._set_run_state(
            "running", int(float(self.progress.cget("value"))), job.request.total_pages
        )
        self.audio.notify(SoundEvent.CAPTURE_RESUMED)
        self.hide_window()
        self.root.after(MINIMIZE_SETTLE_MS, job.resume)

    def _on_stop(self) -> None:
        job = self.job
        if job is None:
            return
        job.cancel()
        if not job.is_alive():  # stopped before the worker thread began
            self.job = None
            self._sync_tab_lock()
            self.select_tab("capture")
            bring_to_front(self.root)
            self.show_view("setup")
            return
        self._set_run_state(
            "stopping", int(float(self.progress.cget("value"))), job.request.total_pages
        )  # fmt: skip

    def hide_window(self) -> None:
        """Get the window out of the way: into the tray when that is switched on, otherwise
        minimized to the taskbar."""
        if self.tray_service.enabled() and self.tray_service.hide_to_tray():
            return
        self.root.iconify()

    def _on_window_close(self) -> None:
        """The window's close button. With "Minimize to the system tray" switched on it hides
        the window in the tray (Quit in the tray menu ends the program); otherwise it quits.
        The minimize button always minimizes to the taskbar."""
        busy = self.job is not None and self.job.is_alive()
        if not busy and self.tray_service.enabled() and self.tray_service.hide_to_tray():
            return
        self._on_close()

    def _on_close(self) -> None:
        if self.job is not None and self.job.is_alive():
            self._closing = True
            self.job.cancel()
            return
        self._closing = True
        self._destroy()

    def _destroy(self) -> None:
        self.shortcuts.stop()
        self.tray_service.stop()
        self.fader.stop()
        self.audio.shutdown()
        try:
            self.root.destroy()
        except tk.TclError:
            pass  # a child window was already closing

    # ------------------------------------------------------------- result view

    def _build_result_view(self) -> None:
        s = self.scale
        view = self._frame(self.container, bg="bg")
        self.views["result"] = view
        holder = self._frame(view, bg="bg")
        holder.place(relx=0.5, rely=0.44, anchor="center")
        self.result_title = self._label(holder, "", bg="bg", font=self.fonts.big)
        self.result_title.pack()
        self.result_lines = self._label(
            holder, "", role="muted", bg="bg", justify="center", wraplength=int(560 * s)
        )  # fmt: skip
        self.result_lines.configure(anchor="center")
        self.result_lines.pack(pady=(int(8 * s), int(16 * s)))
        self.result_path_var = tk.StringVar()
        self.result_path = ttk.Entry(
            holder, textvariable=self.result_path_var, state="readonly", style="Field.TEntry",
            font=self.fonts.small, width=64, justify="center",
        )  # fmt: skip
        self.result_path.pack(pady=(0, int(22 * s)))
        self.result_row = self._frame(holder, bg="bg")
        self.result_row.pack()
        self.result_button = self._button(
            self.result_row, tr(
                "New capture"
            ), self._on_new_capture, kind="primary", parent_bg="bg",  # fmt: skip
            height=42, min_width=170, bold=True,
        )  # fmt: skip
        self.result_button.pack(side="right")
        self.open_folder_button = self._button(
            self.result_row, tr("Open folder"), self._on_open_result_folder, parent_bg="bg",
            height=42, min_width=130,
        )  # fmt: skip
        self.resume_result_button = self._button(
            self.result_row, tr("Resume…"), self._on_resume_from_result, kind="primary",
            parent_bg="bg", height=42, min_width=130, bold=True,
        )  # fmt: skip
        self._result_folder = ""

    def _show_result(self, result: CaptureResult) -> None:
        self.select_tab("capture")  # the result (or the new-capture screen) is on this tab
        lines: list[str] = []
        if result.captured == 0:
            title = tr("Capture failed") if result.error else tr("Nothing captured")
            lines.append(result.error or tr("No images were captured."))
        else:
            title = tr("Capture stopped") if result.cancelled else tr("Capture complete")
            if result.error:
                title = tr("Capture stopped early")
                lines.append(result.error)
            lines.append(tr(
                "{count} of {total} pages captured.", count=result.captured, total=result.total
            ))
            if result.watermarked_pages:
                shown = ", ".join(str(page) for page in result.watermarked_pages[:6])
                more = "…" if len(result.watermarked_pages) > 6 else ""
                lines.append(
                    tr("Watermark added to PDF page(s) {shown}{more}", shown=shown, more=more)
                )  # fmt: skip
            lines.extend(result.notes)
            if result.pdf_path:
                lines.append(tr("PDF created: {name}", name=os.path.basename(result.pdf_path)))
            if result.pdf_failed:
                lines.append(tr("The PDF could not be created. Your screenshots were kept."))
            if result.images_deleted:
                lines.append(
                    tr("Screenshots deleted.")
                    if not result.pdf_path
                    else tr("Screenshots deleted; the PDF was kept.")
                )
            elif result.delete_failed:
                lines.append(tr("Some screenshots could not be deleted."))
            elif not result.pdf_failed:
                lines.append(tr("Screenshots kept."))
        if result.resumable and result.captured:
            lines.append(tr("You can resume this capture later from Sessions."))
        if result.stop_reason == "esc":
            lines.append(tr("Stopped with the Esc key."))
        elif result.stop_reason == "corner":
            lines.append(tr("Stopped because the mouse was moved to a screen corner."))
        self.result_title.configure(text=title)
        self.result_lines.configure(text="\n".join(lines))
        self.refresh_sessions_badge()
        folder = result.output_folder
        self.result_path_var.set(folder)
        if folder:
            self.result_path.pack(pady=(0, int(22 * self.scale)), before=self.result_row)
        else:
            self.result_path.pack_forget()
        self._result_folder = folder
        self._result_record = (
            self.sessions.load(result.session_id)
            if result.resumable and result.session_id
            else None
        )
        self.open_folder_button.pack_forget()
        self.resume_result_button.pack_forget()
        self.result_button.set_kind("secondary" if self._result_record else "primary")
        pad = int(10 * self.scale)
        if folder:
            self.open_folder_button.pack(side="right", padx=(0, pad))
        if self._result_record is not None:
            self.resume_result_button.pack(side="right", padx=(0, pad))
        # This window comes forward first; the folder opens a moment later, on top of it.
        if self.after_finish == "new" and not result.error and self._result_record is None:
            self._go_to_new_capture(title, lines)
        else:
            self.show_view("result")
        self._announce_finish(title, lines)
        options = self.capture_ocr
        if options and result.captured and not result.error and not result.cancelled:
            self.root.after(OPEN_FOLDER_DELAY_MS, lambda: read_capture(self, result, options))
        if folder and self.prefs.get("open_output_folder", False):
            self.root.after(OPEN_FOLDER_DELAY_MS, lambda: open_folder(folder))

    def _announce_finish(self, title: str, lines: list[str]) -> None:
        """Tell the person the capture is over: the window comes back, or (when that is
        switched off) a small notice appears and the window stays where it is."""
        if self.finish_bring_back:
            bring_to_front(self.root)
            return
        NoticeWindow(
            self, title, "\n".join(line for line in lines[:4] if line), "OK",
            second=(tr("Show window"), self.tray_service.restore),
        )  # fmt: skip

    # ------------------------------------------------------------- export and import

    def export_settings(self, parent: tk.Misc | None = None) -> None:
        """Save the settings, custom profiles and shortcuts to a file the person chooses."""
        path = filedialog.asksaveasfilename(
            parent=parent or self.root, title="Export settings",
            defaultextension=".json", initialfile="BookScreenshot-settings.json",
            filetypes=[(tr("BookScreenshot settings"), "*.json")],
        )  # fmt: skip
        if not path:
            return
        try:
            settings_transfer.write_export(
                path, settings_transfer.build_export(legacy.CONFIG, display_version())
            )
        except OSError as exc:
            self._say("Export settings", tr('The file could not be written: {exc}', exc=exc))
            return
        self._say("Export settings", tr('Your settings were saved in:\n{path}', path=path))

    def import_settings(self, parent: tk.Misc | None = None) -> None:
        """Load settings from a file, after asking; the program restarts to use them."""
        if self.job is not None and self.job.is_alive():
            return
        path = filedialog.askopenfilename(
            parent=parent or self.root, title="Import settings",
            filetypes=[(tr("BookScreenshot settings"), "*.json"), (tr("All files"), "*.*")],
        )  # fmt: skip
        if not path:
            return
        data, problem = settings_transfer.read_import(path)
        if data is None:
            self._say("Import settings", problem)
            return
        what = ", ".join(settings_transfer.describe(data))
        Dialog(
            self, "Import settings",
            tr(
                'This replaces your current {what} with the ones in the '
                'file. A copy of the current ones is kept first. '
                'BookScreenshot restarts to use the new settings.'
            , what=what),
            [("Cancel", "no", "secondary"), ("Import and restart", "go", "primary")],
            default="no", cancel="no", heading="Import settings?",
            on_result=lambda key: self._finish_import(data) if key == "go" else None,
        )  # fmt: skip

    def _finish_import(self, data: dict[str, Any]) -> None:
        try:
            settings_transfer.apply_import(legacy.CONFIG, data)
        except OSError as exc:
            self._say("Import settings", tr('The settings could not be saved: {exc}', exc=exc))
            return
        self.restart()

    def restart(self) -> None:
        """Start the program again and close this one (nothing is written on the way out)."""
        try:
            subprocess.Popen(
                settings_transfer.restart_command(), close_fds=True,
                env=settings_transfer.restart_environment(),
            )  # fmt: skip
        except OSError as exc:
            self._say(
                "Restart", tr(
                        'BookScreenshot could not restart itself ({exc}). Please '
                        'open it again.'
                    , exc=exc
                )  # fmt: skip
            )
        self._closing = True
        self._destroy()

    def _go_to_new_capture(self, title: str, lines: list[str]) -> None:
        """Skip the result screen: back to the setup screen, with a one-line summary."""
        self._on_new_capture()
        summary = " · ".join(line for line in lines[:3] if line)
        self._footer_note = f"{title}. {summary}" if summary else title
        self._update_footer()

    def _on_resume_from_result(self) -> None:
        if self._result_record is not None:
            self.resume_session(self._result_record)

    def _on_open_result_folder(self) -> None:
        if self._result_folder:
            open_folder(self._result_folder)

    def _on_new_capture(self) -> None:
        self.name_var.set(self._default_session_name())
        self.pdf_var.set("")
        self._refresh_profiles(update_delay=False)
        self.show_view("setup")

    # ------------------------------------------------------------- settings & audio

    def set_audio_enabled(self, enabled: bool) -> None:
        self.audio_enabled = bool(enabled)
        self.prefs.set("audio_enabled", self.audio_enabled)
        self.sound_button.set_on(self.audio_enabled)
        settings = self.pages.get("settings")
        if settings is not None and settings.winfo_exists():
            settings.audio_switch.set(self.audio_enabled)
        if not self.audio_enabled:
            self.audio.stop()

    def is_prompt_hidden(self, prompt_id: str) -> bool:
        return prompt_id in self.hidden_prompts

    def set_prompt_hidden(self, prompt_id: str, hidden: bool) -> None:
        if hidden:
            self.hidden_prompts.add(prompt_id)
        else:
            self.hidden_prompts.discard(prompt_id)
        self.prefs.set("hidden_prompts", sorted(self.hidden_prompts))

    # ------------------------------------------------------------- sessions & watermarks

    def resume_session(self, record: SessionRecord, on_started: Any = None) -> None:
        if self.job is not None and self.job.is_alive():
            return
        images, problem = check_resumable(record)
        if not problem and not self._profile_fits(record.profile):
            problem = tr("The reader profile used by this capture doesn’t fit your current screen.")
        if problem:
            Dialog(
                self, "Can’t resume", problem, [("OK", "ok", "primary")], default="ok",
                cancel="ok", heading="This capture can’t be resumed",
            )  # fmt: skip
            return

        def chosen(start: int, total: int) -> None:
            request = request_from_session(record, start_page=start, total_pages=total)

            def go() -> None:
                if on_started:
                    on_started()
                self._launch_job(request, start_count=start - 1)

            problems = self._space_problems(request, max(0, total - (start - 1)), total)
            if problems:
                space_prompt.ask(self, problems, "capture", go)
            else:
                go()

        ResumeDialog(self, record, images, chosen)

    def confirm_remove_session(self, record: SessionRecord, on_removed: Any = None) -> None:
        def answered(key: str) -> None:
            if key == "remove":
                self.sessions.delete(record.id)
                self.refresh_sessions_badge()
                if on_removed:
                    on_removed()

        Dialog(
            self, "Remove session",
            tr(
                '“{name}” will no longer be offered for resuming. Its '
                '{captured} screenshots are not deleted.'
            , name=record.name, captured=record.captured),
            [("Cancel", "no", "secondary"), ("Remove", "remove", "primary")],
            default="no", cancel="no", heading="Remove this session?", on_result=answered,
        )  # fmt: skip

    def watermark_images_dir(self) -> str:
        return str(legacy.APP_PATHS.base / "watermarks" / "images")

    def set_watermark_last_style(self, style: dict[str, Any]) -> None:
        self.watermark_last_style = dict(style)
        self.prefs.set("watermark_last_style", self.watermark_last_style)

    def grab_screen(self) -> Image.Image:
        return legacy.pyautogui.screenshot()

    def _store_colors(self) -> None:
        self.prefs.set("colors", self.colors)

    def remember_color(self, color: str) -> None:
        recent = [c for c in self.colors["recent"] if c != color]
        self.colors["recent"] = ([color] + recent)[:10]
        self._store_colors()

    def save_color(self, color: str) -> None:
        if color not in self.colors["saved"]:
            self.colors["saved"] = (self.colors["saved"] + [color])[-20:]
            self._store_colors()

    def forget_color(self, color: str) -> None:
        self.colors["saved"] = [c for c in self.colors["saved"] if c != color]
        self._store_colors()

    def _save_watermark_prefs(self) -> None:
        self.prefs.set(
            "watermark",
            {
                "enabled": self.watermark_enabled,
                "rules": [wm.rule_to_dict(rule) for rule in self.watermark_rules],
            },
        )

    def _update_wm_summary(self) -> None:
        if not self.watermark_rules:
            text = tr("No watermarks set up yet.")
        else:
            names = [wm.describe_rule(rule) for rule in self.watermark_rules]
            text = "; ".join(names[:3]) + (
                "; " + tr("…and {count} more", count=len(names) - 3) if len(names) > 3 else ""
            )
        self.wm_summary.configure(text=text)

    def _on_wm_toggled(self, value: bool) -> None:
        if value and not self.watermark_rules:
            self.wm_switch.set(False)  # turns on after the first watermark is saved
            self.open_watermark_editor()
            return
        self.watermark_enabled = bool(value)
        self._save_watermark_prefs()

    def open_watermark_editor(self) -> None:
        self.select_tab("watermarks")

    def watermarks_changed(self, rules: list[wm.WatermarkRule]) -> None:
        """The watermark list was edited (in the tab or the screenshot editor): store it now.

        The tr("Watermark selected pages") switch turns on when the first watermark appears and
        off when the last one is removed; otherwise it stays as the person set it."""
        had_rules = bool(self.watermark_rules)
        self.watermark_rules = rules
        if not rules:
            self.watermark_enabled = False
        elif not had_rules:
            self.watermark_enabled = True
        self.wm_switch.set(self.watermark_enabled)
        self._save_watermark_prefs()
        self._update_wm_summary()

    # ------------------------------------------------------------- display + preferences

    def _check_display(self) -> None:
        """Notice a changed screen resolution or orientation without restarting the app."""
        if self._closing or self._last_screen is None:
            return
        try:
            current = self._screen()
        except Exception:
            return
        if current != self._last_screen:
            self._apply_display_change(current)

    def _apply_display_change(self, current: tuple[int, int]) -> None:
        changed = current != self._last_screen
        self._last_screen = current
        if changed:
            self.snapshot = None  # a snapshot of the old screen no longer matches
        self._refresh_profiles(update_delay=False)
        self._footer_note = (
            tr(
                "Display changed to {width} × {height}. Profiles updated." if changed
                else "Display detected: {width} × {height}. Profiles updated.",
                width=current[0], height=current[1],
            )
        )
        self._update_footer()

    def redetect_display(self) -> None:
        self._apply_display_change(self._screen())

    def rotate_display(self) -> None:
        """Turn the main display between landscape and portrait, and go back unless the person
        confirms (so a screen that turns out unreadable never stays that way)."""
        if self.job is not None and self.job.is_alive():
            return
        before = displayrot.orientation()
        if before is None:
            self._say(
                "Rotate display", tr(
                    "Windows would not tell this program how the display is turned."
                )  # fmt: skip
            )
            return
        target = displayrot.next_orientation(before)
        error = displayrot.rotate(target)
        if error:
            self._say("Rotate display", error)
            return
        self.root.after(ROTATE_SETTLE_MS, self.redetect_display)

        def answered(key: str) -> None:
            if key == "keep":
                problem = displayrot.rotate(target, persist=True)
                if problem:
                    self._say("Rotate display", problem)
            else:
                displayrot.rotate(before)
            self.root.after(ROTATE_SETTLE_MS, self.redetect_display)

        RotateConfirm(
            self, displayrot.describe(target), displayrot.describe(before),
            ROTATE_REVERT_SECONDS, answered,
        )  # fmt: skip

    def _say(self, heading: str, message: str) -> None:
        """A short message with an OK button."""
        Dialog(self, heading, message, [("OK", "ok", "primary")], heading=heading)

    def set_after_finish(self, value: str) -> None:
        self.after_finish = value if value in ("result", "new") else "result"
        self.prefs.set("after_finish", self.after_finish)

    def effective_turn_key(self) -> str:
        """The arrow key that turns pages, or "" when pages are turned by clicking."""
        return self.turn_key if self.turn_mode == "key" else ""

    def set_turn_mode(self, value: str) -> None:
        self.turn_mode = "key" if value == "key" else "click"
        self.prefs.set("turn_mode", self.turn_mode)

    def set_turn_key(self, value: str) -> None:
        if value in TURN_KEYS:
            self.turn_key = value
            self.prefs.set("turn_key", value)

    def set_finish_bring_back(self, value: bool) -> None:
        self.finish_bring_back = bool(value)
        self.prefs.set("finish_bring_back", self.finish_bring_back)

    def set_keep_awake(self, value: bool) -> None:
        self.keep_awake = bool(value)
        self.prefs.set("keep_awake", self.keep_awake)

    def set_corner_stop(self, value: bool) -> None:
        self.corner_stop = bool(value)
        self.prefs.set("corner_stop", self.corner_stop)

    def pick_folder(self, kind: str) -> None:
        """The folder buttons beside the capture name and the PDF name."""
        if kind == "captures":
            title, current = tr("Choose where the screenshots go"), self.captures_dir
            current = current or self.default_captures_dir()
        else:
            title, current = tr("Choose where the PDF goes"), self.pdf_dir
            current = current or self.captures_dir or self.default_captures_dir()
        chosen = filedialog.askdirectory(
            parent=self.root, title=title, initialdir=current, mustexist=False
        )
        if chosen:
            self.set_folder(kind, os.path.normpath(chosen))

    def set_folder(self, kind: str, path: str) -> None:
        """kind is "captures" or "pdf"; an empty path restores the default."""
        if kind == "captures":
            self.captures_dir = path
            self.prefs.set("captures_dir", path)
        else:
            self.pdf_dir = path
            self.prefs.set("pdf_dir", path)
        self._update_saved_label()

    def clear_audio_cache(self) -> tuple[int, int]:
        return self.audio.clear_cache()

    def other_temp_size(self) -> int:
        from ..audio.backend import directory_size

        return directory_size(legacy.APP_PATHS.modules / ".staging")

    def clear_other_temp(self) -> tuple[int, int]:
        from ..audio.backend import clear_directory

        staging = legacy.APP_PATHS.modules / ".staging"
        result = clear_directory(staging)
        try:
            staging.rmdir()
        except OSError:
            pass
        return result

    def set_audio_master(self, value: int, persist: bool = True) -> None:
        self.audio_settings.master_volume = int(value)
        if persist:
            self.prefs.set("audio_settings", self.audio_settings.to_dict())

    def set_audio_event(
        self, event: SoundEvent, enabled: bool | None = None, volume: int | None = None,
        use_custom: bool | None = None, persist: bool = True,
    ) -> None:  # fmt: skip
        item = self.audio_settings.event(event)
        if use_custom is not None:
            item.use_custom = bool(use_custom)
        if enabled is not None:
            item.enabled = bool(enabled)
        if volume is not None:
            item.volume = int(volume)
        if persist:
            self.prefs.set("audio_settings", self.audio_settings.to_dict())


def run() -> None:
    state = None
    while True:
        app = App(state)
        app.run()
        state = app.reload_state
        if state is None:
            return
