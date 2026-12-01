# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Murilo Salviati
"""Background colors for the launcher.

Each theme is a soft glow at the top of the screen fading into a dark base:
(glow, middle, base). Dark bases keep the text readable and avoid lighting up
the room at night. "background" in apps.json picks one by its id.

The day backgrounds are the light ones: a white glow over a pale tint, under
dark text (launcher-light.css). "background_day" in apps.json picks one.

Appearance ("appearance" in apps.json): "dark" (the night background), "light"
(the day one) or "auto": the day background from sunrise to sunset (the
weather's times, else 6:00 to 18:00), the night one at night.
"""

import datetime

DEFAULT_THEME = "midnight"
DEFAULT_DAY_THEME = "sky"
APPEARANCES = ("auto", "light", "dark")
DEFAULT_APPEARANCE = "auto"
DAY = ("06:00", "18:00")   # when the weather's sunrise and sunset aren't known

THEMES = {
    "midnight": ("#1f2b47", "#111726", "#0a0d14"),
    "ocean":    ("#0e3d4f", "#0a1f2a", "#061116"),
    "forest":   ("#1c3d2c", "#0e2018", "#07110c"),
    "aurora":   ("#123f3b", "#14213a", "#0a0d18"),
    "plum":     ("#3b2152", "#1b1228", "#0d0913"),
    "wine":     ("#4d1e2a", "#231015", "#11080a"),
    "ember":    ("#4f3216", "#22170c", "#100b06"),
    "graphite": ("#2e3138", "#17191e", "#0c0d10"),
    "black":    ("#121212", "#060606", "#000000"),
}

DAY_THEMES = {
    "sky":      ("#ffffff", "#eaf2fb", "#d8e5f4"),
    "lagoon":   ("#f8feff", "#e2f3f6", "#cce7ec"),
    "meadow":   ("#fbfff6", "#e8f3df", "#d4e8c8"),
    "mint":     ("#f7fffb", "#e1f4ec", "#cbe9dc"),
    "lilac":    ("#fdfbff", "#eee8f8", "#ddd3f0"),
    "blush":    ("#fffafb", "#f7e8ec", "#eed6dd"),
    "sand":     ("#fffdf6", "#f5eee0", "#eadcc4"),
    "pearl":    ("#ffffff", "#eef0f3", "#dde2e8"),
    "white":    ("#ffffff", "#fafafa", "#eeeeee"),
}
ALL_THEMES = {**THEMES, **DAY_THEMES}


def _minutes(hhmm):
    try:
        h, m = hhmm.split(":")
        return int(h) * 60 + int(m)
    except (AttributeError, ValueError):
        return None


def is_day(now=None, sunrise="", sunset=""):
    now = now or datetime.datetime.now()
    rise, set_ = _minutes(sunrise), _minutes(sunset)
    if rise is None or set_ is None or rise >= set_:
        rise, set_ = _minutes(DAY[0]), _minutes(DAY[1])
    return rise <= now.hour * 60 + now.minute < set_


def resolve(appearance, now=None, sunrise="", sunset=""):
    """"light" or "dark" for an appearance setting at this moment."""
    if appearance not in APPEARANCES:
        appearance = DEFAULT_APPEARANCE
    if appearance == "auto":
        return "light" if is_day(now, sunrise, sunset) else "dark"
    return appearance


def css(theme_id):
    """CSS for the window background, plus one swatch class per theme for the picker."""
    glow, middle, base = ALL_THEMES.get(theme_id) or THEMES[DEFAULT_THEME]
    rules = [
        "window.htpc {"
        f" background-color: {base};"
        f" background-image: radial-gradient(ellipse at 50% -10%, {glow} 0%, {middle} 45%, {base} 80%); }}"
    ]
    for tid, (g, m, b) in ALL_THEMES.items():
        rules.append(f".swatch-{tid} {{ background-color: {b};"
                     f" background-image: radial-gradient(ellipse at 50% -20%, {g} 0%, {m} 55%, {b} 95%); }}")
    return "\n".join(rules)
