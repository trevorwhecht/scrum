"""Job 1791: serve.py memory_holders groups this Mac's memory by app (Chrome, claude chats, scrum sessions, Docker VM,
other) from one `top -l 1 -stats pid,mem,command` read, /api/machine sends the top 3 as "memory_holders" (cached, read
in the background at most every 30 s), and stuck_alert names them when it holds for RAM, swap or memory pressure."""
import os, subprocess, tempfile, unittest
from pathlib import Path
from unittest import mock

import test_serve  # noqa: F401  its import-time env pins (SCRUM_IDLE_CLEANUP=0, SCRUM_PS, ...) apply first
import serve

TOP = ("Processes: 612 total, 3 running, 609 sleeping, 3011 threads\n"
       "2026/12/02 21:03:00\n"
       "PhysMem: 15G used (2400M wired, 5000M compressor), 300M unused.\n"
       "\n"
       "PID    MEM    COMMAND\n"
       "812    4096M+ Google Chrome\n"
       "813    6G     Google Chrome He\n"
       "814    3829M- Google Chrome He\n"
       "900    1536M  claude\n"
       "901    3G     claude\n"
       "950    800M   claude\n"
       "951    512K   node\n"
       "960    2048M  com.apple.Virtua\n"
       "970    120M   WindowServer\n")
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
PROCS = [(812, 1, 1.0, CHROME),
         (813, 812, 1.0, "/Applications/Google Chrome.app/Contents/Frameworks/Google Chrome Framework.framework/Helpers/"
                         "Google Chrome Helper (Renderer).app/Contents/MacOS/Google Chrome Helper (Renderer) --type=renderer"),
         (900, 800, 1.0, "claude"),
         (901, 801, 1.0, "/Users/x/.local/bin/claude --resume abc"),
         (950, 1, 1.0, "/Users/x/.local/bin/claude -p --model sonnet build the thing"),
         (951, 1, 1.0, "node /opt/homebrew/bin/codex exec --json"),
         (960, 1, 1.0, "/System/Library/Frameworks/Virtualization.framework/Versions/A/XPCServices/"
                       "com.apple.Virtualization.VirtualMachine.xpc/Contents/MacOS/com.apple.Virtualization.VirtualMachine"),
         (970, 1, 1.0, "/System/Library/PrivateFrameworks/SkyLight.framework/Resources/WindowServer -daemon")]


def fake_run(out, code=0, calls=None):
    def run(argv, *a, **kw):
        if calls is not None:
            calls.append(argv)
        if isinstance(out, BaseException):
            raise out
        return subprocess.CompletedProcess(argv, code, stdout=out, stderr="")
    return run


