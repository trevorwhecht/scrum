"""spotify.py with the HTTP layer (spotify._http) faked; env and token files point at temp dirs."""
import json, os, stat, sys, tempfile, threading, time, unittest, unittest.mock, urllib.error, urllib.parse, urllib.request  # noqa: E401
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum"))
import mcp_bridge  # noqa: E402
import spotify  # noqa: E402

DEVICES = {"devices": [{"id": "d1", "name": "Living Room", "type": "Speaker", "is_active": True, "volume_percent": 30},
                       {"id": "d2", "name": "Kitchen", "type": "Speaker", "is_active": False, "volume_percent": 10},
                       {"id": "d3", "name": "Kitchen Island", "type": "Speaker", "is_active": False, "volume_percent": 5}]}
PLAYER = {"item": {"id": "t1", "type": "track", "name": "Song", "artists": [{"name": "A"}, {"name": "B"}],
                   "album": {"name": "Alb"}, "duration_ms": 200000}, "device": {"name": "Living Room"},
          "progress_ms": 65000, "is_playing": True}


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        (self.dir / "spotify.env").write_text("SPOTIFY_CLIENT_ID=cid\nSPOTIFY_CLIENT_SECRET=sek\n")
        p = unittest.mock.patch.dict(os.environ, {"SPOTIFY_ENV_FILE": str(self.dir / "spotify.env"),
                                                   "SPOTIFY_TOKEN_FILE": str(self.dir / "token.json")})
        p.start()
        self.addCleanup(p.stop)
        spotify._cache.update(access=None, exp=0.0)
        self.calls = []
        self.replies = []  # (status, obj) popped in order; falls back to {}
        self.routes = {}   # "METHOD path" -> (status, obj)
        h = unittest.mock.patch.object(spotify, "_http", side_effect=self.fake_http)
        h.start()
        self.addCleanup(h.stop)

    def logged_in(self):
        (self.dir / "token.json").write_text(json.dumps({"refresh_token": "rt"}))

    def fake_http(self, method, url, headers=None, data=None):
        u = urllib.parse.urlparse(url)
        self.calls.append((method, u.path, dict(urllib.parse.parse_qsl(u.query)), data, headers or {}, url))
        if url == spotify.TOKEN_URL:
            status, obj = self.routes.get("TOKEN", (200, {"access_token": "at", "expires_in": 3600}))
        else:
            key = f"{method} {u.path.replace('/v1', '', 1)}"
            status, obj = self.routes.get(key, (200, {}))
        return status, (json.dumps(obj).encode() if obj is not None else b"")

    def api_calls(self):
        return [c for c in self.calls if c[5] != spotify.TOKEN_URL]


class LoginTest(Base):
    def run_login(self, state_override=None):
        out = {}
        urls = []
        ready = threading.Event()

        def on_ready(url):
            urls.append(url)
            ready.set()
        port = 0
        import socket
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]

        def run():
            try:
                out["msg"] = spotify.login(port=port, ready=on_ready, timeout=30, open_browser=False)
            except mcp_bridge.ToolError as e:
                out["err"] = str(e)
        t = threading.Thread(target=run)
        t.start()
        self.assertTrue(ready.wait(30))
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(urls[0]).query))
        state = state_override or q["state"]
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/callback?code=CODE&state={state}", timeout=30)
        except urllib.error.HTTPError:
            pass
        t.join(30)
        return out, q, port

    def test_login_exchanges_code_and_saves_token_mode_600(self):
        self.routes["TOKEN"] = (200, {"access_token": "at", "refresh_token": "RT-NEW", "expires_in": 3600})
        out, q, port = self.run_login()
        self.assertNotIn("err", out)
        self.assertEqual(q["redirect_uri"], f"http://127.0.0.1:{port}/callback")
        self.assertEqual(q["client_id"], "cid")
        self.assertIn("playlist-read-private", q["scope"].split())
        self.assertIn("playlist-read-collaborative", q["scope"].split())
        for scope in ("user-read-playback-state", "user-modify-playback-state", "user-read-currently-playing",
                      "user-library-modify", "user-library-read"):
            self.assertIn(scope, q["scope"].split())
        tok = self.dir / "token.json"
        self.assertEqual(json.loads(tok.read_text()), {"refresh_token": "RT-NEW"})
        self.assertEqual(stat.S_IMODE(tok.stat().st_mode), 0o600)
        form = dict(urllib.parse.parse_qsl(self.calls[0][3].decode()))
        self.assertEqual((form["grant_type"], form["code"]), ("authorization_code", "CODE"))
        self.assertNotIn("sek", out["msg"])
        self.assertNotIn("RT-NEW", out["msg"])

    def test_login_rejects_bad_state(self):
        out, _, _ = self.run_login(state_override="WRONG")
        self.assertIn("state does not match", out["err"])
        self.assertEqual(self.calls, [])
        self.assertFalse((self.dir / "token.json").exists())


