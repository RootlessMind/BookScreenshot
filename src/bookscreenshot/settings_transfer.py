"""Saving the program's settings to one file and loading them back (for a new computer, or
after a reinstall).

The file holds the settings (including watermarks, sounds and folders), the custom reader
profiles and the shortcuts. It does not hold captures, sessions or files that a setting only
points to (a watermark image, a sound), so those must be copied separately.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from .i18n import language, tr

MARKER = "BookScreenshot settings"
FORMAT = 1  # raised when the layout of this file changes
SECTIONS = ("settings", "custom_profiles", "shortcuts")


def build_export(config: Any, program: str) -> dict[str, Any]:
    """Everything that gets exported, as it is now."""
    return {
        "marker": MARKER,
        "format": FORMAT,
        "program": program,
        "exported": datetime.now().isoformat(timespec="seconds"),
        "settings": config.load_settings(),
        "custom_profiles": config.load_custom_profiles(),
        "shortcuts": config.load_shortcuts(),
    }


def write_export(path: str | Path, data: dict[str, Any]) -> None:
    """Write the file (to a temporary name first, so a failure never leaves half a file)."""
    target = Path(path)
    temporary = target.with_name(target.name + ".tmp")
    temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, target)


def read_import(path: str | Path) -> tuple[dict[str, Any] | None, str]:
    """Read and check a settings file. Returns (the usable sections, "") or (None, why not)."""
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, tr("That file could not be found.")
    except (OSError, UnicodeDecodeError):
        return None, tr("That file could not be read.")
    except json.JSONDecodeError:
        return None, tr("That file is not a settings file: it is not valid JSON.")
    if not isinstance(raw, dict) or raw.get("marker") != MARKER:
        return None, tr("That file is not a BookScreenshot settings file.")
    version = raw.get("format")
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        return None, tr("That settings file has no readable version.")
    if version > FORMAT:
        return None, tr("That settings file was made by a newer version of BookScreenshot.")
    usable: dict[str, Any] = {"program": str(raw.get("program", "")), "format": version}
    if isinstance(raw.get("settings"), dict):
        usable["settings"] = raw["settings"]
    if isinstance(raw.get("shortcuts"), dict):
        usable["shortcuts"] = raw["shortcuts"]
    if isinstance(raw.get("custom_profiles"), list):
        usable["custom_profiles"] = [p for p in raw["custom_profiles"] if isinstance(p, dict)]
    if not any(name in usable for name in SECTIONS):
        return None, tr("That settings file contains no settings.")
    return usable, ""


def describe(data: dict[str, Any]) -> list[str]:
    """What an import would replace, in words."""
    lines = []
    if "settings" in data:
        lines.append(tr("settings"))
    if "custom_profiles" in data:
        count = len(data["custom_profiles"])
        custom = f"{count} custom profile{'s' if count != 1 else ''}"
        lines.append(tr("{count} custom profile(s)", count=count) if language() != "en" else custom)
    if "shortcuts" in data:
        lines.append(tr("shortcuts"))
    return lines


def apply_import(config: Any, data: dict[str, Any]) -> Path | None:
    """Replace the current settings with the imported ones. A copy of the current files is
    kept first (in a `backups` folder beside them); its folder is returned."""
    paths = config.paths
    backup: Path | None = Path(paths.config) / "backups" / datetime.now().strftime(
        "before-import-%Y%m%d-%H%M%S"
    )
    copied = False
    for source in (paths.settings_file, paths.shortcuts_file, paths.profiles_file):
        if Path(source).exists():
            backup.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, backup / Path(source).name)
            copied = True
    if not copied:
        backup = None
    if "settings" in data:
        config.save_settings(data["settings"])
    if "shortcuts" in data:
        config.save_shortcuts(data["shortcuts"])
    if "custom_profiles" in data:
        config.save_custom_profiles(data["custom_profiles"])
    return backup


def restart_command() -> list[str]:
    """The command line that starts this program again the way it was started."""
    if getattr(sys, "frozen", False):
        return [sys.executable, *sys.argv[1:]]
    original = getattr(sys, "orig_argv", None)
    return list(original) if original else [sys.executable, *sys.argv]


def restart_environment() -> dict[str, str]:
    """The environment for the restarted program. Without the reset flag a one-file exe takes
    its new copy for a helper process, which then runs from the old copy's temporary folder
    while that folder is being deleted (broken Persian typing, "Failed to remove temporary
    directory", "Failed to start embedded python interpreter"). Ignored when run from source."""
    return {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
