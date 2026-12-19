"""Manage the profile list: hide profiles, delete them, and bring default ones back."""

from __future__ import annotations

import tkinter as tk
from typing import TYPE_CHECKING

from ..i18n import mirror, shown_name, tr
from .inputs import profile_key
from .widgets import PillButton, ScrollFrame, Switch, bring_to_front, set_dark_titlebar

if TYPE_CHECKING:  # pragma: no cover
    from .app import App


class ProfilesDialog(tk.Toplevel):
    def __init__(self, app: App):
        super().__init__(app.root)
        self.app = app
        s = app.scale
        self.title("Manage profiles")
        self.transient(app.root)
        self.configure(bg=app.themer.p["bg"])
        app.themer.track(self, bg="bg")
        width = min(int(600 * s), self.winfo_screenwidth() - 60)
        height = min(int(520 * s), self.winfo_screenheight() - 110)
        self.minsize(min(int(480 * s), width), min(int(320 * s), height))
        x = app.root.winfo_rootx() + max(0, (app.root.winfo_width() - width) // 2)
        self.geometry(f"{width}x{height}+{x}+{max(0, app.root.winfo_rooty() + int(30 * s))}")

        app._label(self, tr("Manage profiles"), bg="bg", font=app.fonts.heading).pack(
            anchor="w", padx=int(24 * s), pady=(int(18 * s), 0)
        )
        app._label(
            self,
            tr(
                'Turn a profile off to hide it from the list. Delete removes '
                'it: a custom profile is '
            "gone for good, a default profile can be brought back with the button below."),
            role="muted", bg="bg", font=app.fonts.small, justify="left",
            wraplength=int(520 * s),
        ).pack(anchor="w", padx=int(24 * s), pady=(int(4 * s), int(10 * s)))
        self.footer = app._frame(self, bg="bg")
        self.footer.pack(side="bottom", fill="x", padx=int(24 * s), pady=int(14 * s))
        self.scroller = ScrollFrame(self, app.themer)
        self.scroller.pack(fill="both", expand=True, padx=(int(24 * s), int(14 * s)))
        self.refresh()
        set_dark_titlebar(self, app.is_dark)
        self.bind("<Escape>", lambda _e: self.destroy())

    def refresh(self) -> None:
        app, s = self.app, self.app.scale
        for child in self.scroller.inner.winfo_children():
            child.destroy()
        for child in self.footer.winfo_children():
            child.destroy()
        entries = app.all_entries()
        if not entries:
            app._label(
                self.scroller.inner, tr("No profiles for this display."), role="muted", bg="bg"
            ).pack(anchor="w", pady=int(20 * s))
        for kind, profile in entries:
            name = str(profile.get("name", tr("Unnamed")))
            key = profile_key(kind, name)
            row = app._frame(self.scroller.inner, bg="bg")
            row.pack(fill="x", pady=(0, int(8 * s)), padx=(0, int(10 * s)))
            Switch(
                row, app.themer, s, key not in app.hidden_profiles,
                lambda value, k=key: self._set_visible(k, value), parent_bg="bg",
            ).pack(side="left", padx=(0, int(12 * s)))
            text = shown_name(name)
            if kind == "custom":
                text = f"{text}   ·   {tr('custom')}"
            app._label(row, text, bg="bg", font=app.fonts.base).pack(side="left")
            PillButton(
                row, app.themer, s, tr("Delete"),
                lambda k=kind, p=profile: self._delete(k, p),
                font=app.fonts.base, height=30, parent_bg="bg",
            ).pack(side="right")
        count = len(app.removed_profiles)
        restore = PillButton(
            self.footer, app.themer, s,
            tr(
                'Restore deleted defaults ({count})'
            , count=count) if count else tr("Restore deleted defaults"),
            self._restore, font=app.fonts.base, height=34, parent_bg="bg",
        )
        restore.pack(side="left")
        restore.set_enabled(bool(count))
        PillButton(
            self.footer, app.themer, s, tr("Done"), self.destroy, kind="primary",
            font=app.fonts.bold, height=34, min_width=84, parent_bg="bg",
        ).pack(side="right")
        mirror(self)

    def _set_visible(self, key: str, visible: bool) -> None:
        self.app.set_profile_hidden(key, not visible)

    def _delete(self, kind: str, profile: dict) -> None:
        self.app.confirm_delete_profile(kind, profile, on_done=self.refresh)

    def _restore(self) -> None:
        self.app.restore_removed_profiles()
        self.refresh()


def open_profiles(app: App) -> ProfilesDialog:
    dialog = ProfilesDialog(app)
    bring_to_front(dialog)
    return dialog
