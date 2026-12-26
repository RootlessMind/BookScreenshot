"""Single items inside cards (one switch, one folder box): hiding and moving them.

An item is a slot that stays where it was built, with the item's own widgets in `body` inside
it. Hiding takes `body` out of the slot, so the order of everything around it cannot change.
An item moved to My tab is built there, in a small card of its own.
"""

from __future__ import annotations

import tkinter as tk
from typing import TYPE_CHECKING

from ..i18n import is_rtl, mirror, tr
from .card_layout import TITLES, ArrowButton
from .widgets import PillButton

if TYPE_CHECKING:  # pragma: no cover
    from .app import App


TAB_TITLES = {"capture": "Capture", "screenshot": "Screenshot", "settings": "Settings"}


class Item:
    def __init__(self, app: App, name: str, title: str, slot: tk.Frame, moved: bool, narrow: bool):
        self.app, self.name, self.title, self.slot = app, name, title, slot
        self.moved, self.narrow = moved, narrow
        self.body = app._frame(slot)
        self.top = 0
        self.family = ""  # only items of one family trade places
        self.layout = None
        self.position, self.count, self.sideways = 0, 1, False
        self.hidden = self.editing = False
        self.note = ""  # why it cannot be used now, or empty
        self.strip: tk.Frame | None = None
        self.note_label: tk.Label | None = None

    def set_note(self, note: str) -> None:
        """Take the item out of use (with a reason), or put it back with an empty `note`."""
        self.note = note
        self.apply()

    def apply(self, layout=None) -> None:
        if layout is not None:
            self.layout = layout
            self.editing = layout.editing
            self.hidden = not self.moved and self.name in layout.hidden_items()
        for widget in (self.strip, self.note_label):
            if widget is not None:
                widget.destroy()
        self.strip = self.note_label = None
        self.body.pack_forget()
        if self.editing and not self.moved:  # a moved item has the strip of its card
            self._strip()
        if not self.hidden and not self.note:
            self.body.pack(fill="x", pady=(self.top, 0))
        elif not self.hidden and self.moved:  # an empty card would look broken
            self.note_label = self.app._label(
                self.slot, self.note, role="muted", font=self.app.fonts.small
            )
            self.note_label.pack()  # centred: the same before and after mirroring
        elif self.strip is None:
            # a frame keeps its last size when its last child goes, unless it is told
            self.slot.configure(width=1, height=1)

    def _strip(self) -> None:
        app = self.app
        self.strip = strip = app._frame(self.slot)
        strip.is_control = True
        strip.pack(fill="x", pady=(int(8 * app.scale), 2))
        buttons = app._frame(strip)
        if self.narrow:  # the name above the buttons
            buttons.pack(side="bottom", fill="x")
        else:
            buttons.pack(side="right")
        app._label(
            strip, self.title, role="muted" if self.hidden else "accent", font=app.fonts.small,
            justify="left", wraplength=int(self._title_room() * app.scale),
        ).pack(side="left")  # fmt: skip
        if self.count > 1:
            self._arrows(strip, buttons)
        here = "mine" if app.on_my_tab(self.slot) else self.name.split(".", 1)[0]
        for text, command in (
            (tr("To My tab"), lambda: app.move_card(here, self.name)),
            (tr("Show") if self.hidden else tr("Hide"), lambda: app.toggle_item(here, self.name)),
        ):
            PillButton(buttons, app.themer, app.scale, text, command, font=app.fonts.small,
                       height=24).pack(side="right", padx=2)  # fmt: skip
        mirror(strip)

    def _title_room(self) -> int:
        if self.narrow:
            return 165
        # arrows take room from the name in the half-width columns outside Settings
        return 150 if self.count > 1 and not self.name.startswith("settings.") else 230

    def _arrows(self, strip: tk.Frame, buttons: tk.Frame) -> None:
        """Move the item among its neighbours."""
        app = self.app
        if self.narrow:  # no room beside the other buttons
            row = app._frame(strip)
            row.pack(side="bottom", fill="x", pady=(0, 2), before=buttons)
        else:
            row = buttons
        back, forward = "up", "down"
        if self.sideways:  # "back" is towards the start of the line
            back, forward = ("right", "left") if is_rtl() else ("left", "right")
        for way, step, enabled in (
            (forward, 1, self.position < self.count - 1),
            (back, -1, self.position > 0),
        ):
            button = ArrowButton(
                row, app.themer, app.scale, way,
                lambda step=step: self.layout.move_item(self.name, step),
                parent_bg="surface", height=24,
            )  # fmt: skip
            button.pack(side="right", padx=2)
            if not enabled:
                button.set_enabled(False)


class CardItems:
    """Mixed into `App`."""

    items: dict[str, Item]

    def new_item(
        self, name: str, title: str, parent: tk.Misc, top: int = 0, grid: dict | None = None,
        narrow: bool = False,
    ) -> tk.Frame:  # fmt: skip
        """The frame to build the item `name` ("tab.card.item") into; `parent` is where it
        belongs, and `grid` places it there (else it is packed)."""
        tab, card_key, _item = name.split(".")
        moved = self.mine_body is not None and name in self.moved_cards()
        if moved:
            card = self.new_movable_card(self.mine_body, name, tab, pad=16, pad_y=11)
            self.pack_on_my_tab(card)
            self.moved_built.append((tab, card))
            source = f"{tr(TAB_TITLES[tab])}  ·  {tr(TITLES[tab][card_key])}"
            self._label(card.body, source, role="muted", font=self.fonts.small).pack(anchor="w")
            slot = self._frame(card.body)
            slot.pack(fill="x", pady=(int(4 * self.scale), 0))
        else:
            slot = self._frame(parent)
            if grid is None:
                slot.pack(fill="x")
            else:
                slot.grid(**grid)
        item = Item(self, name, title, slot, moved, narrow)
        item.top = 0 if moved else int(top * self.scale)
        if name in ("capture.output.name", "capture.output.pdf_name"):
            item.family = name  # each belongs to its half: screenshots or PDF
        elif name.startswith("settings.sounds.") and _item not in ("play", "volume"):
            item.family = "events"  # they stay under their "Each notification" heading
        elif name.startswith("settings.shortcuts.") and _item != "anywhere":
            item.family = "actions"  # the switch for all of them stays above
        item.apply()
        self.items[name] = item
        return item.body

    def on_my_tab(self, widget: tk.Misc) -> bool:
        host = self.tab_frames.get("mine")
        return host is not None and str(widget).startswith(f"{host}.")

    def toggle_item(self, tab: str, name: str) -> None:
        self.layouts[tab].toggle_item(name)
