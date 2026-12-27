"""Job 1497: e2e_runaway_tick stops a job E2E lock holder's group on a runaway footprint or low disk, disk_alert_tick
texts low disk, claude_missing_tick texts a missing claude CLI. Real `sleep`-like processes stand in for holders."""
import io, json, os, signal, subprocess, sys, tempfile, threading, time, unittest
from datetime import datetime
from pathlib import Path
from subprocess import CompletedProcess
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "trevskills-scrum"))
os.environ["SCRUM_MUTE"] = "1"
os.environ["SCRUM_FREE_DISK_GB"] = "1000"
os.environ["SCRUM_PULSE"] = os.path.join(tempfile.mkdtemp(), "pulse.log")
import limit_reset  # noqa: E402
import serve  # noqa: E402

REAL_LARGEST = serve.largest_process
REAL_PROCESSES = serve.processes
SLEEP = "import time; time.sleep(300)"


def alive(pid):
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(state) and not state.startswith("Z")


def gone(pid, wait=30.0):
    end = time.time() + wait
    while alive(pid):
        if time.time() > end:
            return False
        time.sleep(0.1)
    return True


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.procs = []
        self.addCleanup(self.cleanup)
        home = self.tmp / "home"
        (home / ".claude" / "trevskills-scrum").mkdir(parents=True)
        env = {"HOME": str(home), "SCRUM_FREE_DISK_GB": "50", "SCRUM_PULSE": str(self.tmp / "pulse" / "pulse.log")}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        self.repo = self.tmp / "repo"
        (self.repo / "scrum" / "jobs" / "1497-runaway-test").mkdir(parents=True)
        self.wt = self.tmp / "wt"
        (self.wt / "sub").mkdir(parents=True)
        (self.repo / "scrum" / "board.json").write_text(json.dumps(
            {"jobs": [{"id": "1497-runaway-test", "stage": "check", "worktree": str(self.wt)}]}))
        for target, value in (("projects", {"p": self.repo}),):
            q = mock.patch.object(serve.board, target, return_value=value)
            q.start()
            self.addCleanup(q.stop)
        q = mock.patch.object(serve, "port_listeners", return_value=set())
        q.start()
        self.addCleanup(q.stop)
        q = mock.patch.object(serve.board, "log_process")
        self.log = q.start()
        self.addCleanup(q.stop)
        self.marker = self.repo / "scrum" / "jobs" / "1497-runaway-test" / "e2e-stopped.json"
        q = mock.patch.object(serve, "processes", side_effect=self.own_processes)
        q.start()
        self.addCleanup(q.stop)
        self.kids, self.mine = [], set()

    def own_processes(self):
        """The real snapshot cut to this test's own descendants (and any seen before, once reparented when their parent
        is stopped), so a tick never measures or stops a real scrum session's dev server on this Mac."""
        procs, kids = REAL_PROCESSES(), {}
        for p, ppid, _ in procs:
            kids.setdefault(ppid, []).append(p)
        todo, keep = list(kids.get(os.getpid(), [])) + [p for p, _, _ in procs if p in self.mine], set()
        while todo:
            p = todo.pop()
            if p not in keep:
                keep.add(p)
                todo.extend(kids.get(p, []))
        self.mine |= keep
        return [r for r in procs if r[0] in keep]

    def cleanup(self):
        for pid in self.kids:
            for kill in (lambda: os.killpg(os.getpgid(pid), signal.SIGKILL), lambda: os.kill(pid, signal.SIGKILL)):
                try:
                    kill()
                except OSError:
                    pass
        for p in self.procs:
            try:
                os.killpg(os.getpgid(p.pid), signal.SIGKILL)
            except OSError:
                pass
            try:
                p.kill()
            except OSError:
                pass

    def start(self, argv, **kw):
        kw = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, **kw}
        p = subprocess.Popen(argv, start_new_session=True, **kw)
        self.procs.append(p)
        threading.Thread(target=p.wait, daemon=True).start()  # reap, so a stopped group leaves no zombie
        return p

    def holder(self, cwd=None):
        """A lock holder: a shell that runs a next-server-named sleeper in its own group. Returns (holder, server pid)."""
        cmd = f"{sys.executable} -c '{SLEEP}' next-server & echo $!; wait"
        p = self.start(["sh", "-c", cmd], stdout=subprocess.PIPE)
        child = int(p.stdout.readline())
        p.stdout.close()
        self.lock(p.pid, cwd)
        return p, child

    def lock(self, pid, cwd=None):
        slot = Path.home() / ".claude" / "trevskills-scrum" / "e2e.lock"
        serve.buildlock.holder_path(slot).write_text(f"{pid}\n{cwd or self.wt / 'sub'}\n{int(time.time())}")

    def session(self, own_group=True):
        """A scrum session stand-in, in a group of its own, whose command line holds `claude -p /trevskills-scrum start
        3018-x`; it runs a next-server-named sleeper, in a new session unless own_group is False (then the server
        shares the session's group). Returns (session, server pid)."""
        script = ("import subprocess, sys, time; "
                  f"c = subprocess.Popen([sys.executable, '-c', {SLEEP!r}, 'next-' + 'server'], start_new_session={own_group}, "
                  "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); print(c.pid, flush=True); time.sleep(300)")
        p = self.start([sys.executable, "-c", script, "claude", "-p", "/trevskills-scrum", "start", "3018-x"],
                       stdout=subprocess.PIPE)
        child = int(p.stdout.readline())
        p.stdout.close()
        self.kids.append(child)
        return p, child

    def server(self):
        return self.start([sys.executable, "-c", SLEEP, "next-server"])


