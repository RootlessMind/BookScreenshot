"""Rectangle math for the screenshot editor's crop tool (kept free of Tk so it can be tested)."""

from __future__ import annotations

Rect = tuple[float, float, float, float]  # left, top, right, bottom

HANDLES = ("nw", "n", "ne", "e", "se", "s", "sw", "w")


def clamp_rect(rect: Rect, bounds: Rect) -> Rect:
    """Move `rect` so it lies inside `bounds` (keeping its size where possible)."""
    left, top, right, bottom = rect
    width = min(right - left, bounds[2] - bounds[0])
    height = min(bottom - top, bounds[3] - bounds[1])
    left = min(max(left, bounds[0]), bounds[2] - width)
    top = min(max(top, bounds[1]), bounds[3] - height)
    return left, top, left + width, top + height


def normalized(x0: float, y0: float, x1: float, y1: float) -> Rect:
    return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)


def move_rect(rect: Rect, dx: float, dy: float, bounds: Rect) -> Rect:
    left, top, right, bottom = rect
    return clamp_rect((left + dx, top + dy, right + dx, bottom + dy), bounds)


def resize_rect(
    rect: Rect, handle: str, dx: float, dy: float, bounds: Rect, minimum: float
) -> Rect:
    """Drag one handle by (dx, dy); the rectangle stays inside `bounds` and at least
    `minimum` wide and high."""
    left, top, right, bottom = rect
    if "w" in handle:
        left = min(max(left + dx, bounds[0]), right - minimum)
    if "e" in handle:
        right = max(min(right + dx, bounds[2]), left + minimum)
    if "n" in handle:
        top = min(max(top + dy, bounds[1]), bottom - minimum)
    if "s" in handle:
        bottom = max(min(bottom + dy, bounds[3]), top + minimum)
    return left, top, right, bottom


def handle_points(rect: Rect) -> dict[str, tuple[float, float]]:
    left, top, right, bottom = rect
    cx, cy = (left + right) / 2, (top + bottom) / 2
    return {
        "nw": (left, top), "n": (cx, top), "ne": (right, top), "e": (right, cy),
        "se": (right, bottom), "s": (cx, bottom), "sw": (left, bottom), "w": (left, cy),
    }  # fmt: skip


def hit_test(rect: Rect, x: float, y: float, radius: float) -> str | None:
    """"nw".."w" for a handle or an edge near the point, "move" inside, else None.

    The handles come first; the rest of each edge can be grabbed too, within `radius`.
    """
    for name, (hx, hy) in handle_points(rect).items():
        if abs(x - hx) <= radius and abs(y - hy) <= radius:
            return name
    left, top, right, bottom = rect
    if left - radius <= x <= right + radius and top - radius <= y <= bottom + radius:
        near = {"n": abs(y - top), "s": abs(y - bottom), "w": abs(x - left), "e": abs(x - right)}
        name, distance = min(near.items(), key=lambda item: item[1])
        if distance <= radius:
            return name
    if rect[0] <= x <= rect[2] and rect[1] <= y <= rect[3]:
        return "move"
    return None
