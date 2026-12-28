import io, json, os, re, shlex, subprocess, sys, tempfile, threading, time, unittest  # noqa: E401
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parents[1] / "skills" / "trevskills-scrum"
sys.path.insert(0, str(SKILL))
import jev, mcp_bridge, task_size  # noqa: E401,E402


class Base(unittest.TestCase):
    """Every test stubs jev.ask, so none reaches the real Jev: self.asked holds the calls, self.score the answer."""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.asked, self.score = [], 0.1
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for name in ("SCRUM_SIZE_JEV", "SCRUM_DIRECT_TASKS"):
            os.environ.pop(name, None)

        def fake(state, questions, timeout=jev.TIMEOUT, key=None):
            self.asked.append((state, questions, timeout))
            if isinstance(self.score, BaseException):
                raise self.score
            return {q: {"type": "noul", "noul": self.score} for q in questions}
        patch = mock.patch.object(jev, "ask", side_effect=fake)
        patch.start()
        self.addCleanup(patch.stop)

    def size(self, text, **kw):
        return task_size.sort_ask(self.root, text, **kw)[0]


class RiskTest(Base):
    def assert_risk(self, *texts):
        self.score = 0.99
        for text in texts:
            with self.subTest(text=text):
                self.assertEqual(task_size.sort_ask(self.root, text), ("build", None, {}))
        self.assertEqual(self.asked, [])

    def test_risk_schema(self):
        self.assert_risk("play Schema by Pink Floyd on spotify", "check the migration on order 560",
                         "show the Prisma models", "list the database tables", "add a db column", "what are the DB indexes",
                         "Migrate the orders", "count the database fields", "which database indices exist",
                         "Lane: task\nrun the migrations")

    def test_risk_money(self):
        self.assert_risk("play Money by Pink Floyd on spotify", "check the refund on order 560", "show payments",
                         "did Sam pay", "list prices", "what is our pricing", "count payouts", "find the Stripe fee",
                         "show invoices", "list charges", "is checkout up")

    def test_risk_auth(self):
        self.assert_risk("play Password by Nobody on spotify", "check the login on order 560", "why can't Sam log in",
                         "did Sam sign in", "list auth errors", "show authentication", "who has authorization",
                         "find the OAuth app", "list permissions", "Sign-in is down")

    def test_risk_customer_page(self):
        self.assert_risk("play Storefront by Nobody on spotify", "check the website for order 560",
                         "is the customer-facing page up", "show the public pages", "look up the home page",
                         "count landing pages", "open the product page", "is onewitharts.com up", "show websites")

    def test_risk_whole_words_only(self):
        self.score = 0.99
        self.assertEqual(self.size("list the books by that author"), "quick")
        self.assertEqual(self.size("list the spay clinics near me"), "quick")


REGISTRY = SKILL / "direct-tasks.json"


def connector_names():
    return [n for n in mcp_bridge.TOOLS if n in ("print_ink_label", "open_order", "take_note", "owa_orders") or n.startswith(("sonos_", "spotify_"))]


class RegistryTest(Base):
    def test_registry_matches_connector_tools(self):
        entries = json.loads(REGISTRY.read_text())
        names = [e["name"] for e in entries]
        self.assertEqual(len(names), len(set(names)))
        covered = set()
        for e in entries:
            with self.subTest(entry=e["name"]):
                self.assertTrue(e["patterns"])
                for pattern in e["patterns"]:
                    re.compile(pattern)
                slow = e["name"].startswith("owa-quote-")  # job 3421: a quote edit remakes mockups, up to 60 s
                self.assertEqual(e.get("slow"), True if slow else None)
                self.assertTrue(0 < e["timeout"] <= (90 if slow else 15))
                self.assertTrue(all(isinstance(c, str) for c in e["command"]))
                if slow:  # a script of its own, not a connector tool
                    self.assertEqual(e["command"][:3], ["{python}", "{here}/owa_quote.py", e["name"].removeprefix("owa-quote-")])
                    continue
                if e["name"] == "box-labels":  # a script of its own, not a connector tool
                    self.assertEqual(e["command"][:2], ["{python}", "{here}/box_labels.py"])
                    continue
                if e["name"] == "open-film":  # a script of its own, not a connector tool
                    self.assertEqual(e["command"], ["{python}", "{here}/open_film.py", "--name={name}"])
                    continue
                self.assertEqual(e["command"][:3], ["{python}", "{here}/task_size.py", "tool"])
                tool = e["command"][3]
                covered.add(tool)
                _, _, properties, required, _ = mcp_bridge.TOOLS[tool]
                keys = dict(c.split("=", 1) for c in e["command"][4:])
                self.assertLessEqual(set(keys), set(properties))
                self.assertLessEqual(set(required), set(keys))
                for key in required:
                    self.assertNotIn("?}", keys[key])
        self.assertIn("sonos_pause", connector_names())
        self.assertEqual(covered, set(connector_names()))


