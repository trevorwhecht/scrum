"""Job 3109: messageManager task jobs ("message jobs") run past the usage holds, lean, and text Trevor when they can't."""
import contextlib, io, json, os, signal, subprocess, tempfile, time, unittest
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
        self.threads_done()  # an earlier test's message thread must not send into this test's patches
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(self.threads_done)  # runs before tmp.cleanup: this test's threads end first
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

        self.claude_missing = False

        def popen(argv, *a, **k):
            if argv[0] != board.CLAUDE:
                return REAL_POPEN(argv, *a, **k)
            if self.claude_missing:
                raise FileNotFoundError("claude")
            proc = FakeProc()
            self.launches.append((argv, k.get("env"), proc))
            return proc

        p = mock.patch.object(board.subprocess, "Popen", side_effect=popen)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(serve.RUNS.clear)
        self.usage("main", 10)
        self.usage("owa", 10)

    def wait_until(self, read, ok, secs=300):
        """Call read() until ok(value) holds or secs pass; return the last value for the caller's assert."""
        deadline = time.monotonic() + secs
        value = read()
        while not ok(value) and time.monotonic() < deadline:
            time.sleep(0.05)
            value = read()
        return value

    def threads_done(self):
        alive = self.wait_until(lambda: [t for t in serve.MESSAGE_THREADS if t.is_alive()], lambda a: not a)
        self.assertEqual(alive, [], "message threads still running")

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


class MessageJobResumeTest(MessageJobBase):
    def test_queued_resume_is_not_refused_on_usage(self):
        """AC1: a queued resume (not a click) of a message job is not held back by pick_account."""
        self.usage("main", 99)
        self.usage("owa", 100)
        for repo, refused in (("messageManager", False), ("onewitharts", True)):
            root, job_id = self.job(repo, title="Text Sam " + repo)
            self.edit(root, job_id, stage="needs-human", options=[{"label": "Send", "command": "resume " + job_id}])
            with mock.patch.object(serve, "task_resume_pick", return_value=True), \
                    mock.patch.object(serve.board, "resume_gate", return_value=None):
                reason = serve.resume_refusal(repo, root, self.stored(root, job_id))
            self.assertEqual(reason is not None, refused, (repo, reason))


class MessageJobLeanTest(MessageJobBase):
    def disallowed(self, argv):
        return argv[argv.index("--disallowedTools") + 1:]

    def test_message_job_spawn_is_lean(self):
        root, job_id = self.job()
        self.spawn(root, job_id, manual=True)
        argv, env, _ = self.launches[-1]
        self.assertEqual((env.get("CLAUDE_CODE_DISABLE_CLAUDE_MDS"), env.get("CLAUDE_CODE_DISABLE_AUTO_MEMORY")), ("1", "1"))
        self.assertEqual(self.disallowed(argv), ["ReportFindings", "ScheduleWakeup", "Workflow", "ListAgents", "Agent", "Skill"])
        prompt = argv[argv.index("-p") + 1]
        self.assertIn("read its SKILL.md by path", prompt)
        self.assertIn("$REPO/CLAUDE.md first when the task is not a single text, email or DM", prompt)

    def test_other_task_jobs_keep_env_and_tools(self):
        with mock.patch.dict(os.environ, CLAUDE_CODE_DISABLE_CLAUDE_MDS="1", CLAUDE_CODE_DISABLE_AUTO_MEMORY="1"):
            root, job_id = self.job("onewitharts")
            self.spawn(root, job_id, manual=True)
        argv, env, _ = self.launches[-1]
        self.assertNotIn("CLAUDE_CODE_DISABLE_CLAUDE_MDS", env)
        self.assertNotIn("CLAUDE_CODE_DISABLE_AUTO_MEMORY", env)
        self.assertEqual(self.disallowed(argv), ["ReportFindings", "ScheduleWakeup", "Workflow", "ListAgents", "Agent"])
        self.assertNotIn("SKILL.md by path", argv[argv.index("-p") + 1])


