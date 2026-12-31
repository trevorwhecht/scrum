"""Job 1454: a start Trevor or a chat queued by hand (board.hand_queued) launches before auto-resumes and new claims,
oldest play_queued first across projects (serve.hand_queue_tick), and board.finish_first holds every automatic new
claim while one is still queued."""
import io, json, os, sys, tempfile, unittest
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
os.environ["SCRUM_PS"] = os.devnull
os.environ["SCRUM_IDLE_CLEANUP"] = "0"
os.environ["SCRUM_REGISTRY"] = os.path.join(tempfile.mkdtemp(), "projects.json")
os.environ.setdefault("SCRUM_PULSE", os.path.join(tempfile.mkdtemp(), "pulse.log"))
os.environ.setdefault("SCRUM_USAGE", os.path.join(os.devnull, "no-usage.json"))
import board  # noqa: E402
import serve  # noqa: E402


def start(job_id, queued="2026-11-24T22:50:00+00:00", **extra):
    """A parentless spec-stage job with a queued `start` launch."""
    return dict({"id": job_id, "stage": "spec", "play_queued": queued,
                 "queued_launch": {"action": "start", "prompt": f"/trevskills-scrum start {job_id}", "stage": "spec"}},
                **extra)


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.a, self.b = base / "a", base / "b"
        for r in (self.a, self.b):
            (r / "scrum" / "jobs").mkdir(parents=True)
            (r / "scrum" / "board.json").write_text(json.dumps({"jobs": []}))
        reg = base / "projects.json"
        reg.write_text(json.dumps([str(self.a), str(self.b)]))
        env = mock.patch.dict(os.environ, SCRUM_REGISTRY=str(reg), SCRUM_USAGE=str(base / "no-usage.json"))
        env.start()
        self.addCleanup(env.stop)
        term = mock.patch.object(serve, "run_terminal", side_effect=AssertionError("no Terminal under test"))
        term.start()
        self.addCleanup(term.stop)
        self.addCleanup(setattr, serve, "RESUME_ROOM", None)

    def put(self, repo, *jobs):
        (repo / "scrum" / "board.json").write_text(json.dumps({"jobs": list(jobs)}))

    def jobs(self, repo):
        return {j["id"]: j for j in board.read_board(repo / "scrum")["jobs"]}


class HandQueuedTest(Base):
    def test_hand_queued_cases(self):
        root = self.a / "scrum"
        hand = start("001-hand", started_by="hand")
        clicked = start("002-click", started_by="wake", play_queued_manual=True)
        self.assertTrue(board.hand_queued(root, hand))
        self.assertTrue(board.hand_queued(root, clicked))
        for name, job in [("wake", start("010", started_by="wake")),
                          ("serve", start("011", started_by="serve")),
                          ("runall", start("012", started_by="runall")),
                          ("no started_by", start("013")),
                          ("child", dict(hand, parent="099-parent")),
                          ("clicked child", dict(clicked, parent="099-parent")),
                          ("not queued", {k: v for k, v in hand.items() if k != "play_queued"}),
                          ("no launch", {k: v for k, v in hand.items() if k != "queued_launch"}),
                          ("resume", dict(hand, queued_launch={"action": "resume", "prompt": "p", "stage": "spec"})),
                          ("moved on", dict(hand, stage="build")),
                          ("paused", dict(hand, paused=True))]:
            self.assertFalse(board.hand_queued(root, job), name)
        (root / "jobs" / "001-hand").mkdir()
        (root / "jobs" / "001-hand" / "feature.md").write_text("# x\nRuns on: shop\n")
        self.assertFalse(board.hand_queued(root, hand), "tagged Runs on shop: shop_tick sends it")


