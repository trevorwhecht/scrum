"""Job 643: serve.spawn also queues a non-manual GATED launch while the CPU load is above MAX_LAUNCH_CPU_LOAD_PCT (500)."""
import json, os, shutil, tempfile, threading, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import test_serve  # module import only: unittest must not collect ServeTest a second time from here

ServeBase = type("ServeBase", (unittest.TestCase,),
                 {k: v for k, v in vars(test_serve.ServeTest).items() if not k.startswith("test_")})


class LaunchCpuGate(ServeBase):
    def needs_human(self, title, **fields):
        b = self.serve.board
        job_id = b.cmd_new(self.root, title)
        self.edit_job(job_id, stage="needs-human", **fields)
        self.addCleanup(lambda: self.serve.RUNS.pop(f"repo/{job_id}", None))
        self.addCleanup(lambda: self.stage_of(job_id)["stage"] == "aborted" or b.cmd_abort(self.root, job_id, False))
        return job_id

    def launch(self, cpu, job_id, call):
        b = self.serve.board

        def fake_spawn(root, jid, action, prompt=None, flags=(), now_task=False):
            proc = mock.Mock()
            proc.poll.return_value = None
            return proc, f"runs/{jid}-{action}.log"

        env = {"SCRUM_FREE_RAM": "90", "SCRUM_SWAP_PCT": "0"}
        if cpu is not None:
            env["SCRUM_CPU_LOAD_PCT"] = str(cpu)
        with mock.patch.dict(os.environ, env), mock.patch.object(b, "machine_ok", return_value=None), \
                mock.patch.object(b, "session_ages", return_value=[]), \
                mock.patch.object(b, "cpu_load_pct", wraps=b.cpu_load_pct) as load, \
                mock.patch.object(b, "spawn", side_effect=fake_spawn) as spawn:
            if cpu is None:
                load.side_effect = lambda: None
            return call(), spawn

    def approve(self, job_id):
        return self.serve.spawn("repo", self.root, job_id, "approve", f"/trevskills-scrum approve {job_id}")

    def task_job(self, title, **fields):
        job_id = self.serve.board.cmd_new(self.root, title)
        self.edit_job(job_id, lane="task", **fields)
        self.addCleanup(lambda: self.serve.RUNS.pop(f"repo/{job_id}", None))
        self.addCleanup(lambda: self.edit_job(job_id, now_task=False, stage="aborted"))
        return job_id

    def hermetic(self):
        ps = os.path.join(self.tmp.name, "no-sessions")
        Path(ps).write_text("")
        for p in (mock.patch.dict(os.environ, SCRUM_PS=ps, SCRUM_FREE_RAM="90", SCRUM_SWAP_PCT="0",
                                  SCRUM_VM_PRESSURE="1", SCRUM_CPU_LOAD_PCT="600", SCRUM_CPU_BUSY_PCT="95",
                                  SCRUM_NET_UP="1"),
                  mock.patch.object(self.serve, "run_terminal", side_effect=AssertionError("no Terminal under test")),
                  mock.patch.object(self.serve.board, "session_alive_fn", return_value=lambda j: False)):
            p.start()
            self.addCleanup(p.stop)

    def start_job(self, job_id, **kw):
        return self.serve.spawn("repo", self.root, job_id, "start", f"/trevskills-scrum start {job_id}", **kw)

    def fake_session(self, root, jid, action, prompt=None, flags=(), **kw):
        proc = mock.Mock()
        proc.poll.return_value = None
        return proc, f"runs/{jid}-{action}.log"

    def test_now_task_starts_on_hot_cpu_run_all_child_waits(self):
        self.hermetic()
        now = self.task_job("Now task hot")
        child = self.task_job("Run all child hot", parent="000-parent", started_by="runall")
        with mock.patch.object(self.serve.board, "spawn", side_effect=self.fake_session) as spawn:
            self.assertIsNotNone(self.start_job(now, manual=True))
            self.assertIsNone(self.start_job(child))
        self.assertEqual([(c.args[1], c.kwargs.get("now_task")) for c in spawn.call_args_list], [(now, True)])
        self.assertTrue(self.stage_of(child).get("queued_launch"))

    def test_now_task_chat_start_skips_cpu_queue_but_approve_does_not(self):
        self.hermetic()
        chat = self.task_job("Now task chat", started_by="hand")
        approve = self.task_job("Now task approve", started_by="hand", stage="needs-human")
        with mock.patch.object(self.serve, "cpu_first", return_value=("repo", "000-other")), \
                mock.patch.object(self.serve.board, "spawn", side_effect=self.fake_session) as spawn:
            self.assertIsNone(self.serve.spawn("repo", self.root, approve, "approve", "p"))  # first: no now task runs yet
            self.assertIsNotNone(self.start_job(chat))
        self.assertEqual([c.args[1] for c in spawn.call_args_list], [chat])

    def test_now_task_check_and_mark_share_the_launch_lock(self):
        self.hermetic()
        first, second = self.task_job("Now task one"), self.task_job("Now task two")
        threads, results = [], []

        class Gate:  # after the first launch lets go of the lock, the waiting second one runs to its end first
            lock = threading.Lock()

            def acquire(self):
                self.lock.acquire()

            def release(self):
                self.lock.release()
                if threads and threading.current_thread() is not threads[0]:
                    threads[0].join(30)

        def spawn_first(root, jid, action, prompt=None, flags=(), **kw):
            if jid == first:
                threads.append(threading.Thread(target=lambda: results.append(self.start_job(second, manual=True))))
                threads[0].start()
            return self.fake_session(root, jid, action)

        with mock.patch.object(self.serve, "LAUNCH_LOCK", Gate()), \
                mock.patch.object(self.serve.board, "spawn", side_effect=spawn_first) as spawn:
            self.assertIsNotNone(self.start_job(first, manual=True))
            threads[0].join(30)
        self.assertEqual(results, [None])
        self.assertEqual([c.args[1] for c in spawn.call_args_list], [first])
        self.assertTrue(self.stage_of(second).get("queued_launch"))

    def test_launch_queued_above_500_cpu(self):
        job_id = self.needs_human("Cpu hot", reason="approve: ready to merge")
        out, spawn = self.launch(600, job_id, lambda: self.approve(job_id))
        self.assertIsNone(out)
        spawn.assert_not_called()
        job = self.stage_of(job_id)
        self.assertTrue(job.get("play_queued"), job)
        self.assertEqual(job["queued_launch"], {"action": "approve", "stage": "needs-human",
                                                "prompt": f"/trevskills-scrum approve {job_id}"})

    def test_second_queued_rework_keeps_the_latest_note(self):
        """Job 3107: a queued rework start runs the latest pick's note; any other queued action keeps its first launch."""
        job_id = self.needs_human("Cpu hot rework", reason="approve: ready to merge")
        for action, notes in (("rework", ("template", "full note")), ("approve", ("first", "second"))):
            for note in notes:
                self.launch(600, job_id, lambda: self.serve.spawn("repo", self.root, job_id, action, f"/trevskills-scrum {action} {job_id} {note}"))
            want = notes[-1] if action == "rework" else notes[0]
            self.assertEqual(self.stage_of(job_id)["queued_launch"]["prompt"], f"/trevskills-scrum {action} {job_id} {want}")
            with self.serve.board.locked_board(self.root) as b:
                for j in b["jobs"]:
                    j.pop("queued_launch", None)
                    j.pop("play_queued", None)

    def test_launch_starts_at_400_cpu(self):
        job_id = self.needs_human("Cpu warm", reason="approve: ready to merge")
        out, spawn = self.launch(400, job_id, lambda: self.approve(job_id))
        self.assertIsNotNone(out)
        self.assertEqual(spawn.call_count, 1)
        job = self.stage_of(job_id)
        self.assertNotIn("play_queued", job)
        self.assertNotIn("queued_launch", job)

    def test_manual_resume_skips_cpu_gate(self):
        job_id = self.needs_human("Cpu manual", reason=f"{self.serve.board.STALL}no output for 20 min")
        out, spawn = self.launch(600, job_id, lambda: self.raw_post(f"/api/p/repo/jobs/{job_id}/resume", {"manual": True}))
        self.assertEqual(out[0], 202, out)
        self.assertEqual(spawn.call_count, 1)

    def test_queue_tick_waits_for_cpu(self):
        job_id = self.needs_human("Cpu tick", reason="approve: ready to merge")
        self.launch(600, job_id, lambda: self.approve(job_id))
        s = self.serve
        tick = lambda: s.play_queue_tick("repo", self.root, s.board.read_board(self.root)["jobs"])
        with mock.patch.object(s, "take_room", return_value=True):
            out, spawn = self.launch(600, job_id, tick)
            self.assertTrue(out)
            spawn.assert_not_called()
            out, spawn = self.launch(400, job_id, tick)
            self.assertEqual(spawn.call_count, 1)
        self.assertNotIn("play_queued", self.stage_of(job_id))

    def test_no_cpu_reading_does_not_queue(self):
        job_id = self.needs_human("Cpu unknown", reason="approve: ready to merge")
        out, spawn = self.launch(None, job_id, lambda: self.approve(job_id))
        self.assertIsNotNone(out)
        self.assertEqual(spawn.call_count, 1)

    def cpu_held_job(self, title, lane, queued_at, gate="cpu_load(600%)", **fields):
        """A needs-human job spawn's CPU gate queued: play_queued, queued_launch in its stage, `gate` in queue-gates.txt.
        started_by "wake" (queue_ready_waiting's launch) unless given: cmd_new's "hand" would make it board.hand_queued,
        which play_queue_tick leaves to hand_queue_tick (job 1454)."""
        fields.setdefault("started_by", "wake")
        job_id = self.needs_human(title, reason="approve: ready to merge", lane=lane, play_queued=queued_at,
                                  queued_launch={"action": "start", "prompt": "/trevskills-scrum start x",
                                                 "stage": "needs-human"}, **fields)
        (self.root / "jobs" / job_id / "queue-gates.txt").write_text(gate + "\n")
        return job_id

    def test_play_queue_tick_light_job_first(self):
        std = self.needs_human("Cpu std", reason="approve: ready to merge", lane="standard")
        fast = self.needs_human("Cpu fast", reason="approve: ready to merge", lane="fast")
        self.launch(600, std, lambda: self.approve(std))
        self.launch(600, fast, lambda: self.approve(fast))
        self.edit_job(std, play_queued="2026-11-16T00:00:00+00:00")
        self.edit_job(fast, play_queued="2026-11-16T05:00:00+00:00")
        s = self.serve
        tick = lambda: s.play_queue_tick("repo", self.root, s.board.read_board(self.root)["jobs"])
        with mock.patch.object(s, "take_room", return_value=True):
            _, spawn = self.launch(400, fast, tick)
        self.assertEqual([c.args[1] for c in spawn.call_args_list], [fast, std])

    def test_play_queue_tick_cpu_held_before_cpu_queue(self):
        """Review round 1: a newer fast cpu_queue-only launch never stands in front of the older CPU-held standard one."""
        held = self.cpu_held_job("Cpu held std", "standard", "2020-01-01T00:00:00+00:00")
        fresh = self.cpu_held_job("Cpu queue fast", "fast", "2026-11-16T05:00:00+00:00", gate="cpu_queue")
        s = self.serve
        tick = lambda: s.play_queue_tick("repo", self.root, s.board.read_board(self.root)["jobs"])
        with mock.patch.object(s, "take_room", return_value=True):
            _, spawn = self.launch(400, held, tick)
        self.assertEqual([c.args[1] for c in spawn.call_args_list], [held, fresh])

    def test_cpu_first_orders_across_projects(self):
        b, base = self.serve.board, Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base)
        gate = {"cpu": "cpu_load(600%)", "ram": "ram_room(free=5%)"}

        def project(name, *jobs):  # jobs: (id, lane, play_queued, gate key, extra fields)
            root = base / name / "scrum"
            for job_id, lane, at, g, extra in jobs:
                (root / "jobs" / job_id).mkdir(parents=True)
                (root / "jobs" / job_id / "queue-gates.txt").write_text(gate[g] + "\n")
            (root / "board.json").write_text(json.dumps({"jobs": [
                {"id": i, "stage": "spec", "lane": lane, "play_queued": at, **extra,
                 "queued_launch": {"action": "start", "prompt": "p", "stage": "spec"}} for i, lane, at, g, extra in jobs]}))
            return base / name

        repos = {"b": None, "a": project("a", ("1-new", "fast", "2026-11-16T05:00:00+00:00", "cpu", {}),
                              ("2-manual", "fast", "2026-11-16T00:00:00+00:00", "cpu", {"play_queued_manual": True}),
                              ("3-std", "standard", "2026-11-15T00:00:00+00:00", "cpu", {})),
                 }
        repos["b"] = project("b", ("4-old", "simple", "2026-11-16T03:00:00+00:00", "cpu", {}),
                             ("5-ram", "fast", "2026-11-16T01:00:00+00:00", "ram", {}))
        repos = {"b": repos["b"], "a": repos["a"]}  # job 2662: b ranks first, so its light job leads
        with mock.patch.object(b, "projects", return_value=repos), mock.patch.object(b, "ram_room", return_value=1):
            self.assertEqual(tuple(self.serve.cpu_first()), ("b", "4-old"))
        with mock.patch.object(b, "projects", return_value={"a": repos["a"]}), mock.patch.object(b, "ram_room", return_value=1):
            self.assertEqual(tuple(self.serve.cpu_first()), ("a", "1-new"))
        with mock.patch.object(b, "projects", return_value={}):
            self.assertIsNone(self.serve.cpu_first())

    def ranked_projects(self, hand=False):
        """Two projects (high ranked first), each with one waiting-weight fast job queued in the same state; low's is older."""
        base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base)
        for name, at, extra in (("high", "2026-11-16T05:00:00+00:00", {}),
                                ("low", "2026-11-16T00:00:00+00:00", {"started_by": "hand"} if hand else {})):
            root = base / name / "scrum"
            (root / "jobs" / f"{name}-1").mkdir(parents=True)
            (root / "jobs" / f"{name}-1" / "queue-gates.txt").write_text("cpu_load(600%)\n")
            (root / "board.json").write_text(json.dumps({"jobs": [
                {"id": f"{name}-1", "stage": "spec", "lane": "fast", "play_queued": at, **extra,
                 "queued_launch": {"action": "start", "prompt": "p", "stage": "spec"}}]}))
        return {"high": base / "high", "low": base / "low"}

    def test_cpu_first_higher_ranked_project_leads_an_older_lower_ranked_one(self):
        """Job 2662: same weight, the lower ranked project's job is older; rank decides."""
        b = self.serve.board
        with mock.patch.object(b, "projects", return_value=self.ranked_projects()), mock.patch.object(b, "ram_room", return_value=1):
            self.assertEqual(tuple(self.serve.cpu_first()), ("high", "high-1"))

    def test_cpu_first_hand_queued_start_leads_a_higher_ranked_project(self):
        b = self.serve.board
        with mock.patch.object(b, "projects", return_value=self.ranked_projects(hand=True)), mock.patch.object(b, "ram_room", return_value=1):
            self.assertEqual(tuple(self.serve.cpu_first()), ("low", "low-1"))

    def test_cpu_first_skips_a_higher_ranked_job_already_running(self):
        b = self.serve.board
        with mock.patch.object(b, "projects", return_value=self.ranked_projects()), \
                mock.patch.object(b, "ram_room", return_value=1), \
                mock.patch.object(self.serve, "running", side_effect=lambda p, j: j == "high-1"):
            self.assertEqual(tuple(self.serve.cpu_first()), ("low", "low-1"))

    def test_play_queue_tick_reads_cpu_first_once_for_held_launches(self):
        """Job 2396: 3 held launches in 2 projects scan the boards for cpu_first once, and finish_first runs once."""
        b, s, base = self.serve.board, self.serve, Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base)

        def project(name, launches):  # a Run-all child held on memory in each project asks finish_first
            root = base / name / "scrum"
            ids = [f"{i}-{name}" for i in launches]
            for job_id in ids + [f"9-kid-{name}"]:
                (root / "jobs" / job_id).mkdir(parents=True)
            for job_id in ids:
                (root / "jobs" / job_id / "queue-gates.txt").write_text("cpu_load(600%)\n")
            (root / "jobs" / f"9-kid-{name}" / "queue-gates.txt").write_text("vm_pressure(70%)\n")
            (root / "board.json").write_text(json.dumps({"jobs": [
                {"id": f"8-run-{name}", "stage": "running", "lane": "runall", "children": [f"9-kid-{name}"]},
                {"id": f"9-kid-{name}", "stage": "waiting", "lane": "fast", "parent": f"8-run-{name}"}] + [
                {"id": j, "stage": "spec", "lane": "fast", "play_queued": f"{2026 if name == 'a' else 2020}-11-16T0{n}:00:00+00:00", "started_by": "wake",
                 "queued_launch": {"action": "start", "prompt": "p", "stage": "spec"}} for n, j in enumerate(ids)]}))
            return base / name, root

        (repo_a, root_a), (repo_b, _) = project("a", [2, 3]), project("b", [1])
        jobs = json.loads((root_a / "board.json").read_text())["jobs"]
        with mock.patch.object(b, "projects", return_value={"b": repo_b, "a": repo_a}), mock.patch.object(b, "ram_room", return_value=1), \
                mock.patch.object(b, "finish_first", return_value=None) as ff, mock.patch.object(s, "take_room", return_value=True), \
                mock.patch.object(s, "cpu_first", wraps=s.cpu_first) as scans:
            out, spawn = self.launch(400, "2-a", lambda: s.play_queue_tick("a", root_a, jobs))
        spawn.assert_not_called()  # both wait behind b's leader
        self.assertEqual(scans.call_count, 1)
        self.assertEqual(ff.call_count, 2)  # job 3171: once per (project, light) pair

    def test_cpu_first_runs_alone_gate_counts_only_while_holder_holds(self):
        """Job 2207: a fresh runs_alone:<id> line keeps a CPU-held job from leading only while a solo run holds."""
        job = self.cpu_held_job("Solo gated", "standard", "2020-01-01T00:00:00+00:00", gate="cpu_load(600%) runs_alone:9-solo")
        base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base)
        (base / "scrum").symlink_to(self.root)
        b = self.serve.board
        with mock.patch.object(b, "projects", return_value={"repo": base}), mock.patch.object(b, "ram_room", return_value=1):
            with mock.patch.object(b, "solo_hold", return_value="repo/9-solo runs alone"):
                self.assertIsNone(self.serve.cpu_first())
            with mock.patch.object(b, "solo_hold", return_value=None):
                self.assertEqual(tuple(self.serve.cpu_first()), ("repo", job))

    def test_cpu_first_light_memory_held_leads(self):
        std = self.cpu_held_job("Mem std", "standard", "2020-01-01T00:00:00+00:00")
        light = self.cpu_held_job("Mem fast", "fast", "2021-01-01T00:00:00+00:00", gate="vm_pressure")
        base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base)
        (base / "scrum").symlink_to(self.root)
        b = self.serve.board
        with mock.patch.object(b, "projects", return_value={"repo": base}), mock.patch.object(b, "ram_room", return_value=1):
            self.assertEqual(tuple(self.serve.cpu_first()), ("repo", light))
            (self.root / "jobs" / light / "queue-gates.txt").write_text("swap(30%)\n")
            self.assertEqual(tuple(self.serve.cpu_first()), ("repo", light))
            self.edit_job(light, lane="standard")
            self.assertEqual(tuple(self.serve.cpu_first()), ("repo", std))

    def waiting_child_with_gate(self, gate, age_secs):
        """A light waiting child of a running run-all parent whose queue-gates.txt holds `gate`, last noted age_secs ago."""
        b = self.serve.board
        parent = b.cmd_new(self.root, "Runall parent")
        self.edit_job(parent, stage="running", lane="runall")
        child = b.cmd_new(self.root, "Light waiting child")
        self.edit_job(child, stage="waiting", parent=parent, lane="fast")
        path = self.root / "jobs" / child / "queue-gates.txt"
        path.write_text(gate + "\n")
        old = path.stat().st_mtime - age_secs
        os.utime(path, (old, old))
        self.addCleanup(lambda: [self.edit_job(j, stage="done") for j in (child, parent)])  # the board root is shared
        return child

    def cpu_first_here(self):
        base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base)
        (base / "scrum").symlink_to(self.root)
        b = self.serve.board
        with mock.patch.object(b, "projects", return_value={"repo": base}), mock.patch.object(b, "ram_room", return_value=1):
            return self.serve.cpu_first()

    def test_cpu_first_ignores_stale_memory_gate(self):
        """Job 1222: a waiting child's vm_pressure line from an earlier launch (hours old) is no current hold."""
        child = self.waiting_child_with_gate("vm_pressure(80%)", 20 * 3600)
        self.assertIsNone(self.cpu_first_here())
        self.serve.board.note_queue_gate(self.root, child, "vm_pressure(70%)")  # held again now: the line is current
        self.assertEqual(tuple(self.cpu_first_here()), ("repo", child))

    def test_cpu_first_skips_waiting_child_while_hand_start_queued(self):
        """Job 1499: a light memory-held waiting child never leads while board.finish_first holds its project (a hand
        start queued in another project): idle_claim drops waiting children then, so the two held each other."""
        base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base)
        kid = base / "kid" / "scrum"
        (kid / "jobs" / "2-child").mkdir(parents=True)
        (kid / "jobs" / "2-child" / "queue-gates.txt").write_text("vm_pressure(70%)\n")  # fresh: mem_held now
        (kid / "board.json").write_text(json.dumps({"jobs": [
            {"id": "1-runall", "stage": "running", "lane": "runall", "children": ["2-child"]},
            {"id": "2-child", "stage": "waiting", "lane": "fast", "parent": "1-runall"}]}))
        (base / "repo").mkdir()
        (base / "repo" / "scrum").symlink_to(self.root)
        b = self.serve.board
        hand = b.cmd_new(self.root, "Hand queued start")
        self.addCleanup(lambda: self.edit_job(hand, stage="done"))  # the board root is shared
        stage = self.stage_of(hand)["stage"]
        self.edit_job(hand, started_by="hand", play_queued=b.now(),
                      queued_launch={"action": "start", "prompt": f"/trevskills-scrum start {hand}", "stage": stage})
        repos = {"kid": base / "kid", "repo": base / "repo"}
        with mock.patch.object(b, "projects", return_value=repos), mock.patch.object(b, "ram_room", return_value=1):
            self.assertIsNone(self.serve.cpu_first())
            out, spawn = self.launch(400, hand, lambda: self.start(hand))
        self.assertIsNotNone(out)
        self.assertEqual([c.args[1] for c in spawn.call_args_list], [hand])
        gates = self.root / "jobs" / hand / "queue-gates.txt"
        self.assertFalse([g for g in (gates.read_text().split() if gates.exists() else []) if g.startswith("cpu_queue")])

    def test_cpu_first_queued_launch_leads_waiting_child_of_same_weight(self):
        """Job 2228: a waiting child has no play_queued, so it sorted first; a queued launch of its weight now leads."""
        child = self.waiting_child_with_gate("vm_pressure(70%)", 0)
        queued = self.cpu_held_job("Queued fast", "fast", "2021-01-01T00:00:00+00:00")
        self.assertEqual(tuple(self.cpu_first_here()), ("repo", queued))
        self.edit_job(queued, stage="aborted")
        self.assertEqual(tuple(self.cpu_first_here()), ("repo", child))

    def test_cpu_first_skips_memory_held_child_held_by_claim_off(self):
        """Job 2201: a memory-held waiting child whose fresh gate is claim_off:<other job> never leads (claims are off, so
        no CPU room starts it), so it does not hold another project's start as cpu_queue."""
        base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base)
        kid = base / "kid" / "scrum"
        (kid / "jobs" / "2-child").mkdir(parents=True)
        (kid / "jobs" / "2-child" / "queue-gates.txt").write_text("vm_pressure(70%) claim_off:9-other\n")
        (kid / "board.json").write_text(json.dumps({"jobs": [
            {"id": "1-runall", "stage": "running", "lane": "runall", "children": ["2-child"]},
            {"id": "2-child", "stage": "waiting", "lane": "fast", "parent": "1-runall"}]}))
        (base / "repo").mkdir()
        (base / "repo" / "scrum").symlink_to(self.root)
        b = self.serve.board
        job = b.cmd_new(self.root, "Other project start")
        self.addCleanup(lambda: self.edit_job(job, stage="done"))  # the board root is shared
        stage = self.stage_of(job)["stage"]
        self.edit_job(job, started_by="hand", play_queued=b.now(),
                      queued_launch={"action": "start", "prompt": f"/trevskills-scrum start {job}", "stage": stage})
        repos = {"kid": base / "kid", "repo": base / "repo"}
        with mock.patch.object(b, "projects", return_value=repos), mock.patch.object(b, "ram_room", return_value=1), \
                mock.patch.object(b, "finish_first", return_value=None):
            self.assertNotEqual(self.serve.cpu_first(), ("kid", "2-child"))
            out, spawn = self.launch(400, job, lambda: self.start(job))
        self.assertIsNotNone(out)
        self.assertEqual([c.args[1] for c in spawn.call_args_list], [job])
        gates = self.root / "jobs" / job / "queue-gates.txt"
        self.assertFalse([g for g in (gates.read_text().split() if gates.exists() else []) if g.startswith("cpu_queue")])

    def test_cpu_first_waiting_child_leads_without_hand_start(self):
        """Job 1499: with nothing holding finish_first, the same light memory-held waiting child still leads (job 1077)."""
        child = self.waiting_child_with_gate("vm_pressure(70%)", 0)
        with mock.patch.object(self.serve.board, "finish_first", return_value=None) as ff:
            self.assertEqual(tuple(self.cpu_first_here()), ("repo", child))
        self.assertEqual(ff.call_count, 1)

    def test_cpu_first_finish_first_only_for_waiting_child(self):
        """Job 1499: finish_first is never asked when no waiting child is a candidate. Job 3171: else once per
        (project, light), and only a hold at the child's own weight skips it."""
        held = self.cpu_held_job("Cpu held only", "fast", "2020-01-01T00:00:00+00:00")
        with mock.patch.object(self.serve.board, "finish_first", return_value=None) as ff:
            self.assertIsNotNone(self.cpu_first_here())
        self.assertEqual(ff.call_count, 0)
        self.edit_job(held, stage="aborted")  # a queued launch would lead any waiting child
        light = self.waiting_child_with_gate("vm_pressure(70%)", 0)
        self.waiting_child_with_gate("swap(30%)", 0)
        with mock.patch.object(self.serve.board, "finish_first",
                               side_effect=lambda root, light=False: None if light else "finish first: x") as ff:
            self.assertEqual(tuple(self.cpu_first_here()), ("repo", light))
        self.assertEqual([c.kwargs for c in ff.call_args_list], [{"light": True}])
        with mock.patch.object(self.serve.board, "finish_first", return_value="finish first: x") as ff:
            self.assertIsNone(self.cpu_first_here())
        self.assertEqual(ff.call_count, 1)

    def ram_blocked_setup(self):
        """A standard CPU-held job older than a fast one; board.projects() names this test's board as project repo."""
        std = self.cpu_held_job("Ram std", "standard", "2020-01-01T00:00:00+00:00")
        fast = self.cpu_held_job("Ram fast", "fast", "2021-01-01T00:00:00+00:00")
        base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base)
        (base / "scrum").symlink_to(self.root)
        return std, fast, mock.patch.object(self.serve.board, "projects", return_value={"repo": base})

    def test_cpu_first_skips_ram_blocked_leader(self):
        std, fast, projects = self.ram_blocked_setup()
        b = self.serve.board
        with projects:
            for std_room, light_room, want in ((1, 1, fast), (1, 0, std), (0, 1, fast)):  # held_order: light first
                with mock.patch.object(b, "ram_room", side_effect=lambda floor=0, light=False, **_: light_room if light else std_room):
                    self.assertEqual(tuple(self.serve.cpu_first()), ("repo", want))

    def test_cpu_first_skips_leader_held_by_other_gates(self):
        """A leader whose fresh gates include runs_alone, overlap:, depends_on:, hard_stop, claim_off or heavy_cap cannot start on CPU room alone."""
        old = self.cpu_held_job("Blind old", "standard", "2020-01-01T00:00:00+00:00")
        new = self.cpu_held_job("Blind new", "standard", "2021-01-01T00:00:00+00:00")
        path = self.root / "jobs" / old / "queue-gates.txt"
        for extra in ("runs_alone:9", "overlap:9", "depends_on:9", "hard_stop", "claim_off:9", "claim_off", "heavy_cap(2/2)"):
            path.write_text(f"cpu_load(600%) {extra}\n")
            with mock.patch.object(self.serve.board, "solo_hold", return_value="repo/9 runs alone"):  # job 2207: runs_alone needs a holder
                self.assertEqual(tuple(self.cpu_first_here()), ("repo", new), extra)
        path.write_text("cpu_load(600%) shop_full:shopmac\n")
        self.assertEqual(tuple(self.cpu_first_here()), ("repo", old))

    def test_cpu_first_none_when_all_ram_blocked(self):
        _, _, projects = self.ram_blocked_setup()
        with projects, mock.patch.object(self.serve.board, "ram_room", return_value=0):
            self.assertIsNone(self.serve.cpu_first())

    def test_spawn_light_passes_ram_blocked_leader(self):
        self.cpu_held_job("Ram std", "standard", "2020-01-01T00:00:00+00:00")
        base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base)
        (base / "scrum").symlink_to(self.root)
        projects, b = mock.patch.object(self.serve.board, "projects", return_value={"repo": base}), self.serve.board
        light_job = self.needs_human("Ram light", reason="approve: ready to merge", lane="fast")
        with projects, mock.patch.object(b, "ram_room", side_effect=lambda floor=0, light=False, **_: 1 if light else 0):
            out, spawn = self.launch(400, light_job, lambda: self.start(light_job))
        self.assertIsNotNone(out)
        self.assertEqual([c.args[1] for c in spawn.call_args_list], [light_job])
        self.assertNotIn("play_queued", self.stage_of(light_job))

    def start(self, job_id, manual=False):
        return self.serve.spawn("repo", self.root, job_id, "start", f"/trevskills-scrum start {job_id}", manual=manual)

    def test_spawn_defers_to_longest_held(self):
        held = self.cpu_held_job("Cpu held", "fast", "2020-01-01T00:00:00+00:00")
        other = self.needs_human("Cpu fresh", reason="approve: ready to merge", lane="fast")
        out, spawn = self.launch(400, other, lambda: self.start(other))
        self.assertIsNone(out)
        spawn.assert_not_called()
        self.assertTrue(self.stage_of(other).get("play_queued"))
        self.assertIn(f"cpu_queue(repo/{held})", (self.root / "jobs" / other / "queue-gates.txt").read_text().split())
        out, spawn = self.launch(400, held, lambda: self.start(held))
        self.assertIsNotNone(out)
        self.assertEqual([c.args[1] for c in spawn.call_args_list], [held])

    def test_spawn_manual_and_empty_queue_unchanged(self):
        held = self.cpu_held_job("Cpu held manual", "fast", "2020-01-01T00:00:00+00:00")
        other = self.needs_human("Cpu click", reason="approve: ready to merge")
        out, spawn = self.launch(400, other, lambda: self.start(other, manual=True))
        self.assertIsNotNone(out)
        self.assertEqual(spawn.call_count, 1)
        self.serve.board.cmd_abort(self.root, held, False)
        self.serve.RUNS.pop(f"repo/{other}", None)
        fresh = self.needs_human("Cpu no queue", reason="approve: ready to merge")
        out, spawn = self.launch(400, fresh, lambda: self.start(fresh))
        self.assertIsNotNone(out)
        self.assertEqual(spawn.call_count, 1)

    def test_board_with_activity_cpu_held_secs(self):
        at = (datetime.now(timezone.utc) - timedelta(seconds=7800)).isoformat(timespec="seconds")
        held = self.cpu_held_job("Cpu held secs", "standard", at)
        ram = self.cpu_held_job("Cpu held ram", "standard", at, ram_hold="14 sessions running, 12% RAM free")
        plain = self.needs_human("Cpu not queued", reason="approve: ready to merge")
        jobs = {j["id"]: j for j in self.serve.board_with_activity(self.root, "repo")["jobs"]}
        self.assertTrue(7795 <= jobs[held]["cpuHeldSecs"] <= 7900, jobs[held].get("cpuHeldSecs"))
        self.assertNotIn("cpuHeldSecs", jobs[ram])
        self.assertNotIn("cpuHeldSecs", jobs[plain])

    # --- job 3247: a print task starts past the machine gates ---
    PRINT = "Lane: task\nprint the Sourpuss #592 BLACK film as it is"
    HOT = dict(SCRUM_FREE_RAM="2", SCRUM_SWAP_PCT="80", SCRUM_VM_PRESSURE="4", SCRUM_FREE_DISK_GB="7.2", SCRUM_CPU_LOAD_PCT="600")

    def print_job(self, text=None, **fields):
        job_id = self.task_job("Print job", **fields)
        (self.root / "jobs" / job_id).mkdir(parents=True, exist_ok=True)
        (self.root / "jobs" / job_id / "feature.md").write_text(text or self.PRINT)
        return job_id

    def hot(self):
        """Every gate a print task passes would hold another job: RAM, swap, pressure 4, disk 7.2 GB, CPU 600%, ceiling."""
        self.hermetic()
        for p in (mock.patch.dict(os.environ, self.HOT), mock.patch.object(self.serve.board, "ram_room", return_value=0)):
            p.start()
            self.addCleanup(p.stop)

    def test_print_task_starts_past_machine_gates(self):
        self.hot()
        printing, other = self.print_job(started_by="hand"), self.print_job("Lane: task\nsend Sam a text", started_by="hand")
        with mock.patch.object(self.serve.board, "spawn", side_effect=self.fake_session) as spawn:
            self.assertIsNotNone(self.start_job(printing, manual=True))
            self.assertIsNone(self.start_job(other, manual=True), "a task that prints nothing stays queued")
        self.assertEqual([(c.args[1], c.kwargs.get("now_task")) for c in spawn.call_args_list], [(printing, True)])
        self.assertTrue(self.stage_of(other).get("queued_launch"))

    def test_other_now_task_still_waits_on_ram(self):
        self.hot()
        other = self.print_job("Lane: task\nsend Sam a text", started_by="hand")
        with mock.patch.object(self.serve.board, "spawn", side_effect=self.fake_session) as spawn:
            self.assertIsNone(self.start_job(other, manual=True))
        spawn.assert_not_called()
        self.assertIn("ram_room", (self.root / "jobs" / other / "queue-gates.txt").read_text())

    def test_print_task_starts_beside_running_now_task(self):
        self.hot()
        printing, other = self.print_job(started_by="hand"), self.print_job("Lane: task\nsend Sam a text", started_by="hand")
        with mock.patch.object(self.serve, "now_task_holder", return_value="repo/000-busy"), \
                mock.patch.object(self.serve.board, "ram_room", return_value=5), \
                mock.patch.object(self.serve.board, "spawn", side_effect=self.fake_session) as spawn:
            self.assertIsNotNone(self.start_job(printing, manual=True))
            self.assertIsNone(self.start_job(other, manual=True))
        self.assertEqual([c.args[1] for c in spawn.call_args_list], [printing])
        self.assertIn("now_task", (self.root / "jobs" / other / "queue-gates.txt").read_text())

    def test_queued_print_task_goes_first_past_machine_refusal(self):
        self.hot()
        s, b = self.serve, self.serve.board
        at = lambda m: (datetime.now(timezone.utc) - timedelta(minutes=m)).isoformat(timespec="seconds")
        queued = dict(stage="spec", started_by="hand", play_queued_manual=True,
                      queued_launch={"action": "start", "prompt": "p", "stage": "spec"})
        self.print_job("Lane: task\nsend Sam a text", play_queued=at(30), **queued)
        printing = self.print_job(play_queued=at(5), **queued)
        launched = []
        with mock.patch.object(b, "projects", return_value={"repo": self.root.parent}), \
                mock.patch.object(b, "machine_ok", return_value="free RAM 2% (< 20%)") as ok, \
                mock.patch.object(s, "launch_queued", side_effect=lambda proj, root, job, *a, **k: launched.append(job["id"]) or "started"), \
                mock.patch.object(s, "RESUME_ROOM", 3), mock.patch.object(s, "MACHINE_WHY", None):
            self.assertEqual(s.hand_queue_tick(), {"repo"})
        self.assertEqual(launched, [printing])
        self.assertEqual(ok.call_count, 1, "only the older now task was checked, and it was refused")

    def test_print_task_click_resumes_past_ram_and_disk(self):
        self.hot()
        s = self.serve
        job_id = self.print_job(stage="needs-human", started_by="hand",
                                options=[{"key": "a", "label": "Printer is on, print it", "command": "resume 0"}])
        self.edit_job(job_id, options=[{"key": "a", "label": "Printer is on, print it", "command": f"resume {job_id}"}])
        job = self.stage_of(job_id)
        self.assertIsNone(s.resume_refusal("repo", self.root, job, manual=True))
        self.assertTrue(s.resume_refusal("repo", self.root, job, manual=False).startswith(s.board.MACHINE_WAIT))
        with mock.patch.dict(os.environ, SCRUM_FREE_DISK_GB="0.4"):
            self.assertIn("disk full: 0.4 GB free", s.resume_refusal("repo", self.root, job, manual=True))
        with mock.patch.object(s.board, "spawn", side_effect=self.fake_session) as spawn:
            self.assertIsNotNone(s.spawn("repo", self.root, job_id, "resume", "p", manual=True))
            self.assertIsNone(s.spawn("repo", self.root, job_id, "resume", "p", manual=False), "non-manual: gated as today")
        self.assertEqual(spawn.call_count, 1)

    def test_print_task_launches_past_spent_budget_solo_run_and_shop_pass(self):
        self.hot()
        s = self.serve
        queued = dict(stage="spec", started_by="hand", play_queued_manual=True, play_queued="2026-01-01T00:00:00+00:00",
                      queued_launch={"action": "start", "prompt": "p", "stage": "spec"})
        printing, other = self.print_job(**queued), self.print_job("Lane: task\nsend Sam a text", **queued)
        with mock.patch.object(s, "RESUME_ROOM", 0), mock.patch.object(s, "RESUME_ONLY", ("/elsewhere", "solo-job")), \
                mock.patch.object(s, "shop_may_send", return_value=True), \
                mock.patch.object(s, "spawn", return_value="runs/x.log") as spawn:
            self.assertEqual(s.launch_queued("repo", self.root, self.stage_of(printing), []), "started")
            self.assertEqual(s.launch_queued("repo", self.root, self.stage_of(other), []), "skip", "a shop pass holds it")
        self.assertEqual([c.args[2] for c in spawn.call_args_list], [printing])
        with mock.patch.object(s, "RESUME_ROOM", 0), mock.patch.object(s, "RESUME_ONLY", ("/elsewhere", "solo-job")), \
                mock.patch.object(s, "spawn", return_value="runs/x.log") as spawn:
            self.assertEqual(s.launch_queued("repo", self.root, self.stage_of(other), []), "stop", "budget and solo run hold it")
        spawn.assert_not_called()

    def test_print_task_never_launches_twice(self):
        self.hot()
        s = self.serve
        job_id = self.print_job(stage="spec", started_by="hand", play_queued_manual=True,
                                play_queued="2026-01-01T00:00:00+00:00",
                                queued_launch={"action": "start", "prompt": "p", "stage": "spec"})
        with mock.patch.object(s, "running", return_value=True), mock.patch.object(s.board, "spawn") as spawn:
            self.assertEqual(s.launch_queued("repo", self.root, self.stage_of(job_id), []), "dropped")
        spawn.assert_not_called()
        with mock.patch.object(s.board, "spawn", side_effect=s.board.LiveSession("job already has a live session")) as spawn:
            self.assertIsNone(self.start_job(job_id, manual=True))
        self.assertEqual(spawn.call_count, 1)
        self.assertNotIn("queued_launch", self.stage_of(job_id), "refused as live: unqueued, never retried")

    def test_print_task_waits_only_on_a_full_disk(self):
        self.hot()
        self.keep_backlog()
        text = "Lane: task. print the Holly Electric #594 box labels"
        with mock.patch.dict(os.environ, SCRUM_FREE_DISK_GB="0.4"), \
                mock.patch.object(self.serve.board, "spawn", side_effect=self.fake_session) as spawn:
            code, out = self.req("POST", "/api/p/repo/backlog", {"op": "add", "text": text, "urgency": "now"})
            self.addCleanup(self.edit_job, out["id"], now_task=False, stage="aborted")
            self.assertEqual(code, 202)
            self.assertEqual(out["held"], "disk full: 0.4 GB free (< 1 GB), nothing printed")
            self.assertEqual(out["heads"], ["disk"])
            self.assertNotIn("note", out)
            self.assertIn("disk", (self.root / "jobs" / out["id"] / "queue-gates.txt").read_text())
            spawn.assert_not_called()
            self.assertTrue(self.stage_of(out["id"]).get("queued_launch"))
        with mock.patch.dict(os.environ, SCRUM_FREE_DISK_GB="1.0"), \
                mock.patch.object(self.serve.board, "spawn", side_effect=self.fake_session) as spawn:
            self.assertIsNotNone(self.serve.spawn("repo", self.root, out["id"], "start", "p", manual=True))
        self.assertEqual(spawn.call_count, 1)

    def test_print_task_hard_stop_is_named_in_the_reply(self):
        self.hot()
        self.keep_backlog()
        board = self.serve.board
        with mock.patch.object(board, "spawn", side_effect=board.HardStop("job x not started: owa at 98% of its 7-day limit")):
            code, out = self.req("POST", "/api/p/repo/backlog",
                                 {"op": "add", "text": "Lane: task. print the black film", "urgency": "now"})
        self.addCleanup(self.edit_job, out["id"], now_task=False, stage="aborted")
        self.assertEqual(code, 202)
        self.assertEqual(out["held"], "job x not started: owa at 98% of its 7-day limit")
        self.assertEqual(out["heads"], ["hard_stop"])

    def test_cool_down_lets_a_print_add_through(self):
        self.hot()
        self.keep_backlog()
        add = lambda text, **kw: self.req("POST", "/api/p/repo/backlog", {"op": "add", "text": text, "urgency": "now", **kw})
        with self.cooling(), mock.patch.object(self.serve.board, "spawn", side_effect=self.fake_session) as spawn:
            code, out = add("Lane: task. print the Holly Electric #594 box labels")
            self.addCleanup(self.edit_job, out["id"], now_task=False, stage="aborted")
            self.assertEqual((code, set(out)), (202, {"id", "feature", "lane"}))
            self.assertEqual(spawn.call_count, 1)
            for text in ("Lane: task. text Sam the pickup", "print the black film", "Lane: task. save the print notes"):
                self.assertEqual(self.raw_post("/api/p/repo/backlog", {"op": "add", "text": text, "urgency": "now"}),
                                 (409, {"error": self.serve.board.COOLDOWN_CHAT}), text)
        self.assertEqual(spawn.call_count, 1)

    def test_cooldown_spawn_refusal_skips_print_task(self):
        """`B spawn <id> start` of a print job passes cool down; any other chat start is refused (board.py main)."""
        board_py = Path(self.serve.board.__file__)
        printing, other = self.print_job(started_by="hand"), self.print_job("Lane: task\nsend Sam a text", started_by="hand")
        flag = Path(self.tmp.name) / "cool-flag"
        flag.write_text("")
        import subprocess, sys
        env = dict(os.environ, SCRUM_COOLDOWN=str(flag), SCRUM_CLAUDE="/usr/bin/true")  # never a real claude session
        run = lambda job_id: subprocess.run([sys.executable, str(board_py), "--dir", str(self.root), "spawn", job_id, "start"],
                                            env=env, capture_output=True, text=True, timeout=60)
        refused = run(other)
        self.assertEqual(refused.returncode, 1)
        self.assertIn(self.serve.board.COOLDOWN_CHAT, refused.stderr)
        started = run(printing)
        self.assertEqual((started.returncode, started.stderr), (0, ""), "a print job gets past the cool-down check")
        self.assertIn('"log"', started.stdout)


if __name__ == "__main__":
    unittest.main()
