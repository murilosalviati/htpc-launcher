# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Murilo Salviati
"""Spotify, from the gamepad: the Spotify button opens "Now playing" (cover,
song, previous / play-pause / next / shuffle); the cards above the button
(recently played, playlists, albums) start playing here. The player is Spotify
Soloist (see htpc/spotify.py)."""

import time

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

from htpc import spotify  # noqa: E402
from background import in_background  # noqa: E402

COVER = 360            # px, the cover in "Now playing"
PANEL_LOOK_EVERY = 2   # seconds between looks at the player while "Now playing" is open


def log(*args):
    print("[launcher]", *args, flush=True)


def _clock(ms):
    s = max(0, int(ms // 1000))
    return f"{s // 60}:{s % 60:02d}"


class MusicMixin:
    @staticmethod
    def is_spotify_tile(app):
        """The Spotify button that scripts/soloist/install.sh adds (htpc-spotify.desktop)."""
        app_id = (app or {}).get("id", "").lower()
        return app_id.startswith("htpc-spotify") or "soloist" in app_id

    def _spotify_tiles(self):
        return [t for t in getattr(self, "tiles", []) if self.is_spotify_tile(t.app)]

    # --- what is playing ----------------------------------------------------------

    def update_now_playing(self, then=None):
        """Ask Soloist what it is doing (in the background); the Spotify button and
        "Now playing" show it."""
        if getattr(self, "sp_asking", False):
            return True
        if not self._spotify_tiles() and not self._panel_open():
            return True
        if spotify.soloist_endpoint() is None:
            self._now_arrived(ConnectionError("Soloist is not running"))
            return True
        self.sp_asking = True

        def done(result):
            self.sp_asking = False
            self._now_arrived(result)
            if then:
                then()

        in_background(spotify.now, done)
        return True

    def _now_arrived(self, result):
        if isinstance(result, Exception):
            self.now_playing = None
            self.sp_error = result
        else:
            self.now_playing, self.sp_error = result, None
        self.show_spotify_status()
        if self._panel_open():
            self._fill_panel()

    def show_spotify_status(self):
        """The song under the Spotify button while it plays (or is paused)."""
        state = getattr(self, "now_playing", None)
        for tile in self._spotify_tiles():
            if self.editing or not state or not state.get("title") or state["status"] == "idle":
                tile.show_status("")
            elif state["status"] == "paused":
                tile.show_status(self.t("sp_paused", title=state["title"]))
            else:
                tile.show_status(self.t("sp_playing", title=state["title"]), running=True)

    # --- playing ------------------------------------------------------------------

    def spotify_play(self, item):
        """A card above the Spotify button: play it here, and show "Now playing"."""
        if spotify.soloist_endpoint() is None:
            self.spotify_panel()
            return
        log("spotify: playing", item.get("title"), item.get("uri"))
        self.spotify_panel(starting=item)

        def done(result):
            if isinstance(result, PermissionError):
                self.now_playing, self.sp_error = None, result
                self._fill_panel()
            elif isinstance(result, Exception):
                log("spotify: could not play:", result)
                self.sp_error = result
                self._fill_panel()
            GLib.timeout_add(700, lambda: self.update_now_playing() and False)

        in_background(lambda: spotify.play(item["uri"]), done)

    def _control(self, *commands):
        def done(result):
            if isinstance(result, Exception):
                log("spotify:", commands, "failed:", result)
            GLib.timeout_add(300, lambda: self.update_now_playing() and False)

        in_background(lambda: spotify.command(*commands), done)

    def _toggle(self):
        state = getattr(self, "now_playing", None) or {}
        playing = state.get("status") in ("playing", "buffering")
        if state.get("status") in ("playing", "buffering", "paused"):   # the bar moves (or stops) at once
            self.now_playing = dict(state, status="paused" if playing else "playing",
                                    position_ms=self._position(state), at=time.time(),
                                    speed=0.0 if playing else 1.0)
            self._fill_panel()
        self._control({"command": "pause" if playing else "play"})

    def _shuffle(self):
        state = getattr(self, "now_playing", None) or {}
        self._control({"command": "set_shuffle", "enabled": not state.get("shuffle")})

    @staticmethod
    def _position(state):
        moved = (time.time() - state.get("at", time.time())) * 1000 * state.get("speed", 0.0)
        position = state.get("position_ms", 0) + max(0.0, moved)
        return min(position, state["duration_ms"]) if state.get("duration_ms") else position

    # --- "Now playing" --------------------------------------------------------------

    def _panel_open(self):
        panel = getattr(self, "sp_panel", None)
        return bool(panel and self.overlays and self.overlays[-1]["backdrop"] is panel["backdrop"])

    def spotify_panel(self, starting=None):
        """The Spotify button: what is playing, and the buttons to steer it."""
        if self._panel_open():
            self.sp_panel["starting"] = starting
            self._fill_panel()
            return
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=28)
        box.add_css_class("dialog")
        box.add_css_class("now-playing")
        top = Gtk.Box(spacing=40)
        cover = Gtk.Picture(can_shrink=True)
        cover.set_content_fit(Gtk.ContentFit.COVER)
        cover.set_size_request(COVER, COVER)
        cover.add_css_class("now-playing-cover")
        top.append(cover)
        words = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, valign=Gtk.Align.CENTER)
        labels = {}
        for key, css, chars in (("kicker", "media-kind", 40), ("title", "dialog-title", 30),
                                ("artist", "now-playing-artist", 40), ("context", "dialog-text", 44)):
            label = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, max_width_chars=chars)
            label.add_css_class(css)
            words.append(label)
            labels[key] = label
        progress = Gtk.ProgressBar()
        progress.add_css_class("media-progress")
        progress.add_css_class("now-playing-progress")
        progress.set_size_request(560, -1)
        progress.set_margin_top(12)
        words.append(progress)
        times = Gtk.Label(xalign=0)
        times.add_css_class("dialog-text")
        words.append(times)
        top.append(words)
        box.append(top)
        note = Gtk.Label(wrap=True, max_width_chars=64, justify=Gtk.Justification.CENTER)
        note.add_css_class("dialog-text")
        box.append(note)

        buttons = Gtk.Box(spacing=20, halign=Gtk.Align.CENTER)
        previous = self._menu_option("previous.svg", self.t("sp_previous"),
                                     lambda: self._control({"command": "skip_prev"}))
        toggle = self._menu_option("pause.svg", self.t("sp_pause"), self._toggle)
        following = self._menu_option("next.svg", self.t("sp_next"),
                                      lambda: self._control({"command": "skip_next"}))
        shuffle = self._menu_option("shuffle.svg", self.t("sp_shuffle_off"), self._shuffle)
        row = [previous, toggle, following, shuffle]
        for b in row:
            buttons.append(b)
        box.append(buttons)
        self.push_overlay(box, [row], focus=toggle)
        self.sp_panel = dict(backdrop=self.overlays[-1]["backdrop"], cover=cover, cover_url=None,
                             progress=progress, times=times, note=note, toggle=toggle,
                             shuffle=shuffle, buttons=buttons, starting=starting, looked=0.0, **labels)
        self._fill_panel()
        self.update_now_playing()
        GLib.timeout_add(500, self._panel_tick)

    def _panel_tick(self):
        if not self._panel_open():
            return False
        if time.monotonic() - self.sp_panel["looked"] >= PANEL_LOOK_EVERY:
            self.sp_panel["looked"] = time.monotonic()
            self.update_now_playing()
        self._fill_progress()
        return True

    def _fill_progress(self):
        state, panel = getattr(self, "now_playing", None), self.sp_panel
        if not state or not state.get("duration_ms"):
            panel["progress"].set_fraction(0)
            panel["times"].set_label("")
            return
        position = self._position(state)
        panel["progress"].set_fraction(min(1.0, position / state["duration_ms"]))
        panel["times"].set_label(f"{_clock(position)} / {_clock(state['duration_ms'])}")

    def _fill_panel(self):
        if not self._panel_open():
            return
        panel = self.sp_panel
        state = getattr(self, "now_playing", None)
        error = getattr(self, "sp_error", None)
        starting = panel.get("starting")
        if state and state.get("title") and starting and state.get("context") == starting.get("title"):
            panel["starting"] = starting = None   # it started
        has_song = bool(state and state.get("title") and state["status"] != "idle")
        note = ""
        if not spotify.soloist_installed():
            note = self.t("sp_no_soloist")
        elif spotify.soloist_endpoint() is None or isinstance(error, ConnectionError):
            note = self.t("sp_not_running")
        elif isinstance(error, PermissionError) or (state and not state["logged_in"]):
            note = self.t("sp_pair")
        elif error is not None and starting:
            note = self.t("sp_play_failed")
        elif not has_song and not starting:
            note = self.t("sp_choose" if spotify.web_ready() else "sp_choose_on_phone")
        panel["note"].set_label(note)
        panel["note"].set_visible(bool(note))

        if starting and not (has_song and state["status"] == "playing"):
            panel["kicker"].set_label(self.t("sp_starting"))
            panel["title"].set_label(starting.get("title", ""))
            panel["artist"].set_label(starting.get("subtitle", ""))
            panel["context"].set_label("")
            self._panel_cover(starting.get("poster"))
        elif has_song:
            panel["kicker"].set_label(self.t("sp_now_playing" if state["status"] != "paused" else "sp_paused_kicker"))
            panel["title"].set_label(state["title"])
            panel["artist"].set_label(state["artist"])
            context = state.get("context") or ""
            panel["context"].set_label(self.t("sp_from", name=context) if context and context != state.get("album")
                                       else state.get("album") or "")
            self._panel_cover(state.get("cover"))
        else:
            panel["kicker"].set_label("Spotify")
            panel["title"].set_label(self.t("sp_nothing"))
            for key in ("artist", "context"):
                panel[key].set_label("")
            self._panel_cover(None)
        playing = bool(has_song and state["status"] in ("playing", "buffering"))
        panel["toggle"].label.set_label(self.t("sp_pause" if playing else "sp_play"))
        image = panel["toggle"].get_child().get_first_child()
        image.set_from_gicon(self.svg_icon("pause.svg" if playing else "play.svg"))
        panel["shuffle"].label.set_label(self.t("sp_shuffle_on" if state and state.get("shuffle") else "sp_shuffle_off"))
        self._fill_progress()

    def _panel_cover(self, url):
        panel = self.sp_panel
        if url == panel["cover_url"]:
            return
        panel["cover_url"] = url
        if not url:
            panel["cover"].set_paintable(None)
            return
        texture = self.textures.get(url)
        if texture is not None:
            panel["cover"].set_paintable(texture)
            return

        def arrived(data):
            if isinstance(data, Exception):
                log("spotify: no cover:", data)
                return
            try:
                texture = Gdk.Texture.new_from_bytes(GLib.Bytes.new(data))
            except GLib.Error as e:
                log("spotify: bad cover:", e)
                return
            self.textures[url] = texture
            if self._panel_open() and self.sp_panel["cover_url"] == url:
                self.sp_panel["cover"].set_paintable(texture)

        in_background(lambda: spotify.image(url), arrived)