class ToolRunnerTest(Base):
    def run_tool(self, tool, *pairs, stub=None):
        out, err = io.StringIO(), io.StringIO()
        patched = {tool: (stub, *mcp_bridge.TOOLS[tool][1:])} if stub else {}
        with mock.patch.dict(mcp_bridge.TOOLS, patched), redirect_stdout(out), redirect_stderr(err):
            code = task_size.main(["tool", tool, *pairs])
        return code, out.getvalue(), err.getvalue()

    def test_tool_runner(self):
        got = []

        def stub(a):
            got.append(a)
            return "set."
        self.assertEqual(self.run_tool("sonos_volume", "room=Living Room", "level=20", stub=stub)[:2], (0, "set.\n"))
        self.assertEqual(got, [{"room": "Living Room", "level": 20}])
        self.assertIs(type(got[0]["level"]), int)
        code, out, _ = self.run_tool("sonos_rooms", stub=lambda a: [{"room": "Office"}])
        self.assertEqual((code, json.loads(out)), (0, [{"room": "Office"}]))

        def refuse(a):
            raise mcp_bridge.ToolError("no room 'x'")
        self.assertEqual(self.run_tool("sonos_pause", "room=x", stub=refuse), (1, "", "no room 'x'\n"))
        code, _, err = self.run_tool("sonos_volume", "room=a", "level=loud", stub=stub)
        self.assertEqual((code, len(got)), (1, 1))
        self.assertIn("whole number", err)
        self.run_tool("open_order", "order=560", "mac=Shop", stub=stub)
        self.assertEqual(got[-1], {"order": "560", "mac": "shop"})
        for name in ("message_send", "send_me_text", "scrum_add"):
            with self.subTest(name=name):
                sent = []
                self.assertEqual(self.run_tool(name, "message=hi", stub=lambda a: sent.append(a) or "")[0], 2)
                self.assertEqual(sent, [])
        self.assertEqual(self.run_tool("sonos_nope")[0], 2)
        self.assertEqual(self.run_tool("sonos_pause", "Kitchen", stub=stub)[0], 2)  # not key=value
        for argv in ([], ["tool"], ["run", "sonos_rooms"]):
            with self.subTest(argv=argv), redirect_stderr(io.StringIO()) as err:
                self.assertEqual(task_size.main(argv), 2)
                self.assertIn("usage", err.getvalue())

    def test_tool_runner_as_a_script(self):
        def run(*args):
            return subprocess.run([sys.executable, str(SKILL / "task_size.py"), *args], capture_output=True, text=True,
                                  timeout=60)
        self.assertEqual(run("tool", "message_send", "message=hi").returncode, 2)
        done = run("tool", "sonos_volume", "room=a", "level=loud")
        self.assertEqual((done.returncode, done.stderr), (1, "level must be a whole number\n"))


