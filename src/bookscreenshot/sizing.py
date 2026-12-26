"""How big captures and screenshots will be, and whether the drive has room for them.

The numbers are estimates: a picture's real size depends on what is on it. They come from one
few tables measured on real sample pages, so they are easy to correct.
"""

from __future__ import annotations

import math
import os
import shutil
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from .i18n import tr

KB = 1024
MB = 1024 * KB
GB = 1024 * MB

# Measured on the two white-background sample pages (JPEG and WebP at quality 95).
SMALL_PIXELS = 576 * 853
LARGE_PIXELS = 1080 * 1599
REFERENCE_PIXELS = LARGE_PIXELS  # a typical page, used when there is no profile
# KB per page at the small and the large size: the picture file, and what the page adds to a PDF
PICTURE_KB: dict[str, tuple[float, float]] = {
    "PNG": (175.0, 489.0), "JPEG": (133.0, 281.0), "WEBP": (91.0, 187.0),
}  # fmt: skip
PDF_KB: dict[str, tuple[float, float]] = {
    "PNG": (144.0, 399.0), "JPEG": (111.0, 237.0), "WEBP": (214.0, 531.0),
}  # fmt: skip
# Size at each quality setting relative to 95: both sample pages saved again with the app's own
# encoder settings, and the two results averaged.
QUALITY_SHAPE: dict[str, dict[int, float]] = {
    "JPEG": {100: 1.655, 95: 1.0, 90: 0.748, 85: 0.617, 80: 0.539},
    "WEBP": {100: 1.238, 95: 1.0, 90: 0.785, 85: 0.650, 80: 0.555},
}
SAFETY_FACTOR = 1.10  # ask for 10 % more than the estimate before saying "enough room"
SAFETY_BYTES = 50 * MB  # ...and never less than this much spare

FORMATS = ("PNG", "JPEG", "WEBP")


def normalize_format(fmt: str) -> str:
    name = str(fmt).upper()
    if name == "JPG":
        return "JPEG"
    return name if name in FORMATS else "PNG"


def quality_factor(fmt: str, quality: int) -> float:
    """How big a picture is at `quality`, compared with quality 95 (1.0 for PNG)."""
    table = QUALITY_SHAPE.get(normalize_format(fmt))
    if not table:
        return 1.0
    points = sorted(table)
    if quality >= points[-1]:
        return table[points[-1]]
    if quality <= points[0]:
        return table[points[0]]
    upper = next(p for p in points if p >= quality)
    lower = max(p for p in points if p <= quality)
    if upper == lower:
        return table[lower]
    return table[lower] + (table[upper] - table[lower]) * (quality - lower) / (upper - lower)


def _kb_at(sample: tuple[float, float], pixels: int) -> float:
    """KB for a page of `pixels` pixels: the curve KB = a * pixels ** b through both samples.

    b is below 1: a bigger rendering of a page needs fewer bytes for each pixel."""
    small, large = sample
    power = math.log(large / small) / math.log(LARGE_PIXELS / SMALL_PIXELS)
    return small * (max(1, pixels) / SMALL_PIXELS) ** power


def page_bytes(fmt: str, quality: int, pixels: int = REFERENCE_PIXELS) -> int:
    """Estimated file size of one picture of `pixels` pixels."""
    name = normalize_format(fmt)
    kb = _kb_at(PICTURE_KB[name], pixels) * quality_factor(name, quality)
    return max(1, round(kb * KB))


def pdf_page_bytes(fmt: str, quality: int, pixels: int = REFERENCE_PIXELS) -> int:
    """Estimated size one picture adds to a PDF. A PDF cannot hold WebP, so WebP pages are
    stored as plain pixels there and are much bigger than the WebP files; PNG pages do not
    depend on the quality setting either."""
    name = normalize_format(fmt)
    factor = quality_factor(name, quality) if name == "JPEG" else 1.0
    return max(1, round(_kb_at(PDF_KB[name], pixels) * factor * KB))


@dataclass(frozen=True)
class CaptureEstimate:
    pages: int
    images: int  # all the pictures together
    pdf: int  # the PDF (0 when no PDF is made)
    keep_images: bool

    @property
    def final(self) -> int:
        """What stays on the drive when everything is done."""
        return self.pdf + (self.images if (self.keep_images or not self.pdf) else 0)

    @property
    def peak(self) -> int:
        """What is on the drive at the busiest moment (pictures and PDF together)."""
        return self.images + self.pdf


def estimate_capture(
    pages: int, fmt: str, quality: int, pixels: int, make_pdf: bool, keep_images: bool
) -> CaptureEstimate:  # fmt: skip
    pages = max(0, int(pages))
    images = pages * page_bytes(fmt, quality, pixels)
    pdf = pages * pdf_page_bytes(fmt, quality, pixels) if make_pdf else 0
    return CaptureEstimate(pages, images, pdf, keep_images)


@dataclass(frozen=True)
class Shortfall:
    """A drive that may be too full: `needed` bytes are wanted there, `free` are left."""

    folder: str
    needed: int
    free: int


def _existing_parent(path: str | Path) -> Path | None:
    current = Path(path)
    for candidate in (current, *current.parents):
        try:
            if candidate.exists():
                return candidate
        except OSError:
            continue
    return None


