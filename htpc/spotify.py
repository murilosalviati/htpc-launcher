# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Murilo Salviati
"""Spotify on the HTPC, played from the gamepad.

Two halves:

- What to play: your playlists, albums and what you played lately, from the
  Spotify Web API. It needs your own (free) app in the Spotify developer
  dashboard, with the redirect URI http://127.0.0.1:8888/callback, and one
  login on the HTPC:

      htpc-spotify login CLIENT_ID

  (From another computer: ssh -L 8888:127.0.0.1:8888 the-htpc, then run it in
  that ssh and open the address it prints.) The login is kept in
  ~/.config/htpc-launcher/spotify.json (only you can read it).

- The player: Spotify Soloist, Spotify's own headless player, running as the
  htpc-soloist user service with its local WebSocket API on 127.0.0.1. It needs a
  Soloist API key (Premium) and, the first time, choosing the HTPC once in the
  Spotify app on the phone.

Everything here blocks (network): the launcher calls it off the screen's thread.
"""

import base64
import hashlib
import http.server
import json
import os
import secrets
import shutil
import socket
import struct
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import __version__, paths

API = "https://api.spotify.com/v1"
ACCOUNTS = "https://accounts.spotify.com"
REDIRECT_PORT = 8888
REDIRECT_URI = f"http://127.0.0.1:{REDIRECT_PORT}/callback"
SCOPES = ("user-read-recently-played playlist-read-private playlist-read-collaborative "
          "user-library-read")
TIMEOUT = 8
RECENT_LIMIT = 15
SOLOIST_TIMEOUT = 3


# --- the login (OAuth with PKCE: no secret to keep) --------------------------------

def auth_file():
    return paths.config_dir() / "spotify.json"


def load_auth():
    try:
        return json.loads(auth_file().read_text())
    except (OSError, ValueError):
        return {}


def save_auth(data):
    path = auth_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(".spotify.json.new")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=2)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def web_ready():
    """Is there a login to list playlists with?"""
    auth = load_auth()
    return bool(auth.get("client_id") and auth.get("refresh_token"))


def _b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def pkce():
    """(verifier, challenge)"""
    verifier = _b64url(secrets.token_bytes(64))
    return verifier, _b64url(hashlib.sha256(verifier.encode()).digest())


def login_url(client_id, challenge, state):
    return ACCOUNTS + "/authorize?" + urllib.parse.urlencode({
        "client_id": client_id, "response_type": "code", "redirect_uri": REDIRECT_URI,
        "code_challenge_method": "S256", "code_challenge": challenge, "state": state,
        "scope": SCOPES})


def _http_post(url, data):
    request = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode(), headers={
        "Content-Type": "application/x-www-form-urlencoded",
        "User-Agent": f"htpc-launcher/{__version__}"})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return response.read()


def _keep_tokens(auth, answer):
    auth["access_token"] = answer["access_token"]
    auth["expires_at"] = time.time() + int(answer.get("expires_in", 3600))
    if answer.get("refresh_token"):   # Spotify may hand out a new one
        auth["refresh_token"] = answer["refresh_token"]
    save_auth(auth)
    return auth


def exchange(client_id, code, verifier, post=None):
    answer = json.loads((post or _http_post)(ACCOUNTS + "/api/token", {
        "grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT_URI,
        "client_id": client_id, "code_verifier": verifier}))
    return _keep_tokens({"client_id": client_id}, answer)


def access_token(post=None, force=False):
    auth = load_auth()
    if not (auth.get("client_id") and auth.get("refresh_token")):
        raise RuntimeError("Spotify: not logged in (htpc-spotify login CLIENT_ID)")
    if force or not auth.get("access_token") or auth.get("expires_at", 0) - 60 < time.time():
        answer = json.loads((post or _http_post)(ACCOUNTS + "/api/token", {
            "grant_type": "refresh_token", "refresh_token": auth["refresh_token"],
            "client_id": auth["client_id"]}))
        auth = _keep_tokens(auth, answer)
    return auth["access_token"]