class HandQueueTickTest(Base):
    def spawned(self, spawn):
        return [(c.args[0], c.args[2], c.args[3]) for c in spawn.call_args_list]

    def test_oldest_hand_start_first_across_projects(self):
        self.put(self.a, start("001-late", "2026-11-24T22:50:00+00:00", started_by="hand"))
        self.put(self.b, start("001-early", "2026-11-24T22:45:00+00:00", play_queued_manual=True))
        with mock.patch.object(serve, "spawn", return_value="log") as spawn:
            serve.RESUME_ROOM = 1
            self.assertEqual(serve.hand_queue_tick(), {"a", "b"})
        self.assertEqual(self.spawned(spawn), [("b", "001-early", "start")])
        self.assertEqual(serve.RESUME_ROOM, 0)
        self.assertTrue(self.jobs(self.a)["001-late"].get("play_queued"), "a's start waits for the next tick")
        self.assertTrue(spawn.call_args.kwargs["manual"], "play_queued_manual stays Trevor's click")
        with mock.patch.object(serve, "spawn", return_value="log") as spawn:
            serve.RESUME_ROOM = 2
            self.assertEqual(serve.hand_queue_tick(), {"a", "b"})
        self.assertEqual(self.spawned(spawn), [("b", "001-early", "start"), ("a", "001-late", "start")])
        self.assertFalse(spawn.call_args.kwargs["manual"], "a chat's start is gated as before")

    def test_customer_waiting_hand_start_first(self):
        """Job 3158: a hand start a customer waits on goes before an older hand start in another project."""
        self.put(self.a, start("001-early", "2026-11-24T22:45:00+00:00", started_by="hand"))
        self.put(self.b, start("001-cust", "2026-11-24T22:50:00+00:00", play_queued_manual=True, customer_waiting=True))
        with mock.patch.object(serve, "spawn", return_value="log") as spawn:
            serve.RESUME_ROOM = 1
            serve.hand_queue_tick()
        self.assertEqual(self.spawned(spawn), [("b", "001-cust", "start")])

    def test_held_hand_start_keeps_claims_off(self):
        now = datetime.now(timezone.utc)  # job 1938: a wait under serve.WAIT_CLAIM_SECS keeps claims off
        self.put(self.a, start("001-held", (now - timedelta(minutes=10)).isoformat(timespec="seconds"), started_by="hand"))
        self.put(self.b, start("001-next", (now - timedelta(minutes=5)).isoformat(timespec="seconds"), started_by="hand"))
        with mock.patch.object(serve, "spawn", side_effect=[None, "log"]) as spawn:
            serve.RESUME_ROOM = 1
            self.assertEqual(serve.hand_queue_tick(), {"a", "b"})
        self.assertEqual(self.spawned(spawn), [("a", "001-held", "start"), ("b", "001-next", "start")])
        self.assertEqual(serve.RESUME_ROOM, 0, "the held start gave its room back; the next one spent it")
        self.assertTrue(self.jobs(self.a)["001-held"].get("play_queued"), "a held start stays queued")
        serve.RESUME_ROOM = None
        with self.tick_mocks() as m, mock.patch.object(serve, "spawn", return_value=None):
            serve.watchdog_tick()
            for t in list(serve.WINDOW_TICK_THREADS): t.join(30)  # job 2100: window_tick's thread
        m["wake_waiting"].assert_not_called()
        m["auto_continue_tick"].assert_not_called()

    def test_machine_refusal_starts_nothing(self):
        self.put(self.a, start("001-hand", started_by="hand"))
        with mock.patch.object(serve, "spawn", return_value="log") as spawn, \
                mock.patch.object(board, "machine_ok", return_value="free RAM 10% (< 20%)"):
            serve.RESUME_ROOM = 3
            serve.hand_queue_tick()
        spawn.assert_not_called()
        self.assertEqual(serve.RESUME_ROOM, 0)
        self.assertTrue(self.jobs(self.a)["001-hand"].get("play_queued"))

    def test_machine_refusal_notes_gate_on_later_hand_queued_jobs(self):
        """Job 2464: the refusal breaks the pass, yet the second hand-queued job's queue-gates.txt names the gate."""
        self.put(self.a, start("001-hand", "2026-11-24T22:40:00+00:00", started_by="hand"),
                 start("002-hand", "2026-11-24T22:45:00+00:00", started_by="hand"))
        for j in ("001-hand", "002-hand"):
            (self.a / "scrum" / "jobs" / j).mkdir()
        with mock.patch.object(serve, "spawn", return_value="log") as spawn, \
                mock.patch.object(board, "machine_ok", return_value="free RAM 10% (< 20%)"):
            serve.RESUME_ROOM = 3
            serve.hand_queue_tick()
        spawn.assert_not_called()
        gates = (self.a / "scrum" / "jobs" / "002-hand" / "queue-gates.txt")
        self.assertTrue(gates.exists() and gates.read_text().strip(), "the second job names no gate")

    # --- now tasks (a task-lane start Trevor made) ---
    def now(self, job_id, queued="2026-11-24T22:50:00+00:00", **extra):
        extra.setdefault("started_by", "hand")
        return start(job_id, queued, lane="task", **extra)

    def hot(self, **env):
        """CPU busy 95% and load 600%, real machine_ok; no session alive and no RUNS left over."""
        env = dict({"SCRUM_CPU_BUSY_PCT": "95", "SCRUM_CPU_LOAD_PCT": "600", "SCRUM_FREE_RAM": "100",
                    "SCRUM_SWAP_PCT": "1", "SCRUM_VM_PRESSURE": "1", "SCRUM_FREE_DISK_GB": "1000",
                    "SCRUM_PS": os.devnull}, **env)
        for p in (mock.patch.dict(os.environ, env), mock.patch.dict(serve.RUNS, {}, clear=True),
                  mock.patch.object(board, "session_alive_fn", return_value=lambda j: False),
                  mock.patch.multiple(serve, MACHINE_WHY=None, RESUME_ONLY=None, SOLO_HOLDER=None),  # another module's leftovers
                  mock.patch("sys.stderr", new=io.StringIO())):
            p.start()
            self.addCleanup(p.stop)

    def folders(self, repo, *ids):
        for i in ids:
            (repo / "scrum" / "jobs" / i).mkdir(exist_ok=True)

    def gates(self, repo, job_id):
        path = repo / "scrum" / "jobs" / job_id / "queue-gates.txt"
        return path.read_text() if path.exists() else ""

    def gate_texts(self, repo, job_id):
        path = repo / "scrum" / "jobs" / job_id / "current-gates.json"
        return " ".join(g["text"] for g in json.loads(path.read_text()).values()) if path.exists() else ""

    def fake_session(self, root, jid, action, prompt=None, flags=(), **kw):
        proc = mock.Mock()
        proc.poll.return_value = None
        return proc, f"runs/{jid}-{action}.log"

    def test_now_task_starts_on_cpu_only_refusal(self):
        self.hot()
        self.put(self.a, self.now("001-clicked", started_by="wake", play_queued_manual=True),
                 self.now("002-hand"), start("003-build", "2026-11-24T22:55:00+00:00", started_by="hand"))
        with mock.patch.object(serve, "spawn", return_value="log") as spawn:
            serve.RESUME_ROOM = 3
            serve.hand_queue_tick()
        self.assertEqual(self.spawned(spawn), [("a", "001-clicked", "start"), ("a", "002-hand", "start")])
        self.assertEqual(serve.RESUME_ROOM, 0)
        self.assertTrue(self.jobs(self.a)["003-build"].get("play_queued"))

    def test_now_task_still_held_by_memory_swap_disk_hard_stop(self):
        cases = (("free RAM 10%", {"SCRUM_FREE_RAM": "10"}, None),  # the immediate start names it as ram_room(free=10%
                 ("memory pressure critical", {"SCRUM_VM_PRESSURE": "4"}, None),
                 ("swap used 40.0%", {"SCRUM_SWAP_PCT": "40", "SCRUM_FREE_RAM": "30"}, None),
                 ("free disk 1.0 GB", {"SCRUM_FREE_DISK_GB": "1"}, None),
                 ("usage limit test", {}, "usage limit test"))
        self.hot()
        for why, env, stop in cases:
            for path in ("queue", "immediate"):
                with self.subTest(why=why, path=path), mock.patch.dict(os.environ, env), \
                        mock.patch.object(board, "hard_stop", return_value=stop), \
                        mock.patch.object(board.subprocess, "Popen", side_effect=AssertionError("launched")):
                    serve.RUNS.clear()
                    job = self.now("001-now")
                    if path == "immediate":
                        job = {k: v for k, v in job.items() if k not in ("play_queued", "queued_launch")}
                    self.put(self.a, job)
                    self.folders(self.a, "001-now")
                    for f in (self.a / "scrum" / "jobs" / "001-now").iterdir():
                        f.unlink()
                    if path == "queue":
                        serve.RESUME_ROOM = 3
                        serve.hand_queue_tick()
                        serve.RESUME_ROOM = None
                    else:
                        self.assertIsNone(serve.spawn("a", self.a / "scrum", "001-now", "start", "p", manual=True))
                    self.assertTrue(self.jobs(self.a)["001-now"].get("play_queued"))
                    want = "ram_room(free=10%" if why == "free RAM 10%" and path == "immediate" else why
                    self.assertIn(want, self.gate_texts(self.a, "001-now"))

    def test_now_task_sorts_ahead_of_older_hand_starts(self):
        self.hot(SCRUM_CPU_BUSY_PCT="1", SCRUM_CPU_LOAD_PCT="1")
        self.put(self.a, start("001-old", "2026-11-24T22:00:00+00:00", started_by="hand"),
                 self.now("002-newer-now", "2026-11-24T22:50:00+00:00"))
        self.put(self.b, self.now("001-older-now", "2026-11-24T22:40:00+00:00"),
                 start("002-later", "2026-11-24T22:45:00+00:00", started_by="hand"))
        with mock.patch.object(serve, "spawn", return_value="log") as spawn:
            serve.hand_queue_tick()
        self.assertEqual([c.args[2] for c in spawn.call_args_list],
                         ["001-older-now", "002-newer-now", "001-old", "002-later"])
        self.put(self.a, start("001-old", "2026-11-24T22:00:00+00:00", started_by="hand"), self.now("002-newer-now"))
        self.put(self.b)
        with mock.patch.object(serve, "spawn", return_value="log") as spawn:
            serve.RESUME_ROOM = 1
            serve.hand_queue_tick()
        self.assertEqual([c.args[2] for c in spawn.call_args_list], ["002-newer-now"])

    def test_now_task_not_held_by_tick_budget_or_solo_run(self):
        self.hot(SCRUM_CPU_BUSY_PCT="1", SCRUM_CPU_LOAD_PCT="1")
        solo = (str((self.b / "scrum").resolve()), "009-solo")
        self.addCleanup(setattr, serve, "RESUME_ONLY", None)
        self.addCleanup(setattr, serve, "SOLO_HOLDER", None)
        self.addCleanup(setattr, serve, "MACHINE_WHY", None)

        def tick(room, spawned="log", ram=1, only=None, why=None, job=None):
            self.put(self.a, job or self.now("001-now"))
            self.folders(self.a, "001-now", "001-build")
            for f in (self.a / "scrum" / "jobs").glob("*/*"):
                f.unlink()
            serve.RESUME_ROOM, serve.RESUME_ONLY, serve.MACHINE_WHY = room, only, why
            serve.SOLO_HOLDER = only and only[1]
            with mock.patch.object(serve, "spawn", return_value=spawned) as spawn, \
                    mock.patch.object(board, "ram_room", return_value=ram):
                serve.hand_queue_tick()
            return spawn.call_count, serve.RESUME_ROOM

        self.assertEqual(tick(0), (1, 0), "budget spent")
        self.assertEqual(tick(0, spawned=None), (1, 0), "nothing given back beyond the budget")
        self.assertEqual(tick(1, spawned=None), (1, 1), "a taken room is given back")
        self.assertEqual(tick(2, only=solo), (1, 2), "solo_only would skip it")
        self.assertEqual(tick(0, only=solo), (1, 0), "a solo run zeroed the budget")
        self.assertEqual(tick(0, ram=0, only=solo), (0, 0))
        self.assertIn("ram_room", self.gates(self.a, "001-now"))
        self.assertNotIn("runs_alone", self.gates(self.a, "001-now"))
        self.assertNotIn("tick_budget", self.gates(self.a, "001-now"))
        self.assertEqual(tick(0, why="free RAM 10% (< 20%)"), (0, 0))
        self.assertEqual(self.gates(self.a, "001-now"), "ram\n")
        build = start("001-build", started_by="hand")
        self.assertEqual(tick(0, job=build), (0, 0))
        self.assertIn("tick_budget", self.gates(self.a, "001-build"))
        self.assertEqual(tick(2, only=solo, job=build), (0, 2))

    def test_now_task_is_only_a_start_trevor_made(self):
        root = self.a / "scrum"
        task = {"id": "001-t", "lane": "task"}
        for extra, manual, want in (({"started_by": "hand"}, False, True), ({"play_queued_manual": True}, False, True),
                                    ({"parent": "000-p", "started_by": "runall"}, True, True),
                                    ({"parent": "000-p", "started_by": "hand"}, False, False),
                                    ({"started_by": "wake"}, False, False), ({"lane": "fast", "started_by": "hand"}, True, False)):
            self.assertEqual(board.now_task(root, {**task, **extra}, manual), want, extra)

    def test_now_task_resume_keeps_the_budget_hold(self):
        self.hot(SCRUM_CPU_BUSY_PCT="1", SCRUM_CPU_LOAD_PCT="1")
        job = dict(self.now("001-now"), stage="needs-human",
                   queued_launch={"action": "approve", "prompt": "p", "stage": "needs-human"})
        self.put(self.a, job)
        self.folders(self.a, "001-now")
        with mock.patch.object(serve, "spawn", return_value="log") as spawn, \
                mock.patch.object(board, "ram_room", return_value=1):
            serve.RESUME_ROOM = 0
            self.assertEqual(serve.launch_queued("a", self.a / "scrum", job, [job]), "stop")
        spawn.assert_not_called()
        self.assertEqual(self.gates(self.a, "001-now"), "tick_budget\n")

    def test_now_task_left_behind_a_stop_names_ram_not_the_budget(self):
        self.hot(SCRUM_CPU_BUSY_PCT="1", SCRUM_CPU_LOAD_PCT="1")
        self.put(self.a, self.now("001-now", "2026-11-24T22:40:00+00:00"), self.now("002-now"))
        self.folders(self.a, "001-now", "002-now")
        self.addCleanup(setattr, serve, "SOLO_HOLDER", None)
        serve.SOLO_HOLDER = "009-solo"  # budget_gate would name runs_alone
        with mock.patch.object(serve, "spawn", return_value="log") as spawn, \
                mock.patch.object(board, "ram_room", return_value=0):
            serve.RESUME_ROOM = 0
            serve.hand_queue_tick()
        spawn.assert_not_called()
        self.assertIn("ram_room", self.gates(self.a, "002-now"))
        self.assertNotIn("runs_alone", self.gates(self.a, "002-now"))

    def test_now_task_left_behind_a_stop_is_named_beside_a_solo_holder(self):
        self.hot(SCRUM_CPU_BUSY_PCT="1", SCRUM_CPU_LOAD_PCT="1")
        self.put(self.a, self.now("001-now", "2026-11-24T22:40:00+00:00"), self.now("002-now"),
                 start("003-build", started_by="hand"))
        self.folders(self.a, "001-now", "002-now", "003-build")
        serve.RESUME_ONLY = (str((self.b / "scrum").resolve()), "009-solo")
        with mock.patch.object(serve, "spawn", return_value="log") as spawn, \
                mock.patch.object(board, "ram_room", return_value=0):
            serve.RESUME_ROOM = 1
            serve.hand_queue_tick()
        spawn.assert_not_called()
        self.assertIn("ram_room", self.gates(self.a, "002-now"))
        self.assertEqual(self.gates(self.a, "003-build"), "", "the solo run holds it, so no gate is noted")

    def child(self, job_id="002-child", **extra):
        """A Run all child Trevor clicked Start now on: board.hand_queued leaves it to play_queue_tick."""
        return self.now(job_id, parent="000-run", started_by="runall", play_queued_manual=True, **extra)

    def play(self, *jobs, room=0, only=None, holder=None, why=None, ram=1, spawned=lambda *a, **kw: "log"):
        """One play_queue_tick over `jobs`: the ids it handed to spawn, in order."""
        self.put(self.a, *jobs)
        self.folders(self.a, *(j["id"] for j in jobs))
        serve.RESUME_ROOM, serve.RESUME_ONLY, serve.SOLO_HOLDER, serve.MACHINE_WHY = room, only, holder, why
        with mock.patch.object(serve, "spawn", side_effect=spawned) as spawn, \
                mock.patch.object(board, "ram_room", return_value=ram):
            serve.play_queue_tick("a", self.a / "scrum", list(jobs))
        return [c.args[2] for c in spawn.call_args_list]

    def test_now_task_child_starts_past_a_spent_budget(self):
        self.hot(SCRUM_CPU_BUSY_PCT="1", SCRUM_CPU_LOAD_PCT="1")
        older = start("001-wake", "2026-11-24T22:00:00+00:00", started_by="wake", lane="fast")
        self.assertEqual(self.play(older, self.child()), ["002-child"])
        self.assertEqual(self.gates(self.a, "001-wake"), "tick_budget\n")
        self.assertEqual(self.gates(self.a, "002-child"), "")
        approve = self.child("003-approve")
        approve["queued_launch"]["action"] = "approve"
        self.assertEqual(self.play(older, approve, room=1), ["001-wake"], "only a start goes first")

    def test_now_task_child_starts_beside_a_solo_holder(self):
        self.hot(SCRUM_CPU_BUSY_PCT="1", SCRUM_CPU_LOAD_PCT="1")
        solo = (str((self.a / "scrum").resolve()), "009-solo")
        older = start("001-wake", "2026-11-24T22:00:00+00:00", started_by="wake")
        self.assertEqual(self.play(older, self.child(), room=1, only=solo), ["002-child"])
        holder = start("009-solo", "2026-11-24T22:00:00+00:00", started_by="wake")
        self.assertEqual(self.play(self.child(), holder, room=1, only=solo, ram=0), ["009-solo"],
                         "a now task RAM stops never ends the solo run's turn")
        self.assertIn("ram_room", self.gates(self.a, "002-child"))

    def test_now_task_child_starts_past_a_cpu_machine_hold_only(self):
        self.hot()
        for why in ("CPU load 600% of 8 cores (> 300%)", "CPU busy 95% (> 90%)"):
            self.assertEqual(self.play(self.child(), why=why), ["002-child"], why)
        self.assertEqual(self.play(self.child(), why="free RAM 10% (< 20%)"), [])
        self.assertEqual(self.gates(self.a, "002-child"), "ram\n")
        with mock.patch.dict(os.environ, SCRUM_FREE_DISK_GB="1"):
            self.assertEqual(self.play(self.child("003-disk"), why="CPU busy 95% (> 90%)"), [])
        self.assertIn("free disk 1.0 GB", self.gate_texts(self.a, "003-disk"))
        approve = self.child("004-approve")
        approve["queued_launch"]["action"] = "approve"
        self.assertEqual(self.play(approve, why="CPU busy 95% (> 90%)"), ["004-approve"], "job 3506: a clicked approve passes the CPU too")

    def test_clicked_hand_start_passes_a_cpu_only_refusal(self):
        """Job 3506: a hand-queued start Trevor clicked (not a now task) starts under CPU load and busy, also behind an
        older automatic hand start the CPU holds; a hand start nobody clicked stays held."""
        self.hot()
        auto = start("001-auto", "2026-11-24T22:40:00+00:00", started_by="hand")
        click = start("002-click", "2026-11-24T22:45:00+00:00", started_by="wake", play_queued_manual=True)
        self.put(self.a, auto, start("003-later", "2026-11-24T22:50:00+00:00", started_by="hand"))
        self.put(self.b, click)
        self.folders(self.a, "001-auto", "003-later")
        self.folders(self.b, "002-click")
        with mock.patch.object(serve, "spawn", return_value="log") as spawn:
            serve.RESUME_ROOM = 3
            self.assertEqual(serve.hand_queue_tick(), {"b"})
        self.assertEqual(self.spawned(spawn), [("b", "002-click", "start")])
        self.assertTrue(spawn.call_args.kwargs["manual"])
        self.assertTrue(self.jobs(self.a)["001-auto"].get("play_queued"), "the automatic start stays queued")
        self.assertIn("cpu_busy", self.gates(self.a, "001-auto"))
        later = self.jobs(self.a)["003-later"]
        self.assertEqual(("machine_hold" in later, self.gates(self.a, "003-later")), (False, "cpu_busy\n"),
                         "a later unclicked start is left behind the refusal, never checked again")
        for why in ("CPU load 600% of 8 cores (> 300%)", "CPU busy 95% (> 90%)"):
            with self.subTest(why=why), mock.patch.object(serve, "spawn", return_value="log") as spawn:
                serve.RESUME_ROOM, serve.MACHINE_WHY = 0, why  # watchdog_tick zeroed the budget on the CPU
                self.put(self.b, click)
                serve.hand_queue_tick()
                self.assertEqual(self.spawned(spawn), [("b", "002-click", "start")])
        with mock.patch.object(serve, "spawn", return_value="log") as spawn:
            serve.RESUME_ROOM, serve.MACHINE_WHY = 3, None
            self.put(self.b)
            serve.hand_queue_tick()
        spawn.assert_not_called()

    def test_now_task_child_left_behind_names_ram_or_the_refusal(self):
        self.hot()
        self.assertEqual(self.play(self.child(), self.child("003-child"), holder="009-solo", ram=0), [])
        self.assertIn("ram_room", self.gates(self.a, "003-child"))
        self.assertNotIn("runs_alone", self.gates(self.a, "003-child"))
        with mock.patch.dict(os.environ, SCRUM_FREE_DISK_GB="1"):
            self.assertEqual(self.play(self.child(), self.child("004-child"), why="CPU busy 95% (> 90%)"), [])
        self.assertIn("free disk 1.0 GB", self.gate_texts(self.a, "004-child"))

    def test_now_task_child_waiting_its_turn_holds_no_other_start(self):
        self.hot(SCRUM_CPU_BUSY_PCT="1", SCRUM_CPU_LOAD_PCT="1")
        self.folders(self.a, "002-child")
        board.note_queue_gate(self.a / "scrum", "002-child", "hot_mac")  # an earlier tick's hold, still fresh

        def spawned(project, root, job_id, *a, **kw):
            if job_id != "002-child":
                return "log"
            board.note_queue_gate(root, job_id, "now_task")
        other = start("003-wake", "2026-11-24T22:55:00+00:00", started_by="wake")
        self.assertEqual(self.play(self.child(), other, room=2, spawned=spawned), ["002-child", "003-wake"])

    def test_now_task_second_waits_then_starts(self):
        self.hot(SCRUM_CPU_BUSY_PCT="1", SCRUM_CPU_LOAD_PCT="1")
        alive = {"001-running"}
        self.put(self.a, {"id": "001-running", "stage": "build", "now_task": True, "lane": "task"})
        second = self.now("001-second")
        self.put(self.b, second, start("002-build", "2026-11-24T22:55:00+00:00", started_by="hand"),
                 self.now("003-chat", "2026-11-24T22:56:00+00:00"))
        self.folders(self.b, "001-second", "002-build", "003-chat")
        root = self.b / "scrum"
        with mock.patch.object(board, "session_alive_fn", return_value=lambda j: j["id"] in alive), \
                mock.patch.object(board, "spawn", side_effect=self.fake_session) as spawn:
            serve.hand_queue_tick()
            self.assertEqual([c.args[1] for c in spawn.call_args_list], ["002-build"])
            self.assertEqual(self.gates(self.b, "001-second"), "now_task\n")
            self.assertIn("a/001-running", self.gate_texts(self.b, "001-second"))
            self.assertIsNone(serve.spawn("b", root, "003-chat", "start", "p", manual=True))
            self.assertIn("now_task", self.gates(self.b, "003-chat"))
            # cpu_first never names it, even when its CPU gate held it earlier
            board.note_queue_gate(root, "001-second", "cpu_load(600%)")
            self.assertIsNone(serve.cpu_first())
            alive.clear()
            serve.hand_queue_tick()
        self.assertIn("001-second", [c.args[1] for c in spawn.call_args_list])
        self.assertTrue(self.jobs(self.b)["001-second"].get("now_task"))
        self.assertFalse(self.jobs(self.b)["002-build"].get("now_task"))

    def test_now_task_dead_session_does_not_block(self):
        self.hot()
        marked = lambda i, stage: {"id": i, "stage": stage, "now_task": True}
        self.put(self.a, marked("001-dead", "build"))
        self.put(self.b, marked("001-self", "build"))
        alive = mock.patch.object(board, "session_alive_fn", return_value=lambda j: True)
        self.assertIsNone(serve.now_task_holder("001-self", "b"))
        with alive:
            self.assertEqual(serve.now_task_holder("001-self", "b"), "a/001-dead")
            for stage in ("done", "aborted", "needs-human"):
                self.put(self.a, marked("001-dead", stage))
                self.assertIsNone(serve.now_task_holder("001-self", "b"), stage)
            proc = mock.Mock()
            proc.poll.return_value = None
            serve.RUNS["a/001-dead"] = {"proc": proc}
            self.assertEqual(serve.now_task_holder("001-self", "b"), "a/001-dead", "a live RUNS process holds")
            serve.RUNS.clear()
            (self.a / "scrum" / "board.json").write_text("not json")
            self.assertIsNone(serve.now_task_holder("001-self", "b"), "an unreadable board is ignored")

    def test_play_queue_tick_leaves_hand_start_to_hand_pass(self):
        hand = start("001-hand", "2026-11-24T22:40:00+00:00", started_by="hand")
        other = start("002-wake", "2026-11-24T22:45:00+00:00", started_by="wake")
        self.put(self.a, hand, other)
        root = self.a / "scrum"
        with mock.patch.object(serve, "spawn", return_value="log") as spawn:
            serve.RESUME_ROOM = 2
            self.assertTrue(serve.play_queue_tick("a", root, [hand, other]))
        self.assertEqual(self.spawned(spawn), [("a", "002-wake", "start")])
        self.assertEqual(serve.RESUME_ROOM, 1)
        self.assertTrue(self.jobs(self.a)["001-hand"].get("play_queued"), "the hand pass owns it, never unqueued here")

    def test_moved_on_hand_start_unqueued(self):
        self.put(self.a, dict(start("001-moved", started_by="hand"), stage="build"))
        self.put(self.b, start("001-live", started_by="hand"))
        with mock.patch.object(serve, "spawn", return_value="log") as spawn, \
                mock.patch.object(serve, "running", side_effect=lambda p, j: (p, j) == ("b", "001-live")):
            serve.RESUME_ROOM = 2
            self.assertEqual(serve.hand_queue_tick(), set())
        spawn.assert_not_called()
        self.assertEqual(serve.RESUME_ROOM, 2)
        self.assertNotIn("play_queued", self.jobs(self.b)["001-live"])
        self.assertNotIn("queued_launch", self.jobs(self.b)["001-live"])
        # stage moved on: hand_queued no longer accepts it, so play_queue_tick unqueues it as on BASE
        moved = self.jobs(self.a)["001-moved"]
        with mock.patch.object(serve, "spawn", return_value="log") as spawn:
            serve.play_queue_tick("a", self.a / "scrum", [moved])
        spawn.assert_not_called()
        self.assertNotIn("play_queued", self.jobs(self.a)["001-moved"])

    # --- the whole tick ---
    def tick_mocks(self):
        names = ("window_tick", "weekly_tick", "cooldown_chime", "idle_cleanup", "stop_leftovers", "stop_two_sessions",
                 "stop_same_tests", "report_hogs", "e2e_lock_reap", "write_shop_room", "agent_links_tick",
                 "hot_stop_tick", "e2e_runaway_tick", "hard_stop_tick", "auto_continue_tick", "wake_waiting", "queue_ready_waiting",
                 "sweep_parents", "cloud_tick", "project_notes_tick", "shop_tick", "prune_worktrees",
                 "prod_errors_tick", "digest_retry_tick", "actions_alert", "e2e_full_tick", "ui_sweep_tick",
                 "main_ff_tick", "terminal_batch_tick", "claude_migrate", "respawn_exited", "record_outcomes",
                 "idle_claim", "auto_play", "start_ready")
        stack = mock.patch.multiple(serve, **{n: mock.DEFAULT for n in names})
        outer = self

        class Ctx:
            def __enter__(self):
                self.patches = [mock.patch.object(serve.board, "record_cpu_sample"),
                                mock.patch.object(serve.board, "cmd_watchdog", return_value=[]),
                                mock.patch.object(serve.board, "session_alive_fn", return_value=lambda j: False),
                                mock.patch.object(serve.board, "live_sessions", return_value=0),
                                mock.patch.object(serve, "resume_budget", return_value=1),
                                mock.patch("sys.stderr", new=io.StringIO())]
                for p in self.patches:
                    p.start()
                m = stack.start()
                for n in ("main_ff_tick", "idle_claim", "auto_play", "shop_tick"):
                    m[n].return_value = False
                return m

            def __exit__(self, *exc):
                stack.stop()
                for p in reversed(self.patches):
                    p.stop()
                outer.assertIsNone(serve.RESUME_ROOM)
                return False
        return Ctx()

    def test_hand_start_beats_auto_resume_in_earlier_project(self):
        self.put(self.a, {"id": "001-stall", "stage": "build", "stalled": True,
                          "reason": "stalled: no board update for 30 min and no live session"})
        self.put(self.b, start("001-hand", started_by="hand"))
        with self.tick_mocks(), mock.patch.object(serve, "spawn", return_value="log") as spawn:
            serve.watchdog_tick()
            for t in list(serve.WINDOW_TICK_THREADS): t.join(30)  # job 2100: window_tick's thread
        self.assertEqual(self.spawned(spawn), [("b", "001-hand", "start")])

    def test_tick_refusal_names_machine_hold_on_queued_approve(self):
        """Job 1540: watchdog_tick's machine_ok refusal zeroes the budget; the queued approve it stops names it."""
        approve = {"id": "001-edit", "stage": "needs-human", "play_queued": "2026-11-24T22:50:00+00:00",
                   "queued_launch": {"action": "approve", "prompt": "/trevskills-scrum approve 001-edit", "stage": "needs-human"}}
        self.put(self.a, approve)
        with self.tick_mocks(), mock.patch.object(serve, "spawn", return_value="log") as spawn, \
                mock.patch.object(board, "machine_ok", return_value="CPU load 340% of 8 cores (> 300%)"):
            serve.watchdog_tick()
            for t in list(serve.WINDOW_TICK_THREADS): t.join(30)  # job 2100: window_tick's thread
        spawn.assert_not_called()
        job = self.jobs(self.a)["001-edit"]
        self.assertEqual(job["machine_hold"], "CPU load 340% of 8 cores (> 300%)")
        self.assertEqual(job["queued_launch"]["action"], "approve")
        self.assertIsNone(serve.MACHINE_WHY, "cleared once the tick ends")


if __name__ == "__main__":
    unittest.main()
