"""sonos.py with SoCo faked through sys.modules."""
import os, sys, tempfile, threading, types, unittest, unittest.mock  # noqa: E401
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum"))
import mcp_bridge  # noqa: E402
import sonos  # noqa: E402


class Item:
    def __init__(self, title, uri="x-sonosapi:1"):
        self.title = title
        self.resources = [types.SimpleNamespace(uri=uri)] if uri else []
        self.resource_meta_data = "META-" + title


class Clock:
    def __init__(self):
        self.now, self.slept = 0.0, 0.0

    def monotonic(self):
        return self.now

    def sleep(self, secs):
        self.now += secs
        self.slept += secs


class Spk:
    clock = None  # setUp gives every fake speaker the test's clock

    def __init__(self, name, vol=20, lib=None):
        self.player_name, self.volume, self.calls = name, vol, []
        self.group = types.SimpleNamespace(coordinator=self)
        self.music_library = types.SimpleNamespace(**(lib or {}))
        self.refuse = None
        self.playlists = []
        self.mode = "NORMAL"
        self.queue_size, self.tracks = 0, []
        self.mute, self.state = False, "PLAYING"
        self.uri, self.title, self.artist = "x-sonos-spotify:spotify%3atrack%3a1", "Song", "Band"
        self.moving, self.starts_at = True, 0.0  # before starts_at it is TRANSITIONING at 0:00:00
        self.on = {}  # call name -> what the speaker does once it accepts that call

    def get_current_track_info(self):
        secs = max(0, int(self.clock.now - self.starts_at)) if self.moving else 83
        return {"title": self.title, "artist": self.artist, "uri": self.uri,
                "position": f"0:{secs // 60:02d}:{secs % 60:02d}"}

    def remove_range_from_queue(self, start, num_tracks):
        self.calls.append(("remove_range", (start, num_tracks), {}))
        del self.tracks[start:start + num_tracks]
        self.queue_size = len(self.tracks)

    def get_sonos_playlists(self):
        return self.playlists

    @property
    def play_mode(self):
        if self.refuse == "play_mode":
            raise RuntimeError("UPnP Error 800")
        return self.mode

    @play_mode.setter
    def play_mode(self, mode):
        if self.refuse == "play_mode":
            raise RuntimeError("UPnP Error 800")
        self.calls.append(("play_mode", (mode,), {}))
        self.mode = mode

    def get_current_transport_info(self):
        if self.clock.now < self.starts_at:
            return {"current_transport_state": "TRANSITIONING"}
        return {"current_transport_state": self.state}

    def _rec(self, n):
        def f(*a, **k):
            if self.refuse == n:
                raise RuntimeError("Illegal seek target")
            self.calls.append((n, a, k))
            self.on.get(n, lambda: None)()
        return f

    def __getattr__(self, n):
        if n in ("pause", "play", "next", "play_uri", "clear_queue", "add_to_queue", "play_from_queue"):
            return self._rec(n)
        raise AttributeError(n)


class ShareLink:
    """soco.plugins.sharelink.ShareLinkPlugin: adds a two-track playlist at the end of the speaker's queue."""
    def __init__(self, spk):
        self.spk = spk

    def add_share_link_to_queue(self, uri):
        spk = self.spk
        if spk.refuse == "link":
            raise RuntimeError("UPnP Error 800")
        first = len(spk.tracks) + 1
        spk.tracks += [uri + " 1", uri + " 2"]
        spk.queue_size = len(spk.tracks)
        spk.calls.append(("add_link", (uri,), {}))
        spk.on.get("add_link", lambda: None)()
        return first


