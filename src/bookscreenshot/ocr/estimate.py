"""Roughly how long reading takes and how much room it needs.

The text files' sizes come from one real book of 214 pages; the time starts from the same run
(on a Ryzen 5 5600X) and is replaced by this computer's own speed after its first book.
"""

from __future__ import annotations

from dataclasses import dataclass

from .. import sizing

SECONDS_PER_PAGE = 1.5
SPEED_PREF = "ocr_seconds_per_page"
_TEXT_KB = {"epub": 3.0, "docx": 2.5, "md": 2.0, "html": 2.5}  # per page
_EPUB_EXTRA = 400 * sizing.KB  # font and cover
_SCAN_KB = 200  # the page picture kept while working


@dataclass(frozen=True)
class OcrEstimate:
    minutes: int
    final_bytes: int
    peak_bytes: int


def estimate(
    pages: int, formats: tuple[str, ...], keep: bool, picture_bytes: int,
    seconds_per_page: float = SECONDS_PER_PAGE,
) -> OcrEstimate:  # fmt: skip
    """`picture_bytes` is one captured page; a PDF of the pages is about that much per page."""
    text = sum(_TEXT_KB.get(f, 0) for f in formats) * sizing.KB * pages
    text += _EPUB_EXTRA if "epub" in formats else 0
    pdf = picture_bytes * pages
    working = pdf + _SCAN_KB * sizing.KB * pages
    final = text + (pdf if "pdf" in formats else 0) + (working if keep else 0)
    peak = text + working + pdf  # the input PDF, page pictures and searchable PDF at once
    minutes = max(1, round(pages * seconds_per_page / 60))
    return OcrEstimate(minutes, int(final), int(max(peak, final)))
