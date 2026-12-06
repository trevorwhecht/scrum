import json, os, shutil, subprocess, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "trevskills-scrum"))
tempfile.tempdir = os.path.realpath(tempfile.gettempdir())
os.environ.setdefault("SCRUM_REGISTRY", os.path.join(tempfile.mkdtemp(), "projects.json"))  # never the real registry
import board  # noqa: E402
import serve  # noqa: E402

DASHBOARD = ROOT / "skills" / "trevskills-scrum" / "dashboard.html"
NOW = 1763460000  # 2025-11-18 10:00 UTC, a Tuesday


def iso(secs_ago):
    return time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(NOW - secs_ago))


class TtdTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        patch = mock.patch.dict(os.environ, SCRUM_REGISTRY=str(self.tmp / "projects.json"), SCRUM_TTD=str(self.tmp / "ttd.json"))
        patch.start()
        self.addCleanup(patch.stop)

    def project(self, name, jobs, backlog):
        repo = self.tmp / name
        (repo / "scrum").mkdir(parents=True)
        (repo / "scrum" / "board.json").write_text(json.dumps({"jobs": [{"id": i, "stage": s, "updatedAt": iso(a)} for i, s, a in jobs]}))
        (repo / "scrum" / "backlog.md").write_text("# Backlog\n" + "\n".join(backlog) + "\n")
        board.cmd_register(str(repo))
        return repo / "scrum"

    def test_rate_counts_only_done_jobs_inside_seven_days(self):
        self.project("a", [("101-a", "done", 3600), ("102-b", "done", 8 * 86400), ("103-c", "build", 60), ("104-d", "done", 86400)],
                     ["- [x] [5] fresh → 101-a", "- [x] [8] too old → 102-b", "- [x] [13] in flight → 103-c", "- [x] unpointed → 104-d", "- [ ] [3] open"])
        self.project("b", [("109-z", "done", 2 * 86400)], ["- [x] [21] other project → 109-z"])
        out = board.ttd_rate(NOW)
        self.assertEqual(out, {"pts_per_hour": 0.15, "done_items": 3, "done_points": 26, "days": 7, "at": NOW})
        self.assertEqual(json.loads((self.tmp / "ttd.json").read_text()), out)

    def test_left_skips_setup_done_and_aborted_and_counts_in_flight(self):
        root = self.project("a", [("101-a", "build", 5), ("102-b", "done", 5), ("103-c", "aborted", 5)],
                            ["- [ ] [5] open", "- [ ] unpointed open", "- [ ] [8] needs me {setup: log in}", "- [x] [13] flying → 101-a",
                             "- [x] [3] finished → 102-b", "- [x] [2] aborted → 103-c"])
        jobs = board.read_board(root)["jobs"]
        self.assertEqual(board.ttd_left(root, jobs), (3, 18, 1))

    def test_status_prices_unpointed_at_the_average(self):
        (self.tmp / "ttd.json").write_text(json.dumps({"pts_per_hour": 2.0, "done_items": 4, "done_points": 12, "days": 7, "at": NOW}))
        with mock.patch.dict(serve.TTD_LEFT, at=NOW, value={"a": (3, 10, 2), "b": (1, 4, 0)}):
            self.assertEqual(serve.ttd_status(), {"hours": 10.0, "items": 4, "points": 20.0, "pts_per_hour": 2.0, "at": NOW})
        with mock.patch.dict(serve.TTD_LEFT, at=NOW, value={}):
            self.assertEqual(serve.ttd_status()["hours"], 0.0)

    def test_status_without_rate_or_left(self):
        (self.tmp / "ttd.json").write_text(json.dumps({"pts_per_hour": 0, "done_items": 0, "done_points": 0, "days": 7, "at": NOW}))
        with mock.patch.dict(serve.TTD_LEFT, at=NOW, value={"a": (1, 5, 0)}):
            self.assertIsNone(serve.ttd_status()["hours"])
        with mock.patch.dict(serve.TTD_LEFT, at=NOW, value={}):
            self.assertEqual(serve.ttd_status()["hours"], 0)
        with mock.patch.dict(serve.TTD_LEFT, at=None, value={}):
            self.assertIsNone(serve.ttd_status()["items"])

    def test_missing_file_is_written_once(self):
        self.assertFalse((self.tmp / "ttd.json").exists())
        with mock.patch.dict(serve.TTD_LEFT, at=None, value={}):
            serve.ttd_status()
        self.assertTrue((self.tmp / "ttd.json").exists())

    def test_digest_start_refreshes_the_rate_and_survives_an_error(self):
        root = self.project("a", [("101-a", "done", 60)], ["- [x] [7] shipped → 101-a"])
        (root / "board.json").write_text(json.dumps({"jobs": [{"id": "101-a", "stage": "done", "updatedAt": board.now()}]}))
        board.cmd_digest_start(root)
        self.assertEqual(json.loads((self.tmp / "ttd.json").read_text())["done_points"], 7)
        with mock.patch.object(board, "ttd_rate", side_effect=OSError("disk")):
            board.cmd_digest_start(root)  # logged, never raised

    def test_meter_renders_ttd_after_the_shop_groups(self):
        node = shutil.which("node")
        if not node:
            raise unittest.SkipTest("node not on PATH")
        text = DASHBOARD.read_text()
        fn = lambda n: text[text.index(f"function {n}("):text.index("\n}\n", text.index(f"function {n}(")) + 2]
        line = lambda s: text[text.index(s):text.index("\n", text.index(s))]
        ago = text[text.index("const ago = "):text.index("\n};\n", text.index("const ago = ")) + 3]
        script = (f"Date.now = () => {NOW} * 1000;\nconst $ = () => globalThis.el;\nglobalThis.el = {{hidden: false, innerHTML: ''}};\n"
                  "const document = {activeElement: null};\nconst COOL_HINT = 'hint';\n" + line("const coolPending = ") + "\n" + line("const rwsPending = ") + "\n" + line("let machineLast = ") + "\n"
                  + line("const shopNoteOpen = ") + "\n" + line("const esc = ") + f"\n{ago}\n"
                  + "".join(fn(f) + "\n" for f in ("machineLevel", "usagePart", "coolState", "coolLine", "restartLine", "renderMachine"))
                  + "const s = {min_free_ram_pct: 20, max_swap_pct: 25, min_free_disk_gb: 10, max_cpu_busy_pct: 90, max_cpu_load_pct: 150, cpu_cores: 8,"
                  " free_ram_pct: 50, swap_pct: 1, free_disk_gb: 100, verdict: null, shop: [{name: 'shopmac', free_ram_pct: 40, cpu_load_pct: 10, cpu_cores: 4, at: " + str(NOW) + "}]};\n"
                  "const out = [{hours: 23.2, items: 46, points: 180, pts_per_hour: 7.8, at: " + str(NOW - 3600) + "}, {hours: 60, items: 9, points: 9, pts_per_hour: 1, at: " + str(NOW) + "},\n"
                  "  {hours: null, items: 3, points: 3, pts_per_hour: 0, at: null}, {hours: 0, items: 0, points: 0, pts_per_hour: 1, at: null}, undefined]\n"
                  "  .map(t => { renderMachine({...s, ttd: t}); return el.innerHTML; });\nconsole.log(JSON.stringify(out));")
        out = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True, env={**os.environ, "TZ": "UTC"}).stdout)
        first = out[0]
        self.assertGreater(first.index('<span class="ttl">TTD</span>'), first.index('<span class="ttl">Shop Mac</span>'))
        self.assertIn('>23 h · Wed 9 AM</span>', first)  # 10:00 + 23.2 h = Wed 9:12, rounded to Wed 9 AM
        self.assertIn("Time til done: about 23 h until scrum runs out of work · 46 items, 180 points left · 7.8 points/h over the last 7 days (updated by the digest 1h ago)", first)
        self.assertIn(">2.5 d · Thu 10 PM</span>", out[1])
        self.assertIn(">—</span>", out[2][out[2].index("TTD"):])
        self.assertIn(">0</span>", out[3][out[3].index("TTD"):])
        self.assertNotIn("TTD", out[4])

    def test_hint_names_the_ttd_group(self):
        text = DASHBOARD.read_text()
        hint = text[text.index('<span id="machine"'):text.index(">", text.index('<span id="machine"'))]
        self.assertIn("TTD is the last group of row 1", hint)


if __name__ == "__main__":
    unittest.main()