# one sample ask per registry entry: (ask, entry name, the arguments it yields)
SAMPLES = [
    ("Please print 2 copies of the ink label for tub #121 on the downstairs printer.", "print-ink-label-tub",
     {"copies": "2", "tub": "121", "printer": "downstairs"}),
    ("print the ink label for Warm Red", "print-ink-label", {"ink": "Warm Red"}),
    ("reprint the ink label for Warm Red", "print-ink-label", {"ink": "Warm Red"}),
    ("reprint the ink label for tub #121 on the downstairs printer", "print-ink-label-tub",
     {"tub": "121", "printer": "downstairs"}),
    ("print 2 box labels for order 598", "box-labels", {"boxes": "2", "order": "598"}),
    ("print box labels for order #598, 2 boxes on the downstairs printer", "box-labels",
     {"order": "598", "boxes": "2", "printer": "downstairs"}),
    ("shop note: wipe the squeegee first", "take-note", {"text": "wipe the squeegee first"}),
    ("save a shop note: wipe the squeegee first", "take-note", {"text": "wipe the squeegee first"}),
    ("ink mixing tip: add white last", "take-note", {"text": "add white last"}),
    ("what's in print ready", "owa-orders", {"column": "print ready"}),
    ("show me the pick up ready orders", "owa-orders", {"column": "pick up ready"}),
    ("list the needs review orders", "owa-orders", {"column": "needs review"}),
    ("list open orders", "owa-orders", {}),
    ("swap the back art on quote 598 line 2 to /Users/x/Art/new design.png, yes", "owa-quote-art",
     {"location": "back", "order": "598", "line": "line 2", "art": "/Users/x/Art/new design.png", "yes": "yes"}),
    ("swap the art on order #598 to https://example.com/a.svg", "owa-quote-art",
     {"order": "598", "art": "https://example.com/a.svg"}),
    ("change the left sleeve ink colors on quote 598 all lines to 3", "owa-quote-ink",
     {"location": "left sleeve", "order": "598", "line": "all lines", "colors": "3"}),
    ("change quote 598 line 2 color to Navy, yes", "owa-quote-color",
     {"order": "598", "line": "line 2", "color": "Navy", "yes": "yes"}),
    ("change quote 598 shirt to 5001", "owa-quote-shirt", {"order": "598", "style": "5001"}),
    ("change quote 598 sizes to S 5, M 10, yes", "owa-quote-sizes", {"order": "598", "sizes": "S 5, M 10", "yes": "yes"}),
    ("change quote 598 line 1 quantity to 30", "owa-quote-quantity", {"order": "598", "line": "line 1", "qty": "30"}),
    ("add a second back art version to quote 598 line 2 in Black with https://x.com/a.png, yes", "owa-quote-version",
     {"location": "back", "order": "598", "line": "line 2", "color": "Black", "art": "https://x.com/a.png", "yes": "yes"}),
    ("copy quote 598 as a second version", "owa-quote-copy", {"order": "598"}),
    ("copy order 598 as a second version, again", "owa-quote-copy", {"order": "598", "again": "again"}),
    ("open the film for Sourpuss", "open-film", {"name": "Sourpuss"}),
    ("open the Sourpuss film", "open-film", {"name": "Sourpuss"}),
    ("open order 560 on the shop Mac", "open-order", {"order": "560", "mac": "shop"}),
    ("list my spotify devices", "spotify-devices", {}),
    ("play the album Animals on spotify", "spotify-play", {"kind": "album", "query": "Animals"}),
    ("move spotify to the Office", "spotify-transfer", {"device": "Office"}),
    ("play the Chill playlist on spotify", "spotify-play", {"kind": "playlist", "query": "Chill"}),
    ("play Chill playlist on spotify on the Office", "spotify-play",
     {"kind": "playlist", "query": "Chill", "device": "Office"}),
    ("play the Animals album on spotify", "spotify-play", {"kind": "album", "query": "Animals"}),
    # a song named with its album is still a song, and a bare kind word is not a search for "the"
    ("play Dogs from the Animals album on spotify", "spotify-play", {"query": "Dogs from the Animals album"}),
    ("play the playlist on spotify", "spotify-play", {"query": "the playlist"}),
    ("play my playlist on spotify", "spotify-play", {"query": "my playlist"}),
    ("play a playlist on spotify", "spotify-play", {"query": "a playlist"}),
    ("play an album on spotify", "spotify-play", {"query": "an album"}),
    ("play this album on spotify", "spotify-play", {"query": "this album"}),
    ("play that playlist on spotify", "spotify-play", {"query": "that playlist"}),
    ("play some playlist on spotify", "spotify-play", {"query": "some playlist"}),
    ("pause spotify", "spotify-pause", {}),
    ("please, pause spotify", "spotify-pause", {}),
    ("resume spotify", "spotify-resume", {}),
    ("skip this song on spotify", "spotify-next", {}),
    ("previous track on spotify", "spotify-previous", {}),
    ("set the spotify volume to 20%", "spotify-volume", {"level": "20"}),
    ("what's playing on spotify?", "spotify-now-playing", {}),
    ("save this song", "spotify-save-current", {}),
    ("list the sonos rooms", "sonos-rooms", {}),
    ("play the playlist Chill Mix in the Living Room", "sonos-play",
     {"kind": "playlist", "name": "Chill Mix", "room": "Living Room"}),
    ("  PAUSE the music in the Kitchen!  ", "sonos-pause", {"room": "Kitchen"}),
    ("resume the music in the Kitchen", "sonos-resume", {"room": "Kitchen"}),
    ("next song in the Kitchen", "sonos-next", {"room": "Kitchen"}),
    ("set OWA volume to 15", "sonos-volume", {"room": "OWA", "level": "15"}),
    ("turn spotify shuffle on", "spotify-shuffle-on", {}),
    ("shuffle spotify on OWA", "spotify-shuffle-on", {"device": "OWA"}),
    ("turn off spotify shuffle", "spotify-shuffle-off", {}),
    ("turn shuffle on in OWA", "sonos-shuffle-on", {"room": "OWA"}),
    ("stop shuffling the music in the Kitchen", "sonos-shuffle-off", {"room": "Kitchen"}),
]