class SonosTest(unittest.TestCase):
    def setUp(self):
        self.stations = {"favorites": [{"title": "KBSU", "uri": "x-sonosapi:kbsu"}, {"title": "KBSX", "uri": "x-sonosapi:kbsx"}],
                         "returned": 2, "total": 2}
        self.fav = [Item("Morning Jazz"), Item("Morning Rock"), Item("Dinner")]
        self.lib = {"get_sonos_favorites": lambda: self.fav, "get_favorite_radio_stations": lambda: self.stations}
        self.kitchen = Spk("Kitchen", 15, self.lib)
        self.den = Spk("Den", 30, self.lib)
        self.kitchen.playlists = self.den.playlists = [Item("Mix", None)]
        self.den.group = types.SimpleNamespace(coordinator=self.kitchen)
        self.found = {self.kitchen, self.den}
        fake = types.SimpleNamespace(discover=lambda timeout=5: self.found)
        share = types.SimpleNamespace(ShareLinkPlugin=ShareLink)
        p = unittest.mock.patch.dict(sys.modules, {"soco": fake, "soco.plugins": types.SimpleNamespace(sharelink=share),
                                                   "soco.plugins.sharelink": share})
        p.start()
        self.addCleanup(p.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.link_file = Path(tmp.name) / "state" / "sonos-link"
        env = unittest.mock.patch.dict(os.environ, {"SCRUM_SONOS_LINK": str(self.link_file)})
        env.start()
        self.addCleanup(env.stop)
        self.clock = Spk.clock = Clock()
        t = unittest.mock.patch.object(sonos, "time", self.clock, create=True)
        t.start()
        self.addCleanup(t.stop)

    def check(self, **attrs):
        """Judge a one-room group whose speaker is set to `attrs`: (playing, seconds waited)."""
        self.clock.now = 0.0
        spk = Spk("Kitchen")
        spk.__dict__.update(attrs)
        got = sonos._check([(spk, [spk])], 8, started=False)[0]
        return got["playing"], self.clock.now

    def test_sonos_really_playing(self):
        self.assertEqual(self.check(), (True, 2.0))
        self.assertEqual(self.check(moving=False), (False, 8.0))
        vli = "x-sonos-vli:RINCON_1:2,spotify:abc"
        self.assertEqual(self.check(moving=False, uri=vli), (False, 8.0))
        self.assertEqual(self.check(mute=True), (False, 0.0))
        self.assertEqual(self.check(volume=0), (False, 0.0))
        for uri in ("x-rincon-mp3radio://kbsu", "x-sonosapi-stream:s1", "x-rincon-stream:RINCON_1",
                    "x-sonos-htastream:RINCON_1:spdif"):
            self.assertEqual(self.check(moving=False, uri=uri), (True, 0.0), uri)
        self.assertEqual(self.check(moving=False, uri="x-sonosapi-hls-static:t"), (False, 8.0))
        self.assertEqual(self.check(starts_at=3.0), (True, 4.0))
        self.assertEqual(self.check(state="STOPPED"), (False, 0.0))
        self.assertEqual(self.check(state="TRANSITIONING"), (False, 8.0))
        for readings, playing in ([("a", 0), ("b", 200)], False), ([("a", 100), ("a", 0), ("a", 1), ("a", 2)], True):
            left = list(readings)

            def info():
                uri, secs = left.pop(0) if len(left) > 1 else left[0]
                return {"uri": uri, "position": f"0:{secs // 60:02d}:{secs % 60:02d}"}

            self.assertIs(self.check(get_current_track_info=info)[0], playing, readings)
        for uri, playing in (("x-rincon-stream:1", True), ("x-sonos-spotify:1", False)):
            unknown = lambda: {"uri": uri, "position": "NOT_IMPLEMENTED"}  # noqa: B023, E731
            self.assertIs(self.check(get_current_track_info=unknown)[0], playing, uri)
        spk, self.clock.now = Spk("Kitchen"), 0.0
        spk.get_current_transport_info = lambda: {"current_transport_state": "STOPPED" if self.clock.now < 1 else "PLAYING"}
        self.assertTrue(sonos._check([(spk, [spk])], 8, started=True)[0]["playing"])
        quiet, loud = Spk("Kitchen", 0), Spk("Den", 20)
        self.clock.now = 0.0
        self.assertTrue(sonos._check([(quiet, [quiet, loud])], 8, started=False)[0]["playing"])

    def test_sonos_rooms(self):
        row = {"state": "PLAYING", "group": "Kitchen", "muted": False, "playing": True, "track": "Song", "artist": "Band"}
        self.assertEqual(sonos.rooms(), [{"room": "Den", "volume": 30, **row}, {"room": "Kitchen", "volume": 15, **row}])
        self.assertEqual(list(sonos.rooms()[0]),
                         ["room", "state", "volume", "group", "muted", "playing", "track", "artist"])
        self.kitchen.moving, self.den.mute, self.clock.slept = False, True, 0.0
        frozen = sonos.rooms()
        self.assertEqual([(r["state"], r["playing"], r["muted"]) for r in frozen],
                         [("PLAYING", False, True), ("PLAYING", False, False)])
        self.assertEqual(self.clock.slept, 8.0)
        solo = Spk("Office", 10)  # a second frozen group shares the one wait
        solo.moving = False
        self.found.add(solo)
        self.clock.slept = 0.0
        sonos.rooms()
        self.assertEqual(self.clock.slept, 8.0)
        for spk in self.found:
            spk.state = "STOPPED"
        self.clock.slept, self.kitchen.title, self.kitchen.artist = 0.0, "", ""
        stopped = sonos.rooms()
        self.assertEqual(self.clock.slept, 0.0)
        self.assertEqual((stopped[1]["playing"], stopped[1]["track"], stopped[1]["artist"]), (False, "", ""))

        class Dropped(Spk):
            @property
            def volume(self):
                raise OSError("gone")

            @volume.setter
            def volume(self, level):
                pass

        self.found = {self.kitchen, self.den, Dropped("Attic")}
        rows = sonos.rooms()
        self.assertEqual(rows[0], {"room": "Attic", "error": "OSError: gone"})
        self.assertEqual([r["room"] for r in rows], ["Attic", "Den", "Kitchen"])

    def test_sonos_rooms_none_found(self):
        self.found = None
        with self.assertRaisesRegex(mcp_bridge.ToolError, "no Sonos speakers answered.*network"):
            sonos.rooms()

    def test_sonos_play_kinds(self):
        self.assertIn("Dinner", sonos.play("den", "favorite", "dinner"))
        self.assertEqual(self.kitchen.calls[-1], ("play_uri", ("x-sonosapi:1", "META-Dinner"), {"title": "Dinner"}))
        self.assertEqual(self.den.calls, [])
        sonos.play("Kitchen", "station", "kbsu")
        self.assertEqual(self.kitchen.calls[-1], ("play_uri", ("x-sonosapi:kbsu", ""), {"title": "KBSU"}))
        self.stations = [Item("KBSU")]  # an iterable of items works too
        sonos.play("Kitchen", "station", "kbs")
        self.assertEqual(self.kitchen.calls[-1][1][0], "x-sonosapi:1")
        sonos.play("Kitchen", "playlist", "Mix")
        self.assertEqual([c[0] for c in self.kitchen.calls[-3:]], ["clear_queue", "add_to_queue", "play_from_queue"])

    def test_sonos_play_playlist_uses_speaker_call(self):
        self.den.playlists = [Item("Beam Me Up", None), Item("Dinner Mix", None)]
        self.assertFalse(hasattr(self.den.music_library, "get_sonos_playlists"))
        self.assertEqual(sonos.play("Den", "playlist", "beam me up"), "Playing Beam Me Up on Kitchen.")
        self.assertEqual([(c[0], c[1][0].title if c[0] == "add_to_queue" else c[1]) for c in self.kitchen.calls],
                         [("clear_queue", ()), ("add_to_queue", "Beam Me Up"), ("play_from_queue", (0,))])
        self.assertEqual(self.den.calls, [])

    def test_sonos_play_no_match_points_to_spotify(self):
        hint = "Spotify playlists play with spotify_play, kind playlist, device Den"
        for kind, name, choices in [("playlist", "beam me up", "choices: Mix"), ("favorite", "Opera", "choices: Morning Jazz"),
                                    ("station", "npr", "choices: KBSU, KBSX")]:
            with self.assertRaises(mcp_bridge.ToolError) as cm:
                sonos.play("Den", kind, name)
            self.assertIn(choices, str(cm.exception), kind)
            self.assertIn(hint, str(cm.exception), kind)
        self.den.playlists = []
        with self.assertRaises(mcp_bridge.ToolError) as cm:
            sonos.play("Den", "playlist", "beam me up")
        self.assertEqual(str(cm.exception), "no playlist 'beam me up'; choices: none. " + hint + ".")
        for room, name, msg in [("Garage", "Dinner", "no room 'Garage'; choices: Den, Kitchen"),
                                ("Den", "Morning", "favorite 'Morning' matches more than one: Morning Jazz, Morning Rock")]:
            with self.assertRaises(mcp_bridge.ToolError) as cm:
                sonos.play(room, "favorite", name)
            self.assertEqual(str(cm.exception), msg)
        self.assertEqual(self.kitchen.calls + self.den.calls, [])

    def test_sonos_play_shuffle(self):
        self.kitchen.mode, self.kitchen.queue_size = "REPEAT_ALL", 10
        with unittest.mock.patch.object(sonos.random, "randrange", return_value=7) as rr:
            self.assertEqual(sonos.play("Den", "playlist", "mix", True), "Playing Mix on Kitchen. Shuffle on.")
        rr.assert_called_once_with(10)
        self.assertEqual([(c[0], c[1]) for c in self.kitchen.calls if c[0] != "add_to_queue"],
                         [("clear_queue", ()), ("play_mode", ("SHUFFLE",)), ("play_from_queue", (7,))])
        self.kitchen.calls.clear()
        self.kitchen.mode = "SHUFFLE_REPEAT_ONE"
        self.assertEqual(sonos.play("Den", "playlist", "mix", False), "Playing Mix on Kitchen. Shuffle off.")
        self.assertEqual([(c[0], c[1]) for c in self.kitchen.calls if c[0] != "add_to_queue"],
                         [("clear_queue", ()), ("play_mode", ("REPEAT_ONE",)), ("play_from_queue", (0,))])
        self.kitchen.calls.clear()
        self.kitchen.queue_size = 0  # a queue whose size is not known yet starts at the top
        sonos.play("Den", "playlist", "mix", True)
        self.assertEqual(self.kitchen.calls[-1], ("play_from_queue", (0,), {}))
        self.kitchen.mode = "REPEAT_ONE"
        self.kitchen.calls.clear()
        sonos.play("Den", "playlist", "mix")
        self.assertEqual([c[0] for c in self.kitchen.calls], ["clear_queue", "add_to_queue", "play_from_queue"])
        self.assertEqual(self.kitchen.mode, "REPEAT_ONE")
        self.kitchen.calls.clear()
        for kind, name in [("favorite", "Dinner"), ("station", "kbsu")]:
            self.assertEqual(sonos.play("Den", kind, name, True),
                             f"Playing {name.upper() if kind == 'station' else name} on Kitchen. Shuffle was not applied: "
                             "it works only on a Sonos playlist.")
        self.assertEqual([c[0] for c in self.kitchen.calls], ["play_uri", "play_uri"])
        self.kitchen.calls.clear()
        for bad in ("true", 1, 0, "yes", [True]):
            with self.assertRaisesRegex(mcp_bridge.ToolError, "^shuffle must be true or false$"):
                sonos.play("Den", "playlist", "mix", bad)
        self.assertEqual(self.kitchen.calls + self.den.calls, [])
        self.assertEqual(self.kitchen.mode, "REPEAT_ONE")

    def test_sonos_shuffle(self):
        self.kitchen.mode = "REPEAT_ALL"
        self.assertEqual(sonos.shuffle("den", True), "Shuffle on for Kitchen.")
        self.assertEqual(self.kitchen.mode, "SHUFFLE")
        self.assertEqual(sonos.shuffle("Den", False), "Shuffle off for Kitchen.")
        self.assertEqual(self.kitchen.mode, "REPEAT_ALL")
        self.kitchen.mode = "NORMAL"
        sonos.shuffle("Kitchen", True)
        self.assertEqual(self.kitchen.mode, "SHUFFLE_NOREPEAT")
        self.assertEqual(self.den.calls, [])
        self.kitchen.calls.clear()
        self.kitchen.refuse = "play_mode"
        with self.assertRaises(mcp_bridge.ToolError) as cm:
            sonos.shuffle("Den", False)
        self.assertIn("Kitchen refused shuffle", str(cm.exception))
        self.assertIn("use spotify_shuffle", str(cm.exception))
        self.kitchen.refuse = None
        self.found = None  # a refused value never reaches the network
        for bad in (None, "true", 1, "off"):
            with self.assertRaises(mcp_bridge.ToolError) as cm:
                sonos.shuffle("Den", bad)
            self.assertEqual(str(cm.exception), "on must be true or false")
        self.assertEqual(self.kitchen.calls, [])
        self.assertEqual(self.kitchen.mode, "SHUFFLE_NOREPEAT")

    def test_sonos_play_unknown_and_ambiguous(self):
        for room, name, msg in [("Garage", "Dinner", "Den, Kitchen"), ("Den", "Morning", "Morning Jazz, Morning Rock"),
                                ("Den", "Opera", "Dinner")]:
            with self.assertRaisesRegex(mcp_bridge.ToolError, msg):
                sonos.play(room, "favorite", name)
        self.assertEqual(self.kitchen.calls, [])
        for name, msg in [("kbs", "KBSU, KBSX"), ("npr", "KBSU")]:
            with self.assertRaisesRegex(mcp_bridge.ToolError, msg):
                sonos.play("Den", "station", name)
        self.assertEqual(self.kitchen.calls, [])

    def test_sonos_transport_uses_coordinator(self):
        sonos.transport("Den", "pause")
        sonos.transport("Den", "resume")
        sonos.transport("Den", "next")
        self.assertEqual([c[0] for c in self.kitchen.calls], ["pause", "play", "next"])
        self.assertEqual(self.den.calls, [])

    def refused(self, call):
        with self.assertRaises(mcp_bridge.ToolError) as cm:
            call()
        return str(cm.exception)

    def test_sonos_play_and_resume_report_real_playback(self):
        self.kitchen.mute = self.den.mute = True
        self.assertEqual(sonos.transport("Den", "resume"), "Playing Song by Band on Kitchen.")
        self.assertEqual((self.kitchen.mute, self.den.mute), (False, False))
        self.assertEqual((self.kitchen.volume, self.den.volume), (15, 30))
        self.kitchen.title = ""
        self.assertEqual(sonos.transport("Den", "resume"), "Playing by Band on Kitchen.")
        self.kitchen.title, self.kitchen.artist = "Song", ""
        self.assertEqual(sonos.transport("Den", "resume"), "Playing Song on Kitchen.")
        self.kitchen.title = ""
        self.assertEqual(sonos.transport("Den", "resume"), "Playing on Kitchen.")
        self.den.mute = True
        self.assertEqual(sonos.play("Den", "station", "kbsu"), "Playing KBSU on Kitchen.")
        self.assertFalse(self.den.mute)
        self.kitchen.moving = False
        for call in (lambda: sonos.play("Den", "station", "kbsu"), lambda: sonos.play("Den", "playlist", "mix")):
            self.assertEqual(self.refused(call), "Nothing is playing on Kitchen: no track is moving.")
        self.kitchen.state = "STOPPED"
        self.assertEqual(self.refused(lambda: sonos.play("Den", "favorite", "Dinner")),
                         "Nothing is playing on Kitchen: it is stopped.")
        self.assertTrue(self.refused(lambda: sonos.transport("Den", "resume"))
                        .startswith("Nothing is playing on Kitchen: it is stopped."))
        self.kitchen.volume = self.den.volume = 0
        self.clock.slept = 0.0
        self.assertEqual(self.refused(lambda: sonos.play("Den", "playlist", "mix")),
                         "Nothing is playing on Kitchen: every room is at volume 0.")
        self.assertEqual(self.clock.slept, 0.0)
        self.assertEqual((self.kitchen.volume, self.den.volume), (0, 0))

    def test_sonos_play_spotify_link(self):
        uri = "spotify:playlist:37i9dQZF1x"
        done = "Playing the Spotify playlist on Kitchen."
        for name, kind in [("https://open.spotify.com/playlist/37i9dQZF1x", "station"),
                           (" https://open.spotify.com/playlist/37i9dQZF1x?si=a1-b_2&pt=3 ", "favorite"),
                           (uri, "nonsense"), ("https://open.spotify.com/intl-de/playlist/37i9dQZF1x", "station")]:
            self.kitchen.tracks, self.kitchen.calls = ["old 1", "old 2", "old 3"], []
            self.assertEqual(sonos.play("Den", kind, name), done, name)
            self.assertEqual(self.kitchen.tracks, [uri + " 1", uri + " 2"], name)
            self.assertEqual(self.kitchen.calls, [("add_link", (uri,), {}), ("remove_range", (0, 3), {}),
                                                  ("play_from_queue", (0,), {})], name)
            self.assertEqual(self.den.calls, [])
        self.kitchen.tracks, self.kitchen.calls = [], []  # an empty queue has nothing to trim
        with unittest.mock.patch.object(sonos.random, "randrange", return_value=1) as rr:
            self.assertEqual(sonos.play("Den", "playlist", uri, True), done + " Shuffle on.")
        rr.assert_called_once_with(2)
        self.assertEqual(self.kitchen.mode, "SHUFFLE_NOREPEAT")
        self.assertEqual([(c[0], c[1]) for c in self.kitchen.calls],
                         [("add_link", (uri,)), ("play_mode", ("SHUFFLE_NOREPEAT",)), ("play_from_queue", (1,))])
        self.assertEqual(sonos.play("Den", "playlist", uri, False), done + " Shuffle off.")
        self.assertEqual(self.kitchen.mode, "NORMAL")
        self.kitchen.tracks, self.kitchen.calls, self.kitchen.refuse = ["old 1"], [], "link"
        self.assertEqual(self.refused(lambda: sonos.play("Den", "playlist", uri, True)),
                         "Kitchen refused that Spotify playlist link, so the queue is unchanged: UPnP Error 800")
        self.assertEqual((self.kitchen.tracks, self.kitchen.calls), (["old 1"], []))
        self.kitchen.refuse = None
        for name in ("https://open.spotify.com/album/abc", "https://open.spotify.com/track/abc"):
            self.assertIn("no playlist", self.refused(lambda: sonos.play("Den", "playlist", name)))

    def test_sonos_play_spotify_link_one_at_a_time(self):
        """A second request for the same group touches the queue only once the first has started playing."""
        uri = "spotify:playlist:first"
        for what, second in [("link", lambda: sonos.play("Den", "playlist", "spotify:playlist:second")),
                             ("sonos playlist", lambda: sonos.play("Den", "playlist", "mix")),
                             ("resumed queue", lambda: sonos._resume_queue(self.kitchen))]:
            self.kitchen.calls, self.kitchen.tracks, threads, early = [], ["old"], [], []

            def mid_add():
                if threads:
                    return
                threads.append(threading.Thread(target=second))
                threads[0].start()
                threads[0].join(1)
                early.extend(c[0] for c in self.kitchen.calls[1:])

            self.kitchen.on["add_link"] = mid_add
            sonos.play("Den", "playlist", uri)
            threads[0].join(30)
            self.assertEqual(early, [], what)
            self.assertEqual([c[0] for c in self.kitchen.calls[:3]], ["add_link", "remove_range", "play_from_queue"], what)

    def test_sonos_saved_link(self):
        uri = "spotify:playlist:good1"
        play = lambda name: sonos.play("Den", "playlist", name)  # noqa: E731
        self.assertIsNone(sonos._saved_link())  # missing
        moves = []
        real = os.replace
        with unittest.mock.patch.object(os, "replace", lambda a, b: (moves.append((str(a), str(b))), real(a, b))):
            play("https://open.spotify.com/playlist/good1?si=x")
        self.assertEqual(self.link_file.read_text(), uri + "\n")
        self.assertEqual([b for _, b in moves], [str(self.link_file)])
        self.assertNotEqual(moves[0][0], str(self.link_file))
        self.assertEqual(sorted(p.name for p in self.link_file.parent.iterdir()),
                         ["sonos-link", "sonos-link.Kitchen.lock"])
        self.assertEqual(sonos._saved_link(), uri)
        self.kitchen.refuse = "link"
        self.refused(lambda: play("spotify:playlist:refused"))
        self.kitchen.refuse, self.kitchen.moving = None, False
        self.refused(lambda: play("spotify:playlist:silent"))
        self.assertEqual(self.link_file.read_text(), uri + "\n")
        for bad in (b"", b"  \n", b"https://open.spotify.com/album/x\n", b"junk", b"\xff\xfe\x00"):
            self.link_file.write_bytes(bad)
            self.assertIsNone(sonos._saved_link(), bad)
        self.link_file.unlink()
        self.link_file.mkdir()  # unreadable, and it cannot be replaced
        self.assertIsNone(sonos._saved_link())
        self.kitchen.moving = True
        self.assertEqual(play(uri), "Playing the Spotify playlist on Kitchen.")
        self.assertEqual([p.name for p in self.link_file.parent.iterdir() if p.name.endswith(".tmp")], [])
        blocked = self.link_file.parent / "sonos-link.Kitchen.lock" / "sonos-link"  # its folder is a file
        with unittest.mock.patch.dict(os.environ, {"SCRUM_SONOS_LINK": str(blocked)}):
            self.assertEqual(play(uri), "Playing the Spotify playlist on Kitchen.")

    def silent_kitchen(self, queue=0, link=None):
        """A stopped Kitchen with `queue` tracks and `link` saved; nothing it starts plays until a test says so."""
        k = self.kitchen
        k.calls, k.tracks, k.queue_size, k.refuse, k.on = [], ["old"] * queue, queue, None, {}
        k.state, k.moving, k.mode, k.volume, k.starts_at = "STOPPED", True, "NORMAL", 15, 0.0
        self.clock.slept = 0.0
        self.link_file.parent.mkdir(parents=True, exist_ok=True)
        self.link_file.write_text(link + "\n" if link else "")
        return k

    def plays_after(self, call):
        self.kitchen.on[call] = lambda: setattr(self.kitchen, "state", "PLAYING")

    def names(self):
        return [c[0] for c in self.kitchen.calls]

    def test_sonos_resume_falls_back(self):
        link, ok = "spotify:playlist:saved", "Playing Song by Band on Kitchen."
        resume = lambda: sonos.transport("Den", "resume")  # noqa: E731
        error = "Nothing is playing on Kitchen: it is stopped. Send a Spotify playlist link to sonos_play."

        self.silent_kitchen(3, link)  # it just resumes
        self.plays_after("play")
        self.assertEqual((resume(), self.names()), (ok, ["play"]))
        k = self.silent_kitchen(3, link)  # already playing, the speaker refuses a second play
        k.state, k.refuse = "PLAYING", "play"
        self.assertEqual((resume(), self.names()), (ok, []))

        self.silent_kitchen(3, link)  # accepted but silent: the queue, from the top
        self.plays_after("play_from_queue")
        self.assertEqual((resume(), self.kitchen.calls[1:]), (ok, [("play_from_queue", (0,), {})]))
        k = self.silent_kitchen(3, link)  # refused: the queue, a random track when shuffle is on
        k.refuse, k.mode = "play", "SHUFFLE"
        self.plays_after("play_from_queue")
        with unittest.mock.patch.object(sonos.random, "randrange", return_value=2) as rr:
            self.assertEqual(resume(), ok)
        rr.assert_called_once_with(3)
        self.assertEqual(self.kitchen.calls, [("play_from_queue", (2,), {})])

        self.silent_kitchen(0, link)  # empty queue: the saved link
        self.kitchen.on["add_link"] = lambda: self.plays_after("play_from_queue")
        self.assertEqual((resume(), self.names()), (ok, ["play", "add_link", "play_from_queue"]))
        self.assertEqual(self.kitchen.tracks, [link + " 1", link + " 2"])
        self.silent_kitchen(3, link)  # silent queue: the saved link
        self.kitchen.on["add_link"] = lambda: self.plays_after("play_from_queue")
        self.assertEqual(resume(), ok)
        self.assertEqual(self.names(), ["play", "play_from_queue", "add_link", "remove_range", "play_from_queue"])
        k = self.silent_kitchen(3, link)  # a refused queue start still reaches the link
        k.refuse = "play_from_queue"
        k.on["add_link"] = lambda: (setattr(k, "refuse", None), self.plays_after("play_from_queue"))
        self.assertEqual(resume(), ok)

        self.silent_kitchen(3, link)  # everything silent
        self.assertEqual(self.refused(resume), error)
        self.assertEqual(self.names(), ["play", "play_from_queue", "add_link", "remove_range", "play_from_queue"])
        self.silent_kitchen()  # nothing to fall back to
        self.assertEqual(self.refused(resume), error)
        self.assertEqual(self.names(), ["play"])
        k = self.silent_kitchen(3, link)  # link refused
        k.refuse = "link"
        self.assertEqual(self.refused(resume), error)
        self.assertEqual(self.link_file.read_text(), link + "\n")

        k = self.silent_kitchen(3, link)  # volume 0: at once, nothing replaced
        k.volume = self.den.volume = 0
        self.assertEqual(self.refused(resume), "Nothing is playing on Kitchen: every room is at volume 0.")
        self.assertEqual((self.names(), k.tracks, self.clock.slept), ([], ["old"] * 3, 0.0))

    def test_sonos_resume_waits_for_a_slow_start(self):
        """A start that is still coming up is never replaced by the next fallback."""
        link, ok = "spotify:playlist:saved", "Playing Song by Band on Kitchen."
        resume = lambda: sonos.transport("Den", "resume")  # noqa: E731

        def late(call, secs, then="PLAYING"):
            def start():
                self.kitchen.state, self.kitchen.starts_at = then, self.clock.now + secs
            self.kitchen.on[call] = start

        for secs in (1, 2, 3, 5):
            self.silent_kitchen(3, link)
            late("play", secs)
            self.assertEqual((resume(), self.names()), (ok, ["play"]), secs)
        for secs in (2, 3):
            self.silent_kitchen(3, link)
            late("play_from_queue", secs)
            self.assertEqual((resume(), self.names()), (ok, ["play", "play_from_queue"]), secs)
        self.silent_kitchen(3, link)
        self.kitchen.on["add_link"] = lambda: late("play_from_queue", 2)
        self.assertEqual(resume(), ok)
        self.assertEqual(self.names(), ["play", "play_from_queue", "add_link", "remove_range", "play_from_queue"])

        k = self.silent_kitchen(3, link)  # never gets past starting: the error, and his queue is left alone
        late("play", 60)
        self.assertEqual(self.refused(resume), "Nothing is playing on Kitchen: no track is moving. "
                         "Send a Spotify playlist link to sonos_play.")
        self.assertEqual((self.names(), k.tracks, self.clock.slept), (["play"], ["old"] * 3, 8.0))

        k, begun = self.silent_kitchen(3, link), self.clock.now  # one missed answer is not a silent start
        k.state = "PLAYING"

        def patchy():
            if 2 <= self.clock.now - begun < 4:
                raise OSError("timed out")
            return {"current_transport_state": "TRANSITIONING" if self.clock.now - begun < 4 else "PLAYING"}

        with unittest.mock.patch.object(k, "get_current_transport_info", patchy):
            late("play", 4)
            self.assertEqual((resume(), self.names()), (ok, ["play"]))

        # one (state, track, position) per second: the old track is still reported at first, or a restart part way
        for line in ([("PLAYING", "a", 50), ("PLAYING", "a", 50), ("PLAYING", "b", 0), ("PLAYING", "b", 1), ("PLAYING", "b", 2)],
                     [("PLAYING", "a", 50), ("TRANSITIONING", "a", 50), ("TRANSITIONING", "a", 50), ("PLAYING", "a", 50),
                      ("PLAYING", "a", 51)]):
            k, begun = self.silent_kitchen(3, link), self.clock.now
            at = lambda: line[min(int(self.clock.now - begun), 4)]  # noqa: B023, E731
            with unittest.mock.patch.multiple(
                    k, create=True, get_current_transport_info=lambda: {"current_transport_state": at()[0]},  # noqa: B023
                    get_current_track_info=lambda: {"title": "Song", "artist": "Band", "uri": at()[1],  # noqa: B023
                                                    "position": f"0:00:{at()[2]:02d}"}):  # noqa: B023
                self.assertEqual((resume(), self.names()), (ok, ["play"]), line)

        k = self.silent_kitchen(3, link)  # too little time left to hear the link: the queue is not replaced for it
        late("play", 5, "STOPPED")
        late("play_from_queue", 2, "STOPPED")
        self.assertIn("it is stopped", self.refused(resume))
        self.assertEqual((self.names(), k.tracks), (["play", "play_from_queue"], ["old"] * 3))

    def test_sonos_check_budget(self):
        resume = lambda: sonos.transport("Den", "resume")  # noqa: E731
        k = self.silent_kitchen(3, "spotify:playlist:saved")
        k.state, k.moving = "PLAYING", False  # the resume, the queue and the link all stay silent
        self.refused(resume)
        self.assertEqual(self.names(), ["play", "play_from_queue", "add_link", "remove_range", "play_from_queue"])
        self.assertAlmostEqual(self.clock.slept, 8.0)
        k = self.silent_kitchen(3, "spotify:playlist:saved")
        k.moving = False
        self.refused(resume)
        self.assertLessEqual(self.clock.slept, 8.0 + 1e-9)
        self.clock.slept = 0.0
        self.refused(lambda: sonos.play("Den", "playlist", "spotify:playlist:saved"))
        self.assertAlmostEqual(self.clock.slept, 8.0)

    def test_sonos_next_refusal(self):
        self.kitchen.refuse = "next"
        with self.assertRaisesRegex(mcp_bridge.ToolError, "Illegal seek target"):
            sonos.transport("Kitchen", "next")

    def test_sonos_volume_bounds(self):
        self.assertEqual(sonos.set_volume("DEN", 10), {"room": "Den", "volume": 10})
        self.assertEqual(self.den.volume, 10)
        self.assertEqual(self.kitchen.volume, 15)
        for bad in (None, "5", 5.5, -1, 101, True):
            with self.assertRaises(mcp_bridge.ToolError):
                sonos.set_volume("Den", bad)
        self.assertEqual(self.den.volume, 10)
        self.found = {Spk("Den One"), Spk("Den Two")}
        with self.assertRaisesRegex(mcp_bridge.ToolError, "Den One, Den Two"):
            sonos.set_volume("den", 5)

    def test_sonos_unexpected_errors_become_tool_errors(self):
        def boom():
            raise OSError("speaker offline")
        self.kitchen.music_library.get_sonos_favorites = boom
        with self.assertRaisesRegex(mcp_bridge.ToolError, "speaker offline"):
            sonos.play("Kitchen", "favorite", "Dinner")
        class Bad:
            @property
            def coordinator(self):
                raise OSError("group gone")
        self.den.group = Bad()
        with self.assertRaisesRegex(mcp_bridge.ToolError, "group gone"):
            sonos.transport("Den", "pause")
        with self.assertRaisesRegex(mcp_bridge.ToolError, "group gone"):
            sonos.play("Den", "station", "kbsu")
        fake = types.SimpleNamespace(discover=lambda timeout=5: (_ for _ in ()).throw(OSError("net down")))
        with unittest.mock.patch.dict(sys.modules, {"soco": fake}):
            with self.assertRaisesRegex(mcp_bridge.ToolError, "net down"):
                sonos.rooms()


if __name__ == "__main__":
    unittest.main()
