"""Job 1429: watchdog_tick times its steps (a slow one is named on stderr), and pulse_tick runs from pulse_loop's own
60 s timer instead of inside the tick, so a blocked tick step never delays stuck_alert."""
import contextlib, io, os, sys, tempfile, threading, time, unittest
from pathlib import Path
from unittest import mock

import test_serve  # noqa: F401  its import-time env pins (SCRUM_PS, SCRUM_FREE_RAM, ...) apply first
import serve


class TimedStepTest(unittest.TestCase):
    def run_step(self, seconds):
        ticks = iter([100.0, 100.0 + seconds])
        with mock.patch("sys.stderr", new=io.StringIO()) as err:
            got = serve.timed_step("cloud_tick", lambda a, b=0: a + b, 1, b=2, clock=lambda: next(ticks))
        return got, err.getvalue()

    def test_slow_step_is_named(self):
        got, err = self.run_step(31)
        self.assertEqual(got, 3)
        self.assertEqual(err, "watchdog: slow step cloud_tick 31s\n")

    def test_fast_step_logs_nothing(self):
        got, err = self.run_step(30)
        self.assertEqual((got, err), (3, ""))

    def test_exception_passes_through_and_is_still_timed(self):
        ticks = iter([0.0, 45.0])

        def boom():
            raise ValueError("x")
        with mock.patch("sys.stderr", new=io.StringIO()) as err, self.assertRaises(ValueError):
            serve.timed_step("auto_resume", boom, clock=lambda: next(ticks))
        self.assertEqual(err.getvalue(), "watchdog: slow step auto_resume 45s\n")


class TimeStepsTest(unittest.TestCase):
    def test_wrapped_step_logs_when_slow_and_keeps_result(self):
        now = [0.0]

        def cloud_tick(a, b=0):
            """doc"""
            now[0] = 40.0
            return a + b
        scope = {"cloud_tick": cloud_tick}
        serve.time_steps(("cloud_tick", "missing"), scope)
        serve.time_steps(("cloud_tick",), scope)  # twice wraps once
        self.assertIs(scope["cloud_tick"].__wrapped__, cloud_tick)
        self.assertEqual(scope["cloud_tick"].__doc__, "doc")
        with mock.patch.object(serve.time, "monotonic", side_effect=lambda: now[0]), \
                mock.patch("sys.stderr", new=io.StringIO()) as err:
            self.assertEqual(scope["cloud_tick"](1, b=2), 3)
        self.assertEqual(err.getvalue(), "watchdog: slow step cloud_tick 40s\n")

    def test_every_timed_step_exists_and_is_wrapped(self):
        for name in serve.TIMED_STEPS:
            self.assertTrue(getattr(serve, name).timed, name)

    def test_hand_queue_tick_is_timed(self):
        """Job 1466: the hand pass (job 1454) is a timed watchdog step, so a slow one is named on stderr."""
        self.assertIn("hand_queue_tick", serve.TIMED_STEPS)
        self.assertTrue(serve.hand_queue_tick.timed)
        now = [0.0]

        def log_slowest(step, *_):  # the last thing hand_queue_tick does, so only timed_step's end read sees 31 s
            if step == "hand_queue_tick":
                now[0] = 31.0
        with mock.patch.object(serve, "launch_queued", return_value=None), \
                mock.patch.object(serve.board, "projects", return_value={}), \
                mock.patch.object(serve, "log_slowest", side_effect=log_slowest), \
                mock.patch.object(serve.time, "monotonic", side_effect=lambda: now[0]), \
                mock.patch("sys.stderr", new=io.StringIO()) as err:
            serve.hand_queue_tick()
        self.assertEqual(err.getvalue(), "watchdog: slow step hand_queue_tick 31s\n")


class PulseTimerTest(unittest.TestCase):
    def test_tick_does_not_run_pulse_and_publishes_busy(self):
        serve.PULSE_BUSY.clear()
        self.addCleanup(serve.PULSE_BUSY.clear)
        with mock.patch.object(serve.board, "projects", return_value={}), \
                mock.patch.object(serve, "pulse_tick") as pulse, \
                mock.patch.multiple(serve, window_tick=mock.DEFAULT, weekly_tick=mock.DEFAULT, cooldown_chime=mock.DEFAULT,
                                    idle_cleanup=mock.DEFAULT, stop_leftovers=mock.DEFAULT, stop_two_sessions=mock.DEFAULT,
                                    stop_same_tests=mock.DEFAULT, report_hogs=mock.DEFAULT, e2e_lock_reap=mock.DEFAULT, render_reap_tick=mock.DEFAULT,
                                    write_shop_room=mock.DEFAULT, agent_links_tick=mock.DEFAULT, hot_stop_tick=mock.DEFAULT, e2e_runaway_tick=mock.DEFAULT,
                                    hard_stop_tick=mock.DEFAULT, auto_continue_tick=mock.DEFAULT), \
                mock.patch.object(serve.board, "record_cpu_sample"), mock.patch("sys.stderr", new=io.StringIO()):
            serve.watchdog_tick()
            for t in list(serve.WINDOW_TICK_THREADS): t.join(30)  # job 2100: window_tick's thread
        pulse.assert_not_called()

    def test_pulse_loop_runs_pulse_tick_with_the_published_busy(self):
        serve.PULSE_BUSY.clear()
        serve.PULSE_BUSY.update({"p": True})
        self.addCleanup(serve.PULSE_BUSY.clear)
        calls = []
        with mock.patch.object(serve, "pulse_tick", side_effect=lambda busy: calls.append(busy)), \
                mock.patch.object(serve.time, "sleep", side_effect=StopIteration) as sleep:
            with self.assertRaises(StopIteration):
                serve.pulse_loop()
        self.assertEqual(calls, [{"p": True}])
        sleep.assert_called_once_with(60)

    def test_pulse_loop_survives_a_failing_pulse(self):
        sleeps = []

        def sleep(_):
            sleeps.append(1)
            if len(sleeps) == 2:
                raise StopIteration
        with mock.patch.object(serve, "pulse_tick", side_effect=RuntimeError("bad")) as pulse, \
                mock.patch.object(serve.time, "sleep", side_effect=sleep), mock.patch("sys.stderr", new=io.StringIO()) as err:
            with self.assertRaises(StopIteration):
                serve.pulse_loop()
        self.assertEqual(pulse.call_count, 2)
        self.assertIn("watchdog: pulse: bad", err.getvalue())