class DirectTest(Base):
    def test_direct_each_entry(self):
        for text, name, args in SAMPLES:
            with self.subTest(text=text):
                size, entry, got = task_size.sort_ask(self.root, text)
                self.assertEqual((size, entry and entry["name"], got), ("direct", name, args))
        self.assertEqual({s[1] for s in SAMPLES}, {e["name"] for e in json.loads(REGISTRY.read_text())})
        self.assertEqual(self.asked, [])

    def test_shop_note_needs_colon(self):
        size, entry, _ = task_size.sort_ask(self.root, "save a shop note about white", ask_jev=False)
        self.assertNotEqual(entry and entry["name"], "take-note")
        self.assertNotEqual(size, "direct")

    def test_owa_orders_asks(self):
        for text in ("what's in awaiting payment", "list the payment needed orders"):
            with self.subTest(text=text):
                self.assertEqual(task_size.sort_ask(self.root, text, ask_jev=False), task_size.BUILD)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("open_order.orders_by_column", side_effect=lambda c: f"orders for {c}"), \
                redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(task_size.main(["tool", "owa_orders", "column=print ready"]), 0)
        self.assertEqual((out.getvalue(), err.getvalue()), ("orders for print ready\n", ""))

    def test_open_film_asks_not_direct(self):
        for text in ("open the film", "open the Sourpuss film on the shop Mac",
                     "open the film for Sourpuss on the shop Mac"):
            with self.subTest(text=text):
                self.assertNotEqual(task_size.sort_ask(self.root, text, ask_jev=False)[0], "direct")
        self.assertEqual(task_size.sort_ask(self.root, "open order 560 on the shop Mac")[1]["name"], "open-order")

    def test_tool_take_note(self):
        with tempfile.TemporaryDirectory() as notes:
            env = {**os.environ, "SCRUM_NOTES_DIR": notes}
            argv = [sys.executable, str(SKILL / "task_size.py"), "tool", "take_note", "text=wipe the squeegee first"]
            first = subprocess.run(argv, capture_output=True, text=True, timeout=60, env=env)
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertTrue(first.stdout.strip())
            queued = lambda: [p.read_text() for p in Path(notes).rglob("*") if p.is_file()]  # noqa: E731
            self.assertEqual(sum(t.count("wipe the squeegee first") for t in queued()), 1)
            again = subprocess.run(argv, capture_output=True, text=True, timeout=60, env=env)
            self.assertEqual(again.returncode, 0, again.stderr)
            self.assertEqual(sum(t.count("wipe the squeegee first") for t in queued()), 1)
        with tempfile.TemporaryDirectory() as notes:
            secret = subprocess.run([*argv[:4], "text=the password is hunter2 sk-abcdefghijklmnopqrstuvwxyz123456"],
                                    capture_output=True, text=True, timeout=60, env={**os.environ, "SCRUM_NOTES_DIR": notes})
            self.assertEqual(secret.returncode, 1, secret.stdout)
            self.assertEqual(queued(), [])

    def test_direct_missing_argument_is_quick(self):
        for text in ("pause the music", "turn shuffle on", "open order 560", "set OWA volume to 500", "set the volume to 20",
                     "print an ink label", "print an ink label on the upstairs printer", "move spotify",
                     "play   on spotify"):
            with self.subTest(text=text):
                self.assertEqual(task_size.sort_ask(self.root, text), ("quick", None, {}))
        self.assertEqual(self.asked, [])

    def test_direct_optional_argument(self):
        _, _, args = task_size.sort_ask(self.root, "pause spotify")
        self.assertEqual(args, {})
        _, _, args = task_size.sort_ask(self.root, "pause spotify on the Office")
        self.assertEqual(args, {"device": "Office"})

    def test_direct_first_filling_entry_wins(self):
        reg = self.root / "reg.json"
        entry = lambda name, pattern, *cmd: {"name": name, "patterns": [pattern], "command": list(cmd), "timeout": 5}
        reg.write_text(json.dumps([entry("needs-x", r"go(?: (?P<x>\d+))?", "a", "x={x}"),
                                   entry("first", "go", "b"), entry("second", "go", "c")]))
        os.environ["SCRUM_DIRECT_TASKS"] = str(reg)
        self.assertEqual(task_size.sort_ask(self.root, "go")[1]["name"], "first")


