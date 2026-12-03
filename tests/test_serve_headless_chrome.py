"""Job 1831: a leaked headless Google Chrome.app (ppid 1, over an hour old) is stopped by idle_cleanup."""
import json, os, shutil, signal, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "trevskills-scrum"))
os.environ["SCRUM_IDLE_CLEANUP"] = "0"
import serve  # noqa: E402

APP = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
HELPER = ("/Applications/Google Chrome.app/Contents/Frameworks/Google Chrome Framework.framework/Versions/1/Helpers/"
          "Google Chrome Helper.app/Contents/MacOS/Google Chrome Helper --type=renderer --headless")
SHELL = "/Users/t/Library/Caches/ms-playwright/chromium_headless_shell-1200/chrome-headless-shell-mac-arm64/chrome-headless-shell"


class HeadlessChromeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.pulse = Path(self.tmp) / "pulse.log"
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def sweep(self, procs, times):
        """stop_headless_chrome(procs) with os.kill, proc_times and board.pulse_path mocked: (returned pids, kill
        calls, proc_times calls)."""
        kills, asked = [], []

        def fake_times(pids):
            asked.append(list(pids))
            return {p: t for p, t in times.items() if p in pids}
        with mock.patch.object(serve.os, "kill", side_effect=lambda p, s: kills.append((p, s))), \
                mock.patch.object(serve, "proc_times", side_effect=fake_times), \
                mock.patch.object(serve.board, "pulse_path", return_value=self.pulse):
            got = serve.stop_headless_chrome(procs)
        return got, kills, asked

    def test_kills_old_orphan_headless_chrome(self):
        procs = [(501, 1, f"{APP} --headless --user-data-dir=/tmp/h1/ud1440 --remote-debugging-port=9333"),
                 (502, 1, f"{APP} --headless=new --screenshot=/tmp/x.png about:blank"),
                 (503, 1, f"{APP} --user-data-dir=/Users/t/somewhere --headless")]
        got, kills, asked = self.sweep(procs, {501: (61.0, 3.5), 502: (600.0, 0.2), 503: (60.5, 0.0)})
        self.assertEqual(got, [501, 502, 503])
        self.assertEqual(kills, [(501, signal.SIGTERM), (502, signal.SIGTERM), (503, signal.SIGTERM)])
        self.assertEqual(asked, [[501, 502, 503]])

    def test_vanished_pid_and_self_skipped(self):
        me = os.getpid()
        procs = [(601, 1, f"{APP} --headless"), (602, 1, f"{APP} --headless"), (me, 1, f"{APP} --headless")]

        def kill(p, s):
            if p == 601:
                raise ProcessLookupError(p)
            kills.append(p)
        kills = []
        with mock.patch.object(serve.os, "kill", side_effect=kill), \
                mock.patch.object(serve, "proc_times", return_value={601: (90.0, 1.0), 602: (90.0, 1.0), me: (90.0, 1.0)}), \
                mock.patch.object(serve.board, "pulse_path", return_value=self.pulse):
            got = serve.stop_headless_chrome(procs)
        self.assertEqual(got, [602])
        self.assertEqual(kills, [602])
        self.assertEqual(len(self.pulse.read_text().splitlines()), 1)

    def test_spares_real_chrome_young_and_parented(self):
        procs = [(701, 1, APP),  # Trevor's own Chrome
                 (702, 1, f"{APP} --restore-last-session"),
                 (703, 1, f"{APP} --headless-foo /tmp/headless/x"),  # not a whole --headless argument
                 (704, 4242, f"{APP} --headless --user-data-dir=/tmp/h1/ud"),  # a live driver script still owns it
                 (705, 1, f"{APP} --headless"),  # 59 minutes old
                 (706, 1, HELPER),
                 (707, 1, f"{SHELL} --headless --user-data-dir=/tmp/h1/ud"),
                 (708, 1, "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome2 --headless"),
                 (709, 1, f"{APP} --headless")]  # proc_times does not list it
        times = {701: (600.0, 9.0), 702: (600.0, 9.0), 703: (600.0, 1.0), 704: (600.0, 1.0), 705: (59.0, 1.0),
                 706: (600.0, 1.0), 707: (600.0, 1.0), 708: (600.0, 1.0)}
        got, kills, asked = self.sweep(procs, times)
        self.assertEqual(got, [])
        self.assertEqual(kills, [])
        self.assertEqual(asked, [[705, 709]])
        self.assertFalse(self.pulse.exists())
        got, kills, asked = self.sweep([(705, 1, f"{APP} --headless")], {})  # ps failed
        self.assertEqual((got, kills), ([], []))
        got, kills, asked = self.sweep([(701, 1, APP), (706, 1, HELPER)], times)  # no candidate: no ps call
        self.assertEqual((got, kills, asked), ([], [], []))
        got, kills, asked = self.sweep([(705, 1, f"{APP} --headless")], {705: (60.0, 1.0)})  # strictly over 60
        self.assertEqual((got, kills), ([], []))

    def test_one_pulse_line_per_kill(self):
        procs = [(801, 1, f"{APP} --headless --user-data-dir=/tmp/h1/ud390"), (802, 1, f"{APP} --headless")]
        with mock.patch.object(serve.time, "time", return_value=1700000000.5):
            got, _, _ = self.sweep(procs, {801: (75.5, 2.25), 802: (120.0, 0.0)})
        self.assertEqual(got, [801, 802])
        lines = [json.loads(l) for l in self.pulse.read_text().splitlines()]
        self.assertEqual(lines, [
            {"t": 1700000000, "orphan_killed": 801, "job": None, "headless_chrome": True, "cpu_min": 2.25, "age_min": 75.5},
            {"t": 1700000000, "orphan_killed": 802, "job": None, "headless_chrome": True, "cpu_min": 0.0, "age_min": 120.0}])

    def idle(self, busy, procs, chrome, env="1", orphans=()):
        """idle_cleanup(busy) with one project, processes() returning procs and stop_headless_chrome returning chrome:
        (processes() call count, stop_orphans' procs args, stop_headless_chrome's procs args, log_process calls)."""
        repo = Path(self.tmp) / "p"
        (repo / "scrum").mkdir(parents=True, exist_ok=True)
        (repo / "scrum" / "board.json").write_text(json.dumps({"jobs": []}))
        orph_args, chrome_args, logged = [], [], []
        with mock.patch.dict(os.environ, SCRUM_IDLE_CLEANUP=env), \
                mock.patch.object(serve.board, "projects", return_value={"p": repo}), \
                mock.patch.object(serve, "live_ids", return_value=set()), \
                mock.patch.object(serve, "listeners", return_value=[]), \
                mock.patch.object(serve, "processes", return_value=procs) as ps, \
                mock.patch.object(serve, "stop_dev_servers", return_value=[]), \
                mock.patch.object(serve, "stop_orphans",
                                  side_effect=lambda i, j, p, b=None: orph_args.append(p) or list(orphans)), \
                mock.patch.object(serve, "stop_headless_chrome", side_effect=lambda p: chrome_args.append(p) or chrome), \
                mock.patch.object(serve, "docker_tick", return_value=False), \
                mock.patch.object(serve, "shop_cleanup", return_value={}), \
                mock.patch.object(serve.board, "log_process", side_effect=lambda *a, **k: logged.append((a, k))):
            serve.idle_cleanup(busy)
        return ps.call_count, orph_args, chrome_args, logged

    def test_idle_cleanup_runs_chrome_sweep(self):
        procs = [(901, 1, f"{APP} --headless")]
        calls, orph, chrome, logged = self.idle({"p": False}, procs, [901])
        self.assertEqual(calls, 1)
        self.assertEqual(orph, [procs])
        self.assertEqual(chrome, [procs])
        self.assertEqual(logged, [(("Idle cleanup", "cleaned"),
                                   {"dev_servers": 0, "orphans": 0, "docker": False, "headless_chrome": 1})])
        # no project idle (busy): the Chrome sweep still runs, once, on the one processes() list
        calls, orph, chrome, logged = self.idle({"p": True}, procs, [901])
        self.assertEqual((calls, chrome), (1, [procs]))
        self.assertEqual(logged[0][1]["headless_chrome"], 1)
        # a pass with nothing killed adds no headless_chrome key
        calls, orph, chrome, logged = self.idle({"p": False}, procs, [], orphans=[5])
        self.assertEqual(logged, [(("Idle cleanup", "cleaned"), {"dev_servers": 0, "orphans": 1, "docker": False})])
        calls, orph, chrome, logged = self.idle({"p": False}, procs, [])
        self.assertEqual(logged, [])
        # turned off: nothing runs
        calls, orph, chrome, logged = self.idle({"p": False}, procs, [901], env="0")
        self.assertEqual((calls, orph, chrome, logged), (0, [], [], []))

    def test_listed_under_idle_cleanup_process(self):
        entry = next(e for e in serve.board.PROCESSES if e[0] == "Idle cleanup")
        self.assertIn("stop_headless_chrome", entry[1])


if __name__ == "__main__":
    unittest.main()