class MessageJobLaneTest(unittest.TestCase):
    def test_task_lane_message_step(self):
        """AC6: lanes/task.md tells a message job the two commands and puts the whole draft in its question."""
        lane = (test_serve.ROOT / "skills" / "trevskills-scrum" / "lanes" / "task.md").read_text()
        step = next(l for l in lane.splitlines() if "**Message job.**" in l)
        for phrase in ('uv run python -m message_manager.core.message_helper draft <who> --channel <text, instagram or gmail> '
                       "--about '<the facts>'",
                       "uv run python -m message_manager.core.message_helper send <id> --person='<person>' "
                       "--channel='<channel>' --text='<the whole draft>' --yes",
                       "Single-quote every value in these commands", r"write each `'` inside a value as `'\''`",
                       "never shortened", "'Send to <person> by <channel>: <the whole draft>'",
                       "--title BUILDER_BLOCKED --recommend a '<why>'",
                       "A vendor email reply (**Send approval.**) never covers Mike Flores or anything that buys, orders or commits money: those need his yes. When `approval-check` does not approve a send that is not a vendor email reply, the session stops at once", "the recipient, the channel and the draft's FULL text",
                       "never only that it is in stop.md", '--a "Send these words=resume $ID"',
                       '--b "Remove this job=abort $ID --cascade"', "sends exactly the draft the question showed, once",
                       "a draft report.md already lists as `SENT ` is not sent again",
                       "by path", "`$REPO/CLAUDE.md` first when the task is not a single text, email or DM"):
            self.assertIn(phrase, step, phrase)


class MessageJobAskTest(MessageJobBase):
    """The send approval goes through the real `B ask` command with the whole draft in its question."""
    DRAFT = ('Hi Sam, your "Summer Crew" shirts are ready, so it\'s all set for pickup! We are open Monday to Friday from '
             "9 to 5, and the shop is at the back of the building past the blue door. Your invoice and the photos are at "
             "https://example.com/orders/summer-crew.html if you want a look first.\n\nWe can swap any size that does not "
             "fit, `just ask`, and the $(5) rush fee is gone. Thanks so much, Trevor")

    def ask(self, root, job_id, draft=None, label="Send these words", title="BUILDER_BLOCKED"):
        return subprocess.run(
            ["python3", str(Path(board.__file__)), "--dir", str(root), "ask", job_id,
             f"Send to Sam by text: {self.DRAFT if draft is None else draft}", "--a", f"{label}=resume {job_id}",
             "--b", f"Remove this job=abort {job_id} --cascade", "--title", title, "--recommend", "a", "he asked for it"],
            capture_output=True, text=True, timeout=120)

    def building(self, *a, **k):
        root, job_id = self.job(*a, **k)
        self.edit(root, job_id, stage="build")
        return root, job_id

    def test_whole_draft_is_stored(self):
        self.assertGreater(len(self.DRAFT.split()), 40)
        root, job_id = self.building()
        out = self.ask(root, job_id)
        self.assertEqual(out.returncode, 0, out.stderr)
        job = self.stored(root, job_id)
        self.assertEqual((job["stage"], job["question"]), ("needs-human", "Send to Sam by text: " + self.DRAFT))
        line = json.loads((root / "questions.log").read_text().splitlines()[-1])
        self.assertEqual(line["question"], "Send to Sam by text: " + self.DRAFT)

    def test_lane_quoting_keeps_every_word(self):
        """A real shell, given the draft quoted as lanes/task.md says, hands it over unchanged."""
        lane = (test_serve.ROOT / "skills" / "trevskills-scrum" / "lanes" / "task.md").read_text()
        escape = lane.partition("write each `'` inside a value as `")[2].partition("`")[0]
        quoted = "'" + self.DRAFT.replace("'", escape) + "'"
        out = subprocess.run(["bash", "-c", "printf %s " + quoted], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.stdout, self.DRAFT)

    def test_other_asks_keep_the_limits(self):
        for name, job, kw in (("other project", {"repo": "onewitharts"}, {}), ("other lane", {"lane": "fast"}, {}),
                              ("other label", {}, {"label": "Carry on"}), ("other title", {}, {"title": "MERGE_CONFLICT"})):
            for draft, why in ((None, "keep the question to 40 words"), ("Ready.", "add a followup")):
                with self.subTest(name=name, why=why):
                    root, job_id = self.building(**job)
                    out = self.ask(root, job_id, draft, **kw)
                    self.assertNotEqual(out.returncode, 0)
                    self.assertIn(why, out.stderr)
                    self.assertNotIn("question", self.stored(root, job_id))

    def test_send_these_words_must_resume_this_job(self):
        root, job_id = self.building()
        job = self.stored(root, job_id)
        for command, want in (("resume 999-other", False), (f"resume {job_id}", True)):
            opts = [{"label": "Send these words", "command": command}]
            self.assertIs(board.message_send_ask(root, job, "BUILDER_BLOCKED", opts), want)

    def test_draft_words_are_not_read_as_a_failure(self):
        for draft in ("We can swap the shirts.", "Your spending limit is fine.", "The agent types are not loaded yet."):
            with self.subTest(draft=draft):
                root, job_id = self.building()
                out = self.ask(root, job_id, draft)
                self.assertEqual(out.returncode, 0, out.stderr)
                job = self.stored(root, job_id)
                self.assertEqual((job["stage"], job.get("question")), ("needs-human", "Send to Sam by text: " + draft))

    def test_only_trevor_may_pick_send(self):
        for repo, blocked in (("messageManager", True), ("onewitharts", False)):
            with self.subTest(repo=repo):
                root, job_id = self.job(repo)
                board.cmd_ask(root, job_id, "Send to Sam by text: Ready.",
                              [f"Send these words=resume {job_id}", f"Remove this job=abort {job_id} --cascade"],
                              recommend=("a", "he asked for it"), title="BUILDER_BLOCKED")
                self.assertIs(serve.auto_answer_blocked(root, self.stored(root, job_id)), blocked)

    def test_process_health_does_not_count_it(self):
        for repo, want in (("messageManager", 0), ("onewitharts", 1)):
            with self.subTest(repo=repo), mock.patch.dict(os.environ, SCRUM_PULSE=str(self.tmp / "pulse.log"),
                                                          SCRUM_WINDOWS_FLAGGED=str(self.tmp / "flagged.json")):
                root, job_id = self.job(repo)
                (root / "digests" / "001").mkdir(parents=True)
                (root / "digests" / "001" / "jobs.txt").write_text(job_id + "\n")
                (root / "questions.log").write_text(json.dumps(
                    {"job": job_id, "kind": "ask", "stopTitle": "BUILDER_BLOCKED",
                     "question": "Send to Sam by text: waiting on 120 shirts. " + self.DRAFT,
                     "options": [{"key": "a", "label": "Send these words", "command": f"resume {job_id}"},
                                 {"key": "b", "label": "Remove this job", "command": f"abort {job_id} --cascade"}]}) + "\n")
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    board.main(["--dir", str(root), "process-health", "001"])
                metrics = json.loads(out.getvalue())["metrics"]
                self.assertEqual([metrics[k]["value"] for k in ("unreadable_asks", "resume_abort_stops", "waiting_on_job_stops")],
                                 [want] * 3)


