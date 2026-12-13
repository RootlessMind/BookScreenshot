"""Small file-system helpers."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from pathlib import Path

LOGGER = logging.getLogger("bookscreenshot.gui")


def open_folder(path: str | Path) -> bool:
    """Open a folder in the system file manager. Returns False if it could not be opened."""
    target = str(path)
    try:
        if not os.path.isdir(target):
            return False
        if sys.platform == "win32":
            os.startfile(target)  # type: ignore[attr-defined]  # noqa: S606
        elif sys.platform == "darwin":
            subprocess.Popen(["open", target])  # noqa: S603, S607
        else:
            subprocess.Popen(["xdg-open", target])  # noqa: S603, S607
        return True
    except Exception:
        LOGGER.warning("Could not open folder %s", target, exc_info=True)
        return False
