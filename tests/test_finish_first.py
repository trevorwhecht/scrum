"""Job 971: finish the task at hand before new work. No automatic new claim (backlog next, a Run-all or BigBoy child,
auto-continue, wake) in any project while a job anywhere waits on the Check or E2E queue, or a stalled job waits on
the machine gate; a stalled job whose own idle session is in the CPU load resumes past the cpu_load gate."""
import json, os, sys, tempfile, time, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "trevskills-scrum"))
os.environ["SCRUM_MUTE"] = "1"
os.environ["SCRUM_FREE_RAM"] = "100"
os.environ["SCRUM_VM_PRESSURE"] = "1"
os.environ["SCRUM_COOLDOWN"] = os.path.join(os.devnull, "no-cooldown")
os.environ["SCRUM_SWAP_PCT"] = "1"
os.environ["SCRUM_CPU_BUSY_PCT"] = "1"
os.environ["SCRUM_CPU_LOAD_PCT"] = "1"
os.environ["SCRUM_NET_UP"] = "1"  # the network lookup passes unless a test says so; no test resolves api.anthropic.com
os.environ["SCRUM_FREE_DISK_GB"] = "1000"
os.environ["SCRUM_SWAP_LOG"] = os.path.join(tempfile.mkdtemp(), "swap.json")
os.environ["SCRUM_HELD_INLINE"] = "1"  # note_held writes in line, as tests/test_serve.py sets
os.environ["SCRUM_PS"] = os.devnull
os.environ["SCRUM_IDLE_CLEANUP"] = "0"
os.environ.setdefault("SCRUM_PULSE", os.path.join(tempfile.mkdtemp(), "pulse.log"))
os.environ.setdefault("SCRUM_USAGE", os.path.join(os.devnull, "no-usage.json"))
import board  # noqa: E402
import serve  # noqa: E402

HOLD_E2E = "finishing work in flight first: other/050-queued waits on the E2E queue"


