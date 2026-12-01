import datetime

from htpc import themes


def at(h, m=0):
    return datetime.datetime(2026, 12, 1, h, m)


def test_auto_follows_sunrise_and_sunset():
    assert themes.resolve("auto", at(5, 20), "05:30", "19:40") == "dark"
    assert themes.resolve("auto", at(5, 30), "05:30", "19:40") == "light"
    assert themes.resolve("auto", at(19, 39), "05:30", "19:40") == "light"
    assert themes.resolve("auto", at(19, 40), "05:30", "19:40") == "dark"


def test_auto_without_the_weather_uses_6_to_18():
    assert themes.resolve("auto", at(7)) == "light" and themes.resolve("auto", at(18, 30)) == "dark"
    assert themes.resolve("auto", at(7), "junk", "") == "light"


def test_fixed_and_unknown():
    assert themes.resolve("light", at(23)) == "light" and themes.resolve("dark", at(12)) == "dark"
    assert themes.resolve("???", at(12)) == "light"   # unknown: Auto


def test_day_and_night_backgrounds():
    assert len(themes.DAY_THEMES) == len(themes.THEMES)
    assert not set(themes.DAY_THEMES) & set(themes.THEMES)
    assert "#d8e5f4" in themes.css("sky").split("\n")[0] and "#0a0d14" in themes.css("midnight").split("\n")[0]
    assert ".swatch-sky" in themes.css("midnight") and ".swatch-black" in themes.css("sky")
