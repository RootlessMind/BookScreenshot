"""Customize: drag single labels, boxes and buttons anywhere, into any card on the page.

Tk cannot give a widget a new parent, only lay it out inside its parent's descendants. So a movable
widget is a child of the *stage* (the scrolled content that holds all the cards) and is packed into
its usual frame with `in_=`. Once dragged, an empty spacer keeps its old room, and the widget is
`place`d in the body of the card it was dropped on.
"""

from __future__ import annotations

import tkinter as tk

from ..i18n import is_rtl, mirror_one
from .widgets import Card

PREF = "card_layout"
FREE = "free"  # in the saved layout: {key: [card, x from the start side, y]}, unscaled
SNAP = 4
GROW = 80  # how far below a card's end a piece can be dropped; the card grows to hold it
TAG = "FreeMove"
NUDGE = 48  # how far a piece dropped outside a card may be pushed to a free place
PACKING = ("side", "fill", "expand", "anchor", "padx", "pady")


def stage(frame: tk.Misc) -> tk.Misc:
    """The scrolled content around `frame`: the area its widgets can be dragged in."""
    widget = frame
    while widget.master is not None:
        if isinstance(widget.master, tk.Canvas) or getattr(widget, "is_stage", False):
            return widget
        widget = widget.master
    return frame  # not on a page: it can only move inside its own frame


def _cards(widget: tk.Misc):
    for child in widget.winfo_children():
        if isinstance(child, Card) and getattr(child, "layout_key", None):
            yield child
        yield from _cards(child)


def card_id(card: Card) -> str:
    key = card.layout_key
    return key if "." in key else f"{getattr(card, 'tab', '')}.{key}"


class _Window:
    """The whole page as a drop area, for the pieces that do not scroll with the cards."""

    layout_key = "window."

    def __init__(self, top: tk.Misc):
        self.body = top


def _loose(widget: tk.Misc) -> bool:
    """True for a piece that lives outside the scrolled cards, such as Start capture."""
    return not isinstance(widget.master.master, tk.Canvas)


def _shown(frame: tk.Misc, top: tk.Misc, ignore: tk.Misc | None = None) -> bool:
    """False if `frame` or something around it was taken out of the layout (hidden)."""
    while frame is not top and frame.master is not None:
        if frame is not ignore and not frame.winfo_manager():
            return False
        frame = frame.master
    return True


