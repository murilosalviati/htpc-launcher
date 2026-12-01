import json
import os
import time

from htpc import retroarch

CFG = "org.libretro.RetroArch"


def make(tmp_path, items, cfg_lines=(), logs=None, thumbs=()):
    config = tmp_path / ".var/app/org.libretro.RetroArch/config/retroarch"
    (config / "playlists/builtin").mkdir(parents=True)
    (config / "retroarch.cfg").write_text("\n".join(cfg_lines) + "\n")
    (config / "playlists/builtin/content_history.lpl").write_text(json.dumps({"version": "1.5", "items": items}))
    for rel, text in (logs or {}).items():
        f = config / "playlists/logs" / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
    for rel in thumbs:
        f = config / "thumbnails" / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"png")
    return config


ITEMS = [
    {"path": "/roms/snes/Super Mario World (USA).sfc", "label": "Super Mario World (USA)",
     "core_path": "/cores/snes9x_libretro.so", "core_name": "Snes9x",
     "db_name": "Nintendo - Super Nintendo Entertainment System.lpl"},
    {"path": "/roms/md/sonic.zip#Sonic.md", "label": "", "core_path": "DETECT", "core_name": "DETECT",
     "db_name": ""},
    {"path": "/roms/snes/Super Mario World (USA).sfc", "label": "again", "core_path": "x", "db_name": "y.lpl"},
]


def test_history_newest_first_once_each(tmp_path):
    make(tmp_path, ITEMS)
    games = retroarch.recent_games(tmp_path)
    assert [g["title"] for g in games] == ["Super Mario World (USA)", "Sonic"]
    assert games[0]["system"] == "Nintendo - Super Nintendo Entertainment System"
    assert all(g["kind"] == "game" and g["source"] == "retroarch" for g in games)


def test_thumbnails_and_runtime(tmp_path):
    sys_ = "Nintendo - Super Nintendo Entertainment System"
    make(tmp_path, ITEMS[:1],
         logs={"Snes9x/Super Mario World (USA).lrtl":
               json.dumps({"version": "1.0", "runtime": "2:30:00", "last_played": "2026-11-30 21:10:05"})},
         thumbs=[f"{sys_}/Named_Boxarts/Super Mario World (USA).png", f"{sys_}/Named_Snaps/Super Mario World (USA).png"])
    g = retroarch.recent_games(tmp_path)[0]
    assert g["poster"].endswith("Named_Boxarts/Super Mario World (USA).png")
    assert g["backdrop"].endswith("Named_Snaps/Super Mario World (USA).png")
    assert g["minutes"] == 150
    assert time.localtime(g["last_played"])[:3] == (2026, 11, 30)


def test_unsafe_characters_in_thumbnail_names(tmp_path):
    item = {"path": "/r/a.nes", "label": "Mario & Luigi: X", "core_path": "c", "db_name": "Nintendo - NES.lpl"}
    make(tmp_path, [item], thumbs=["Nintendo - NES/Named_Boxarts/Mario _ Luigi_ X.png"])
    assert retroarch.recent_games(tmp_path)[0]["poster"].endswith("Mario _ Luigi_ X.png")


def test_moved_playlist_folder(tmp_path):
    config = make(tmp_path, [])
    other = tmp_path / "elsewhere"
    (other / "builtin").mkdir(parents=True)
    (other / "builtin/content_history.lpl").write_text(json.dumps({"items": ITEMS[:1]}))
    (config / "retroarch.cfg").write_text(f'playlist_directory = "{other}"\n')
    assert [g["title"] for g in retroarch.recent_games(tmp_path)] == ["Super Mario World (USA)"]


def test_old_six_line_format(tmp_path):
    config = make(tmp_path, [])
    (config / "playlists/builtin/content_history.lpl").write_text(
        "/r/b.gba\nGolden Sun\n/c/mgba.so\nmGBA\n0|crc\nNintendo - Game Boy Advance.lpl\n")
    g = retroarch.recent_games(tmp_path)[0]
    assert (g["title"], g["system"], g["core_path"]) == ("Golden Sun", "Nintendo - Game Boy Advance", "/c/mgba.so")


def test_not_installed(tmp_path):
    assert retroarch.recent_games(tmp_path) == [] and not retroarch.available(tmp_path)


def test_run_command():
    app = {"launch": ["flatpak", "run", CFG, "--fullscreen"]}
    assert retroarch.run_command(app, {"path": "/r/x.sfc", "core_path": "/c/s.so"}) == \
        ["flatpak", "run", CFG, "--fullscreen", "-L", "/c/s.so", "/r/x.sfc"]
    assert retroarch.run_command(app, {"path": "/r/x.sfc", "core_path": "DETECT"})[-1] == "/r/x.sfc"
    assert "-L" not in retroarch.run_command(app, {"path": "/r/x.sfc", "core_path": "DETECT"})
