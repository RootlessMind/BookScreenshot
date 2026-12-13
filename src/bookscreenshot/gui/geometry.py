"""Pure geometry helpers for the crop editor (no Tk dependency).

Rectangles are (left, top, right, bottom) in screen pixels, matching the crop
format used by BookScreenshot profiles. Points are (x, y).
"""

from __future__ import annotations

Rect = tuple[int, int, int, int]
Point = tuple[int, int]



def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def normalize_rect(x0: float, y0: float, x1: float, y1: float) -> Rect:
    return (
        int(round(min(x0, x1))),
        int(round(min(y0, y1))),
        int(round(max(x0, x1))),
        int(round(max(y0, y1))),
    )


def clamp_rect(rect: Rect, width: int, height: int, min_size: int = 2) -> Rect:
    """Force a rectangle to satisfy 0 <= l < r <= width and 0 <= t < b <= height."""
    left, top, right, bottom = normalize_rect(*rect)
    min_w = min(min_size, width)
    min_h = min(min_size, height)
    left = int(clamp(left, 0, width - min_w))
    top = int(clamp(top, 0, height - min_h))
    right = int(clamp(right, left + min_w, width))
    bottom = int(clamp(bottom, top + min_h, height))
    return (left, top, right, bottom)


def clamp_point(point: Point, width: int, height: int) -> Point:
    return (int(clamp(round(point[0]), 0, width - 1)), int(clamp(round(point[1]), 0, height - 1)))


def move_rect(rect: Rect, dx: float, dy: float, width: int, height: int) -> Rect:
    """Shift a rectangle, keeping its size and staying inside the screen."""
    left, top, right, bottom = rect
    w, h = right - left, bottom - top
    dx = clamp(round(dx), -left, width - right)
    dy = clamp(round(dy), -top, height - bottom)
    new_left, new_top = int(left + dx), int(top + dy)
    return (new_left, new_top, new_left + w, new_top + h)


def resize_rect(
    rect: Rect, handle: str, dx: float, dy: float, width: int, height: int, min_size: int = 2
) -> Rect:
    """Drag one handle of a rectangle by (dx, dy) screen pixels."""
    left, top, right, bottom = rect
    dx, dy = round(dx), round(dy)
    if "w" in handle:
        left = int(clamp(left + dx, 0, right - min_size))
    if "e" in handle:
        right = int(clamp(right + dx, left + min_size, width))
    if "n" in handle:
        top = int(clamp(top + dy, 0, bottom - min_size))
    if "s" in handle:
        bottom = int(clamp(bottom + dy, top + min_size, height))
    return (left, top, right, bottom)


def is_valid_crop(rect: Rect, width: int, height: int) -> bool:
    left, top, right, bottom = rect
    return 0 <= left < right <= width and 0 <= top < bottom <= height


def is_valid_point(point: Point, width: int, height: int) -> bool:
    return 0 <= point[0] < width and 0 <= point[1] < height


class ViewTransform:
    """Maps between screen pixels and the scaled preview shown on a canvas."""

    def __init__(self, screen_w: int, screen_h: int, view_w: int, view_h: int, margin: int = 0):
        self.screen_w = max(1, screen_w)
        self.screen_h = max(1, screen_h)
        avail_w = max(1, view_w - 2 * margin)
        avail_h = max(1, view_h - 2 * margin)
        self.scale = min(avail_w / self.screen_w, avail_h / self.screen_h, 1.0)
        self.width = max(1, int(round(self.screen_w * self.scale)))
        self.height = max(1, int(round(self.screen_h * self.scale)))
        self.offset_x = (view_w - self.width) / 2
        self.offset_y = (view_h - self.height) / 2

    def to_view(self, x: float, y: float) -> tuple[float, float]:
        return (self.offset_x + x * self.scale, self.offset_y + y * self.scale)

    def to_screen(self, vx: float, vy: float) -> tuple[float, float]:
        return ((vx - self.offset_x) / self.scale, (vy - self.offset_y) / self.scale)


def hit_test(
    rect: Rect, transform: ViewTransform, vx: float, vy: float, tolerance: float
) -> str | None:
    """Return a handle name, "move" (inside the rectangle) or None for a view position."""
    left, top, right, bottom = rect
    x0, y0 = transform.to_view(left, top)
    x1, y1 = transform.to_view(right, bottom)
    mid_x, mid_y = (x0 + x1) / 2, (y0 + y1) / 2
    anchors = {
        "nw": (x0, y0),
        "n": (mid_x, y0),
        "ne": (x1, y0),
        "e": (x1, mid_y),
        "se": (x1, y1),
        "s": (mid_x, y1),
        "sw": (x0, y1),
        "w": (x0, mid_y),
    }
    best, best_dist = None, tolerance
    for name, (ax, ay) in anchors.items():
        dist = max(abs(vx - ax), abs(vy - ay))
        if dist <= best_dist:
            best, best_dist = name, dist
    if best:
        return best
    # Edges (so thin crops remain grabbable even when corners are far apart).
    on_x = x0 - tolerance <= vx <= x1 + tolerance
    on_y = y0 - tolerance <= vy <= y1 + tolerance
    if on_y and abs(vy - y0) <= tolerance and on_x:
        return "n"
    if on_y and abs(vy - y1) <= tolerance and on_x:
        return "s"
    if on_x and abs(vx - x0) <= tolerance and on_y:
        return "w"
    if on_x and abs(vx - x1) <= tolerance and on_y:
        return "e"
    if x0 <= vx <= x1 and y0 <= vy <= y1:
        return "move"
    return None