class MemoryHoldersTest(unittest.TestCase):
    def holders(self, out, procs=PROCS, code=0):
        calls = []
        with mock.patch.object(serve.subprocess, "run", fake_run(out, code, calls)), \
                mock.patch.object(serve, "process_scan", return_value=procs):
            got = serve.memory_holders()
        return got, calls

    def test_groups_by_app_top_three_descending(self):
        got, calls = self.holders(TOP)
        self.assertEqual(got, [{"name": "Chrome", "gb": 13.7, "pids": [813, 812, 814],
                                "cmds": [PROCS[1][3], CHROME, "Google Chrome He"]},  # job 2211: 814 is no ps row: top's name
                               {"name": "claude chats", "gb": 4.5, "pids": [901, 900],
                                "cmds": ["/Users/x/.local/bin/claude --resume abc", "claude"]},
                               {"name": "Docker VM", "gb": 2.0}])
        self.assertEqual(calls, [["top", "-l", "1", "-stats", "pid,mem,command"]], "one top read")

    def test_headless_sessions_and_other(self):
        out = ("PID    MEM    COMMAND\n"
               "950    3G     claude\n"
               "951    1024M  node\n"
               "970    700M   WindowServer\n"
               "971    1.5G   python3\n")
        procs = PROCS + [(971, 1, 1.0, "python3 x.py")]
        self.assertEqual(self.holders(out, procs)[0], [{"name": "scrum sessions", "gb": 4.0},
                                                       {"name": "other", "gb": 2.2, "top": "python3 1.5 GB",
                                                        "pids": [971], "cmds": ["python3 x.py"]}])

    def test_children_of_a_scrum_session_count_as_scrum_sessions(self):
        out = ("PID    MEM    COMMAND\n"
               "950    1G     claude\n"
               "31     5G     node\n"
               "32     4G     node\n"
               "33     1G     next-server (v1\n"
               "40     3G     node\n"
               "41     2G     python3\n")
        procs = [(950, 1, 1.0, "claude -p --model sonnet build"), (30, 950, 1.0, "bash -c npx jest"),
                 (31, 30, 1.0, "node jest"), (32, 31, 1.0, "node jest-worker"), (33, 32, 1.0, "next-server (v15)"),
                 (40, 1, 1.0, "node other.js"), (41, 900, 1.0, "python3 z.py"),
                 (900, 901, 1.0, "claude --resume x"), (901, 900, 1.0, "loop")]
        self.assertEqual(self.holders(out, procs)[0],
                         [{"name": "scrum sessions", "gb": 11.0}, {"name": "other", "gb": 5.0, "top": "node 3.0 GB",
                                                                              "pids": [40], "cmds": ["node other.js"]}])

    def test_a_command_naming_a_scrum_worktree_and_its_children_count_as_scrum_sessions(self):
        out = ("PID    MEM    COMMAND\n"
               "70     3G     node\n"
               "71     6G     next-server (v1\n"
               "72     2G     node\n")
        procs = [(70, 1, 1.0, "node /Users/x/repo/.claude/worktrees/scrum-347-fix/node_modules/.bin/tsc --noEmit"),
                 (71, 73, 1.0, "next-server (v15)"),
                 (73, 1, 1.0, "node /Users/x/repo/.claude/worktrees/scrum-347-fix/node_modules/.bin/next dev"),
                 (72, 1, 1.0, "node /Users/x/repo/.claude/worktrees/feature-x/node_modules/.bin/tsc")]
        self.assertEqual(self.holders(out, procs)[0],
                         [{"name": "scrum sessions", "gb": 9.0}, {"name": "other", "gb": 2.0, "top": "node 2.0 GB",
                                                                    "pids": [72], "cmds": [procs[3][3]]}])

    def test_children_of_a_codex_session_count_and_ppid_cycles_end(self):
        out = "PID    MEM    COMMAND\n61     2G     node\n62     1G     node\n"
        procs = [(60, 1, 1.0, "node /opt/homebrew/bin/codex exec --json"), (61, 60, 1.0, "node t.js"),
                 (62, 63, 1.0, "node a"), (63, 62, 1.0, "node b")]
        self.assertEqual(self.holders(out, procs)[0], [{"name": "scrum sessions", "gb": 2.0},
                                                       {"name": "other", "gb": 1.0, "top": "node 1.0 GB",
                                                        "pids": [62], "cmds": ["node a"]}])

    def test_other_sums_by_program_and_names_the_largest(self):
        out = ("PID    MEM    COMMAND\n"
               "10     5G     node\n"
               "11     4G     node\n"
               "12     6G     python3\n"
               "13     500M   WindowServer\n"
               "20     1G     Google Chrome He\n")
        procs = [(10, 1, 1.0, "node /a/server.js"), (11, 1, 1.0, "/usr/local/bin/node /b/x.js"),
                 (12, 1, 1.0, "python3 y.py"), (13, 1, 1.0, "/System/WindowServer -daemon")]
        got = self.holders(out, procs)[0]
        self.assertEqual(got[0], {"name": "other", "gb": 15.5, "top": "node 9.0 GB", "pids": [10, 11],
                                  "cmds": ["node /a/server.js", "/usr/local/bin/node /b/x.js"]})
        self.assertEqual(serve.holder_text(got[0]), "other 15.5 GB (node 9.0 GB)")
        self.assertNotIn("top", got[1])

    def test_other_pids_are_the_top_programs_largest_capped(self):
        rows = "".join(f"{100 + n}  {n + 1}00M  node\n" for n in range(12)) + "300    1G     python3\n"
        procs = [(100 + n, 1, 1.0, f"node /wt/job-{n}/next dev") for n in range(12)] + [(300, 1, 1.0, "python3 q.py")]
        got = self.holders("PID    MEM    COMMAND\n" + rows, procs)[0][0]
        self.assertEqual(got["top"], "node 7.6 GB")
        self.assertEqual(got["pids"], [111, 110, 109, 108, 107, 106, 105, 104, 103, 102])
        self.assertEqual(got["cmds"][0], "node /wt/job-11/next dev")
        self.assertEqual(len(got["cmds"]), 10)

    def test_claude_chats_pids_are_its_largest_capped(self):
        rows = "".join(f"{200 + n}  {n + 1}00M  claude\n" for n in range(12)) + "300    1G     python3\n"
        procs = ([(200 + n, 1, 1.0, f"/Users/x/.local/bin/claude /trevskills-scrum lilguy {n}-job") for n in range(11)]
                 + [(211, 1, 1.0, "claude --resume mine"), (300, 1, 1.0, "python3 q.py")])
        got = self.holders("PID    MEM    COMMAND\n" + rows, procs)[0][0]
        self.assertEqual(got["name"], "claude chats")
        self.assertEqual(got["pids"], [211, 210, 209, 208, 207, 206, 205, 204, 203, 202])
        self.assertEqual(got["cmds"][:2], ["claude --resume mine", "/Users/x/.local/bin/claude /trevskills-scrum lilguy 10-job"])
        self.assertEqual(len(got["cmds"]), 10)
        self.assertEqual(serve.holder_text(got), "claude chats 7.6 GB")

    def test_chrome_pids_are_its_largest_capped(self):
        """Job 2211: the Chrome group names its largest MEMORY_HOLDER_PIDS processes and their full commands."""
        rows = "".join(f"{400 + n}  {n + 1}00M  Google Chrome He\n" for n in range(12)) + "300    1G     python3\n"
        procs = [(400 + n, 1, 1.0, f"/Applications/Google Chrome.app/x --user-data-dir=/tmp/pw-{n}") for n in range(12)] + [(300, 1, 1.0, "python3 q.py")]
        got = self.holders("PID    MEM    COMMAND\n" + rows, procs)[0][0]
        self.assertEqual(got["name"], "Chrome")
        self.assertEqual(got["pids"], [411, 410, 409, 408, 407, 406, 405, 404, 403, 402])
        self.assertEqual(got["cmds"][0], "/Applications/Google Chrome.app/x --user-data-dir=/tmp/pw-11")
        self.assertEqual(serve.holder_text(got), "Chrome 7.6 GB")

    def test_holder_text_without_top(self):
        self.assertEqual(serve.holder_text({"name": "Chrome", "gb": 13.9}), "Chrome 13.9 GB")

    def test_pid_missing_from_ps_uses_tops_command(self):
        procs = [(1, 0, 1.0, "launchd")]
        got, _ = self.holders("PID    MEM    COMMAND\n5000   2G     Google Chrome He\n6000   1G     claude\n", procs=procs)
        self.assertEqual(got, [{"name": "Chrome", "gb": 2.0, "pids": [5000], "cmds": ["Google Chrome He"]},
                               {"name": "claude chats", "gb": 1.0, "pids": [6000], "cmds": ["claude"]}])

    def test_failed_ps_scan_names_no_holder(self):
        self.assertEqual(self.holders(TOP, procs=[])[0], [])

    def test_other_row_ps_did_not_see_is_left_out_of_top_pids_and_cmds(self):
        out = ("PID    MEM    COMMAND\n"
               "10     9G     claude.exe\n"
               "11     2G     node\n"
               "12     1G     python3\n")
        procs = [(1, 0, 1.0, "launchd"), (11, 1, 1.0, "node /a/server.js"), (12, 1, 1.0, "python3 y.py")]
        got = self.holders(out, procs)[0]
        self.assertEqual(got[0]["gb"], 12.0)
        self.assertEqual(got[0]["top"], "node 2.0 GB")
        self.assertEqual(got[0]["pids"], [11])
        self.assertEqual(got[0]["cmds"], ["node /a/server.js"])

    def test_any_failure_is_empty(self):
        for out, code in ((OSError("no top"), 0), (subprocess.TimeoutExpired("top", 20), 0), (TOP, 1), ("", 0),
                          ("PID    MEM    COMMAND\nnot a row\n", 0)):
            with self.subTest(out=out, code=code):
                self.assertEqual(self.holders(out, code=code)[0], [])