class RenderReapTickTest(unittest.TestCase):
    STEPS = dict(window_tick=mock.DEFAULT, weekly_tick=mock.DEFAULT, cooldown_chime=mock.DEFAULT,
                 idle_cleanup=mock.DEFAULT, stop_leftovers=mock.DEFAULT, stop_two_sessions=mock.DEFAULT,
                 stop_same_tests=mock.DEFAULT, report_hogs=mock.DEFAULT, e2e_lock_reap=mock.DEFAULT,
                 write_shop_room=mock.DEFAULT, agent_links_tick=mock.DEFAULT, hot_stop_tick=mock.DEFAULT, e2e_runaway_tick=mock.DEFAULT,
                 hard_stop_tick=mock.DEFAULT, auto_continue_tick=mock.DEFAULT)

    def tick(self, reap):
        with mock.patch.object(serve.board, "projects", return_value={}), \
                mock.patch.object(serve, "render_reap_tick", **reap) as step, \
                mock.patch.multiple(serve, **self.STEPS), \
                mock.patch.object(serve.board, "record_cpu_sample"), mock.patch("sys.stderr", new=io.StringIO()) as err:
            serve.watchdog_tick()
            for t in list(serve.WINDOW_TICK_THREADS): t.join(30)  # job 2100: window_tick's thread
        return step, err.getvalue()

    def test_render_reap_tick_calls_reap(self):
        with mock.patch.object(serve.render, "reap", return_value=[7, 8]) as reap:
            self.assertEqual(serve.render_reap_tick(), [7, 8])
        reap.assert_called_once_with()

    def test_tick_runs_render_reap_once(self):
        step, _ = self.tick({"return_value": []})
        step.assert_called_once_with()

    def test_render_reap_failure_does_not_stop_tick(self):
        for exc in (RuntimeError("boom"), SystemExit("bye")):
            with self.subTest(exc=exc):
                with mock.patch.object(serve.render, "reap", side_effect=exc), \
                        mock.patch.object(serve.board, "projects", return_value={}), \
                        mock.patch.multiple(serve, **self.STEPS) as m, \
                        mock.patch.object(serve.board, "record_cpu_sample"), \
                        mock.patch("sys.stderr", new=io.StringIO()) as err:
                    serve.watchdog_tick()
                    for t in list(serve.WINDOW_TICK_THREADS): t.join(30)  # job 2100: window_tick's thread
                self.assertIn(f"watchdog: render reap: {exc}\n", err.getvalue())
                m["hot_stop_tick"].assert_called_once_with()
                m["e2e_runaway_tick"].assert_called_once_with()

    def test_render_reap_logs_only_when_it_reaped(self):
        _, err = self.tick({"return_value": [11, 12]})
        self.assertIn("watchdog: reaped render chromes [11, 12]\n", err)
        _, err = self.tick({"return_value": []})
        self.assertNotIn("reaped render", err)


class PulseLockTest(unittest.TestCase):
    """Job 1447: PULSE_LOCK guards PULSE_BUSY (watchdog_tick publishes, pulse_loop snapshots) and PULSE_HOLDS
    (note_hold writes, pulse_tick reads), which live on two threads since job 1429."""

    def setUp(self):
        busy, holds = serve.PULSE_BUSY, serve.PULSE_HOLDS
        busy.clear()
        holds.clear()
        self.addCleanup(busy.clear)
        self.addCleanup(holds.clear)
        self.addCleanup(lambda: (self.assertIs(serve.PULSE_BUSY, busy), self.assertIs(serve.PULSE_HOLDS, holds)))

    def test_busy_publish_holds_lock(self):
        started = threading.Event()

        def publish():
            started.set()
            serve.publish_busy({"app": True, "lib": False})
        serve.PULSE_BUSY.update({"old": True})
        with serve.PULSE_LOCK:
            t = threading.Thread(target=publish, daemon=True)
            t.start()
            self.assertTrue(started.wait(30))
            t.join(0.5)
            self.assertTrue(t.is_alive())  # blocked on the lock this test holds
            self.assertEqual(serve.PULSE_BUSY, {"old": True})
        t.join(30)
        self.assertFalse(t.is_alive())
        self.assertEqual(serve.PULSE_BUSY, {"app": True, "lib": False})

    def test_watchdog_tick_publishes_through_publish_busy(self):
        with mock.patch.object(serve.board, "projects", return_value={}), \
                mock.patch.object(serve, "publish_busy") as publish, \
                mock.patch.multiple(serve, window_tick=mock.DEFAULT, weekly_tick=mock.DEFAULT, cooldown_chime=mock.DEFAULT,
                                    idle_cleanup=mock.DEFAULT, stop_leftovers=mock.DEFAULT, stop_two_sessions=mock.DEFAULT,
                                    stop_same_tests=mock.DEFAULT, report_hogs=mock.DEFAULT, e2e_lock_reap=mock.DEFAULT, render_reap_tick=mock.DEFAULT,
                                    write_shop_room=mock.DEFAULT, agent_links_tick=mock.DEFAULT, hot_stop_tick=mock.DEFAULT, e2e_runaway_tick=mock.DEFAULT,
                                    hard_stop_tick=mock.DEFAULT, auto_continue_tick=mock.DEFAULT), \
                mock.patch.object(serve.board, "record_cpu_sample"), mock.patch("sys.stderr", new=io.StringIO()):
            serve.watchdog_tick()
            for t in list(serve.WINDOW_TICK_THREADS): t.join(30)  # job 2100: window_tick's thread
        publish.assert_called_once_with({})

    def test_watchdog_tick_runs_note_tick_bg_in_its_own_guard(self):
        """Job 3037: the note taker's thread starts every tick, and a failed start never skips the weekly digest after it."""
        with mock.patch.object(serve.board, "projects", return_value={}), \
                mock.patch.multiple(serve, window_tick_bg=mock.DEFAULT, weekly_tick=mock.DEFAULT, cooldown_chime=mock.DEFAULT,
                                    idle_cleanup=mock.DEFAULT, stop_leftovers=mock.DEFAULT, stop_two_sessions=mock.DEFAULT,
                                    stop_same_tests=mock.DEFAULT, report_hogs=mock.DEFAULT, e2e_lock_reap=mock.DEFAULT, render_reap_tick=mock.DEFAULT,
                                    write_shop_room=mock.DEFAULT, agent_links_tick=mock.DEFAULT, hot_stop_tick=mock.DEFAULT, e2e_runaway_tick=mock.DEFAULT,
                                    hard_stop_tick=mock.DEFAULT, auto_continue_tick=mock.DEFAULT, publish_busy=mock.DEFAULT) as fakes, \
                mock.patch.object(serve, "note_tick_bg", side_effect=RuntimeError("no thread")) as note, \
                mock.patch.object(serve.board, "record_cpu_sample"), mock.patch("sys.stderr", new=io.StringIO()) as err:
            serve.watchdog_tick()
        note.assert_called_once_with()
        self.assertIn("watchdog: note taker: no thread", err.getvalue())
        self.assertEqual(fakes["weekly_tick"].call_count, 1)

    def test_claim_off_by_a_lower_ranked_project_never_holds_a_higher_ranked_one(self):
        """Job 2662: billmeez (rank 5) waiting turned the claim off; mygirlfriendsbox (rank 3) still sweeps with claim=True, billmeez with claim=False."""
        import tempfile
        from pathlib import Path
        base = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, base)
        repos = {}
        for name in ("high", "low"):
            (base / name / "scrum").mkdir(parents=True)
            (base / name / "scrum" / "board.json").write_text('{"jobs": []}')
            repos[name] = base / name

        def idle(project, root, jobs):
            if project == "low":
                serve.claim_cause("958-low-child", "low")
            return project == "low"
        with mock.patch.object(serve.board, "projects", return_value=repos), \
                mock.patch.object(serve, "idle_claim", side_effect=idle), \
                mock.patch.object(serve, "sweep_parents") as sweep, mock.patch.object(serve, "start_ready"), \
                mock.patch.object(serve, "wake_waiting"), mock.patch.object(serve, "queue_ready_waiting"), \
                mock.patch.object(serve, "api_merge_tick"), mock.patch.object(serve, "prod_errors_tick"), \
                mock.patch.multiple(serve, window_tick=mock.DEFAULT, weekly_tick=mock.DEFAULT, cooldown_chime=mock.DEFAULT,
                                    idle_cleanup=mock.DEFAULT, stop_leftovers=mock.DEFAULT, stop_two_sessions=mock.DEFAULT,
                                    stop_same_tests=mock.DEFAULT, report_hogs=mock.DEFAULT, e2e_lock_reap=mock.DEFAULT, render_reap_tick=mock.DEFAULT,
                                    write_shop_room=mock.DEFAULT, agent_links_tick=mock.DEFAULT, hot_stop_tick=mock.DEFAULT, e2e_runaway_tick=mock.DEFAULT,
                                    hard_stop_tick=mock.DEFAULT, auto_continue_tick=mock.DEFAULT, cloud_tick_bg=mock.DEFAULT,
                                    shop_tick_bg=mock.DEFAULT, offload_tick_bg=mock.DEFAULT, reply_tick_bg=mock.DEFAULT, note_tick_bg=mock.DEFAULT,
                                    prune_worktrees_bg=mock.DEFAULT, auto_answer_bg=mock.DEFAULT, slow_ticks_bg=mock.DEFAULT,
                                    publish_busy=mock.DEFAULT), \
                mock.patch.object(serve.board, "record_cpu_sample"), mock.patch("sys.stderr", new=io.StringIO()):
            serve.watchdog_tick()
            for t in list(serve.WINDOW_TICK_THREADS): t.join(30)
        got = {c.args[0]: c.kwargs["claim"] for c in sweep.call_args_list}
        self.assertEqual(got, {"high": True, "low": False})

    def test_pulse_snapshot_never_empty(self):
        """pulse_loop's snapshot, taken repeatedly against a thread republishing the same full map, never sees it empty
        or half built. A tiny switch interval makes the GIL hand over between clear() and update() often. The loop runs
        until enough snapshots were taken while the publisher kept publishing, or a deadline passes (a loaded machine
        gives the publisher fewer turns, so a fixed snapshot count could finish before it ran at all)."""
        full = {f"p{i}": bool(i % 2) for i in range(50)}
        serve.publish_busy(full)
        old = sys.getswitchinterval()
        sys.setswitchinterval(1e-6)
        self.addCleanup(sys.setswitchinterval, old)
        stop = threading.Event()
        publishes = []

        def publisher():
            while not stop.is_set():
                serve.publish_busy(full)
                publishes.append(1)
        t = threading.Thread(target=publisher, daemon=True)
        t.start()
        self.addCleanup(t.join, 30)
        self.addCleanup(stop.set)
        snaps = []
        deadline = time.monotonic() + 60

        def sleep(_):
            enough = len(snaps) >= 20000 and len(publishes) >= 200
            if enough or time.monotonic() > deadline:
                raise StopIteration
        with mock.patch.object(serve, "pulse_tick", side_effect=snaps.append), \
                mock.patch.object(serve.time, "sleep", side_effect=sleep):
            with self.assertRaises(StopIteration):
                serve.pulse_loop()
        self.assertGreaterEqual(len(publishes), 200, "publisher never got enough turns before the deadline")
        bad = [len(s) for s in snaps if s != full]
        self.assertEqual((len(bad), bad[:5]), (0, []))  # count and the first few bad snapshot sizes