class CompoundTest(Base):
    def test_compound_ask_not_direct(self):
        self.assertEqual(self.size("play Animals on spotify"), "direct")
        for text in ("play Animals\non spotify", "play Animals on spotify; pause spotify",
                     "play Animals on spotify then pause spotify", "play Animals and also Meddle on spotify",
                     "pause the music in the Kitchen. Turn it up", "pause the music in the Kitchen? Turn it up",
                     # one pattern takes each of these whole, so only the compound rule refuses it
                     "play Animals; Meddle on spotify", "play Animals then Meddle on spotify",
                     "play Animals\rMeddle on spotify", "play Animals on spotify on the Kitchen\nstop the music",
                     "play " + "x" * 200 + " on spotify"):
            with self.subTest(text=text[:60]):
                self.assertNotEqual(self.size(text), "direct")

    def test_200_characters_is_still_direct(self):
        text = "play " + "x" * 184 + " on spotify"
        self.assertEqual((len(text), self.size(text)), (200, "direct"))


class RunNoShellTest(Base):
    def test_run_direct_no_shell(self):
        marker = self.root / "ran"
        value = f"a; touch {marker} $(touch {marker}) {{python}} b c"
        entry = {"command": ["{python}", "-c", "import json, sys; print(json.dumps(sys.argv[1:]))", "q={q}", "d={d?}"],
                 "timeout": 15}
        ok, out, _ = task_size.run_direct(entry, {"q": value})
        self.assertEqual((ok, json.loads(out)), (True, ["q=" + value]))
        self.assertFalse(marker.exists())


class BrokenTest(Base):
    def test_broken_registry(self):
        reg = self.root / "reg.json"
        os.environ["SCRUM_DIRECT_TASKS"] = str(reg)
        good = {"name": "ok", "patterns": ["go"], "command": ["x"], "timeout": 5}
        for content in (None, "{not json", '{"name": "ok"}', "7", b"\xff\xfe"):
            with self.subTest(content=content):
                reg.unlink(missing_ok=True)
                if content is not None:
                    reg.write_bytes(content if isinstance(content, bytes) else content.encode())
                self.assertEqual(task_size.sort_ask(self.root, "go", ask_jev=False), ("build", None, {}))
        bad = [{**good, "name": "regex", "patterns": ["go", "("]}, "nope", {"name": "no-command", "patterns": ["go"]},
               {**good, "name": "str-command", "command": "x"}, {**good, "name": "int-pattern", "patterns": [4]},
               {**good, "name": "int-part", "command": [4]}, {**good, "name": 5},
               {**good, "name": "str-patterns", "patterns": "go"}, good]
        reg.write_text(json.dumps(bad))
        self.assertEqual(task_size.sort_ask(self.root, "go")[1]["name"], "ok")
        self.assertEqual(task_size.sort_ask(self.root, "g", ask_jev=False), ("build", None, {}))  # not one-letter patterns

    def test_empty_text(self):
        self.score = 0.99
        for text in ("", "   ", "\n\t "):
            with self.subTest(text=text):
                self.assertEqual(task_size.sort_ask(self.root, text), ("build", None, {}))
        self.assertEqual(self.asked, [])


