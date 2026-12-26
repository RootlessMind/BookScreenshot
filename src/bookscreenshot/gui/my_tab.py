"""The person's own tab (cards moved there from other tabs) and saved layout presets.

A finished Tk widget cannot change parents, so a moved card is built on My tab in the first
place, and the window is built again after each move.
"""

from __future__ import annotations

import tkinter as tk

from ..i18n import is_rtl, mirror, tr
from .free_move import stage
from .widgets import Card, ScrollFrame

MINE = "mine"
MOVED = "mine"  # the saved list of moved cards, as "tab.card"
PRESETS = "layout_presets"
LAYOUT_KEYS = ("hidden_tabs", "card_layout", MOVED)
NOT_MOVABLE = {"settings.tabs"}  # holds the switches and the presets
PAGES = ("screenshot", "settings")  # pages built lazily that can give away cards
WHOLE_PAGES = ("watermarks", "images", "ocr", "sessions")  # these move in one piece
PAGE_HEIGHT = {"watermarks": 660}  # it has its own scrolling parts, so it needs a set height


def scroll_area(app, page: tk.Frame, key: str, **pack) -> tk.Frame:
    """Where a whole page puts its content: a scrolling area of its own, except on My tab,
    which scrolls already."""
    moved = getattr(app, "page_moved", None)
    if moved is not None and moved(key):
        frame = app._frame(page, bg="bg")
        frame.pack(fill="x")
        return frame
    scroller = ScrollFrame(page, app.themer)
    scroller.pack(**pack)
    return scroller.inner


class MyTab:
    """Mixed into `App`."""

    def moved_cards(self) -> list[str]:
        return [c for c in self.prefs.get(MOVED, []) or [] if c not in NOT_MOVABLE]

    def page_moved(self, key: str) -> bool:
        return key in WHOLE_PAGES and f"{key}.page" in self.moved_cards()

    def page_host(self, key: str) -> tk.Frame:
        """The frame a page is built in: its own tab, or a block on My tab."""
        if not self.page_moved(key):
            return self._frame(self.tab_host, bg="bg")
        host = self._frame(self.mine_body, bg="bg")
        host.layout_key = f"{key}.page"
        if key in PAGE_HEIGHT:
            host.configure(height=int(PAGE_HEIGHT[key] * self.scale))
            host.pack_propagate(False)
        self.pack_on_my_tab(host)
        self.moved_built.append((key, host))
        return host

    def _build_my_tab(self) -> None:
        """Before any card is built: the place where moved cards go."""
        self.moved_built: list[tuple[str, Card]] = []
        self.mine_body = None
        if not self.moved_cards():
            return
        s = self.scale
        host = self._frame(self.tab_host, bg="bg")
        self.tab_frames[MINE] = host
        if any(c.startswith("capture.") for c in self.moved_cards()):
            footer = self._frame(host, bg="bg")
            footer.pack(side="bottom", fill="x", padx=int(28 * s), pady=(int(6 * s), int(10 * s)))
            self.mine_start = self._button(
                footer, tr("Start capture"), self._on_start, kind="primary", parent_bg="bg",
                height=42, min_width=170, bold=True,
            )  # fmt: skip
            self.mine_start.pack(side="right")
        scroller = ScrollFrame(host, self.themer)
        scroller.pack(fill="both", expand=True, padx=(int(28 * s), int(18 * s)))
        self.mine_body = scroller.inner

    def new_card(self, tab: str, key: str, parent, **options) -> tuple[Card, bool]:
        """A card of `tab`, built in `parent`, or on My tab if the person moved it there.
        Also says whether it was moved."""
        name = f"{tab}.{key}"
        moved = self.mine_body is not None and name in self.moved_cards()
        card = self.new_movable_card(
            self.mine_body if moved else parent, name if moved else key, tab, **options
        )  # fmt: skip
        if moved:
            self.moved_built.append((tab, card))
        return card, moved

    def new_movable_card(self, home, layout_key: str, tab: str, **options) -> Card:
        """A card that is shown in `home` and can be dragged anywhere on the page."""
        card = Card(stage(home), self.themer, self.scale, **options)
        card.layout_key, card.tab, card.home = layout_key, tab, home

        def pack(**how):
            tk.Pack.pack_configure(card, **{"in_": home, **how})
            # The pieces are the card's neighbours, drawn over it. So the card is raised only
            # here, before it has any: raising it again (on every re-arrange) would cover them.
            if not card.raised:
                card.raised = True
                tk.Misc.tkraise(card)  # over the frame it is shown in
            self.free.add_card(card)

        card.raised = False

        card.pack = pack
        return card

    def pack_on_my_tab(self, card: Card) -> None:
        card.pack(fill="x", pady=(0, int(12 * self.scale)), padx=(0, int(10 * self.scale)))

    def _finish_my_tab(self) -> None:
        """Build the pages whose cards are on My tab (after the window has been mirrored)."""
        for page in (*PAGES, *WHOLE_PAGES):
            if any(c.startswith(page + ".") for c in self.moved_cards()):
                self._make_page(page)
        if MINE in self.tab_frames:
            self._register_layout(MINE, self.tab_frames[MINE])

    def _mirror_moved(self, tab: str) -> None:
        for source, card in self.moved_built:
            if source != tab:
                continue
            if is_rtl():  # the room beside it goes to the other side, as on the other cards
                card.pack_configure(padx=(int(10 * self.scale), 0))
            # a moved card is outside its page, so it was not mirrored with it;
            # a whole page was, and mirroring again would turn it back
            if not self.page_moved(tab):
                mirror(card)
                self.free.mirror_inside(card)

    def move_card(self, tab: str, name: str) -> None:
        """Send the card `name` ("tab.card") to My tab, or back; `tab` is where we are."""

        def change() -> None:
            moved = self.moved_cards()
            if name in moved:
                moved.remove(name)
            else:
                moved.append(name)
                hidden = set(self.prefs.get("hidden_tabs", []) or []) - {MINE}
                self.prefs.set("hidden_tabs", sorted(hidden))  # show where it went
            self.prefs.set(MOVED, moved)

        # a whole page is sent with its button in Settings, outside Customize: don't open it
        page_button = tab == "settings" and name.endswith(".page")
        self.rebuild(change, customize=None if page_button else tab)

    # -- presets --------------------------------------------------------------------

    def layout_now(self) -> dict:
        return {key: self.prefs.get(key) or ({} if key == "card_layout" else [])
                for key in LAYOUT_KEYS}  # fmt: skip

    def presets(self) -> dict[str, dict]:
        return dict(self.prefs.get(PRESETS, {}) or {})

    def save_preset(self, name: str) -> None:
        self.prefs.set(PRESETS, {**self.presets(), name: self.layout_now()})

    def delete_preset(self, name: str) -> None:
        self.prefs.set(PRESETS, {k: v for k, v in self.presets().items() if k != name})

    def apply_preset(self, name: str | None) -> None:
        """Use a saved layout; None is the program's own layout."""
        saved = self.presets().get(name, {}) if name is not None else {}

        def change() -> None:
            for key in LAYOUT_KEYS:
                self.prefs.set(key, saved.get(key, {} if key == "card_layout" else []))

        self.rebuild(change, customize=None)