class PulseHoldsRaceTest(unittest.TestCase):
    """Job 1447: a hold note_hold adds from another thread while pulse_tick reads the project's holds never makes its
    gates None. PulseTest's fixture (two projects, fake readings) is reused."""
    NOW = test_serve.PulseTest.NOW
    setUp = test_serve.PulseTest.setUp
    lines = test_serve.PulseTest.lines

    def test_pulse_holds_mutation_during_gates(self):
        s = self.serve
        root = (self.base / "app" / "scrum").resolve()
        s.PULSE_HOLDS.clear()
        self.addCleanup(s.PULSE_HOLDS.clear)
        added = []

        class Stamp(float):
            """A hold time that, when pulse_tick's gates step reads it, has a thread note a new hold for the project."""
            def __rsub__(self, now):
                t = threading.Thread(target=lambda: (s.note_hold(root, "mid_gates"), added.append(1)), daemon=True)
                t.start()
                t.join(30)
                return 0.0
        s.PULSE_HOLDS[root] = {"before": Stamp(self.NOW)}
        with mock.patch("sys.stderr", new=io.StringIO()) as err:
            s.pulse_tick({}, now=self.NOW)
        self.assertEqual(added, [1])  # note_hold finished while pulse_tick was mid-iteration (not blocked on the lock)
        self.assertNotIn("gates:", err.getvalue())
        self.assertEqual(self.lines()[-1]["projects"]["app"]["gates"], ["held:before"])
        self.assertEqual(set(s.PULSE_HOLDS[root]), {"before", "mid_gates"})


class AutoContinueSlowCallTest(unittest.TestCase):
    """Job 2118: when auto_continue_tick runs past SLOW_STEP_S it logs its slowest board call, with the project and
    seconds, through board.log_process("Watchdog", "slow step", ...), so a digest names the cause. A fake monotonic
    clock advances by each mocked call's cost."""

    def setUp(self):
        self.now = [1000.0]
        self.addCleanup(serve.SWEEP_HELD.discard, "app")
        self.addCleanup(serve.SWEEP_SEEN.pop, "app", None)

    def costs(self, secs, ret=None):
        def call(*a, **kw):
            self.now[0] += secs
            return ret
        return mock.Mock(side_effect=call)

    def run_tick(self, machine_ok=None, spawn_secs=1.0, claim_secs=0.5):
        patches = {
            "projects": mock.patch.object(serve.board, "projects", return_value={"app": serve.Path("/tmp/scrum-2118-app")}),
            "auto_continue": mock.patch.object(serve, "auto_continue", return_value=1),
            "running": mock.patch.object(serve, "running", return_value=False),
            "claimable": mock.patch.object(serve, "claimable", self.costs(claim_secs, True)),
            "machine_ok": mock.patch.object(serve.board, "machine_ok", self.costs(0.2, machine_ok)),
            "finish_first": mock.patch.object(serve.board, "finish_first", self.costs(0.1, None)),
            "heavy_cap_reason": mock.patch.object(serve.board, "heavy_cap_reason", self.costs(0.3, None)),
            "backlog_items": mock.patch.object(serve.board, "backlog_items", self.costs(0.4, [])),
            "live_sessions": mock.patch.object(serve.board, "live_sessions", self.costs(0.6, 0)),
            "pick_account": mock.patch.object(serve.board, "pick_account", self.costs(2.0, ("acct", None))),
            "spawn": mock.patch.object(serve, "spawn", self.costs(spawn_secs, None)),
            "note_hold": mock.patch.object(serve, "note_hold"),
            "log": mock.patch.object(serve.board, "log_process"),
            "clock": mock.patch.object(serve.time, "monotonic", side_effect=lambda: self.now[0]),
        }
        started = {k: p.start() for k, p in patches.items()}
        self.addCleanup(mock.patch.stopall)
        with mock.patch("sys.stderr", new=io.StringIO()):
            serve.auto_continue_tick.__wrapped__({"app": False})
        return started

    def test_slow_tick_logs_slowest_call(self):
        m = self.run_tick(spawn_secs=40.0)
        m["spawn"].assert_called_once()  # the start itself is unchanged
        m["log"].assert_called_once_with("Watchdog", "slow step", step="auto_continue_tick", call="spawn",
                                         project="app", secs=40, n=1, total=40)

    def test_fast_tick_logs_nothing(self):
        m = self.run_tick(spawn_secs=1.0)  # 0.5 + 0.2 + 0.1 + 0.3 + 0.4 + 0.6 + 2 + 1 = 5.1 s
        m["spawn"].assert_called_once()
        m["log"].assert_not_called()

    def test_early_return_still_logs(self):
        m = self.run_tick(machine_ok="cpu load 9.0", claim_secs=31.0)  # 31.2 s, then the gate return
        m["spawn"].assert_not_called()
        self.assertIn("app", serve.SWEEP_HELD)
        m["log"].assert_called_once_with("Watchdog", "slow step", step="auto_continue_tick", call="claimable",
                                         project="app", secs=31, n=1, total=31)