class RunawayTest(Base):
    def test_no_holder_runs_nothing(self):
        outside = self.server()  # a next-server under no scrum session
        with mock.patch.object(serve, "stop_group", side_effect=lambda *a: self.fail("stop_group")):
            self.assertEqual(serve.e2e_runaway_tick(footprint=lambda p: self.fail("footprint")), [])
        self.assertTrue(alive(outside.pid))
        self.log.assert_not_called()

    def test_under_limits_stops_nothing(self):
        h, child = self.holder()
        self.assertEqual(serve.e2e_runaway_tick(footprint=lambda p: 2.0), [])
        self.assertTrue(alive(h.pid) and alive(child))
        self.assertFalse(self.marker.exists())
        self.log.assert_not_called()

    def test_over_memory_stops_only_that_group(self):
        h, child = self.holder()
        outside, inside_other_group = self.server(), self.start(["sleep", "300"])
        seen = []
        out = serve.e2e_runaway_tick(footprint=lambda p: seen.append(p) or 13.0)
        self.assertEqual(out, [f"{h.pid}:memory"])
        self.assertEqual(seen, [child])  # only the holder's tree is measured
        self.assertTrue(gone(h.pid) and gone(child))
        self.assertTrue(alive(outside.pid) and alive(inside_other_group.pid))
        self.log.assert_called_once_with("E2E runaway stop", "stopped", reason="memory", pid=h.pid, gb=13.0,
                                         job="1497-runaway-test")

    def test_healthy_dev_server_keeps_running(self):
        h, child = self.holder()
        self.assertEqual(serve.e2e_runaway_tick(footprint=lambda p: 9.4), [])
        self.assertTrue(alive(h.pid) and alive(child))
        self.assertFalse(self.marker.exists())
        self.log.assert_not_called()

    def test_outside_tree_never_signalled(self):
        h, child = self.holder()
        outside = self.server()
        with mock.patch.object(serve, "port_listeners", return_value={outside.pid}):
            serve.e2e_runaway_tick(footprint=lambda p: 13.0)
        self.assertTrue(gone(h.pid) and gone(child))
        self.assertTrue(alive(outside.pid))  # outside the tree, even though it listens on a kept port

    def test_kept_port_in_tree_stops_nothing(self):
        h, child = self.holder()
        with mock.patch.object(serve, "port_listeners", return_value={child}):
            self.assertEqual(serve.e2e_runaway_tick(footprint=lambda p: 13.0), [])
        self.assertTrue(alive(h.pid) and alive(child))

    def test_low_disk_stops_holder_group(self):
        h, child = self.holder()
        with mock.patch.dict(os.environ, {"SCRUM_FREE_DISK_GB": "2"}):
            out = serve.e2e_runaway_tick(footprint=lambda p: 1.0)
        self.assertEqual(out, [f"{h.pid}:disk"])
        self.assertTrue(gone(h.pid) and gone(child))
        self.assertEqual(json.loads(self.marker.read_text())["reason"], "disk")

    def test_unreadable_footprint_stops_nothing(self):
        h, child = self.holder()
        self.assertEqual(serve.e2e_runaway_tick(footprint=lambda p: None), [])
        self.assertTrue(alive(h.pid) and alive(child))

    def test_stop_writes_marker_and_counts(self):
        h, _ = self.holder()
        serve.e2e_runaway_tick(now=123.0, footprint=lambda p: 13.0)
        self.assertEqual(json.loads(self.marker.read_text()), {"reason": "memory", "count": 1, "at": 123.0})
        self.assertTrue(gone(h.pid))
        self.holder()
        serve.e2e_runaway_tick(now=456.0, footprint=lambda p: 13.0)
        self.assertEqual(json.loads(self.marker.read_text()), {"reason": "memory", "count": 2, "at": 456.0})

    def test_rerun_after_recent_memory_marker_stops_at_once(self):
        self.marker.write_text(json.dumps({"reason": "memory", "count": 1, "at": 1000.0}))
        h, child = self.holder()
        out = serve.e2e_runaway_tick(now=1000.0 + 29 * 60, footprint=lambda p: self.fail("footprint"))
        self.assertEqual(out, [f"{h.pid}:memory"])
        self.assertTrue(gone(h.pid) and gone(child))
        self.assertEqual(json.loads(self.marker.read_text()), {"reason": "memory", "count": 2, "at": 1000.0 + 29 * 60})

    def test_rerun_after_old_memory_marker_is_measured(self):
        self.marker.write_text(json.dumps({"reason": "memory", "count": 1, "at": 1000.0}))
        h, child = self.holder()
        self.assertEqual(serve.e2e_runaway_tick(now=1000.0 + 31 * 60, footprint=lambda p: 2.0), [])
        self.assertTrue(alive(h.pid) and alive(child))
        self.assertEqual(json.loads(self.marker.read_text())["count"], 1)

    def test_main_checkout_run_stops_without_marker(self):
        other = self.tmp / "main"
        other.mkdir()
        h, _ = self.holder(cwd=other)
        self.assertEqual(serve.e2e_runaway_tick(footprint=lambda p: 13.0), [f"{h.pid}:memory"])
        self.assertTrue(gone(h.pid))
        self.assertFalse(self.marker.exists())

    def test_tick_cost_with_run_live(self):
        self.holder()
        start = time.time()
        serve.e2e_runaway_tick(footprint=lambda p: 1.0)
        took = time.time() - start
        print(f"e2e_runaway_tick with a live holder: {took:.3f}s", file=sys.stderr)
        self.assertLess(took, 1.0)

    def test_footprint_parser(self):
        out = CompletedProcess([], 0, stdout="====\nnode [9]: 64-bit    Footprint: 17 GB (16384 bytes per page)\n", stderr="")
        with mock.patch.object(serve.subprocess, "run", return_value=out):
            self.assertEqual(serve.footprint_gb(9), 17.0)
        out = CompletedProcess([], 0, stdout="Footprint: 2048 MB (x)", stderr="")
        with mock.patch.object(serve.subprocess, "run", return_value=out):
            self.assertEqual(serve.footprint_gb(9), 2.0)
        with mock.patch.object(serve.subprocess, "run", return_value=CompletedProcess([], 0, stdout="nothing", stderr="")):
            self.assertIsNone(serve.footprint_gb(9))
        with mock.patch.object(serve.subprocess, "run", side_effect=FileNotFoundError):
            self.assertIsNone(serve.footprint_gb(9))


