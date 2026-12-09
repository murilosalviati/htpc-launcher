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
MINI_COVER = 72        # px, the cover in the ribbon under the apps
PANEL_LOOK_EVERY = 2   # seconds between looks at the player while "Now playing" is open
STOP_GRACE = 8         # s after Stop: a "playing" still on its way doesn't bring the ribbon back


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
        if not spotify.soloist_installed():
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

    # --- the ribbon under the apps -----------------------------------------------------

    def music_ribbon(self):
        """Under the apps, while Spotify Soloist is running and paired: the cover,
        the song and its progress (Ⓐ opens Now playing), and previous, play/pause
        and next. ↑ from it goes to your playlists, above the apps."""
        box = Gtk.Box(spacing=14, halign=Gtk.Align.CENTER)
        box.add_css_class("music-ribbon")
        main = Gtk.Button()
        main.add_css_class("music-main")
        main.set_focus_on_click(False)
        inside = Gtk.Box(spacing=20)
        cover = Gtk.Picture(can_shrink=True)
        cover.set_content_fit(Gtk.ContentFit.COVER)
        cover.set_size_request(MINI_COVER, MINI_COVER)
        cover.set_overflow(Gtk.Overflow.HIDDEN)
        cover.add_css_class("music-cover")
        icon = Gtk.Image.new_from_gicon(self.svg_icon("music.svg"))
        icon.set_pixel_size(40)
        icon.set_size_request(MINI_COVER, MINI_COVER)
        words = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, valign=Gtk.Align.CENTER, hexpand=True)
        title = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, max_width_chars=48)
        title.add_css_class("music-title")
        progress = Gtk.ProgressBar()
        progress.add_css_class("media-progress")
        line = Gtk.Box(spacing=14)
        progress.set_hexpand(True)
        progress.set_valign(Gtk.Align.CENTER)
        times = Gtk.Label(xalign=1)
        times.add_css_class("music-time")
        line.append(progress)
        line.append(times)
        words.append(title)
        words.append(line)
        for w in (cover, icon, words):
            inside.append(w)
        main.set_child(inside)
        main.connect("clicked", lambda _b: self.spotify_panel())
        main.update_property([Gtk.AccessibleProperty.LABEL], ["Spotify"])

        def round_button(name, text, action):
            b = Gtk.Button()
            b.add_css_class("top-button")
            b.add_css_class("music-control")
            b.set_focus_on_click(False)
            b.image = Gtk.Image.new_from_gicon(self.svg_icon(name))
            b.image.set_pixel_size(30)
            b.set_child(b.image)
            b.update_property([Gtk.AccessibleProperty.LABEL], [text])
            b.connect("clicked", lambda _b: action())
            return b

        previous = round_button("previous.svg", self.t("sp_previous"), lambda: self._control({"command": "skip_prev"}))
        toggle = round_button("play.svg", self.t("sp_play"), self._toggle)
        following = round_button("next.svg", self.t("sp_next"), lambda: self._control({"command": "skip_next"}))
        stop = round_button("stop.svg", self.t("sp_stop"), self.stop_music)
        for w in (main, previous, toggle, following, stop):
            box.append(w)
        box.set_visible(False)
        self.ribbon = dict(main=main, cover=cover, icon=icon, title=title, progress=progress, times=times,
                           toggle=toggle, buttons=[main, previous, toggle, following, stop], cover_url=None, playing=None)
        return box

    @property
    def music_rows(self):
        box = getattr(self, "music_box", None)
        return [list(self.ribbon["buttons"])] if box is not None and box.get_visible() else []

    def music_jump(self, focused, dy):
        """↑ from the ribbon: Spotify's cards above the apps (they're its row);
        ↓ from those cards: back to the ribbon."""
        if not self.music_rows or self.media_context != "spotify" or self.overlays:
            return None
        if dy < 0 and focused in self.ribbon["buttons"] and self.recent_row:
            return self.recent_row[0]
        if dy > 0 and focused in self.recent_cards:
            return self.ribbon["main"]
        return None

    def _fill_ribbon(self, state):
        box = getattr(self, "music_box", None)
        if box is None:
            return
        rb = self.ribbon
        # Shown while something plays here, or is paused here (the HTPC is still
        # the active device). Stop pauses and lets go of the device: hidden until
        # someone picks HTPC in Spotify and plays.
        show = bool(state and state.get("logged_in")
                    and (state["status"] in ("playing", "buffering") or state.get("active"))
                    and time.monotonic() >= getattr(self, "sp_hidden_until", 0))
        if box.get_visible() != show:
            if not show and self.win.get_focus() in rb["buttons"]:
                (self.tiles[0] if self.tiles else self.btn_settings).grab_focus()
            box.set_visible(show)
            if hasattr(self, "_relayout"):
                self._relayout()
        if not show:
            return
        song = bool(state.get("title")) and state["status"] != "idle"
        if song:
            paused = self.t("sp_paused_short") + " · " if state["status"] == "paused" else ""
            rb["title"].set_label(paused + " · ".join(p for p in (state["title"], state["artist"]) if p))
        else:
            rb["title"].set_label("Spotify · " + self.t("sp_nothing"))
        playing = song and state["status"] in ("playing", "buffering")
        if playing != rb["playing"]:
            rb["playing"] = playing
            rb["toggle"].image.set_from_gicon(self.svg_icon("pause.svg" if playing else "play.svg"))
            rb["toggle"].update_property([Gtk.AccessibleProperty.LABEL],
                                         [self.t("sp_pause" if playing else "sp_play")])
        url = state.get("cover") if song else None
        if url != rb["cover_url"]:
            rb["cover_url"] = url
            rb["cover"].set_paintable(self.textures.get(url) if url else None)
            if url and url not in self.textures:
                def arrived(data, url=url):
                    if isinstance(data, Exception):
                        return
                    try:
                        self.textures[url] = Gdk.Texture.new_from_bytes(GLib.Bytes.new(data))
                    except GLib.Error:
                        return
                    if self.ribbon["cover_url"] == url:
                        self.ribbon["cover"].set_paintable(self.textures[url])
                in_background(lambda: spotify.image(url), arrived)
        rb["cover"].set_visible(bool(url))
        rb["icon"].set_visible(not url)
        self.fill_ribbon_progress()

    def fill_ribbon_progress(self):
        state, rb = getattr(self, "now_playing", None), getattr(self, "ribbon", None)
        if rb is None:
            return True
        if not state or not state.get("duration_ms") or state["status"] == "idle":
            rb["progress"].set_fraction(0)
            rb["times"].set_label("")
            return True
        position = self._position(state)
        rb["progress"].set_fraction(min(1.0, position / state["duration_ms"]))
        rb["times"].set_label(f"{_clock(position)} / {_clock(state['duration_ms'])}")
        return True

    def show_spotify_status(self):
        """The song at the top (and under a Spotify button, if there is one)."""
        state = getattr(self, "now_playing", None)
        self._fill_ribbon(None if self.editing else state)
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
            self.show_spotify_status()
        self._control({"command": "pause" if playing else "play"})

    def stop_music(self):
        """Stop: pause, give up being the active Spotify device, hide the ribbon."""
        self.sp_hidden_until = time.monotonic() + STOP_GRACE
        state = getattr(self, "now_playing", None)
        if state:
            self.now_playing = dict(state, status="paused", active=False, position_ms=self._position(state),
                                    at=time.time(), speed=0.0)
        self.show_spotify_status()
        self._control({"command": "pause"}, {"command": "deactivate"})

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
