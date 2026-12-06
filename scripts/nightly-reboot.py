#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Murilo Salviati
"""Restart the HTPC at night, but only when nobody is using it.

Run by a systemd user timer (see scripts/nightly-reboot.timer). It restarts
the computer through GNOME, the way the launcher's power menu does (or with
systemctl), only when:

  * no app is open on the TV, just the launcher;
  * the keyboard, mouse and gamepads have been idle for idle_minutes;
  * nobody is watching anything on Jellyfin or Plex (any device);
  * nobody is connected to the ports listed in busy_ports (game servers,
    Tunarr...);
  * the processes in busy_processes (a virtual machine...) are quiet: below
    their CPU percentage, measured over a few seconds.

Otherwise it does nothing and says why in the journal
(journalctl --user -u htpc-nightly-reboot). Settings, all optional, in
~/.config/htpc-launcher/nightly-reboot.json:

  {"idle_minutes": 30,
   "plex_url": "http://127.0.0.1:32400", "plex_token": "...",
   "busy_ports": {"Minecraft": 25565, "Tunarr": 8000},
   "busy_processes": {"qemu": 25}}
"""

import json
import os
import subprocess
import sys
import time
import urllib.parse
import urllib.request

HERE = os.path.expanduser("~/.local/share/htpc-launcher")
sys.path.insert(0, HERE)

from htpc import config, jellyfin, paths  # noqa: E402
from htpc.backends import get_backend  # noqa: E402

LAUNCHER_ID = "htpc-launcher"
SAMPLE_SECONDS = 5


def settings():
    try:
        return json.loads((paths.config_dir() / "nightly-reboot.json").read_text())
    except (OSError, ValueError):
        return {}


def gnome_idle_minutes():
    try:
        out = subprocess.run(["gdbus", "call", "--session", "--dest", "org.gnome.Mutter.IdleMonitor",
                              "--object-path", "/org/gnome/Mutter/IdleMonitor/Core",
                              "--method", "org.gnome.Mutter.IdleMonitor.GetIdletime"],
                             capture_output=True, text=True, timeout=10).stdout
        return int(out.strip("()\n ,").split()[-1].rstrip(",")) / 60000
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None


def gamepad_idle_minutes():
    """From the file the gamepad service touches when a button is pressed."""
    try:
        return (time.time() - (paths.cache_dir() / "last-gamepad").stat().st_mtime) / 60
    except OSError:
        return None


def plex_playing(url, token):
    query = urllib.parse.urlencode({"X-Plex-Token": token})
    request = urllib.request.Request(f"{url.rstrip('/')}/status/sessions?{query}", headers={"Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=10) as response:
        container = json.loads(response.read()).get("MediaContainer", {})
    return [(m.get("Player") or {}).get("title", "?") for m in container.get("Metadata", [])]


def connected(port):
    """Established TCP connections to this local port (not from this machine)."""
    try:
        out = subprocess.run(["ss", "-Htn", "state", "established", f"( sport = :{port} )"],
                             capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return ["? (couldn't run ss)"]
    peers = [line.split()[-1] for line in out.splitlines() if line.strip()]
    return [p for p in peers if not p.startswith(("127.", "[::1]", "[::ffff:127."))]


def cpu_ticks(name):
    """Total CPU ticks of the processes whose name contains `name`."""
    total = 0
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            with open(f"/proc/{pid}/stat") as f:
                stat = f.read()
        except OSError:
            continue
        comm = stat[stat.find("(") + 1:stat.rfind(")")]
        if name.lower() in comm.lower():
            fields = stat[stat.rfind(")") + 2:].split()
            total += int(fields[11]) + int(fields[12])   # utime + stime
    return total


def busy_processes(limits):
    """{name: percent of one core} for the processes over their limit."""
    before = {name: cpu_ticks(name) for name in limits}
    time.sleep(SAMPLE_SECONDS)
    hz = os.sysconf("SC_CLK_TCK")
    busy = {}
    for name, limit in limits.items():
        percent = (cpu_ticks(name) - before[name]) / hz / SAMPLE_SECONDS * 100
        if percent > limit:
            busy[name] = round(percent)
    return busy


def reasons_to_wait(cfg, backend, extra):
    reasons = []
    windows = backend.window_control().windows()
    if windows is None:
        reasons.append("can't see the open windows (GNOME extension)")
    else:
        apps = sorted({w.app_id or w.title for w in windows if w.app_id != LAUNCHER_ID})
        if apps:
            reasons.append("apps open: " + ", ".join(apps))
    idle_limit = extra.get("idle_minutes", 30)
    for what, idle in (("keyboard/mouse", gnome_idle_minutes()), ("gamepad", gamepad_idle_minutes())):
        if idle is not None and idle < idle_limit:
            reasons.append(f"{what} used {idle:.0f} min ago")
    if jellyfin.ready(cfg):
        try:
            playing = [s.get("DeviceName", "?") for s in jellyfin._json(cfg, "/Sessions", {"activeWithinSeconds": 900})
                       if s.get("NowPlayingItem")]
            if playing:
                reasons.append("Jellyfin playing on: " + ", ".join(playing))
        except Exception as e:  # noqa: BLE001 - server down, bad key: don't guess, wait
            reasons.append(f"Jellyfin didn't answer ({e})")
    if extra.get("plex_token"):
        try:
            playing = plex_playing(extra.get("plex_url", "http://127.0.0.1:32400"), extra["plex_token"])
            if playing:
                reasons.append("Plex playing on: " + ", ".join(playing))
        except Exception as e:  # noqa: BLE001
            reasons.append(f"Plex didn't answer ({e})")
    for name, port in (extra.get("busy_ports") or {}).items():
        peers = connected(port)
        if peers:
            reasons.append(f"{name} (port {port}) in use by: " + ", ".join(sorted(set(peers))))
    busy = busy_processes(extra.get("busy_processes") or {})
    for name, percent in busy.items():
        reasons.append(f"{name} busy ({percent}% CPU)")
    return reasons


def main():
    cfg = config.load_quietly()
    backend = get_backend()
    reasons = reasons_to_wait(cfg, backend, settings())
    if reasons:
        print("not restarting:", "; ".join(reasons), flush=True)
        return 0
    if "--dry-run" in sys.argv:
        print("nobody is using it: would restart now", flush=True)
        return 0
    print("nobody is using it: restarting", flush=True)
    backend.system().reboot()
    return 0


if __name__ == "__main__":
    sys.exit(main())