class HandQueueAndAutoResumeSlowCallTest(unittest.TestCase):
    """Job 3270: hand_queue_tick names launch_queued's slow inner call, and auto_resume names its own slow inner call."""

    def test_hand_queue_names_the_inner_launch_queued_call(self):
        now = [1000.0]
        job = {"id": "7", "stage": "waiting"}

        def launch_queued(project, root, j, jobs, timed=None):
            timed("shop_may_send", lambda: now.__setitem__(0, now[0] + 40.0))
            return "started"
        with mock.patch.object(serve.board, "projects", return_value={"app": Path("/tmp/scrum-3270/app")}), \
                mock.patch.object(serve.board, "read_board", return_value={"jobs": [job]}), \
                mock.patch.object(serve.board, "hand_queued", return_value=True), \
                mock.patch.object(serve.board, "now_task", return_value=False), \
                mock.patch.object(serve.board, "machine_ok", return_value=None), \
                mock.patch.object(serve, "solo_only", return_value=False), \
                mock.patch.object(serve, "claim_cause"), \
                mock.patch.object(serve, "launch_queued", side_effect=launch_queued), \
                mock.patch.object(serve.board, "log_process") as log, \
                mock.patch.object(serve.time, "monotonic", side_effect=lambda: now[0]):
            self.assertEqual(serve.hand_queue_tick.__wrapped__(), {"app"})
        log.assert_called_once_with("Watchdog", "slow step", step="hand_queue_tick", call="shop_may_send",
                                    project="app", secs=40, n=1, total=40)

    def test_auto_resume_names_its_slow_inner_call(self):
        now = [1000.0]
        job = {"id": "9", "stage": "build", "reason": "stalled: x", "updatedAt": "t"}

        def slow_resume(*a, **kw):
            now[0] += 45.0
            return True
        no, yes = mock.Mock(return_value=None), mock.Mock(return_value=True)
        serve_patches = {"resume_job": slow_resume, "resume_refusal": no, "take_room": yes, "login_marker_clear": no,
                         "billing_release": mock.Mock(return_value={}), "claim_cause": no, "running": mock.Mock(return_value=False),
                         "billing_in": mock.Mock(return_value=False), "run_log_tail": mock.Mock(return_value=("", 0)),
                         "limit_reset": mock.Mock(return_value=(False, 0, False)), "denied_stop": mock.Mock(return_value=False),
                         "net_error": mock.Mock(return_value=False), "stall_spent": mock.Mock(return_value=False),
                         "stall_mark": no}
        board_patches = {"stalled": yes, "no_pr_job": mock.Mock(return_value=False), "simple_in_checkout": mock.Mock(return_value=False),
                         "approved_stall": mock.Mock(return_value=False), "quiet_to_solo": no,
                         "stall_stage": mock.Mock(return_value="build")}
        with contextlib.ExitStack() as stack:
            for name, fake in serve_patches.items():
                stack.enter_context(mock.patch.object(serve, name, fake))
            for name, fake in board_patches.items():
                stack.enter_context(mock.patch.object(serve.board, name, fake))
            stack.enter_context(mock.patch.dict(serve.AUTO_RESUME, clear=True))
            log = stack.enter_context(mock.patch.object(serve.board, "log_process"))
            stack.enter_context(mock.patch.object(serve.time, "monotonic", side_effect=lambda: now[0]))
            self.assertTrue(serve.auto_resume.__wrapped__("app", Path("/tmp/scrum-3270/root"), [job]))
        log.assert_called_once_with("Watchdog", "slow step", step="auto_resume", call="resume_job",
                                    project="app", secs=45, n=1, total=45)


class IdleClaimHeavySlowCallTest(unittest.TestCase):
    """Job 2300: idle_claim's heavy filter times board.heavy_cap_reason, board.job_lane and heavy_held as their own
    calls, so a slow step names the slow one, not a lump called heavy_held. A fake clock advances by each call's cost."""

    def run_claim(self, lane_secs, cap_secs=0.1, held_secs=0.1):
        now = [1000.0]

        def costs(secs, ret):
            def call(*a, **kw):
                now[0] += secs
                return ret
            return mock.Mock(side_effect=call)
        jobs = [{"id": "1", "stage": "plan"}, {"id": "2", "parent": "1"}]
        with mock.patch.object(serve, "held_work", return_value=[jobs[1]]), \
                mock.patch.object(serve.board, "stored_runs_on", return_value=None), \
                mock.patch.object(serve.board, "heavy_cap_reason", costs(cap_secs, "cap")), \
                mock.patch.object(serve.board, "job_lane", costs(lane_secs, "bigboy")) as lane, \
                mock.patch.object(serve, "heavy_held", costs(held_secs, True)) as held, \
                mock.patch.object(serve, "shop_may_send", return_value=False) as sms, \
                mock.patch.object(serve.board, "log_process") as log, \
                mock.patch.object(serve.time, "monotonic", side_effect=lambda: now[0]):
            self.assertIs(serve.idle_claim("app", "/tmp/scrum-2300", jobs), False)
        return log, lane, held, sms

    def test_slow_job_lane_is_named(self):
        log, lane, held, sms = self.run_claim(lane_secs=34.0)
        lane.assert_called_once_with("/tmp/scrum-2300", {"id": "1", "stage": "plan"})
        held.assert_called_once_with("/tmp/scrum-2300", {"id": "2", "parent": "1"}, "cap", "bigboy", [])
        sms.assert_not_called()  # a heavy held job is dropped, as before
        log.assert_any_call("Watchdog", "slow step", step="idle_claim", call="job_lane", project="app",
                                    secs=34, n=1, total=34)

    def test_slow_cap_read_is_named(self):
        log, *_ = self.run_claim(lane_secs=0.1, cap_secs=33.0)
        self.assertTrue(any(c.kwargs.get("call") == "heavy_cap_reason" for c in log.call_args_list))

    def test_fast_pass_logs_nothing(self):
        log, *_ = self.run_claim(lane_secs=0.1)
        log.assert_not_called()


class AutoResumeHeavyReadTest(unittest.TestCase):
    """Job 3378: auto_resume_pass reads the heavy count once per pass (timed as heavy_counted), again only after a launch."""

    def run_pass(self, ids, counted, resume=None):
        b = serve.board
        jobs = [{"id": i, "stage": "build", "lane": "standard", "stalled": True, "reason": b.STALL + b.HEAVY_PARK,
                 "updatedAt": "t"} for i in ids]
        no, yes = mock.Mock(return_value=None), mock.Mock(return_value=True)
        root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(root, ignore_errors=True))
        for i in ids:
            (root / "jobs" / i).mkdir(parents=True)
        with contextlib.ExitStack() as stack:
            for name, fake in {"resume_refusal": no, "take_room": yes, "login_marker_clear": no, "claim_cause": no,
                               "running": mock.Mock(return_value=False), "resume_job": resume or mock.Mock()}.items():
                stack.enter_context(mock.patch.object(serve, name, fake))
            for name, fake in {"heavy_counted": counted, "heavy_job": yes, "heavy_limit": mock.Mock(return_value=2),
                               "cooling_down": mock.Mock(return_value=False), "no_pr_job": mock.Mock(return_value=False),
                               "simple_in_checkout": mock.Mock(return_value=False), "approved_stall": mock.Mock(return_value=False),
                               "stalled": yes}.items():
                stack.enter_context(mock.patch.object(serve.board, name, fake))
            stack.enter_context(mock.patch.dict(serve.AUTO_RESUME, clear=True))
            names = []
            timed = lambda name, fn, *a, **k: names.append(name) or fn(*a, **k)
            serve.auto_resume_pass("app", root, jobs, timed)
        return jobs, names, root

    def test_three_parked_jobs_at_the_cap_read_the_count_once(self):
        counted = mock.Mock(return_value=(["a", "b"], 2))
        jobs, names, root = self.run_pass(["1", "2", "3"], counted)
        self.assertEqual(counted.call_count, 1)
        self.assertEqual(names.count("heavy_counted"), 1)
        for j in jobs:
            self.assertEqual((root / "jobs" / j["id"] / "stall-holds.txt").read_text(), "heavy_cap\n")

    def test_a_resumed_job_counts_toward_the_cap_for_the_next(self):
        live = ["a"]
        counted = mock.Mock(side_effect=lambda root: (list(live), len(live)))
        resume = mock.Mock(side_effect=lambda proj, root, job, jobs, **kw: live.append(job["id"]))
        _, _, root = self.run_pass(["1", "2"], counted, resume)
        self.assertEqual([c.args[2]["id"] for c in resume.call_args_list], ["1"])
        self.assertEqual(counted.call_count, 2)
        self.assertEqual((root / "jobs" / "2" / "stall-holds.txt").read_text(), "heavy_cap\n")