class PlainRulesTest(Base):
    def test_pinned_lane(self):
        self.score = 0.99
        for text in ("pause spotify Lane: task", "pause spotify\nLane: task", "Tidy the desk.\nLane: task"):
            with self.subTest(text=text):
                self.assertEqual(task_size.sort_ask(self.root, text), ("quick", None, {}))
        for lane in ("simple", "fast", "standard", "debug", "bigboy", "lilguy"):
            with self.subTest(lane=lane):
                self.assertEqual(task_size.sort_ask(self.root, f"pause spotify\nLane: {lane}"), ("build", None, {}))
        self.assertEqual(self.asked, [])

    def test_quick_lookup(self):
        for text in ("check the queue on the shop Mac", "Find the order for Sam", "look up Sam's shirt size",
                     "list open jobs", "show the board", "count the tubs", "tell me the weather", "what is in the queue",
                     "what's in the queue", "which jobs wait", "when does UPS come", "where is the box",
                     "who opened order 560", "how many tubs are low", "is the dryer on", "are the jobs done",
                     "did UPS come", "text me the queue", "send me the list", "remind me to call Sam",
                     "please check the queue"):
            with self.subTest(text=text):
                self.assertEqual(task_size.sort_ask(self.root, text), ("quick", None, {}))
        self.assertEqual(self.asked, [])

    def test_quick_lookup_limits(self):
        for text in ("check the queue and fix it", "find the bug", "list the errors", "show me the repo",
                     "tell me what changed, then update it", "check " + "x" * 300, "checkers are fun",
                     "tidy the queue"):
            with self.subTest(text=text[:40]):
                self.assertEqual(self.size(text, ask_jev=False), "build")
        self.assertEqual(self.size("check " + "x" * 294, ask_jev=False), "quick")

    def test_chat_read_is_build(self):
        self.score = 0.99
        for text in ("check my texts from Sam", "list the emails from UPS\nLane: task", "search Gmail for the label"):
            with self.subTest(text=text):
                self.assertEqual(task_size.sort_ask(self.root, text), ("build", None, {}))
        self.assertEqual(self.asked, [])
        self.assertEqual(self.size("text me the queue"), "quick")


