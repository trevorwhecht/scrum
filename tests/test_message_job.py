"""Job 3109: messageManager task jobs ("message jobs") run past the usage holds, lean, and text Trevor when they can't."""
import json, os, signal, subprocess, tempfile, time, unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

import test_serve  # noqa: F401  pins the environment (no real ps, usage, registry, sound) before serve is imported
import serve

board = serve.board
REAL_POPEN = subprocess.Popen


class FakeProc:
    pid = 999999

    def __init__(self):
        self.code = None

    def poll(self):
        return self.code


class MessageJobBase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.main, self.owa = self.tmp / "claude-main", self.tmp / "claude-owa"
        self.main.mkdir()
        self.owa.mkdir()
        env = mock.patch.dict(os.environ, SCRUM_ACCOUNTS=json.dumps(
            [["main", str(self.main), [None, 97]], ["owa", str(self.owa), [None, 97]]]))
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("SCRUM_USAGE", None)  # restored by env.stop
        for name, value in (("free_ram_pct", 60), ("swap_used_pct", 0), ("vm_pressure_reason", None),
                            ("free_disk_gb", 500), ("cpu_load_pct", 0), ("live_sessions", 0), ("ram_room", 5),
                            ("solo_hold", None)):
            self.patch(board, name, value)
        self.launches = []  # (argv, env)

        def popen(argv, *a, **k):
            if argv[0] != board.CLAUDE:
                return REAL_POPEN(argv, *a, **k)
            proc = FakeProc()
            self.launches.append((argv, k.get("env"), proc))
            return proc

        p = mock.patch.object(board.subprocess, "Popen", side_effect=popen)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(serve.RUNS.clear)
        self.usage("main", 10)
        self.usage("owa", 10)

    def patch(self, obj, name, value):
        p = mock.patch.object(obj, name, return_value=value)
        p.start()
        self.addCleanup(p.stop)

    def usage(self, account, seven, five=10, age=0):
        now = time.time()
        d = self.main if account == "main" else self.owa
        (d / "usage.json").write_text(json.dumps({"written_at": now - age, "rate_limits": {
            "five_hour": {"used_percentage": five, "resets_at": now + 3 * 3600},
            "seven_day": {"used_percentage": seven, "resets_at": now + 4 * 86400}}}))

    def job(self, repo="messageManager", lane="task", title="Text Sam about pickup"):
        root = self.tmp / repo / "scrum"
        root.mkdir(parents=True, exist_ok=True)
        job_id = board.cmd_new(root, title)
        folder = root / "jobs" / job_id
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "feature.md").write_text(f"# {title}\n\nLane: {lane}\n")
        self.edit(root, job_id, lane=lane)
        return root, job_id

    def edit(self, root, job_id, **fields):
        with board.locked_board(root) as b:
            board.find(b, job_id).update(fields)

    def stored(self, root, job_id):
        return board.find(board.read_board(root), job_id)

    def spawn(self, root, job_id, action="start", manual=False):
        return serve.spawn(root.parent.name, root, job_id, action, f"/trevskills-scrum {action} {job_id}", manual=manual)

    def config_dir(self, launch=-1):
        return self.launches[launch][1].get("CLAUDE_CONFIG_DIR")