class AutoResumeLaneReadTest(unittest.TestCase):
    """Job 3456: auto_resume_pass reads no feature.md for a done or aborted job, reads another job's lane once a pass,
    and times that read as no_pr_job so a slow one is named."""

    def run_pass(self, jobs):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(root, ignore_errors=True))
        for j in jobs:
            (root / "jobs" / j["id"]).mkdir(parents=True)
            (root / "jobs" / j["id"] / "feature.md").write_text("Lane: standard\n", encoding="utf-8")
        names = []
        with contextlib.ExitStack() as stack:
            for name, fake in {"login_marker_clear": mock.Mock(return_value=None), "claim_cause": mock.Mock(),
                               "running": mock.Mock(return_value=False)}.items():
                stack.enter_context(mock.patch.object(serve, name, fake))
            for name, fake in {"cooling_down": mock.Mock(return_value=False),
                               "simple_in_checkout": mock.Mock(return_value=False),
                               "approved_stall": mock.Mock(return_value=False),
                               "stalled": mock.Mock(return_value=False)}.items():
                stack.enter_context(mock.patch.object(serve.board, name, fake))
            read = stack.enter_context(mock.patch.object(serve.board, "header_value", return_value=None))
            stack.enter_context(mock.patch.dict(serve.AUTO_RESUME, clear=True))
            serve.auto_resume_pass("app", root, jobs, lambda name, fn, *a, **k: names.append(name) or fn(*a, **k))
        return read, names

    def test_done_and_aborted_jobs_read_no_feature_md(self):
        read, names = self.run_pass([{"id": "1", "stage": "done"}, {"id": "2", "stage": "aborted"}])
        read.assert_not_called()
        self.assertNotIn("no_pr_job", names)

    def test_a_live_job_reads_its_lane_once_and_it_is_named(self):
        read, names = self.run_pass([{"id": "3", "stage": "build", "stalled": True}])
        self.assertEqual(read.call_count, 2)  # feature.md then spec.md, once each: the second no_pr_job use hits the cache
        self.assertEqual(names.count("no_pr_job"), 1)

    def test_a_waiting_job_reads_no_feature_md(self):
        """Job 3575: nothing resumes a job outside needs-human and board.WATCHED, so its lane is never read; a
        needs-human job and a check job (the queue waits) still are."""
        read, names = self.run_pass([{"id": "4", "stage": "waiting"}, {"id": "5", "stage": "running"}])
        read.assert_not_called()
        self.assertNotIn("no_pr_job", names)
        read, names = self.run_pass([{"id": "6", "stage": "needs-human"}, {"id": "7", "stage": "check"}])
        self.assertEqual(names.count("no_pr_job"), 2)


class LogSlowestTest(unittest.TestCase):
    """Job 2316: log_slowest picks the call name with the largest summed seconds, and names `untimed` seconds when
    more ran outside every timed call than the picked total."""

    def logged(self, calls, elapsed):
        with mock.patch.object(serve.time, "monotonic", return_value=1000.0 + elapsed), \
                mock.patch.object(serve.board, "log_process") as log:
            serve.log_slowest("idle_claim", calls, 1000.0)
        return log

    def test_ten_small_calls_beat_one_larger_call(self):
        calls = [("app", "heavy_held", 3.0)] * 10 + [("app", "finish_first", 6.0)]
        log = self.logged(calls, 36.0)
        log.assert_called_once_with("Watchdog", "slow step", step="idle_claim", call="heavy_held", project="app",
                                    secs=3, n=10, total=30)

    def test_secs_is_the_slowest_single_call_of_the_name(self):
        calls = [("app", "heavy_held", 1.0), ("app", "heavy_held", 9.0), ("app", "heavy_held", 2.0)]
        log = self.logged(calls, 31.0)
        log.assert_called_once_with("Watchdog", "slow step", step="idle_claim", call="heavy_held", project="app",
                                    secs=9, n=3, total=12, untimed=19)

    def test_untimed_seconds_are_named_when_more_than_the_total(self):
        log = self.logged([("app", "finish_first", 1.0)], 41.0)
        log.assert_called_once_with("Watchdog", "slow step", step="idle_claim", call="finish_first", project="app",
                                    secs=1, n=1, total=1, untimed=40)

    def test_no_untimed_when_the_total_covers_it(self):
        log = self.logged([("app", "finish_first", 35.0), ("app", "live_sessions", 1.0)], 36.0)
        self.assertNotIn("untimed", log.call_args.kwargs)

    def test_fast_pass_and_no_calls_log_nothing(self):
        self.logged([("app", "finish_first", 1.0)], 5.0).assert_not_called()
        self.logged([], 90.0).assert_not_called()


class SlowestCallGapTest(unittest.TestCase):
    """Job 2903: step_timer records each call's end time, and slowest_call names the longest stretch between timed calls."""

    def test_step_timer_appends_the_end_time(self):
        now = [10.0]
        calls = []
        with mock.patch.object(serve.time, "monotonic", side_effect=lambda: now[0]):
            serve.step_timer(calls, "app")("pick", lambda: now.__setitem__(0, 14.0))
        self.assertEqual(calls, [("app", "pick", 4.0, 14.0)])

    def test_gap_between_two_calls_names_the_earlier_call(self):
        calls = [("app", "a", 5.0, 1005.0), ("app", "b", 5.0, 1070.0)]  # a 1000-1005, then 60 s of nothing, b 1065-1070
        got = serve.slowest_call(calls, 70.0, 1000.0)
        self.assertEqual((got["gap"], got["gap_after"]), (60, "a"))

    def test_gap_before_the_first_call_is_after_start(self):
        calls = [("app", "a", 5.0, 1050.0), ("app", "b", 5.0, 1056.0)]
        got = serve.slowest_call(calls, 56.0, 1000.0)
        self.assertEqual((got["gap"], got["gap_after"]), (45, "start"))

    def test_no_gap_for_short_gaps_or_calls_without_end_times(self):
        self.assertNotIn("gap", serve.slowest_call([("app", "a", 5.0, 1005.4), ("app", "b", 5.0, 1010.0)], 10.0, 1000.0))
        self.assertNotIn("gap", serve.slowest_call([("app", "a", 5.0)], 90.0, 1000.0))
        self.assertNotIn("gap", serve.slowest_call([("app", "a", 5.0, 1005.0)], 90.0))

    def test_wrapper_call_never_hides_its_slow_part_job_2945(self):
        """start_ready.cmd_ready (0-40 s) contains cmd_ready.heavy_job (5-38 s): the line names the inner part."""
        calls = [("app", "cmd_ready.heavy_job", 33.0, 1038.0), ("app", "cmd_ready.lock", 1.0, 1040.0),
                 ("app", "start_ready.cmd_ready", 40.0, 1040.0)]
        got = serve.slowest_call(calls, 41.0, 1000.0)
        self.assertEqual((got["call"], got["total"]), ("cmd_ready.heavy_job", 33))
        self.assertNotIn("untimed", got)

    def test_start_ready_slow_heavy_job_is_named_job_2945(self):
        now = [1000.0]
        def slow_cmd_ready(root, parent, live, manual=False, timed=None):
            timed("cmd_ready.heavy_job", lambda: now.__setitem__(0, now[0] + 30.0))
            return {"ready": []}
        calls = []
        with mock.patch.object(serve.time, "monotonic", side_effect=lambda: now[0]), \
                mock.patch.object(serve, "cpu_hot", return_value=False), \
                mock.patch.object(serve, "live_ids", return_value=()), \
                mock.patch.object(serve.board, "cmd_ready", slow_cmd_ready):
            serve.start_ready("p", "/r", "001-par", timed=serve.step_timer(calls, "p"))
        self.assertEqual(serve.slowest_call(calls, 30.0, 1000.0)["call"], "cmd_ready.heavy_job")

    def test_log_slowest_logs_the_gap(self):
        calls = [("app", "a", 5.0, 1005.0), ("app", "b", 5.0, 1070.0)]
        with mock.patch.object(serve.time, "monotonic", return_value=1070.0), mock.patch.object(serve.board, "log_process") as log:
            serve.log_slowest("idle_claim", calls, 1000.0)
        self.assertEqual(log.call_args.kwargs["gap"], 60)
        self.assertEqual(log.call_args.kwargs["gap_after"], "a")


