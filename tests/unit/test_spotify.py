# SPDX-License-Identifier: GPL-3.0-or-later
import base64
import hashlib
import json
import os
import socket
import struct
import threading

import pytest

from htpc import spotify


@pytest.fixture
def logged_in(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    spotify.save_auth({"client_id": "abc", "refresh_token": "r", "access_token": "t", "expires_at": 9e12})
    spotify._contexts.clear()
    return tmp_path


def fake_get(pages):
    def get(url, token):
        assert token == "t"
        for prefix, data in pages.items():
            if url.startswith(spotify.API + prefix):
                return json.dumps(data).encode()
        raise AssertionError("unexpected " + url)
    return get


def test_login_file_is_private(logged_in):
    assert spotify.web_ready()
    assert oct(os.stat(spotify.auth_file()).st_mode & 0o777) == "0o600"


def test_pkce_challenge_is_the_sha256_of_the_verifier():
    verifier, challenge = spotify.pkce()
    expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    assert challenge == expected and 43 <= len(verifier) <= 128
    url = spotify.login_url("abc", challenge, "s")
    assert "redirect_uri=http%3A%2F%2F127.0.0.1%3A8888%2Fcallback" in url and "code_challenge_method=S256" in url


def test_expired_token_is_refreshed(logged_in):
    spotify.save_auth(dict(spotify.load_auth(), expires_at=0))
    sent = {}

    def post(url, data):
        sent.update(data)
        return json.dumps({"access_token": "new", "expires_in": 3600}).encode()

    assert spotify.access_token(post) == "new"
    assert sent["grant_type"] == "refresh_token" and sent["client_id"] == "abc"
    assert spotify.load_auth()["refresh_token"] == "r"


def test_playlists_and_albums(logged_in):
    get = fake_get({
        "/me/playlists": {"items": [{"uri": "spotify:playlist:1", "name": "Rock", "owner": {"display_name": "Mu"},
                                     "images": [{"url": "big", "width": 640}, {"url": "mid", "width": 300},
                                                {"url": "tiny", "width": 60}]}, None]},
        "/me/albums": {"items": [{"album": {"uri": "spotify:album:2", "name": "Abbey Road",
                                            "artists": [{"name": "The Beatles"}], "images": []}}]}})
    [p] = spotify.playlists(get)
    assert (p["title"], p["subtitle"], p["poster"], p["source"], p["sp_type"]) == ("Rock", "Mu", "mid", "spotify", "playlist")
    [a] = spotify.albums(get)
    assert (a["uri"], a["subtitle"], a["poster"]) == ("spotify:album:2", "The Beatles", None)


def test_recent_groups_by_where_it_was_played(logged_in):
    def track(n, album="spotify:album:a"):
        return {"uri": f"spotify:track:{n}", "name": f"Song {n}", "artists": [{"name": "Band"}],
                "album": {"uri": album, "name": "Album A", "artists": [{"name": "Band"}], "images": [{"url": "c"}]}}
    get = fake_get({
        "/me/player/recently-played": {"items": [
            {"track": track(1), "context": {"type": "playlist", "uri": "spotify:playlist:p"}},
            {"track": track(2), "context": {"type": "playlist", "uri": "spotify:playlist:p"}},
            {"track": track(3), "context": {"type": "album", "uri": "spotify:album:a"}},
            {"track": track(4), "context": {"type": "collection", "uri": "spotify:user:mu:collection"}},
            {"track": track(5), "context": None}]},
        "/playlists/p": {"name": "Mix", "images": [{"url": "m"}], "owner": {"display_name": "Spotify"}}})
    cards = spotify.recent(get)
    assert [(c["sp_type"], c["uri"]) for c in cards] == [
        ("playlist", "spotify:playlist:p"), ("album", "spotify:album:a"),
        ("track", "spotify:track:4"), ("track", "spotify:track:5")]
    assert cards[0]["title"] == "Mix" and cards[1]["title"] == "Album A"


def test_endpoint_from_soloist_files(tmp_path):
    assert spotify.soloist_endpoint(tmp_path) is None
    (tmp_path / "ws.port").write_text("41234\n")
    assert spotify.soloist_endpoint(tmp_path) == ("127.0.0.1", 41234)
    (tmp_path / "ws.addr").write_text("127.0.0.1:5555")
    assert spotify.soloist_endpoint(tmp_path) == ("127.0.0.1", 5555)


PLAYBACK = {
    "type": "playback_state", "status": "playing", "volume": 40, "is_active": True,
    "item": {"uri": "spotify:track:1", "entity_type": "track", "decorations": {
        "identity": {"name": "Song"}, "creators": [{"entity": {"decorations": {"identity": {"name": "Band"}}}}],
        "parent": {"entity": {"decorations": {"identity": {"name": "Album"}}}},
        "visual_identity": {"cover": [{"url": "s", "size": "small"}, {"url": "l", "size": "large"}]},
        "playback": {"duration_ms": 200000}}},
    "context": {"uri": "spotify:playlist:p", "decorations": {"identity": {"name": "Mix"}}},
    "position": {"position_ms": 1000, "timestamp_ms": 1, "speed": 1.0},
    "options": {"shuffle": True}}


class FakeSoloist(threading.Thread):
    """A local WebSocket server answering like Soloist."""

    def __init__(self, logged_in=True):
        super().__init__(daemon=True)
        self.server = socket.socket()
        self.server.bind(("127.0.0.1", 0))
        self.server.listen()
        self.port = self.server.getsockname()[1]
        self.logged_in, self.received = logged_in, []
        self.start()

    def run(self):
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            with conn:
                f = conn.makefile("rb")
                key = ""
                while (line := f.readline()) not in (b"\r\n", b""):
                    if line.lower().startswith(b"sec-websocket-key:"):
                        key = line.split(b":", 1)[1].strip().decode()
                accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest())
                conn.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                             b"Sec-WebSocket-Accept: " + accept + b"\r\n\r\n")
                self.send(conn, {"type": "auth_state", "logged_in": self.logged_in, "is_active": False})
                self.send(conn, {"type": "volume_changed", "volume": 3})   # noise to skip
                while True:
                    try:
                        message = self.receive(f)
                    except ConnectionError:
                        break
                    self.received.append(message)
                    if message["command"] == "get_state":
                        self.send(conn, PLAYBACK)
                    else:
                        self.send(conn, {"type": "command_result", "command": message["command"]})

    @staticmethod
    def send(conn, message):
        data = json.dumps(message).encode()
        header = bytes([0x81, 126]) + struct.pack(">H", len(data)) if len(data) >= 126 else bytes([0x81, len(data)])
        conn.sendall(header + data)

    @staticmethod
    def receive(f):
        head = f.read(2)
        if len(head) < 2:
            raise ConnectionError
        n = head[1] & 0x7F
        if n == 126:
            n = struct.unpack(">H", f.read(2))[0]
        mask = f.read(4)
        payload = bytes(b ^ mask[i % 4] for i, b in enumerate(f.read(n)))
        return json.loads(payload)


def test_now_playing_from_soloist():
    server = FakeSoloist()
    state = spotify.now(("127.0.0.1", server.port))
    assert (state["title"], state["artist"], state["album"], state["context"], state["cover"]) == \
        ("Song", "Band", "Album", "Mix", "l")
    assert state["status"] == "playing" and state["duration_ms"] == 200000 and state["shuffle"]


def test_play_activates_then_plays():
    server = FakeSoloist()
    spotify.play("spotify:playlist:p", endpoint=("127.0.0.1", server.port))
    assert [m["command"] for m in server.received] == ["activate", "play"]
    assert server.received[1]["uri"] == "spotify:playlist:p" and server.received[1]["type"] == "command"


def test_not_paired_yet():
    server = FakeSoloist(logged_in=False)
    assert spotify.now(("127.0.0.1", server.port))["logged_in"] is False
    with pytest.raises(PermissionError):
        spotify.play("spotify:track:1", endpoint=("127.0.0.1", server.port))