class MessageJobAccountTest(MessageJobBase):
    def test_message_job_starts_on_account_under_100(self):
        self.usage("main", 99)  # past the 98% hard stop and the 97% reserve
        self.usage("owa", 100)
        for action in ("start", "resume", "approve", "rework"):
            for manual in (False, True):
                root, job_id = self.job(title=f"Text Sam {action} {manual}")
                self.assertIsNotNone(self.spawn(root, job_id, action, manual), (action, manual))
                self.assertIsNone(self.config_dir(), "main runs with CLAUDE_CONFIG_DIR removed")
                self.assertEqual(self.stored(root, job_id)["account"], "main")
        self.assertEqual(len(self.launches), 8)

    def test_full_window_account_never_picked(self):
        for seven, five in ((100, 10), (10, 100)):
            self.usage("main", seven, five)
            self.usage("owa", 99)
            root, job_id = self.job(title=f"Text Sam {seven} {five}")
            self.edit(root, job_id, account="main")
            self.spawn(root, job_id)
            self.assertEqual(self.config_dir(), str(self.owa), (seven, five))

    def test_stale_or_missing_reading_counts_as_under_100(self):
        self.usage("main", 100, age=board.USAGE_STALE_SECS + 60)
        self.usage("owa", 100)
        root, job_id = self.job()
        self.spawn(root, job_id)
        self.assertIsNone(self.config_dir())
        (self.main / "usage.json").unlink()
        root, job_id = self.job(title="Text Sam again")
        self.spawn(root, job_id)
        self.assertIsNone(self.config_dir())
        self.assertEqual(len(self.launches), 2)

    def test_marker_does_not_exclude_but_unmarked_account_is_preferred(self):
        (self.main / "limit_until").write_text(str(int(time.time() + 3600)))
        root, job_id = self.job()
        self.spawn(root, job_id)
        self.assertEqual(self.config_dir(), str(self.owa))
        (self.owa / "limit_until").write_text(str(int(time.time() + 3600)))
        root, job_id = self.job(title="Text Sam again")
        self.spawn(root, job_id)
        self.assertEqual(len(self.launches), 2)

    def test_no_account_under_100_queues_the_job(self):
        self.usage("main", 100)
        self.usage("owa", 100)
        root, job_id = self.job()
        self.assertIsNone(self.spawn(root, job_id, manual=True))
        self.assertEqual(self.launches, [])
        self.assertTrue(self.stored(root, job_id).get("play_queued"))

    def test_other_jobs_still_held(self):
        self.usage("main", 99)
        self.usage("owa", 99)
        for repo, lane in (("messageManager", "standard"), ("onewitharts", "task"), ("onewitharts", "standard")):
            root, job_id = self.job(repo, lane, f"Build {repo} {lane}")
            self.assertIsNone(self.spawn(root, job_id, manual=True), (repo, lane))
            self.assertEqual(self.stored(root, job_id)["queued_launch"]["action"], "start")
        self.assertEqual(self.launches, [])

    def test_repo_folder_name_matches_in_any_case(self):
        self.usage("main", 99)
        self.usage("owa", 99)
        root, job_id = self.job("MessageMANAGER")
        self.assertIsNotNone(self.spawn(root, job_id))

    def test_queued_message_job_not_skipped_after_held_start(self):
        """AC3: an earlier queued start held on hard_stop or hot_mac does not end the message job's turn."""
        for gate in ("hard_stop", "hot_mac"):
            with self.subTest(gate=gate):
                root, first = self.job(lane="simple", title="Build held " + gate)
                _, message = self.job(title="Text Sam " + gate)
                _, later = self.job(lane="simple", title="Build later " + gate)
                began = time.time() - 60
                for at, job_id in enumerate((first, message, later)):
                    self.edit(root, job_id, play_queued=datetime.fromtimestamp(began + at, timezone.utc).isoformat(), started_by="runall",
                              queued_launch={"action": "start", "prompt": "p", "stage": self.stored(root, job_id)["stage"]})
                board.note_queue_gate(root, first, gate, reason=gate)
                started = []

                def fake_spawn(project, root, job_id, *a, **k):
                    if job_id == first:
                        return None
                    started.append(job_id)
                    return "runs/" + job_id
                jobs = [j for j in board.read_board(root)["jobs"] if j["id"] in (first, message, later)]
                with mock.patch.object(serve, "running", return_value=False), \
                        mock.patch.object(serve, "take_room", return_value=True), \
                        mock.patch.object(serve, "spawn", side_effect=fake_spawn):
                    serve.play_queue_tick("messageManager", root, jobs)
                self.assertEqual(started, [message], "the other build stays skipped, as before")


class MessageJobHardStopTest(unittest.TestCase):
    """AC2: real process groups whose argv reads like a scrum `claude -p`, as in test_serve.HardStopTickTest."""
    setUp, reap, group = (test_serve.HotStopTest.setUp, test_serve.HotStopTest.reap, test_serve.HotStopTest.group)

    def test_hard_stop_tick_spares_message_job(self):
        base = Path(self.tmp.name)
        (base / "main").mkdir()
        (base / "main" / "usage.json").write_text(json.dumps({"written_at": time.time(), "rate_limits": {
            "seven_day": {"used_percentage": 99, "resets_at": time.time() + 86400}}}))
        repos = {name: Path(os.path.realpath(base)) / name for name in ("messageManager", "onewitharts")}
        (base / "projects.json").write_text(json.dumps([str(r) for r in repos.values()]))
        procs = {}
        with mock.patch.dict(os.environ, SCRUM_ACCOUNTS=json.dumps([["main", str(base / "main"), None]])):
            os.environ.pop("SCRUM_USAGE", None)
            for name, rows in (("messageManager", (("1-msg", "task"), ("2-build", "standard"))),
                               ("onewitharts", (("3-task", "task"),))):
                root = repos[name] / "scrum"
                jobs = []
                for job_id, lane in rows:
                    proc = procs[job_id] = self.group(args=("claude", "-p", "/trevskills-scrum resume " + job_id))
                    (root / "jobs" / job_id).mkdir(parents=True)
                    jobs.append({"id": job_id, "stage": "build", "lane": lane, "pid": proc.pid, "account": "main"})
                    self.serve.RUNS[name + "/" + job_id] = {"action": "resume", "started": time.time(), "proc": proc,
                                                            "log": "x", "account": "main"}
                (root / "board.json").write_text(json.dumps({"jobs": jobs}))
            stopped = self.serve.hard_stop_tick()
            rows = {j["id"]: j for j in board.read_board(repos["messageManager"] / "scrum")["jobs"]}
        self.assertEqual(sorted(stopped), ["messageManager/2-build", "onewitharts/3-task"])
        for job_id in ("2-build", "3-task"):
            self.assertEqual(procs[job_id].wait(timeout=30), -signal.SIGTERM)
        self.assertIsNone(procs["1-msg"].poll(), "the message job keeps running")
        self.assertNotIn("limitResetAt", rows["1-msg"])
        self.assertNotIn("handled", self.serve.RUNS["messageManager/1-msg"])


if __name__ == "__main__":
    unittest.main()
