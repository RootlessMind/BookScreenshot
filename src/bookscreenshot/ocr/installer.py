"""Downloads the OCR module: Python packages from PyPI, the models and one font.

Downloads are checked: PyPI wheels against the SHA-256 that PyPI publishes, the font against
a digest kept in this file, the models against the digest that Hugging Face publishes. Files
the computer already has are copied instead, so that the folder is complete by itself and can be
moved to a computer without internet. Nothing outside the application folder is changed.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections.abc import Callable
from pathlib import Path

from ..downloads import (
    DOWNLOAD_HOST_PREFIX,
    InstallError,
    InstallResult,
    Progress,
    _remove_entries,
    _safe_extract,
    default_platform_ok,
    wheel_is_compatible,
)
from ..i18n import tr
from .module import FONT_FILE, MODEL_FILES, OcrModule, this_python

LOGGER = logging.getLogger("bookscreenshot.ocr")

PYPI_VERSION_JSON = "https://pypi.org/pypi/{name}/{version}/json"
TIMEOUT_SECONDS = 30
MAX_WHEEL_BYTES = 100 * 1024 * 1024
MAX_MODEL_BYTES = 400 * 1024 * 1024

# (PyPI name, the version this feature was verified with, module that proves it is present)
PACKAGES = (
    ("ketab-ocr", "1.8.1", "ketab_ocr"),
    ("numpy", "2.5.5", "numpy"),
    ("onnxruntime", "1.32.0", "onnxruntime"),
    ("opencv-python-headless", "5.1.0.95", "cv2"),
    ("fonttools", "4.69.1", "fontTools"),
    ("pyclipper", "1.4.0", "pyclipper"),
    ("pypdfium2", "5.16.0", "pypdfium2"),
    ("protobuf", "7.37.1", "google.protobuf"),
    ("flatbuffers", "26.12.11", "flatbuffers"),
    # the program has these too, but the folder must be complete on its own
    ("pikepdf", "10.18.5", "pikepdf"),
    ("lxml", "6.2.1", "lxml"),
    ("packaging", "26.4", "packaging"),
)

_GITHUB = "https://github.com/"
# (what, license, where to read it): shown before anything is downloaded
LICENSES = (
    ("ketab-ocr", "Apache-2.0", _GITHUB + "iw4p/ketab-ocr/blob/main/LICENSE"),
    ("Ketab OCR reading models", "Apache-2.0", "https://huggingface.co/iw4p/ketab-ocr"),
    ("numpy", "BSD-3-Clause, with parts under 0BSD, MIT, Zlib, CC0-1.0",
     _GITHUB + "numpy/numpy/blob/main/LICENSE.txt"),
    ("onnxruntime", "MIT", _GITHUB + "microsoft/onnxruntime/blob/main/LICENSE"),
    ("opencv-python-headless", "Apache-2.0; bundled libraries have their own, such as LGPL",
     _GITHUB + "opencv/opencv-python/blob/4.x/LICENSE-3RD-PARTY.txt"),
    ("fonttools", "MIT", _GITHUB + "fonttools/fonttools/blob/main/LICENSE"),
    ("pyclipper", "MIT", _GITHUB + "fonttools/pyclipper/blob/main/LICENSE"),
    ("pypdfium2", "BSD-3-Clause or Apache-2.0; PDFium and its libraries have their own",
     _GITHUB + "pypdfium2-team/pypdfium2#licensing"),
    ("protobuf", "BSD-3-Clause", _GITHUB + "protocolbuffers/protobuf/blob/main/LICENSE"),
    ("flatbuffers", "Apache-2.0", _GITHUB + "google/flatbuffers/blob/master/LICENSE"),
    ("pikepdf", "MPL-2.0", _GITHUB + "pikepdf/pikepdf/blob/main/LICENSE.txt"),
    ("lxml", "BSD-3-Clause; bundled libraries have their own",
     _GITHUB + "lxml/lxml/blob/master/LICENSES.txt"),
    ("packaging", "Apache-2.0 or BSD-2-Clause", _GITHUB + "pypa/packaging/blob/main/LICENSE"),
    ("Vazirmatn (font)", "OFL-1.1", _GITHUB + "rastikerdar/vazirmatn/blob/master/OFL.txt"),
)  # fmt: skip


def license_entries() -> list[tuple[str, str, str]]:
    """(part and version, its license in the interface language, address) for every download."""
    versions = {name: version for name, version, _module in PACKAGES}
    return [
        (
            " ".join(filter(None, (tr(name), versions.get(name)))),
            f"{tr('License')}: {tr(terms)}",
            url,
        )
        for name, terms, url in LICENSES
    ]


MODEL_REPO = "iw4p/ketab-ocr"
MODEL_REVISIONS = ("v1.8.1", "main")  # the files this release was tested with, else the newest
MODEL_URL = "https://huggingface.co/{repo}/resolve/{revision}/{name}"
MODEL_HOSTS = ("huggingface.co", ".hf.co")

FONT_URL = "https://raw.githubusercontent.com/rastikerdar/vazirmatn/v33.003/fonts/ttf/" + FONT_FILE
FONT_SHA256 = "b69fd4c680b8f3f225feabcc655a2c585d97627b8f5f5c0f9985e894069f3a56"
FONT_SIZE = 122752

Opener = Callable[..., object]


class Canceled(Exception):
    """The person stopped the download."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def huggingface_folders() -> list[Path]:
    """Where other programs (such as ketab-ocr used directly) keep the same models."""
    home = Path(os.environ.get("HF_HOME") or Path.home() / ".cache" / "huggingface")
    hub = Path(os.environ.get("HF_HUB_CACHE") or home / "hub")
    repo = hub / ("models--" + MODEL_REPO.replace("/", "--")) / "snapshots"
    return sorted(repo.glob("*")) if repo.is_dir() else []