class JevTest(Base):
    def test_jev_unsure(self):
        for score, want in ((0.7, "quick"), (0.95, "quick"), (0.69, "build"), (0.0, "build")):
            with self.subTest(score=score):
                self.score, self.asked = score, []
                self.assertEqual(task_size.sort_ask(self.root, "tidy the desk notes"), (want, None, {}))
                (state, questions, timeout), = self.asked
                self.assertEqual((state, timeout, [q["type"] for q in questions.values()]),
                                 ("tidy the desk notes", 5, ["noul"]))
        fields = (self.root / "jev.log").read_text().splitlines()[0].split("\t")
        self.assertEqual((fields[1], fields[4]), ("size", "quick"))

    def test_jev_skipped_when_told(self):
        self.score = 0.99
        self.assertEqual(self.size("tidy the desk notes", ask_jev=False), "build")
        self.assertEqual(self.asked, [])

    def test_jev_error_is_build(self):
        for error in (jev.JevError("down"), TimeoutError()):
            with self.subTest(error=error):
                self.score = error
                self.assertEqual(self.size("tidy the desk notes"), "build")
        self.assertEqual(len(self.asked), 2)

    def test_jev_gate_size_step(self):
        gate = task_size.board.jev_gate()
        for text, score, want in (("tidy the desk notes", 0.8, "quick"), ("tidy the desk notes", 0.2, "build"),
                                  ("", 0.9, "build")):
            with self.subTest(text=text, score=score):
                self.score = score
                out = io.StringIO()
                with mock.patch.object(sys, "stdin", io.StringIO(text)), redirect_stdout(out):
                    self.assertEqual(gate.main(["size", str(self.root)]), 0)
                self.assertEqual(out.getvalue(), want + "\n")
        self.assertEqual(len(self.asked), 2)
        self.assertEqual(gate.STEPS["size"][1:], (0.7, "build"))
        self.assertIn(" size ", gate.__doc__)

    def test_jev_env_override(self):
        script = self.root / "fake.py"
        script.write_text("import sys\nsays, code = sys.argv[1:]\n"
                          "open(__file__ + '.in', 'w').write(sys.stdin.read())\nprint('a warning', file=sys.stderr)\nprint(says)\nsys.exit(int(code))\n")
        self.score = 0.99
        for says, code, want in (("quick", 0, "quick"), ("build", 0, "build"), ("quick", 1, "build"),
                                 ("quickly", 0, "build")):
            with self.subTest(says=says, code=code):
                os.environ["SCRUM_SIZE_JEV"] = shlex.join([sys.executable, str(script), says, str(code)])
                self.assertEqual(self.size("tidy the desk notes"), want)
        self.assertEqual((self.root / "fake.py.in").read_text(), "tidy the desk notes")
        os.environ["SCRUM_SIZE_JEV"] = str(self.root / "missing")
        self.assertEqual(self.size("tidy the desk notes"), "build")
        self.assertEqual(self.asked, [])


class JobSizeTest(Base):
    def job(self, text):
        d = self.root / "jobs" / "001-x"
        d.mkdir(parents=True, exist_ok=True)
        (d / "feature.md").write_text(text)
        return task_size.job_size(self.root, "001-x")

    def test_job_size(self):
        self.score = 0.99
        for text, want in (("x\nSize: direct\n", "direct"), ("x\nSize: Quick\n", "quick"),
                           ("check the queue\nSize: build\n", "build"), ("check the refund\nSize: quick\n", "quick"),
                           ("pause spotify\n", "direct"), ("# pause spotify\n", "direct"),
                           ("pause spotify\nPoints: 1\nComplex: no\nRuns on: main\n", "direct"),
                           ("check the queue\n", "quick"), ("pause spotify\nSize: huge\n", "direct"),
                           ("pause spotify\n\n## Notes\nSize: quick\n", "build"),
                           ("tidy the desk\nLane: task\n", "quick"), ("pause spotify\nLane: fast\n", "build"),
                           ("tidy the desk notes\n", "build"), ("check the refund\n", "build"), ("", "build"),
                           ("Lane: task\n", "build"), ("Kind: ops. Move the items\nPoints: 2\n", "build")):
            with self.subTest(text=text):
                self.assertEqual(self.job(text), want)
        self.assertEqual(task_size.job_size(self.root, "002-none"), "build")
        self.assertEqual(self.asked, [])


def py(code, timeout=15):
    return {"command": ["{python}", "-c", code], "timeout": timeout}