class SessionRunawayTest(Base):
    """Job 2388: e2e_runaway_tick also stops a runaway next-server under any scrum session, not only under a holder."""

    def tick(self, footprint):
        err = io.StringIO()
        with mock.patch.object(sys, "stderr", err):
            out = serve.e2e_runaway_tick(footprint=footprint)
        return out, err.getvalue()

    def test_session_server_over_limit_stops_its_group(self):
        s, srv = self.session()
        outside = self.server()
        out, err = self.tick(lambda p: 13.04 if p == srv else 1.0)
        self.assertEqual(out, [f"{srv}:memory"])
        self.assertTrue(gone(srv))
        self.assertTrue(alive(s.pid) and alive(outside.pid))
        self.log.assert_called_once_with("E2E runaway stop", "stopped", reason="memory", pid=srv, gb=13.0, job="3018-x")
        self.assertEqual([x for x in err.splitlines() if x.startswith("watchdog: e2e runaway stop:")].__len__(), 1)

    def test_session_server_under_limit_or_unreadable_keeps_running(self):
        s, srv = self.session()
        for gb in (12.0, 3.0, None):
            self.assertEqual(self.tick(lambda p: gb)[0], [])
        self.assertTrue(alive(s.pid) and alive(srv))
        self.log.assert_not_called()

    def test_kept_port_or_claude_group_not_stopped(self):
        s, srv = self.session()
        with mock.patch.object(serve, "port_listeners", return_value={srv}):
            self.assertEqual(self.tick(lambda p: 13.0)[0], [])
        self.assertTrue(alive(s.pid) and alive(srv))
        s2, shared = self.session(own_group=False)  # the server shares the session's group
        self.assertEqual(os.getpgid(shared), os.getpgid(s2.pid))
        out, err = self.tick(lambda p: 13.0 if p == shared else None)
        self.assertEqual(out, [])
        self.assertTrue(alive(s2.pid) and alive(shared))
        self.log.assert_not_called()
        self.assertIn("not stopped", err)

    def test_server_outside_sessions_never_measured(self):
        s, srv = self.session()
        outside = self.server()
        seen = []
        self.tick(lambda p: seen.append(p) or 1.0)
        self.assertEqual(seen, [srv])
        self.assertNotIn(outside.pid, seen)

    def test_holder_server_handled_once(self):
        s, srv = self.session()
        self.lock(s.pid)  # the session holds the E2E lock: its server is in both trees
        seen = []
        out, _ = self.tick(lambda p: seen.append(p) or 13.0)
        self.assertEqual(out, [f"{s.pid}:memory"])
        self.assertEqual(seen, [srv])
        self.assertTrue(gone(srv))
        self.assertEqual(json.loads(self.marker.read_text())["reason"], "memory")
        self.log.assert_called_once_with("E2E runaway stop", "stopped", reason="memory", pid=s.pid, gb=13.0,
                                         job="1497-runaway-test")

    def test_tick_cost_with_session_live(self):
        self.session()
        start = time.time()
        self.tick(lambda p: 1.0)
        took = time.time() - start
        print(f"e2e_runaway_tick with a live session: {took:.3f}s", file=sys.stderr)
        self.assertLess(took, 1.0)


class AlertBase(Base):
    def setUp(self):
        super().setUp()
        self.sent = []
        for target, value in (("alert_missing", None), ("alert_argv", lambda t: ["send", "h", t]),
                              ("largest_process", "node pid 4242 (9.0 GB)")):
            q = mock.patch.object(serve, target, **({"side_effect": value} if callable(value) else {"return_value": value}))
            q.start()
            self.addCleanup(q.stop)
        self.ok = True

    def send(self, argv):
        self.sent.append(argv[-1])
        return CompletedProcess(argv, 0 if self.ok else 1, stdout="", stderr="bad")

    def pulse(self, free, now=1000.0):
        with mock.patch.dict(os.environ, {"SCRUM_FREE_DISK_GB": str(free)}):
            return serve.disk_alert_tick(now, send=self.send)


