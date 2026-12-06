#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Murilo Salviati
"""Restart the HTPC at night, but only when nobody is using it.

Run by a systemd user timer (see scripts/nightly-reboot.timer). It restarts
the computer through GNOME, the way the launcher's power menu does, only when:

  * no app is open on the TV, just the launcher;
  * nobody is watching anything on Jellyfin (any device, not just the TV);
  * the keyboard and mouse have been idle for IDLE_MINUTES.

Otherwise it does nothing and says why in the journal
(journalctl --user -u htpc-nightly-reboot).
"""

import json
import os
import subprocess
import sys

HERE = os.path.expanduser("~/.local/share/htpc-launcher")
sys.path.insert(0, HERE)

from htpc import config, jellyfin  # noqa: E402
from htpc.backends import get_backend  # noqa: E402

IDLE_MINUTES = 30
LAUNCHER_ID = "htpc-launcher"


def idle_minutes():
    try:
        out = subprocess.run(["gdbus", "call", "--session", "--dest", "org.gnome.Mutter.IdleMonitor",
                              "--object-path", "/org/gnome/Mutter/IdleMonitor/Core",
                              "--method", "org.gnome.Mutter.IdleMonitor.GetIdletime"],
                             capture_output=True, text=True, timeout=10).stdout
        return int(out.strip("()\n ,").split()[-1].rstrip(",")) / 60000
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None


def reasons_to_wait(cfg, backend):
    reasons = []
    windows = backend.window_control().windows()
    if windows is None:
        reasons.append("can't see the open windows (GNOME extension)")
    else:
        apps = sorted({w.app_id or w.title for w in windows if w.app_id != LAUNCHER_ID})
        if apps:
            reasons.append("apps open: " + ", ".join(apps))
    if jellyfin.ready(cfg):
        try:
            playing = [s.get("DeviceName", "?") for s in jellyfin._json(cfg, "/Sessions", {"activeWithinSeconds": 900})
                       if s.get("NowPlayingItem")]
            if playing:
                reasons.append("Jellyfin playing on: " + ", ".join(playing))
        except Exception as e:  # noqa: BLE001 - server down, bad key: don't guess, wait
            reasons.append(f"Jellyfin didn't answer ({e})")
    idle = idle_minutes()
    if idle is not None and idle < IDLE_MINUTES:
        reasons.append(f"used {idle:.0f} min ago")
    return reasons


def main():
    cfg = config.load_quietly()
    backend = get_backend()
    reasons = reasons_to_wait(cfg, backend)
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