def set_edge(rect: Rect, edge: str, value: int, width: int, height: int, min_size: int = 2) -> Rect:
    """Change a single edge ("left", "top", "right" or "bottom") of a rectangle.

    The edge is limited so the rectangle stays on screen and keeps a positive size.
    """
    left, top, right, bottom = rect
    value = int(value)
    if edge == "left":
        left = int(clamp(value, 0, right - min_size))
    elif edge == "top":
        top = int(clamp(value, 0, bottom - min_size))
    elif edge == "right":
        right = int(clamp(value, left + min_size, width))
    elif edge == "bottom":
        bottom = int(clamp(value, top + min_size, height))
    else:
        raise ValueError(f"Unknown edge: {edge}")
    return (left, top, right, bottom)


MAX_ZOOM = 16.0
MIN_ZOOM = 1.0


class ZoomTransform:
    """Like ViewTransform, plus zoom and pan.

    `zoom` 1.0 shows the whole screen (fitted). Larger values magnify around `center`, the
    screen point shown in the middle of the view. The picture never leaves the view: when it is
    larger than the view it is clamped to the edges, when smaller it is centered.
    """

    def __init__(
        self,
        screen_w: int,
        screen_h: int,
        view_w: int,
        view_h: int,
        margin: int = 0,
        zoom: float = 1.0,
        center: tuple[float, float] | None = None,
    ):
        self.screen_w = max(1, screen_w)
        self.screen_h = max(1, screen_h)
        self.view_w, self.view_h = max(1, view_w), max(1, view_h)
        avail_w = max(1, view_w - 2 * margin)
        avail_h = max(1, view_h - 2 * margin)
        self.fit_scale = min(avail_w / self.screen_w, avail_h / self.screen_h, 1.0)
        self.zoom = max(MIN_ZOOM, min(MAX_ZOOM, zoom))
        self.scale = self.fit_scale * self.zoom
        self.width = max(1, int(round(self.screen_w * self.scale)))
        self.height = max(1, int(round(self.screen_h * self.scale)))
        cx, cy = center if center is not None else (self.screen_w / 2, self.screen_h / 2)
        self.offset_x = self._axis(self.view_w, self.width, cx, self.scale)
        self.offset_y = self._axis(self.view_h, self.height, cy, self.scale)
        self.center = (
            (self.view_w / 2 - self.offset_x) / self.scale,
            (self.view_h / 2 - self.offset_y) / self.scale,
        )

    @staticmethod
    def _axis(view: int, size: int, center: float, scale: float) -> float:
        if size <= view:
            return (view - size) / 2
        offset = view / 2 - center * scale
        return max(view - size, min(0.0, offset))

    def to_view(self, x: float, y: float) -> tuple[float, float]:
        return (self.offset_x + x * self.scale, self.offset_y + y * self.scale)

    def to_screen(self, vx: float, vy: float) -> tuple[float, float]:
        return ((vx - self.offset_x) / self.scale, (vy - self.offset_y) / self.scale)

    def visible_screen_rect(self) -> tuple[int, int, int, int]:
        """The part of the screen currently inside the view, as integer pixel bounds."""
        left, top = self.to_screen(0, 0)
        right, bottom = self.to_screen(self.view_w, self.view_h)
        return (
            int(max(0, min(self.screen_w, left // 1))),
            int(max(0, min(self.screen_h, top // 1))),
            int(max(0, min(self.screen_w, -(-right // 1)))),
            int(max(0, min(self.screen_h, -(-bottom // 1)))),
        )


def zoom_about(
    transform: ZoomTransform, view_point: tuple[float, float], new_zoom: float
) -> tuple[float, tuple[float, float]]:
    """(zoom, center) that magnify around `view_point` so the pixel under it stays put."""
    zoom = max(MIN_ZOOM, min(MAX_ZOOM, new_zoom))
    sx, sy = transform.to_screen(*view_point)
    scale = transform.fit_scale * zoom
    offset_x, offset_y = view_point[0] - sx * scale, view_point[1] - sy * scale
    return zoom, (
        (transform.view_w / 2 - offset_x) / scale,
        (transform.view_h / 2 - offset_y) / scale,
    )
