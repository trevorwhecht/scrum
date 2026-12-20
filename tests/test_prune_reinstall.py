"""Job 2552: prune_worktrees drops node_modules of parked jobs and of waiting jobs with no live session; a launch that
re-enters a job's worktree (resume, rework, approve, start) runs board.cmd_install first when node_modules is gone."""
import io, json, os, shutil, tempfile, threading, time, unittest
from pathlib import Path
from unittest import mock

import test_serve  # noqa: F401  its import-time env pins (SCRUM_IDLE_CLEANUP=0, SCRUM_PS, ...) apply first
import serve

board = serve.board


class PruneNodeModulesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(os.path.realpath(tmp.name)) / "app"

    def wt(self, name):
        return self.repo / ".claude" / "worktrees" / name

    def project_md(self, text):
        (self.repo / "scrum").mkdir(parents=True, exist_ok=True)
        (self.repo / "scrum" / "project.md").write_text(text)

    def parked_jobs(self, stage="needs-human"):
        names = ("a", "b")
        for name in names:
            for sub in ("node_modules/pkg", ".next/cache", "src"):
                (self.wt(name) / sub).mkdir(parents=True)
        return [{"id": f"{n}-job", "stage": stage, "worktree": str(self.wt(n))} for n in names]

    def prune(self, jobs):
        serve.prune_worktrees(self.repo, jobs, "app", alive=lambda: (lambda job: False))

    def test_prune_keeps_non_npm_node_modules(self):
        for install in ("- Install: pnpm install\n", "- Install: yarn\n", "- Install:\n", "- Stack: x\n"):
            with self.subTest(install=install):
                self.project_md(install)
                jobs = self.parked_jobs("waiting") if "yarn" in install else self.parked_jobs()
                self.prune(jobs)
                for name in ("a", "b"):
                    self.assertTrue((self.wt(name) / "node_modules/pkg").is_dir(), name)
                    self.assertFalse((self.wt(name) / ".next").exists(), name)
                    self.assertTrue((self.wt(name) / "src").is_dir(), name)
                shutil.rmtree(self.repo / ".claude")

    def test_prune_non_npm_done_job_still_pruned(self):
        self.project_md("- Install: pnpm install\n")
        jobs = self.parked_jobs("done")
        jobs[1]["stage"] = "aborted"
        self.prune(jobs)
        for name in ("a", "b"):
            self.assertFalse((self.wt(name) / "node_modules").exists(), name)
            self.assertFalse((self.wt(name) / ".next").exists(), name)

    def test_prune_missing_project_md_keeps_modules(self):
        jobs = self.parked_jobs()
        self.prune(jobs)
        self.assertTrue((self.wt("a") / "node_modules/pkg").is_dir())
        (self.repo / "scrum").mkdir()
        (self.repo / "scrum" / "project.md").mkdir()  # unreadable: a directory
        self.prune(jobs)
        self.assertTrue((self.wt("a") / "node_modules/pkg").is_dir())

    def test_waiting_and_parked_lose_node_modules_live_keeps(self):
        self.project_md("- Install: npm ci\n")
        names = ("waiting", "stalled", "human", "paused", "waitlive", "waitrun", "build")
        for name in names:
            for sub in ("node_modules/pkg", ".next/cache", "src"):
                (self.wt(name) / sub).mkdir(parents=True)
        jobs = [{"id": "1-waiting", "stage": "waiting", "worktree": str(self.wt("waiting"))},
                {"id": "2-stalled", "stage": "check", "stalled": True, "worktree": str(self.wt("stalled"))},
                {"id": "3-human", "stage": "needs-human", "worktree": str(self.wt("human"))},
                {"id": "4-paused", "stage": "build", "paused": True, "worktree": str(self.wt("paused"))},
                {"id": "5-waitlive", "stage": "waiting", "worktree": str(self.wt("waitlive"))},
                {"id": "6-waitrun", "stage": "waiting", "worktree": str(self.wt("waitrun"))},
                {"id": "7-build", "stage": "build", "worktree": str(self.wt("build"))}]
        with mock.patch.object(serve, "running", side_effect=lambda p, j: (p, j) == ("app", "6-waitrun")):
            serve.prune_worktrees(self.repo, jobs, "app", alive=lambda: (lambda job: job["id"] == "5-waitlive"))
        for name in ("waiting", "stalled", "human", "paused"):
            self.assertFalse((self.wt(name) / "node_modules").exists(), name)
            self.assertFalse((self.wt(name) / ".next").exists(), name)
            self.assertTrue((self.wt(name) / "src").is_dir(), name)
        for name in ("waitlive", "waitrun", "build"):
            self.assertTrue((self.wt(name) / "node_modules/pkg").is_dir(), name)
            self.assertTrue((self.wt(name) / ".next/cache").is_dir(), name)


    def test_launch_between_check_and_lock_keeps_node_modules(self):
        """Job 2710: a launch that starts and finishes after the first look but before REINSTALL_LOCK is taken
        (REINSTALLING already cleared) is a live session when prune re-reads running inside the lock."""
        self.project_md("- Install: npm ci\n")
        jobs = self.parked_jobs()
        state = {"live": False}

        def alive_fn():
            return lambda job: state["live"]

        orig = serve.REINSTALL_LOCK

        class Lock:
            def __enter__(self_):
                state["live"] = True  # the launch ran while prune waited for the lock
                return orig.__enter__()

            def __exit__(self_, *a):
                return orig.__exit__(*a)

        with mock.patch.object(serve, "REINSTALL_LOCK", Lock()):
            serve.prune_worktrees(self.repo, jobs, "app", alive=alive_fn)
        for name in ("a", "b"):
            self.assertTrue((self.wt(name) / "node_modules/pkg").is_dir(), name)


