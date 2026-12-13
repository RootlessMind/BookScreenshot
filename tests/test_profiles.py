"""Built-in profile names and the Ketabrah reader. These tests need the Windows-only capture
module (pyautogui needs a display), so they are skipped where it cannot be imported."""

import sys
import types
from unittest import mock

import pytest


@pytest.fixture(scope="module")
def legacy():
    if sys.platform != "win32":
        fake = types.ModuleType("msvcrt")
        fake.kbhit = lambda: False
        fake.getwch = lambda: "\r"
        sys.modules.setdefault("msvcrt", fake)
        import ctypes

        ctypes.windll = mock.MagicMock()
    try:
        from bookscreenshot import legacy_capture
    except Exception as exc:  # no display / platform support
        pytest.skip(f"capture module unavailable here: {exc}")
    return legacy_capture


def test_every_builtin_profile_follows_the_rules(legacy):
    for profiles in legacy.PRESETS.values():
        for profile in profiles:
            words = profile["name"].split()
            assert "Text" not in words and "Normal" not in words
            assert not any(w.lower().endswith("p") and w[:-1].isdigit() for w in words)
            assert not any(w.upper() in ("2K", "4K") for w in words)
            assert "PDF" in words or "EPUB/Text" in words


def _by_name(legacy, size):
    return {p["name"]: p for p in legacy.PRESETS[size]}


def test_1080p_profiles_match_the_measured_values(legacy):
    land = _by_name(legacy, (1920, 1080))
    port = _by_name(legacy, (1080, 1920))
    expected = {
        "Fidibo PDF": ((58, 506), (960, 35), (672, 79, 1248, 932)),
        "Fidibo EPUB/Text": ((3, 1029), (960, 11), (0, 23, 1920, 1032)),
        "Taaghche PDF": ((923, 27), (1040, 140), (675, 60, 1395, 1079)),
        "Taaghche EPUB/Text": ((20, 540), (960, 80), (3, 74, 1917, 1074)),
        "Ketabrah PDF": ((1680, 45), (960, 35), (613, 67, 1289, 1027)),
    }
    for name, values in expected.items():
        p = land[name]
        assert (p["turn"], p["activate"], p["crop"]) == values, name
    expected_p = {
        "Fidibo PDF Portrait": ((59, 926), (540, 35), (0, 126, 1080, 1725)),
        "Fidibo EPUB/Text Portrait": ((10, 940), (540, 10), (0, 23, 1080, 1872)),
        "Taaghche PDF Portrait": ((503, 27), (620, 100), (11, 60, 1078, 1582)),
        "Taaghche EPUB/Text Portrait": ((24, 960), (540, 120), (34, 57, 1045, 1849)),
        "Ketabrah PDF Portrait": ((840, 46), (540, 35), (0, 67, 1062, 1573)),
    }
    for name, values in expected_p.items():
        p = port[name]
        assert (p["turn"], p["activate"], p["crop"]) == values, name
    assert port["Ketabrah PDF Portrait"]["last_page_crop"] == (0, 363, 1062, 1869)


def test_2k_and_4k_are_scaled_copies_of_the_1080p_values(legacy):
    for size, factor in (((2560, 1440), 4 / 3), ((3840, 2160), 2)):
        land = _by_name(legacy, size)["Ketabrah PDF"]
        assert land["turn"] == (round(1680 * factor), round(45 * factor))
        assert land["crop"] == tuple(round(v * factor) for v in (613, 67, 1289, 1027))
    for size, factor in (((1440, 2560), 4 / 3), ((2160, 3840), 2)):
        p = _by_name(legacy, size)["Ketabrah PDF Portrait"]
        assert p["last_page_crop"] == tuple(round(v * factor) for v in (0, 363, 1062, 1869))
    assert _by_name(legacy, (3840, 2160))["Fidibo PDF"]["turn"] == (116, 1012)


def test_every_builtin_profile_fits_its_own_screen(legacy):
    for (width, height), profiles in legacy.PRESETS.items():
        for profile in profiles:
            assert legacy.validate_profile(profile, width, height), (width, height, profile["name"])


def test_profile_lists_are_alphabetical(legacy):
    for profiles in legacy.PRESETS.values():
        names = [p["name"] for p in profiles]
        assert names == sorted(names, key=str.casefold)


def test_only_the_epub_text_profiles_move_their_next_page_button(legacy):
    for key in ((1920, 1080), (1080, 1920)):
        for p in legacy.PRESETS[key]:
            if p["reader"] == "Ketabrah":
                assert bool(p.get("turn_dynamic")) == ("EPUB/Text" in p["name"]), p["name"]
            else:
                assert not p.get("turn_dynamic")


def test_validate_profile_checks_the_last_page_crop(legacy):
    profile = dict(_by_name(legacy, (1080, 1920))["Ketabrah PDF Portrait"])
    assert legacy.validate_profile(profile, 1080, 1920)
    profile["last_page_crop"] = (0, 363, 1062, 2000)
    assert not legacy.validate_profile(profile, 1080, 1920)


def test_names_are_unique_within_each_resolution(legacy):
    for profiles in legacy.PRESETS.values():
        names = [p["name"] for p in profiles]
        assert len(names) == len(set(names))


def test_ketabrah_epub_text_moving_button_values_and_scaling(legacy):
    land = _by_name(legacy, (1920, 1080))["Ketabrah EPUB/Text"]
    assert land["turn_dynamic"] == {"starts": (932, 928, 925), "step": -3, "extra_step": -3}
    port = _by_name(legacy, (1080, 1920))["Ketabrah EPUB/Text Portrait"]
    assert port["turn_dynamic"] == {"starts": (512, 508, 505), "step": -3, "extra_step": -3}
    assert (land["turn"], land["activate"], land["crop"]) == (
        (925, 1019), (960, 35), (0, 65, 1920, 1009))
    assert (port["turn"], port["activate"], port["crop"]) == (
        (505, 1859), (540, 35), (0, 65, 1080, 1849))
    k4 = _by_name(legacy, (3840, 2160))["Ketabrah EPUB/Text"]["turn_dynamic"]
    assert k4 == {"starts": (1864, 1856, 1850), "step": -6, "extra_step": -6}
    k2 = _by_name(legacy, (2560, 1440))["Ketabrah EPUB/Text"]["turn_dynamic"]
    assert k2 == {"starts": (1243, 1237, 1233), "step": -4, "extra_step": -4}
