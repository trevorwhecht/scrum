"""Job 1155: each job carries a Runs on tag (any, main, shop). feature.md's `Runs on:` header wins, else Jev over the
workers' `## Cannot run` lists decides once and the board stores it. serve.py's shop-room.json says whether a worker
has room; with room, cmd_ready leaves an `any` waiting child to the shop for up to SHOP_FIRST_MAX_S and never claims a
`shop` one."""
import json, os, sys, tempfile, time, unittest
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "trevskills-scrum"))
os.environ.setdefault("SCRUM_REGISTRY", os.path.join(tempfile.mkdtemp(), "projects.json"))  # never the real home
os.environ.setdefault("SCRUM_PULSE", os.path.join(tempfile.mkdtemp(), "pulse.log"))
os.environ.setdefault("SCRUM_USAGE", os.path.join(os.devnull, "no-usage.json"))
os.environ["SCRUM_MUTE"] = "1"
os.environ["SCRUM_PS"] = os.devnull
os.environ["SCRUM_FREE_RAM"] = "100"
os.environ["SCRUM_VM_PRESSURE"] = "1"
os.environ["SCRUM_COOLDOWN"] = os.path.join(os.devnull, "no-cooldown")
os.environ["SCRUM_SWAP_PCT"] = "1"
os.environ["SCRUM_CPU_BUSY_PCT"] = "1"
os.environ["SCRUM_CPU_LOAD_PCT"] = "1"
os.environ["SCRUM_NET_UP"] = "1"  # the network lookup passes unless a test says so; no test resolves api.anthropic.com
os.environ["SCRUM_FREE_DISK_GB"] = "1000"
import board  # noqa: E402
import jev  # noqa: E402

PAR = "100-run-all"


class RunsOnTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / "repo" / "scrum"
        (self.root / "jobs").mkdir(parents=True)
        (self.root / "project.md").write_text("# Project\n- Test: x\n")
        env = mock.patch.dict(os.environ, SCRUM_REGISTRY=str(self.base / "projects.json"))  # no workers.txt: shopmac
        env.start()
        self.addCleanup(env.stop)
        for p in (mock.patch.object(board, "ram_room", return_value=5), mock.patch.object(board, "play")):
            p.start()
            self.addCleanup(p.stop)

    # --- fixtures ---
    def jobs(self, *jobs):
        """board.json holding `jobs`; a job's "feature" key is its feature.md (default "Fix the widget"), "spec" its spec.md."""
        out = []
        for j in jobs:
            j = dict(j)
            d = self.root / "jobs" / j["id"]
            d.mkdir(exist_ok=True)
            (d / "feature.md").write_text(j.pop("feature", "Fix the widget\n"))
            if spec := j.pop("spec", None):
                (d / "spec.md").write_text(spec)
            if j.pop("fit", None):
                (d / "simple-fit.json").write_text('{"fit": true, "why": "tiny"}')
            out.append({"updatedAt": board.now(), "reason": None, **j})
        (self.root / "board.json").write_text(json.dumps({"jobs": out}))

    def runall(self, *kids):
        self.jobs({"id": PAR, "stage": "running", "lane": "runall", "children": [k["id"] for k in kids]},
                  *({"stage": "waiting", "parent": PAR, **k} for k in kids))

    def job(self, job_id):
        return board.find(board.read_board(self.root), job_id)

    def room(self, workers=("shopmac",), age=0):
        (self.base / "shop-room.json").write_text(json.dumps({"at": time.time() - age, "workers": list(workers)}))

    def jev(self, answer):
        """board.jev_main_only patched to `answer` (an exception raises, a function is called)."""
        kw = {"side_effect": answer} if callable(answer) or isinstance(answer, BaseException) else {"return_value": answer}
        p = mock.patch.object(board, "jev_main_only", **kw)
        self.addCleanup(p.stop)
        return p.start()

    # --- criterion 1: the tag ---
    def test_header_wins(self):
        self.jobs({"id": "010-a", "stage": "spec", "runs_on": "main",
                   "feature": "# Use VectorCraft\nRuns on: any\n\n## Problem\nOpen `.env.prod`, then brew and iMessage\n"},
                  {"id": "011-b", "stage": "spec", "feature": "Runs on: SHOP\n\nFix it\n"},
                  {"id": "012-c", "stage": "spec", "feature": "# Fix\n## Notes\nRuns on: shop\n"})  # below a heading: no header
        ask = self.jev(AssertionError("no Jev call when the header decides"))
        self.assertEqual(board.tag_runs_on(self.root, "010-a"), "any")
        self.assertEqual(self.job("010-a")["runs_on"], "any", "a header that differs from the stored field is stored")
        self.assertEqual(board.tag_runs_on(self.root, "011-b"), "shop")
        self.assertEqual(self.job("011-b")["runs_on"], "shop")
        ask.assert_not_called()
        self.jev(False)
        self.assertEqual(board.tag_runs_on(self.root, "012-c"), "any")

    def test_project_runs_on_main_line_tags_main(self):
        self.jobs({"id": "015-g", "stage": "spec"}, {"id": "016-h", "stage": "spec", "feature": "Fix it\nRuns on: any\n"})
        (self.root / "project.md").write_text("# Project\n- Runs on: main\n")
        self.jev(AssertionError("no Jev call for a Runs on: main project"))
        self.assertEqual(board.tag_runs_on(self.root, "015-g"), "main")
        self.assertEqual(self.job("015-g")["runs_on"], "main")
        self.assertEqual(board.tag_runs_on(self.root, "016-h"), "any", "the header still wins")

    def test_edit_kind_runs_on_main(self):
        self.jobs({"id": "013-e", "stage": "spec", "feature": "Cut the reel\nKind: edit-reel\n"},
                  {"id": "014-f", "stage": "spec", "feature": "Cut the reel\nKind: edit-reel\nRuns on: any\n"})
        ask = self.jev(AssertionError("no Jev call for an edit kind"))
        self.assertEqual(board.tag_runs_on(self.root, "013-e"), "main")
        self.assertEqual(self.job("013-e")["runs_on"], "main")
        self.assertEqual(board.tag_runs_on(self.root, "014-f"), "any", "the header still wins")
        ask.assert_not_called()

    def test_jev_yes_no(self):
        self.jobs({"id": "010-a", "stage": "spec", "feature": "Fix the widget\n", "spec": "# Spec\nLikely files\n"},
                  {"id": "011-b", "stage": "spec"})
        ask = self.jev(True)
        self.assertEqual(board.tag_runs_on(self.root, "010-a"), "main")
        self.assertEqual(self.job("010-a")["runs_on"], "main")
        text, terms, log = ask.call_args.args
        self.assertIn("Fix the widget", text)
        self.assertIn("# Spec\nLikely files", text, "spec.md is asked about too")
        self.assertIn("PhotoCraft", terms)
        self.assertEqual(log, self.root / "jobs" / "010-a" / "jev.log")
        self.jev(False)
        self.assertEqual(board.tag_runs_on(self.root, "011-b"), "any")
        self.assertEqual(self.job("011-b")["runs_on"], "any")

    def test_jev_down_falls_back_to_terms(self):
        self.jobs({"id": "010-a", "stage": "spec", "feature": "Separate the art in PhotoCraft\n"},
                  {"id": "011-b", "stage": "spec", "feature": "Fix the widget\n"})
        self.jev(None)
        self.assertEqual(board.tag_runs_on(self.root, "010-a"), "main")
        self.assertEqual(board.tag_runs_on(self.root, "011-b"), "any")
        self.assertEqual([self.job(j)["runs_on"] for j in ("010-a", "011-b")], ["main", "any"])

    def test_jev_seam_cutoffs_and_log(self):
        log = self.base / "jev.log"
        for value, want in ((0.7, True), (0.9, True), (0.3, False), (0.0, False), (0.5, None), (0.31, None)):
            with self.subTest(value=value), mock.patch.object(jev, "noul", return_value=(value, "raw")) as noul:
                self.assertIs(board.jev_main_only("Fix it", ["VectorCraft", "brew"], log), want)
                self.assertEqual(noul.call_args.args[1],
                                 "Does building, testing or checking this job need any of these, which only this Mac has: VectorCraft, brew? A job that only edits a skill, doc or test that names them does not.")
                self.assertEqual(noul.call_args.kwargs["timeout"], 20)
        with mock.patch.object(jev, "noul", side_effect=TimeoutError("slow")):
            self.assertIsNone(board.jev_main_only("Fix it", ["VectorCraft"], log))
        fields = [line.split("\t") for line in log.read_text().splitlines()]
        self.assertEqual([f[1] for f in fields], ["runs-on"] * 7)
        self.assertEqual([f[4] for f in fields], ["main", "main", "any", "any", "unsure", "unsure", "unsure"])

    def test_stored_tag_is_not_re_asked(self):
        self.jobs({"id": "010-a", "stage": "spec", "runs_on": "main"}, {"id": "011-b", "stage": "spec"})
        ask = self.jev(False)
        self.assertEqual(board.tag_runs_on(self.root, "010-a"), "main")
        ask.assert_not_called()
        self.assertEqual(board.tag_runs_on(self.root, "011-b"), "any")
        self.assertEqual(board.tag_runs_on(self.root, "011-b"), "any")
        self.assertEqual(ask.call_count, 1, "decided once, then read back")
        with self.subTest("a tag stored meanwhile is kept, not overwritten"):
            self.jobs({"id": "012-c", "stage": "spec"})

            def racing(*a):
                with board.locked_board(self.root) as b:
                    board.find(b, "012-c")["runs_on"] = "any"  # another caller stored it during the Jev call
                return True

            self.jev(racing)
            self.assertEqual(board.tag_runs_on(self.root, "012-c"), "any")
            self.assertEqual(self.job("012-c")["runs_on"], "any")

    def test_guess_is_re_asked_once_when_spec_appears(self):
        self.jobs({"id": "010-a", "stage": "spec", "feature": "Fix the widget\n"})
        ask = self.jev(None)
        self.assertEqual(board.tag_runs_on(self.root, "010-a"), "any")
        self.assertIs(self.job("010-a")["runs_on_guess"], True)
        self.assertEqual(board.tag_runs_on(self.root, "010-a"), "any")
        self.assertEqual(ask.call_count, 1, "no spec.md yet: nothing new to ask over")
        (self.root / "jobs" / "010-a" / "spec.md").write_text("# Spec\nOpen it in PhotoCraft\n")
        ask = self.jev(True)
        self.assertEqual(board.tag_runs_on(self.root, "010-a"), "main")
        self.assertEqual(ask.call_count, 1)
        self.assertIn("# Spec\nOpen it in PhotoCraft", ask.call_args.args[0])
        self.assertEqual(self.job("010-a")["runs_on"], "main")
        self.assertNotIn("runs_on_guess", self.job("010-a"))
        self.assertEqual(board.tag_runs_on(self.root, "010-a"), "main")
        self.assertEqual(ask.call_count, 1, "the third call asks nothing")

    def test_guess_re_ask_unsure_uses_terms_and_drops_flag(self):
        self.jobs({"id": "010-a", "stage": "spec", "feature": "Fix the widget\n"})
        self.jev(None)
        board.tag_runs_on(self.root, "010-a")
        (self.root / "jobs" / "010-a" / "spec.md").write_text("Use PhotoCraft\n")
        ask = self.jev(None)
        self.assertEqual(board.tag_runs_on(self.root, "010-a"), "main")
        self.assertNotIn("runs_on_guess", self.job("010-a"))
        board.tag_runs_on(self.root, "010-a")
        self.assertEqual(ask.call_count, 1)

    def test_empty_list_asks_nothing(self):
        self.jobs({"id": "010-a", "stage": "spec", "feature": "Redraw the logo in VectorCraft\n"})
        ask = self.jev(AssertionError("no Jev call with no list"))
        with mock.patch.object(board, "main_only_terms", return_value=[]):
            self.assertEqual(board.tag_runs_on(self.root, "010-a"), "any")
        ask.assert_not_called()
        self.assertEqual(self.job("010-a")["runs_on"], "any")

    # --- criterion 2: the main-only list ---
    def test_terms_from_machine_notes(self):
        (self.base / "workers.txt").write_text("alpha 1 owa\nbeta 2 main\ngamma 1 owa\ndelta 1 main\n")
        notes = self.base / "notes"
        notes.mkdir()
        (notes / "machine-notes-alpha.md").write_text(
            "# Alpha\n- Python 3\n\n## Cannot run\n- VectorCraft, MCP\n- printer\n\n## Other\n- not, a, term\n")
        (notes / "machine-notes-beta.md").write_text("# Beta\n## Cannot run\n- MCP, .env.prod\n  continued text\n")
        (notes / "machine-notes-delta.md").write_text("# Delta\n- iMessage\n")  # no section; gamma has no file
        with mock.patch.object(board, "SHOP_NOTES", notes):
            self.assertEqual(board.main_only_terms(), ["VectorCraft", "MCP", "printer", ".env.prod"])
        (self.base / "workers.txt").unlink()  # shopmac, today's real notes file
        terms = board.main_only_terms()
        self.assertNotIn("VectorCraft", terms)  # installed on the shop by hand, 2026-11-19
        for term in ("PhotoCraft", "claude-in-chrome", "computer use", "MCP", "logged-in Chrome",
                     ".env.prod", "/trevskills-migrate", "/trevskills-datafix", "film printing", "iMessage",
                     "Keychain", "Homebrew", "brew", "PR merge"):
            self.assertIn(term, terms)
        self.assertEqual(len(terms), len(set(terms)))

    def test_video_hosts_are_main_only(self):
        terms = board.main_only_terms()
        for t in ("instagram.com", "youtu.be", "youtube.com", "tiktok.com"):
            self.assertIn(t, terms)
        self.assertTrue(board.names_main_only("watch https://www.instagram.com/reel/abc", terms))
        self.assertFalse(board.names_main_only("reinstagram.community", terms))

    def test_main_mac_daemon_terms(self):
        """messageManager job 611: launchd's own python, the live daemon and the test calendar live only on the main Mac."""
        terms = board.main_only_terms()
        for t in ("launchd's own python", "the live daemon", "the test calendar", "Calendar.sqlitedb"):
            self.assertEqual(terms.count(t), 1, t)
        self.assertEqual(len(terms), len(set(terms)))
        self.assertIn("the test calendar", board.main_only_terms(task=True))
        for text in ("Prove the change under launchd's own python, then run `--prove` on the test calendar.",
                     "Run it under Launchd's own Python", "restart the live daemon", "then check the test calendar",
                     "read ~/Library/Calendars/Calendar.sqlitedb"):
            with self.subTest(text):
                self.assertTrue(board.names_main_only(text, terms))
        for text in ("Edit the LaunchAgent plist to add StartInterval 300", "launchd python",
                     "the daemon restarts after a crash", "add a calendar test fixture"):
            with self.subTest(text):
                self.assertFalse(board.names_main_only(text, terms))

    def test_term_match_whole_word(self):
        terms = ["brew", ".env.prod", "VectorCraft", "computer use", "PR merge", "/trevskills-migrate"]
        for text, want in (("Install it with Homebrew", False), ("run brew install x", True), ("BREW it", True),
                           ("copy `.env.prod` to the box", True), ("read .env.production", False),
                           ("open vectorcraft", True), ("VectorCrafty", False), ("needs Computer\n use", True),
                           ("the PR merged", False), ("then /trevskills-migrate", True), ("Fix the widget", False)):
            with self.subTest(text):
                self.assertIs(board.names_main_only(text, terms), want)
        self.assertFalse(board.names_main_only("brew", []))

    # --- criterion 3: the room file ---
    def test_shop_room_fresh_stale_missing(self):
        self.assertFalse(board.shop_room(self.root), "no file")
        self.room()
        self.assertTrue(board.shop_room(self.root))
        self.room(age=170)
        self.assertTrue(board.shop_room(self.root), "170 s old is still fresh")
        self.room(age=200)
        self.assertFalse(board.shop_room(self.root), "stale past 180 s")
        self.room(workers=())
        self.assertFalse(board.shop_room(self.root), "no worker has room")
        for text in ("not json", "[]", '{"workers": ["shopmac"]}', '{"at": "soon", "workers": ["shopmac"]}',
                     json.dumps({"at": time.time(), "workers": "shopmac"}), json.dumps({"at": time.time()})):
            with self.subTest(text):
                (self.base / "shop-room.json").write_text(text)
                self.assertFalse(board.shop_room(self.root))
        self.room()
        with mock.patch.dict(os.environ), mock.patch.object(board, "registry_path", return_value=self.base / "projects.json"):
            del os.environ["SCRUM_REGISTRY"]  # a test that forgot to move the registry never reads the real file
            self.assertFalse(board.shop_room(self.root))

    def test_shop_room_false_for_docker_and_runs_on_main(self):
        self.room()
        for profile in ("# Project\n- Runs on: main\n", "# Project\n- E2E: DOCKER compose up\n",
                        "# Project\n- Notes: runs in a docker container\n"):
            with self.subTest(profile):
                (self.root / "project.md").write_text(profile)
                self.assertTrue(board.shop_project_excluded(self.root))
                self.assertFalse(board.shop_room(self.root))
        (self.root / "project.md").write_text("# Project\n- Test: x\n- Notes: the base branch is main\n")
        self.assertFalse(board.shop_project_excluded(self.root))
        self.assertTrue(board.shop_room(self.root))

    def test_shop_database_ready_skips_docker_on_shop_paths_only(self):
        self.room()
        (self.root / "project.md").write_text("# Project\n- Notes: docker for Postgres\n- Shop database: ready\n")
        self.assertTrue(board.shop_room(self.root), "shop_room ignores docker with the line")
        self.assertFalse(board.shop_project_excluded(self.root, shop=True))
        self.assertTrue(board.shop_project_excluded(self.root), "the cloud offload still skips docker")
        for profile in ("# Project\n- Notes: docker\n- Shop database: ready\n- Runs on: main\n",
                        "# Project\n- Notes: docker\n- Shop database: ready\n- Git: none\n"):
            with self.subTest(profile):
                (self.root / "project.md").write_text(profile)
                self.assertFalse(board.shop_room(self.root))
        (self.root / "project.md").write_text("# Project\n- Notes: docker\n- Shop database: missing\n")
        self.assertFalse(board.shop_room(self.root), "only the word ready counts")

    def tunnel_marker(self, port=5434, age=0, text=None, alias="shopmac"):
        """serve.py shop_tunnel_tick's marker for worker `alias` beside shop-room.json, written `age` seconds ago (or raw
        `text`)."""
        (self.base / f"shop-tunnel-{port}-{alias}.json").write_text(text if text is not None else json.dumps({"at": time.time() - age}))

    def test_shop_database_tunnel_ready_only_while_marker_fresh(self):
        """Job 2275: `- Shop database: tunnel <port>` counts as ready on the shop paths only while serve.py's
        shop-tunnel-<port>.json beside shop-room.json is at most SHOP_ROOM_TTL seconds old."""
        self.room()
        (self.root / "project.md").write_text("# Project\n- Notes: docker compose for Postgres\n- Shop database: tunnel 5434\n")
        self.assertEqual(board.shop_tunnel_port(self.root), 5434)
        self.assertTrue(board.shop_project_excluded(self.root, shop=True), "no marker: the tunnel is not up")
        self.assertFalse(board.shop_room(self.root))
        self.assertFalse(board.shop_project_excluded(self.root, shop=True, tunnel=True), "shop_tunnel_tick's own check")
        self.tunnel_marker()
        self.assertFalse(board.shop_project_excluded(self.root, shop=True))
        self.assertTrue(board.shop_room(self.root))
        self.assertTrue(board.shop_project_excluded(self.root), "the cloud offload still skips docker")
        self.tunnel_marker(age=board.SHOP_ROOM_TTL + 5)
        self.assertTrue(board.shop_project_excluded(self.root, shop=True), "a stale marker: serve.py or the tunnel is gone")
        self.assertFalse(board.shop_room(self.root))
        for text in ("not json", "[]", '{"at": "soon"}', "{}"):
            with self.subTest(text):
                self.tunnel_marker(text=text)
                self.assertTrue(board.shop_project_excluded(self.root, shop=True))
        self.tunnel_marker(port=5433)
        self.tunnel_marker(text="{}")
        self.assertTrue(board.shop_project_excluded(self.root, shop=True), "another port's marker never counts")
        self.tunnel_marker()
        with mock.patch.dict(os.environ), mock.patch.object(board, "registry_path", return_value=self.base / "projects.json"):
            del os.environ["SCRUM_REGISTRY"]  # never the real home's marker
            self.assertTrue(board.shop_project_excluded(self.root, shop=True))
            self.assertFalse(board.shop_tunnel_fresh(5434, "shopmac"))
        with self.subTest("per worker (job 2278)"):
            self.assertTrue(board.shop_tunnel_fresh(5434, "shopmac"))
            self.assertFalse(board.shop_tunnel_fresh(5434, "mini2"), "shopmac's marker alone")
            self.assertTrue(board.shop_tunnel_fresh(5434), "any worker's marker for the port")
            self.assertTrue(board.shop_room(self.root))
            self.tunnel_marker(alias="mini2", age=board.SHOP_ROOM_TTL + 5)
            self.assertFalse(board.shop_tunnel_fresh(5434, "mini2"), "stale")
            self.tunnel_marker(alias="mini2", text="not json")
            self.assertFalse(board.shop_tunnel_fresh(5434, "mini2"), "malformed")
            self.tunnel_marker(port=5433, alias="mini2")
            self.assertFalse(board.shop_tunnel_fresh(5434, "mini2"), "another port's marker")
            self.tunnel_marker(alias="mini2")
            self.assertTrue(board.shop_tunnel_fresh(5434, "mini2"))
            self.tunnel_marker(text="{}")
            self.tunnel_marker(alias="mini2", text="{}")
            (self.base / "shop-tunnel-5434.json").write_text(json.dumps({"at": time.time()}))
            self.assertFalse(board.shop_tunnel_fresh(5434), "job 2275's legacy marker never counts")

    def test_shop_database_tunnel_line_forms(self):
        self.tunnel_marker(port=5434)
        for line, port in (("- Shop database: tunnel 5434", 5434), ("- Shop database:  tunnel\t5434 ", 5434),
                           ("- Shop database: tunnel", None), ("- Shop database: tunnel abc", None),
                           ("- Shop database: tunnel 0", None), ("- Shop database: tunnel 70000", None),
                           ("- Shop database: tunnel 5434 maybe", None), ("- Shop database: ready", None),
                           ("- Notes: Shop database: tunnel 5434", None)):
            with self.subTest(line):
                (self.root / "project.md").write_text(f"# Project\n- Notes: docker\n{line}\n")
                self.assertEqual(board.shop_tunnel_port(self.root), port)
                if line != "- Shop database: ready":
                    self.assertEqual(board.shop_project_excluded(self.root, shop=True), port is None)
        (self.root / "project.md").unlink()
        self.assertIsNone(board.shop_tunnel_port(self.root))

    # --- criteria 5, 6, 7 and 9: cmd_ready with and without room ---
    def kid(self, job_id, src, **extra):
        """A parallel waiting child whose spec.md names src/<src>.py, so siblings never clash."""
        return {"id": job_id, "parallel": True, "spec": f"# Spec\n## Likely files\n- `src/{src}.py`\n", **extra}

    def ready(self, **kw):
        return board.cmd_ready(self.root, PAR, **kw)["ready"]

    def ago(self, seconds):
        return (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat(timespec="seconds")

    def test_ready_reads_backlog_once_for_lane_less_children(self):
        """Job 2945: heavy_job's _job_points parsed backlog.md once per lane-less waiting child (27-51 s on billmeez)."""
        (self.root.parent / "src").mkdir()
        self.runall(*(self.kid(f"01{n}-k", f"k{n}") for n in range(3)))
        (self.root / "backlog.md").write_text("- [ ] an item {#abcd}\n")
        with mock.patch.object(board, "read_backlog", wraps=board.read_backlog) as rb, \
                mock.patch.object(board, "_job_points", wraps=board._job_points) as jp:
            board.cmd_ready(self.root, PAR)
        self.assertEqual(jp.call_count, 3, "each lane-less child asks for its points")
        self.assertLessEqual(rb.call_count, 1, "backlog.md is read once per call")

    def test_ready_claims_when_backlog_is_unreadable_job_2945(self):
        (self.root.parent / "src").mkdir()
        self.runall(self.kid("010-a", "a"))
        with mock.patch.object(board, "read_backlog", side_effect=OSError("unreadable")):
            out = board.cmd_ready(self.root, PAR)
        self.assertEqual(out["ready"], ["010-a"])

    def test_ready_machine_hold_reads_no_spec_job_2948(self):
        """A machine_ok refusal claims nothing, so cmd_ready maps no child's files or functions (the watchdog's slow step)."""
        (self.root.parent / "src").mkdir()
        self.runall(*(self.kid(f"01{n}-k", f"k{n}") for n in range(3)))
        with mock.patch.object(board, "machine_ok", return_value="free RAM 5%"), \
                mock.patch.object(board, "child_files", wraps=board.child_files) as cf, \
                mock.patch.object(board, "spec_funcs", wraps=board.spec_funcs) as sf:
            out = board.cmd_ready(self.root, PAR)
        self.assertEqual(out["ready"], [])
        self.assertEqual(out["held"], "free RAM 5%")
        self.assertEqual((cf.call_count, sf.call_count), (0, 0))

    def test_ready_lists_git_files_once_for_feature_only_children(self):
        """Jobs 2945, 2948: child_files ran `git ls-files` once per feature.md-only child (n=231 took 16 s on billmeez)."""
        import subprocess
        repo = self.root.parent
        (repo / "src").mkdir()
        (repo / "src" / "a.py").write_text("x\n")
        for cmd in (["init", "-q"], ["add", "src/a.py"]):
            subprocess.run(["git", "-C", str(repo), *cmd], check=True, capture_output=True)
        self.runall(*({"id": f"01{n}-k", "parallel": True, "feature": "Fix the widget\n"} for n in range(3)))
        real = subprocess.run
        calls = []

        def spy(args, *a, **kw):
            if "ls-files" in args:
                calls.append(args)
            return real(args, *a, **kw)
        with mock.patch.object(board.subprocess, "run", side_effect=spy):
            board.cmd_ready(self.root, PAR, only=PAR)
        self.assertEqual(len(calls), 1, calls)

    def test_ready_times_child_files_and_spec_funcs(self):
        (self.root.parent / "src").mkdir()
        self.runall(self.kid("010-a", "a"))
        names = []
        board.cmd_ready(self.root, PAR, timed=lambda name, fn, *a, **kw: (names.append(name), fn(*a, **kw))[1])
        for part in ("child_files", "spec_funcs"):
            self.assertIn(f"cmd_ready.{part}", names)

    def test_ready_times_its_parts(self):
        (self.root.parent / "src").mkdir()
        self.runall(self.kid("010-a", "a"))
        names = []
        board.cmd_ready(self.root, PAR, timed=lambda name, fn, *a, **kw: (names.append(name), fn(*a, **kw))[1])
        for part in ("lock", "machine_ok", "heavy_job", "slot_conflict"):
            self.assertIn(f"cmd_ready.{part}", names)

    def test_ready_leaves_any_child_to_shop_and_claims_main(self):
        (self.root.parent / "src").mkdir()
        self.runall(self.kid("010-a", "a"), self.kid("011-b", "b", feature="Separate the art in PhotoCraft\n"))
        self.room()
        ask = self.jev(None)  # Jev down: the term list decides
        self.assertEqual(self.ready(), ["011-b"], "the main sibling is still claimed in the same call")
        a, b = self.job("010-a"), self.job("011-b")
        self.assertEqual((a["stage"], a["runs_on"]), ("waiting", "any"))
        self.assertEqual((b["stage"], b["runs_on"]), ("spec", "main"))
        self.assertNotIn("shop_first_since", b)
        since = a["shop_first_since"]
        for kw in ({}, {"manual": True}, {"only": "010-a"}):
            with self.subTest(**kw):
                self.assertEqual(self.ready(**kw), [])
                self.assertEqual(self.job("010-a")["shop_first_since"], since, "set once")
                self.assertEqual(self.job("010-a")["stage"], "waiting")
        self.assertEqual(ask.call_count, 2, "each child asked once, then read back")
        with self.subTest("a parent whose only open child waits for the shop keeps running"):
            self.runall(self.kid("010-a", "a"))
            self.assertEqual(self.ready(), [])
            self.assertEqual((self.job(PAR)["stage"], self.job(PAR)["reason"]), ("running", None))

    def test_ready_tagging_never_rereads_the_board_per_child(self):
        (self.root.parent / "src").mkdir()
        self.runall(*(self.kid(f"01{i}-k", f"k{i}", runs_on="any") for i in range(4)))
        self.room()
        self.jev(AssertionError("already tagged: no Jev"))
        inside, reads, real_tag, real_read = [], [], board.tag_runs_on, board.read_board

        def tag(*a, **kw):
            inside.append(1)
            try:
                return real_tag(*a, **kw)
            finally:
                inside.pop()

        def read(*a, **kw):
            if inside:
                reads.append(1)
            return real_read(*a, **kw)
        with mock.patch.object(board, "tag_runs_on", tag), mock.patch.object(board, "read_board", read):
            self.ready()
        self.assertEqual(reads, [], "tag_runs_on takes the caller's job dict, never its own read_board")

    def test_ready_claims_any_child_when_no_room(self):
        (self.root.parent / "src").mkdir()
        self.runall(self.kid("010-a", "a"), self.kid("011-b", "b"))
        self.jev(AssertionError("no Jev without room"))
        self.assertEqual(self.ready(), ["010-a", "011-b"])
        for job_id in ("010-a", "011-b"):
            job = self.job(job_id)
            self.assertEqual(job["stage"], "spec")
            self.assertNotIn("shop_first_since", job)
            self.assertNotIn("runs_on", job)
            self.assertTrue((self.root / "jobs" / job_id / "claimed-at.txt").is_file())
        for workers, age in (((), 0), (("shopmac",), 200)):  # no worker with room, or a stale file
            with self.subTest(workers=workers, age=age):
                self.runall(self.kid("010-a", "a"))
                self.room(workers, age)
                self.assertEqual(self.ready(), ["010-a"])

    def test_ready_claims_simple_and_digest_children_despite_room(self):
        (self.root.parent / "src").mkdir()
        self.runall(self.kid("010-a", "a", lane="simple"),
                    self.kid("011-b", "b", feature="Fix the widget\nLane: simple\n\n## Notes\nbody\n"),
                    self.kid("012-c", "c", fit=True, lane="fast"),  # light: job 1314's heavy cap (2) never holds it
                    self.kid("013-d", "d", feature="Expand digests/042/proposals.json\n", lane="fast"),
                    self.kid("014-e", "e"))
        self.room()
        self.jev(False)
        self.assertEqual(self.ready(), ["010-a", "011-b", "012-c", "013-d"])
        self.assertEqual(self.job("014-e")["stage"], "waiting")
        jobs = [{"id": "020-p", "lane": "bigboy"}, {"id": "021-k", "parent": "020-p"}, {"id": "022-n"}]
        for job in jobs[1:]:
            (self.root / "jobs" / job["id"]).mkdir()
            (self.root / "jobs" / job["id"] / "simple-fit.json").write_text('{"fit": true}')
        self.assertFalse(board.shop_excluded(self.root, jobs[1], jobs), "a fit BigBoy child is not simple's")
        self.assertTrue(board.shop_excluded(self.root, jobs[2], jobs), "a fit parentless job is")

    def held_job(self, job_id, gates="vm_pressure\ncpu_load(804%)\n", feature="Fix the widget\n", fit=False, held=None,
                 **job):
        """A job folder with feature.md, queue-gates.txt holding `gates` unless it is None, and current-gates.json from
        `held`: a {gate head: held secs, or a full record dict (job 1926: with spans)} dict, or a str written as is;
        the board entry."""
        d = self.root / "jobs" / job_id
        d.mkdir()
        (d / "feature.md").write_text(feature)
        if gates is not None:
            (d / "queue-gates.txt").write_text(gates)
        if fit:
            (d / "simple-fit.json").write_text('{"fit": true}')
        if isinstance(held, dict):
            held = json.dumps({g: s if isinstance(s, dict) else {"at": time.time(), "text": g, "held": s}
                               for g, s in held.items()})
        if held is not None:
            (d / "current-gates.json").write_text(held)
        return {"id": job_id, **job}

    def test_shop_excluded_keeps_ops_jobs_home(self):
        """Job 3276: every Kind: ops, ops-data and ops-content job stays on this Mac, quick, tagged any or held for hours
        too, except one tagged Runs on: shop (no other Mac would start it)."""
        stay = {
            "Kind: ops.": self.held_job("100-a", feature="Kind: ops. Tidy the sheet\n"),
            "Kind: ops-data": self.held_job("101-b", feature="Kind: ops-data\nFix rows\n"),
            "Kind: ops-content": self.held_job("102-c", feature="Kind: ops-content\nWrite copy\n"),
            "Critical: Kind: ops": self.held_job("103-d", feature="Critical: Kind: ops\nFix\n"),
            "board kind ops-data": self.held_job("104-e", kind="ops-data"),
            "board kind ops-content": self.held_job("105-f", kind="ops-content"),
            "quick (urgent)": self.held_job("106-g", feature="Kind: ops\nFix\n", lane="simple", urgent=True),
            "Runs on: any": self.held_job("107-h", feature="Runs on: any\nKind: ops\nFix\n"),
            "board runs_on any": self.held_job("108-i", feature="Kind: ops\nFix\n", runs_on="any"),
            "held for hours": self.held_job("109-j", feature="Kind: ops\nFix\n", lane="simple", held={"vm_pressure": 7260}),
        }
        for why, job in stay.items():
            with self.subTest(why):
                self.assertTrue(board.shop_excluded(self.root, job, [job]))
        send = {
            "Kind: ops-movie": self.held_job("110-a", feature="Kind: ops-movie\nFix\n"),
            "Kind: knowledge": self.held_job("111-b", feature="Kind: knowledge\nFix\n"),
            "Kind: edit-reel": self.held_job("112-c", feature="Kind: edit-reel\nFix\n"),
            "Kind: ops mid-line": self.held_job("113-d", feature="Fix the Kind: ops label\n"),
            "ops job tagged Runs on: shop": self.held_job("114-e", feature="Runs on: shop\nKind: ops-data\nFix\n"),
            "ops job, board runs_on shop": self.held_job("115-f", feature="Kind: ops-data\nFix\n", runs_on="shop"),
        }
        for why, job in send.items():
            with self.subTest(why):
                self.assertFalse(board.shop_excluded(self.root, job, [job]))
        self.assertEqual(board.shop_never(self.root, stay["Kind: ops."], "Kind: ops. x\n"), "ops jobs run only here")

    def test_shop_excluded_simple_held_over_15min(self):
        """Jobs 1246, 2246: a simple job this Mac's gates held over 15 min may go to the shop; job 1518: a swap or
        vm_pressure hold also counts wall time; from current-gates.json held seconds, never play_queued or updatedAt."""
        three_h, now = self.ago(3 * 3600), self.ago(0)
        t = time.time()
        rec = lambda held, spans: {"at": t, "text": "x", "held": held, "spans": spans}  # job 1926: wall-clock spans
        released = {
            "board lane, vm_pressure 31 min": self.held_job("010-a", lane="simple", held={"vm_pressure": 1860}),
            "Lane: simple in feature.md": self.held_job("011-b", feature="Fix it\n\n## Notes\nLane: simple\n",
                                                        held={"vm_pressure": 1860}),
            "fit, no parent": self.held_job("012-c", fit=True, held={"vm_pressure": 1860}),
            "swap 31 min": self.held_job("013-d", gates="swap\n", lane="simple", held={"swap": 1860}),
            "one gate, 16 min": self.held_job("014-e", gates="ram_room:1257-other\n", lane="simple",
                                                 held={"ram_room:1257-other": 960}),
            "cpu_load 16 min": self.held_job("015-f", gates="cpu_load(804%)\n", lane="simple",
                                                held={"cpu_load": 960}),
            "fit, Run-all parent": self.held_job("016-g", fit=True, parent=PAR, held={"vm_pressure": 1860}),
            "play_queued just now, held 31 min": self.held_job("017-h", lane="simple", play_queued=now,
                                                               updatedAt=now, held={"vm_pressure": 1860}),
            "memory gate named, cpu_load 15 min": self.held_job("018-i", lane="simple",
                                                                   held={"vm_pressure": 60, "cpu_load": 900}),
            "job 1858: 29 heads, 33 s each, 16 min": self.held_job(
                "019-j", gates="cpu_load(804%)\n", lane="simple", held={f"ram_room:{i}-x": 33 for i in range(29)}),
            "split: swap 8 min + vm_pressure 8 min": self.held_job(
                "019-k", gates="swap\nvm_pressure\n", lane="simple", held={"swap": 480, "vm_pressure": 480}),
            "memory hold split by a gap over 600 s": self.held_job(
                "019-l", lane="simple", held={"vm_pressure": rec(1033, [[t - 5400, t - 5000], [t - 2000, t - 1900]])}),
            "swap hold split by a gap over 600 s": self.held_job(
                "019-m", gates="swap\n", lane="simple", held={"swap": rec(1033, [[t - 5400, t - 5000], [t - 2000, t - 1900]])}),
            "earliest start across heads: swap 40 min ago, vm_pressure 10 min ago": self.held_job(
                "019-n", gates="swap\nvm_pressure\n", lane="simple",
                held={"swap": rec(100, [[t - 2400, t - 2300]]), "vm_pressure": rec(100, [[t - 600, t - 500]])}),
            "vm_pressure 14 min": self.held_job("020-r", lane="simple", held={"vm_pressure": 840}),
            "swap 14 min 50 s": self.held_job("026-r", gates="swap\n", lane="simple", held={"swap": 890}),
            "vm_pressure 181 s": self.held_job("020-s", lane="simple", held={"vm_pressure": 181}),
            "Lane: simple, vm_pressure 14 min": self.held_job("021-r", feature="Lane: simple\n\nFix it\n",
                                                              held={"vm_pressure": 840}),
            "fit, vm_pressure 14 min": self.held_job("022-r", fit=True, held={"vm_pressure": 840}),
            "split: swap 7 min + vm_pressure 7 min": self.held_job(
                "061-r", gates="swap\nvm_pressure\n", lane="simple", held={"swap": 420, "vm_pressure": 420}),
            "memory hold 10 min wall time, split": self.held_job(
                "063-r", lane="simple", held={"vm_pressure": rec(300, [[t - 600, t - 500], [t - 300, t - 200]])}),
            "swap hold 10 min wall time, split": self.held_job(
                "064-r", gates="swap\n", lane="simple", held={"swap": rec(300, [[t - 600, t - 500], [t - 300, t - 200]])}),
            "malformed spans, held 31 min": self.held_job(
                "019-o", lane="simple", held={"vm_pressure": rec(1860, "[[1, 2]]")}),
        }
        parent = {"id": PAR, "lane": "runall"}
        for why, job in released.items():
            with self.subTest(why):
                self.assertFalse(board.shop_excluded(self.root, job, [parent, job]))
        kept = {
            "vm_pressure 170 s": self.held_job("020-a", lane="simple", held={"vm_pressure": 170}),
            "swap 170 s": self.held_job("026-g", gates="swap\n", lane="simple", held={"swap": 170}),
            "cpu_load 14 min": self.held_job("027-h", gates="cpu_load(804%)\n", lane="simple",
                                                 held={"cpu_load": 840}),
            "memory gate named, cpu_load 13 min": self.held_job("028-i", lane="simple",
                                                             held={"vm_pressure": 60, "cpu_load": 780}),
            "vm_pressure 14 min, queue-gates.txt names only cpu_load": self.held_job(
                "029-j", gates="cpu_load(804%)\n", lane="simple", held={"vm_pressure": 840}),
            "no queue-gates.txt": self.held_job("023-d", gates=None, lane="simple", held={"vm_pressure": 7260}),
            "empty queue-gates.txt": self.held_job("024-e", gates="", lane="simple", held={"vm_pressure": 7260}),
            "blank queue-gates.txt": self.held_job("025-f", gates="\n \n", lane="simple", held={"vm_pressure": 7260}),
            "digest proposals, simple lane": self.held_job("030-a", feature="Expand digests/042/proposals.json\n",
                                                           lane="simple", held={"vm_pressure": 7260}),
            "digest proposals, Lane: simple": self.held_job(
                "031-b", feature="Lane: simple\n\nApply scrum/digests/133/proposals.json\n",
                held={"vm_pressure": 7260}),
            "digest proposals, fit": self.held_job("032-c", feature="Expand digests/042/proposals.json\n", fit=True,
                                                   held={"vm_pressure": 7260}),
            "digest proposals, no lane": self.held_job("033-d", feature="Expand digests/042/proposals.json\n",
                                                       held={"vm_pressure": 7260}),
            "no current-gates.json, play_queued 3 h old": self.held_job("040-a", lane="simple", play_queued=three_h),
            "no current-gates.json, updatedAt 3 h old": self.held_job("041-b", lane="simple", updatedAt=three_h),
            "malformed current-gates.json": self.held_job("042-c", lane="simple", held="{", play_queued=three_h),
            "current-gates.json a list": self.held_job("043-d", lane="simple", held="[7260]"),
            "old shape, a bare epoch": self.held_job("044-e", lane="simple", held=json.dumps({"vm_pressure": 1.0})),
            "held a string": self.held_job("045-f", lane="simple",
                                           held=json.dumps({"vm_pressure": {"at": 1.0, "held": "7260"}})),
            "held true": self.held_job("046-g", lane="simple",
                                       held=json.dumps({"vm_pressure": {"at": 1.0, "held": True}})),
            "held negative": self.held_job("047-h", lane="simple", held={"vm_pressure": -7260}),
            "no held": self.held_job("048-i", lane="simple", held=json.dumps({"vm_pressure": {"at": 1.0}})),
            "fit, no current-gates.json": self.held_job("049-j", fit=True),
            "split: 29 heads, 30 s each, 14 min 30 s": self.held_job(
                "060-a", gates="cpu_load(804%)\n", lane="simple", held={f"ram_room:{i}-x": 30 for i in range(29)}),
            "split: swap 80 s + vm_pressure 80 s": self.held_job(
                "061-b", gates="swap\nvm_pressure\n", lane="simple", held={"swap": 80, "vm_pressure": 80}),
            "split: memory heads 9 min of 14, not named in queue-gates.txt": self.held_job(
                "062-c", gates="cpu_load(804%)\n", lane="simple", held={"swap": 280, "vm_pressure": 280, "cpu_load": 280}),
            "memory hold 150 s wall time, split": self.held_job(
                "063-d", lane="simple", held={"vm_pressure": rec(100, [[t - 150, t - 100], [t - 60, t - 20]])}),
            "swap hold 150 s wall time, split": self.held_job(
                "064-e", gates="swap\n", lane="simple", held={"swap": rec(100, [[t - 150, t - 100], [t - 60, t - 20]])}),
            "vm_pressure span 1 h 30 min old, queue-gates.txt names only cpu_load": self.held_job(
                "065-f", gates="cpu_load(804%)\n", lane="simple", held={"vm_pressure": rec(300, [[t - 5400, t - 5000]])}),
            "malformed spans, held 100": self.held_job(
                "066-g", lane="simple", held={"vm_pressure": rec(100, "[[0, 1]]")}),
            "malformed spans: pairs of strings, held 100": self.held_job(
                "067-h", lane="simple", held={"vm_pressure": rec(100, [[str(t - 5400), str(t - 5000)]])}),
            "malformed spans: a three-item pair, held 100": self.held_job(
                "068-i", lane="simple", held={"vm_pressure": rec(100, [[t - 5400, t - 5000, t]])}),
            "malformed spans: zero start, held 100": self.held_job(
                "069-j", lane="simple", held={"vm_pressure": rec(100, [[0, t - 5000]])}),
            "malformed spans: bool start, held 100": self.held_job(
                "070-k", lane="simple", held={"vm_pressure": rec(100, [[True, t - 5000]])}),
        }
        for why, job in kept.items():
            with self.subTest(why):
                self.assertTrue(board.shop_excluded(self.root, job, [parent, job]))
        bigboy = self.held_job("050-a", fit=True, parent="049-p", held={"vm_pressure": 60})
        self.assertFalse(board.shop_excluded(self.root, bigboy, [{"id": "049-p", "lane": "bigboy"}, bigboy]),
                         "a fit BigBoy child is not simple's, held or not")
        with self.subTest("with room, cmd_ready leaves a simple child held 16 min by vm_pressure to the shop and claims"
                          " one held 5 min"):
            (self.root.parent / "src").mkdir()
            self.runall(self.kid("060-a", "a", lane="simple", play_queued=now),
                        self.kid("061-b", "b", lane="simple", play_queued=three_h))
            for job_id, secs in (("060-a", 960), ("061-b", 100)):
                (self.root / "jobs" / job_id / "queue-gates.txt").write_text("vm_pressure\n")
                (self.root / "jobs" / job_id / "current-gates.json").write_text(
                    json.dumps({"vm_pressure": {"at": time.time(), "held": secs}}))
            self.room()
            self.jev(False)
            self.assertEqual(self.ready(), ["061-b"])
            self.assertEqual(self.job("060-a")["stage"], "waiting")
            self.assertIn("shop_first_since", self.job("060-a"))
        self.assertEqual(board.SHOP_SIMPLE_HELD_SECS, 900)
        self.assertEqual(board.SHOP_SIMPLE_MEM_HELD_SECS, 180)

    def test_ready_claims_after_shop_first_max(self):
        (self.root.parent / "src").mkdir()
        self.runall(self.kid("010-a", "a", shop_first_since=self.ago(board.SHOP_FIRST_MAX_S + 1)),
                    self.kid("011-b", "b", shop_first_since=self.ago(200)),
                    self.kid("012-c", "c", shop_first_since="soon"))
        self.room()
        self.jev(False)
        self.assertEqual(board.SHOP_FIRST_MAX_S, 300)
        recent = self.job("011-b")["shop_first_since"]
        self.assertEqual(self.ready(), ["010-a"])
        self.assertIn("shop_first_since", self.job("010-a"), "a claim keeps the first stamp")
        self.assertEqual(self.job("011-b")["shop_first_since"], recent)
        self.assertNotEqual(self.job("012-c")["shop_first_since"], "soon", "a malformed time starts again")
        self.assertEqual(self.job("012-c")["stage"], "waiting")

    def test_shop_claim_put_back_keeps_wait_and_claims_locally(self):
        (self.root.parent / "src").mkdir()
        first = self.ago(40)
        self.runall(self.kid("010-a", "a", shop_first_since=first))
        self.room()
        self.jev(False)
        self.assertEqual(self.ready(shop="010-a"), ["010-a"], "the shop claims it")
        self.assertEqual(self.job("010-a")["shop_first_since"], first)
        board.cmd_set(self.root, "010-a", ["stage=waiting"], expect="spec")
        self.assertEqual(self.job("010-a")["shop_first_since"], first, "the first stamp survives")
        with mock.patch.object(board, "SHOP_FIRST_MAX_S", 30):  # 40 s of total wait is past it
            self.assertEqual(self.ready(), ["010-a"], "claimed locally on the next unheld tick")

    def test_ready_never_claims_shop_child(self):
        (self.root.parent / "src").mkdir()
        self.runall(self.kid("010-a", "a", feature="Runs on: shop\n\nFix the widget\n"),
                    self.kid("011-b", "b", feature="Runs on: main\n\nFix the widget\n"))
        self.jev(AssertionError("the header decides"))
        self.assertEqual(self.ready(), ["011-b"])
        for kw in ({}, {"manual": True}, {"only": "010-a"}):
            with self.subTest(room=False, **kw):
                self.assertEqual(self.ready(**kw), [])
        self.room()
        for kw in ({}, {"manual": True}, {"only": "010-a"}):
            with self.subTest(room=True, **kw):
                self.assertEqual(self.ready(**kw), [])
        self.assertEqual(self.job("010-a")["stage"], "waiting")
        with self.subTest("a parent whose only open child is a shop one keeps running"):
            self.runall(self.kid("010-a", "a", feature="Runs on: shop\n"))
            (self.base / "shop-room.json").unlink()
            self.assertEqual(self.ready(), [])
            self.assertEqual((self.job(PAR)["stage"], self.job(PAR)["reason"]), ("running", None))
        with self.subTest("the shop claims it; a shop call never claims a main one"):
            self.runall(self.kid("010-a", "a", feature="Runs on: shop\n"), self.kid("011-b", "b", feature="Runs on: main\n"))
            self.assertEqual(self.ready(shop="011-b"), [])
            self.assertEqual(self.ready(shop="010-a"), ["010-a"])

    def test_ready_asks_no_jev_without_room(self):
        (self.root.parent / "src").mkdir()
        self.runall(self.kid("010-a", "a"))
        self.jev(AssertionError("no Jev without room"))
        with mock.patch.object(board, "tag_runs_on") as tag:
            self.assertEqual(self.ready(), ["010-a"])
            self.runall(self.kid("010-a", "a"))
            self.room()
            (self.root / "project.md").write_text("# Project\n- Runs on: main\n")  # never a shop project
            self.assertEqual(self.ready(), ["010-a"])
        tag.assert_not_called()

    def test_ready_tags_before_the_lock(self):
        (self.root.parent / "src").mkdir()
        self.runall(self.kid("010-a", "a"), self.kid("011-b", "b"), self.kid("012-c", "c", lane="simple"))
        self.room()
        depth, real = [0], board.locked_board

        @contextmanager
        def watched(*a, **kw):
            depth[0] += 1
            try:
                with real(*a, **kw) as b:
                    yield b
            finally:
                depth[0] -= 1

        asked = []
        self.jev(lambda text, terms, log: asked.append((log.parent.name, depth[0])) or False)
        with mock.patch.object(board, "locked_board", watched):
            self.assertEqual(self.ready(), ["012-c"])
        self.assertEqual(asked, [("010-a", 0), ("011-b", 0)], "asked outside the lock; a simple child is not asked")
        with self.subTest("under the lock an untagged child counts as any"):
            self.runall(self.kid("010-a", "a"))
            with mock.patch.object(board, "tag_runs_on") as tag:
                self.assertEqual(self.ready(), [])
            tag.assert_called_once_with(self.root, "010-a", mock.ANY)
            self.assertNotIn("runs_on", self.job("010-a"))
            self.assertIn("shop_first_since", self.job("010-a"))


if __name__ == "__main__":
    unittest.main()
