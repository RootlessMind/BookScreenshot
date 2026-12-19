"""Parsing and validation of user-entered values (no Tk dependency)."""

from __future__ import annotations

import re

from ..i18n import tr


def parse_pause_pages(text: str, total_pages: int) -> tuple[tuple[int, ...], str]:
    """Parse "50, 120, 300" into sorted unique page numbers.

    The capture pauses *after* each listed page, so every number must be at least 1
    and below the total (pausing after the last page would be pointless).
    Returns (pages, error); `error` is empty when the text is valid.
    """
    tokens = [token for token in re.split(r"[,;\s]+", text.strip()) if token]
    pages: set[int] = set()
    for token in tokens:
        if not token.isdigit():
            return (), tr(
                '“{token}” is not a valid page number. Use numbers like 50, '
                '120, 300.'
            , token=token)
        if int(token) == 0:
            continue  # "0" used to mean "never pause"; keep accepting it
        pages.add(int(token))
    too_high = sorted(page for page in pages if page >= total_pages)
    if too_high:
        return (), (
            tr(
                'Pause pages must be lower than the total number of pages '
                '({total}); {page} is too high.'
            , total=total_pages, page=too_high[0])
        )
    return tuple(sorted(pages)), ""


CORNER_MARGIN_PX = 3


def in_corner(x: int, y: int, width: int, height: int, margin: int = CORNER_MARGIN_PX) -> bool:
    """True when the pointer is in any of the four screen corners."""
    return (x <= margin or x >= width - 1 - margin) and (y <= margin or y >= height - 1 - margin)


def digit_count(number: int) -> int:
    return len(str(max(1, int(number))))


def dynamic_turn_x(x0: int, step: int, book_total_pages: int, current_page: int) -> int:
    """X of a next-page button that shifts with the page numbers shown next to it.

    `x0` is the position for a book under 10 pages. The measured positions for Ketabrah
    EPUB/Text (x0=930, step=-2) walk down by one `step` through these states, in order:

        total 1 digit                                    930
        total 2 digits: current 1 digit / 2 digits       928 / 926
        total 3 digits: current 1 / 2 / 3 digits         924 / 922 / 920
        total 4 digits: current 1 / 2 / 3 / 4 digits     918 / 916 / 914 / 912   (extrapolated)

    i.e. state number = (total_digits - 1) * total_digits / 2 + (current_digits - 1).
    """
    total = max(book_total_pages, current_page, 1)
    total_digits, current_digits = digit_count(total), digit_count(current_page)
    state = (total_digits - 1) * total_digits // 2 + (current_digits - 1)
    return x0 + step * state


def moving_turn_x(moving: dict, book_total_pages: int, current_page: int) -> int:
    """Next-page X for a profile with a `turn_dynamic` entry.

    New style (Ketabrah EPUB/Text):
    {"starts": [x for books of 1-9, 10-99, 100-999 pages], "step": -3, "extra_step": -3}.
    The button starts at the position for the book's length and moves by `step` each time the
    current page gains a digit (9 -> 10, 99 -> 100). A book of more than 999 pages starts
    `extra_step` further for every digit beyond three.

    Old style ({"x0", "step"}, used by profiles saved earlier) goes through `dynamic_turn_x`.
    """
    if "starts" not in moving:
        x0, step = int(moving["x0"]), int(moving["step"])
        return dynamic_turn_x(x0, step, book_total_pages, current_page)
    starts = [int(value) for value in moving["starts"]]
    step = int(moving["step"])
    extra = int(moving.get("extra_step", step))
    total = max(book_total_pages, current_page, 1)
    total_digits, current_digits = digit_count(total), digit_count(current_page)
    if total_digits <= len(starts):
        start = starts[total_digits - 1]
    else:
        start = starts[-1] + extra * (total_digits - len(starts))
    return start + step * (current_digits - 1)


def shift_moving(moving: dict, delta: int) -> dict:
    """Copy of a `turn_dynamic` entry with every position moved `delta` pixels (recalibration)."""
    shifted = dict(moving)
    if "starts" in shifted:
        shifted["starts"] = [int(value) + delta for value in shifted["starts"]]
    else:
        shifted["x0"] = int(shifted["x0"]) + delta
    return shifted




def compose_name(base: str, profile_name: str, mode: str, separator: str = " - ") -> str:
    """Add the profile name before or after a capture/PDF name (mode: off, before, after)."""
    base, profile_name = base.strip(), profile_name.strip()
    if mode == "before" and profile_name:
        return f"{profile_name}{separator}{base}" if base else profile_name
    if mode == "after" and profile_name:
        return f"{base}{separator}{profile_name}" if base else profile_name
    return base


# ---- hiding / removing profiles ---------------------------------------------------------------


def profile_key(kind: str, name: str) -> str:
    """Stable id of a profile in the hidden / removed lists, e.g. "builtin:Fidibo PDF"."""
    return f"{kind}:{name}"


def filter_profiles(
    entries: list[tuple[str, dict]], hidden: set[str] | list[str], removed: set[str] | list[str]
) -> list[tuple[str, dict]]:
    """Entries that should appear in the profile list (hidden and removed ones left out)."""
    skip = set(hidden) | set(removed)
    return [
        (kind, profile)
        for kind, profile in entries
        if profile_key(kind, str(profile.get("name", ""))) not in skip
    ]


# ---- profile colors and the grouped profile list ---------------------------------------------

# The color of each reader app's icon. Taaghche's own icon is close to Fidibo's, so it gets orange.
READER_COLORS = {"fidibo": "#28c5cc", "taaghche": "#f08a24", "ketabrah": "#75a751"}


def normalize_hex(value: object) -> str | None:
    """'#RRGGBB' / 'RRGGBB' / '#RGB' -> '#rrggbb', or None if it is not a color."""
    text = str(value or "").strip().lstrip("#").lower()
    if len(text) == 3 and all(c in "0123456789abcdef" for c in text):
        text = "".join(c * 2 for c in text)
    if len(text) == 6 and all(c in "0123456789abcdef" for c in text):
        return "#" + text
    return None


def reader_color(reader: object) -> str | None:
    return READER_COLORS.get(str(reader or "").strip().casefold())


def profile_color(profile: dict) -> str | None:
    """The profile's own color, else its reader's icon color, else None."""
    return normalize_hex(profile.get("color")) or reader_color(profile.get("reader"))


def profile_sort_key(entry: tuple[str, dict]) -> tuple[str, str]:
    profile = entry[1]
    return str(profile.get("reader", "")).casefold(), str(profile.get("name", "")).casefold()


def profile_rows(entries: list[tuple[str, dict]]) -> list[tuple[str, int | None]]:
    """Rows of the profile drop-down: ("entry", index), with a ("separator", None) between
    reader groups (`entries` must already be grouped, see `profile_sort_key`)."""
    rows: list[tuple[str, int | None]] = []
    previous: str | None = None
    for index, (_kind, profile) in enumerate(entries):
        group = str(profile.get("reader", "")).casefold()
        if previous is not None and group != previous:
            rows.append(("separator", None))
        rows.append(("entry", index))
        previous = group
    return rows