def login(client_id, timeout=600, out=print):
    """Print the address to open, wait for Spotify to come back to 127.0.0.1:8888."""
    verifier, challenge = pkce()
    state = secrets.token_urlsafe(16)
    got = {}

    class Callback(http.server.BaseHTTPRequestHandler):
        def do_GET(self):   # noqa: N802 - http.server's name
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if not self.path.startswith("/callback"):
                self.send_error(404)
                return
            if query.get("state", [""])[0] != state:
                self.send_error(400, "wrong state")
                return
            got["code"], got["error"] = query.get("code", [None])[0], query.get("error", [None])[0]
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            text = "Pronto! Pode fechar esta página." if got["code"] else "Não autorizado."
            self.wfile.write(f"<h1>{text}</h1>".encode())

        def log_message(self, *_):
            pass

    server = http.server.HTTPServer(("127.0.0.1", REDIRECT_PORT), Callback)
    server.timeout = 1
    out("Abra este endereço e entre na sua conta do Spotify:\n\n" + login_url(client_id, challenge, state) + "\n")
    deadline = time.time() + timeout
    while "code" not in got and time.time() < deadline:
        server.handle_request()
    server.server_close()
    if not got.get("code"):
        raise RuntimeError("Spotify: " + (got.get("error") or "no answer"))
    exchange(client_id, got["code"], verifier)
    out("Spotify conectado.")


# --- what to play (Web API) -------------------------------------------------------

def _http_get(url, token):
    request = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {token}", "User-Agent": f"htpc-launcher/{__version__}"})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return response.read()


def api(path, query=None, get=None):
    url = API + path + ("?" + urllib.parse.urlencode(query) if query else "")
    get = get or _http_get
    try:
        return json.loads(get(url, access_token()))
    except urllib.error.HTTPError as e:
        if e.code != 401:
            raise
        return json.loads(get(url, access_token(force=True)))   # the token was revoked early


def image(url):
    with urllib.request.urlopen(urllib.request.Request(
            url, headers={"User-Agent": f"htpc-launcher/{__version__}"}), timeout=TIMEOUT) as r:
        return r.read()


def _picture(images):
    """The smallest cover still at least 300 px (Spotify lists the biggest first)."""
    images = [i for i in images or [] if i and i.get("url")]
    if not images:
        return None
    fit = [i for i in images if (i.get("width") or 640) >= 300]
    return (fit[-1] if fit else images[0])["url"]


def _card(kind, uri, title, subtitle, images, **extra):
    return dict(id=uri, uri=uri, kind="music", source="spotify", sp_type=kind, title=title or "?",
                subtitle=subtitle or "", poster=_picture(images), **extra)


def _artists(artists):
    return ", ".join(a.get("name", "") for a in artists or [] if a)


def _playlist_card(p):
    owner = (p.get("owner") or {}).get("display_name") or ""
    return _card("playlist", p["uri"], p.get("name"), owner, p.get("images"))


def playlists(get=None):
    data = api("/me/playlists", {"limit": 50}, get)
    return [_playlist_card(p) for p in data.get("items", []) if p and p.get("uri")]


def albums(get=None):
    data = api("/me/albums", {"limit": 50}, get)
    cards = []
    for entry in data.get("items", []):
        a = (entry or {}).get("album") or {}
        if a.get("uri"):
            cards.append(_card("album", a["uri"], a.get("name"), _artists(a.get("artists")), a.get("images")))
    return cards


_contexts = {}   # uri -> card, names of playlists and artists already looked up


def _context_card(context, track, get):
    uri, kind = context["uri"], context.get("type")
    album = track.get("album") or {}
    if kind == "album" and album.get("uri") == uri:
        return _card("album", uri, album.get("name"), _artists(album.get("artists")), album.get("images"))
    if uri in _contexts:
        return _contexts[uri]
    item_id = uri.rsplit(":", 1)[-1]
    if kind == "playlist":
        card = _playlist_card(dict(api(f"/playlists/{item_id}", {"fields": "uri,name,images,owner(display_name)"}, get),
                                   uri=uri))
    elif kind == "artist":
        a = api(f"/artists/{item_id}", None, get)
        card = _card("artist", uri, a.get("name"), "", a.get("images"))
    elif kind == "album":
        a = api(f"/albums/{item_id}", None, get)
        card = _card("album", uri, a.get("name"), _artists(a.get("artists")), a.get("images"))
    else:
        return None
    _contexts[uri] = card
    return card


