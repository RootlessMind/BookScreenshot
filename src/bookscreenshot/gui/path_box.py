"""A box for a folder or file address: it can be typed or pasted as well as chosen."""

from __future__ import annotations

import os
import tkinter as tk
from collections.abc import Callable
from typing import TYPE_CHECKING

from ..i18n import tr
from .dialogs import Dialog
from .rtl_text import RtlEntry

if TYPE_CHECKING:  # pragma: no cover
    from .app import App

CREATE_PROMPT = "create_folder"  # "Don't show this again": create missing folders without asking


class PathBox(RtlEntry):
    """A one-line box for an address, used in every language (it draws Persian names properly).

    What is typed counts after Enter, or on leaving the box. `shown` returns the text for the
    value in use and `apply` takes a new one. `kind` says what is asked for: "output" is a folder
    that may be created, "source" a folder that must exist, "file" a file that must exist. With
    `allow_empty`, emptying the box goes back to the default.
    """

    NAME_LENGTH = 1000

    def __init__(
        self, parent: tk.Misc, app: App, variable: tk.StringVar, shown: Callable[[], str],
        apply: Callable[[str], None], kind: str = "output", allow_empty: bool = True,
    ):  # fmt: skip
        self._shown, self._apply, self._kind = shown, apply, kind
        self._allow_empty = allow_empty
        self._asking = False
        self._then: Callable[[], None] | None = None
        super().__init__(parent, app, variable)
        self.bind("<Return>", self._enter)
        self.bind("<KP_Enter>", self._enter)
        self.bind("<FocusIn>", lambda _e: self.after(1, self._entered), add="+")
        self.bind("<FocusOut>", lambda _e: self.after(1, self._left), add="+")

    # -- text ----------------------------------------------------------------------------

    @staticmethod
    def _clean(text: str) -> str:
        """An address is kept letter for letter; only line breaks are removed."""
        return text.replace("\r", "").replace("\n", "")

    def set_text(self, text: str) -> None:
        super().set_text(text)
        self._show_start()

    def _show_start(self) -> None:
        """A box that is not being edited shows the beginning of a long address."""
        if self.winfo_exists() and self.focus_get() is not self:
            self.anchor, self.cursor, self.lead, self.scroll_x = None, 0, False, 0.0
            self._relayout()
            self.refresh()

    # -- committing ------------------------------------------------------------------------

    def _enter(self, _event: tk.Event) -> str:
        self.commit()
        return "break"

    def _entered(self) -> None:
        if self.winfo_exists() and self.text == self._shown():
            self.select_all()  # typing or pasting replaces the whole address

    def _left(self) -> None:
        if not self.winfo_exists():
            return
        self._show_start()
        try:
            focus = self.focus_get()
        except KeyError:  # a combobox list has the focus
            focus = None
        # None: only another program came in front. A button in the same row (Browse, Default)
        # replaces what was typed. A button that uses the address commits it itself when
        # clicked: a question opened now would swallow that click.
        if focus is None or focus is self or focus.master is self.master:
            return
        if not getattr(focus, "commits_paths", False):
            self.commit()

    def commit(self, then: Callable[[], None] | None = None) -> bool:
        """Take what was typed. True means it is in use and the caller can go on.

        False means a message is open or the address was refused. After "Yes" to creating a
        folder, `then` is called.
        """
        if self._asking:
            self._then = then or self._then
            return False
        typed = self._var.get()
        if typed == self._shown():
            return True
        text = typed.strip().strip('"').strip()  # Windows' "Copy as path" adds the quotes
        if not text:
            if self._allow_empty:
                self._apply("")
            self._revert()
            return True
        path = os.path.normpath(text)
        if not os.path.isabs(path):
            return self._refuse(
                tr("Type the full path of the image file.")
                if self._kind == "file"
                else tr("Type a full folder path, such as C:\\Books.")
            )
        if self._kind == "file":
            if os.path.isfile(path):
                return self._accept(path)
            return self._refuse(tr("That file doesn’t exist."))
        if os.path.isdir(path):
            return self._accept(path)
        if os.path.exists(path):
            return self._refuse(tr("That is a file, not a folder."))
        if self._kind == "source":
            return self._refuse(tr("That folder doesn’t exist."))
        if self.app.is_prompt_hidden(CREATE_PROMPT):
            return self._make_folder(path)
        self._ask(path, then)
        return False

    def _revert(self) -> None:
        self._var.set(self._shown())

    def _accept(self, path: str) -> bool:
        self._apply(path)
        self._revert()
        return True

    def _make_folder(self, path: str) -> bool:
        try:
            os.makedirs(path, exist_ok=True)
        except OSError as exc:
            return self._refuse(tr("The folder could not be created.\n\n{error}", error=exc))
        return self._accept(path)

    def _refuse(self, message: str) -> bool:
        self._revert()
        self._asking = True
        self._dialog(
            "Image file" if self._kind == "file" else "Folder", message,
            [("OK", "ok", "primary")], lambda _key: self._answered(),
        )  # fmt: skip
        return False

    def _ask(self, path: str, then: Callable[[], None] | None) -> None:
        self._asking, self._then = True, then

        def answer(key: str) -> None:
            then_now = self._then
            self._answered()
            if key != "yes":
                self._revert()
                return
            if dialog.checked:
                self.app.set_prompt_hidden(CREATE_PROMPT, True)
            if self._make_folder(path) and then_now is not None:
                then_now()

        dialog = self._dialog(
            "Create folder",
            tr("That folder doesn’t exist. Do you want to create it?"),
            [("Cancel", "no", "secondary"), ("Yes", "yes", "primary")], answer,
            default="yes", cancel="no", checkbox="Don’t show this again",
        )  # fmt: skip

    def _answered(self) -> None:
        self._asking, self._then = False, None

    def _dialog(self, title, message, buttons, on_result, **options) -> Dialog:
        return Dialog(
            self.app, title, message, buttons, on_result=on_result,
            parent=self.winfo_toplevel(), **options,
        )  # fmt: skip
