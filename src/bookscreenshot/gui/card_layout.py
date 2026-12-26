"""Moving and hiding the cards of a tab.

A card takes part when it has a `key`. It moves up and down among the cards of its own column.
Hiding only takes it out of the window: what it controls keeps its value and keeps working.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..i18n import is_rtl, mirror, tr
from .my_tab import NOT_MOVABLE
from .widgets import PillButton

if TYPE_CHECKING:  # pragma: no cover
    from .app import App

PREF = "card_layout"
ITEMS = "items"  # in the saved layout: hidden single items and their order, in any card
ALWAYS_SHOWN = {("settings", "tabs")}  # holds the way back

TITLES = {
    "mine": {},
    "watermarks": {"page": "Watermarks"},
    "images": {"page": "Images → PDF"},
    "ocr": {"page": "OCR"},
    "sessions": {"page": "Sessions"},
    "capture": {"profile": "Reader profile", "capture": "Capture", "preview": "Capture area",
                "output": "Output"},
    "screenshot": {"modes": "Screenshot", "options": "Options", "after": "Afterward"},
    "settings": {"tabs": "Tabs", "appearance": "Appearance", "capture": "Capture",
                 "window": "Window", "shortcuts": "Shortcuts", "backup": "Backup",
                 "sounds": "Sounds", "temporary": "Temporary files", "about": "About"},
}  # fmt: skip


def _cards(widget):
    for child in widget.winfo_children():
        if getattr(child, "layout_key", None):
            yield child
        else:
            yield from _cards(child)


class ArrowButton(PillButton):
    """A square button with an arrow drawn on it (not every font has ▲ and ▼)."""

    def __init__(self, master, themer, scale, way: str, command, parent_bg="bg", height=26):
        self.way = way  # "up", "down", "left" or "right"
        super().__init__(master, themer, scale, "", command, parent_bg=parent_bg,
                         height=height, min_width=int(30 * scale))  # fmt: skip

    def _draw(self) -> None:
        super()._draw()
        width, height = self.winfo_width(), self.winfo_height()
        if width < 4 or height < 4:
            return
        _fill, color = self._colors()
        u, cx, cy = height * 0.18, width / 2, height / 2
        d = -u if self.way in ("up", "left") else u
        points = [(-u * 1.3, -d / 2), (u * 1.3, -d / 2), (0, d)]
        if self.way in ("left", "right"):
            points = [(y, x) for x, y in points]
        self.create_polygon(*[v for x, y in points for v in (cx + x, cy + y)],
                            fill=color, outline=color)  # fmt: skip


class CardLayout:
    def __init__(self, app: App, tab: str, root):
        self.app, self.tab, self.editing = app, tab, False
        self.root = root
        self.strips: list = []
        app.free.dock_cards()  # their places are read as built
        self.columns: list[tuple[list, list]] = []  # (cards as built, their spacing by position)
        by_parent: dict = {}
        for card in _cards(root):
            by_parent.setdefault(getattr(card, "home", card.master), []).append(card)
        for cards in by_parent.values():
            places = [{k: card.pack_info()[k] for k in ("fill", "padx", "pady")} for card in cards]
            self.columns.append((cards, places))
        self.items = [
            item for item in app.items.values()
            if not item.moved and str(item.slot).startswith(f"{root}.")
        ]  # fmt: skip
        self.groups = self._item_groups()  # (items as built, their places)
        changed = {*self.hidden_items(), *self.item_order()}
        if self._saved() or any(item.name in changed for item in self.items):
            self.apply()
        app.root.after_idle(app.free.restore_cards)

    def _item_groups(self) -> list[tuple[list, list]]:
        """Items that can trade places: the ones built side by side in the same frame."""
        found: dict = {}
        for item in self.items:
            key = (str(item.slot.master), item.slot.winfo_manager(), item.family)
            found.setdefault(key, []).append(item)
        groups = []
        for (_master, manager, _family), items in found.items():
            if manager == "grid":  # in reading order: from the right in a mirrored window
                items.sort(key=lambda i: int(i.slot.grid_info()["column"]), reverse=is_rtl())
                keys = ("row", "column", "sticky", "padx", "pady")
                places = [({k: i.slot.grid_info()[k] for k in keys}, i.top) for i in items]
            else:
                order = items[0].slot.master.pack_slaves()
                items.sort(key=lambda i: order.index(i.slot))
                places = [(None, i.top) for i in items]
            groups.append((items, places))
        return groups

    def _arrange_items(self) -> None:
        for items, places in self.groups:
            ordered = self._ordered_items(items)
            master = items[0].slot.master
            if places[0][0] is None:  # packed: fill the group's places, leave the rest alone
                slots = [i.slot for i in items]
                where = [n for n, w in enumerate(master.pack_slaves()) if w in slots]
                for index, item in zip(where, ordered):
                    there = master.pack_slaves()[index]
                    if there is not item.slot:
                        item.slot.pack_configure(before=there)
            for position, (item, (grid, top)) in enumerate(zip(ordered, places)):
                if grid is not None:
                    item.slot.grid_configure(**grid)
                item.top = top  # the spacing belongs to the place, not to the item
                item.sideways = grid is not None
                item.position, item.count = position, len(ordered)

    def _ordered_items(self, items: list) -> list:
        # `items` is in the built order, which unsaved ones keep
        order = self.item_order()
        return sorted(
            items,
            key=lambda i: order.index(i.name) if i.name in order else len(order),
        )  # fmt: skip

    def item_order(self) -> list[str]:
        return list((self.app.prefs.get(PREF, {}) or {}).get(ITEMS, {}).get("order", []))

    def move_item(self, name: str, step: int) -> None:
        for items, _places in self.groups:
            names = [i.name for i in self._ordered_items(items)]
            if name not in names:
                continue
            here = names.index(name)
            there = min(max(here + step, 0), len(names) - 1)
            names[here], names[there] = names[there], names[here]
            rest = [n for n in self.item_order() if n not in names]
            self._save_items(order=rest + names)
            self.apply()

    def _saved(self) -> dict:
        return (self.app.prefs.get(PREF, {}) or {}).get(self.tab, {})

    def _save(self, value: dict) -> None:
        layouts = dict(self.app.prefs.get(PREF, {}) or {})
        layouts[self.tab] = value
        if not value:
            del layouts[self.tab]
        self.app.prefs.set(PREF, layouts)

    def hidden(self) -> set[str]:
        return {k for k in self._saved().get("hidden", []) if (self.tab, k) not in ALWAYS_SHOWN}

    def hidden_items(self) -> set[str]:
        return set((self.app.prefs.get(PREF, {}) or {}).get(ITEMS, {}).get("hidden", []))

    def _save_items(self, **changes: list[str]) -> None:
        layouts = dict(self.app.prefs.get(PREF, {}) or {})
        value = {**layouts.get(ITEMS, {}), **changes}
        layouts[ITEMS] = {k: v for k, v in value.items() if v}
        if not layouts[ITEMS]:
            del layouts[ITEMS]
        self.app.prefs.set(PREF, layouts)

    def toggle_item(self, name: str) -> None:
        self._save_items(hidden=sorted(self.hidden_items() ^ {name}))
        self.apply()

    def ordered(self, cards: list) -> list:
        order = self._saved().get("order", [])
        return sorted(
            cards,
            key=lambda c: order.index(c.layout_key) if c.layout_key in order else len(order),
        )  # fmt: skip

    def apply(self) -> None:
        for strip in self.strips:
            strip.destroy()
        self.strips = []
        hidden = self.hidden()
        self.app.free.dock_cards()  # arranged at home first; dragged ones go back out after
        for cards, places in self.columns:
            for card in cards:
                card.pack_forget()
            ordered = self.ordered(cards)
            for position, card in enumerate(ordered):
                if self.editing:
                    self._strip(card, position, len(ordered), card.layout_key in hidden)
                if card.layout_key not in hidden:
                    card.pack(**places[position])
        self._arrange_items()
        for item in self.items:
            item.apply(self)
        self.app.root.after_idle(self.app.free.restore_cards)
        if self.editing:
            self.app.lock_for_editing()  # also what was just put back

    def _strip(self, card, position: int, count: int, hidden: bool) -> None:
        app = self.app
        strip = app._frame(getattr(card, "home", card.master), bg="bg")
        strip.is_control = True  # it works while everything else is locked
        strip.pack(fill="x", pady=(int(6 * app.scale), 2))
        mine = self.tab == "mine"  # where the keys are full names already
        name = card.layout_key if mine else f"{self.tab}.{card.layout_key}"
        if name in app.items:
            title = app.items[name].title
        else:
            source, key = name.split(".", 1)
            title = tr(TITLES[source][key])
        app._label(strip, title, role="muted" if hidden else "text",
                   bg="bg", font=app.fonts.small).pack(side="left")  # fmt: skip

        def place(button, enabled=True):
            button.pack(side="right", padx=2)
            if not enabled:
                button.set_enabled(False)

        if (self.tab, card.layout_key) not in ALWAYS_SHOWN:
            place(PillButton(strip, app.themer, app.scale, tr("Show") if hidden else tr("Hide"),
                             lambda: self.toggle(card.layout_key), font=app.fonts.small,
                             parent_bg="bg", height=26))  # fmt: skip
        place(ArrowButton(strip, app.themer, app.scale, "down", lambda: self.move(card, 1)),
              position < count - 1)  # fmt: skip
        place(ArrowButton(strip, app.themer, app.scale, "up", lambda: self.move(card, -1)),
              position > 0)  # fmt: skip
        if name not in NOT_MOVABLE:
            place(PillButton(strip, app.themer, app.scale,
                             tr("Send back") if mine else tr("To My tab"),
                             lambda: app.move_card(self.tab, name), font=app.fonts.small,
                             parent_bg="bg", height=26))  # fmt: skip
        mirror(strip)
        self.strips.append(strip)

    def toggle(self, key: str) -> None:
        self._save({**self._saved(), "hidden": sorted(self.hidden() ^ {key})})
        self.apply()

    def move(self, card, step: int) -> None:
        order = [c.layout_key for cards, _p in self.columns for c in self.ordered(cards)]
        for cards, _places in self.columns:
            if card in cards:
                column = self.ordered(cards)
                here = column.index(card)
                other = column[min(max(here + step, 0), len(column) - 1)]
        a, b = order.index(card.layout_key), order.index(other.layout_key)
        order[a], order[b] = order[b], order[a]
        self._save({**self._saved(), "order": order})
        self.apply()

    def reset(self) -> None:
        self.app.free.reset(str(self.root))
        self._save({})
        here = {item.name for item in self.items}
        self._save_items(
            hidden=sorted(self.hidden_items() - here),
            order=[n for n in self.item_order() if n not in here],
        )
        self.apply()

    def set_editing(self, editing: bool) -> None:
        self.editing = editing
        self.app.root.after_idle(self.app.free.refresh)  # moved pieces stay put
        self.apply()