class DiskAlertTest(AlertBase):
    def test_disk_alert_two_pulses_once_per_episode(self):
        self.assertIsNone(self.pulse(2))  # a single low pulse
        self.assertEqual(len(self.sent), 0)
        text = self.pulse(2)
        self.assertEqual(self.sent, [text])
        self.assertIn("pid 4242", text)
        self.assertIn("2.0 GB free", text)
        self.assertNotRegex(text, r"^\w+:")
        self.assertIsNone(self.pulse(2))  # a third low pulse, same episode
        self.assertEqual(len(self.sent), 1)
        for _ in range(5):
            self.pulse(50)
        self.assertIsNone(self.pulse(2))  # 5 clear pulses did not end the episode
        self.pulse(2)
        self.assertEqual(len(self.sent), 1)
        for _ in range(6):
            self.pulse(50, 1000.0 + serve.STUCK_ALERT_REPEAT_S)
        self.assertIsNone(self.pulse(2, 1000.0 + serve.STUCK_ALERT_REPEAT_S))
        self.assertIsNotNone(self.pulse(2, 1000.0 + serve.STUCK_ALERT_REPEAT_S))  # a new episode, 3 h on, texts again
        self.assertEqual(len(self.sent), 2)

    def episode(self, low, now, then=50):
        for _ in range(6):
            self.pulse(then, now)
        self.pulse(low, now)
        return self.pulse(low, now)

    def test_disk_alert_new_episode_within_repeat_sends_nothing(self):
        self.episode(2.9, 1000.0)
        self.assertEqual(len(self.sent), 1)
        self.assertIsNone(self.episode(2.0, 2000.0))  # 0.9 GB lower
        self.assertIsNone(self.episode(2.9, 3000.0))  # the same
        self.assertIsNone(self.episode(2.95, 4000.0))  # higher
        self.assertEqual(len(self.sent), 1)

    def test_disk_alert_texts_again_after_repeat(self):
        self.episode(2.0, 1000.0)
        self.assertIsNotNone(self.episode(2.0, 1000.0 + serve.STUCK_ALERT_REPEAT_S))
        self.assertEqual(len(self.sent), 2)
        # a suppressed episode still low when the 3 h pass texts then
        t = 1000.0 + serve.STUCK_ALERT_REPEAT_S
        self.assertIsNone(self.episode(2.0, t + 100))
        self.assertIsNone(self.pulse(2, t + serve.STUCK_ALERT_REPEAT_S - 1))
        self.assertIsNotNone(self.pulse(2, t + serve.STUCK_ALERT_REPEAT_S))
        self.assertEqual(len(self.sent), 3)

    def test_disk_alert_one_gb_lower_texts_within_repeat(self):
        self.episode(2.5, 1000.0)
        self.assertIsNotNone(self.episode(1.5, 2000.0))
        self.assertEqual(len(self.sent), 2)
        self.assertIsNone(self.episode(1.0, 3000.0))  # 0.5 below the new reading
        self.assertIsNone(self.episode(1.4, 2000.0 + serve.STUCK_ALERT_REPEAT_S - 1))  # 3 h counts from the 2nd text
        self.assertIsNotNone(self.episode(0.5, 4000.0))  # 1 GB under 1.5
        self.assertEqual(len(self.sent), 3)

    def test_disk_alert_last_text_survives_stuck_alert_and_late_send(self):
        self.episode(2.0, 1000.0)
        self.pulse(50, 1100.0)
        serve.stuck_alert(1200.0, None, 1)
        state = json.loads((Path(os.environ["SCRUM_PULSE"]).parent / "stuck-alert.json").read_text())
        self.assertEqual((state["ldsent"], state["ldfree"]), (1000.0, 2.0))
        self.assertIsNone(self.episode(1.9, 2000.0))
        # the episode ended while the send ran: the text still records its time and reading
        path = Path(os.environ["SCRUM_PULSE"]).parent / "stuck-alert.json"
        self.pulse(2, 5000.0 + serve.STUCK_ALERT_REPEAT_S)
        with mock.patch.object(serve, "stuck_deliver") as deliver:
            deliver.side_effect = lambda *a, **k: None
            self.pulse(2, 5000.0 + serve.STUCK_ALERT_REPEAT_S)
        state = json.loads(path.read_text())
        for _ in range(6):
            self.pulse(50, 9000.0)
        serve.stuck_mark(path, 9100.0, "dsent")
        state = json.loads(path.read_text())
        self.assertEqual((state["ldsent"], state["ldfree"]), (9100.0, 2.0))
        self.assertNotIn("dsent", state)

    def test_stuck_alert_free_disk_text_holds_disk_alert_off(self):
        """Job 3353: stuck_alert's free disk text sets ldsent, so disk_alert_tick's low pulses do not text again."""
        path = Path(os.environ["SCRUM_PULSE"]).parent / "stuck-alert.json"
        self.pulse(50, 1000.0)
        path.write_text(json.dumps({**json.loads(path.read_text()), "held": 2, "clear": 0}))  # a live stuck episode
        serve.stuck_mark(path, 1100.0, "sent", "free disk # GB (< # GB)")
        self.assertEqual(json.loads(path.read_text())["ldsent"], 1100.0)
        self.pulse(2, 1200.0)
        self.assertIsNone(self.pulse(2, 1300.0))
        self.assertEqual(self.sent, [])

    def test_disk_alert_failed_send_retried(self):
        self.ok = False
        self.pulse(2)
        self.assertIsNone(self.pulse(2))
        self.assertEqual(len(self.sent), 1)
        self.ok = True
        self.assertIsNotNone(self.pulse(2))
        self.assertEqual(len(self.sent), 2)
        self.assertIsNone(self.pulse(2))
        self.assertEqual(len(self.sent), 2)

    def test_stuck_alert_keeps_disk_keys(self):
        self.pulse(2)
        serve.stuck_alert(2000.0, None, 1)
        state = json.loads((Path(os.environ["SCRUM_PULSE"]).parent / "stuck-alert.json").read_text())
        self.assertEqual((state["dlow"], state["dclear"]), (1, 0))

    def test_missing_alert_to_marks_sent_without_text(self):
        with mock.patch.object(serve, "alert_missing", return_value="alert-to.txt"):
            self.pulse(2)
            self.assertIsNone(self.pulse(2))
        self.assertEqual(self.sent, [])
        self.assertIn("dsent", json.loads((Path(os.environ["SCRUM_PULSE"]).parent / "stuck-alert.json").read_text()))

    def test_largest_process_prefers_footprint(self):
        ps = CompletedProcess([], 0, stdout="10 900 /bin/aaa\n11 800 /usr/bin/node /x/next-server\n12 5 /bin/z\n", stderr="")
        real = REAL_LARGEST
        with mock.patch.object(serve.subprocess, "run", return_value=ps), \
                mock.patch.object(serve, "footprint_gb", side_effect=lambda pid: {10: 0.5, 11: 17.0, 12: 1.0}[pid]):
            self.assertEqual(real(), "node next-server pid 11 (17.0 GB)")
        with mock.patch.object(serve.subprocess, "run", return_value=ps), mock.patch.object(serve, "footprint_gb", return_value=None):
            self.assertIn("pid 10", real())