def recent(get=None, limit=RECENT_LIMIT):
    """What was played lately, newest first: the playlist, album or artist it was
    played from (one card each), or the song when it was played on its own."""
    data = api("/me/player/recently-played", {"limit": 50}, get)
    cards, seen = [], set()
    for entry in data.get("items", []):
        track = (entry or {}).get("track") or {}
        context = entry.get("context") or {}
        if ":collection" in (context.get("uri") or ""):   # Liked Songs: Soloist can't play it by URI
            context = {}
        uri = context.get("uri") or track.get("uri")
        if not uri or uri in seen:
            continue
        seen.add(uri)
        card = None
        if context.get("uri"):
            try:
                card = _context_card(context, track, get)
            except (OSError, ValueError, urllib.error.URLError) as e:   # e.g. a private playlist of someone else
                print("spotify: no name for", uri, e, file=sys.stderr)
        if card is None and track.get("uri"):
            album = track.get("album") or {}
            card = _card("track", track["uri"], track.get("name"), _artists(track.get("artists")),
                         album.get("images"))
        if card:
            cards.append(card)
        if len(cards) >= limit:
            break
    return cards


# --- the player (Spotify Soloist's local WebSocket API) ---------------------------

def soloist_data_dir():
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "soloist"


def soloist_installed():
    return bool(shutil.which("soloist") or (Path.home() / ".local" / "bin" / "soloist").exists())


def soloist_endpoint(data_dir=None):
    """(host, port) of the running Soloist, from the files it writes, or None."""
    data_dir = Path(data_dir or soloist_data_dir())
    try:
        port_text = (data_dir / "ws.port").read_text().strip()
    except OSError:
        port_text = ""
    try:
        addr = (data_dir / "ws.addr").read_text().strip()
    except OSError:
        addr = ""
    if addr.startswith("ws://"):
        addr = addr[5:].rstrip("/")
    host = addr or "127.0.0.1"
    if ":" in addr and addr.rsplit(":", 1)[1].isdigit():
        host, port_text = addr.rsplit(":", 1)
    if not port_text.isdigit():
        return None
    return host.strip("[]"), int(port_text)


class WebSocket:
    """Just enough of a WebSocket client for a local JSON API (text frames)."""

    def __init__(self, host, port, timeout=SOLOIST_TIMEOUT):
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.file = self.sock.makefile("rb")
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f"GET / HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
                           f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
                           "Sec-WebSocket-Version: 13\r\n\r\n").encode())
        status = self.file.readline()
        if b" 101" not in status:
            self.close()
            raise ConnectionError(f"Soloist refused the WebSocket: {status!r}")
        while self.file.readline() not in (b"\r\n", b""):
            pass

    def send(self, message):
        payload = json.dumps(message).encode()
        header = bytes([0x81])
        n = len(payload)
        if n < 126:
            header += bytes([0x80 | n])
        elif n < 65536:
            header += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            header += bytes([0x80 | 127]) + struct.pack(">Q", n)
        mask = os.urandom(4)
        self.sock.sendall(header + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))

    def _read(self, n):
        data = self.file.read(n)
        if len(data) < n:
            raise ConnectionError("Soloist closed the WebSocket")
        return data

    def receive(self):
        """The next JSON message."""
        parts = []
        while True:
            first, second = self._read(2)
            opcode, n = first & 0x0F, second & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read(8))[0]
            mask = self._read(4) if second & 0x80 else None
            payload = self._read(n)
            if mask:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
            if opcode == 0x8:
                raise ConnectionError("Soloist closed the WebSocket")
            if opcode == 0x9:   # ping
                self.sock.sendall(bytes([0x8A, 0x80 | len(payload)]) + b"\0\0\0\0" + payload)   # pong (zero mask)
                continue
            if opcode in (0x1, 0x0):
                parts.append(payload)
                if first & 0x80:
                    return json.loads(b"".join(parts))

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