class RunDirectTest(Base):
    def test_run_direct_ok_and_failure(self):
        ok, out, seconds = task_size.run_direct(py("print('hi')"), {})
        self.assertEqual((ok, out), (True, "hi\n"))
        self.assertTrue(0 < seconds < 15)
        ok, out, _ = task_size.run_direct(py("import sys; print('a', flush=True); print('b', file=sys.stderr); sys.exit(3)"), {})
        self.assertEqual((ok, out), (False, "a\nb\n"))
        ok, out, _ = task_size.run_direct(py("print('x' * 9000)"), {})
        self.assertEqual((ok, out), (True, "x" * 4000))
        for command, args in (([str(self.root / "missing")], {}), (["{python}", "{q}"], {"q": "a\0b"}), ([], {})):
            with self.subTest(command=command):
                ok, out, _ = task_size.run_direct({"command": command, "timeout": 5}, args)
                self.assertEqual((ok, out.startswith("could not start")), (False, True))

    def test_run_direct_timeout(self):
        pid = self.root / "child.pid"
        code = ("import subprocess, sys, time\n"
                "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
                f"open({str(pid)!r}, 'w').write(str(c.pid))\nprint('sending', flush=True)\ntime.sleep(60)\n")
        start = time.monotonic()
        ok, out, seconds = task_size.run_direct(py(code, timeout=3), {})
        self.assertLess(time.monotonic() - start, 30)
        self.assertEqual(ok, False)
        self.assertIn("timed out after 3 s and may already have gone through", out)
        self.assertIn("sending", out)
        self.assertGreaterEqual(seconds, 3)
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:  # the grandchild dies with the group
            state = subprocess.run(["ps", "-o", "stat=", "-p", pid.read_text()], capture_output=True, text=True).stdout
            if not state.strip() or state.startswith("Z"):
                return
            time.sleep(0.1)
        self.fail("the child of the timed-out command is still running")

    def test_run_direct_timeout_cap(self):
        for given, used in ((3, 3), (15, 15), (60, 15), (None, 15), (0, 15), (-1, 15), ("9", 15), (True, 15),
                            (float("nan"), 15), (0.5, 0.5)):
            with self.subTest(given=given):
                self.assertEqual(task_size.timeout_of({"timeout": given}), used)
        self.assertEqual(task_size.timeout_of({}), 15)

    def test_run_direct_slow_cap(self):
        for given, used in ((60, 60), (90, 90), (120, 90), (None, 90), (0, 90), ("60", 90), (True, 90)):
            with self.subTest(given=given):
                self.assertEqual(task_size.timeout_of({"timeout": given, "slow": True}), used)
        for slow in (False, None, 1, "true"):  # only the JSON true lifts the cap
            with self.subTest(slow=slow):
                self.assertEqual(task_size.timeout_of({"timeout": 60, "slow": slow}), 15)


class RecordTest(Base):
    def lines(self, root):
        return [json.loads(line) for line in (root / "direct-runs.jsonl").read_text().splitlines()]

    def test_record_direct(self):
        root = self.root / "scrum"
        task_size.record_direct(root, "sonos-pause", 1.25, True)
        task_size.record_direct(root, "open-order", 15.0, False)
        first, second = self.lines(root)
        self.assertEqual({k: v for k, v in first.items() if k != "at"},
                         {"entry": "sonos-pause", "seconds": 1.25, "ok": True})
        self.assertEqual((second["entry"], second["ok"]), ("open-order", False))
        self.assertEqual(datetime.fromisoformat(first["at"]).utcoffset(), timedelta(0))
        self.assertFalse((root / "board.json").exists())
        (root / "board.json").write_text("{not json")
        (root / "direct-runs.jsonl").write_bytes(b'{"old": 1}')  # no final newline
        task_size.record_direct(root, "sonos-next", 2, True)
        self.assertEqual([r.get("entry") for r in self.lines(root)], [None, "sonos-next"])
        self.assertEqual((root / "board.json").read_text(), "{not json")

    def test_record_direct_waits_for_the_board_lock(self):
        import fcntl
        with open(self.root / ".board.lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            writer = threading.Thread(target=task_size.record_direct, args=(self.root, "a", 1, True))
            writer.start()
            writer.join(0.5)
            self.assertTrue(writer.is_alive())
            self.assertFalse((self.root / "direct-runs.jsonl").exists())
        writer.join(30)
        self.assertEqual(len(self.lines(self.root)), 1)

    def test_record_direct_concurrent(self):
        code = ("import sys\nsys.path.insert(0, sys.argv[1])\nimport task_size\n"
                "for i in range(40):\n    task_size.record_direct(sys.argv[2], sys.argv[3] + '-' + str(i), 1, True)\n")
        writers = [subprocess.Popen([sys.executable, "-c", code, str(SKILL), str(self.root), str(n)]) for n in range(6)]
        self.assertEqual([w.wait(timeout=120) for w in writers], [0] * 6)
        self.assertEqual(sorted(r["entry"] for r in self.lines(self.root)),
                         sorted(f"{n}-{i}" for n in range(6) for i in range(40)))


if __name__ == "__main__":
    unittest.main()
