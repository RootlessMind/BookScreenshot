"""Global shortcuts for the app: registers them, and hands each press to the main thread."""

from __future__ import annotations

import logging
import queue
from typing import TYPE_CHECKING, Any

from .. import hotkeys, winhotkeys
from ..hotkeys import Combo, Shortcuts
from ..i18n import tr

if TYPE_CHECKING:  # pragma: no cover
    from .app import App

LOGGER = logging.getLogger("bookscreenshot.hotkeys")
POLL_MS = 50


class ShortcutService:
    def __init__(self, app: App, model: Shortcuts, listener: Any | None = None):
        self.app = app
        self.model = model
        self.listener = listener or winhotkeys.create_listener(self._pressed)
        self.presses: queue.Queue[str] = queue.Queue()
        self.problems: dict[str, str] = {}  # action id → why its shortcut does not work
        self._polling = False

    @property
    def available(self) -> bool:
        return bool(getattr(self.listener, "available", False))

    def _pressed(self, action_id: str) -> None:
        """Runs on the listener's thread: only queue the press, the main thread acts on it."""
        self.presses.put(action_id)

    # -- starting and stopping -----------------------------------------------------------

    def start(self) -> None:
        self.apply_all()
        if not self._polling:
            self._polling = True
            self.app.root.after(POLL_MS, self._poll)

    def stop(self) -> None:
        self._polling = False
        self.listener.stop()

    def _poll(self) -> None:
        if not self._polling:
            return
        try:
            while True:
                action_id = self.presses.get_nowait()
                try:
                    self.app.run_shortcut(action_id)
                except Exception:
                    LOGGER.exception("Shortcut %s failed", action_id)
        except queue.Empty:
            pass
        self.app.root.after(POLL_MS, self._poll)

    # -- registering ---------------------------------------------------------------------

    def apply_all(self) -> None:
        """(Re)register every shortcut that is switched on, and note those that fail."""
        self.listener.unregister_all()
        self.problems.clear()
        if not self.model.master_enabled():
            return
        for action_id, combo in self.model.all().items():
            reason = self.listener.register(action_id, combo)
            if reason:
                self.problems[action_id] = reason

    def pause(self) -> None:
        """Let the keys through while the person picks a new shortcut."""
        self.listener.unregister_all()

    def resume(self) -> None:
        self.apply_all()

    def set_master(self, enabled: bool) -> None:
        self.model.set_master_enabled(enabled)
        self.apply_all()

    def assign(self, action_id: str, combo: Combo | None) -> str | None:
        """Give an action a new shortcut (None switches it off). Returns why it cannot be
        used, or None when it is saved."""
        if combo is None:
            self.listener.unregister(action_id)
            self.problems.pop(action_id, None)
            self.model.set(action_id, None)
            return None
        reason = hotkeys.problem(combo)
        if reason:
            return reason
        other = self.model.taken_by(combo, except_action=action_id)
        if other is not None:
            return tr('“{label}” already uses this shortcut.', label=other.label)
        if self.model.master_enabled():
            old = self.model.get(action_id)
            reason = self.listener.register(action_id, combo)
            if reason:
                if old is not None and action_id not in self.problems:
                    self.listener.register(action_id, old)  # the old one keeps working
                return reason
        self.problems.pop(action_id, None)
        self.model.set(action_id, combo)
        return None

    def reset(self, action_id: str) -> str | None:
        """Back to the default shortcut of one action."""
        default = hotkeys.parse(hotkeys.ACTION_BY_ID[action_id].default)
        reason = self.assign(action_id, default)
        if reason:
            self.model.reset(action_id)  # keep the default in the file, but it is not working
            self.problems[action_id] = reason
        return reason

    def reset_all(self) -> None:
        self.model.reset_all()
        self.apply_all()
