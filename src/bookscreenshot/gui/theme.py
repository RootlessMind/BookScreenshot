"""Color palettes and system-theme detection (no Tk dependency)."""

from __future__ import annotations

import sys

THEME_PREFERENCES = ("system", "light", "dark")

PALETTES: dict[str, dict[str, str]] = {
    "light": {
        # warm "paper" neutrals with an indigo accent (shared hue family with the dark theme)
        "bg": "#f3eee5",
        "surface": "#fffdf8",
        "field": "#f9f5ec",
        "border": "#e3dac9",
        "text": "#27231e",
        "muted": "#7b7164",
        "accent": "#4a58d4",
        "accent_hover": "#3d4ab8",
        "accent_text": "#ffffff",
        "soft": "#ebe4d6",
        "soft_hover": "#e0d7c5",
        "danger": "#c2402d",
        "ok": "#2f8a4e",
        "mark_turn": "#e0661a",
        "mark_activate": "#0f8aa0",
    },
    "dark": {
        "bg": "#161615",
        "surface": "#1f1f1d",
        "field": "#262624",
        "border": "#343432",
        "text": "#ecebe8",
        "muted": "#9a9893",
        "accent": "#748ffc",
        "accent_hover": "#91a7ff",
        "accent_text": "#10131f",
        "soft": "#2a2a28",
        "soft_hover": "#343432",
        "danger": "#ff8787",
        "ok": "#69db7c",
        "mark_turn": "#ff922b",
        "mark_activate": "#3bc9db",
    },
}


def detect_system_theme() -> str:
    """Return "dark" or "light" according to the operating-system setting."""
    if sys.platform == "win32":
        try:
            import winreg

            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            )
            try:
                value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            finally:
                winreg.CloseKey(key)
            return "light" if int(value) else "dark"
        except OSError:
            return "light"
        except Exception:
            return "light"
    return "light"


def normalize_preference(value: object) -> str:
    text = str(value).lower() if value is not None else "system"
    return text if text in THEME_PREFERENCES else "system"


def resolve_theme(preference: str, system_theme: str) -> str:
    """Turn a stored preference into a concrete palette name."""
    preference = normalize_preference(preference)
    if preference == "system":
        return system_theme if system_theme in PALETTES else "light"
    return preference


# ---------------------------------------------------------------------------
# Fade support
# ---------------------------------------------------------------------------


def _hex_to_rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def blend_colors(a: str, b: str, t: float) -> str:
    """Linear blend between two #rrggbb colors (t=0 -> a, t=1 -> b)."""
    t = max(0.0, min(1.0, t))
    ra, ga, ba = _hex_to_rgb(a)
    rb, gb, bb = _hex_to_rgb(b)
    red = round(ra + (rb - ra) * t)
    green = round(ga + (gb - ga) * t)
    blue = round(ba + (bb - ba) * t)
    return f"#{red:02x}{green:02x}{blue:02x}"


def ease(t: float) -> float:
    """Smoothstep: starts and ends gently so the fade never feels abrupt."""
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


FADE_DEFAULT_SECONDS = 1.5
FADE_MAX_SECONDS = 30.0


def normalize_fade_seconds(value: object) -> float:
    try:
        seconds = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return FADE_DEFAULT_SECONDS
    return max(0.0, min(FADE_MAX_SECONDS, seconds))


def _luminance(value: str) -> float:
    def channel(c: int) -> float:
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(c) for c in _hex_to_rgb(value))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(a: str, b: str) -> float:
    """WCAG contrast ratio between two #rrggbb colors (1 = identical, 21 = black on white)."""
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def readable_on(color: str, background: str, minimum: float = 3.0) -> str:
    """`color`, darkened (on a light background) or lightened (on a dark one) only as much as
    needed to stay readable; a color that already reads well is returned unchanged."""
    if contrast_ratio(color, background) >= minimum:
        return color
    target = "#000000" if _luminance(background) > 0.4 else "#ffffff"
    for step in range(1, 21):
        candidate = blend_colors(color, target, step / 20)
        if contrast_ratio(candidate, background) >= minimum:
            return candidate
    return target