class MessageJobTextTest(MessageJobBase):
    def setUp(self):
        super().setUp()
        self.sent, self.send_ok = [], True

        def send(text):
            self.sent.append(text)
            return self.send_ok

        p = mock.patch.object(serve, "MESSAGE_SEND", send)
        p.start()
        self.addCleanup(p.stop)

    def settle(self):
        self.threads_done()

    def full(self):
        self.usage("main", 100)
        self.usage("owa", 100)

    def test_told_once_when_no_account_has_room(self):
        self.full()
        root, job_id = self.job(title="Text Sam about pickup")
        for _ in range(3):
            self.assertIsNone(self.spawn(root, job_id, manual=True))
            self.settle()
        self.assertEqual(len(self.sent), 1)
        self.assertTrue(self.sent[0].startswith("Message job " + job_id + " (Text Sam about pickup) has not run: "), self.sent)
        self.assertIn("both Claude accounts are used up: main weekly until ", self.sent[0])
        self.assertIn("Nothing has been sent yet.", self.sent[0])
        self.usage("main", 10)
        self.assertIsNotNone(self.spawn(root, job_id, manual=True))  # starts once one is free, clearing the mark
        self.launches[-1][2].code = 0
        self.full()
        self.assertIsNone(self.spawn(root, job_id, "resume", manual=True))
        self.settle()
        self.assertEqual(len(self.sent), 2, "a later hold texts again")
        self.assertIn("A message may already have gone out: check report.md before resending.", self.sent[1])

    def test_told_on_machine_hold(self):
        cases = (("this Mac is low on memory", lambda: mock.patch.object(board, "ram_room", return_value=0), False),
                 ("the network is down", lambda: mock.patch.object(serve, "net_down", return_value=True), False),
                 ("this Mac's CPU is busy", lambda: mock.patch.object(board, "cpu_load_pct", return_value=999), False),
                 ("this Mac is too busy or low on memory",
                  lambda: mock.patch.object(board, "hand_hold", return_value="swap is 99% full"), True))
        for words, patch, manual in cases:
            with self.subTest(words=words):
                del self.sent[:]
                root, job_id = self.job(title="Text " + words)
                self.edit(root, job_id, stage="spec", started_by="runall")
                with patch(), mock.patch.object(serve, "cpu_exempt", return_value=False):
                    self.assertIsNone(self.spawn(root, job_id, manual=manual))
                    self.settle()
                self.assertEqual(len(self.sent), 1, self.sent)
                self.assertIn("has not run: " + words + ". It stays queued", self.sent[0])
        self.assertEqual(self.launches, [])

    def test_no_text_for_a_reinstall_or_now_task_wait(self):
        cases = (("reinstalling", lambda: mock.patch.object(serve, "reinstall_async", return_value="wait"), False),
                 ("now_task", lambda: mock.patch.object(serve, "now_task_holder", return_value="messageManager/9"), True))
        for name, patch, manual in cases:
            with self.subTest(name=name):
                root, job_id = self.job(title="Text " + name)
                self.edit(root, job_id, stage="spec", started_by="hand")
                with patch():
                    self.assertIsNone(self.spawn(root, job_id, manual=manual))
                    self.settle()
                self.assertEqual(self.sent, [])
        self.assertEqual(self.launches, [])

    def test_told_when_claude_is_missing(self):
        root, job_id = self.job()
        self.claude_missing = True
        with mock.patch.object(serve, "claude_missing_note"):  # job 3237: queued, never raised out of spawn
            self.assertIsNone(self.spawn(root, job_id, manual=True))
        self.settle()
        self.wait_until(lambda: self.sent, bool)
        self.assertTrue(board.find(board.read_board(root), job_id).get("play_queued"))
        self.assertEqual(len(self.sent), 1, self.sent)
        self.assertIn("the claude CLI is missing on this Mac", self.sent[0])

    def test_no_text_for_other_jobs(self):
        self.usage("main", 100)
        self.usage("owa", 100)
        root, job_id = self.job("onewitharts")
        with mock.patch.object(board, "ram_room", return_value=0):
            self.assertIsNone(self.spawn(root, job_id, manual=True))
        self.settle()
        self.assertEqual(self.sent, [])

    def test_no_text_when_the_job_is_gone_before_the_send(self):
        self.full()
        root, job_id = self.job()
        later = []
        with mock.patch.object(serve, "message_thread", side_effect=later.append):
            self.assertIsNone(self.spawn(root, job_id, manual=True))
        self.edit(root, job_id, stage="aborted")
        for send_now in later:
            send_now()
        self.settle()
        self.assertEqual((len(later), self.sent), (1, []))

    def test_no_hold_text_when_the_job_left_the_queue_before_the_send(self):
        self.full()
        root, job_id = self.job()
        later = []
        with mock.patch.object(serve, "message_thread", side_effect=later.append):
            self.assertIsNone(self.spawn(root, job_id, manual=True))
        with board.locked_board(root) as b:
            board.find(b, job_id).pop("play_queued")
        for send_now in later:
            send_now()
        self.assertEqual((len(later), self.sent), (1, []))

    def run_of(self, action, log=""):
        root, job_id = self.job(title="Text Sam " + action)
        self.edit(root, job_id, stage="build")
        path = self.spawn(root, job_id, action, manual=True)
        self.settle()
        if log:
            (root / path).write_text(log)
        self.launches[-1][2].code = 1
        return root, job_id

    def ended(self, root):
        flagged = serve.respawn_exited(root.parent.name, root)
        self.settle()
        return flagged

    def test_told_when_run_ends_on_limit(self):
        for action in ("start", "resume", "approve", "rework"):
            with self.subTest(action=action):
                del self.sent[:]
                root, job_id = self.run_of(action, "You've hit your weekly limit. resets 5pm\n")
                self.ended(root)
                self.ended(root)
                self.assertEqual(len(self.sent), 1, self.sent)
                self.assertIn(job_id, self.sent[0])
                self.assertIn("stopped on a usage limit", self.sent[0])
                self.assertIn("check report.md before resending", self.sent[0])
                self.assertIn("Nothing restarts it by itself", self.sent[0])
        self.assertEqual(len(self.launches), 4, "nothing restarted")

    def test_told_when_run_ends_mid_job(self):
        root, job_id = self.run_of("approve")
        self.ended(root)
        self.assertEqual(len(self.sent), 1, self.sent)
        self.assertIn("ended before finishing", self.sent[0])

    def test_no_run_end_text_when_it_finished_or_asked_or_was_paused(self):
        for fields in ({"stage": "done"}, {"stage": "needs-human"}, {"paused": True}):
            with self.subTest(fields=fields):
                root, job_id = self.run_of("resume " and "resume")
                self.edit(root, job_id, **fields)
                self.ended(root)
        self.assertEqual(self.sent, [])

    def test_no_run_end_text_while_the_run_is_live_or_another_session_has_it(self):
        root, job_id = self.run_of("resume")
        self.launches[-1][2].code = None
        self.ended(root)
        self.launches[-1][2].code = 0
        with mock.patch.object(board, "session_alive_fn", return_value=lambda job: True):
            self.ended(root)
        self.assertEqual(self.sent, [])
        self.ended(root)
        self.assertEqual(len(self.sent), 1)

    def test_failed_tell_is_retried(self):
        self.full()
        root, job_id = self.job()
        self.send_ok = False
        self.spawn(root, job_id, manual=True)
        self.settle()
        self.send_ok = True
        self.spawn(root, job_id, manual=True)
        self.settle()
        self.spawn(root, job_id, manual=True)
        self.settle()
        self.assertEqual(len(self.sent), 2)

    def test_failed_run_end_tell_is_retried(self):
        root, job_id = self.run_of("resume")
        self.send_ok = False
        self.ended(root)
        self.send_ok = True
        self.ended(root)
        self.ended(root)
        self.assertEqual(len(self.sent), 2)

    def test_a_start_during_the_send_leaves_no_mark(self):
        root, job_id = self.job()

        def send(text):
            self.sent.append(text)
            serve.clear_message_told(root, job_id)
            return True

        self.assertTrue(serve.tell_message_held(root, job_id, "has not run: x.", send=send))
        self.assertTrue(serve.tell_message_held(root, job_id, "has not run: x.", send=send))
        self.assertEqual(len(self.sent), 2)

    def test_one_send_at_a_time(self):
        root, job_id = self.job()

        def send(text):
            self.sent.append(text)
            serve.tell_message_held(root, job_id, "has not run: x.", send=send)  # a second attempt mid-send
            return True

        serve.tell_message_held(root, job_id, "has not run: x.", send=send)
        self.assertEqual(len(self.sent), 1)

    def test_default_send_texts_through_imsg_send(self):
        home = self.tmp / "home"
        script = home / ".claude" / "scripts" / "imsg-send.sh"
        script.parent.mkdir(parents=True)
        out = self.tmp / "sent.txt"
        script.write_text('#!/bin/sh\nprintf "%s|%s" "$1" "$2" > "' + str(out) + '"\nexit "${FAIL:-0}"\n')
        script.chmod(0o755)
        (self.tmp / "alert-to.txt").write_text("alert-handle\n")
        root, job_id = self.job()
        env = {"HOME": str(home), "SCRUM_PULSE": str(self.tmp / "pulse.log")}
        with mock.patch.object(serve, "MESSAGE_SEND", None), mock.patch.dict(os.environ, env):
            with mock.patch.dict(os.environ, FAIL="1"):
                self.assertFalse(serve.tell_message_held(root, job_id, "has not run: x."))
            self.assertTrue(serve.tell_message_held(root, job_id, "has not run: x."))
        self.assertEqual(out.read_text().split("|")[0], "alert-handle")
        self.assertIn("Message job " + job_id, out.read_text().split("|")[1])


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