def _local_copies(name: str, folders: list[Path]):
    for folder in folders:
        for path in (folder / "models" / name, folder / name):
            if path.is_file():
                yield path


def _have_package(site: Path, name: str, version: str) -> bool:
    return (site / f"{name.replace('-', '_')}-{version}.dist-info").is_dir()


def _recorded_digests(source: Path | None) -> dict[str, str]:
    marker = OcrModule(source.parent).read_marker() if source and source.name == "ocr" else None
    return (marker or {}).get("model_sha256", {})


def _copy_packages(source: Path, site: Path) -> None:
    """Take packages from an OCR folder the person chose."""
    folder = source / "site-packages"
    if folder.is_dir() and folder.resolve() != site.resolve():
        shutil.copytree(folder, site, dirs_exist_ok=True)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # noqa: ANN002, ANN003
        return None


def _model_host_ok(url: str) -> bool:
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname or ""
    return parts.scheme == "https" and any(
        host == suffix or host.endswith(suffix if suffix.startswith(".") else "." + suffix)
        for suffix in MODEL_HOSTS
    )


def _stream(
    opener: Opener,
    url: str,
    target: Path,
    *,
    sha256: str | None,
    size: int | None,
    limit: int,
    label: str,
    report: Callable[[float], None],
    allowed: Callable[[str], bool],
    cancel: threading.Event,
) -> None:
    """Download `url` to `target`, checking the size and the digest."""
    if not allowed(url):
        raise InstallError(tr("Refusing to download from an unexpected address."))
    digest = hashlib.sha256()
    received = 0
    target.parent.mkdir(parents=True, exist_ok=True)
    with opener(url, timeout=TIMEOUT_SECONDS) as response, open(target, "wb") as out:
        final = getattr(response, "url", url)
        if not allowed(final):
            raise InstallError(tr("Refusing to download from an unexpected address."))
        total = size or int(response.headers.get("Content-Length") or 0)
        if total > limit:
            raise InstallError(tr("The download is unexpectedly large; installation was canceled."))
        while True:
            if cancel.is_set():
                raise Canceled
            chunk = response.read(256 * 1024)
            if not chunk:
                break
            received += len(chunk)
            if received > limit:
                raise InstallError(
                    tr("The download is unexpectedly large; installation was canceled.")
                )
            digest.update(chunk)
            out.write(chunk)
            if total:
                report(min(1.0, received / total))
    if size and received != size:
        raise InstallError(tr("{label} was not downloaded completely.", label=label))
    if sha256 and digest.hexdigest() != sha256:
        raise InstallError(
            tr("{label} failed its integrity check (SHA-256 mismatch).", label=label)
        )