class ReinstallOnLaunchTest(unittest.TestCase):
    @staticmethod
    def settle():
        """Wait up to 30 s for LAUNCH_LOCK and REINSTALLING to clear: a daemon thread from another test may still
        hold them under load. The caller asserts the state afterwards."""
        deadline = time.monotonic() + 30
        while (serve.LAUNCH_LOCK.locked() or serve.REINSTALLING) and time.monotonic() < deadline:
            time.sleep(0.05)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(os.path.realpath(tmp.name))
        self.root = self.repo / "scrum"
        self.root.mkdir()
        (self.root / "project.md").write_text("- Install: npm ci\n")
        self.wt = self.repo / ".claude" / "worktrees" / "scrum-x"
        (self.wt / "src").mkdir(parents=True)
        (self.wt / "package.json").write_text("{}\n")
        (self.wt / "package-lock.json").write_text("{}\n")
        self.order = []
        for p in (mock.patch.object(board, "ram_room", return_value=5),
                  mock.patch.object(board, "cpu_load_pct", return_value=0.0),
                  mock.patch.object(board, "caller_claude_pid", return_value=None),
                  mock.patch.object(serve, "net_down", return_value=False)):
            p.start()
            self.addCleanup(p.stop)

    def job(self, stage, worktree=None, **extra):
        job_id = board.cmd_new(self.root, "a job", started_by="serve")
        with board.locked_board(self.root) as b:  # not cmd_set: it never parks a job at needs-human
            board.find(b, job_id).update(stage=stage, worktree=str(worktree or self.wt), **extra)
        self.addCleanup(lambda: serve.RUNS.pop(f"repo/{job_id}", None))
        return job_id

    def install(self, rc=0):
        def run(root, target, home=None):
            self.order.append(("install", Path(root), Path(target)))
            if rc == 0:
                (Path(target) / "node_modules" / "dep").mkdir(parents=True)
            return rc
        return run

    def bspawn(self, root, job_id, action, *a, **kw):
        self.order.append(("spawn", action, (self.wt / "node_modules" / "dep").is_dir()))
        return mock.Mock(pid=1, account=None), f"runs/{job_id}-{action}.log"

    def launch(self, job_id, action, rc=0, manual=True):  # a click installs inline; reinstall_async covers the rest
        err = io.StringIO()
        with mock.patch.object(board, "cmd_install", side_effect=self.install(rc)), \
                mock.patch.object(board, "spawn", side_effect=self.bspawn), mock.patch("sys.stderr", new=err):
            out = serve.spawn("repo", self.root, job_id, action, f"/trevskills-scrum {action} {job_id}", manual=manual)
        return out, err.getvalue()

    def test_resume_reinstalls_before_session(self):
        for action, stage in (("resume", "check"), ("rework", "review"), ("approve", "review"), ("start", "waiting")):
            with self.subTest(action=action):
                self.order.clear()
                job_id = self.job(stage, stalled=True)
                out, _ = self.launch(job_id, action)
                self.assertEqual(out, f"runs/{job_id}-{action}.log")
                self.assertEqual(self.order, [("install", self.root, self.wt), ("spawn", action, True)])
                (self.wt / "node_modules" / "dep").rmdir()
                (self.wt / "node_modules").rmdir()

    def test_no_install_when_node_modules_there_or_not_npm(self):
        job_id = self.job("check")
        (self.wt / "node_modules" / "dep").mkdir(parents=True)
        self.launch(job_id, "resume")
        self.assertEqual(self.order, [("spawn", "resume", True)])
        (self.wt / "node_modules" / "dep").rmdir()
        (self.wt / "node_modules").rmdir()
        for install in ("none", "pnpm install", ""):
            with self.subTest(install=install):
                self.order.clear()
                (self.root / "project.md").write_text(f"- Install: {install}\n" if install else "- Stack: x\n")
                self.launch(job_id, "resume")
                self.assertEqual(self.order, [("spawn", "resume", False)])

    def test_no_install_outside_worktrees_or_when_queued(self):
        main = self.repo / "checkout"
        main.mkdir()
        (main / "package.json").write_text("{}\n")
        lil = self.job("build", worktree=main)
        self.launch(lil, "resume")
        self.assertEqual(self.order, [("spawn", "resume", False)])
        self.assertFalse((main / "node_modules").exists())
        self.order.clear()
        queued = self.job("check")
        with mock.patch.object(board, "ram_room", return_value=0):
            out, _ = self.launch(queued, "resume")
        self.assertIsNone(out)
        self.assertEqual(self.order, [("install", self.root, self.wt)], "job 2562: a queued launch installs once, before the lock")

    def test_failed_install_logs_and_still_starts(self):
        job_id = self.job("check")
        out, err = self.launch(job_id, "resume", rc=3)
        self.assertEqual(out, f"runs/{job_id}-resume.log")
        self.assertEqual(self.order, [("install", self.root, self.wt), ("spawn", "resume", False)])
        self.assertIn(f"reinstall: {self.wt}: install exited 3", err)

    def test_install_runs_outside_launch_lock_and_hold_spans_both(self):
        """Job 2562: the npm install never holds LAUNCH_LOCK (another launch can take it meanwhile), and REINSTALLING
        holds the worktree from the install through board.spawn."""
        job_id = self.job("check", stalled=True)
        seen = []
        install = self.install()

        def install_checked(root, target, home=None):
            seen.append(("install", serve.LAUNCH_LOCK.locked(), self.wt.resolve() in serve.REINSTALLING))
            return install(root, target, home)

        def spawn_checked(*a, **kw):
            seen.append(("spawn", serve.LAUNCH_LOCK.locked(), self.wt.resolve() in serve.REINSTALLING))
            return self.bspawn(*a, **kw)

        with mock.patch.object(board, "cmd_install", side_effect=install_checked), \
                mock.patch.object(board, "spawn", side_effect=spawn_checked), mock.patch("sys.stderr", new=io.StringIO()):
            serve.spawn("repo", self.root, job_id, "resume", f"/trevskills-scrum resume {job_id}", manual=True)
        self.assertEqual(seen, [("install", False, True), ("spawn", True, True)])
        self.settle()
        self.assertFalse(serve.LAUNCH_LOCK.locked())
        self.assertNotIn(self.wt.resolve(), serve.REINSTALLING)

    def test_two_launches_of_one_job_install_once_and_keep_hold_until_last(self):
        """Job 2562: a second concurrent launch waits for the first install, skips it, and the worktree stays held
        until both finish."""
        job_id = self.job("check", stalled=True)
        job = board.find(board.read_board(self.root), job_id)
        install = self.install()
        entered, release, calls = threading.Event(), threading.Event(), []

        def slow_install(root, target, home=None):
            calls.append(target)
            entered.set()
            self.assertTrue(release.wait(30))
            return install(root, target, home)

        def run():
            with serve.reinstalling(job):
                serve.reinstall_pruned(self.root, job)

        with mock.patch.object(board, "cmd_install", side_effect=slow_install):
            t1 = threading.Thread(target=run)
            t1.start()
            self.assertTrue(entered.wait(30))
            t2 = threading.Thread(target=run)
            t2.start()
            release.set()
            t1.join(30)
            t2.join(30)
        self.assertEqual(len(calls), 1)
        self.settle()
        self.assertNotIn(self.wt.resolve(), serve.REINSTALLING)

    def test_second_launch_waits_while_first_install_is_midway(self):
        """Job 2562: cmd_install creates node_modules before its postinstall finishes; a second launch must still wait."""
        job_id = self.job("check", stalled=True)
        job = board.find(board.read_board(self.root), job_id)
        entered, release, calls, done = threading.Event(), threading.Event(), [], threading.Event()

        def midway_install(root, target, home=None):
            calls.append(target)
            (Path(target) / "node_modules").mkdir()
            entered.set()
            self.assertTrue(release.wait(30))
            return 0

        def second():
            with serve.reinstalling(job):
                serve.reinstall_pruned(self.root, job)
            done.set()

        with mock.patch.object(board, "cmd_install", side_effect=midway_install):
            t1 = threading.Thread(target=lambda: serve.reinstall_pruned(self.root, job))
            t1.start()
            self.assertTrue(entered.wait(30))
            t2 = threading.Thread(target=second)
            t2.start()
            self.assertFalse(done.wait(1), "second launch returned while the first install was still running")
            release.set()
            t1.join(30)
            t2.join(30)
        self.assertTrue(done.is_set())
        self.assertEqual(len(calls), 1)

    def test_hold_survives_first_release(self):
        job = {"worktree": str(self.wt)}
        with serve.reinstalling(job):
            with serve.reinstalling(job):
                pass
            self.assertIn(self.wt.resolve(), serve.REINSTALLING)
        self.assertNotIn(self.wt.resolve(), serve.REINSTALLING)

    def test_raising_install_releases_hold_and_lock(self):
        """Job 2562: an install that raises leaves neither the REINSTALLING hold nor LAUNCH_LOCK held."""
        job_id = self.job("check", stalled=True)
        with mock.patch.object(board, "cmd_install", side_effect=RuntimeError("boom")), \
                mock.patch("sys.stderr", new=io.StringIO()):
            try:
                serve.spawn("repo", self.root, job_id, "resume", f"/trevskills-scrum resume {job_id}")
            except RuntimeError:
                pass
        # A daemon thread from another test may still hold the globals under load: wait for them with a deadline.
        self.settle()
        self.assertFalse(serve.LAUNCH_LOCK.locked())
        self.assertEqual(len(serve.REINSTALLING), 0)

    def prune_now(self, job_id):
        """prune_worktrees on its own thread, as prune_worktrees_bg runs it, joined within 30 s."""
        jobs = board.read_board(self.root)["jobs"]
        t = threading.Thread(target=serve.prune_worktrees,
                             args=(self.repo, jobs, "repo"), kwargs={"alive": lambda: (lambda job: False)})
        t.start()
        t.join(30)
        self.assertFalse(t.is_alive(), "prune finished")
        self.order.append(("pruned", job_id, (self.wt / "node_modules" / "dep").is_dir()))

    def test_prune_skips_worktree_under_reinstall(self):
        """Review round 1: the watchdog's prune thread runs while a resume clones node_modules and before the session
        starts; it must leave that worktree alone, then prune it again once the launch is over."""
        job_id = self.job("check", stalled=True)
        install = self.install()

        def install_then_prune(root, target, home=None):
            rc = install(root, target, home)
            self.prune_now(job_id)
            return rc

        def spawn_after_prune(*a, **kw):
            self.prune_now(job_id)
            return self.bspawn(*a, **kw)

        with mock.patch.object(board, "cmd_install", side_effect=install_then_prune), \
                mock.patch.object(board, "spawn", side_effect=spawn_after_prune), \
                mock.patch("sys.stderr", new=io.StringIO()):
            out = serve.spawn("repo", self.root, job_id, "resume", f"/trevskills-scrum resume {job_id}", manual=True)
        self.assertEqual(out, f"runs/{job_id}-resume.log")
        self.assertEqual(self.order, [("install", self.root, self.wt), ("pruned", job_id, True), ("pruned", job_id, True),
                                      ("spawn", "resume", True)])
        self.prune_now(job_id)  # the launch is over: the worktree is no longer held
        self.assertEqual(self.order[-1], ("pruned", job_id, False))

    def test_api_merge_approve_reinstalls(self):
        job_id = self.job("needs-human", reason=board.API_READY, pr=12)
        with mock.patch.object(board, "cmd_install", side_effect=self.install()), \
                mock.patch.object(board, "spawn", side_effect=self.bspawn), \
                mock.patch.object(board, "session_alive_fn", return_value=lambda j: False):
            serve.api_merge_tick("repo", self.root)
        self.assertEqual(self.order, [("install", self.root, self.wt), ("spawn", "approve", True)])
        self.assertTrue(json.loads((self.root / "board.json").read_text())["jobs"][0].get("apiMergeTried"), job_id)


if __name__ == "__main__":
    unittest.main()
