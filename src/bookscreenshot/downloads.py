"""Downloading and unpacking packages for the optional OCR module (SHA-256 verified)."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import sys
import sysconfig
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .i18n import tr

LOGGER = logging.getLogger("bookscreenshot.downloads")

PYPI_JSON = "https://pypi.org/pypi/{name}/json"
DOWNLOAD_HOST_PREFIX = "https://files.pythonhosted.org/"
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


def python_dll_names() -> tuple[str, str]:
    """(python3.dll, python313.dll) for the running interpreter."""
    return "python3.dll", f"python{sys.version_info[0]}{sys.version_info[1]}.dll"


def candidate_python_dirs() -> list[Path]:
    """Folders where a matching Python installation may keep python3.dll."""
    tag = f"{sys.version_info[0]}{sys.version_info[1]}"
    found: list[Path] = []
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        found.append(Path(bundle))
    found += [Path(sys.base_prefix), Path(sys.exec_prefix), Path(sys.executable).parent]
    local = os.environ.get("LOCALAPPDATA")
    if local:
        found.append(Path(local) / "Programs" / "Python" / f"Python{tag}")
    for root in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"), "C:\\"):
        if root:
            found += [Path(root) / f"Python{tag}", Path(root) / "Python" / f"Python{tag}"]
    return found


def find_python3_dll(directories: list[Path]) -> Path | None:
    """First `python3.dll` that sits next to the *matching* `python3XX.dll`.

    python3.dll only forwards to python3XX.dll, so a copy from another Python version
    would point at the wrong runtime.
    """
    stable, versioned = python_dll_names()
    for directory in directories:
        if (directory / stable).is_file() and (directory / versioned).is_file():
            return directory / stable
    return None