class PlayQueueTickMachineReadingsTest(unittest.TestCase):
    """Job 2309: held launches in one play_queue_tick pass read free RAM once; a start between two re-reads it."""
    def run_pass(self, results, during=None):
        reads = []
        hooks = [during] if during else []
        env = {k: v for k, v in serve.os.environ.items() if k != "SCRUM_FREE_RAM"}
        jobs = [{"id": str(i), "stage": "plan", "play_queued": "2026-01-01T00:00:0%dZ" % i, "queued_launch": True}
                for i in range(len(results))]
        answers = iter(results)

        def launch(project, root, job, all_jobs, timed=None):
            serve.board.free_ram_pct()  # as ram_room does for each held launch
            while hooks:
                hooks.pop()()
            result = next(answers)
            if result == "started":
                serve.board._READINGS.cache.clear()  # what board.spawn does once it starts a session
            return result

        real_run, me = serve.board.subprocess.run, threading.get_ident()

        def memory_pressure(*a, **k):
            # subprocess.run is patched process-wide: a leftover thread of an earlier test is passed through, not counted.
            if threading.get_ident() != me or a[0] != ["/usr/bin/memory_pressure"]:
                return real_run(*a, **k)
            reads.append(a[0])
            return mock.Mock(stdout="System-wide memory free percentage: 40%")
        with mock.patch.dict(serve.os.environ, env, clear=True), \
                mock.patch.object(serve.board.subprocess, "run", side_effect=memory_pressure), \
                mock.patch.object(serve, "launch_queued", launch), \
                mock.patch.object(serve, "cpu_held", return_value=False), \
                mock.patch.object(serve, "held_order", side_effect=lambda r, j: (j["id"],)), \
                mock.patch.object(serve, "solo_only", return_value=False), \
                mock.patch.object(serve.board, "hand_queued", return_value=False), \
                mock.patch.object(serve, "claim_cause"), mock.patch.object(serve, "held_over", return_value=False):
            serve.play_queue_tick("app", "/tmp/scrum-2309", jobs)
            outside = serve.board.free_ram_pct()
        self.assertIsNone(serve.board._READINGS.cache)
        return reads, outside

    def test_three_held_launches_read_free_ram_once(self):
        got = []

        def other_thread():  # a straggler of an earlier test, calling the patched subprocess.run mid-pass
            t = threading.Thread(target=lambda: got.append(serve.board.subprocess.run(["/usr/bin/memory_pressure"])))
            t.start()
            t.join(60)
        # Stands in for the real subprocess.run, so the other thread's call never reads this Mac.
        with mock.patch.object(serve.board.subprocess, "run", return_value="passed through"):
            reads, _ = self.run_pass(["waits", "waits", "waits"], during=other_thread)
        self.assertEqual(got, ["passed through"])
        self.assertEqual(reads, [["/usr/bin/memory_pressure"]] * 2)  # one in the pass, one for the call after it

    def test_a_start_between_two_launches_reads_again(self):
        reads, _ = self.run_pass(["waits", "started", "waits"])
        self.assertEqual(len(reads), 3)  # job 0, job 2 after the start, and the call after the pass


class PlayQueueTickSkipAfterHoldTest(unittest.TestCase):
    """Job 2405: a machine-wide hold ends the later `start` spawns of the pass; a heavy_cap hold ends the heavy ones."""
    def run_pass(self, heads, light):
        jobs = [{"id": str(i), "stage": "plan", "play_queued": "2026-01-01T00:00:0%dZ" % i,
                 "queued_launch": {"stage": "plan", "action": "start", "prompt": "p"}} for i in range(5)]
        launched = []

        def launch(project, root, job, all_jobs, timed=None):
            launched.append(job["id"])
            return "waits"
        with mock.patch.object(serve, "launch_queued", launch), \
                mock.patch.object(serve, "gate_heads", return_value=heads), \
                mock.patch.object(serve.board, "light_job", return_value=light), \
                mock.patch.object(serve, "cpu_held", return_value=False), \
                mock.patch.object(serve, "held_order", side_effect=lambda r, j: (j["id"],)), \
                mock.patch.object(serve, "solo_only", return_value=False), \
                mock.patch.object(serve.board, "hand_queued", return_value=False), \
                mock.patch.object(serve, "claim_cause"), mock.patch.object(serve, "held_over", return_value=False):
            serve.play_queue_tick("app", "/tmp/scrum-2405", jobs)
        return launched

    def test_hot_mac_hold_spawns_once(self):
        self.assertEqual(self.run_pass({"hot_mac"}, True), ["0"])

    def test_hard_stop_hold_spawns_once(self):
        self.assertEqual(self.run_pass({"hard_stop"}, True), ["0"])

    def test_heavy_cap_hold_skips_only_heavy_starts(self):
        self.assertEqual(self.run_pass({"heavy_cap"}, False), ["0"])
        self.assertEqual(len(self.run_pass({"heavy_cap"}, True)), 5)


