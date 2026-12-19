"""Installs the optional `miniaudio` (+ `cffi`) wheels into the app-managed folder.

A packaged executable has no pip, so this downloads the official wheels straight from
PyPI, verifies their SHA-256 against the digests PyPI publishes, unpacks them into
`Modules/site-packages` and proves they work before reporting success. Nothing outside
the application folder is touched (the global Python installation is never modified).
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import logging
import re
import shutil
import sys
import sysconfig
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from ..i18n import tr
from .optional import OptionalAudioSupport

LOGGER = logging.getLogger("bookscreenshot.audio")

PYPI_JSON = "https://pypi.org/pypi/{name}/json"
DOWNLOAD_HOST_PREFIX = "https://files.pythonhosted.org/"
PINNED = {"miniaudio": "1.73"}  # the version this feature was verified with
PACKAGES = ("miniaudio", "cffi")  # cffi provides the compiled _cffi_backend miniaudio needs
TIMEOUT_SECONDS = 30
MAX_DOWNLOAD_BYTES = 30 * 1024 * 1024

Progress = Callable[[str, float | None], None]  # (message, fraction 0..1 or None)


@dataclass
class InstallResult:
    ok: bool
    message: str
    version: str | None = None


class InstallError(Exception):
    pass


def default_platform_ok(platform_tag: str) -> bool:
    """True for wheels that match this machine (e.g. win_amd64 on 64-bit Windows)."""
    current = sysconfig.get_platform().replace("-", "_").replace(".", "_")
    return platform_tag == current


def wheel_is_compatible(
    filename: str,
    python: tuple[int, int] = (sys.version_info[0], sys.version_info[1]),
    platform_ok: Callable[[str], bool] = default_platform_ok,
) -> bool:
    """Is this wheel usable by CPython `python` on this platform?"""
    if not filename.endswith(".whl"):
        return False
    parts = filename[:-4].split("-")
    if len(parts) < 5:
        return False
    py_tags, abi_tags, platform_tags = (
        parts[-3].split("."),
        parts[-2].split("."),
        parts[-1].split("."),
    )
    major, minor = python
    exact = f"cp{major}{minor}"
    for py_tag in py_tags:
        for abi_tag in abi_tags:
            for platform_tag in platform_tags:
                if platform_tag != "any" and not platform_ok(platform_tag):
                    continue
                if py_tag == exact and abi_tag in (exact, "abi3", "none"):
                    return True
                match = re.fullmatch(r"cp(\d)(\d+)", py_tag)
                if (
                    match
                    and abi_tag == "abi3"
                    and int(match[1]) == major
                    and int(match[2]) <= minor
                ):
                    return True
                if py_tag in (f"py{major}", "py3") and abi_tag == "none":
                    return True
    return False


def _version_key(version: str) -> list[int]:
    return [int(part) if part.isdigit() else 0 for part in re.split(r"[.]", version)]


def pick_wheel(
    metadata: dict,
    pinned: str | None,
    python: tuple[int, int],
    platform_ok: Callable[[str], bool],
) -> tuple[str, dict]:
    """Choose (version, file-info) for a compatible wheel: the pinned version, else the newest."""
    releases: dict = metadata.get("releases", {})
    order = sorted(releases, key=_version_key, reverse=True)
    if pinned and pinned in releases:
        order = [pinned] + [v for v in order if v != pinned]
    for version in order:
        for info in releases[version]:
            if info.get("yanked") or info.get("packagetype") != "bdist_wheel":
                continue
            if wheel_is_compatible(info["filename"], python, platform_ok):
                return version, info
    raise InstallError(tr("No compatible build was found on PyPI for this computer."))


def _safe_extract(archive: zipfile.ZipFile, destination: Path) -> list[str]:
    """Extract a wheel, refusing any path that would escape `destination`."""
    root = destination.resolve()
    top_level: set[str] = set()
    for member in archive.infolist():
        target = (destination / member.filename).resolve()
        if root != target and root not in target.parents:
            raise InstallError(tr(
                'Unsafe path in the downloaded package: {filename}'
            , filename=member.filename))
        top_level.add(member.filename.split("/")[0])
    archive.extractall(destination)
    return sorted(top_level)


def _fetch_json(opener, url: str) -> dict:
    with opener(url, timeout=TIMEOUT_SECONDS) as response:
        return json.loads(response.read().decode("utf-8"))


def _download(
    opener, info: dict, progress: Progress, label: str, base: float, span: float
) -> bytes:
    url = info["url"]
    if not url.startswith(DOWNLOAD_HOST_PREFIX):
        raise InstallError(tr("Refusing to download from an unexpected address."))
    expected = info["digests"]["sha256"]
    total = int(info.get("size") or 0)
    if total > MAX_DOWNLOAD_BYTES:
        raise InstallError(tr("The package is unexpectedly large; installation was canceled."))
    chunks: list[bytes] = []
    received = 0
    with opener(url, timeout=TIMEOUT_SECONDS) as response:
        while True:
            chunk = response.read(64 * 1024)
            if not chunk:
                break
            chunks.append(chunk)
            received += len(chunk)
            if received > MAX_DOWNLOAD_BYTES:
                raise InstallError(
                    tr("The download is unexpectedly large; installation was canceled.")
                )
            if total:
                progress(
                    tr(
                        'Downloading {label}…'
                    , label=label), base + span * min(1.0, received / total)
                )  # fmt: skip
    data = b"".join(chunks)
    if hashlib.sha256(data).hexdigest() != expected:
        raise InstallError(
            tr('{label} failed its integrity check (SHA-256 mismatch).', label=label)
        )  # fmt: skip
    return data


def _remove_entries(directory: Path, names: list[str]) -> None:
    for name in names:
        target = directory / name
        if target.is_dir():
            shutil.rmtree(target, ignore_errors=True)
        elif target.exists():
            try:
                target.unlink()
            except OSError:
                pass


def install_optional_audio(
    support: OptionalAudioSupport,
    progress: Progress = lambda _message, _fraction: None,
    *,
    opener=urllib.request.urlopen,
    python: tuple[int, int] = (sys.version_info[0], sys.version_info[1]),
    platform_ok: Callable[[str], bool] = default_platform_ok,
    pinned: dict[str, str] | None = None,
) -> InstallResult:
    pinned = PINNED if pinned is None else pinned
    managed = support.managed_dir
    staging = managed.parent / ".staging"
    installed: list[str] = []
    try:
        wanted = [
            name
            for name in PACKAGES
            if name == "miniaudio" or importlib.util.find_spec("_cffi_backend") is None
        ]
        plan: list[tuple[str, str, dict]] = []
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

        progress(tr("Checking that audio decoding works…"), 0.93)
        status = support.check(force=True)
        if not status.available:
            hint = (
                tr(
                    ' A system file Python provides (python3.dll) could not be '
                    'found. Install Python {major}.{minor} '
                    '(64-bit) from python.org, or use the latest BookScreenshot '
                    'build, then try again.'
                , version_info=sys.version_info[1])
                if status.dll_problem
                else ""
            )
            raise InstallError(
                tr(
                    'The package was installed but could not be used '
                    '({error}).{hint}'
                , error=status.error, hint=hint)
            )
        progress(tr("Done"), 1.0)
        return InstallResult(
            True,
            tr(
                'Additional audio support (miniaudio {version}) is '
                'installed. MP3, FLAC and OGG files are available now; no '
                'restart is needed.'
            , version=status.version),
            status.version,
        )
    except InstallError as exc:
        message = str(exc)
    except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
        reason = getattr(exc, "reason", exc)
        message = tr(
            'Could not reach PyPI ({reason}). Check your internet '
            'connection and try again.'
        , reason=reason)
    except (OSError, zipfile.BadZipFile, json.JSONDecodeError, KeyError) as exc:
        message = tr('Installation failed: {__name__}: {exc}', __name__=type(exc).__name__, exc=exc)
    except Exception as exc:  # never let an install problem escape into the app
        LOGGER.exception("Unexpected error while installing audio support")
        message = tr('Installation failed: {__name__}: {exc}', __name__=type(exc).__name__, exc=exc)
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    # failure: undo what we added so a half-installed package cannot linger
    _remove_entries(managed, installed)
    support.check(force=True)
    LOGGER.warning("Audio support installation failed: %s", message)
    return InstallResult(False, message + tr(" WAV notifications keep working."))


def manual_instructions(managed: Path, frozen: bool) -> str:
    folder = str(managed)
    py = f"{sys.version_info[0]}.{sys.version_info[1]}"
    lines = [
        "Additional audio support (MP3, FLAC, OGG) uses the optional miniaudio package.",
        "Official source: https://pypi.org/project/miniaudio/",
        "License (MIT): https://github.com/irmen/pyminiaudio/blob/master/LICENSE",
        "",
        "If you run BookScreenshot from source code",
        "  1. Activate the project’s virtual environment.",
        "  2. Run:   python -m pip install miniaudio",
        "  3. Restart BookScreenshot.",
        "",
        "If you use the packaged BookScreenshot executable",
        "  The executable has no pip, so it loads optional packages from this folder:",
        f"     {folder}",
        f"  1. Install a 64-bit Python {py} (the same version the executable was built with).",
        f'  2. Run:   python -m pip install --target "{folder}" miniaudio cffi',
        "     (This only writes into that folder; your system Python is not changed.)",
        "  3. Restart BookScreenshot.",
        "",
        "How to check that it worked",
        "  Open Settings > Sounds. It should say “Additional audio support: installed”.",
        "  The folder above should contain miniaudio.py, _miniaudio*.pyd and _cffi_backend*.pyd.",
        "",
        "The Install button in Settings does exactly this for you and uses the same folder.",
        "WAV notifications always work without it.",
    ]
    return "\n".join(lines)
