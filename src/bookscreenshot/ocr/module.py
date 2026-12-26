"""Where the OCR module lives and whether it is ready to use."""

from __future__ import annotations

import json
import sys
import sysconfig
from pathlib import Path

FORMAT = 1
MODEL_FILES = (
    "models/v10.onnx",
    "book/lines.onnx",
    "book/layout.onnx",
    "book/couplets.onnx",
    "book/english.onnx",
    "book/tables.onnx",
)
FONT_FILE = "Vazirmatn-Regular.ttf"


def this_python() -> str:
    """What the folder's packages must fit: the Python version and the kind of computer."""
    return f"{sys.version_info[0]}.{sys.version_info[1]} {sysconfig.get_platform()}"


class OcrModule:
    """The folder `Modules/ocr` and what it holds."""

    def __init__(self, modules_dir: Path):
        self.root = Path(modules_dir) / "ocr"
        self.site = self.root / "site-packages"
        self.models = self.root / "models"
        self.fonts = self.root / "fonts"
        self.marker = self.root / "installed.json"

    def read_marker(self) -> dict | None:
        try:
            data = json.loads(self.marker.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) and data.get("format") == FORMAT else None

    def write_marker(self, data: dict) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        text = json.dumps({"format": FORMAT, **data}, indent=2, ensure_ascii=False)
        self.marker.write_text(text, encoding="utf-8")

    def is_installed(self) -> bool:
        """A complete folder for this Python, with the model files all still there."""
        marker = self.read_marker()
        if not marker or not marker.get("complete") or marker.get("python") != this_python():
            return False
        sizes = marker.get("models", {})
        for name in MODEL_FILES:
            path = self.models / name
            try:
                if not path.is_file() or path.stat().st_size != sizes.get(name):
                    return False
            except OSError:
                return False
        return True

    def made_for(self) -> str:
        """The other Python the folder was made for, or "" if that is not the problem."""
        made = (self.read_marker() or {}).get("python", "")
        return "" if made == this_python() else made

    def font_path(self) -> Path | None:
        path = self.fonts / FONT_FILE
        return path if path.is_file() else None

    def disk_size(self) -> int:
        total = 0
        for path in self.root.rglob("*") if self.root.is_dir() else ():
            try:
                if path.is_file():
                    total += path.stat().st_size
            except OSError:
                pass
        return total

    def worker_command(self) -> list[str]:
        """The command that starts the worker (the packaged program runs itself)."""
        if getattr(sys, "frozen", False):
            return [sys.executable, "--ocr-worker"]
        return [sys.executable, "-m", "bookscreenshot.ocr.worker"]
