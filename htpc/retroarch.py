# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Murilo Salviati
"""The games played most recently in RetroArch, for the row above its icon.

Read from RetroArch's own files:

  * playlists/builtin/content_history.lpl (or content_history.lpl): the
    history, newest first: the game's file, its name, the core it ran with and
    its system's playlist ("db_name");
  * playlists/logs/**/<game>.lrtl: when it was last played and for how long,
    when RetroArch's runtime log is on (Settings → Saving);
  * thumbnails/<system>/Named_Boxarts|Named_Snaps|Named_Titles/<name>.png:
    the pictures RetroArch downloaded (Main Menu → Online Updater →
    Playlist Thumbnails Updater, or per game).

Works with the Flatpak RetroArch (~/.var/app/org.libretro.RetroArch), the
Snap and a native one. Folders moved in retroarch.cfg are followed.
"""

import json
import os
import re
import time
from pathlib import Path

CONFIGS = (
    ".var/app/org.libretro.RetroArch/config/retroarch",
    "snap/retroarch/current/.config/retroarch",
    ".config/retroarch",
)
RECENT_LIMIT = 15
# Characters RetroArch replaces with "_" in thumbnail file names.
THUMB_UNSAFE = re.compile(r'[&*/:`<>?\\|"]')
SETTING = re.compile(r'^\s*([A-Za-z0-9_]+)\s*=\s*"(.*)"\s*$')


def find_config(home=None):
    home = Path(home or Path.home())
    for rel in CONFIGS:
        folder = home / rel
        if (folder / "retroarch.cfg").is_file() or (folder / "playlists").is_dir():
            return folder
    return None


def settings(config):
    """retroarch.cfg as {key: value}."""
    found = {}
    try:
        text = (config / "retroarch.cfg").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return found
    for line in text.splitlines():
        m = SETTING.match(line)
        if m:
            found[m.group(1)] = m.group(2)
    return found


def _folder(config, cfg, key, default, home):
    """A folder from retroarch.cfg ("default" or empty: RetroArch's own; ":/x":
    next to retroarch.cfg; "~/x": in the home folder)."""
    value = cfg.get(key, "")
    if not value or value == "default":
        return config / default
    if value.startswith(":"):
        return config / value[1:].lstrip("/\\")
    if value.startswith("~"):
        return Path(home or Path.home()) / value[1:].lstrip("/")
    return Path(value)


def _entries(path):
    """The history's entries: the JSON playlist (RetroArch 1.7.6 and later) or
    the old one of six lines per game."""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    try:
        items = json.loads(text).get("items") or []
        return [i for i in items if isinstance(i, dict)]
    except ValueError:
        lines = text.splitlines()
        keys = ("path", "label", "core_path", "core_name", "crc32", "db_name")
        return [dict(zip(keys, lines[i:i + 6])) for i in range(0, len(lines) - 5, 6)]


def game_name(entry):
    """The label, or the file's name without its extension (for "x.zip#y.sfc", y)."""
    label = (entry.get("label") or "").strip()
    if label:
        return label
    name = (entry.get("path") or "").split("#")[-1]
    return os.path.splitext(os.path.basename(name))[0]


def system_name(entry):
    db = (entry.get("db_name") or "").strip()
    return db[:-4] if db.lower().endswith(".lpl") else db


def thumbnail(thumbs, entry, kinds):
    system = system_name(entry)
    if not system:
        return None
    for name in {game_name(entry), os.path.splitext(os.path.basename(entry.get("path") or ""))[0]}:
        if not name:
            continue
        safe = THUMB_UNSAFE.sub("_", name)
        for kind in kinds:
            candidate = thumbs / system / kind / f"{safe}.png"
            if candidate.is_file():
                return str(candidate)
    return None


def _runtime(logs, entry):
    """(last played as a timestamp, minutes played) from RetroArch's runtime log, if any."""
    stem = os.path.splitext(os.path.basename((entry.get("path") or "").split("#")[0]))[0]
    if not stem or not logs.is_dir():
        return None
    best = None
    for log in logs.rglob(f"{glob_escape(stem)}.lrtl"):
        try:
            data = json.loads(log.read_text(encoding="utf-8", errors="replace"))
            last = time.mktime(time.strptime(data.get("last_played", ""), "%Y-%m-%d %H:%M:%S"))
            h, m, _s = (int(x) for x in data.get("runtime", "0:0:0").split(":"))
        except (OSError, ValueError, TypeError):
            continue
        if best is None or last > best[0]:
            best = (last, h * 60 + m)
    return best


def glob_escape(text):
    return re.sub(r"([*?\[])", r"[\1]", text)


def recent_games(home=None, limit=RECENT_LIMIT):
    """The games in RetroArch's history, newest first, each once."""
    config = find_config(home)
    if config is None:
        return []
    cfg = settings(config)
    playlists = _folder(config, cfg, "playlist_directory", "playlists", home)
    thumbs = _folder(config, cfg, "thumbnails_directory", "thumbnails", home)
    history = Path(cfg["content_history_path"]).expanduser() if cfg.get("content_history_path") else None
    if history is None or not history.is_file():
        history = next((p for p in (playlists / "builtin" / "content_history.lpl",
                                    playlists / "content_history.lpl",
                                    config / "content_history.lpl") if p.is_file()), None)
    if history is None:
        return []
    found, seen = [], set()
    for entry in _entries(history):
        path = entry.get("path") or ""
        if not path or path in seen:
            continue
        seen.add(path)
        played = _runtime(playlists / "logs", entry)
        found.append({
            "id": f"retroarch:{path}",
            "kind": "game",
            "source": "retroarch",
            "title": game_name(entry),
            "system": system_name(entry),
            "core": entry.get("core_name") or "",
            "core_path": entry.get("core_path") or "",
            "path": path,
            "last_played": played[0] if played else None,
            "minutes": played[1] if played else 0,
            "poster": thumbnail(thumbs, entry, ("Named_Boxarts", "Named_Titles", "Named_Snaps")),
            "backdrop": thumbnail(thumbs, entry, ("Named_Snaps", "Named_Titles", "Named_Boxarts")),
        })
        if len(found) >= limit:
            break
    return found


def available(home=None):
    return find_config(home) is not None


def run_command(app, item):
    """The RetroArch shortcut's command (apps.json) with the game and its core:
    "flatpak run org.libretro.RetroArch --fullscreen -L <core> <game>"."""
    launch = list((app or {}).get("launch") or ["retroarch"])
    core = item.get("core_path") or ""
    if core and core.upper() != "DETECT":
        launch += ["-L", core]
    return launch + [item["path"]]