class ClaudeMissingTest(AlertBase):
    def fail_spawn(self):
        with mock.patch.object(serve.board, "read_board", side_effect=OSError), \
                mock.patch.object(serve.board, "pick_account", return_value=(None, None)), \
                mock.patch.object(serve.board, "spawn", side_effect=FileNotFoundError("claude")):
            with self.assertRaises(FileNotFoundError):
                serve.spawn("p", self.repo / "scrum", "digest", "digest", "go")

    def record(self):
        return json.loads((Path(os.environ["SCRUM_PULSE"]).parent / "claude-missing.json").read_text())

    def tick(self, now, ok=False):
        return serve.claude_missing_tick(now, probe=lambda: ok, send=self.send)

    def test_claude_missing_one_pulse_no_text(self):
        with mock.patch.object(serve.time, "time", return_value=1000.0):
            self.fail_spawn()
        self.assertEqual(self.record(), {"since": 1000.0, "sent": None})
        self.assertIsNone(self.tick(1060.0))
        self.assertEqual(self.sent, [])

    def test_claude_missing_past_5_minutes_one_text(self):
        with mock.patch.object(serve.time, "time", return_value=1000.0):
            self.fail_spawn()
        with mock.patch.object(serve.time, "time", return_value=1100.0):
            self.fail_spawn()
        self.assertEqual(self.record()["since"], 1000.0)  # the first failure is kept
        text = self.tick(1300.0)
        self.assertIn("npm install -g @anthropic-ai/claude-code", text)
        self.assertNotRegex(text, r"^\w+:")
        self.assertIsNone(self.tick(1360.0))
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.record()["sent"], 1300.0)

    def test_claude_missing_back_clears(self):
        with mock.patch.object(serve.time, "time", return_value=1000.0):
            self.fail_spawn()
        self.assertIsNone(self.tick(1400.0, ok=True))
        self.assertFalse((Path(os.environ["SCRUM_PULSE"]).parent / "claude-missing.json").exists())
        self.assertEqual(self.sent, [])
        with mock.patch.object(serve.time, "time", return_value=5000.0):
            self.fail_spawn()
        self.assertEqual(self.record(), {"since": 5000.0, "sent": None})
        self.assertIsNotNone(self.tick(5300.0))  # a new episode texts again

    def test_successful_spawn_clears_record(self):
        with mock.patch.object(serve.time, "time", return_value=1000.0):
            self.fail_spawn()
        proc = mock.Mock(pid=1)
        with mock.patch.object(serve.board, "read_board", side_effect=OSError), \
                mock.patch.object(serve.board, "pick_account", return_value=(None, None)), \
                mock.patch.object(serve.board, "spawn", return_value=(proc, "log")):
            serve.spawn("p", self.repo / "scrum", "digest", "digest", "go")
        self.assertFalse((Path(os.environ["SCRUM_PULSE"]).parent / "claude-missing.json").exists())

    def test_no_record_does_nothing(self):
        probe = mock.Mock(return_value=False)
        self.assertIsNone(serve.claude_missing_tick(9999.0, probe=probe, send=self.send))
        probe.assert_not_called()


class TailnetDownTest(AlertBase):
    """Job 1652: tailnet_down_tick runs tailscale up once, then texts once, per episode."""

    def setUp(self):
        super().setUp()
        self.ups = 0
        q = mock.patch.object(serve, "TAILNET", {"mac.tail.ts.net"})
        q.start()
        self.addCleanup(q.stop)

    def up(self):
        self.ups += 1

    def tick(self, state, now=1000.0):
        return serve.tailnet_down_tick(now, state=lambda: state, up=self.up, send=self.send)

    def record(self):
        return Path(os.environ["SCRUM_PULSE"]).parent / "tailnet-down.json"

    def test_unset_tailnet_does_nothing(self):
        with mock.patch.object(serve, "TAILNET", set()):
            self.assertIsNone(self.tick("Stopped"))
            self.assertIsNone(self.tick("Stopped", 1060.0))
        self.assertEqual((self.ups, self.sent), (0, []))
        self.assertFalse(self.record().exists())

    def test_one_up_then_one_text_no_repeat(self):
        self.assertIsNone(self.tick("Stopped", 1000.0))
        self.assertEqual((self.ups, self.sent), (1, []))
        text = self.tick("Stopped", 1060.0)
        self.assertEqual(text, "Tailscale stopped on this Mac, so the phone dashboard link is down. Open Tailscale or run tailscale up.")
        self.assertNotRegex(text, r"^\w+:")
        for n in range(3):
            self.assertIsNone(self.tick("NeedsLogin", 1120.0 + n))
        self.assertEqual((self.ups, len(self.sent)), (1, 1))
        self.assertEqual(json.loads(self.record().read_text())["sent"], 1060.0)

    def test_running_clears_episode(self):
        self.tick("Stopped", 1000.0)
        self.tick("Stopped", 1060.0)
        self.assertIsNone(self.tick("Running", 1120.0))
        self.assertFalse(self.record().exists())
        self.tick("Stopped", 2000.0)
        self.assertIsNotNone(self.tick("Stopped", 2060.0))  # a new episode: up again, text again
        self.assertEqual((self.ups, len(self.sent)), (2, 2))

    def test_unreadable_state_is_no_pulse(self):
        self.assertIsNone(self.tick(None))
        self.assertEqual(self.ups, 0)