class FinishFirst(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.repo, self.other = base / "repo", base / "other"
        self.root = self.repo / "scrum"
        for r in (self.repo, self.other):
            (r / "scrum" / "jobs").mkdir(parents=True)
        (self.other / "scrum" / "board.json").write_text(json.dumps({"jobs": []}))
        reg = base / "projects.json"
        reg.write_text(json.dumps([str(self.repo), str(self.other)]))
        env = mock.patch.dict(os.environ, SCRUM_REGISTRY=str(reg), SCRUM_USAGE=str(base / "no-usage.json"))
        env.start()
        self.addCleanup(env.stop)
        guard = mock.patch.object(board, "merge_refusal", return_value=None)
        guard.start()
        self.addCleanup(guard.stop)
        play = mock.patch.object(board, "play")
        play.start()
        self.addCleanup(play.stop)

    # --- fixtures ---
    def other_jobs(self, *jobs):
        (self.other / "scrum" / "board.json").write_text(json.dumps({"jobs": list(jobs)}))

    def jobs(self):
        return {j["id"]: j for j in board.read_board(self.root)["jobs"]}

    def runall(self, n=2):
        (self.root / "backlog.md").write_text("".join(f"- [ ] item {chr(97 + i)}\n" for i in range(n)))
        out = board.cmd_runall_start(self.root)
        with board.locked_board(self.root) as b:  # past BigBoy step 2, as `ready --specs-done` leaves it (job 1275)
            board.find(b, out["id"]).pop("childSpecs", None)
        for i, k in enumerate(out["children"]):
            (self.root / "jobs" / k).mkdir(parents=True, exist_ok=True)
            (self.root / "jobs" / k / "spec.md").write_text(f"# x\n## Likely files\n- `src/f{i}.py`: why\n")
        return out["id"], out["children"]

    # --- (a) the hold ---
    @mock.patch.object(board, "MAX_YOUNG_SESSIONS", 4)  # a heavy start counts 2 young
    def test_queue_wait_in_another_project_holds_child_claims(self):
        parent, (a, b) = self.runall()
        self.other_jobs({"id": "050-queued", "stage": "check", "reason": "waiting: E2E queue (lock busy)"})
        self.assertEqual(board.finish_first(self.root), HOLD_E2E)
        out = board.cmd_ready(self.root, parent)
        self.assertEqual(out["ready"], [])
        self.assertEqual(out["held"], HOLD_E2E)
        jobs = self.jobs()
        self.assertEqual((jobs[a]["stage"], jobs[b]["stage"]), ("waiting", "waiting"))
        self.assertEqual((jobs[parent]["stage"], jobs[parent]["reason"]), ("running", "waiting: " + HOLD_E2E))
        self.other_jobs({"id": "050-queued", "stage": "done"})
        self.assertIsNone(board.finish_first(self.root))
        self.assertEqual(board.cmd_ready(self.root, parent)["ready"], [a, b], "claims again once the queue wait ends")

    @mock.patch.object(board, "MAX_YOUNG_SESSIONS", 4)  # a heavy start counts 2 young
    def test_trevor_click_claims_past_the_hold(self):
        parent, (a, b) = self.runall()
        self.other_jobs({"id": "050-queued", "stage": "check", "reason": "waiting: Check queue (lock busy)"})
        self.assertEqual(board.cmd_ready(self.root, parent, manual=True)["ready"], [a, b])

    @mock.patch.object(board, "MAX_YOUNG_SESSIONS", 4)
    def test_fable_overnight_child_waits_for_night(self):
        parent, (a, b) = self.runall()
        (self.root / "jobs" / a / "feature.md").write_text("# a\nComplex: yes — Trevor: Fable overnight.\n")
        with mock.patch.object(board, "fable_night", return_value=False):
            self.assertEqual(board.cmd_ready(self.root, parent)["ready"], [b], "by day only the unmarked child claims")
            self.assertEqual(self.jobs()[a]["stage"], "waiting")
        with mock.patch.object(board, "fable_night", return_value=True):
            self.assertEqual(board.cmd_ready(self.root, parent)["ready"], [a], "at 22:00 it claims")

    def test_stalled_check_wait_holds_backlog_next_not_run_now(self):
        (self.root / "backlog.md").write_text("- [ ] Alpha\n- [ ] Beta\n")
        self.other_jobs({"id": "050-queued", "stage": "check", "stalled": True,
                         "reason": "stalled: waiting on the Check queue after two lock waits"})
        with self.assertRaises(SystemExit) as e:
            board.cmd_next(self.root)
        self.assertEqual(str(e.exception), "finishing work in flight first: other/050-queued waits on the Check queue: "
                                           "no new backlog claim. It claims again once that job moves on.")
        self.assertEqual((self.root / "backlog.md").read_text(), "- [ ] Alpha\n- [ ] Beta\n")
        self.assertEqual(board.cmd_next(self.root, 1)["feature"], "Beta", "Run now still claims")

    def test_build_queue_wait_holds_backlog_next(self):
        (self.root / "backlog.md").write_text("- [ ] Alpha\n")
        self.other_jobs({"id": "050-queued", "stage": "check", "reason": "waiting: Build queue"})
        with self.assertRaises(SystemExit) as e:
            board.cmd_next(self.root)
        self.assertEqual(str(e.exception), "finishing work in flight first: other/050-queued waits on the Build queue: "
                                           "no new backlog claim. It claims again once that job moves on.")
        self.assertEqual((self.root / "backlog.md").read_text(), "- [ ] Alpha\n")

    def test_paused_and_needs_human_never_hold(self):
        self.other_jobs({"id": "050-paused", "stage": "check", "paused": True, "reason": "waiting: E2E queue"},
                        {"id": "051-human", "stage": "needs-human", "reason": "stalled in build: no output"},
                        {"id": "052-paused-stall", "stage": "build", "stalled": True, "paused": True,
                         "reason": "stalled: waiting on the E2E queue"})
        with mock.patch.dict(os.environ, SCRUM_FREE_RAM="10"):
            self.assertIsNone(board.finish_first(self.root))

    def test_stalled_job_on_machine_gate_holds(self):
        self.other_jobs({"id": "060-stall", "stage": "build", "stalled": True,
                         "reason": "stalled: no board update for 30 min and no live session"})
        self.assertIsNone(board.finish_first(self.root), "the machine has room: auto_resume restarts it first")
        with mock.patch.dict(os.environ, SCRUM_FREE_RAM="10"):
            self.assertEqual(board.finish_first(self.root),
                             "finishing work in flight first: other/060-stall waits to resume (free RAM 10% (< 20%))")
        self.other_jobs({"id": "060-stall", "stage": "build", "stalled": True, "reason": "stalled: x",
                         "queued_launch": {"action": "resume", "prompt": "p", "stage": "build"}})
        self.assertEqual(board.finish_first(self.root),
                         "finishing work in flight first: other/060-stall waits to resume (its launch is queued)")

    def test_heavy_park_never_holds_finish_first(self):
        """Job 3172: a job parked for a heavy slot waits on another job, not the machine, so it holds no new claim."""
        job = {"id": "060-heavy", "stage": "build", "stalled": True, "reason": board.STALL + board.HEAVY_PARK}
        self.other_jobs(job)
        self.assertIs(board.resume_waits(job, {}), False)
        with mock.patch.dict(os.environ, SCRUM_FREE_RAM="10"):  # a machine wait would hold: this one never does
            self.assertIsNone(board.finish_first(self.root))
        self.other_jobs(dict(job, reason="stalled: no board update for 30 min and no live session"))
        with mock.patch.dict(os.environ, SCRUM_FREE_RAM="10"):
            self.assertIsNotNone(board.finish_first(self.root), "control: a plain stall under the same RAM holds")

    def test_stalled_child_of_idle_parent_never_holds(self):
        self.other_jobs({"id": "070-parent", "stage": "running", "lane": "runall", "paused": True},
                        {"id": "071-kid", "parent": "070-parent", "stage": "build", "stalled": True, "reason": "stalled: x"})
        with mock.patch.dict(os.environ, SCRUM_FREE_RAM="10"):
            self.assertIsNone(board.finish_first(self.root))

    # --- (c) the solo reservation (job 1361) ---
    SOLOWAIT = "stalled: waiting for a solo run: failed under machine load 3 times"

    @mock.patch.object(board, "MAX_YOUNG_SESSIONS", 4)  # a heavy start counts 2 young
    def test_solo_run_in_another_project_holds_claims(self):
        parent, (a, b) = self.runall()
        self.other_jobs({"id": "090-solo", "stage": "build", "soloRun": "build", "soloAt": board.now()})
        hold = "finishing work in flight first: other/090-solo runs alone"
        self.assertEqual(board.finish_first(self.root), hold)
        out = board.cmd_ready(self.root, parent)
        self.assertEqual(out["ready"], [])
        self.assertEqual(out["held"], hold)
        self.assertEqual(serve.held_gate(hold), "finish_first")
        jobs = self.jobs()
        self.assertEqual((jobs[a]["stage"], jobs[b]["stage"]), ("waiting", "waiting"))

    def test_solo_wait_holds_claims_not_resumes(self):
        self.other_jobs({"id": "091-wait", "stage": "check", "stalled": True, "reason": self.SOLOWAIT,
                         "loadWaits": 3, "loadSolo": 1})
        self.assertIsNone(board.resume_gate(self.other / "scrum", {"id": "x", "stage": "check"}), "the machine has room")
        self.assertEqual(board.finish_first(self.root),
                         "finishing work in flight first: other/091-wait waits for a solo run")
        self.assertIsNone(board.solo_hold(waiting=False))
        self.assertEqual(board.solo_hold(), "other/091-wait waits for a solo run")

    def test_solo_wait_blocked_by_overlap_holds_no_claims(self):
        """2026-12-30: a waiter overlapping shop jobs could not start, yet held every claim on the Mac all night."""
        wait = {"id": "091-wait", "stage": "check", "stalled": True, "reason": self.SOLOWAIT, "loadWaits": 3, "loadSolo": 1}
        self.other_jobs(wait)
        with mock.patch.object(board, "resume_blocker", return_value="overlaps 092-shop"):
            self.assertIsNone(board.solo_hold())
            self.assertIsNone(board.finish_first(self.root))
            self.other_jobs(dict(wait, soloRun="check", soloAt=board.now()))
            self.assertEqual(board.solo_hold(), "other/091-wait runs alone", "a run already reserved still holds")

    def test_solo_hold_resolves_each_project_once(self):
        """Job 3186: solo_hold caches each registered project's resolved scrum path; a newly registered project is still seen."""
        board.SCRUM_PATHS.clear()
        real, seen = Path.resolve, []

        def counting(p, *a, **k):
            seen.append(str(p))
            return real(p, *a, **k)
        with mock.patch.object(Path, "resolve", counting):
            board.solo_hold(waiting=False)
            board.solo_hold(waiting=False)
        mine = [s for s in seen if s.endswith("scrum") and ("repo" in s or "other" in s)]
        self.assertEqual(len(mine), 2, mine)  # repo/scrum and other/scrum, once each across both calls
        third = self.other.parent / "third"
        (third / "scrum" / "jobs").mkdir(parents=True)
        (third / "scrum" / "board.json").write_text(json.dumps({"jobs": [
            {"id": "093-solo", "stage": "build", "soloRun": "build", "soloAt": board.now()}]}))
        reg = Path(os.environ["SCRUM_REGISTRY"])
        reg.write_text(json.dumps([str(self.repo), str(self.other), str(third)]))
        self.assertEqual(board.solo_hold(waiting=False), "third/093-solo runs alone")

    def test_solo_run_ends_with_its_stage_or_cap(self):
        fresh = board.now()
        old = (datetime.now(timezone.utc) - timedelta(seconds=board.SOLO_RUN_MAX_S + 60)).isoformat(timespec="seconds")
        live = {"id": "092-solo", "stage": "build", "soloRun": "build", "soloAt": fresh}
        self.other_jobs(live)
        self.assertEqual(board.solo_hold(), "other/092-solo runs alone", "the live holder, as a baseline")
        self.other_jobs(dict(live, stalled=True, reason=self.SOLOWAIT))
        self.assertEqual(board.solo_hold(), "other/092-solo runs alone", "resumed, its session has not cleared the stall")
        for name, job in [("paused", dict(live, paused=True)),
                          ("needs-human", dict(live, stage="needs-human", soloRun="needs-human")),
                          ("done", dict(live, stage="done", soloRun="done")),
                          ("aborted", dict(live, stage="aborted", soloRun="aborted")),
                          ("other stall", dict(live, stalled=True, reason="stalled: no live session")),
                          ("old", dict(live, soloAt=old)),
                          ("malformed", dict(live, soloAt="yesterday")),
                          ("moved on", dict(live, stage="check"))]:
            self.other_jobs(job)
            self.assertIsNone(board.solo_hold(), name)
        (self.root / "board.json").write_text(json.dumps({"jobs": [live]}))
        board.cmd_set(self.root, "092-solo", ["stage=review"])
        job = self.jobs()["092-solo"]
        self.assertNotIn("soloRun", job)
        self.assertNotIn("soloAt", job)

    def test_mark_solo_run_sets_stage_and_time(self):
        (self.root / "board.json").write_text(json.dumps({"jobs": [
            {"id": "093-wait", "stage": "check", "stalled": True, "reason": self.SOLOWAIT}]}))
        board.mark_solo_run(self.root, "093-wait")
        job = self.jobs()["093-wait"]
        self.assertEqual(job["soloRun"], "check")
        self.assertLess(abs(datetime.fromisoformat(job["soloAt"]).timestamp() - time.time()), 60)
        self.assertEqual(board.solo_hold(), "repo/093-wait runs alone")

    # --- (b) own idle session under the cpu_load gate ---
    def live_idle(self):
        return {"id": "080-idle", "stage": "build", "stalled": True,
                "reason": "stalled: no board or job-dir change for 2 h (session alive but idle)"}

    def test_resume_gate_skips_cpu_load_for_own_idle_session(self):
        cpu = f"CPU load 400% of {os.cpu_count()} cores (> 300%)"
        plain = {"id": "081-dead", "stage": "build", "stalled": True, "reason": "stalled: no live session"}
        with mock.patch.dict(os.environ, SCRUM_CPU_LOAD_PCT="400"):
            with mock.patch.object(board, "session_alive_fn", return_value=lambda j: True):
                self.assertIsNone(board.resume_gate(self.root, self.live_idle()))
                self.assertEqual(board.resume_gate(self.root, plain), cpu, "no live idle session: the gate holds")
                with mock.patch.dict(os.environ, SCRUM_FREE_RAM="10"):
                    self.assertEqual(board.resume_gate(self.root, self.live_idle()), "free RAM 10% (< 20%)")
                self.assertEqual(board.machine_ok(self.root, claim=True), cpu, "a new claim still waits on the load")
            with mock.patch.object(board, "session_alive_fn", return_value=lambda j: False):
                self.assertEqual(board.resume_gate(self.root, self.live_idle()), cpu, "its session died meanwhile")

    def approved_stall(self, jid, verdict="APPROVE", stage="merging"):
        (self.root / "jobs" / jid).mkdir(parents=True, exist_ok=True)
        if verdict:
            (self.root / "jobs" / jid / "decision.md").write_text(f"{verdict}\n")
        return {"id": jid, "stage": stage, "stalled": True, "reason": "stalled: no live session"}

    def test_resume_gate_skips_cpu_load_for_an_approved_stall(self):
        """Job 2480: APPROVE at review or later skips the CPU hold; REWORK, no decision.md, an earlier stage and low RAM do not."""
        cpu = f"CPU load 400% of {os.cpu_count()} cores (> 300%)"
        with mock.patch.dict(os.environ, SCRUM_CPU_LOAD_PCT="400"), \
                mock.patch.object(board, "session_alive_fn", return_value=lambda j: False):
            self.assertIsNone(board.resume_gate(self.root, self.approved_stall("090-ok")))
            self.assertEqual(board.resume_gate(self.root, self.approved_stall("091-rw", "REWORK")), cpu)
            self.assertEqual(board.resume_gate(self.root, self.approved_stall("092-none", None)), cpu)
            self.assertEqual(board.resume_gate(self.root, self.approved_stall("093-early", stage="build")), cpu)
            with mock.patch.dict(os.environ, SCRUM_FREE_RAM="10"):
                self.assertEqual(board.resume_gate(self.root, self.approved_stall("090-ok")), "free RAM 10% (< 20%)")

    def test_auto_resume_spends_the_one_slot_on_the_approved_stall(self):
        jobs = [self.approved_stall("094-heavy", None, "build"), self.approved_stall("095-approved")]
        with mock.patch.object(serve, "resume_job") as resume, mock.patch.object(serve, "running", return_value=False), \
                mock.patch.object(serve, "resume_refusal", return_value=None), \
                mock.patch.object(serve, "take_room", side_effect=[True, False]):
            serve.AUTO_RESUME.clear(); serve.STALL_RESUMED.clear(); serve.MASS_SPENT.clear()
            serve.auto_resume("repo", self.root, jobs)
        self.assertEqual([c.args[2]["id"] for c in resume.call_args_list], ["095-approved"])
        self.assertEqual((self.root / "jobs" / "094-heavy" / "stall-holds.txt").read_text(), "resume_room\n")

    def test_resume_refusal_lets_own_idle_session_resume(self):
        with mock.patch.dict(os.environ, SCRUM_CPU_LOAD_PCT="400"), \
                mock.patch.object(board, "session_alive_fn", return_value=lambda j: True):
            self.assertIsNone(serve.resume_refusal("repo", self.root, self.live_idle()))
            self.assertTrue(serve.resume_refusal("repo", self.root, dict(self.live_idle(), reason="stalled: x"))
                            .startswith("waiting: CPU load 400%"))
            self.other_jobs(self.live_idle())
            self.assertIsNone(board.finish_first(self.root), "a resume that passes holds no claim")

    # --- (e) the time limit and light claims (job 3171) ---
    NOW = 1_800_000_000.0

    def stamp(self, ago):
        return datetime.fromtimestamp(self.NOW - ago, timezone.utc).isoformat()

    def clock(self):
        return mock.patch.object(board.time, "time", return_value=self.NOW)

    def own_jobs(self, *jobs):
        (self.root / "board.json").write_text(json.dumps({"jobs": list(jobs)}))

    def test_flight_wait_secs_and_unreadable_time_still_holds(self):
        with self.clock():
            self.assertEqual(board.flight_wait_secs({"updatedAt": self.stamp(120)}), 120)
            self.assertEqual(board.flight_wait_secs({"updatedAt": self.stamp(120), "play_queued": self.stamp(900)}), 900)
            self.assertEqual(board.flight_wait_secs({"updatedAt": self.stamp(900), "play_queued": self.stamp(120)}), 900)
            self.assertEqual(board.flight_wait_secs({"play_queued": self.stamp(30)}), 30)
            self.assertIsNone(board.flight_wait_secs({}))
            self.assertIsNone(board.flight_wait_secs({"updatedAt": "junk", "play_queued": None}))
            queued = {"id": "050-queued", "stage": "check", "reason": "waiting: E2E queue (lock busy)"}
            self.other_jobs(dict(queued, updatedAt="junk"))
            self.assertEqual(board.finish_first(self.root), HOLD_E2E)
            self.assertEqual(board.finish_first(), HOLD_E2E)
            self.other_jobs(dict(queued, updatedAt=self.stamp(601)))
            self.assertIsNone(board.finish_first(), "no root: every board is another project")

    def test_old_queue_wait_holds_only_its_own_project(self):
        waits = (("E2E", "check", False, "waiting: E2E queue (lock busy)"),
                 ("Check", "check", False, "waiting: Check queue"),
                 ("Build", "check", False, "waiting: Build queue"),
                 ("E2E", "build", True, "stalled: waiting on the E2E queue"),
                 ("Check", "check", True, "stalled: waiting on the Check queue"))
        with self.clock():
            for queue, stage, stalled, reason in waits:
                with self.subTest(queue=queue, reason=reason):
                    job = {"id": "050-queued", "stage": stage, "stalled": stalled, "reason": reason}
                    self.other_jobs(dict(job, updatedAt=self.stamp(599)))
                    self.assertEqual(board.finish_first(self.root),
                                     f"finishing work in flight first: other/050-queued waits on the {queue} queue")
                    self.other_jobs(dict(job, updatedAt=self.stamp(601)))
                    self.assertIsNone(board.finish_first(self.root))
                    self.other_jobs()
                    self.own_jobs(dict(job, updatedAt=self.stamp(601)))
                    self.assertEqual(board.finish_first(self.root),
                                     f"finishing work in flight first: repo/050-queued waits on the {queue} queue")
                    self.own_jobs()

    def test_old_resume_wait_holds_only_its_own_project(self):
        job = {"id": "060-stall", "stage": "build", "stalled": True, "reason": "stalled: x"}
        with self.clock(), mock.patch.object(board, "resume_gate", return_value="free RAM 10%") as gate:
            self.other_jobs(dict(job, updatedAt=self.stamp(599)))
            self.assertEqual(board.finish_first(self.root),
                             "finishing work in flight first: other/060-stall waits to resume (free RAM 10%)")
            gate.reset_mock()
            self.other_jobs(dict(job, updatedAt=self.stamp(601)))
            self.assertIsNone(board.finish_first(self.root))
            gate.assert_not_called()
            self.other_jobs()
            self.own_jobs(dict(job, updatedAt=self.stamp(601)))
            self.assertEqual(board.finish_first(self.root),
                             "finishing work in flight first: repo/060-stall waits to resume (free RAM 10%)")

    def test_light_claim_passes_queue_and_resume_waits_only(self):
        queued = {"id": "050-queued", "stage": "check", "reason": "waiting: E2E queue (lock busy)"}
        stall = {"id": "060-stall", "stage": "build", "stalled": True, "reason": "stalled: x"}
        with self.clock(), mock.patch.object(board, "resume_gate", return_value="free RAM 10%"):
            for ago in (10, 601):
                for where in (self.other_jobs, self.own_jobs):
                    for job in (queued, stall):
                        with self.subTest(ago=ago, where=where.__name__, job=job["id"]):
                            self.other_jobs()
                            self.own_jobs()
                            where(dict(job, updatedAt=self.stamp(ago)))
                            self.assertIsNone(board.finish_first(self.root, light=True))
            self.own_jobs()
            self.other_jobs(dict(queued, updatedAt=self.stamp(10)),
                            {"id": "070-hand", "stage": "spec", "play_queued": self.stamp(10), "started_by": "hand",
                             "queued_launch": {"action": "start", "prompt": "p", "stage": "spec"}})
            self.assertEqual(board.finish_first(self.root, light=True),
                             "finishing work in flight first: other/070-hand hand start is queued")
            self.other_jobs({"id": "090-solo", "stage": "build", "soloRun": "build", "soloAt": self.stamp(10)})
            self.assertEqual(board.finish_first(self.root, light=True),
                             "finishing work in flight first: other/090-solo runs alone")

    def test_cmd_next_claims_a_light_line_past_the_hold(self):
        (self.root / "backlog.md").write_text("- [ ] [8] Heavy one\n- [ ] [1] Light one\n")
        self.other_jobs({"id": "050-queued", "stage": "check", "reason": "waiting: E2E queue (lock busy)"})
        self.assertEqual(board.cmd_next(self.root)["feature"], "Light one")
        left = (self.root / "backlog.md").read_text()
        self.assertIn("- [ ] [8] Heavy one\n", left)
        with self.assertRaises(SystemExit) as e:
            board.cmd_next(self.root)
        self.assertEqual(str(e.exception), HOLD_E2E + ": no new backlog claim. It claims again once that job moves on.")
        self.assertEqual((self.root / "backlog.md").read_text(), left)
        (self.root / "backlog.md").write_text("- [ ] [1] Light two\n")
        self.other_jobs({"id": "090-solo", "stage": "build", "soloRun": "build", "soloAt": board.now()})
        with self.assertRaises(SystemExit) as e:
            board.cmd_next(self.root)
        self.assertIn("other/090-solo runs alone", str(e.exception), "a solo run holds light lines too")

    def lane(self, job_id, lane):
        with board.locked_board(self.root) as b:
            board.find(b, job_id)["lane"] = lane

    @mock.patch.object(board, "MAX_YOUNG_SESSIONS", 4)  # a heavy start counts 2 young
    def test_cmd_ready_starts_only_light_children_past_the_hold(self):
        parent, (a, b) = self.runall()
        self.lane(b, "fast")
        self.other_jobs({"id": "090-solo", "stage": "build", "soloRun": "build", "soloAt": board.now()})
        self.assertEqual(board.cmd_ready(self.root, parent)["ready"], [], "a solo run holds light children too")
        self.other_jobs({"id": "050-queued", "stage": "check", "reason": "waiting: E2E queue (lock busy)"})
        out = board.cmd_ready(self.root, parent)
        self.assertEqual((out["ready"], out["held"]), ([b], HOLD_E2E))
        jobs = self.jobs()
        self.assertEqual((jobs[a]["stage"], jobs[b]["stage"]), ("waiting", "spec"))
        self.assertEqual((jobs[parent]["stage"], jobs[parent]["reason"]), ("running", None))
        out = board.cmd_ready(self.root, parent)
        self.assertEqual((out["ready"], out["held"]), ([], HOLD_E2E))
        self.assertEqual(self.jobs()[parent]["reason"], "waiting: " + HOLD_E2E, "no light child left: as before")

    def test_cmd_ready_light_child_that_cannot_start_is_no_candidate(self):
        parent, (a, b) = self.runall()
        self.lane(b, "fast")
        self.other_jobs({"id": "050-queued", "stage": "check", "reason": "waiting: E2E queue (lock busy)"})
        for name, extra in (("depends_on", {"depends_on": [a]}), ("setup", {"setup": "pending"}),
                            ("wake", {"wake": True}), ("paused", {"paused": True})):
            with self.subTest(name), mock.patch.object(board, "ram_room", return_value=0):
                with board.locked_board(self.root) as bd:
                    for key in ("setup", "wake", "paused"):
                        board.find(bd, b).pop(key, None)
                    board.find(bd, b).update({"depends_on": [], **extra})
                    board.find(bd, parent)["reason"] = None
                out = board.cmd_ready(self.root, parent)
                self.assertEqual((out["ready"], out["held"]), ([], HOLD_E2E))
                self.assertEqual(self.jobs()[parent]["reason"], "waiting: " + HOLD_E2E, "as with no light child")

    def test_idle_claim_keeps_a_light_waiting_child(self):
        parent, (a, b) = self.runall()
        self.lane(b, "fast")
        self.other_jobs({"id": "050-queued", "stage": "check", "reason": "waiting: E2E queue"})
        jobs = list(self.jobs().values())
        with mock.patch.object(serve, "spawn", return_value="log") as spawn, \
                mock.patch.object(serve, "launched_since", return_value=False), \
                mock.patch.object(board, "session_alive_fn", return_value=lambda j: False), \
                mock.patch.object(serve, "IDLE_CLAIM_SECS", 0):
            serve.IDLE_SINCE.pop("repo", None)
            self.assertTrue(serve.idle_claim("repo", self.root, jobs))
        self.assertEqual([c.args[2:4] for c in spawn.call_args_list], [(b, "start")])
        self.assertEqual((self.jobs()[a]["stage"], self.jobs()[b]["stage"]), ("waiting", "spec"))

    def test_idle_claim_drops_a_light_waiting_child_during_a_solo_run(self):
        parent, (a, b) = self.runall()
        self.lane(b, "fast")
        self.other_jobs({"id": "090-solo", "stage": "build", "soloRun": "build", "soloAt": board.now()})
        with mock.patch.object(serve, "spawn") as spawn, mock.patch.object(serve, "launched_since", return_value=False), \
                mock.patch.object(serve, "IDLE_CLAIM_SECS", 0), mock.patch.object(board, "cmd_ready") as ready:
            serve.IDLE_SINCE.pop("repo", None)
            self.assertFalse(serve.idle_claim("repo", self.root, list(self.jobs().values())))
        ready.assert_not_called()
        spawn.assert_not_called()

    def parked(self):
        (self.root / "board.json").write_text(json.dumps({"jobs": [
            {"id": "001-first", "stage": "done", "updatedAt": board.now()},
            {"id": "002-heavy", "stage": "waiting", "lane": "standard", "depends_on": ["001-first"]},
            {"id": "003-light", "stage": "waiting", "lane": "fast", "depends_on": ["001-first"]}]}))
        for job_id in ("002-heavy", "003-light"):
            (self.root / "jobs" / job_id).mkdir()

    def gates(self, job_id):
        path = self.root / "jobs" / job_id / "queue-gates.txt"
        return path.read_text() if path.exists() else ""

    def test_wake_waiting_starts_a_light_job_past_the_hold(self):
        self.parked()
        self.other_jobs({"id": "050-queued", "stage": "check", "reason": "waiting: E2E queue"})
        with mock.patch.object(serve, "spawn") as spawn, mock.patch.object(board, "ram_room", return_value=2):
            serve.wake_waiting("repo", self.root)
        self.assertEqual([c.args[2] for c in spawn.call_args_list], ["003-light"])
        self.assertEqual(self.jobs()["002-heavy"]["stage"], "waiting")
        self.assertEqual((self.gates("002-heavy"), self.gates("003-light")), ("finish_first\n", ""))

    def test_wake_waiting_holds_a_light_job_during_a_solo_run(self):
        self.parked()
        self.other_jobs({"id": "090-solo", "stage": "build", "soloRun": "build", "soloAt": board.now()})
        with mock.patch.object(serve, "spawn") as spawn, mock.patch.object(board, "ram_room", return_value=2):
            serve.wake_waiting("repo", self.root)
        spawn.assert_not_called()
        self.assertEqual((self.gates("002-heavy"), self.gates("003-light")), ("finish_first\n",) * 2)

    def test_queue_ready_waiting_queues_a_light_job_past_the_hold(self):
        self.parked()
        self.other_jobs({"id": "050-queued", "stage": "check", "reason": "waiting: E2E queue"})
        self.assertEqual(serve.queue_ready_waiting("repo", self.root), ["003-light"])
        self.assertEqual((self.jobs()["002-heavy"]["stage"], self.jobs()["003-light"]["stage"]), ("waiting", "spec"))
        self.assertEqual((self.gates("002-heavy"), self.gates("003-light")), ("finish_first\n", ""))

    def test_queue_ready_waiting_holds_a_light_job_during_a_solo_run(self):
        self.parked()
        self.other_jobs({"id": "090-solo", "stage": "build", "soloRun": "build", "soloAt": board.now()})
        self.assertEqual(serve.queue_ready_waiting("repo", self.root), [])
        self.assertEqual((self.gates("002-heavy"), self.gates("003-light")), ("finish_first\n",) * 2)

    def test_cool_down_holds_a_light_job(self):
        self.parked()
        flag = self.root / "cooldown"
        flag.write_text("")
        with mock.patch.dict(os.environ, SCRUM_COOLDOWN=str(flag)), mock.patch.object(serve, "spawn") as spawn, \
                mock.patch.object(board, "ram_room", return_value=2):
            serve.wake_waiting("repo", self.root)
            self.assertEqual(serve.queue_ready_waiting("repo", self.root), [])
        spawn.assert_not_called()
        self.assertEqual({self.jobs()[k]["stage"] for k in ("002-heavy", "003-light")}, {"waiting"})

    def test_auto_continue_tick_claims_a_light_line_past_the_hold(self):
        (self.root / "project.md").write_text("- Auto continue: 1\n")
        (self.root / "backlog.md").write_text("- [ ] [1] Light one\n")
        self.other_jobs({"id": "050-queued", "stage": "check", "reason": "waiting: Check queue"})
        serve.SWEEP_SEEN.pop("repo", None)
        serve.SWEEP_HELD.discard("repo")
        with mock.patch.object(serve, "spawn") as spawn, mock.patch.object(serve, "running", return_value=False):
            serve.auto_continue_tick({"repo": False, "other": False})
        self.assertEqual([c.args[2] for c in spawn.call_args_list], ["run-all"])

    def sweep_pass(self):
        with mock.patch.object(serve, "spawn") as spawn, mock.patch.object(serve, "respawn_orphans", return_value=False), \
                mock.patch.object(serve, "cpu_hot", return_value=False):
            serve.SWEEP_TURN.pop("repo", None)
            serve._sweep_parents("repo", self.root, list(self.jobs().values()), lambda: lambda j: False, True, None,
                                 board.untimed)
        return [c.args[2] for c in spawn.call_args_list]

    @mock.patch.object(board, "MAX_YOUNG_SESSIONS", 4)  # a heavy start counts 2 young
    def test_sweep_parents_starts_a_light_child_past_the_hold(self):
        first, (a, b) = self.runall()
        (self.root / "backlog.md").write_text("- [ ] item c\n- [ ] item d\n")
        second = board.cmd_runall_start(self.root)
        with board.locked_board(self.root) as bd:
            board.find(bd, second["id"]).pop("childSpecs", None)
        c, d = second["children"]
        for i, k in enumerate((c, d)):
            (self.root / "jobs" / k).mkdir(parents=True, exist_ok=True)
            (self.root / "jobs" / k / "spec.md").write_text(f"# x\n## Likely files\n- `src/g{i}.py`: why\n")
        self.lane(d, "fast")  # only the second parent has a light child
        self.other_jobs({"id": "050-queued", "stage": "check", "reason": "waiting: E2E queue"})
        self.assertEqual(self.sweep_pass(), [d], "the first parent's hold does not skip the second's light child")
        self.assertEqual([self.jobs()[k]["stage"] for k in (a, b, c)], ["waiting"] * 3)
        with board.locked_board(self.root) as bd:  # a parent already marked as waiting on the hold
            board.find(bd, second["id"]).update(reason="waiting: " + HOLD_E2E)
            board.find(bd, d).update(stage="waiting")
        self.assertEqual(self.sweep_pass(), [d], "a stored hold reason is re-read as a light claim")

    def two_light_parents(self):
        first, (a, b) = self.runall()
        (self.root / "backlog.md").write_text("- [ ] item c\n- [ ] item d\n")
        second = board.cmd_runall_start(self.root)
        with board.locked_board(self.root) as bd:
            board.find(bd, second["id"]).pop("childSpecs", None)
        for k in (a, b, *second["children"]):
            self.lane(k, "fast")

    def test_sweep_parents_reads_one_full_hold_per_pass(self):
        self.two_light_parents()
        for name, others, room in (("solo run", [{"id": "090-solo", "stage": "build", "soloRun": "build", "soloAt": board.now()}], 2),
                                   ("ram room", [], 0)):
            self.other_jobs(*others)
            with self.subTest(name), mock.patch.object(board, "ram_room", return_value=room), \
                    mock.patch.object(board, "cmd_ready", wraps=board.cmd_ready) as ready:
                self.assertEqual(self.sweep_pass(), [])
                self.assertEqual(ready.call_count, 1, "the second parent notes the first's hold")

    def test_sweep_parents_skips_a_parent_with_no_light_child_waiting(self):
        _, (a, b) = self.runall()
        (self.root / "backlog.md").write_text("- [ ] item c\n- [ ] item d\n")
        second = board.cmd_runall_start(self.root)
        with board.locked_board(self.root) as bd:
            board.find(bd, second["id"]).pop("childSpecs", None)
            board.find(bd, second["children"][0]).update(lane="fast", stage="done")  # light, but not waiting
        self.other_jobs({"id": "050-queued", "stage": "check", "reason": "waiting: E2E queue"})
        with mock.patch.object(board, "cmd_ready", wraps=board.cmd_ready) as ready:
            self.assertEqual(self.sweep_pass(), [])
        self.assertEqual(ready.call_count, 1, "the second parent notes the first's hold")

    # --- serve.py claim paths ---
    def test_held_gate_token(self):
        self.assertEqual(serve.held_gate(HOLD_E2E), "finish_first")

    def test_wake_waiting_holds_plain_job_while_queue_waits(self):
        (self.root / "board.json").write_text(json.dumps({"jobs": [
            {"id": "001-first", "stage": "done"},
            {"id": "002-second", "stage": "waiting", "depends_on": ["001-first"]}]}))
        (self.root / "jobs" / "002-second").mkdir()
        self.other_jobs({"id": "050-queued", "stage": "check", "reason": "waiting: E2E queue"})
        with mock.patch.object(serve, "spawn") as spawn, mock.patch.object(board, "ram_room", return_value=2):
            serve.wake_waiting("repo", self.root)
            spawn.assert_not_called()
            self.assertEqual(self.jobs()["002-second"]["stage"], "waiting")
            self.assertEqual((self.root / "jobs" / "002-second" / "queue-gates.txt").read_text(), "finish_first\n")
            self.other_jobs()
            serve.wake_waiting("repo", self.root)
        self.assertEqual([c.args[2] for c in spawn.call_args_list], ["002-second"])

    def test_auto_continue_tick_starts_nothing_during_a_solo_run(self):
        (self.root / "project.md").write_text("- Auto continue: 1\n")
        (self.root / "backlog.md").write_text("- [ ] Alpha\n")
        self.other_jobs({"id": "090-solo", "stage": "build", "soloRun": "build", "soloAt": board.now()})
        with mock.patch.object(serve, "spawn") as spawn, mock.patch.object(serve, "running", return_value=False):
            serve.auto_continue_tick({"repo": False, "other": False})
            spawn.assert_not_called()
            self.other_jobs()
            serve.auto_continue_tick({"repo": False, "other": False})
        self.assertEqual([c.args[2] for c in spawn.call_args_list], ["run-all"])

    # --- (d) a hand-queued start (job 1454) ---
    def hand_start(self, **extra):
        return dict({"id": "070-hand", "stage": "spec", "play_queued": board.now(),
                     "queued_launch": {"action": "start", "prompt": "/trevskills-scrum start 070-hand", "stage": "spec"}},
                    **extra)

    @mock.patch.object(board, "MAX_YOUNG_SESSIONS", 4)  # a heavy start counts 2 young
    def test_hand_queued_start_in_another_project_holds_claims(self):
        parent, (a, b) = self.runall()
        hold = "finishing work in flight first: other/070-hand hand start is queued"
        self.other_jobs(self.hand_start(started_by="hand"))
        self.assertEqual(board.finish_first(self.root), hold)
        out = board.cmd_ready(self.root, parent)
        self.assertEqual((out["ready"], out["held"]), ([], hold))
        self.other_jobs(self.hand_start(play_queued_manual=True))
        self.assertEqual(board.finish_first(self.root), hold, "a dashboard click spawn queued")
        self.other_jobs(self.hand_start(started_by="hand"), {"id": "050-queued", "stage": "check", "reason": "waiting: Check queue"})
        self.assertEqual(board.finish_first(self.root), "finishing work in flight first: other/050-queued waits on the Check queue",
                         "the Check/E2E/Build queue hold comes first")
        self.other_jobs(self.hand_start(started_by="hand"), {"id": "090-solo", "stage": "build", "soloRun": "build",
                                                             "soloAt": board.now()})
        self.assertEqual(board.finish_first(self.root), "finishing work in flight first: other/090-solo runs alone")
        self.other_jobs({"id": "060-stall", "stage": "build", "stalled": True, "reason": "stalled: x",
                         "queued_launch": {"action": "resume", "prompt": "p", "stage": "build"}},
                        self.hand_start(started_by="hand"))
        self.assertEqual(board.finish_first(self.root), hold, "before the resume waits")

    def test_hand_start_queued_over_wait_claim_secs_stops_holding(self):
        old = (datetime.now(timezone.utc) - timedelta(seconds=board.WAIT_CLAIM_SECS + 60)).isoformat()
        self.other_jobs(self.hand_start(started_by="hand", play_queued=old))
        self.assertIsNone(board.finish_first(self.root), "16 minutes: claims run under their own gates")
        fresh = (datetime.now(timezone.utc) - timedelta(seconds=board.WAIT_CLAIM_SECS - 300)).isoformat()
        self.other_jobs(self.hand_start(started_by="hand", play_queued=fresh))
        self.assertIn("hand start is queued", board.finish_first(self.root))

    def test_wake_queued_start_never_holds(self):
        for by in ("wake", "serve", "runall"):
            self.other_jobs(self.hand_start(started_by=by))
            self.assertIsNone(board.finish_first(self.root), by)
        self.other_jobs({"id": "069-parent", "stage": "running", "lane": "runall"},
                        self.hand_start(started_by="hand", parent="069-parent", play_queued_manual=True))
        self.assertIsNone(board.finish_first(self.root), "a Run-all child")

    def test_auto_continue_tick_waits_for_hand_queued_start(self):
        (self.root / "project.md").write_text("- Auto continue: 1\n")
        (self.root / "backlog.md").write_text("- [ ] Alpha\n")
        self.other_jobs(self.hand_start(started_by="hand"))
        serve.SWEEP_SEEN.pop("repo", None)  # a sibling test's sweep would read as sweep_held here
        with mock.patch.object(serve, "spawn") as spawn, mock.patch.object(serve, "running", return_value=False):
            serve.auto_continue_tick({"repo": False, "other": False})
            spawn.assert_not_called()
            self.other_jobs(self.hand_start(started_by="hand", play_queued=None, queued_launch=None))
            serve.auto_continue_tick({"repo": False, "other": False})
        self.assertEqual([c.args[2] for c in spawn.call_args_list], ["run-all"])

    def test_idle_claim_keeps_queued_launch_drops_waiting_child(self):
        parent, (a, b) = self.runall(2)
        with board.locked_board(self.root) as bd:
            board.find(bd, b).update(stage="build", queued_launch={"action": "resume", "prompt": "p", "stage": "build"})
        self.other_jobs({"id": "050-queued", "stage": "check", "reason": "waiting: E2E queue"})
        jobs = list(self.jobs().values())
        with mock.patch.object(serve, "spawn", return_value="log") as spawn, \
                mock.patch.object(serve, "launched_since", return_value=False), \
                mock.patch.object(board, "session_alive_fn", return_value=lambda j: False), \
                mock.patch.object(serve, "IDLE_CLAIM_SECS", 0):
            serve.IDLE_SINCE.pop("repo", None)
            self.assertTrue(serve.idle_claim("repo", self.root, jobs))
        self.assertEqual([c.args[2:4] for c in spawn.call_args_list], [(b, "resume")])
        self.assertEqual(self.jobs()[a]["stage"], "waiting")


if __name__ == "__main__":
    unittest.main()