class FreeMove:
    def __init__(self, app):
        self.app = app
        self.widgets: dict[str, tk.Misc] = {}
        self.homes: dict[str, tk.Misc] = {}
        self.spacers: dict[str, tk.Frame] = {}
        self.at: dict[str, tuple] = {}  # key: (card or None for home, x, y) in pixels
        self.stretched: dict[str, tuple] = {}  # key: size of a piece that filled its room
        self.fillers: dict[str, tk.Frame] = {}  # what makes a card tall enough for its guests
        self.scrollers: dict[str, tk.Misc] = {}  # each page's scroll area: its bar can be dragged
        self._recolors = False
        self.editing = ""  # the page being customized (its widget path)
        self._drag: tuple | None = None
        self.cursors: dict[str, str] = {}
        root = app.root
        for event, handler in (
            ("<ButtonPress-1>", self._press),
            ("<B1-Motion>", self._motion),
            ("<ButtonRelease-1>", self._release),
        ):
            root.bind_class(TAG, event, handler)

    def mirror_inside(self, card: tk.Misc) -> None:
        """Mirror the pieces shown in `card`: they are not its children, so mirror() misses them."""
        for key, home in self.homes.items():
            if f"{home}.".startswith(f"{card}."):
                mirror_one(self.widgets[key])

    def add_card(self, card: Card) -> None:
        key = "card:" + card_id(card)
        if self.widgets.get(key) is card:
            return
        self.widgets[key], self.homes[key] = card, card.home
        self.spacers.pop(key, None)
        self.at.pop(key, None)
        card.bind("<Configure>", lambda _e: self._fit(key), add="+")
        self.app.root.after_idle(lambda: self._restore(key))

    def dock_cards(self) -> None:
        for key in [k for k in self.spacers if k.startswith("card:")]:
            self._dock(key)

    def restore_cards(self) -> None:
        for key in [k for k in self.widgets if k.startswith("card:")]:
            self._restore(key)
        self.refresh()

    def _dock(self, key: str) -> None:
        """Pack a dragged piece back where it was built."""
        spacer, widget = self.spacers.pop(key), self.widgets[key]
        self.at.pop(key, None)
        if not (spacer.winfo_exists() and widget.winfo_exists()):
            return
        info = spacer.pack_info()
        tk.Place.place_forget(widget)
        options = {k: info[k] for k in PACKING}
        tk.Pack.pack_configure(widget, in_=info["in"], before=spacer, **options)
        spacer.destroy()

    def add(self, key: str, widget: tk.Misc, home: tk.Misc, **pack) -> tk.Misc:
        """Pack `widget` (a child of `stage(home)`) in `home` and let it be dragged."""
        tk.Pack.pack_configure(widget, in_=home, **pack)
        tk.Misc.tkraise(widget)  # a Canvas has its own lift()
        self.widgets[key], self.homes[key] = widget, home
        self.spacers.pop(key, None)
        self.at.pop(key, None)
        widget.bind("<Configure>", lambda _e: self._fit(key), add="+")
        self.app.root.after_idle(lambda: self._restore(key))
        return widget

    # --- the saved positions ------------------------------------------------

    def saved(self) -> dict:
        return dict((self.app.prefs.get(PREF, {}) or {}).get(FREE, {}))

    def _save(self, values: dict) -> None:
        layouts = dict(self.app.prefs.get(PREF, {}) or {})
        layouts[FREE] = values
        if not values:
            del layouts[FREE]
        self.app.prefs.set(PREF, layouts)

    def _restore(self, key: str) -> None:
        entry = self.saved().get(key)
        widget = self.widgets.get(key)
        if not entry or widget is None or not widget.winfo_exists():
            return
        if key not in self.spacers and widget.winfo_manager() != "pack":
            return  # a hidden card
        scale = self.app.scale
        *card, x, y = entry
        x, y = round(x * scale), round(y * scale)
        if not card:  # an offset from home, as GUI93 saved it
            x, card = -x if is_rtl() else x, [None]
        self._detach(key)
        self.at[key] = (card[0], x, y)
        self._show(key)
        self._grow(widget.master)
        self._stack()

    # --- showing a piece ----------------------------------------------------

    def _detach(self, key: str) -> None:
        """Leave a spacer in the piece's old room, so that the piece can be placed."""
        if key in self.spacers:
            return
        widget = self.widgets[key]
        info = widget.pack_info()
        options = {k: info[k] for k in PACKING}
        spacer = tk.Frame(widget.master)
        self.app.themer.track(spacer, bg="bg" if key.startswith("card:") else "surface")
        spacer.pack(in_=info["in"], before=widget, **options)
        spacer.lower()
        tk.Pack.pack_forget(widget)
        self.spacers[key] = spacer
        self.at[key] = (None, 0, 0)
        if str(options["fill"]) == "both" and widget.winfo_height() > 1:
            self.stretched[key] = (widget.winfo_width(), widget.winfo_height())
        self._fit(key)
        for event in ("<Configure>", "<Map>", "<Unmap>"):  # follow what happens at home
            spacer.bind(event, lambda _e: self.app.root.after_idle(lambda: self._show(key)))
        self._show(key)

    def _fit(self, key: str) -> None:
        widget, spacer = self.widgets[key], self.spacers.get(key)
        if spacer is not None and widget.winfo_exists() and spacer.winfo_exists():
            width, height = self.stretched.get(
                key, (widget.winfo_reqwidth(), widget.winfo_reqheight())
            )
            spacer.configure(width=width, height=height)

    def _card(self, key: str, name: str | None) -> Card | None:
        """The card called `name` on the piece's page, if it is there and shown."""
        top = self.widgets[key].master
        if name == "window.":
            return _Window(top)
        for card in _cards(top):
            closed = name == "capture.output" and not getattr(self.app, "output_open", True)
            if card_id(card) == name and _shown(card, top) and not closed:
                return card
        return None

    def _show(self, key: str) -> None:
        widget, spacer = self.widgets[key], self.spacers.get(key)
        if spacer is None or not (widget.winfo_exists() and spacer.winfo_exists()):
            return
        name, x, y = self.at.get(key, (None, 0, 0))
        card = self._card(key, name)
        # hidden at home: hidden everywhere. Collapsing Output keeps what was taken out of it.
        away = card is not None and name != "capture.output"
        folded = getattr(self.app, "output_grid", None) if away else None
        if not _shown(self.homes[key], widget.master, folded):
            tk.Place.place_forget(widget)
            return
        if card is None and name:
            x = y = 0  # its card is gone or hidden: shown at home
        where = card.body if card else spacer
        width = ""
        if str(spacer.pack_info()["fill"]) in ("x", "both") and not _loose(widget):
            width = spacer.winfo_width() if spacer.winfo_width() > 1 else widget.winfo_reqwidth()
            if card and card.body.winfo_width() > 1:
                width = min(width, card.body.winfo_width())
        height = spacer.winfo_height() if key in self.stretched else ""
        if height == 1:
            height = self.stretched[key][1]
        mirrored = card is not None and is_rtl()
        tk.Place.place_configure(
            widget, in_=where, y=y, width=width, height=height, relx=1 if mirrored else 0,
            x=-x if mirrored else x, anchor="ne" if mirrored else "nw",
        )  # fmt: skip
        tk.Misc.tkraise(widget)
        if key.startswith("card:"):
            self._raise_pieces(widget)
        if ".footer." in key:
            self._recolor(key, "surface" if card and isinstance(card, Card) else "bg")

    def _recolor(self, key: str, background: str) -> None:
        """A footer piece takes the color of what it lies on."""
        widget = self.widgets[key]
        if hasattr(widget, "parent_bg"):
            widget.parent_bg = background
            widget.retheme()
        else:
            widget.configure(bg=self.app.themer.p[background])
        if not self._recolors:  # a theme change puts the first color back
            self._recolors = True
            self.app.themer.hook(lambda _p: self.app.root.after_idle(self.refresh))

    def _grow(self, top: tk.Misc) -> None:
        """Make every card on `top` tall enough for the pieces dropped on it."""
        top.update_idletasks()
        scroller = getattr(top.master, "master", None) if top.master is not None else None
        if scroller is not None and hasattr(scroller, "room"):
            bottom = max(
                (
                    y + self.widgets[k].winfo_reqheight()
                    for k, (where, _x, y) in self.at.items()
                    if where == "window." and self.widgets[k].winfo_exists()
                    and self.widgets[k].master is top and self.widgets[k].winfo_manager()
                ),
                default=0,
            )  # fmt: skip
            if bottom != scroller.room:
                scroller.room = bottom
                scroller._refresh()
        for card in _cards(top):
            name = card_id(card)
            bottom = max(
                (
                    y + self.widgets[key].winfo_reqheight()
                    for key, (where, _x, y) in self.at.items()
                    if where == name and self.widgets[key].winfo_manager() == "place"
                    and str(self.widgets[key].place_info()["in"]) == str(card.body)  # here now
                ),
                default=0,
            )  # fmt: skip
            filler = self.fillers.get(str(card))
            if filler is not None and not filler.winfo_exists():
                filler = None
            have = int(filler.cget("height")) if filler else 0
            need = bottom - (card.body.winfo_reqheight() - have)
            if need > 0:
                if filler is None:
                    filler = self.fillers[str(card)] = tk.Frame(card.body, width=1)
                    self.app.themer.track(filler, bg="surface")
                    filler.pack(anchor="w")
                    filler.lower()
                filler.configure(height=need)
            elif filler is not None:
                filler.destroy()
                del self.fillers[str(card)]
                card.body.configure(height=1)  # an emptied frame keeps its old size otherwise

    def _inside(self, widget: tk.Misc, card: tk.Misc) -> bool:
        manager = widget.winfo_manager()
        if manager not in ("pack", "place"):
            return False
        info = widget.pack_info() if manager == "pack" else widget.place_info()
        return f"{info['in']}.".startswith(f"{card}.")

    def _raise_pieces(self, card: tk.Misc) -> None:
        for key, widget in self.widgets.items():
            if not key.startswith("card:") and widget.winfo_exists():
                if self._inside(widget, card):
                    tk.Misc.tkraise(widget)

    def _stack(self) -> None:
        """A dragged card lies over the others, with its own pieces on it."""
        live = [(k, w) for k, w in self.widgets.items() if w.winfo_exists()]
        cards = [(k, w) for k, w in live if k.startswith("card:")]
        floating = [w for k, w in cards if k in self.spacers]
        if floating:
            for card in [w for _k, w in cards if w not in floating] + floating:
                tk.Misc.tkraise(card)
                self._raise_pieces(card)
        for key, widget in live:  # the top bar stays above the page
            if key.startswith("header.") and key in self.spacers:
                tk.Misc.tkraise(widget)

    def refresh(self) -> None:
        """Show the moved pieces again after a card was opened or closed."""
        for key in list(self.spacers):
            self._show(key)
        for top in {w.master for w in self.widgets.values() if w.winfo_exists()}:
            self._grow(top)
        self._stack()

    # --- customizing --------------------------------------------------------

    def add_scrollbar(self, scroller, name: str = "scrollbar") -> None:
        self.scrollers[name] = scroller
        scroller.set_bar((self.app.prefs.get(PREF, {}) or {}).get(name))

    def _save_scrollbar(self, name: str, where: float | None) -> None:
        layouts = dict(self.app.prefs.get(PREF, {}) or {})
        layouts.pop(name, None)
        if where is not None:
            layouts[name] = where
        self.app.prefs.set(PREF, layouts)

    def _bars(self, page: str) -> list[tuple[str, tk.Misc]]:
        return [
            (name, area) for name, area in self.scrollers.items()
            if area.winfo_exists() and str(area).startswith(page + ".")
        ]  # fmt: skip

    def _under(self, page: str) -> list[str]:
        """The pieces that live on one page, wherever they were built (maybe on My tab)."""
        return [
            key for key, home in self.homes.items()
            if home.winfo_exists() and self.widgets[key].winfo_exists()
            and (key.startswith("header.") or f"{home}.".startswith(page + "."))
        ]  # fmt: skip

    def has(self, page: str) -> bool:
        return bool(self._under(page))

    def set_editing(self, page: str) -> None:
        """Turn dragging on for the pieces of one page ("" turns it off)."""
        self.editing = page
        here = set(self._under(page)) if page else set()
        here_bars = [area for _name, area in self._bars(page)] if page else []
        for area in self.scrollers.values():
            if area.winfo_exists():
                self._tag(area.vbar, area in here_bars)
        for key, widget in self.widgets.items():
            if widget.winfo_exists():
                self._tag(widget, key in here)

    def _tag(self, widget: tk.Misc, on: bool) -> None:
        tags = tuple(t for t in widget.bindtags() if t != TAG)
        widget.bindtags((TAG, *tags) if on else tags)  # first: the box must not react itself
        if on:
            self.cursors.setdefault(str(widget), str(widget.cget("cursor")))
            widget.configure(cursor="fleur")
        elif str(widget) in self.cursors:
            widget.configure(cursor=self.cursors.pop(str(widget)))
        for child in widget.winfo_children():
            self._tag(child, on)

    def reset(self, page: str) -> None:
        for name, area in self._bars(page):
            self._save_scrollbar(name, None)
            area.set_bar(None)
        here = self._under(page)
        self._save({k: v for k, v in self.saved().items() if k not in here})
        for key in [k for k in here if k in self.spacers]:
            self._dock(key)
        self.refresh()

    # --- dragging -----------------------------------------------------------

    def _owner(self, widget) -> str:
        path = str(widget)
        for key, movable in self.widgets.items():
            if path == str(movable) or path.startswith(str(movable) + "."):
                return key
        return ""

    def _press(self, event) -> str:
        for name, area in self.scrollers.items():
            if area.winfo_exists() and event.widget is area.vbar:
                self._drag = ("scrollbar", 0, 0, (name, area))
                return "break"
        key = self._owner(event.widget)
        if key:
            widget = self.widgets[key]
            grab = (event.x_root - widget.winfo_rootx(), event.y_root - widget.winfo_rooty())
            self._drag = (key, event.x_root, event.y_root, grab)
        return "break"

    def _card_under(self, key: str, x: int, y: int) -> Card | None:
        """The card at the pointer, else the one the piece is in now."""
        top = self.widgets[key].master
        if key.startswith("header."):  # the top bar is on every page: never part of a card
            return _Window(top)
        for card in _cards(top):
            left, up = card.winfo_rootx(), card.winfo_rooty()
            if (
                card.winfo_ismapped()
                and left <= x < left + card.winfo_width()
                and up <= y < up + card.winfo_height()
            ):
                return card
        if _loose(self.widgets[key]) or key.startswith("card:"):
            return _Window(top)
        name = self.at.get(key, (None,))[0]
        if name:
            return self._card(key, name)
        widget = self.homes[key]
        while widget is not None and not isinstance(widget, Card):
            widget = widget.master
        if widget is None or not getattr(widget, "layout_key", None):
            return _Window(top)  # a page without cards: anywhere on it
        return widget

    def _motion(self, event) -> str:
        if self._drag is None:
            return "break"
        key, x, y, (grab_x, grab_y) = self._drag
        if key == "scrollbar":
            area = grab_y
            where = (event.x_root - area.winfo_rootx()) / max(1, area.winfo_width())
            area.set_bar(round(min(max(where, 0.0), 1.0), 3))
            return "break"
        if key not in self.spacers and abs(event.x_root - x) + abs(event.y_root - y) < SNAP:
            return "break"
        self._detach(key)
        widget = self.widgets[key]
        card = self._card_under(key, event.x_root, event.y_root)
        if card is None:
            return "break"
        tk.Misc.tkraise(widget)
        if key.startswith("card:"):
            self._raise_pieces(widget)
        body = card.body
        left = event.x_root - grab_x - body.winfo_rootx()
        if is_rtl():
            left = body.winfo_width() - left - widget.winfo_width()
        top = event.y_root - grab_y - body.winfo_rooty()
        below = GROW if isinstance(card, Card) else 0
        scrolled = isinstance(widget.master.master, tk.Canvas)
        if key.startswith("card:") or (scrolled and not isinstance(card, Card)):
            below = 5 * GROW
        elif key in self.stretched:  # a tall list or preview may hang off the page's end
            below = max(0, widget.winfo_height() - GROW)  # the page scrolls to hold it
        new = [
            max(0, min(round(wanted / SNAP) * SNAP, limit))  # stays on the card (or the page)
            for wanted, limit in (
                (left, body.winfo_width() - widget.winfo_width()),
                (top, body.winfo_height() - widget.winfo_height() + below),
            )
        ]
        self.at[key] = (card_id(card), *new)
        self._show(key)
        return "break"

    def _obstacles(self, key: str, card: Card) -> list[tuple[int, int, int, int]]:
        """What a dropped piece must not cover in `card`: (left, top, right, bottom) in its body."""
        body = card.body
        body.update_idletasks()
        others = [  # the pieces: not the cards, which they are dropped into
            w for name, w in self.widgets.items()
            if name != key and not name.startswith("card:") and w.winfo_exists()
        ]  # fmt: skip
        solid = None
        if key.startswith("card:"):  # a card keeps off the other cards of its page
            solid = [w for w in _cards(body) if w is not self.widgets[key]]
        elif key.startswith("header."):  # the top bar: off its own pieces only
            others = [
                w for name, w in self.widgets.items()
                if name != key and name.startswith("header.") and w.winfo_exists()
            ]  # fmt: skip

        def fixed(widget):  # what cannot be dragged, but must not be covered either
            children = widget.winfo_children()
            if not children and not isinstance(widget, tk.Frame):
                yield widget
            for child in children:
                yield from fixed(child)

        # only what is in this card now: what lies below moves down when the card grows
        width, height = body.winfo_width(), body.winfo_height()
        found = []
        if solid is None:
            solid = others if key.startswith("header.") else (*others, *fixed(body))
        for widget in solid:
            if not widget.winfo_ismapped():
                continue
            left = widget.winfo_rootx() - body.winfo_rootx()
            up = widget.winfo_rooty() - body.winfo_rooty()
            right, down = left + widget.winfo_width(), up + widget.winfo_height()
            if right <= 0 or left >= width or down <= 0 or up >= height:
                continue  # in another card
            if is_rtl():  # positions count from the start side
                left, right = width - right, width - left
            found.append((left, up, right, down))
        return found

    def _clear_spot(self, key: str, name: str, x: int, y: int) -> tuple[int, int]:
        """The free place nearest to where the piece was dropped."""
        card = self._card(key, name)
        if card is None:
            return x, y
        widget = self.widgets[key]
        widget.update_idletasks()
        w, h = widget.winfo_width(), widget.winfo_height()
        room = max(0, card.body.winfo_width() - w)
        taken = self._obstacles(key, card)

        def free(px, py):
            return all(px + w <= a or px >= c or py + h <= b or py >= d for a, b, c, d in taken)

        if free(x, y):
            return x, y
        xs = {x, 0, room} | {a - w for a, _b, _c, _d in taken} | {c for _a, _b, c, _d in taken}
        ys = {y, 0} | {b - h for _a, b, _c, _d in taken} | {d for _a, _b, _c, d in taken}
        spots = [
            (px, py) for px in xs for py in ys
            if 0 <= px <= room and py >= 0 and free(px, py)
        ]  # fmt: skip
        def distance(p):
            return (p[0] - x) ** 2 + (p[1] - y) ** 2

        best = min(spots, key=distance, default=(x, y))
        # A card can grow to make room; a bare page cannot, so there a piece is only nudged.
        near = isinstance(card, Card) or distance(best) <= (NUDGE * self.app.scale) ** 2
        return best if near else (x, y)  # no room near by: it stays where it was put

    def _release(self, _event) -> str:
        if self._drag is not None:
            key, grab = self._drag[0], self._drag[3]
            self._drag = None
            if key == "scrollbar":
                self._save_scrollbar(grab[0], grab[1].bar_at)
                return "break"
            name, x, y = self.at.get(key, (None, 0, 0))
            if name:
                x, y = self._clear_spot(key, name, x, y)
                self.at[key] = (name, x, y)
                self._show(key)
                scale = self.app.scale
                self._save({**self.saved(), key: [name, round(x / scale, 1), round(y / scale, 1)]})
                self._grow(self.widgets[key].master)
                self._stack()
        return "break"