class SigninAlertTest(AlertBase):
    """Job 1527: signin_alert_tick texts once per account and end date, read from each account's newest run log."""
    NOW = datetime(2026, 11, 23, 12).timestamp()

    def setUp(self):
        super().setUp()
        owa = self.tmp / "home" / ".claude-owa"
        owa.mkdir()
        accs = json.dumps([["main", str(self.tmp / "home" / ".claude"), None], ["owa", str(owa), None]])
        q = mock.patch.dict(os.environ, {"SCRUM_ACCOUNTS": accs})
        q.start()
        self.addCleanup(q.stop)
        (self.repo / "scrum" / "runs").mkdir()
        self.jobs = []

    def runlog(self, job, account, text, age):
        name = f"runs/{job}.log"
        path = self.repo / "scrum" / name
        path.write_text(text + "\nrest of the run\n")
        os.utime(path, (self.NOW - age, self.NOW - age))
        self.jobs.append({"id": job, "stage": "done", "account": account, "runlog": name})
        (self.repo / "scrum" / "board.json").write_text(json.dumps({"jobs": self.jobs}))

    def warn(self, a, b):
        return f"Warning: this sign-in ends between {a} and {b} (in 4 days at the earliest). Renewing it does not move those dates."

    def tick(self, days=0):
        return serve.signin_alert_tick(self.NOW + days * 86400, send=self.send)

    def test_main_text_once_per_end_date(self):
        self.runlog("1-old", "main", self.warn("2026-12-20", "2026-12-23"), 600)
        self.runlog("2-new", "main", self.warn("2026-11-27", "2026-11-30"), 60)
        self.runlog("2b-running", "main", "", 0)
        (self.repo / "scrum" / "runs" / "2b-running.log").write_text("")  # a running session's log is still empty
        text = self.tick()
        self.assertIn("The main Claude sign-in ends between 2026-11-27 and 2026-11-30", text)
        self.assertIn("Run claude auth login before 2026-11-27", text)
        self.assertNotIn("CLAUDE_CONFIG_DIR", text)
        self.assertNotRegex(text, r"^\w+:")
        self.assertIsNone(self.tick(1))
        self.assertEqual(len(self.sent), 1)
        self.runlog("3-renewed", "main", self.warn("2027-01-05", "2027-01-08"), 0)
        self.assertIsNone(self.tick(1))  # 43 days out: no text
        self.assertIsNone(self.tick(37))
        self.assertIsNotNone(self.tick(38))  # the new end date texts once more
        self.assertEqual(len(self.sent), 2)

    def test_owa_names_config_dir(self):
        self.runlog("1-main", "main", "no warning here", 0)
        self.runlog("2-owa", "owa", self.warn("2026-11-28", "2026-12-01"), 0)
        text = self.tick()
        self.assertIn("The owa Claude sign-in", text)
        self.assertIn("Run CLAUDE_CONFIG_DIR=~/.claude-owa claude auth login before 2026-11-28", text)

    def test_far_or_missing_end_no_text(self):
        self.runlog("1-main", "main", self.warn("2026-11-29", "2026-12-02"), 0)  # 6 days away
        self.assertIsNone(self.tick())
        self.assertEqual(self.sent, [])
        self.assertIsNotNone(self.tick(1))

    def test_failed_send_retried(self):
        self.runlog("1-main", "main", self.warn("2026-11-27", "2026-11-30"), 0)
        self.ok = False
        self.assertIsNone(self.tick())
        self.ok = True
        self.assertIsNotNone(self.tick())
        self.assertIsNone(self.tick())
        self.assertEqual(len(self.sent), 2)



