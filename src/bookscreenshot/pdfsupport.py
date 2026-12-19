"""The optional `pypdf` package, used to watermark an existing PDF.

Like the extra audio formats it is never required. It is downloaded on request from PyPI
(SHA-256 verified) into the app-managed folder `Modules/site-packages`; nothing outside the
application folder is touched. pypdf is pure Python, so one small wheel is all that is needed.
"""

from __future__ import annotations

import importlib
import logging
import shutil
import sys
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable
from pathlib import Path

from .audio.installer import (
    PYPI_JSON,
    InstallError,
    InstallResult,
    Progress,
    _download,
    _fetch_json,
    _remove_entries,
    _safe_extract,
    default_platform_ok,
    pick_wheel,
)
from .i18n import tr

LOGGER = logging.getLogger("bookscreenshot.pdfsupport")

PINNED = {"pypdf": "7.2.0"}  # the version this feature was verified with
# typing_extensions is only needed by pypdf on Python 3.10
EXTRA_FOR_OLD_PYTHON = ("typing_extensions",)


def activate(managed_dir: Path) -> None:
    """Make packages in the managed folder importable (idempotent)."""
    path = str(managed_dir)
    if Path(managed_dir).is_dir() and path not in sys.path:
        sys.path.append(path)
    importlib.invalidate_caches()


def check(managed_dir: Path) -> tuple[bool, str | None]:
    """(usable, version): imports pypdf and builds a one-page PDF to prove it works."""
    activate(managed_dir)
    try:
        pypdf = importlib.import_module("pypdf")
        writer = pypdf.PdfWriter()
        writer.add_blank_page(10, 10)
        return True, str(getattr(pypdf, "__version__", "unknown"))
    except Exception as exc:
        LOGGER.info("pypdf is not available: %s", exc)
        return False, None


def is_available(managed_dir: Path) -> bool:
    return check(managed_dir)[0]


def install_pypdf(
    managed_dir: Path,
    progress: Progress = lambda _message, _fraction: None,
    *,
    opener=urllib.request.urlopen,
    python: tuple[int, int] = (sys.version_info[0], sys.version_info[1]),
    platform_ok: Callable[[str], bool] = default_platform_ok,
    pinned: dict[str, str] | None = None,
) -> InstallResult:
    pinned = PINNED if pinned is None else pinned
    managed = Path(managed_dir)
    staging = managed.parent / ".staging_pdf"
    installed: list[str] = []
    try:
        wanted = ["pypdf"]
        if python < (3, 11):
            wanted += list(EXTRA_FOR_OLD_PYTHON)
        plan = []
        for index, name in enumerate(wanted):
            progress(tr('Looking up {name} on PyPI…', name=name), 0.02 + 0.06 * index)
            metadata = _fetch_json(opener, PYPI_JSON.format(name=name))
            version, info = pick_wheel(metadata, pinned.get(name), python, platform_ok)
            plan.append((name, version, info))

        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True, exist_ok=True)
        managed.mkdir(parents=True, exist_ok=True)

        span = 0.7 / len(plan)
        for index, (name, version, info) in enumerate(plan):
            label = f"{name} {version}"
            data = _download(opener, info, progress, label, 0.15 + span * index, span)
            progress(tr('Installing {label}…', label=label), 0.15 + span * (index + 1))
            wheel_path = staging / info["filename"]
            wheel_path.write_bytes(data)
            unpack = staging / f"unpacked_{index}"
            with zipfile.ZipFile(wheel_path) as archive:
                names = _safe_extract(archive, unpack)
            _remove_entries(managed, names)  # replace an older copy
            for entry in names:
                shutil.move(str(unpack / entry), str(managed / entry))
            installed.extend(names)

        progress(tr("Checking that the PDF component works…"), 0.93)
        for module in [m for m in sys.modules if m == "pypdf" or m.startswith("pypdf.")]:
            sys.modules.pop(module, None)  # use the freshly installed copy
        usable, version = check(managed)
        if not usable:
            raise InstallError(tr("The package was installed but could not be used."))
        progress(tr("Done"), 1.0)
        return InstallResult(
            True, tr('The PDF component (pypdf {version}) is installed.', version=version), version
        )
    except InstallError as exc:
        message = str(exc)
    except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
        reason = getattr(exc, "reason", exc)
        message = tr(
            'Could not reach PyPI ({reason}). Check your internet '
            'connection and try again.'
        , reason=reason)
    except (OSError, zipfile.BadZipFile, ValueError, KeyError) as exc:
        message = tr('Installation failed: {__name__}: {exc}', __name__=type(exc).__name__, exc=exc)
    except Exception as exc:  # never let an install problem escape into the app
        LOGGER.exception("Unexpected error while installing pypdf")
        message = tr('Installation failed: {__name__}: {exc}', __name__=type(exc).__name__, exc=exc)
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    _remove_entries(managed, installed)  # undo a half-finished install
    LOGGER.warning("pypdf installation failed: %s", message)
    return InstallResult(False, message)
