"""Saving screenshots: folder, file names, formats, watermarks."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PIL import Image

from .. import watermark as wm
from ..paths import application_directory
from .screens import Rect

FORMATS = ("PNG", "JPEG")


def default_folder() -> Path:
    """"Screenshots" beside the program (the exe, or the project folder when run from source)."""
    return application_directory() / "Screenshots"


def resolve_folder(configured: object) -> Path:
    text = str(configured or "").strip()
    return Path(text) if text else default_folder()


def timestamp_stem(now: datetime | None = None) -> str:
    return (now or datetime.now()).strftime("Screenshot_%Y%m%d_%H%M%S")


def unique_path(folder: Path, stem: str, extension: str) -> Path:
    """`stem.ext`, or `stem_2.ext`, `stem_3.ext`... if that name is taken."""
    path = folder / f"{stem}{extension}"
    number = 2
    while path.exists():
        path = folder / f"{stem}_{number}{extension}"
        number += 1
    return path


FORMAT_EXTENSIONS = {"PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp"}


def normalize_format(fmt: str) -> str:
    """"PNG", "JPEG" or "WEBP" (anything unknown is PNG)."""
    name = str(fmt).upper()
    if name == "JPG":
        return "JPEG"
    return name if name in FORMAT_EXTENSIONS else "PNG"


def extension_for(fmt: str) -> str:
    return FORMAT_EXTENSIONS[normalize_format(fmt)]


def save_image(
    image: Image.Image, folder: Path, fmt: str, quality: int, stem: str | None = None
) -> Path:
    """Write the picture into `folder` (created if needed) and return the new file's path."""
    fmt = normalize_format(fmt)
    folder.mkdir(parents=True, exist_ok=True)
    path = unique_path(folder, stem or timestamp_stem(), extension_for(fmt))
    write_image(image, path, fmt, quality)
    return path


def write_image(image: Image.Image, path: Path, fmt: str, quality: int) -> None:
    """Write to an exact path; the format follows `fmt` (JPEG has no transparency)."""
    fmt = normalize_format(fmt)
    if fmt == "JPEG":
        image.convert("RGB").save(path, "JPEG", quality=int(quality), subsampling=0, optimize=True)
    elif fmt == "WEBP":
        image.convert("RGB").save(path, "WEBP", quality=int(quality), method=4)
    else:
        image.save(path, "PNG")


def format_from_path(path: str | Path, default: str = "PNG") -> str:
    suffix = Path(path).suffix.lower()
    if suffix in (".jpg", ".jpeg"):
        return "JPEG"
    if suffix == ".webp":
        return "WEBP"
    if suffix == ".png":
        return "PNG"
    return default


def crop_to(image: Image.Image, rect: Rect | None) -> Image.Image:
    """`rect` (left, top, right, bottom) of the picture, kept inside it."""
    if rect is None:
        return image
    left, top = max(0, int(rect[0])), max(0, int(rect[1]))
    right, bottom = min(image.width, int(rect[2])), min(image.height, int(rect[3]))
    if right - left < 1 or bottom - top < 1:
        return image
    return image.crop((left, top, right, bottom))


def apply_watermarks(image: Image.Image, rules: list[wm.WatermarkRule]) -> Image.Image:
    """Every ticked watermark on a single picture (the page choice does not matter here)."""
    ticked = [rule for rule in rules if rule.enabled]
    return wm.apply_rules(image, ticked) if ticked else image