class MemoryHoldersCacheTest(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(serve.MEMORY_HOLDERS, {"at": None, "busy": False, "value": []})
        p.start()
        self.addCleanup(p.stop)

    def test_machine_status_sends_the_cached_list(self):
        serve.MEMORY_HOLDERS.update(at=serve.time.monotonic(), value=[{"name": "Chrome", "gb": 13.9}])
        with mock.patch.object(serve, "memory_holders", side_effect=AssertionError("top on the poll")), \
                mock.patch.object(serve, "shop_stats", return_value=[]), \
                mock.patch.object(serve, "machine_history", return_value={}):
            self.assertEqual(serve.machine_status()["memory_holders"], [{"name": "Chrome", "gb": 13.9}])

    def test_background_refresh_at_most_every_30_s(self):
        reads, clock, started = [], [1000.0], []
        thread = lambda target, daemon: mock.Mock(start=lambda: started.append(target))
        with mock.patch.dict(os.environ, SCRUM_IDLE_CLEANUP="1"), \
                mock.patch.object(serve.threading, "Thread", side_effect=thread), \
                mock.patch.object(serve.time, "monotonic", side_effect=lambda: clock[0]), \
                mock.patch.object(serve, "memory_holders",
                                  side_effect=lambda: reads.append(1) or [{"name": "other", "gb": float(len(reads))}]):
            self.assertEqual(serve.memory_holders_cached(), [], "the first poll answers before top")
            started.pop()()
            self.assertEqual(serve.memory_holders_cached(), [{"name": "other", "gb": 1.0}])
            clock[0] = 1029.0
            self.assertEqual((serve.memory_holders_cached(), started), ([{"name": "other", "gb": 1.0}], []))
            clock[0] = 1030.0
            serve.memory_holders_cached()
            started.pop()()
            self.assertEqual(serve.memory_holders_cached(), [{"name": "other", "gb": 2.0}])
        self.assertEqual(len(reads), 2)

    def test_no_read_under_the_test_pin(self):
        with mock.patch.object(serve, "memory_holders", side_effect=AssertionError("top")):
            self.assertEqual(serve.memory_holders_cached(), [])


class StuckAlertMemoryTest(unittest.TestCase):
    """The stuck text adds `Memory: <top 3>.` for a memory reason only, on StuckAlertTest's fixture (its fake top answers);
    not a subclass, so StuckAlertTest's own tests do not run twice."""
    NOW, MEM, PS, HEAD = (test_serve.StuckAlertTest.NOW, test_serve.StuckAlertTest.MEM, test_serve.StuckAlertTest.PS,
                          test_serve.StuckAlertTest.HEAD)
    alert = test_serve.StuckAlertTest.alert
    UID = test_serve.StuckAlertTest.UID
    TOP3 = ("PID    MEM    COMMAND\n812    13.9G  Google Chrome\n900    4608M  claude\n"
            "960    2G     com.apple.Virtua\n970    1G     WindowServer\n")

    def setUp(self):
        test_serve.StuckAlertTest.setUp(self)
        p = mock.patch.dict(serve.MEMORY_HOLDERS, {"at": None, "busy": False, "value": []})
        p.start()
        self.addCleanup(p.stop)
        self.top_out = self.TOP3

    def test_memory_reasons_name_the_holders(self):
        for why in (self.MEM, "free RAM 14% (< 20%)", "swap used 50.2% of RAM (> 25%)"):
            with self.subTest(why=why):
                (self.base / "stuck-alert.json").unlink(missing_ok=True)
                self.alert(0, why=why)
                text = self.alert(150, why=why)
                self.assertTrue(text.startswith(self.HEAD + why + ". Memory: Chrome 13.9 GB, claude chats 4.5 GB, Docker VM 2.0 GB. "
                                                                  "Biggest by memory: "), text)

    def test_other_reasons_unchanged(self):
        why = "free disk 3.2 GB (< 10 GB)"
        self.alert(0, why=why)
        self.assertEqual(self.alert(150, why=why), self.HEAD + "free disk 3.2 GB (< 10 GB).")
        (self.base / "stuck-alert.json").unlink(missing_ok=True)
        why = "CPU load 450% of 8 cores (> 300%)"
        self.alert(0, why=why)
        self.assertNotIn("Memory:", self.alert(150, why=why))

    def test_fresh_cache_is_used(self):
        serve.MEMORY_HOLDERS.update(at=serve.time.monotonic(), value=[{"name": "other", "gb": 9.0}])
        self.alert(0)
        self.assertTrue(self.alert(150).startswith(self.HEAD + self.MEM + ". Memory: other 9.0 GB. Biggest by memory: "))

    def test_other_holder_names_its_largest_program(self):
        serve.MEMORY_HOLDERS.update(at=serve.time.monotonic(), value=[{"name": "other", "gb": 15.6, "top": "node 9.2 GB"}])
        self.alert(0)
        self.assertTrue(self.alert(150).startswith(self.HEAD + self.MEM + ". Memory: other 15.6 GB (node 9.2 GB). Biggest by memory: "))


class HolderLogTest(unittest.TestCase):
    """Job 2362: refresh_memory_holders appends each holder's pids and commands to memory-holders.log."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log = Path(self.tmp.name) / "memory-holders.log"
        for p in (mock.patch.dict(os.environ, {"SCRUM_MEMORY_HOLDERS_LOG": str(self.log)}),
                  mock.patch.dict(serve.MEMORY_HOLDERS, {"at": None, "busy": False, "value": []}),
                  mock.patch.dict(serve.HOLDER_LOGGED, clear=True)):
            p.start()
            self.addCleanup(p.stop)

    def refresh(self, value, now=None):
        with mock.patch.object(serve, "memory_holders", return_value=value):
            if now is None:
                serve.refresh_memory_holders()
            else:
                with mock.patch.object(serve.time, "time", return_value=now):
                    serve.refresh_memory_holders()

    def lines(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    OTHER = [{"name": "other", "gb": 3.0, "pids": [11], "cmds": ["node /x/foo.js"]}]

    def test_refresh_logs_holder_commands(self):
        self.refresh(self.OTHER, now=1_000_000)
        self.assertEqual(self.lines(), ["1970-01-12T13:46:40Z 11 node /x/foo.js"])

    def test_refresh_does_not_repeat_same_command(self):
        self.refresh(self.OTHER, now=1_000_000)
        self.refresh(self.OTHER, now=1_000_030)
        self.assertEqual(len(self.lines()), 1)
        self.refresh([{"name": "other", "pids": [11], "cmds": ["node /y.js"]}], now=1_000_060)
        self.assertEqual(self.lines()[-1], "1970-01-12T13:47:40Z 11 node /y.js")
        self.refresh([{"name": "other", "pids": [11], "cmds": ["node /y.js"]}], now=1_000_060 + 3601)
        self.assertEqual(len(self.lines()), 3)

    def test_refresh_prunes_stale_pids(self):
        self.refresh(self.OTHER, now=1_000_000)
        self.refresh([{"name": "other", "pids": [12], "cmds": ["node /z.js"]}], now=1_000_000 + 3601)
        self.assertEqual(list(serve.HOLDER_LOGGED), [12])

    def test_refresh_survives_log_failure(self):
        blocker = Path(self.tmp.name) / "file"
        blocker.write_text("x")
        with mock.patch.dict(os.environ, {"SCRUM_MEMORY_HOLDERS_LOG": str(blocker / "sub" / "m.log")}):
            self.refresh(self.OTHER)
        self.assertEqual(serve.MEMORY_HOLDERS["value"], self.OTHER)
        self.refresh([])
        self.assertEqual(serve.MEMORY_HOLDERS["value"], [])

    def test_log_trimmed(self):
        self.log.write_text("".join(f"1970-01-01T00:00:00Z 1 old{i}\n" for i in range(4000)))
        self.refresh(self.OTHER, now=1_000_000)  # 4001 lines
        self.assertEqual(len(self.lines()), 2000)
        self.assertEqual(self.lines()[-1], "1970-01-12T13:46:40Z 11 node /x/foo.js")
        self.assertEqual(self.lines()[0], "1970-01-01T00:00:00Z 1 old2001")


if __name__ == "__main__":
    unittest.main()