def _connect(endpoint=None):
    endpoint = endpoint or soloist_endpoint()
    if endpoint is None:
        raise ConnectionError("Soloist is not running")
    return WebSocket(*endpoint)


def _wait_for(ws, kinds, deadline):
    while time.monotonic() < deadline:
        message = ws.receive()
        if message.get("type") in kinds:
            return message
    raise TimeoutError("Soloist did not answer")


def _entity_name(entity):
    return (((entity or {}).get("decorations") or {}).get("identity") or {}).get("name") or ""


def _cover(entity):
    decorations = (entity or {}).get("decorations") or {}
    covers = (decorations.get("visual_identity") or {}).get("cover") or []
    parent = ((decorations.get("parent") or {}).get("entity") or {})
    if not covers:
        covers = ((parent.get("decorations") or {}).get("visual_identity") or {}).get("cover") or []
    by_size = {c.get("size"): c.get("url") for c in covers if c.get("url")}
    for size in ("large", "xlarge", "default", "small"):
        if by_size.get(size):
            return by_size[size]
    return None


def describe(auth_state, playback=None):
    """What the launcher shows, from Soloist's auth_state and playback_state."""
    state = dict(logged_in=bool(auth_state.get("logged_in")), active=bool(auth_state.get("is_active")),
                 status="idle", title="", artist="", album="", context="", cover=None,
                 position_ms=0, at=time.time(), speed=0.0, duration_ms=0, shuffle=False, volume=None)
    if not playback:
        return state
    item = playback.get("item") or {}
    decorations = item.get("decorations") or {}
    position = playback.get("position") or {}
    state.update(
        active=bool(playback.get("is_active", state["active"])),
        status=playback.get("status") or "idle",
        title=_entity_name(item),
        artist=", ".join(_entity_name(c.get("entity", c)) for c in decorations.get("creators") or []),
        album=_entity_name((decorations.get("parent") or {}).get("entity")),
        context=_entity_name(playback.get("context")),
        cover=_cover(item),
        position_ms=int(position.get("position_ms") or 0),
        at=(position.get("timestamp_ms") or time.time() * 1000) / 1000,
        speed=float(position.get("speed") or 0.0),
        duration_ms=int((decorations.get("playback") or {}).get("duration_ms") or 0),
        shuffle=bool((playback.get("options") or {}).get("shuffle")),
        volume=playback.get("volume"))
    return state


def now(endpoint=None):
    """What Soloist is doing (see describe). Raises when it isn't running."""
    ws = _connect(endpoint)
    try:
        deadline = time.monotonic() + SOLOIST_TIMEOUT
        auth = _wait_for(ws, ("auth_state",), deadline)
        if not auth.get("logged_in"):
            return describe(auth)
        ws.send({"type": "command", "command": "get_state"})
        return describe(auth, _wait_for(ws, ("playback_state",), deadline))
    finally:
        ws.close()


def command(*commands, endpoint=None):
    """Send control commands, in order, e.g. command({"command": "play", "uri": ...}).
    Each must be accepted (command_result) before the next goes out."""
    ws = _connect(endpoint)
    try:
        deadline = time.monotonic() + SOLOIST_TIMEOUT
        auth = _wait_for(ws, ("auth_state",), deadline)
        if not auth.get("logged_in"):
            raise PermissionError("Soloist is not logged in")
        for c in commands:
            ws.send(dict(c, type="command"))
            answer = _wait_for(ws, ("command_result", "error"), deadline)
            if answer["type"] == "error":
                raise RuntimeError(f"Soloist: {answer.get('message')}")
    finally:
        ws.close()


def play(uri, endpoint=None):
    """Play a playlist, album, artist or song here (making the HTPC the active device)."""
    command({"command": "activate"}, {"command": "play", "uri": uri}, endpoint=endpoint)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) == 2 and argv[0] == "login":
        login(argv[1].strip())
        return 0
    if argv == ["status"]:
        print("Web API:", "conectado" if web_ready() else "não conectado")
        try:
            print("Soloist:", json.dumps(now(), ensure_ascii=False))
        except (OSError, TimeoutError) as e:
            print("Soloist:", e)
        return 0
    print("uso: htpc-spotify login CLIENT_ID | htpc-spotify status", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