class FreeResetAlertTest(AlertBase):
    """Job 3115: an account with a free weekly reset waiting has it used for it (limit_reset) once it is due, and Trevor gets the outcome."""
    NOW = 1_800_000_000.0  # 2027-01-15 08:00 UTC

    def setUp(self):
        super().setUp()
        home = self.tmp / "home"
        (home / ".claude-owa").mkdir()
        accs = json.dumps([["main", str(home / ".claude"), None], ["owa", str(home / ".claude-owa"), None]])
        resets = self.tmp / "free-resets.json"
        resets.write_text(json.dumps({"main": {"expires_at": "2027-01-15T22:00:00Z"}}))
        q = mock.patch.dict(os.environ, {"SCRUM_ACCOUNTS": accs, "SCRUM_FREE_RESETS": str(resets),
                                         "SCRUM_USAGE": str(home / ".claude" / "usage.json")})  # test_board sets it globally
        q.start()
        self.addCleanup(q.stop)

    def usage(self, pct, folder=".claude", at=None):
        w = {"seven_day": {"used_percentage": pct, "resets_at": self.NOW + 900000 if at is None else at}}
        (self.tmp / "home" / folder / "usage.json").write_text(json.dumps({"rate_limits": w, "written_at": self.NOW}))

    END = NOW + 14 * 3600  # the stored expiry, 2027-01-15 22:00 UTC

    def tick(self):
        return serve.free_reset_alert_tick(self.NOW, send=self.send)

    def drive(self, held=None, used=None, refresh_pct=None, held_after=0):
        """Patch the live read, the pty driver and the usage refresh; refresh_pct is the weekly % the refresh writes."""
        reads = [self.END if held is None else held, held_after]
        self.held = mock.patch.object(serve.board, "held_free_reset", side_effect=lambda *a, **k: reads.pop(0) if reads else held_after)
        self.use = mock.patch.object(limit_reset, "use_free_reset", return_value=used)
        self.refresh = mock.patch.object(serve.board, "refresh_usage", side_effect=lambda acc: (
            self.usage(refresh_pct) if refresh_pct is not None else None) or True)
        for m in (self.held, self.use, self.refresh):
            self.addCleanup(m.stop)
        self.held, self.use, self.refresh = self.held.start(), self.use.start(), self.refresh.start()

    def go(self):
        first = self.tick()
        t = serve.FREE_RESET_THREAD
        if t is not None:
            t.join(30)
        return first or self.tick()  # the second tick sends the outcome text

    def stored(self):
        return json.loads((self.tmp / "free-resets.json").read_text())

    def test_free_reset_due_at_99_9_not_99(self):
        self.usage(99)
        self.assertFalse(serve.free_reset_due("main", self.NOW))
        self.usage(99.9)
        self.assertTrue(serve.free_reset_due("main", self.NOW))
        self.assertFalse(serve.free_reset_due("owa", self.NOW))  # no entry
        for at in (self.END, self.END - 60):  # an expiry at or after the week's end ends nothing early
            self.usage(99.9, at=at)
            self.assertFalse(serve.free_reset_due("main", self.NOW))
        self.usage(99, at=self.NOW + 900000)
        self.drive()
        self.assertIsNone(self.go())
        self.use.assert_not_called()
        self.assertEqual(self.sent, [])

    def test_free_reset_held_while_another_accounts_room_expires_first(self):
        self.usage(100)
        self.usage(0, ".claude-owa", at=self.NOW + 3600)  # owa has room that expires first
        self.assertFalse(serve.free_reset_due("main", self.NOW))
        self.usage(94.9, ".claude-owa", at=self.NOW + 3600)
        self.assertFalse(serve.free_reset_due("main", self.NOW))
        self.usage(95, ".claude-owa", at=self.NOW + 3600)  # 95% is no room
        self.assertTrue(serve.free_reset_due("main", self.NOW))
        self.usage(0, ".claude-owa", at=self.NOW + 900001)  # its week ends after main's
        self.assertTrue(serve.free_reset_due("main", self.NOW))
        self.usage(0, ".claude-owa", at=self.NOW - 60)  # its window passed
        self.assertTrue(serve.free_reset_due("main", self.NOW))

    def test_free_reset_due_within_6h_of_expiry(self):
        (self.tmp / "free-resets.json").write_text(json.dumps({"main": {"expires_at": "2027-01-15T14:00:00Z"}}))
        self.usage(40)
        self.usage(0, ".claude-owa", at=self.NOW + 3600)  # the other account holds nothing back inside 6 h
        self.assertTrue(serve.free_reset_due("main", self.NOW))
        self.usage(0)
        self.assertFalse(serve.free_reset_due("main", self.NOW))
        w = {"seven_day": {"resets_at": self.NOW + 900000}}  # unknown figure
        (self.tmp / "home" / ".claude" / "usage.json").write_text(json.dumps({"rate_limits": w, "written_at": self.NOW}))
        self.assertFalse(serve.free_reset_due("main", self.NOW))
        self.usage(40)
        self.assertTrue(serve.free_reset_due("main", self.NOW))
        (self.tmp / "free-resets.json").write_text(json.dumps({"main": {"expires_at": "2027-01-15T14:00:01Z"}}))
        self.assertFalse(serve.free_reset_due("main", self.NOW))  # 6 h and 1 s away

    def test_free_reset_main_waits_for_owa_week(self):
        (self.tmp / "free-resets.json").write_text(json.dumps({"main": {"expires_at": "2027-01-16T14:00:00Z"}}))  # 30 h away
        self.usage(100, at=self.NOW + 3 * 86400)
        self.usage(0, ".claude-owa", at=self.NOW + 3 * 3600)
        self.assertFalse(serve.free_reset_due("main", self.NOW))
        self.usage(0, ".claude-owa", at=self.NOW - 60)
        self.assertTrue(serve.free_reset_due("main", self.NOW))
        self.usage(0, ".claude-owa", at=self.NOW + 4 * 86400)
        self.assertTrue(serve.free_reset_due("main", self.NOW))

    def test_free_reset_already_used_is_cleared_quietly(self):
        self.usage(100)
        self.drive(held=0)
        self.assertIsNone(self.go())
        self.use.assert_not_called()
        self.assertEqual(self.sent, [])
        self.assertNotIn("main", self.stored())
        self.assertFalse((self.tmp / "pulse" / "free-reset-use.json").exists())

    def test_free_reset_unknown_grant_not_driven(self):
        self.usage(100)
        self.drive(held=None)
        self.held.side_effect = None
        self.held.return_value = None
        self.assertIsNone(self.go())
        self.assertIsNone(self.go())
        self.use.assert_not_called()
        self.assertEqual(self.sent, [])
        self.assertIn("main", self.stored())
        self.assertFalse((self.tmp / "pulse" / "free-reset-use.json").exists())
        (self.tmp / "free-resets.json").write_text(json.dumps({"main": {"expires_at": "2027-01-15T10:00:00Z"}}))  # 2 h left
        self.assertIsNotNone(self.go())
        self.assertIsNone(self.go())
        self.use.assert_not_called()
        self.assertEqual(len(self.sent), 1)
        self.assertIn("Click Reset", self.sent[0])
        self.assertIn("Claude main", self.sent[0])

    def test_free_reset_used_verified_and_texted(self):
        self.usage(100)
        self.drive(used=None, refresh_pct=3)
        self.go()
        self.assertEqual(self.sent[0], "Used the free weekly reset on Claude main. It was at 100% for the week, now 3%.")
        self.assertNotIn("main", self.stored())
        self.use.assert_called_once()
        self.assertEqual(self.use.call_args.args[0].name, "main")
        self.assertIsNone(self.tick())
        self.assertEqual(len(self.sent), 1)

    def test_free_reset_failed_check_texts_click_reset(self):
        self.usage(100)
        self.drive(used="claude closed before the reset was used")
        self.go()
        self.assertEqual(self.sent, ["Could not use the free weekly reset on Claude main: claude closed before the reset was used."
                                     " Click Reset in the usage window before Fri 10:00 PM: https://claude.ai/settings/usage"
                                     .replace("Fri 10:00 PM", datetime.fromtimestamp(self.END).strftime("%a %-I:%M %p"))])
        self.assertIn("main", self.stored())
        # the driver says done but the reset is still held: failed too
        self.sent.clear()
        (self.tmp / "free-resets.json").write_text(json.dumps({"main": {"expires_at": "2027-01-15T23:00:00Z"}}))
        self.usage(100)
        self.drive(used=None, held_after=self.END + 3600, refresh_pct=1)  # entry now 23:00: the held answer equals it
        self.go()
        self.assertIn("Could not use the free weekly reset on Claude main", self.sent[0])
        self.assertIn("main", self.stored())
        # the driver says done, the grant is gone, but the weekly % did not fall
        self.sent.clear()
        (self.tmp / "free-resets.json").write_text(json.dumps({"main": {"expires_at": "2027-01-15T23:30:00Z"}}))
        self.usage(100)
        self.drive(used=None, held=self.NOW + 16.5 * 3600, refresh_pct=100)
        self.go()
        self.assertIn("Could not use the free weekly reset on Claude main", self.sent[0])
        self.assertIn("main", self.stored())

    def test_free_reset_never_driven_twice(self):
        self.usage(100)
        self.drive(used="no weekly reset option on the screen", held_after=self.END)  # still held on every later ask
        self.go()
        self.go()
        self.go()
        self.use.assert_called_once()
        rec = json.loads((self.tmp / "pulse" / "free-reset-use.json").read_text())
        self.assertEqual(list(rec), [f"main {int(self.END)}"])
        self.assertEqual(len(self.sent), 1)

    def test_free_reset_attempt_without_outcome_texts_failure(self):
        self.usage(100)
        (self.tmp / "pulse").mkdir()
        (self.tmp / "pulse" / "free-reset-use.json").write_text(json.dumps({f"main {int(self.END)}": {"at": self.NOW - 5, "pct": 100}}))
        self.drive()
        self.go()
        self.use.assert_not_called()
        self.assertEqual(len(self.sent), 1)
        self.assertIn("Could not use the free weekly reset on Claude main", self.sent[0])

    def test_free_reset_failed_send_retried(self):
        self.usage(100)
        self.drive(used="timed out waiting for the picker screen", held_after=self.END)
        self.ok = False
        self.go()
        self.assertEqual(len(self.sent), 1)
        self.ok = True
        self.assertIsNotNone(self.go())
        self.assertIsNone(self.go())
        self.assertEqual(len(self.sent), 2)
        self.assertEqual(self.sent[0], self.sent[1])
        self.use.assert_called_once()

    def test_free_reset_failed_send_retried_after_the_entry_cleared(self):
        self.usage(100)
        self.drive(used=None, refresh_pct=2)
        self.ok = False
        self.go()
        self.assertNotIn("main", self.stored())
        self.ok = True
        self.assertIn("Used the free weekly reset on Claude main", self.go())
        self.use.assert_called_once()

    def test_free_reset_old_alert_key_does_not_block(self):
        self.usage(100)
        (self.tmp / "pulse").mkdir()
        (self.tmp / "pulse" / "free-reset-alert.json").write_text(json.dumps({f"main {int(self.END)}": self.NOW - 100}))
        self.drive(used=None, refresh_pct=4)
        self.go()
        self.use.assert_called_once()
        self.assertIn("Used the free weekly reset", self.sent[0])

    def test_no_entry_no_text(self):
        self.usage(99.95, ".claude-owa")  # owa has no free reset waiting
        self.drive()
        self.assertIsNone(self.go())
        self.use.assert_not_called()
        self.assertEqual(self.sent, [])


if __name__ == "__main__":
    unittest.main()
