"""Reader profiles and the capture helpers shared by the graphical interface."""

import ctypes
import os
import re
import time

from .config_manager import ConfigManager
from .logging_manager import configure_logging
from .paths import get_app_paths

# ============================================================
# WINDOWS DPI AWARENESS
# Must be set before importing PyAutoGUI.
# ============================================================


def enable_dpi_awareness():
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(
            ctypes.c_void_p(-4)  # PER_MONITOR_AWARE_V2
        )
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass


enable_dpi_awareness()

import img2pdf  # noqa: E402
import pyautogui  # noqa: E402
from pynput import keyboard  # noqa: E402, F401  (used as legacy.keyboard)

# ============================================================
# GENERAL SETTINGS
# ============================================================

DEFAULT_DELAY_MS = 300
JPEG_QUALITY_DEFAULT = 95
INITIAL_DELAY_SECONDS = 2.0

# Keep PyAutoGUI's corner-triggered emergency stop enabled.
# Moving the cursor to a screen corner raises FailSafeException,
# which is handled as a normal user-requested cancellation below.
# Escape remains available as a second cancellation method.
pyautogui.FAILSAFE = True
pyautogui.PAUSE = 0


# ============================================================
# PATHS / CONFIGURATION / LOGGING
# ============================================================


APP_PATHS = get_app_paths()
CONFIG = ConfigManager(APP_PATHS)
LOGGER = configure_logging(APP_PATHS)
APP_SETTINGS = CONFIG.load_settings()
DEFAULT_DELAY_MS = int(APP_SETTINGS.get("default_delay_ms", DEFAULT_DELAY_MS))
JPEG_QUALITY_DEFAULT = int(APP_SETTINGS.get("jpeg_quality", JPEG_QUALITY_DEFAULT))
CAPTURES_DIR = str(APP_PATHS.captures)


# ============================================================
# WINDOWS HELPERS
# ============================================================


def get_screen_info():
    width, height = pyautogui.size()

    try:
        dpi = ctypes.windll.user32.GetDpiForSystem()
        scaling = round(dpi / 96 * 100)
    except Exception:
        scaling = 100

    return width, height, scaling


def bring_reader_to_front(activation_point):
    """Foreground the reader without changing its maximized/restored state."""
    x, y = activation_point

    try:

        class POINT(ctypes.Structure):
            _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

        point = POINT(int(x), int(y))
        user32 = ctypes.windll.user32

        hwnd = user32.WindowFromPoint(point)

        if hwnd:
            root = user32.GetAncestor(hwnd, 2)  # GA_ROOT
            if root:
                hwnd = root

            # Do not call ShowWindow(SW_RESTORE): it can unmaximize a reader.
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
            time.sleep(0.15)

        # Click the configured activation point to activate the reader.
        safe_click(x, y)
        return True

    except Exception as exc:
        LOGGER.exception("Could not foreground reader automatically: %s", exc)
        print(f"Could not foreground reader automatically: {exc}")
        return False


# ============================================================
# COORDINATE HELPERS
# ============================================================


def scale_point(point, factor):
    return (round(point[0] * factor), round(point[1] * factor))


def scale_rectangle(rectangle, factor):
    return tuple(round(value * factor) for value in rectangle)


# ============================================================
# BUILT-IN PROFILES
# ============================================================
# Every value below was measured on a 1920x1080 (landscape) or 1080x1920 (portrait) screen.
# Other resolutions are the same numbers scaled by width / base width (2K = 4/3, 4K = 2).

LANDSCAPE_BASE = (1920, 1080)
PORTRAIT_BASE = (1080, 1920)