class TokenTest(Base):
    def test_token_refreshed_when_expired(self):
        self.logged_in()
        spotify.devices()
        spotify.devices()
        self.assertEqual(len([c for c in self.calls if c[5] == spotify.TOKEN_URL]), 1)  # cached on the second call
        self.assertEqual(self.api_calls()[0][4]["Authorization"], "Bearer at")
        spotify._cache["exp"] = time.time() + 30  # within 60 s of expiry
        spotify.devices()
        self.assertEqual(len([c for c in self.calls if c[5] == spotify.TOKEN_URL]), 2)

    def test_401_refreshes_once(self):
        self.logged_in()
        seq = iter([(401, {}), (200, DEVICES)])
        real = self.fake_http

        def http(method, url, headers=None, data=None):
            if url.startswith(spotify.API):
                real(method, url, headers, data)
                s, o = next(seq)
                return s, json.dumps(o).encode()
            return real(method, url, headers, data)
        with unittest.mock.patch.object(spotify, "_http", side_effect=http):
            self.assertEqual(len(spotify.devices()), 3)
        self.assertEqual(len([c for c in self.calls if c[5] == spotify.TOKEN_URL]), 2)

    def test_refresh_failure_is_tool_error(self):
        self.logged_in()
        self.routes["TOKEN"] = (400, {"error": "invalid_grant"})
        with self.assertRaises(mcp_bridge.ToolError) as cm:
            spotify.devices()
        self.assertIn("log in again", str(cm.exception))
        self.assertIn("spotify.py login", str(cm.exception))


