import io, json, os, subprocess, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "trevskills-scrum"))
os.environ["SCRUM_IDLE_CLEANUP"] = "0"
import serve  # noqa: E402
import shop  # noqa: E402

W = lambda a: shop.Worker(a, 2, ("owa",))
JOBS = {"p": [{"id": "1894-x", "stage": "done"}, {"id": "1900-y", "stage": "aborted"}, {"id": "1950-z", "stage": "build"}]}


def ok(out="0 0\n"):
    return subprocess.CompletedProcess([], 0, out, "")


def load_namespace(nums, ids):
    ns = {"__name__": "scrum_cleanup_test", "NUMS": nums, "IDS": ids}
    exec(serve.SHOP_CLEANUP_SCRIPT, ns)
    return ns


def load_script(nums, ids):
    return load_namespace(nums, ids)["main"]


def fake_kill(sent, survivors=()):
    """os.kill over fake pids: records each signal; signal 0 says gone for every pid not in survivors."""
    def kill(pid, sig):
        if sig:
            sent.append((pid, sig))
        elif pid not in survivors:
            raise ProcessLookupError(pid)
    return kill


class ShopCleanup(unittest.TestCase):
    def setUp(self):
        serve.SHOP_CLEANUP_AT.clear()

    def test_one_call_per_worker_finished_numbers_only(self):
        with mock.patch.object(serve.shop, "workers", return_value=[W("a"), W("b")]), \
                mock.patch.object(serve.board, "cooling_down", return_value=False), \
                mock.patch.object(serve.shop, "run", return_value=ok("2 3\n")) as run:
            got = serve.shop_cleanup(JOBS)
        self.assertEqual(got, {"a": (2, 3, []), "b": (2, 3, [])})
        self.assertEqual([c.kwargs["alias"] for c in run.call_args_list], ["a", "b"])
        script = run.call_args_list[0].kwargs["input"]
        self.assertIn("NUMS = ['1894', '1900']", script)
        self.assertNotIn("1950", script)

    def test_number_shared_with_running_job_excluded(self):
        jobs = {"p": [{"id": "7-a", "stage": "done"}], "q": [{"id": "7-b", "stage": "build"}]}
        with mock.patch.object(serve.shop, "workers", return_value=[W("a")]), mock.patch.object(serve.shop, "run") as run:
            self.assertEqual(serve.shop_cleanup(jobs), {})
        run.assert_not_called()

    def test_no_finished_jobs_no_call(self):
        with mock.patch.object(serve.shop, "workers", return_value=[W("a")]), mock.patch.object(serve.shop, "run") as run:
            serve.shop_cleanup({"p": [{"id": "5-a", "stage": "build"}]})
            serve.shop_cleanup({"p": []})
            serve.shop_cleanup({})
        run.assert_not_called()

    def test_down_worker_skipped_next_still_runs(self):
        bad = [subprocess.CompletedProcess([], c, "", "down") for c in (255, 124, 127)]
        with mock.patch.object(serve.shop, "workers", return_value=[W("a"), W("b"), W("c"), W("d")]), \
                mock.patch.object(serve.board, "cooling_down", return_value=False), \
                mock.patch.object(serve.shop, "run", side_effect=[*bad, ok("1 0")]) as run, \
                mock.patch("sys.stderr", new=io.StringIO()) as err:
            got = serve.shop_cleanup(JOBS)
        self.assertEqual(got, {"d": (1, 0, [])})
        self.assertEqual(run.call_count, 4)
        self.assertEqual(err.getvalue().count("watchdog:"), 3)

    def test_cleanup_throttled_per_worker(self):
        with mock.patch.object(serve.shop, "workers", return_value=[W("a")]), \
                mock.patch.object(serve.board, "cooling_down", return_value=False), \
                mock.patch.object(serve.shop, "run", return_value=ok()) as run, \
                mock.patch.object(serve.time, "time", side_effect=[1000, 1599, 1601]):
            serve.shop_cleanup(JOBS)
            serve.shop_cleanup(JOBS)
            self.assertEqual(run.call_count, 1)
            serve.shop_cleanup(JOBS)
            self.assertEqual(run.call_count, 2)

    def test_cleanup_off_skips_shop(self):
        with mock.patch.dict(os.environ, SCRUM_IDLE_CLEANUP="0"), \
                mock.patch.object(serve.shop, "workers", return_value=[W("a")]), \
                mock.patch.object(serve.shop, "run") as run:
            serve.idle_cleanup({})
        run.assert_not_called()

    def idle(self, result):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "scrum").mkdir()
        (tmp / "scrum" / "board.json").write_text(json.dumps({"jobs": JOBS["p"]}))
        with mock.patch.dict(os.environ, SCRUM_IDLE_CLEANUP="1"), \
                mock.patch.object(serve.board, "projects", return_value={"p": tmp}), \
                mock.patch.object(serve, "live_ids", return_value=set()), \
                mock.patch.object(serve, "listeners", return_value=[]), \
                mock.patch.object(serve, "processes", return_value=[]), \
                mock.patch.object(serve, "docker_tick", return_value=False), \
                mock.patch.object(serve, "shop_cleanup", return_value=result):
            out = []
            with mock.patch.object(serve.board, "log_process", side_effect=lambda *a, **k: out.append((a, k))):
                serve.idle_cleanup({"p": False})
        return out

    def test_idle_cleanup_logs_shop_counts(self):
        self.assertEqual(self.idle({"a": (2, 1, []), "b": (1, 0, [])}),
                         [(("Idle cleanup", "cleaned"), {"dev_servers": 0, "orphans": 0, "docker": False,
                                                         "shop_procs": 3, "shop_files": 1})])
        self.assertEqual(self.idle({"a": (0, 0, [])}), [])

    def test_script_matches_only_finished_job_paths(self):
        main = load_script(["1894"], ["1894-x"])
        me = os.getpid()
        procs = [(10, 1, "node /private/tmp/scrum1894-explore/explore.mjs"), (11, 1, "zsh"),
                 (12, 1, "node /private/tmp/scrum18-explore/a.mjs"), (13, 1, "node /private/tmp/scrum1950-a/x"),
                 (14, 1, "git -C /r/.claude/worktrees/scrum-1894-x status"),
                 (15, 1, "git -C /r/.claude/worktrees/scrum-1894-xy status"),
                 (16, 1, "tail /tmp/scrum1894-log"), (me, 1, "python3 /private/tmp/scrum1894-self")]
        cwds = {11: "/private/tmp/scrum1894-explore", 12: "/private/tmp/scrum1894x"}
        killed = []
        got = main(["1894"], ["1894-x"], procs=procs, cwds=cwds, tmp=tempfile.mkdtemp(), kill=fake_kill(killed))
        self.assertEqual(sorted(killed), [(10, 15), (11, 15), (14, 15), (16, 15)])
        self.assertEqual(got, (4, 0, []))

    STUBBORN = [(10, 1, "/bin/bash /var/folders/x/stubborn-chrome --headless=new --token=hunter2"),
                (11, 1, "node /private/tmp/scrum1894-a/x.mjs")]
    STUBBORN_CWDS = {10: "/r/.claude/worktrees/scrum-1894-x/skills"}

    def run_stubborn(self, sent, waits):
        return load_script(["1894"], ["1894-x"])(
            ["1894"], ["1894-x"], procs=self.STUBBORN, cwds=self.STUBBORN_CWDS, tmp=tempfile.mkdtemp(),
            kill=fake_kill(sent, survivors={10}), sleep=waits.append, ps=lambda: self.STUBBORN)

    def test_script_process_surviving_sigterm_is_not_counted_stopped(self):
        sent, waits = [], []
        stopped, removed, _ = self.run_stubborn(sent, waits)
        self.assertEqual(sent, [(10, 15), (11, 15), (10, 9)])
        self.assertEqual((stopped, removed), (1, 0))  # it outlived SIGKILL too
        self.assertEqual(sum(waits), 10.0)  # a few seconds to end after each signal

    def test_script_survivor_gets_sigkill_and_is_counted_stopped(self):
        sent, up = [], {11}

        def kill(pid, sig):
            if sig:
                sent.append((pid, sig))
                if sig == 9:
                    up.discard(pid)
            elif pid not in up:
                raise ProcessLookupError(pid)

        got = load_script(["1894"], [])(["1894"], [], procs=self.STUBBORN[1:], cwds={}, tmp=tempfile.mkdtemp(),
                                        kill=kill, sleep=lambda s: None, ps=lambda: self.STUBBORN[1:])
        self.assertEqual(sent, [(11, 15), (11, 9)])
        self.assertEqual(got, (1, 0, []))

    def test_script_pid_now_running_another_command_is_left_alone(self):
        sent = []
        got = load_script(["1894"], [])(["1894"], [], procs=self.STUBBORN[1:], cwds={}, tmp=tempfile.mkdtemp(),
                                        kill=fake_kill(sent, survivors={11}), sleep=lambda s: None,
                                        ps=lambda: [(11, 1, "vim notes")])
        self.assertEqual(sent, [(11, 15)])
        self.assertEqual(got, (1, 0, []))  # the process it signalled is gone

    def test_script_survivor_is_kept_but_not_killed_when_the_second_ps_fails(self):
        sent = []
        got = load_script(["1894"], [])(["1894"], [], procs=self.STUBBORN[1:], cwds={}, tmp=tempfile.mkdtemp(),
                                        kill=fake_kill(sent, survivors={11}), sleep=lambda s: None, ps=lambda: [])
        self.assertEqual(sent, [(11, 15)])  # its command was never confirmed again
        self.assertEqual(got, (0, 0, ["11 node x.mjs"]))

    def test_script_process_ending_during_the_wait_is_counted(self):
        left = [2]  # signal 0 succeeds twice, then the process is gone

        def kill(pid, sig):
            if not sig:
                if not left[0]:
                    raise ProcessLookupError(pid)
                left[0] -= 1

        got = load_script(["1894"], [])(["1894"], [], procs=self.STUBBORN[1:], cwds={}, tmp=tempfile.mkdtemp(),
                                        kill=kill, sleep=lambda s: None)
        self.assertEqual(got, (1, 0, []))

    def run_raising(self, errors):
        """main() over one matched process whose kill raises errors[signal]."""
        def kill(pid, sig):
            raise errors[sig](pid)

        return load_script(["1894"], [])(["1894"], [], procs=self.STUBBORN[1:], cwds={}, tmp=tempfile.mkdtemp(),
                                         kill=kill, sleep=lambda s: None, ps=lambda: self.STUBBORN[1:])

    def test_script_process_gone_before_sigterm_is_not_counted(self):
        self.assertEqual(self.run_raising({15: ProcessLookupError, 0: ProcessLookupError}), (0, 0, []))

    def test_script_process_refusing_the_signal_is_logged_as_running(self):
        self.assertEqual(self.run_raising({15: PermissionError, 9: PermissionError, 0: PermissionError}), (0, 0, ["11 node x.mjs"]))

    def test_surviving_command_is_logged_without_arguments(self):
        ns = load_namespace(["1894"], ["1894-x"])
        out = ns["report"](*self.run_stubborn([], []))
        with mock.patch.object(serve.shop, "workers", return_value=[W("a")]), \
                mock.patch.object(serve.board, "cooling_down", return_value=False), \
                mock.patch.object(serve.shop, "run", return_value=ok(out + "\n")):
            got = serve.shop_cleanup(JOBS)
        self.assertEqual(got, {"a": (1, 0, ["10 bash stubborn-chrome"])})
        self.assertEqual(self.idle(got), [(("Idle cleanup", "cleaned"), {
            "dev_servers": 0, "orphans": 0, "docker": False, "shop_procs": 1, "shop_files": 0,
            "shop_alive": ["a 10 bash stubborn-chrome"]})])

    def test_one_count_alone_is_still_logged(self):
        for procs, files in ((2, 0), (0, 3)):
            self.assertEqual(self.idle({"a": (procs, files, [])}), [(("Idle cleanup", "cleaned"), {
                "dev_servers": 0, "orphans": 0, "docker": False, "shop_procs": procs, "shop_files": files})])

    def test_survivor_alone_is_still_logged(self):
        self.assertEqual(self.idle({"a": (0, 0, ["10 bash stubborn-chrome"])}), [(("Idle cleanup", "cleaned"), {
            "dev_servers": 0, "orphans": 0, "docker": False, "shop_procs": 0, "shop_files": 0,
            "shop_alive": ["a 10 bash stubborn-chrome"]})])

    def test_short_command_keeps_no_secret(self):
        short = load_namespace([], [])["short_cmd"]
        self.assertEqual(short("curl https://user:pw@example.com/hook/abc123"), "curl")
        self.assertEqual(short("env API_KEY=sk-live-1 node a.js"), "env")
        self.assertEqual(short("sshpass -p hunter2 ssh host"), "sshpass")
        self.assertEqual(short("/usr/local/bin/node /w/server.js --key sk-live-1"), "node server.js")
        # one input per exclusion, each with a "/" and matching only that one
        self.assertEqual(short("env TOKEN=ab/cd node x.js"), "env")
        self.assertEqual(short("tool -k/ab/cd"), "tool")
        self.assertEqual(short("tool s3://bucket/key"), "tool")
        self.assertEqual(short("tool me@host:/p/secret"), "tool")
        self.assertEqual(short(""), "")

    def test_script_removes_only_old_finished_files(self):
        main = load_script(["1894"], [])
        tmp = Path(tempfile.mkdtemp())
        now = time.time()
        old, young = now - 2 * 86400, now - 3600
        for name, t in [("1894-old", old), ("scrum1894-old", old), ("1894-new", young), ("1950-old", old),
                        ("other", old), ("scrum1950-old", old)]:
            (tmp / name).write_text("x")
            os.utime(tmp / name, (t, t))
        (tmp / "1894-dir").mkdir()
        (tmp / "1894-dir" / "f").write_text("x")
        os.utime(tmp / "1894-dir", (old, old))
        target = Path(tempfile.mkdtemp())
        (target / "keep").write_text("x")
        (tmp / "scrum1894-link").symlink_to(target)
        os.utime(tmp / "scrum1894-link", (old, old), follow_symlinks=False)
        got = main(["1894"], [], procs=[], cwds={}, tmp=str(tmp), now=now)
        self.assertEqual(sorted(os.listdir(tmp)), ["1894-new", "1950-old", "other", "scrum1950-old"])
        self.assertEqual(got, (0, 4, []))
        self.assertTrue((target / "keep").exists())


if __name__ == "__main__":
    unittest.main()
