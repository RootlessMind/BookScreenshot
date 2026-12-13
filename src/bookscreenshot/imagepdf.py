"""Make a PDF from a folder of images (optionally with watermarks)."""

from __future__ import annotations

import os
import re
from pathlib import Path

IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp", ".gif")


def natural_key(name: str) -> list[object]:
    """Sort key where numbers count by value: page_2 comes before page_10."""
    return [int(part) if part.isdigit() else part.casefold() for part in re.split(r"(\d+)", name)]


def list_images(folder: str | Path) -> list[str]:
    """Image files directly inside `folder`, in natural file-name order."""
    try:
        entries = [e for e in Path(folder).iterdir() if e.is_file()]
    except OSError:
        return []
    images = [str(e) for e in entries if e.suffix.lower() in IMAGE_EXTENSIONS]
    return sorted(images, key=lambda path: natural_key(os.path.basename(path)))