class ControlTest(Base):
    def setUp(self):
        super().setUp()
        self.logged_in()
        self.routes["GET /me/player/devices"] = (200, DEVICES)

    def play_call(self):
        return [c for c in self.api_calls() if c[1].endswith("/me/player/play")][0]

    def test_devices_lists_fields(self):
        self.assertEqual(spotify.devices()[0], {"name": "Living Room", "type": "Speaker", "active": True, "volume": 30})

    def test_play_search_track_and_context(self):
        self.routes["GET /search"] = (200, {"tracks": {"items": [{"uri": "spotify:track:T1", "name": "Hit",
                                                                  "artists": [{"name": "Band"}]}]}})
        self.assertEqual(spotify.play("hit song", None, "living"), "Playing Hit by Band on living.")
        s = [c for c in self.api_calls() if c[1].endswith("/search")][0]
        self.assertEqual((s[2]["q"], s[2]["type"], s[2]["limit"]), ("hit song", "track", "1"))
        c = self.play_call()
        self.assertEqual(json.loads(c[3]), {"uris": ["spotify:track:T1"]})
        self.assertEqual(c[2], {"device_id": "d1"})
        self.calls.clear()
        self.routes["GET /search"] = (200, {"albums": {"items": [{"uri": "spotify:album:A1", "name": "Alb"}]}})
        spotify.play("alb", "album")
        c = self.play_call()
        self.assertEqual(json.loads(c[3]), {"context_uri": "spotify:album:A1"})
        self.assertEqual(c[2], {})

    def test_play_uri_direct(self):
        spotify.play("spotify:playlist:P1")
        self.assertEqual(json.loads(self.play_call()[3]), {"context_uri": "spotify:playlist:P1"})
        self.assertFalse([c for c in self.api_calls() if c[1].endswith("/search")])
        self.calls.clear()
        spotify.play("https://open.spotify.com/track/abc123?si=x")
        self.assertEqual(json.loads(self.play_call()[3]), {"uris": ["spotify:track:abc123"]})

    def own_pages(self, *pages):
        """GET /me/playlists answers page by page, keyed by offset; each page but the last has a next link."""
        real = self.fake_http

        def http(method, url, headers=None, data=None):
            u = urllib.parse.urlparse(url)
            if u.path == "/v1/me/playlists":
                self.calls.append((method, u.path, dict(urllib.parse.parse_qsl(u.query)), data, headers or {}, url))
                off = int(dict(urllib.parse.parse_qsl(u.query)).get("offset", 0))
                i = off // 50
                if isinstance(pages[0], int):
                    return pages[0], json.dumps({"error": {"status": pages[0], "message": "Insufficient client scope"}}).encode()
                return 200, json.dumps({"items": pages[i], "next": "more" if i + 1 < len(pages) else None}).encode()
            return real(method, url, headers, data)
        p = unittest.mock.patch.object(spotify, "_http", side_effect=http)
        p.start()
        self.addCleanup(p.stop)

    def test_play_own_playlist_by_name(self):
        first = [{"name": f"List {n}", "uri": f"spotify:playlist:L{n}"} for n in range(49)] + [None]
        self.own_pages(first, [{"name": "Beam Me Up", "uri": "spotify:playlist:BMU"}, {"name": "Beam Me Down"}])
        self.assertEqual(spotify.play("beam me up", "playlist", "Living Room"), "Playing Beam Me Up on Living Room.")
        lists = [c for c in self.api_calls() if c[1] == "/v1/me/playlists"]
        self.assertEqual([(c[2]["limit"], c[2]["offset"]) for c in lists], [("50", "0"), ("50", "50")])
        c = self.play_call()
        self.assertEqual((json.loads(c[3]), c[2]), ({"context_uri": "spotify:playlist:BMU"}, {"device_id": "d1"}))
        self.assertFalse([c for c in self.api_calls() if c[1].endswith("/search")])

    def test_play_own_playlist_ambiguous_and_fallback(self):
        self.own_pages([{"name": "Beam Me Up", "uri": "spotify:playlist:A"}, {"name": "Beam Me Up Live", "uri": "spotify:playlist:B"},
                        {"name": "Dinner", "uri": "spotify:playlist:C"}])
        with self.assertRaises(mcp_bridge.ToolError) as cm:
            spotify.play("beam", "playlist")
        self.assertEqual(str(cm.exception), "playlist 'beam' matches more than one: Beam Me Up, Beam Me Up Live")
        self.assertFalse([c for c in self.api_calls() if c[1].endswith("/me/player/play")])
        spotify.play("BEAM ME UP", "playlist")  # exact beats substring
        self.assertEqual(json.loads(self.play_call()[3]), {"context_uri": "spotify:playlist:A"})
        self.calls.clear()
        self.routes["GET /search"] = (200, {"playlists": {"items": [None, {"uri": "spotify:playlist:PUB", "name": "Opera Hits"}]}})
        self.assertEqual(spotify.play("opera", "playlist"),
                         "Playing Opera Hits (a public search result, not one of your playlists).")
        self.assertEqual(json.loads(self.play_call()[3]), {"context_uri": "spotify:playlist:PUB"})
        s = [c for c in self.api_calls() if c[1].endswith("/search")][0]
        self.assertEqual((s[2]["q"], s[2]["type"]), ("opera", "playlist"))

    def test_play_own_playlist_list_end_and_direct_uri(self):
        """An empty page ends the list even with a next link, and a spotify: URI never reads the list."""
        real = self.fake_http

        def http(method, url, headers=None, data=None):
            if urllib.parse.urlparse(url).path == "/v1/me/playlists":
                real(method, url, headers, data)
                return 200, json.dumps({"items": [], "next": "more"}).encode()
            return real(method, url, headers, data)
        self.routes["GET /search"] = (200, {"playlists": {"items": [{"uri": "spotify:playlist:PUB", "name": "Beam Me Up!"}]}})
        with unittest.mock.patch.object(spotify, "_http", side_effect=http):
            spotify.play("beam me up", "playlist")
            self.assertEqual(len([c for c in self.api_calls() if c[1] == "/v1/me/playlists"]), 1)
            self.calls.clear()
            spotify.play("spotify:playlist:P1", "playlist")
        self.assertFalse([c for c in self.api_calls() if c[1] == "/v1/me/playlists"])
        self.assertEqual(json.loads(self.play_call()[3]), {"context_uri": "spotify:playlist:P1"})

    def test_play_own_playlist_missing_scope(self):
        self.own_pages(403)
        with self.assertRaises(mcp_bridge.ToolError) as cm:
            spotify.play("beam me up", "playlist")
        self.assertIn("python3 skills/trevskills-scrum/spotify.py login", str(cm.exception))
        self.assertIn("playlist", str(cm.exception))
        self.assertFalse([c for c in self.api_calls() if c[1].endswith("/me/player/play") or c[1].endswith("/search")])

    def test_play_own_playlist_server_error_is_not_a_login_problem(self):
        self.own_pages(500)
        with self.assertRaises(mcp_bridge.ToolError) as cm:
            spotify.play("beam me up", "playlist")
        self.assertEqual(str(cm.exception), "Spotify GET /me/playlists failed (HTTP 500): Insufficient client scope")
        self.assertFalse([c for c in self.api_calls() if c[1].endswith("/me/player/play") or c[1].endswith("/search")])

    def shuffle_replies(self, *statuses):
        """PUT /me/player/shuffle answers these statuses in turn (then 204)."""
        seq = list(statuses)
        real = self.fake_http

        def http(method, url, headers=None, data=None):
            if urllib.parse.urlparse(url).path == "/v1/me/player/shuffle" and seq:
                real(method, url, headers, data)
                st = seq.pop(0)
                return st, json.dumps({"error": {"status": st, "message": "Player command failed: No active device found"}}).encode()
            return real(method, url, headers, data)
        p = unittest.mock.patch.object(spotify, "_http", side_effect=http)
        p.start()
        self.addCleanup(p.stop)

    def player_calls(self):
        return [(c[0], c[1].replace("/v1", "", 1), c[2]) for c in self.api_calls() if c[1].startswith("/v1/me/player/")
                and not c[1].endswith("/devices")]

    def test_play_shuffle(self):
        self.assertEqual(spotify.play("spotify:playlist:P1", None, "living", True), "Playing spotify:playlist:P1 on living. Shuffle on.")
        self.assertEqual(self.player_calls(), [("PUT", "/me/player/shuffle", {"state": "true", "device_id": "d1"}),
                                               ("PUT", "/me/player/play", {"device_id": "d1"})])
        self.calls.clear()
        self.assertEqual(spotify.play("spotify:playlist:P1", None, None, False), "Playing spotify:playlist:P1. Shuffle off.")
        self.assertEqual(self.player_calls(), [("PUT", "/me/player/shuffle", {"state": "false"}), ("PUT", "/me/player/play", {})])
        self.calls.clear()
        spotify.play("spotify:playlist:P1", None, "living")
        self.assertEqual(self.player_calls(), [("PUT", "/me/player/play", {"device_id": "d1"})])
        for bad in ("true", 1, 0, "yes", [True]):
            self.calls.clear()
            with self.assertRaises(mcp_bridge.ToolError) as cm:
                spotify.play("spotify:playlist:P1", None, "living", bad)
            self.assertEqual(str(cm.exception), "shuffle must be true or false")
            self.assertEqual(self.calls, [])

    def test_play_shuffle_retried_after_playback_starts(self):
        self.shuffle_replies(404)
        self.assertEqual(spotify.play("spotify:playlist:P1", None, "living", True), "Playing spotify:playlist:P1 on living. Shuffle on.")
        on = {"state": "true", "device_id": "d1"}
        self.assertEqual(self.player_calls(), [("PUT", "/me/player/shuffle", on), ("PUT", "/me/player/play", {"device_id": "d1"}),
                                               ("PUT", "/me/player/shuffle", on)])

    def test_play_shuffle_failing_twice_is_not_a_plain_success(self):
        self.shuffle_replies(404, 502)
        msg = spotify.play("spotify:playlist:P1", None, "living", True)
        self.assertTrue(msg.startswith("Playing spotify:playlist:P1 on living, but shuffle did not change: "), msg)
        self.assertIn("HTTP 502", msg)
        self.assertEqual([c[1] for c in self.player_calls()], ["/me/player/shuffle", "/me/player/play", "/me/player/shuffle"])

    def test_spotify_shuffle(self):
        self.assertEqual(spotify.shuffle(True, "living"), "Shuffle on.")
        self.assertEqual(self.player_calls(), [("PUT", "/me/player/shuffle", {"state": "true", "device_id": "d1"})])
        self.calls.clear()
        self.assertEqual(spotify.shuffle(False), "Shuffle off.")
        self.assertEqual(self.player_calls(), [("PUT", "/me/player/shuffle", {"state": "false"})])
        for bad in (None, "true", 1, "off"):
            self.calls.clear()
            with self.assertRaises(mcp_bridge.ToolError) as cm:
                spotify.shuffle(bad, "living")
            self.assertEqual(str(cm.exception), "on must be true or false")
            self.assertEqual(self.calls, [])
        self.routes["PUT /me/player/shuffle"] = (404, {})
        with self.assertRaisesRegex(mcp_bridge.ToolError, "spotify_transfer"):
            spotify.shuffle(True)

    def test_play_no_hit(self):
        self.routes["GET /search"] = (200, {"tracks": {"items": []}})
        with self.assertRaises(mcp_bridge.ToolError):
            spotify.play("zzzz")
        self.assertFalse([c for c in self.api_calls() if c[1].endswith("/me/player/play")])

    def test_device_ambiguous_lists_choices(self):
        with self.assertRaises(mcp_bridge.ToolError) as cm:
            spotify.play("spotify:track:x", None, "ki")
        self.assertIn("Kitchen, Kitchen Island", str(cm.exception))
        self.assertFalse([c for c in self.api_calls() if c[1].endswith("/me/player/play")])
        spotify.play("spotify:track:x", None, "KITCHEN")  # exact beats substring
        self.assertEqual(self.play_call()[2], {"device_id": "d2"})

    def test_duplicate_device_name_is_an_error(self):
        self.routes["GET /me/player/devices"] = (200, {"devices": [
            {"id": "a1", "name": "Den", "type": "Speaker"}, {"id": "a2", "name": "Den", "type": "Smartphone"}]})
        with self.assertRaises(mcp_bridge.ToolError) as cm:
            spotify.play("spotify:track:x", None, "den")
        self.assertIn("more than one device is named 'Den' (Speaker, Smartphone)", str(cm.exception))
        self.assertFalse([c for c in self.api_calls() if c[1].endswith("/me/player/play")])

    def test_transport_endpoints(self):
        for action, method, path in [("pause", "PUT", "/me/player/pause"), ("resume", "PUT", "/me/player/play"),
                                     ("next", "POST", "/me/player/next"), ("previous", "POST", "/me/player/previous")]:
            self.calls.clear()
            spotify.transport(action, "Living Room")
            c = self.api_calls()[-1]
            self.assertEqual((c[0], c[1], c[2]), (method, "/v1" + path, {"device_id": "d1"}), action)
        self.calls.clear()
        spotify.transfer("kitchen island")
        c = self.api_calls()[-1]
        self.assertEqual((c[0], c[1], json.loads(c[3])), ("PUT", "/v1/me/player", {"device_ids": ["d3"], "play": True}))
        self.calls.clear()
        spotify.set_volume(15)
        c = self.api_calls()[-1]
        self.assertEqual((c[0], c[1], c[2]), ("PUT", "/v1/me/player/volume", {"volume_percent": "15"}))

    def test_no_active_device_message(self):
        self.routes["PUT /me/player/pause"] = (404, {"error": {"message": "Player command failed: No active device found"}})
        with self.assertRaises(mcp_bridge.ToolError) as cm:
            spotify.transport("pause")
        self.assertIn("spotify_transfer", str(cm.exception))

    def test_volume_range(self):
        for bad in (-1, 101, 5.5, "5", True, None):
            with self.assertRaises(mcp_bridge.ToolError, msg=repr(bad)):
                spotify.set_volume(bad)
        self.assertEqual(self.calls, [])
        spotify.set_volume(0)
        spotify.set_volume(100)

    BASE_NP = {"track": "Song", "artists": "A, B", "album": "Alb", "device": "Living Room",
               "playing": True, "progress_seconds": 65, "duration_seconds": 200}

    def contains_calls(self):
        return [c for c in self.api_calls() if c[1] == "/v1/me/library/contains"]

    def test_now_playing(self):
        self.routes["GET /me/player"] = (200, PLAYER)
        self.routes["GET /me/library/contains"] = (200, [True])
        self.assertEqual(spotify.now_playing(), {**self.BASE_NP, "saved": True})
        c = self.contains_calls()[0]
        self.assertEqual((c[0], c[2]), ("GET", {"uris": "spotify:track:t1"}))
        self.routes["GET /me/library/contains"] = (200, [False])
        self.assertEqual(spotify.now_playing(), {**self.BASE_NP, "saved": False})

    def test_now_playing_saved_check_fails(self):
        self.routes["GET /me/player"] = (200, PLAYER)
        self.routes["GET /me/library/contains"] = (500, {"error": {"message": "boom"}})
        r = spotify.now_playing()
        self.assertEqual({k: v for k, v in r.items() if k != "saved_error"}, {**self.BASE_NP, "saved": None})
        self.assertIn("500", r["saved_error"])
        self.assertNotIn(spotify.LOGIN, r["saved_error"])
        self.routes["GET /me/library/contains"] = (403, {"error": {"message": "Insufficient client scope"}})
        r = spotify.now_playing()
        self.assertIsNone(r["saved"])
        self.assertIn(spotify.LOGIN, r["saved_error"])
        for bad in ([], {"a": 1}, ["x"], [None], "yes"):
            self.routes["GET /me/library/contains"] = (200, bad)
            r = spotify.now_playing()
            self.assertIsNone(r["saved"], repr(bad))
            self.assertTrue(r["saved_error"], repr(bad))
        self.routes["GET /me/library/contains"] = (200, [True])
        self.assertNotIn("saved_error", spotify.now_playing())
        real = self.fake_http

        def boom(method, url, headers=None, data=None):
            if "/me/library/contains" in url:
                raise urllib.error.URLError("down")
            return real(method, url, headers, data)
        with unittest.mock.patch.object(spotify, "_http", side_effect=boom):
            r = spotify.now_playing()
        self.assertIsNone(r["saved"])
        self.assertTrue(r["saved_error"])
        self.assertEqual(r["track"], "Song")

    def test_now_playing_not_a_saveable_track(self):
        for item in ({"name": "Local", "artists": [], "duration_ms": 1000},
                     {**PLAYER["item"], "type": "episode"}):
            self.calls.clear()
            self.routes["GET /me/player"] = (200, {**PLAYER, "item": item})
            r = spotify.now_playing()
            self.assertIsNone(r["saved"])
            self.assertNotIn("saved_error", r)
            self.assertEqual(self.contains_calls(), [])

    def test_now_playing_empty(self):
        self.routes["GET /me/player"] = (204, None)
        self.assertEqual(spotify.now_playing(), "Nothing is playing")
        self.assertEqual(self.contains_calls(), [])

    def test_save_current(self):
        self.routes["GET /me/player"] = (200, PLAYER)
        self.assertEqual(spotify.save_current(), "Saved Song to your library.")
        c = self.api_calls()[-1]
        self.assertEqual((c[0], c[1], c[2], c[3]), ("PUT", "/v1/me/library", {"uris": "spotify:track:t1"}, None))
        self.assertFalse([x for x in self.api_calls() if x[1] == "/v1/me/tracks"])

    def test_save_current_nothing_playing(self):
        self.routes["GET /me/player"] = (204, None)
        with self.assertRaises(mcp_bridge.ToolError):
            spotify.save_current()
        self.assertFalse([c for c in self.api_calls() if c[0] == "PUT"])


if __name__ == "__main__":
    unittest.main()