class PlayQueueTickLaunchCallsTest(unittest.TestCase):
    """Job 2318: a held launch's slow call is named launch_queued.<call>, not just launch_queued."""
    def held_pass(self, slow_call):
        """One play_queue_tick pass over a held start whose real spawn runs; returns the (project, call, secs) the pass logged."""
        job = {"id": "1", "stage": "plan", "play_queued": "2026-01-01T00:00:00Z",
               "queued_launch": {"stage": "plan", "action": "start", "prompt": "p"}}
        clock = [0.0]
        logged = []
        def cpu_first():  # another project's job is the CPU holder
            clock[0] += 40 if slow_call == "cpu_first" else 0
            return ("app", "2")

        class Lock:  # a LAUNCH_LOCK another thread holds for 40 s
            def acquire(self):
                clock[0] += 40 if slow_call == "launch_lock" else 0
            def release(self):
                pass
        locked = mock.MagicMock()
        locked.__enter__.return_value = {"jobs": [job]}
        patches = [
            mock.patch.object(serve.time, "monotonic", side_effect=lambda: clock[0]),
            mock.patch.object(serve, "running", return_value=False),
            mock.patch.object(serve.board, "stored_runs_on", return_value=None),
            mock.patch.object(serve, "shop_may_send", return_value=False),
            mock.patch.object(serve.board, "cooling_down", return_value=False),
            mock.patch.object(serve, "reserve_launch", return_value=True),
            mock.patch.object(serve, "release_launch"),
            mock.patch.object(serve, "take_room", return_value=True),
            mock.patch.object(serve, "held_over", return_value=False),
            mock.patch.object(serve, "give_room"), mock.patch.object(serve, "mark_ram_hold"),
            mock.patch.object(serve, "note_hold"), mock.patch.object(serve, "gate_heads", return_value=set()),
            mock.patch.object(serve.board, "read_board", return_value={"jobs": [job]}),
            mock.patch.object(serve, "cpu_held", return_value=False),
            mock.patch.object(serve, "held_order", return_value=("1",)),
            mock.patch.object(serve, "solo_only", return_value=False),
            mock.patch.object(serve.board, "hand_queued", return_value=False),
            mock.patch.object(serve, "claim_cause"),
            mock.patch.object(serve, "net_down", return_value=False),
            mock.patch.object(serve.board, "cpu_load_pct", return_value=10),
            mock.patch.object(serve.board, "light_job", return_value=False),
            mock.patch.object(serve.board, "ram_room", return_value=5),
            mock.patch.object(serve, "cpu_exempt", return_value=False),
            mock.patch.object(serve, "cpu_first", cpu_first), mock.patch.object(serve, "LAUNCH_LOCK", Lock()),
            mock.patch.object(serve.board, "note_queue_gate"),
            mock.patch.object(serve.board, "locked_board", return_value=locked),
            mock.patch.object(serve, "log_slowest", side_effect=lambda step, calls, started: logged.append((step, calls))),
        ]
        with contextlib.ExitStack() as stack:
            for p in patches:
                stack.enter_context(p)
            serve.play_queue_tick("app", "/tmp/scrum-2318", [job])
        self.assertEqual(logged[0][0], "play_queue_tick")
        return max(logged[0][1], key=lambda c: c[2])

    def test_slow_spawn_is_named(self):
        slow = self.held_pass("cpu_first")
        self.assertEqual(slow[:2], ("app", "launch_queued.spawn.cpu_first"))
        self.assertGreaterEqual(slow[2], 40)

    def test_slow_launch_lock_wait_is_named(self):
        slow = self.held_pass("launch_lock")
        self.assertEqual(slow[:2], ("app", "launch_queued.spawn.launch_lock"))
        self.assertGreaterEqual(slow[2], 40)


if __name__ == "__main__":
    unittest.main()


class IdleClaimCpuFirstOncePerTickTest(unittest.TestCase):
    """Job 2737: two idle projects reaching the claim in one watchdog tick scan the boards (cpu_first) once."""

    def run_tick(self, started):
        import tempfile
        from pathlib import Path
        base = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, base)
        repos = {}
        for name in ("one", "two"):
            (base / name / "scrum").mkdir(parents=True)
            (base / name / "scrum" / "board.json").write_text('{"jobs": []}')
            repos[name] = base / name
        scans = []

        def scan():
            scans.append(1)
            return None

        def claim(project, root, jobs):
            serve.cpu_first_pass()
            return started
        with mock.patch.object(serve.board, "projects", return_value=repos), \
                mock.patch.object(serve, "cpu_first", side_effect=scan), \
                mock.patch.object(serve, "idle_claim", side_effect=claim), \
                mock.patch.object(serve, "sweep_parents"), mock.patch.object(serve, "start_ready"), \
                mock.patch.object(serve, "wake_waiting"), mock.patch.object(serve, "queue_ready_waiting"), \
                mock.patch.object(serve, "api_merge_tick"), mock.patch.object(serve, "prod_errors_tick"), \
                mock.patch.multiple(serve, window_tick=mock.DEFAULT, weekly_tick=mock.DEFAULT, cooldown_chime=mock.DEFAULT,
                                    idle_cleanup=mock.DEFAULT, stop_leftovers=mock.DEFAULT, stop_two_sessions=mock.DEFAULT,
                                    stop_same_tests=mock.DEFAULT, report_hogs=mock.DEFAULT, e2e_lock_reap=mock.DEFAULT, render_reap_tick=mock.DEFAULT,
                                    write_shop_room=mock.DEFAULT, agent_links_tick=mock.DEFAULT, hot_stop_tick=mock.DEFAULT, e2e_runaway_tick=mock.DEFAULT,
                                    hard_stop_tick=mock.DEFAULT, auto_continue_tick=mock.DEFAULT, cloud_tick_bg=mock.DEFAULT,
                                    shop_tick_bg=mock.DEFAULT, offload_tick_bg=mock.DEFAULT, reply_tick_bg=mock.DEFAULT, note_tick_bg=mock.DEFAULT,
                                    prune_worktrees_bg=mock.DEFAULT, auto_answer_bg=mock.DEFAULT, slow_ticks_bg=mock.DEFAULT,
                                    publish_busy=mock.DEFAULT), \
                mock.patch.object(serve.board, "record_cpu_sample"), mock.patch("sys.stderr", new=io.StringIO()):
            serve.watchdog_tick()
            for t in list(serve.WINDOW_TICK_THREADS): t.join(30)
        return len(scans)

    def test_two_idle_projects_scan_once(self):
        self.assertEqual(self.run_tick(started=False), 1)

    def test_pass_memo_is_gone_after_the_tick(self):
        self.run_tick(started=False)
        self.assertNotIn(threading.get_ident(), serve.PASS_CPU_FIRST)

    def test_idle_claim_clears_memo_when_its_claim_starts(self):
        memo = [("p", "1")]
        serve.PASS_CPU_FIRST[threading.get_ident()] = memo
        self.addCleanup(serve.PASS_CPU_FIRST.pop, threading.get_ident(), None)
        jobs = [{"id": "2", "parent": "1"}]
        with mock.patch.object(serve, "held_work", return_value=jobs), \
                mock.patch.object(serve.board, "stored_runs_on", return_value=None), \
                mock.patch.object(serve.board, "heavy_cap_reason", return_value=None), \
                mock.patch.object(serve, "shop_may_send", return_value=False), \
                mock.patch.object(serve.board, "finish_first", return_value=False), \
                mock.patch.object(serve.board, "live_sessions", return_value=0), \
                mock.patch.object(serve.board, "machine_ok", return_value=None), \
                mock.patch.object(serve, "launched_since", return_value=False), \
                mock.patch.object(serve, "busy_jobs", return_value=[]), \
                mock.patch.object(serve.board, "child_files", return_value=[]), \
                mock.patch.object(serve, "claim_picked", return_value=True):
            self.assertIs(serve.idle_claim("p", "/tmp/scrum-2737", jobs), True)
        self.assertEqual(memo, [])