def _pick_file(metadata: dict, python: tuple[int, int], platform_ok) -> dict:
    """The wheel of one release that fits this computer."""
    for info in metadata.get("urls", []):
        if info.get("yanked") or info.get("packagetype") != "bdist_wheel":
            continue
        if wheel_is_compatible(info["filename"], python, platform_ok):
            return info
    raise InstallError(tr("No compatible build was found on PyPI for this computer."))


def copy_installed(name: str, version: str, site: Path) -> list[str] | None:
    """Copy a package that this computer's Python has, in exactly this version, into `site`.

    Returns the top-level names that were added, or None if it has to be downloaded.
    """
    try:
        found = importlib.metadata.distribution(name)
        if found.version != version or not found.files:
            return None
        files = [f for f in found.files if ".." not in f.parts and not f.is_absolute()
                 and "__pycache__" not in f.parts]  # fmt: skip
        sources = [(f, Path(found.locate_file(f))) for f in files]
        if not sources or not all(source.is_file() for _f, source in sources):
            return None
        if not any(f.parts[0].endswith(".dist-info") for f in files):
            return None
        for relative, source in sources:
            target = site.joinpath(*relative.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
    except (importlib.metadata.PackageNotFoundError, OSError):
        return None
    return sorted({f.parts[0] for f in files})


def system_fonts() -> list[Path]:
    """Where the EPUB's font may already be installed."""
    folders = []
    if os.environ.get("WINDIR"):
        folders.append(Path(os.environ["WINDIR"]) / "Fonts")
    if os.environ.get("LOCALAPPDATA"):
        folders.append(Path(os.environ["LOCALAPPDATA"]) / "Microsoft" / "Windows" / "Fonts")
    return [folder / FONT_FILE for folder in folders]


def _model_expected(opener: Opener, url: str) -> tuple[str | None, int | None]:
    """(sha256, size) that Hugging Face publishes for a file, from the first response."""
    probe = urllib.request.build_opener(_NoRedirect())
    request = urllib.request.Request(url, method="HEAD")
    try:
        response = probe.open(request, timeout=TIMEOUT_SECONDS)
        headers = response.headers
    except urllib.error.HTTPError as exc:
        if exc.code not in (301, 302, 303, 307, 308):
            raise
        headers = exc.headers
    etag = (headers.get("X-Linked-Etag") or "").strip('"')
    size = headers.get("X-Linked-Size")
    sha = etag if len(etag) == 64 and all(c in "0123456789abcdef" for c in etag) else None
    return sha, int(size) if size and size.isdigit() else None


def install_ocr(
    module: OcrModule,
    progress: Progress = lambda _message, _fraction: None,
    *,
    opener: Opener = urllib.request.urlopen,
    expected_for_model: Callable[[str], tuple[str | None, int | None]] | None = None,
    python: tuple[int, int] = (sys.version_info[0], sys.version_info[1]),
    platform_ok: Callable[[str], bool] = default_platform_ok,
    local: Callable[[str, str, Path], list[str] | None] = copy_installed,
    check: Callable[[OcrModule], str] | None = None,
    cancel: threading.Event | None = None,
    source: Path | None = None,
    search: list[Path] | None = None,
) -> InstallResult:
    """Get and check everything, then prove the module starts.

    `source` is an OCR folder the person already has. Files that are already on the computer
    are used instead of downloading them. Canceling, or losing the connection, keeps what was
    finished for next time; any other failure removes the folder.
    """
    cancel = cancel or threading.Event()
    search = huggingface_folders() if search is None else search
    if source is not None:
        source = Path(source)
        if (source / "ocr" / "installed.json").is_file():  # "Modules" was chosen
            source = source / "ocr"
        search = [source, *search]
    expected_for_model = expected_for_model or (lambda url: _model_expected(opener, url))
    check = check or selftest
    staging = module.root / ".staging"
    previous = module.read_marker()
    installed: list[str] = list((previous or {}).get("installed", []))
    digests: dict[str, str] = {}
    try:
        wanted = list(PACKAGES)
        if module.made_for():  # packages built for another Python are of no use
            shutil.rmtree(module.site, ignore_errors=True)
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True, exist_ok=True)
        module.site.mkdir(parents=True, exist_ok=True)
        if source is not None:
            progress(tr("Copying your files…"), 0.0)
            if not OcrModule(source.parent).made_for() or source.name != "ocr":
                _copy_packages(source, module.site)
        wanted_here = []
        for name, version, mod in wanted:
            if _have_package(module.site, name, version):
                continue
            progress(tr("Copying your files…"), 0.0)
            copied = local(name, version, module.site)
            if copied is None:
                wanted_here.append((name, version, mod))
            else:
                installed.extend(copied)

        # packages: 0 to 0.30 (the models are the larger part of the work: 0.30 to 0.94)
        plan: list[tuple[str, str, dict]] = []
        for index, (name, version, _mod) in enumerate(wanted_here):
            step = 0.04 * index / max(1, len(wanted_here))
            progress(tr("Looking up {name} on PyPI…", name=name), 0.01 + step)
            url = PYPI_VERSION_JSON.format(name=name, version=version)
            with opener(url, timeout=TIMEOUT_SECONDS) as response:
                metadata = json.loads(response.read().decode("utf-8"))
            plan.append((name, version, _pick_file(metadata, python, platform_ok)))
        for index, (name, version, info) in enumerate(plan):
            label = f"{name} {version}"
            base, span = 0.05 + 0.25 * index / len(plan), 0.25 / len(plan)
            if cancel.is_set():
                raise Canceled
            wheel = staging / info["filename"]
            _stream(
                opener, info["url"], wheel, sha256=info["digests"]["sha256"],
                size=int(info.get("size") or 0) or None, limit=MAX_WHEEL_BYTES, label=label,
                report=lambda f, b=base, s=span, lb=label: progress(
                    tr("Downloading {label}…", label=lb), b + s * f),
                allowed=lambda u: u.startswith(DOWNLOAD_HOST_PREFIX), cancel=cancel,
            )  # fmt: skip
            unpack = staging / f"unpacked_{index}"
            with zipfile.ZipFile(wheel) as archive:
                names = _safe_extract(archive, unpack)
            _remove_entries(module.site, names)
            for entry in names:
                shutil.move(str(unpack / entry), str(module.site / entry))
            installed.extend(names)
            wheel.unlink(missing_ok=True)

        # models
        sizes: dict[str, int] = {}
        for index, name in enumerate(MODEL_FILES):
            base, span = 0.30 + 0.64 * index / len(MODEL_FILES), 0.64 / len(MODEL_FILES)
            label = Path(name).name
            if cancel.is_set():
                raise Canceled
            target = module.models / name
            target.parent.mkdir(parents=True, exist_ok=True)
            last_error: Exception | None = None
            have = [target] if target.is_file() else []
            have += list(_local_copies(name, search))
            found = False
            for revision in MODEL_REVISIONS:
                url = MODEL_URL.format(repo=MODEL_REPO, revision=revision, name=name)
                try:
                    sha, size = expected_for_model(url)
                    match = next((p for p in have if sha and _sha256(p) == sha), None)
                    if match:
                        if match != target:
                            shutil.copyfile(match, target)
                    else:
                        part = staging / "models" / name
                        _stream(
                            opener, url, part, sha256=sha, size=size, limit=MAX_MODEL_BYTES,
                            label=label, allowed=_model_host_ok, cancel=cancel,
                            report=lambda f, b=base, s=span, lb=label: progress(
                                tr("Downloading the reading model {label}…", label=lb),
                                b + s * f),
                        )  # fmt: skip
                        shutil.move(str(part), str(target))
                    found = True
                    break
                except urllib.error.HTTPError as exc:
                    last_error = exc
                    if exc.code != 404:
                        raise
                except (urllib.error.URLError, TimeoutError, ConnectionError):
                    # offline: check against what the chosen folder recorded, if it did
                    known = _recorded_digests(source).get(name)
                    mine = next((p for p in have if not known or _sha256(p) == known), None)
                    if mine is None:
                        raise
                    if mine.resolve() != target.resolve():
                        shutil.copyfile(mine, target)
                    found = True
                    break
            if not found:
                raise last_error or InstallError(tr("The model files could not be found."))
            sizes[name] = target.stat().st_size
            digests[name] = _sha256(target)

        # font for the EPUB
        progress(tr("Downloading the Persian font…"), 0.95)
        font_part = staging / FONT_FILE
        have_font = [module.fonts / FONT_FILE]
        if source is not None:
            have_font.append(source / "fonts" / FONT_FILE)
        have_font += system_fonts()
        ready = next((p for p in have_font if p.is_file() and _sha256(p) == FONT_SHA256), None)
        if ready:
            shutil.copyfile(ready, font_part)
        else:
            _stream(
            opener, FONT_URL, font_part, sha256=FONT_SHA256, size=FONT_SIZE, limit=5 * 1024 * 1024,
            label="Vazirmatn", report=lambda _f: None,
            allowed=lambda u: urllib.parse.urlsplit(u).hostname == "raw.githubusercontent.com",
            cancel=cancel,
            )  # fmt: skip
        module.fonts.mkdir(parents=True, exist_ok=True)
        shutil.move(str(font_part), str(module.fonts / FONT_FILE))

        progress(tr("Checking that the OCR module starts…"), 0.97)
        versions = check(module)
        module.write_marker(
            {"packages": {n: v for n, v, _ in wanted}, "installed": installed,
             "models": sizes, "model_sha256": digests, "versions": versions,
             "python": this_python(), "complete": True}
        )  # fmt: skip
        progress(tr("Done"), 1.0)
        return InstallResult(True, tr("The OCR module is installed and ready."))
    except Canceled:
        return InstallResult(False, tr("Canceled."))
    except InstallError as exc:
        message = str(exc)
    except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
        message = tr(
            "Could not reach the download server ({reason}). Check your internet "
            "connection and try again.", reason=getattr(exc, "reason", exc),
        )  # fmt: skip
        return InstallResult(False, message)
    except (OSError, zipfile.BadZipFile, json.JSONDecodeError, KeyError) as exc:
        message = tr("Installation failed: {__name__}: {exc}", __name__=type(exc).__name__, exc=exc)
    except Exception as exc:  # never let an install problem escape into the app
        LOGGER.exception("Unexpected error while installing the OCR module")
        message = tr("Installation failed: {__name__}: {exc}", __name__=type(exc).__name__, exc=exc)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    if previous is None:  # never throw away a folder that was there before
        uninstall(module)
    LOGGER.warning("OCR module installation failed: %s", message)
    return InstallResult(False, message)


def uninstall(module: OcrModule) -> None:
    """Remove everything the module put on the disk."""
    shutil.rmtree(module.root, ignore_errors=True)


def selftest(module: OcrModule) -> str:
    """Start the worker once, to prove that every package loads. Returns what it reports."""
    from .runner import worker_environment

    command = module.worker_command() + ["--site", str(module.site), "--selftest"]
    kwargs: dict = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    done = subprocess.run(
        command, capture_output=True, text=True, timeout=180,
        env=worker_environment(), **kwargs,
    )  # fmt: skip
    if done.returncode != 0:
        detail = (done.stderr or done.stdout or "").strip().splitlines()[-3:]
        raise InstallError(
            tr("The package was installed but could not be used ({error}).",
               error=" ".join(detail) or done.returncode)
        )  # fmt: skip
    return done.stdout.strip()