# name, reader, turn, activate, crop (+ optional extras)
_LANDSCAPE_BASE_PROFILES = [
    {"name": "Fidibo PDF", "reader": "Fidibo", "turn": (58, 506), "activate": (960, 35),
     "crop": (672, 79, 1248, 932)},
    {"name": "Fidibo EPUB/Text", "reader": "Fidibo", "turn": (3, 1029), "activate": (960, 11),
     "crop": (0, 23, 1920, 1032)},
    {"name": "Taaghche PDF", "reader": "Taaghche", "turn": (923, 27), "activate": (1040, 140),
     "crop": (675, 60, 1395, 1079)},
    {"name": "Taaghche EPUB/Text", "reader": "Taaghche", "turn": (20, 540), "activate": (960, 80),
     "crop": (3, 74, 1917, 1074)},
    {"name": "Ketabrah PDF", "reader": "Ketabrah", "turn": (1680, 45), "activate": (960, 35),
     "crop": (613, 67, 1289, 1027)},
    # The next-page button of Ketabrah EPUB/Text moves with the page numbers (see
    # gui.inputs.moving_turn_x): "starts" are its x for books of 1-9, 10-99 and 100-999 pages
    # (measured on the first page), then it moves `step` pixels whenever the page gains a digit,
    # and books of 1000+ pages start `extra_step` further left.
    {"name": "Ketabrah EPUB/Text", "reader": "Ketabrah", "turn": (925, 1019),
     "activate": (960, 35), "crop": (0, 65, 1920, 1009),
     "turn_dynamic": {"starts": (932, 928, 925), "step": -3, "extra_step": -3}},
]

_PORTRAIT_BASE_PROFILES = [
    {"name": "Fidibo PDF Portrait", "reader": "Fidibo", "turn": (59, 926),
     "activate": (540, 35), "crop": (0, 126, 1080, 1725)},
    {"name": "Fidibo EPUB/Text Portrait", "reader": "Fidibo", "turn": (10, 940),
     "activate": (540, 10), "crop": (0, 23, 1080, 1872)},
    {"name": "Taaghche PDF Portrait", "reader": "Taaghche", "turn": (503, 27),
     "activate": (620, 100), "crop": (11, 60, 1078, 1582)},
    {"name": "Taaghche EPUB/Text Portrait", "reader": "Taaghche", "turn": (24, 960),
     "activate": (540, 120), "crop": (34, 57, 1045, 1849)},
    # On the book's last page the Ketabrah PDF view moves down the screen, so that one page is
    # captured with `last_page_crop` instead of `crop`.
    {"name": "Ketabrah PDF Portrait", "reader": "Ketabrah", "turn": (840, 46),
     "activate": (540, 35), "crop": (0, 67, 1062, 1573), "last_page_crop": (0, 363, 1062, 1869)},
    {"name": "Ketabrah EPUB/Text Portrait", "reader": "Ketabrah", "turn": (505, 1859),
     "activate": (540, 35), "crop": (0, 65, 1080, 1849),
     "turn_dynamic": {"starts": (512, 508, 505), "step": -3, "extra_step": -3}},
]


def scale_profile(base, factor):
    """Scale one base profile (coordinates only) to another resolution."""
    profile = {
        "name": base["name"],
        "reader": base["reader"],
        "turn": scale_point(base["turn"], factor),
        "activate": scale_point(base["activate"], factor),
        "crop": scale_rectangle(base["crop"], factor),
        "delay_ms": DEFAULT_DELAY_MS,
    }
    if "last_page_crop" in base:
        profile["last_page_crop"] = scale_rectangle(base["last_page_crop"], factor)
    if "turn_dynamic" in base:
        moving = base["turn_dynamic"]
        scaled = {"step": round(moving["step"] * factor)}
        if "starts" in moving:
            scaled["starts"] = tuple(round(value * factor) for value in moving["starts"])
            scaled["extra_step"] = round(moving.get("extra_step", moving["step"]) * factor)
        else:
            scaled["x0"] = round(moving["x0"] * factor)
        profile["turn_dynamic"] = scaled
    return profile


def sort_profiles(profiles):
    """Alphabetical order (case-insensitive), as shown in the profile list."""
    return sorted(profiles, key=lambda item: str(item.get("name", "")).casefold())


def build_presets():
    presets = {}
    for width, height in ((1920, 1080), (2560, 1440), (3840, 2160)):
        factor = width / LANDSCAPE_BASE[0]
        presets[(width, height)] = sort_profiles(
            [scale_profile(base, factor) for base in _LANDSCAPE_BASE_PROFILES]
        )
    for width, height in ((1080, 1920), (1440, 2560), (2160, 3840)):
        factor = width / PORTRAIT_BASE[0]
        presets[(width, height)] = sort_profiles(
            [scale_profile(base, factor) for base in _PORTRAIT_BASE_PROFILES]
        )
    return presets


PRESETS = build_presets()


# ============================================================
# CUSTOM PRESET STORAGE
# ============================================================