class IdleClaimRunsOnCacheTest(unittest.TestCase):
    """Job 2790: idle_claim's shop filter goes through cached_runs_on, so a second pass over unchanged feature.md
    files reads none of them."""

    def test_second_pass_reads_no_feature_md(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as root:
            jobs = [{"id": "11"}, {"id": "12"}]
            for j in jobs:
                d = Path(root) / "jobs" / j["id"]
                d.mkdir(parents=True)
                (d / "feature.md").write_text("Runs on: main\n\nbody\n")
            serve.RUNS_ON_CACHE.clear()
            self.addCleanup(serve.RUNS_ON_CACHE.clear)
            real = serve.board.stored_runs_on
            with mock.patch.object(serve, "held_work", return_value=jobs), \
                    mock.patch.object(serve.board, "stored_runs_on", side_effect=real) as reads, \
                    mock.patch.object(serve.board, "heavy_cap_reason", return_value=None), \
                    mock.patch.object(serve, "shop_may_send", return_value=False):
                for _ in range(2):
                    try:
                        serve.idle_claim("app", root, jobs)
                    except Exception:
                        pass  # only the filter's reads matter here
                    # this root's reads only: a thread another test left running also calls the patched function
                    seen = sum(c.args[0] == root for c in reads.call_args_list)
                    if _ == 0:
                        first = seen
                self.assertEqual(first, 2)
                self.assertEqual(seen, first)


class IdleClaimOverlapNoteSlowStepTest(unittest.TestCase):
    """Job 2828: idle_claim times the held-job overlap loop (busy_blocker plus board.note_queue_gate) as overlap_note, so a
    slow note_queue_gate is named in the slow step and leaves no `untimed` field. A fake clock advances by each call's cost."""

    def test_slow_note_queue_gate_names_overlap_note(self):
        now = [1000.0]

        def slow_note(*a, **kw):
            now[0] += 35.0
        job = {"id": "7", "parent": "1"}
        self.addCleanup(serve.IDLE_SINCE.pop, "app", None)
        serve.IDLE_SINCE["app"] = 0.0  # held long enough: the claim reaches the overlap loop
        with mock.patch.object(serve, "held_work", return_value=[job]), \
                mock.patch.object(serve, "cached_runs_on", return_value=None), \
                mock.patch.object(serve.board, "heavy_cap_reason", return_value=None), \
                mock.patch.object(serve, "shop_may_send", return_value=False), \
                mock.patch.object(serve.board, "finish_first", return_value=False), \
                mock.patch.object(serve.board, "live_sessions", return_value=0), \
                mock.patch.object(serve.board, "machine_ok", return_value=None), \
                mock.patch.object(serve, "launched_since", return_value=False), \
                mock.patch.object(serve, "busy_jobs", return_value=[("9", ["a.py"])]), \
                mock.patch.object(serve.board, "child_files", return_value=["a.py"]), \
                mock.patch.object(serve.board, "overlap_gate", return_value="gate"), \
                mock.patch.object(serve.board, "note_queue_gate", side_effect=slow_note), \
                mock.patch.object(serve.board, "log_process") as log, \
                mock.patch.object(serve.time, "time", return_value=10 ** 6), \
                mock.patch.object(serve.time, "monotonic", side_effect=lambda: now[0]):
            self.assertIs(getattr(serve.idle_claim, "__wrapped__", serve.idle_claim)("app", "/tmp/scrum-2828", [job]), False)
        log.assert_called_once_with("Watchdog", "slow step", step="idle_claim", call="overlap_note", project="app",
                                    secs=35, n=1, total=35)
        self.assertNotIn("untimed", log.call_args.kwargs)


class IdleClaimReadingsOncePerPassTest(unittest.TestCase):
    """Job 2926: idle_claim runs in board.machine_readings(), and budget_gate runs inside the timed take_room_note call, so
    several ready jobs refused by take_room read free RAM once per pass, never once per job (slow step up to 110 s)."""

    def run_pass(self, now):
        jobs = [{"id": str(n), "parent": "1"} for n in (7, 8, 9)]
        reads = []

        def free_ram(*a, **kw):
            reads.append(a)
            now[0] += 35.0
            return mock.Mock(stdout="System-wide memory free percentage: 60%\n")
        self.addCleanup(serve.IDLE_SINCE.pop, "app", None)
        serve.IDLE_SINCE["app"] = 0.0
        env = {k: v for k, v in os.environ.items() if k != "SCRUM_FREE_RAM"}
        patches = [mock.patch.dict(os.environ, env, clear=True),
                   mock.patch.object(serve, "held_work", return_value=jobs),
                   mock.patch.object(serve, "cached_runs_on", return_value=None),
                   mock.patch.object(serve.board, "heavy_cap_reason", return_value=None),
                   mock.patch.object(serve, "shop_may_send", return_value=False),
                   mock.patch.object(serve.board, "finish_first", return_value=False),
                   mock.patch.object(serve.board, "live_sessions", return_value=0),
                   mock.patch.object(serve.board, "machine_ok", return_value=None),
                   mock.patch.object(serve, "launched_since", return_value=False),
                   mock.patch.object(serve, "busy_jobs", return_value=[]),
                   mock.patch.object(serve.board, "child_files", return_value=["a.py"]),
                   mock.patch.object(serve, "cpu_first_pass", return_value=None),
                   mock.patch.object(serve, "cpu_hot", return_value=False),
                   mock.patch.object(serve, "take_room", return_value=False),
                   mock.patch.object(serve, "solo_only", return_value=False),
                   mock.patch.object(serve, "SOLO_HOLDER", None), mock.patch.object(serve, "MACHINE_WHY", None),
                   mock.patch.object(serve.board, "light_job", return_value=False),
                   mock.patch.object(serve.board, "note_queue_gate"),
                   mock.patch.object(serve.board, "log_process"),
                   mock.patch.object(serve.board.subprocess, "run", side_effect=free_ram),
                   mock.patch.object(serve.time, "time", return_value=10 ** 6),
                   mock.patch.object(serve.time, "monotonic", side_effect=lambda: now[0])]
        with contextlib.ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            self.assertIs(serve.idle_claim("app", "/tmp/scrum-2926", jobs), False)
        return [r for r in reads if r and r[0] == ["/usr/bin/memory_pressure"]]

    def test_refused_ready_jobs_read_free_ram_once(self):
        self.assertLessEqual(len(self.run_pass([1000.0])), 1)

class BoardGateMemoTest(unittest.TestCase):
    """Job 3085: one board.json build reads each job's gate entries once, and times the per-job work that was untimed."""

    def build(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        jobs = [{"id": f"90{i}", "stage": "waiting", "play_queued": "2026-01-01T00:00:00+00:00",
                 "queued_launch": {"stage": "waiting", "action": "start"}} for i in range(3)]
        for j in jobs:
            (root / "jobs" / j["id"]).mkdir(parents=True)
            (root / "jobs" / j["id"] / "current-gates.json").write_text('{"cpu_load": %d}' % int(time.time()))
        calls, reads = [], []
        real = serve._read_current_gates
        patches = [mock.patch.object(serve, "cached_board", return_value={"jobs": jobs}),
                   mock.patch.object(serve, "job_costs", return_value={}),
                   mock.patch.object(serve, "activity", return_value=None),
                   mock.patch.object(serve, "cached_runs_on", return_value=None),
                   mock.patch.object(serve, "checkout_alert", return_value=None),
                   mock.patch.object(serve, "machine_alerts", return_value=(None, None)),
                   mock.patch.object(serve, "digest_alerts", return_value=[]),
                   mock.patch.object(serve, "reply_alerts", return_value=[]),
                   mock.patch.object(serve, "e2e_full_record", return_value=None),
                   mock.patch.object(serve, "ui_sweep_record", return_value=None),
                   mock.patch.object(serve, "auto_off", return_value=None),
                   mock.patch.object(serve, "claim_hold_text", return_value=None),
                   mock.patch.object(serve, "HELD_BY_CACHE", {}),
                   mock.patch.object(serve, "request_timer", lambda project: serve.step_timer(calls, project)),
                   mock.patch.object(serve, "_read_current_gates", side_effect=lambda path: reads.append(str(path)) or real(path))]
        with contextlib.ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            data = serve.board_with_activity(root, "app")
        return data, calls, reads

    def test_each_job_gate_file_is_read_once_per_build(self):
        data, _, reads = self.build()
        self.assertEqual(len(reads), 3, reads)
        self.assertEqual(len(set(reads)), 3)
        self.assertEqual([j["heldBy"] for j in data["jobs"]], ["cpu_load"] * 3)
        self.assertTrue(all("cpuHeldSecs" in j for j in data["jobs"]))

    def test_gate_entries_without_a_memo_reads_every_call(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "jobs" / "901").mkdir(parents=True)
            (Path(tmp) / "jobs" / "901" / "current-gates.json").write_text('{"cpu_load": %d}' % int(time.time()))
            with mock.patch.object(serve, "_read_current_gates", wraps=serve._read_current_gates) as read:
                serve.gate_entries(Path(tmp), {"id": "901"})
                serve.gate_entries(Path(tmp), {"id": "901"})
        self.assertEqual(read.call_count, 2)

    def test_untimed_per_job_work_is_named(self):
        _, calls, _ = self.build()
        names = {c[1] for c in calls}
        self.assertTrue({"routing_log", "resumable", "held_by", "cpu_held"} <= names, names)

