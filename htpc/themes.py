# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Murilo Salviati
"""Background colors for the launcher.

Each theme is a soft glow at the top of the screen fading into a dark base:
(glow, middle, base). Dark bases keep the text readable and avoid lighting up
the room at night. "background" in apps.json picks one by its id.

Appearance ("appearance" in apps.json): "dark" (these colors), "light" (a
light background with dark text, launcher-light.css on top) or "auto": light
from sunrise to sunset (the weather's times, else 6:00 to 18:00), dark at night.
"""

import datetime

DEFAULT_THEME = "midnight"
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


def _mix(color, other, amount):
    """color blended toward other ("#rrggbb"), amount 0..1."""
    a = [int(color[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(other[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * amount):02x}" for x, y in zip(a, b))


def light_colors(theme_id):
    """The theme's light version: a tinted glow at the top over a pale base."""
    glow, middle, _base = THEMES.get(theme_id) or THEMES[DEFAULT_THEME]
    return _mix(glow, "#ffffff", 0.86), _mix(middle, "#f3f5f9", 0.93), "#e5e9f0"


def css(theme_id, light=False):
    """CSS for the window background, plus one swatch class per theme for the picker."""
    glow, middle, base = (light_colors if light else lambda t: THEMES.get(t) or THEMES[DEFAULT_THEME])(theme_id)
    rules = [
        "window.htpc {"
        f" background-color: {base};"
        f" background-image: radial-gradient(ellipse at 50% -10%, {glow} 0%, {middle} 45%, {base} 80%); }}"
    ]
    for tid in THEMES:
        g, m, b = light_colors(tid) if light else THEMES[tid]
        rules.append(f".swatch-{tid} {{ background-color: {b};"
                     f" background-image: radial-gradient(ellipse at 50% -20%, {g} 0%, {m} 55%, {b} 95%); }}")
    return "\n".join(rules)
