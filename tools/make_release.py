r"""Build the program folder and zip it for GitHub.

    py tools\make_release.py              build with PyInstaller, then zip
    py tools\make_release.py --no-build   zip an existing build

The zip is named after the version (BookScreenshot-1.0.0.zip) and holds ONE folder of the
same name with the program inside, so unzipping never spreads files over the current folder.
Files the program makes while it runs (settings, logs, captures...) are left out.
"""

from __future__ import annotations

import subprocess
import sys
import zipfile
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import bookscreenshot  # noqa: E402

# made by the program next to its exe when it has been started from the build folder
RUNTIME_FOLDERS = {"config", "logs", "Captures", "Screenshots", "sessions", "Modules", "watermarks"}


def build() -> None:
    command = [sys.executable, "-m", "PyInstaller", "--clean", "--noconfirm", "BookScreenshot.spec"]
    subprocess.run(command, cwd=ROOT, check=True)


# packages whose license texts go into the zip (see THIRD-PARTY-NOTICES.md)
BUNDLED = (
    "pillow", "pyautogui", "pyscreeze", "pytweening", "pygetwindow", "pyrect", "pynput", "six",
    "img2pdf", "pikepdf", "lxml", "packaging", "pyinstaller", "pypdf", "miniaudio", "cffi",
    "pycparser",
)  # fmt: skip


def license_files() -> list[tuple[Path, str]]:
    """(file on this computer, name inside the zip) for every license that goes with a release."""
    found = [(ROOT / name, name) for name in ("LICENSE", "THIRD-PARTY-NOTICES.md")]
    python = Path(sys.base_prefix) / "LICENSE.txt"
    if python.is_file():
        found.append((python, "licenses/Python.txt"))
    for path in sorted(Path(sys.base_prefix).glob("tcl/*/license.terms")):
        found.append((path, f"licenses/{path.parent.name}.txt"))
    # texts kept in the repository: GPL/LGPL, and packages that ship none
    kept = sorted((ROOT / "licenses").glob("*.txt"))
    found += [(path, f"licenses/{path.name}") for path in kept]
    for name in BUNDLED:
        try:
            files = metadata.files(name) or []
        except metadata.PackageNotFoundError:
            continue
        texts = [f for f in files if f.name.upper().startswith(("LICENSE", "LICENSE", "COPYING"))]
        for file in texts:
            found.append((Path(file.locate()), f"licenses/{name}-{file.name}"))
        if not texts and not any(path.name.startswith(name) for path in kept):
            print(f"note: {name} ships no license file; add its text to the zip by hand")
    return [(path, name) for path, name in found if path.is_file()]


def make_zip(dist: Path, stem: str) -> Path:
    """Zip dist/<stem>/ as dist/<stem>.zip with the folder <stem>/ at the top of the zip."""
    folder = dist / stem
    if not (folder / f"{stem}.exe").is_file() and not any(folder.glob(f"{stem}*")):
        raise SystemExit(f"{folder} has no program in it: build first.")
    target = dist / f"{stem}.zip"
    target.unlink(missing_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(folder.rglob("*")):
            relative = path.relative_to(folder)
            if relative.parts[0] in RUNTIME_FOLDERS or not path.is_file():
                continue
            archive.write(path, Path(stem) / relative)
        for source, name in license_files():
            archive.write(source, Path(stem) / name)
    return target


def main(argv: list[str]) -> int:
    if "--no-build" not in argv:
        build()
    stem = bookscreenshot.executable_stem()
    target = make_zip(ROOT / "dist", stem)
    print(f"{target}  ({target.stat().st_size / 1024 / 1024:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
