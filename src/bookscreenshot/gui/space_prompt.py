"""The "not enough free space" question, with a way to go on anyway."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING

from .. import sizing
from ..i18n import tr
from .dialogs import Dialog

if TYPE_CHECKING:  # pragma: no cover
    from .app import App

GO, CANCEL = "go", "cancel"


def _dialog(
    app: App, problems: Sequence[sizing.Shortfall], what: str, parent: tk.Misc | None,
    on_result: Callable[[str], None],
) -> Dialog:  # fmt: skip
    message = (
        sizing.shortfall_text(problems)
        + tr(
            '\n\nThe size is an estimate. You can continue anyway, but the '
            '{what} may not finish.'
        , what=tr(what))
    )
    return Dialog(
        app, tr("Not enough free space"), message,
        [(tr("Cancel"), CANCEL, "primary"), (tr("Continue anyway"), GO, "secondary")],
        default=CANCEL, cancel=CANCEL, heading=tr("This drive may be too full"), width=480,
        on_result=on_result, parent=parent,
    )  # fmt: skip


def ask(
    app: App, problems: Sequence[sizing.Shortfall], what: str, on_go: Callable[[], None],
    parent: tk.Misc | None = None,
) -> None:  # fmt: skip
    """Warn, and call `on_go` only if the person chooses to continue anyway."""
    host = (parent or app.root).winfo_toplevel()
    if host.state() in ("withdrawn", "iconic"):
        host.deiconify()  # a question nobody can see would look like a frozen program
    _dialog(app, problems, what, host, lambda key: on_go() if key == GO else None)


def ask_and_wait(
    app: App, problems: Sequence[sizing.Shortfall], what: str, parent: tk.Misc | None = None
) -> bool:  # fmt: skip
    """The same question, waiting for the answer (for code that cannot continue later)."""
    host = (parent or app.root).winfo_toplevel()
    if host.state() in ("withdrawn", "iconic"):
        host.deiconify()  # a question nobody can see would look like a frozen program
    answer: list[str] = []
    dialog = _dialog(app, problems, what, host, answer.append)
    host.wait_window(dialog)
    return bool(answer) and answer[0] == GO
