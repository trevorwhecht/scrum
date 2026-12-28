"""sonos.py with SoCo faked through sys.modules."""
import sys, types, unittest, unittest.mock  # noqa: E401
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
        self.queue_size = 0
        self.mute, self.state = False, "PLAYING"
        self.uri, self.title, self.artist = "x-sonos-spotify:spotify%3atrack%3a1", "Song", "Band"
        self.moving, self.starts_at = True, 0.0  # before starts_at it is TRANSITIONING at 0:00:00
        self.on = {}  # call name -> what the speaker does once it accepts that call

    def get_current_track_info(self):
        secs = max(0, int(self.clock.now - self.starts_at)) if self.moving else 83
        return {"title": self.title, "artist": self.artist, "uri": self.uri,
                "position": f"0:{secs // 60:02d}:{secs % 60:02d}"}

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
        p = unittest.mock.patch.dict(sys.modules, {"soco": fake})
        p.start()
        self.addCleanup(p.stop)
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