def free_bytes(path: str | Path) -> int | None:
    """Free space of the drive that holds `path` (which need not exist yet); None if unknown."""
    base = _existing_parent(path)
    if base is None:
        return None
    try:
        return int(shutil.disk_usage(base).free)
    except OSError:
        return None


def same_drive(first: str | Path, second: str | Path) -> bool:
    a, b = _existing_parent(first), _existing_parent(second)
    if a is None or b is None:
        return False
    try:
        return os.stat(a).st_dev == os.stat(b).st_dev
    except OSError:
        return os.path.splitdrive(str(a))[0].lower() == os.path.splitdrive(str(b))[0].lower()


def wanted(estimate: int) -> int:
    """The free space to ask for so that `estimate` bytes fit with some spare."""
    return max(int(estimate * SAFETY_FACTOR), estimate + SAFETY_BYTES) if estimate > 0 else 0


def check_space(
    estimate: CaptureEstimate, images_folder: str | Path, pdf_folder: str | Path | None = None,
    extra: int = 0,
) -> list[Shortfall]:  # fmt: skip
    """The drives that look too full for this capture (an empty list means there is room).

    The pictures and the PDF are on the same drive when no separate PDF folder is chosen.
    `extra` is what else will be written where the PDF goes (the files made by reading the text)."""
    pdf_folder = pdf_folder or images_folder
    needs: list[tuple[str, int]] = []
    if estimate.pdf and not same_drive(images_folder, pdf_folder):
        needs.append((str(images_folder), estimate.images))
        needs.append((str(pdf_folder), estimate.pdf + extra))
    elif extra and not same_drive(images_folder, pdf_folder):
        needs.append((str(images_folder), estimate.peak))
        needs.append((str(pdf_folder), extra))
    else:
        needs.append((str(images_folder), estimate.peak + extra))
    problems = []
    for folder, amount in needs:
        free = free_bytes(folder)
        if free is not None and amount > 0 and free < wanted(amount):
            problems.append(Shortfall(folder, wanted(amount), free))
    return problems


def check_single(size: int, folder: str | Path) -> list[Shortfall]:
    """Room for one file of about `size` bytes in `folder`."""
    free = free_bytes(folder)
    if free is not None and size > 0 and free < wanted(size):
        return [Shortfall(str(folder), wanted(size), free)]
    return []


def format_size(count: float) -> str:
    """"850 KB", "1.2 MB", "3.4 GB"."""
    if count >= GB:
        return f"{count / GB:.1f} {tr('GB')}"
    if count >= MB:
        number = f"{count / MB:.1f}" if count < 100 * MB else f"{count / MB:.0f}"
        return f"{number} {tr('MB')}"
    return f"{max(1, round(count / KB))} {tr('KB')}"


def drive_label(folder: str | Path) -> str:
    """"D:" on Windows ("" where paths have no drive letter)."""
    return os.path.splitdrive(str(folder))[0]


def shortfall_text(problems: Sequence[Shortfall]) -> str:
    """Plain wording for the "not enough space" prompt."""
    lines = []
    for item in problems:
        lines.append(
            tr(
                '{drive} needs about {needed}, but only {free} is '
                'free.\n({folder})'
            , drive=drive_label(
                item.folder
            ) or tr(
                'The drive'
            ), needed=format_size(item.needed),
            free=format_size(item.free), folder=item.folder)  # fmt: skip
        )
    return "\n\n".join(lines)


def _free_text(folder: str | Path) -> str:
    free = free_bytes(folder)
    if free is None:
        return ""
    drive = drive_label(folder)
    text = tr("{size} free", size=format_size(free))
    return text + (" " + tr("on {drive}", drive=drive) if drive else "")


def capture_summary(
    estimate: CaptureEstimate, images_folder: str | Path, pdf_folder: str | Path | None = None
) -> tuple[str, bool]:  # fmt: skip
    """The one-line size estimate for the Capture tab and whether the drive looks too full."""
    parts = [tr("pictures {size}", size=format_size(estimate.images))]
    if estimate.pdf:
        parts.append(f"PDF {format_size(estimate.pdf)}")
    text = tr("Estimated size:") + "  " + tr(", ").join(parts)
    space = _free_text(images_folder)
    if estimate.pdf and pdf_folder and not same_drive(images_folder, pdf_folder):
        pdf_space = _free_text(pdf_folder)
        space = "  ·  ".join(
            part for part in (space, tr("PDF drive: {space}", space=pdf_space)) if part
        )  # fmt: skip
    if space:
        text += "  ·  " + space
    low = bool(check_space(estimate, images_folder, pdf_folder))
    return (tr("Not enough free space.") + "  " + text if low else text), low


def picture_summary(
    fmt: str, quality: int, pixels: int, folder: str | Path, label: str = ""
) -> str:
    """One line for the Screenshot tab: how big a picture is and how much room is left."""
    text = tr(
        "{what} is about {size}", what=label or tr("A full-screen picture"),
        size=format_size(page_bytes(fmt, quality, pixels)),
    )
    space = _free_text(folder)
    return text + (f"  ·  {space}" if space else "")