def load_custom_presets():
    """Load user profiles from the centralized, versioned config store."""
    try:
        return CONFIG.load_custom_profiles()
    except Exception as exc:
        LOGGER.exception("Could not read custom profiles: %s", exc)
        print(f"Could not read custom profiles: {exc}")
        return []


def save_custom_presets(presets):
    """Save user profiles atomically through ConfigManager."""
    CONFIG.save_custom_profiles(presets)


def clean_name(name):
    name = re.sub(r'[<>:"/\\|?*]', "_", name.strip())
    return name.strip(" .") or "Capture"


# ============================================================
# PROFILE CHECK
# ============================================================


def validate_profile(profile, width, height):
    try:
        turn = tuple(profile["turn"])
        activate = tuple(profile["activate"])
        crop = tuple(profile["crop"])

        if len(turn) != 2 or len(activate) != 2 or len(crop) != 4:
            return False

        left, top, right, bottom = crop

        last_crop = profile.get("last_page_crop")
        if last_crop:
            last_crop = tuple(last_crop)
            if len(last_crop) != 4:
                return False
            if not (
                0 <= last_crop[0] < last_crop[2] <= width
                and 0 <= last_crop[1] < last_crop[3] <= height
            ):
                return False

        return (
            0 <= turn[0] < width
            and 0 <= turn[1] < height
            and 0 <= activate[0] < width
            and 0 <= activate[1] < height
            and 0 <= left < right <= width
            and 0 <= top < bottom <= height
        )
    except Exception:
        return False


# ============================================================
# UNIQUE NAMES / CAPTURE FOLDERS
# ============================================================


def unique_directory(parent, base_name):
    candidate = os.path.join(parent, base_name)
    number = 2

    while os.path.exists(candidate):
        candidate = os.path.join(parent, f"{base_name}_{number:03d}")
        number += 1

    os.makedirs(candidate)
    return candidate


def unique_file_path(folder, filename):
    stem, extension = os.path.splitext(filename)
    candidate = os.path.join(folder, filename)
    number = 2

    while os.path.exists(candidate):
        candidate = os.path.join(folder, f"{stem}_{number:03d}{extension}")
        number += 1

    return candidate


# ============================================================
# MOUSE CLICK
# ============================================================


def safe_click(x, y):
    """
    Click at a screen point and restore the cursor to where it was.
    Keep the user's hands off the mouse during active capture for
    the most reliable timing; the cursor cannot be made stationary
    while using ordinary coordinate-based mouse clicks.
    """
    original = pyautogui.position()

    try:
        pyautogui.click(x, y)
    except pyautogui.FailSafeException:
        # Do not attempt to restore the cursor: it is deliberately
        # positioned in a corner to trigger the emergency stop.
        raise
    else:
        pyautogui.moveTo(original.x, original.y, duration=0)


# ============================================================
# PDF CREATION
# ============================================================


def create_pdf(image_paths, pdf_path):
    LOGGER.info("PDF generation requested: %s (%d images)", pdf_path, len(image_paths))
    if not image_paths:
        print("There are no screenshots to put into a PDF.")
        return False

    try:
        with open(pdf_path, "wb") as output:
            output.write(img2pdf.convert(image_paths))

        LOGGER.info("PDF created: %s", pdf_path)
        print(f"\nPDF created: {pdf_path}")
        return True

    except Exception as exc:
        LOGGER.exception("PDF creation failed: %s", exc)
        print(f"\nPDF creation failed: {exc}")
        return False


def delete_screenshots(image_paths, session_dir):
    """Delete captured images and remove their session folder if it is empty."""
    failed = []

    for path in image_paths:
        try:
            os.remove(path)
            LOGGER.info("Deleted screenshot: %s", path)
        except FileNotFoundError:
            continue
        except OSError as exc:
            failed.append((path, exc))
            LOGGER.exception("Could not delete screenshot %s: %s", path, exc)

    if failed:
        print(f"Could not delete {len(failed)} screenshot file(s).")
        for path, exc in failed:
            print(f"  {path}: {exc}")
        return False

    try:
        os.rmdir(session_dir)
    except FileNotFoundError:
        pass
    except OSError as exc:
        LOGGER.warning("Screenshots deleted, but session folder was retained: %s", exc)
        print("Screenshots deleted, but the session folder could not be removed.")
    else:
        LOGGER.info("Removed empty capture session folder: %s", session_dir)

    return True
