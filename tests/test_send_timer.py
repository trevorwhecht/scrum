"""Job 3476: an approved message with a send time goes out from send_timer.py, with no session and no launch gate."""
import contextlib, io, json, os, shutil, subprocess, sys, tempfile, threading, unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "trevskills-scrum"))
os.environ.pop("SCRUM_SHOP", None)
_TMP = tempfile.mkdtemp()
os.environ["SCRUM_MUTE"] = "1"
os.environ["SCRUM_REGISTRY"] = os.path.join(_TMP, "projects.json")  # never the real registry, pulse or alert-to.txt
os.environ["SCRUM_PULSE"] = os.path.join(_TMP, "pulse.log")
os.environ["SCRUM_PS"] = os.devnull
os.environ["SCRUM_FREE_RAM"] = "100"
os.environ["SCRUM_VM_PRESSURE"] = "1"
os.environ["SCRUM_SWAP_PCT"] = "1"
os.environ["SCRUM_CPU_BUSY_PCT"] = "1"
os.environ["SCRUM_CPU_LOAD_PCT"] = "1"
os.environ["SCRUM_COOLDOWN"] = os.path.join(os.devnull, "no-cooldown")
os.environ.setdefault("SCRUM_USAGE", os.path.join(os.devnull, "no-usage.json"))
import board  # noqa: E402

DYLAN = "0123456789abcdef"
CALLIE = "fedcba9876543210"
WORDS = "Hi Dylan, the shirts are ready.\nSee you by 9am."
AT = "2027-01-15T07:00:00-08:00"  # a Friday
DUE = datetime(2027, 1, 15, 15, 0, tzinfo=timezone.utc).timestamp()
MIN = 60


class TimedSendBase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp()))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = self.tmp / "messageManager"
        self.root = self.repo / "scrum"
        (self.root / "jobs").mkdir(parents=True)
        self.drafts = self.tmp / "drafts"
        self.drafts.mkdir()
        registry = self.tmp / "projects.json"
        registry.write_text(json.dumps([str(self.repo)]))
        env = mock.patch.dict(os.environ, {"SCRUM_REGISTRY": str(registry), "MESSAGE_HELPER_DRAFTS": str(self.drafts)})
        env.start()
        self.addCleanup(env.stop)
        self.clock = DUE - 3600  # the approval is given an hour before the send, whatever day the test runs
        patch = mock.patch.object(board, "now", side_effect=lambda: datetime.fromtimestamp(self.clock, timezone.utc).isoformat(timespec="seconds"))
        patch.start()
        self.addCleanup(patch.stop)
        patch = mock.patch.object(board.time, "time", side_effect=lambda: self.clock)
        patch.start()
        self.addCleanup(patch.stop)
        self.sent, self.texts = [], []
        self.reply = {"status": "sent", "reason": ""}

    def job(self, title="Email Dylan", stage="build"):
        jid = board.cmd_new(self.root, title)
        d = self.root / "jobs" / jid
        d.mkdir(parents=True, exist_ok=True)
        (d / "feature.md").write_text(f"{title}\nLane: task\nFor later: yes\n\n## Request\nSend it.\n")
        board.cmd_set(self.root, jid, ["lane=task", f"stage={stage}"])
        return jid

    def draft(self, draft_id=DYLAN, **over):
        record = {"id": draft_id, "person": "Dylan", "channel": "gmail", "text": WORDS, "to": "d@example.com",
                  "created": self.clock, "phones": [], **over}
        (self.drafts / f"{draft_id}.json").write_text(json.dumps(record))
        return record

    def entry(self, draft_id=DYLAN, **over):
        entry = {"recipient": "Dylan", "message": WORDS, "draft_id": draft_id, "send_at": AT, **over}
        return {k: v for k, v in entry.items() if v is not None}

    def approve(self, jid, *entries):
        (self.root / "jobs" / jid / "approval.json").write_text(json.dumps(
            {"sends": list(entries) or [self.entry()], "approved_by": "trevor", "at": board.now()}))

    def armed(self, draft_id=DYLAN, at=AT, **kw):
        """A waiting job whose approved draft is on the timer."""
        jid = self.job()
        self.draft(draft_id)
        self.approve(jid)
        board.cmd_send_at(self.root, jid, draft_id, at, **kw)
        return jid

    def row(self, jid):
        return board.find(board.read_board(self.root), jid)

    def path(self, jid, name="timed-send.json"):
        return self.root / "jobs" / jid / name

    def entries(self, jid):
        return json.loads(self.path(jid).read_text())


class SendAtTest(TimedSendBase):
    def test_send_at_arms_only_an_approved_draft(self):
        jid = self.job()
        self.draft()
        self.approve(jid)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            board.main(["--dir", str(self.root), "send-at", jid, "--draft", DYLAN, "--at", AT])
        self.assertEqual(json.loads(out.getvalue()), {"id": jid, "armed": 1, "reason": "sends at 7:00 AM Pacific"})
        row = self.row(jid)
        self.assertEqual((row["stage"], row["reason"]), ("waiting", "sends at 7:00 AM Pacific"))
        self.assertEqual([k for k in ("wake", "wake_at", "depends_on") if k in row], [])
        (entry,) = self.entries(jid)
        self.assertEqual((entry["draft_id"], entry["recipient"], entry["send_at"], entry["stale_after"], entry["check"], entry["status"]),
                         (DYLAN, "Dylan", "2027-01-15T15:00:00+00:00", "2027-01-15T17:00:00+00:00", None, "armed"))
        # a card Send's own approval.json arms too
        card = self.job("Card")
        self.draft(CALLIE, person="Callie", text="Hi Callie.", channel="text")
        self.path(card, "approval.json").write_text(json.dumps({"draft_id": CALLIE, "person": "Callie", "channel": "text",
                                                                "message": "Hi Callie.", "approved_by": "trevor", "via": "card", "at": board.now()}))
        board.cmd_send_at(self.root, card, CALLIE, "2027-01-16T07:00:00-08:00", stale_after="2027-01-16T08:00:00-08:00")
        self.assertEqual(self.row(card)["reason"], "sends at Sat 7:00 AM Pacific")  # not today: the weekday
        self.assertEqual(self.entries(card)[0]["stale_after"], "2027-01-16T16:00:00+00:00")

    def test_send_at_time_across_the_clock_change(self):
        """2027-03-14 springs forward: the stored offset, not this Mac's zone, decides the moment."""
        self.assertEqual(board.timed_text(datetime(2027, 3, 14, 9, 30, tzinfo=timezone.utc).timestamp(), DUE), "Sun Mar 14, 1:30 AM")
        self.assertEqual(board.timed_text(datetime(2027, 3, 14, 10, 30, tzinfo=timezone.utc).timestamp(), DUE), "Sun Mar 14, 3:30 AM")
        self.assertEqual(board.timed_text(datetime(2027, 11, 7, 9, 30, tzinfo=timezone.utc).timestamp(), DUE), "Sun Nov 7, 1:30 AM")
        self.assertEqual(board.timed_text(datetime(2027, 1, 15, 20, 5, tzinfo=timezone.utc).timestamp(), DUE), "12:05 PM")

    def test_send_at_refusals_write_nothing(self):
        jid = self.job()
        self.draft()
        self.approve(jid)
        folder = self.root / "jobs" / jid
        (folder / "check.py").write_text("")
        (folder / "sub").mkdir()
        (self.root / "jobs" / "out.py").write_text("")

        def refused(why, word, draft=DYLAN, at=AT, **kw):
            before = (self.root / "board.json").read_text()
            with self.subTest(why):
                with self.assertRaises(SystemExit) as caught:
                    board.cmd_send_at(self.root, jid, draft, at, **kw)
                self.assertIn(word, str(caught.exception))
                self.assertFalse(self.path(jid).exists())
                self.assertEqual((self.root / "board.json").read_text(), before)
        refused("no offset", "offset", at="2027-01-15T07:00:00")
        refused("not a time", "offset", at="7am")
        refused("not a string", "offset", at=7)
        refused("stale equals at", "stale", stale_after=AT)
        refused("stale before at", "stale", stale_after="2027-01-15T06:00:00-08:00")
        refused("stale no offset", "offset", stale_after="2027-01-15T09:00:00")
        for bad in ("../out.py", "gone.py", "sub", "", ".", str(folder / "check.py")):
            refused(f"check {bad!r}", "check", check=bad)
        refused("check not a string", "check", check=5)
        refused("unknown draft", "no draft", draft=CALLIE)
        self.draft(CALLIE, person="Callie", text="Hi Callie.")
        refused("draft not in the approval", "approv", draft=CALLIE)
        self.draft(CALLIE)  # the same person and words, but Trevor approved the other draft
        refused("same words, another draft", "approv", draft=CALLIE)
        self.draft(text="Other words.")
        refused("words changed", "approv")
        self.draft(person="Bob")
        refused("another person", "person")
        self.draft(sent=1.0)
        refused("already sent", "already sent")
        self.draft(retired=CALLIE)
        refused("retired", "retired")
        self.draft()
        self.path(jid, "approval.json").write_text("{nope")
        refused("approval unreadable", "approval.json")
        self.path(jid, "approval.json").unlink()
        refused("no approval", "approval")
        card = {"draft_id": DYLAN, "person": "Dylan", "channel": "gmail", "message": WORDS, "approved_by": "trevor", "via": "card"}
        self.path(jid, "approval.json").write_text(json.dumps(card))
        self.draft(CALLIE)
        refused("a card's approval, same words, another draft", "another draft", draft=CALLIE)
        self.draft(text="Other words.")
        refused("a card's approval, words changed", "message differs")
        self.draft()
        self.approve(jid)
        self.clock = DUE + 3 * 3600
        refused("the latest time has passed", "passed")
        self.clock = DUE - 3600
        board.cmd_set(self.root, jid, ["stage=done"])
        refused("done", "done")
        gone = self.job("Aborted")
        self.approve(gone)
        board.cmd_abort(self.root, gone, False)
        jid = gone
        refused("aborted", "aborted")

    def test_armed_job_is_not_woken(self):
        jid = self.job()
        self.draft()
        self.approve(jid)
        with board.locked_board(self.root) as b:  # left over from an older wait and a queued pick
            board.find(b, jid).update(wake=f"approve {jid}", wake_at=1, depends_on=["x"], play_queued="2027-01-15T00:00:00+00:00",
                                      queued_launch={"action": "resume"}, answer_note="n")
        board.cmd_send_at(self.root, jid, DYLAN, AT)
        self.clock = DUE + MIN
        self.assertEqual(board.wake_waiting(self.root), {"ready": [], "lost": []})
        row = self.row(jid)
        self.assertEqual(row["stage"], "waiting")
        self.assertEqual([k for k in ("wake", "wake_at", "depends_on", "play_queued", "queued_launch", "answer_note") if k in row], [])

    def test_timed_run_all_child_is_not_claimed(self):
        parent = board.cmd_new(self.root, "Run all")
        jid = self.armed()
        with board.locked_board(self.root) as b:
            board.find(b, parent).update(lane="runall", stage="running", children=[jid])
            board.find(b, jid).update(parent=parent)
        out = board.cmd_ready(self.root, parent, manual=True)
        self.assertEqual(out["ready"], [])
        self.assertEqual((self.row(jid)["stage"], self.row(parent)["stage"], self.row(parent)["reason"]),
                         ("waiting", "running", f"waiting on you in: {jid}"))
        by_id = {j["id"]: j for j in board.read_board(self.root)["jobs"]}
        bigboy = {**by_id[parent], "lane": "bigboy"}
        self.assertTrue(board.parked_bigboy(bigboy, by_id, set(), self.root))  # nothing is about to start
        self.assertFalse(board.parked_bigboy(bigboy, {**by_id, jid: {**by_id[jid], "sendAt": None}}, set(), self.root))
        human = self.job("Stopped")
        board.cmd_ask(self.root, human, "Which one?", [f"A=resume {human}", f"B=abort {human}"], title="BUILDER_BLOCKED")
        with board.locked_board(self.root) as b:
            board.find(b, parent)["children"].append(human)
            board.find(b, human)["parent"] = parent
        board.cmd_ready(self.root, parent, manual=True)
        self.assertEqual(self.row(parent)["reason"], f"waiting on you in: {human}")  # the child Trevor must answer is named first
        with board.locked_board(self.root) as b:  # without the timer it is an ordinary child and is claimed
            board.find(b, jid).pop("sendAt")
        self.assertEqual(board.cmd_ready(self.root, parent, manual=True)["ready"], [jid])

    def test_send_time_leaves_the_row_with_the_waiting_stage(self):
        jid = self.armed()
        self.assertEqual(self.row(jid)["sendAt"], DUE)
        board.cmd_set(self.root, jid, ["stage=build"])
        self.assertNotIn("sendAt", self.row(jid))

    def test_rearm_replaces_unsent_entry(self):
        jid = self.armed()
        board.cmd_send_at(self.root, jid, DYLAN, "2027-01-15T08:00:00-08:00")  # a new time
        self.assertEqual([(e["draft_id"], e["send_at"]) for e in self.entries(jid)], [(DYLAN, "2027-01-15T16:00:00+00:00")])
        self.draft(CALLIE, text="New words.")  # a new draft for Dylan, approved in place of the old
        self.approve(jid, self.entry(CALLIE, message="New words."))
        board.cmd_send_at(self.root, jid, CALLIE, AT)
        self.assertEqual([(e["draft_id"], e["send_at"]) for e in self.entries(jid)], [(CALLIE, "2027-01-15T15:00:00+00:00")])
        # an email and a text to one person, approved together, are two sends: neither replaces the other
        both = self.job("Two to Dylan")
        self.draft()
        self.draft(CALLIE, text="And a text.", channel="text")
        self.approve(both, self.entry(), self.entry(CALLIE, message="And a text."))
        board.cmd_send_at(self.root, both, DYLAN, AT)
        board.cmd_send_at(self.root, both, CALLIE, AT)
        self.assertEqual([e["draft_id"] for e in self.entries(both)], [DYLAN, CALLIE])
        # another person's send, approved earlier, stays; so does one to Dylan that is out
        entries = self.entries(both)
        entries[0]["status"], entries[1]["recipient"] = "sent", "Callie"
        self.path(both).write_text(json.dumps(entries))
        self.draft("aaaaaaaaaaaaaaaa", text="Third.")
        self.approve(both, self.entry("aaaaaaaaaaaaaaaa", message="Third."))
        board.cmd_send_at(self.root, both, "aaaaaaaaaaaaaaaa", AT)
        self.assertEqual([e["draft_id"] for e in self.entries(both)], [DYLAN, CALLIE, "aaaaaaaaaaaaaaaa"])
        self.approve(both)
        for status in ("sending", "sent"):
            with self.subTest(status):
                entries = self.entries(both)
                entries[0]["status"] = status
                self.path(both).write_text(json.dumps(entries))
                before = self.path(both).read_text()
                with self.assertRaises(SystemExit) as caught:
                    board.cmd_send_at(self.root, both, DYLAN, AT)
                self.assertIn(status, str(caught.exception))
                self.assertEqual(self.path(both).read_text(), before)

    def test_a_malformed_timer_file_is_refused(self):
        jid = self.armed()
        (good,) = self.entries(jid)
        self.assertEqual(board.read_timed_sends(self.root, jid), [good])
        cases = {"an object": {"a": 1}, "an empty object": {}, "not objects": ["x"], "no recipient": [{**good, "recipient": None}], "no status": [{**good, "status": None}],
                 "bad send_at": [{**good, "send_at": "2027-01-15T07:00:00"}], "no draft": [{**good, "draft_id": None}],
                 "no stale_after": [{**good, "stale_after": None}], "no armed_at": [{**good, "armed_at": None}]}
        for why, data in cases.items():
            with self.subTest(why):
                self.path(jid).write_text(json.dumps(data))
                with self.assertRaises(ValueError):
                    board.read_timed_sends(self.root, jid)
                with self.assertRaises(SystemExit) as caught:
                    board.cmd_send_at(self.root, jid, DYLAN, AT)
                self.assertIn("unreadable", str(caught.exception))
        unarmed = [{"recipient": "Dylan", "send_at": good["send_at"], "status": "unarmed"}]
        self.path(jid).write_text(json.dumps(unarmed))
        self.assertEqual(board.read_timed_sends(self.root, jid), unarmed)

    def test_asked_timed_sends_need_a_time_and_a_draft_each(self):
        jid = self.job()
        self.assertEqual(board.asked_timed_sends(self.root, jid), [])

        def ask(*sends):
            with board.locked_board(self.root):
                board.questions_log(self.root, {"job": jid, "options": [{"key": "a"}], **({"sends": list(sends)} if sends else {})})
            return board.asked_timed_sends(self.root, jid)
        self.assertEqual(ask(self.entry(), self.entry(CALLIE)), [self.entry(), self.entry(CALLIE)])
        self.assertEqual(ask(self.entry(), self.entry(send_at=None)), [])
        self.assertEqual(ask(self.entry(None)), [])
        self.assertEqual(ask(self.entry(message="")), [])
        self.assertEqual(ask(), [])


class TimerBase(TimedSendBase):
    def setUp(self):
        super().setUp()
        import send_timer
        self.timer = send_timer
        self.checks = []
        self.check_result = (0, "")
        self.text_ok = True

    def run_fake(self, argv, **kw):
        """Stands in for subprocess.run: a check script or `message_helper send`. No real command ever runs."""
        if argv[0] == "python3":
            self.checks.append((argv, kw))
            if isinstance(self.check_result, BaseException):
                raise self.check_result
            code, out = self.check_result
            return subprocess.CompletedProcess(argv, code, out, "")
        self.sent.append((argv, kw))
        self.at_send = {p.parent.name: json.loads(p.read_text())[0]["status"] for p in (self.root / "jobs").glob("*/timed-send.json") if p.is_file()}
        if isinstance(self.reply, BaseException):
            raise self.reply
        if isinstance(self.reply, str):
            return subprocess.CompletedProcess(argv, 0, self.reply, "")
        if self.reply["status"] == "sent":  # message_helper marks its own draft
            path = self.drafts / f"{argv[6]}.json"
            path.write_text(json.dumps({**json.loads(path.read_text()), "sent": self.clock}))
        return subprocess.CompletedProcess(argv, 0, json.dumps(self.reply) + "\n", "")

    def alert(self, text):
        self.texts.append(text)
        return self.text_ok

    def tick(self, at):
        self.clock = at
        self.timer.tick(self.root, now=at, run=self.run_fake, alert=self.alert)


class SendTimerTest(TimerBase):
    def test_due_send_goes_out_with_all_gates_closed(self):
        cool = self.tmp / "cooldown"
        cool.write_text("")
        shut = {"SCRUM_COOLDOWN": str(cool), "SCRUM_FREE_RAM": "1", "SCRUM_VM_PRESSURE": "4", "SCRUM_SWAP_PCT": "99",
                "SCRUM_CPU_BUSY_PCT": "100", "SCRUM_CPU_LOAD_PCT": "900"}
        self.draft(subject="Your shirts", cc=["a@example.com", "b@example.com"], attach=["/tmp/front.pdf"])
        jid = self.job()
        self.approve(jid)
        board.cmd_send_at(self.root, jid, DYLAN, AT)
        with mock.patch.dict(os.environ, shut), mock.patch.object(board, "spawn", side_effect=AssertionError("a session started")):
            self.assertIsNotNone(board.machine_ok(str(self.root), claim=True))  # the gates really are closed
            self.tick(DUE - 1)
            self.assertEqual(self.sent, [])
            self.tick(DUE)
        ((argv, kw),) = self.sent
        self.assertTrue(argv[0].endswith("uv"), argv[0])
        self.assertEqual(argv[1:], ["run", "python", "-m", "message_manager.core.message_helper", "send", DYLAN, "--person=Dylan",
                                    "--channel=gmail", f"--text={WORDS}", "--subject=Your shirts", "--cc=a@example.com",
                                    "--cc=b@example.com", "--attach=/tmp/front.pdf", "--yes"])
        self.assertEqual((kw["cwd"], kw["timeout"]), (str(self.repo), 180))
        self.assertEqual(self.texts, [])

    def test_sent_job_is_done_with_report_line(self):
        jid = self.job()
        self.draft()
        self.draft(CALLIE, person="Callie", text="Hi Callie.", channel="text")
        self.approve(jid, self.entry(), self.entry(CALLIE, recipient="Callie", message="Hi Callie.", send_at="2027-01-15T08:00:00-08:00"))
        self.path(jid, "report.md").write_text("Drafted both.")
        board.cmd_send_at(self.root, jid, DYLAN, AT)
        self.tick(DUE + 5)  # Callie's is approved but not on the timer yet: the job is not done
        self.assertEqual(self.path(jid, "report.md").read_text().splitlines(),
                         ["Drafted both.", "SENT 2027-01-15 7:00 am PST to Dylan by gmail: Hi Dylan, the shirts are ready.\\nSee you by 9am."])
        self.assertEqual(self.row(jid)["stage"], "waiting")
        log = (self.root / "timed-send.log").read_text()
        self.assertIn(f"{jid} {DYLAN} to Dylan: sent\n", log)
        self.assertNotIn("text:", log)
        board.cmd_send_at(self.root, jid, CALLIE, "2027-01-15T08:00:00-08:00")
        self.assertEqual(self.row(jid)["reason"], "sends at 8:00 AM Pacific")
        self.tick(DUE + 60 * MIN)
        lines = self.path(jid, "report.md").read_text().splitlines()
        self.assertEqual(lines[2:], ["SENT 2027-01-15 8:00 am PST to Callie by text: Hi Callie.", "Done: sent to Dylan by gmail, Callie by text."])
        self.assertEqual(self.row(jid)["stage"], "done")
        self.assertEqual([a[0][6] for a in self.sent], [DYLAN, CALLIE])

    def test_reason_moves_to_the_next_send(self):
        jid = self.job()
        self.draft()
        self.draft(CALLIE, person="Callie", text="Hi Callie.")
        self.approve(jid, self.entry(), self.entry(CALLIE, recipient="Callie", message="Hi Callie."))
        board.cmd_send_at(self.root, jid, DYLAN, AT)
        board.cmd_send_at(self.root, jid, CALLIE, "2027-01-15T08:00:00-08:00")
        self.assertEqual(self.row(jid)["reason"], "sends at 7:00 AM Pacific")
        self.tick(DUE)
        self.assertEqual((self.row(jid)["stage"], self.row(jid)["reason"]), ("waiting", "sends at 8:00 AM Pacific"))
        row = self.row(jid)
        self.tick(DUE + MIN)
        self.assertEqual(self.row(jid), row)  # written once, not every tick
        stale_row = {**row, "sendAt": DUE}
        board.cmd_set(self.root, jid, ["stage=build"])  # moved on between the timer's read and its write
        with mock.patch.object(self.timer, "job_row", return_value=stale_row):
            self.timer.finish(self.root, jid, self.entries(jid), {})
        self.assertNotIn("sendAt", self.row(jid))

    def sent_entry(self, jid, **over):
        entries = self.entries(jid)
        entries[0].update(status="sent", sent_at="2027-01-15T15:00:00+00:00", **over)
        self.path(jid).write_text(json.dumps(entries))

    def test_a_sent_message_is_reported_after_a_restart(self):
        """serve.py died between the send and its report line: the next tick writes it once, the draft file gone or not."""
        jid = self.armed()
        self.sent_entry(jid)
        (self.drafts / f"{DYLAN}.json").unlink()
        self.tick(DUE + MIN)
        self.assertEqual((self.sent, self.row(jid)["stage"]), ([], "done"))
        self.assertEqual(self.path(jid, "report.md").read_text(),
                         "SENT 2027-01-15 7:00 am PST to Dylan by an unknown channel: (the draft file is gone)\n"
                         "Done: sent to Dylan by an unknown channel.\n")

    def test_only_a_job_waiting_for_the_timer_is_closed(self):
        def pause(jid):
            with board.locked_board(self.root) as b:
                board.find(b, jid)["paused"] = True

        def other_wait(jid):
            with board.locked_board(self.root) as b:
                board.find(b, jid).pop("sendAt")
        for why, move in (("paused", pause), ("waiting on something else", other_wait)):
            with self.subTest(why):
                self.setUp()
                jid = self.armed()
                self.sent_entry(jid)
                move(jid)
                self.tick(DUE + MIN)
                self.assertEqual((self.row(jid)["stage"], "Done:" in self.path(jid, "report.md").read_text()), ("waiting", False))
        self.assertTrue(self.timer.closed(None))  # removed from the board
        self.setUp()  # nothing went out: never done
        jid = self.armed()
        self.path(jid, "report.md").write_text("Drafted.\n")
        self.sent_entry(jid)
        self.path(jid).write_text(json.dumps([{**self.entries(jid)[0], "status": "failed", "asked": True, "final_told": True}]))
        self.tick(DUE + MIN)
        self.assertEqual((self.row(jid)["stage"], self.path(jid, "report.md").read_text()), ("waiting", "Drafted.\n"))

    def test_a_failed_send_handed_back_does_not_keep_the_job_open(self):
        jid = self.armed()
        self.reply = {"status": "failed", "reason": "no Gmail"}
        self.tick(DUE)
        self.assertEqual(self.row(jid)["stage"], "needs-human")
        self.draft(CALLIE, person="Callie", text="Hi Callie.")
        self.approve(jid, self.entry(CALLIE, recipient="Callie", message="Hi Callie."))
        board.cmd_send_at(self.root, jid, CALLIE, "2027-01-15T08:00:00-08:00")
        self.reply = {"status": "sent"}
        self.tick(DUE + 60 * MIN)
        self.assertEqual((self.row(jid)["stage"], len(self.texts)), ("done", 1))

    def test_check_exit_codes(self):
        def armed():
            self.setUp()
            jid = self.job()
            self.path(jid, "check.py").write_text("")
            self.draft()
            self.approve(jid)
            board.cmd_send_at(self.root, jid, DYLAN, AT, check="check.py")
            return jid
        jid = armed()
        self.tick(DUE)
        ((argv, kw),) = self.checks
        self.assertEqual((argv, kw["cwd"], kw["timeout"]), (["python3", str(self.path(jid, "check.py"))], str(self.repo), 60))
        self.assertEqual(len(self.sent), 1)

        self.assertEqual(self.timer.run_check(self.path(jid, "check.py"), self.repo, lambda *a, **kw: subprocess.CompletedProcess(a, 1, " \n", "a\nTypeError: x\n")),
                         ("stop", "TypeError: x"))  # a script that crashed says so on stderr
        for out, reason in (("looking\nhe already replied\n\n", "he already replied"), ("", "no detail")):
            with self.subTest(out=out):
                jid = armed()
                self.check_result = (1, out)
                self.tick(DUE)
                self.assertEqual(self.texts, [f"Job {jid}'s message to Dylan was not sent and will not be sent by itself. "
                                              f"It was due 7:00 AM. Why: {reason}."])
                self.check_result = (0, "")
                self.tick(DUE + MIN)
                self.assertEqual((self.sent, len(self.checks)), ([], 1))

        for why, result in (("exit 2", (2, "boom")), ("killed", (-9, "")), ("timeout", subprocess.TimeoutExpired("python3", 60)),
                            ("no python3", FileNotFoundError("python3")), ("missing file", None)):
            with self.subTest(why):
                jid = armed()
                if result is None:
                    self.path(jid, "check.py").unlink()
                else:
                    self.check_result = result
                self.tick(DUE)
                self.assertEqual((self.sent, self.texts), ([], []))
                self.assertEqual((self.entries(jid)[0]["status"], self.entries(jid)[0]["reason"]), ("armed", "the check could not run"))
                self.path(jid, "check.py").write_text("")
                self.check_result = (0, "")
                self.tick(DUE + 20)
                self.assertEqual(len(self.sent), 1)

    def test_job_moved_during_the_check_is_not_sent(self):
        """Trevor removes the job, or the draft is revised, while the check runs: the state is read again before the send."""
        for why, move in (("aborted", lambda jid: board.cmd_abort(self.root, jid, False)),
                          ("draft revised", lambda jid: self.draft(retired=CALLIE))):
            with self.subTest(why):
                self.setUp()
                jid = self.job()
                self.path(jid, "check.py").write_text("")
                self.draft()
                self.approve(jid)
                board.cmd_send_at(self.root, jid, DYLAN, AT, check="check.py")
                real = self.run_fake

                def run(argv, **kw):
                    if argv[0] == "python3":
                        move(jid)
                    return real(argv, **kw)
                self.clock = DUE
                self.timer.tick(self.root, now=DUE, run=run, alert=self.alert)
                self.assertEqual(self.sent, [])
                if why == "aborted":
                    self.assertEqual((self.entries(jid)[0]["reason"], self.texts), (None, []))
                    self.timer.tell(self.root, jid, lambda: DUE + 180 * MIN, self.alert, {})  # closed after the tick listed it
                    self.assertEqual(self.texts, [])

    def test_late_text_once_with_reason(self):
        jid = self.armed()
        self.reply = {"status": "refused", "reason": "could not check the order's state: try again"}
        self.tick(DUE)
        self.tick(DUE + 5 * MIN - 1)
        self.assertEqual(self.texts, [])
        self.tick(DUE + 5 * MIN)
        late = [f"Job {jid}'s message to Dylan has not gone out. It was due 7:00 AM. Why: could not check the order's state: "
                "try again. I keep trying until 9:00 AM."]
        self.assertEqual(self.texts, late)
        self.tick(DUE + 6 * MIN)
        self.assertEqual(self.texts, late)
        self.reply = {"status": "sent", "reason": ""}
        self.tick(DUE + 7 * MIN)
        self.assertEqual((self.texts, self.row(jid)["stage"]), (late, "done"))

    def test_late_text_says_the_timer_was_not_running(self):
        jid = self.armed()
        self.clock = DUE + 6 * MIN
        with mock.patch.object(self.timer, "attempts", side_effect=RuntimeError("boom")):  # no attempt could be recorded
            self.tick(DUE + 6 * MIN)
        self.assertEqual(self.texts, [f"Job {jid}'s message to Dylan has not gone out. It was due 7:00 AM. "
                                      "Why: the send timer was not running. I keep trying until 9:00 AM."])

    def test_no_text_for_a_closed_job(self):
        for close in (lambda jid: board.cmd_abort(self.root, jid, False), lambda jid: board.cmd_set(self.root, jid, ["stage=done"])):
            self.setUp()
            jid = self.armed()
            close(jid)
            with mock.patch.object(self.timer, "attempts") as attempts:
                for at in (DUE, DUE + 6 * MIN, DUE + 180 * MIN):
                    self.tick(at)
            self.assertEqual(attempts.call_count, 0)
            self.assertEqual((self.sent, self.texts), ([], []))

    def pick(self, label, sends, **over):
        jid = self.job()
        self.path(jid, "pending-send.json").write_text(json.dumps(sends))
        board.cmd_ask(self.root, jid, "Send to Dylan?", [f"Send these words=resume {jid}", f"Approve=approve {jid}",
                                                         f"Remove this job=abort {jid} --cascade"], title="BUILDER_BLOCKED")
        key = {"Send these words": "a", "Approve": "b", "Remove this job": "c"}.get(label)
        if key:
            board.cmd_answer(self.root, jid, key, **over)
        return jid

    def test_late_text_for_approved_unarmed_send(self):
        text = "Job {}'s message to Dylan has not gone out. It was due 7:00 AM. Why: it was approved but never put on the send timer."
        def approval():
            jid = self.job()
            self.approve(jid)
            return jid
        for why, make, told in (("approval.json", approval, True),
                                ("Send these words", lambda: self.pick("Send these words", [self.entry()]), True),
                                ("a noted pick", lambda: self.pick("Send these words", [self.entry()], note="say hi too"), True),
                                ("Approve", lambda: self.pick("Approve", [self.entry()]), True),
                                ("no draft id", lambda: self.pick("Approve", [self.entry(None)]), True),
                                ("automatic pick", lambda: self.pick("Send these words", [self.entry()], auto=True), False),
                                ("auto-answer", lambda: self.pick("Send these words", [self.entry()], by="auto-answer"), False),
                                ("not picked", lambda: self.pick(None, [self.entry()]), False),
                                ("another pick", lambda: self.pick("Remove this job", [self.entry()]), False),
                                ("no send time", lambda: self.pick("Approve", [self.entry(send_at=None)]), False)):
            with self.subTest(why):
                self.setUp()
                self.draft()
                jid = make()
                self.tick(DUE + 5 * MIN - 1)
                self.assertEqual(self.texts, [])
                self.tick(DUE + 5 * MIN)
                self.tick(DUE + 6 * MIN)
                self.assertEqual(self.texts, [text.format(jid)] if told else [])
                self.assertEqual(self.sent, [])
                self.assertFalse((self.root / "timed-send.log").exists())  # no failure was swallowed

    def test_unarmed_text_follows_the_log_and_the_approval(self):
        def log(**line):
            with board.locked_board(self.root):
                board.questions_log(self.root, {"date": board.now(), **line})
        self.draft()
        jid = self.pick(None, [self.entry()])
        self.tick(DUE + 5 * MIN)
        self.assertEqual(self.texts, [])
        log(job=jid, pick="Approve")  # picked after a tick already read the log
        log(job=jid, kind="stall")  # not an answer
        log(job=jid, options=[{"key": "a"}])  # a later question about something else, and its answer
        log(job=jid, pick="Carry on")
        self.tick(DUE + 6 * MIN)
        self.assertEqual(len(self.texts), 1)

        def told(entries, *sends, at=True):
            """How many unarmed texts an approval gives beside these timer entries."""
            self.setUp()
            self.draft()
            jid = self.job()
            self.approve(jid, *sends)
            if not at:
                stored = json.loads(self.path(jid, "approval.json").read_text())
                self.path(jid, "approval.json").write_text(json.dumps({**stored, "at": None}))
            base = {"draft_id": DYLAN, "recipient": "Dylan", "send_at": "2027-01-15T18:00:00+00:00", "stale_after": "2027-01-15T19:00:00+00:00",
                    "check": None, "reason": None, "status": "armed", "armed_at": "2027-01-15T14:30:00+00:00"}
            self.path(jid).write_text(json.dumps([{**base, **e} for e in entries]))
            self.tick(DUE + 5 * MIN)
            self.assertFalse((self.root / "timed-send.log").exists() and "text:" in (self.root / "timed-send.log").read_text())
            return sum("never put on the send timer" in t for t in self.texts)
        failed = {"status": "failed", "final_told": True, "asked": True}
        self.assertEqual(told([{}]), 0)
        self.assertEqual(told([{}], at=False), 0)
        self.assertEqual(told([{"draft_id": CALLIE}], at=False), 0)  # an approval with no date: any send to Dylan covers it
        self.assertEqual(told([{"draft_id": CALLIE, "recipient": "Callie"}]), 1)  # someone else's
        self.assertEqual(told([{**failed}]), 0)  # it failed after this yes: its own text said so
        self.assertEqual(told([{**failed, "armed_at": "2027-01-14T14:30:00+00:00"}]), 1)  # an older try; this yes was never armed
        second = self.entry(CALLIE, message="And a text.")
        self.assertEqual(told([{}], self.entry(), second), 1)  # two sends to Dylan, only one armed

    def test_ordinary_jobs_get_no_timer_files(self):
        jid = self.job()
        self.tick(DUE)
        self.assertEqual(sorted(p.name for p in (self.root / "jobs" / jid).iterdir()), ["feature.md"])
        self.assertFalse((self.root / "timed-send.log").exists())

    def test_unarmed_text_skips_what_is_armed_or_sent(self):
        jid = self.armed()
        self.reply = {"status": "refused", "reason": "busy"}
        self.tick(DUE + 5 * MIN)
        self.assertEqual(len(self.texts), 1)  # the armed send's own late text, no second one for its approval
        self.setUp()
        self.draft(sent=1.0)  # the session sent it itself
        self.approve(self.job())
        self.tick(DUE + 5 * MIN)
        self.assertEqual(self.texts, [])
        self.setUp()  # a noted yes: the session revised the draft and put the new one on the timer
        self.draft()
        jid = self.pick("Send these words", [self.entry()], note="say hi too")
        self.draft(CALLIE, text="Hi too.")
        self.path(jid, "approval.json").write_text(json.dumps({"draft_id": CALLIE, "person": "Dylan", "channel": "gmail",
                                                               "message": "Hi too.", "at": board.now()}))
        board.cmd_send_at(self.root, jid, CALLIE, "2027-01-15T10:00:00-08:00")
        self.tick(DUE + 5 * MIN)
        self.assertEqual(self.texts, [])
        self.setUp()  # last week's send to Dylan does not hide this week's unarmed one
        jid = self.job()
        self.draft("aaaaaaaaaaaaaaaa", sent=1.0)
        self.path(jid).write_text(json.dumps([{"draft_id": "aaaaaaaaaaaaaaaa", "recipient": "Dylan", "send_at": "2027-01-08T15:00:00+00:00",
                                               "stale_after": "2027-01-08T17:00:00+00:00", "check": None, "status": "sent", "reason": None,
                                               "attempted_at": "2027-01-08T15:00:00+00:00", "armed_at": "2027-01-08T14:00:00+00:00", "reported": True}]))
        self.draft()
        self.approve(jid)
        self.tick(DUE + 5 * MIN)
        self.assertEqual(len(self.texts), 1)

    def test_failed_alert_retries(self):
        self.armed()
        self.reply = {"status": "refused", "reason": "busy"}
        self.text_ok = False
        self.tick(DUE + 5 * MIN)
        self.tick(DUE + 6 * MIN)
        self.assertEqual(len(self.texts), 2)
        self.text_ok = True
        self.tick(DUE + 7 * MIN)
        self.tick(DUE + 8 * MIN)
        self.assertEqual(len(self.texts), 3)

    def test_stale_send_is_never_attempted(self):
        jid = self.armed()
        self.tick(DUE + 120 * MIN)
        self.assertEqual(self.sent, [])
        words = (f"Job {jid}'s message to Dylan was not sent and will not be sent by itself. It was due 7:00 AM. "
                 "Why: the send timer was not running.")
        self.assertEqual(self.texts, [words])
        row = self.row(jid)
        self.assertEqual((row["stage"], row["question"], [(o["label"], o["command"]) for o in row["options"]]),
                         ("needs-human", words, [("Try again", f"resume {jid}"), ("Remove this job", f"abort {jid} --cascade")]))
        self.tick(DUE + 121 * MIN)
        self.assertEqual((self.sent, len(self.texts)), ([], 1))
        with board.locked_board(self.root) as b:  # picked up and parked on something else: not asked again
            board.find(b, jid).update(stage="waiting")
        self.tick(DUE + 122 * MIN)
        self.assertEqual((self.row(jid)["stage"], len(self.texts)), ("waiting", 1))
        self.setUp()  # the last refusal is the reason
        self.armed()
        self.reply = {"status": "refused", "reason": "busy"}
        self.tick(DUE)
        self.tick(DUE + 120 * MIN)
        self.assertIn("Why: busy.", self.texts[-1])
        self.setUp()  # Trevor's pause holds the question, not the text
        jid = self.armed()
        with board.locked_board(self.root) as b:
            board.find(b, jid)["paused"] = True
        self.tick(DUE + 120 * MIN)
        self.assertEqual((len(self.texts), self.row(jid)["stage"]), (1, "waiting"))
        self.assertNotIn("text:", (self.root / "timed-send.log").read_text())
        with board.locked_board(self.root) as b:
            board.find(b, jid).pop("paused")
        self.tick(DUE + 121 * MIN)
        self.assertEqual((len(self.texts), self.row(jid)["stage"]), (1, "needs-human"))
        self.setUp()
        self.armed(stale_after="2027-01-15T07:30:00-08:00")
        self.tick(DUE + 30 * MIN - 1)
        self.assertEqual(len(self.sent), 1)

    def test_changed_approval_or_draft_ends_the_send(self):
        for why, change, word in (("retired", lambda jid: self.draft(retired=CALLIE), "retired"),
                                  ("words", lambda jid: self.draft(text="Other."), "approv"),
                                  ("approval gone", lambda jid: self.path(jid, "approval.json").unlink(), "approval")):
            with self.subTest(why):
                self.setUp()
                jid = self.armed()
                change(jid)
                self.tick(DUE)
                self.tick(DUE + MIN)
                self.assertEqual((self.sent, len(self.texts)), ([], 1))
                self.assertIn("will not be sent by itself", self.texts[0])
                self.assertIn(word, self.texts[0])
                self.assertEqual(self.row(jid)["stage"], "needs-human")

    def test_refused_retries_failed_does_not(self):
        jid = self.armed()
        self.reply = {"status": "refused", "reason": "busy"}
        self.tick(DUE)
        self.tick(DUE + 20)
        self.assertEqual((len(self.sent), self.texts), (2, []))
        self.assertEqual(self.entries(jid)[0]["attempted_at"], "2027-01-15T15:00:00+00:00")  # the first try
        self.reply = {"status": "refused"}
        self.tick(DUE + 30)
        self.assertEqual(self.entries(jid)[0]["reason"], "Message Helper gave no reason")
        self.reply = {"status": "failed", "reason": "Messages did not send it."}
        self.tick(DUE + 40)
        self.tick(DUE + 60)
        self.assertEqual(len(self.sent), 4)
        self.assertEqual(self.texts, [f"Job {jid}'s message to Dylan was not sent and will not be sent by itself. "
                                      "It was due 7:00 AM. Why: Messages did not send it."])
        self.setUp()
        self.armed()
        self.reply = FileNotFoundError("uv")  # nothing started, so nothing went out
        self.tick(DUE)
        self.reply = {"status": "sent"}
        self.tick(DUE + 20)
        self.assertEqual(len(self.sent), 2)

    def test_two_ticks_send_once(self):
        jid = self.armed()
        self.tick(DUE)
        self.assertEqual(self.at_send, {jid: "sending"})  # written before the attempt
        with board.locked_board(self.root) as b:  # even a job put back to waiting
            board.find(b, jid)["stage"] = "waiting"
        self.tick(DUE + 20)
        self.assertEqual(len(self.sent), 1)
        self.setUp()  # and with two timers at once: the second waits on the lock, then finds it sent
        import threading
        self.armed()
        started, go = threading.Event(), threading.Event()
        real = self.run_fake

        def slow(argv, **kw):
            started.set()
            self.assertTrue(go.wait(30))
            return real(argv, **kw)
        self.clock = DUE
        ticks = [threading.Thread(target=self.timer.tick, args=(self.root,), kwargs={"now": DUE, "run": r, "alert": self.alert})
                 for r in (slow, real)]
        ticks[0].start()
        self.assertTrue(started.wait(30))
        ticks[1].start()
        ticks[1].join(0.3)
        self.assertEqual(self.sent, [])
        go.set()
        for t in ticks:
            t.join(30)
        self.assertEqual((len(self.sent), self.texts), (1, []))

    def test_interrupted_send_is_not_retried(self):
        unsure = "the send may or may not have gone out, check the thread"

        def crash(jid):
            entries = self.entries(jid)
            entries[0].update(status="sending", attempted_at="2027-01-15T15:00:00+00:00")
            self.path(jid).write_text(json.dumps(entries))
        for why, reply, tries in (("found sending", None, 0), ("timeout", subprocess.TimeoutExpired("uv", 180), 1), ("not JSON", "Traceback", 1),
                                  ("empty", "", 1), ("no status", "[]", 1), ("odd status", '{"status": "maybe"}', 1),
                                  ("raised", RuntimeError("x"), 1)):
            with self.subTest(why):
                self.setUp()
                jid = self.armed()
                if reply is None:
                    crash(jid)
                else:
                    self.reply = reply
                self.tick(DUE)
                self.assertEqual(len(self.texts), 1)  # told at once
                self.reply = {"status": "sent"}
                self.tick(DUE + 20)
                self.assertEqual(len(self.sent), tries)
                self.assertEqual(self.texts, [f"Job {jid}'s message to Dylan was not sent and will not be sent by itself. "
                                              f"It was due 7:00 AM. Why: {unsure}."])

    def test_only_waiting_jobs_send(self):
        def stage(name):
            return lambda jid: board.cmd_set(self.root, jid, [f"stage={name}"])

        def ask(jid):
            board.cmd_ask(self.root, jid, "Which one?", [f"A=resume {jid}", f"B=abort {jid}"], title="BUILDER_BLOCKED")

        def pause(jid):
            with board.locked_board(self.root) as b:
                board.find(b, jid)["paused"] = True
        for why, move in (("build", stage("build")), ("done", stage("done")), ("needs-human", ask), ("paused", pause),
                          ("aborted", lambda jid: board.cmd_abort(self.root, jid, False))):
            with self.subTest(why):
                self.setUp()
                jid = self.armed()
                move(jid)
                self.tick(DUE)
                self.assertEqual(self.sent, [])
        self.setUp()
        jid = self.armed()
        ask(jid)
        self.tick(DUE + 5 * MIN)
        self.assertIn("Why: the job is at needs-human, not waiting.", self.texts[0])
        self.tick(DUE + 120 * MIN)
        self.assertEqual((len(self.texts), self.row(jid)["question"]), (2, "Which one?"))  # its open question is kept

    def test_a_failed_send_does_not_hold_a_later_one(self):
        jid = self.job()
        self.draft()
        self.draft(CALLIE, person="Callie", text="Hi Callie.")
        self.approve(jid, self.entry(), self.entry(CALLIE, recipient="Callie", message="Hi Callie."))
        board.cmd_send_at(self.root, jid, DYLAN, AT)
        board.cmd_send_at(self.root, jid, CALLIE, "2027-01-15T08:00:00-08:00")
        self.reply = {"status": "failed", "reason": "no Gmail"}
        self.tick(DUE)
        self.tick(DUE + 20)
        self.assertEqual((len(self.texts), self.row(jid)["stage"]), (1, "waiting"))
        self.reply = {"status": "sent"}
        self.tick(DUE + 60 * MIN)
        self.assertEqual([a[0][6] for a in self.sent], [DYLAN, CALLIE])
        self.assertEqual((self.row(jid)["stage"], self.row(jid)["question"]), ("needs-human", self.texts[0]))

    def test_one_bad_job_does_not_stop_the_rest(self):
        bad = self.armed()
        self.path(bad).write_text("{nope")
        raising = self.job("Raises")
        self.path(raising).mkdir()
        good = self.job("Good")
        self.draft()
        self.approve(good)
        board.cmd_send_at(self.root, good, DYLAN, AT)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.tick(DUE)
        self.assertEqual((len(self.sent), self.row(good)["stage"]), (1, "done"))
        self.tick(DUE + 20)
        log = (self.root / "timed-send.log").read_text()
        self.assertIn(bad, log)
        self.assertEqual(log.count(f"{raising} send: IsADirectoryError"), 1)  # a lasting failure is one line, not one a tick

    def test_a_log_that_cannot_be_written_holds_nothing(self):
        self.armed()
        (self.root / "timed-send.log").mkdir()
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.tick(DUE)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("not logged", err.getvalue())

    def test_uv_is_found_without_a_shell_path(self):
        with mock.patch.object(self.timer.shutil, "which", return_value=None):
            for there, want in (("/opt/homebrew/bin/uv", "/opt/homebrew/bin/uv"), (str(Path.home() / ".local/bin/uv"),) * 2,
                                (None, "/opt/homebrew/bin/uv")):
                with mock.patch.object(self.timer.os, "access", side_effect=lambda p, mode: p == there):
                    self.assertEqual(self.timer.uv_path(), want)
        with mock.patch.object(self.timer.shutil, "which", return_value="/x/uv"):
            self.assertEqual(self.timer.uv_path(), "/x/uv")

    def test_no_test_can_send_a_real_message(self):
        with self.assertRaises(RuntimeError):
            self.timer.tick(self.root, now=DUE)

    def test_no_repo_sends_nothing(self):
        jid = self.armed()
        (self.tmp / "projects.json").write_text("[]")
        self.tick(DUE)
        self.assertEqual((self.sent, self.entries(jid)[0]["reason"]), ([], "the messageManager repo is not registered on this Mac"))

    def test_live_check_command(self):
        def cli(*args):
            r = subprocess.run([sys.executable, str(ROOT / "skills" / "trevskills-scrum" / "send_timer.py"), *args], capture_output=True, text=True,
                               timeout=120, env={**os.environ})
            return r.returncode, r.stdout + r.stderr
        self.assertEqual(cli("live-check"), (75, "no timed send has come due yet\n"))
        code, out = cli("send")
        self.assertEqual((code, "usage: send_timer.py live-check" in out), (1, True))
        r = subprocess.run([sys.executable, "-c", "import sys, send_timer; send_timer.tick(sys.argv[1])", str(self.root)], capture_output=True,
                           cwd=ROOT / "skills" / "trevskills-scrum", timeout=120, env={**os.environ})
        self.assertEqual(r.returncode, 0, r.stderr)  # outside a test run the default runner is allowed (no job here: nothing to send)
        (self.root / "board.json").write_text("{nope")
        with contextlib.redirect_stdout(io.StringIO()) as said:  # listed beside the others, never raised
            self.assertEqual(self.timer.live_check([self.root, self.tmp]), 1)
        self.assertIn("board.json is not valid JSON", said.getvalue())
        code, out = cli("live-check")
        self.assertEqual((code, "board.json is not valid JSON" in out), (1, True))

    def test_unreadable_timer_file_still_tells_trevor(self):
        jid = self.armed()
        self.path(jid).write_text("{nope")
        self.tick(DUE)
        self.tick(DUE + 5 * MIN)
        self.tick(DUE + 6 * MIN)
        self.assertEqual(self.sent, [])
        self.assertEqual(self.texts, [f"Job {jid}'s message to Dylan has not gone out. It was due 7:00 AM. "
                                      "Why: it was approved but never put on the send timer."])

    def test_live_check_exit_codes(self):
        def check(at):
            self.clock = at
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = self.timer.live_check([self.root])
            self.assertIn({0: "attempted within 5 minutes", 1: "Dylan" if "nope" not in "".join(
                p.read_text() for p in self.root.glob("jobs/*/timed-send.json")) else "001-", 75: "no timed send"}[code], out.getvalue())
            return code
        self.assertEqual(check(DUE), 75)
        jid = self.armed()
        self.assertEqual(check(DUE - 1), 75)
        self.assertEqual(check(DUE + 6 * MIN), 1)  # due and never attempted
        self.tick(DUE + 4 * MIN)
        self.assertEqual(check(DUE + 6 * MIN), 0)
        self.setUp()
        jid = self.armed()
        self.tick(DUE + 6 * MIN)
        self.assertEqual(check(DUE + 7 * MIN), 1)  # attempted too late
        self.setUp()
        jid = self.armed()
        board.cmd_abort(self.root, jid, False)  # Trevor removed it: nothing was owed
        self.assertEqual(check(DUE + 7 * MIN), 75)
        self.setUp()
        self.clock = DUE + 30 * MIN  # his yes came after the send time: it owes a send at once, not in the past
        self.armed()
        self.tick(DUE + 31 * MIN)
        self.assertEqual(check(DUE + 32 * MIN), 0)
        self.setUp()
        self.draft()
        self.approve(self.job())
        self.tick(DUE + 5 * MIN)  # approved, never armed
        self.assertEqual(check(DUE + 6 * MIN), 1)
        self.setUp()
        self.path(self.armed()).write_text("{nope")
        self.assertEqual(check(DUE), 1)


class PickArmsTest(TimerBase):
    """Trevor's own yes to a timed send puts it on the timer with no session (criterion 3)."""

    def setUp(self):
        super().setUp()
        import serve
        self.serve = serve
        self.started = []
        for name, value in (("running", False), ("resume_refusal", "simple job: no pipeline")):  # a refusal every launch would hit
            patch = mock.patch.object(serve, name, return_value=value)
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch.object(serve, "resume_job", side_effect=lambda *a, **kw: self.started.append(kw.get("note")) or True)
        patch.start()
        self.addCleanup(patch.stop)

    def asked(self, *sends):
        self.draft()
        jid = self.job()
        self.path(jid, "pending-send.json").write_text(json.dumps(list(sends) or [self.entry()]))
        self.path(jid, "stop.md").write_text(f"# Send approval\n\n- Draft id: {DYLAN}\n- Person: Dylan\n")
        board.cmd_ask(self.root, jid, "Send to Dylan?", [f"Send these words=resume {jid}", f"Approve=approve {jid}",
                                                         f"Remove this job=abort {jid} --cascade"], title="BUILDER_BLOCKED")
        return jid

    def cool(self):
        flag = self.tmp / "cooldown"
        flag.write_text("")
        return mock.patch.dict(os.environ, {"SCRUM_COOLDOWN": str(flag)})

    def pick(self, jid, key="a", note=None, **kw):
        return self.serve.answer_job("p", self.root, self.row(jid), [], key, note, **kw)

    def picks(self, jid):
        return [q["pick"] for q in board._json_lines(self.root / "questions.log") if q.get("job") == jid and "pick" in q]

    def test_send_these_words_arms_without_a_session(self):
        self.draft(CALLIE, person="Callie", text="Hi Callie.")
        jid = self.asked(self.entry(), self.entry(CALLIE, recipient="Callie", message="Hi Callie.", send_at="2027-01-15T08:00:00-08:00",
                                                  stale_after="2027-01-15T08:30:00-08:00"))
        with self.cool():
            status, out = self.pick(jid)
        self.assertEqual((status, out["command"], out["stage"], out["message"]), (200, "send-at", "waiting", "sends at 7:00 AM Pacific"))
        self.assertEqual(self.started, [])
        self.assertEqual([(e["draft_id"], e["status"], e["stale_after"]) for e in self.entries(jid)],
                         [(DYLAN, "armed", "2027-01-15T17:00:00+00:00"), (CALLIE, "armed", "2027-01-15T16:30:00+00:00")])
        self.assertEqual((self.row(jid)["stage"], self.picks(jid)), ("waiting", ["Send these words"]))
        self.assertNotIn("options", self.row(jid))
        self.tick(DUE)
        self.assertEqual(len(self.sent), 1)

    def test_late_yes_sends_at_the_next_tick(self):
        jid = self.asked()
        self.clock = DUE + 90 * MIN
        self.assertEqual(self.pick(jid)[0], 200)
        self.tick(DUE + 91 * MIN)
        self.assertEqual((len(self.sent), self.row(jid)["stage"]), (1, "done"))

    def test_card_send_arms_a_timed_draft(self):
        jid = self.asked()
        with self.cool():
            status, out = self.serve.send_draft("p", self.root, self.row(jid), [], DYLAN, WORDS)
        self.assertEqual((status, out["command"], self.started), (200, "send-at", []))
        approval = json.loads(self.path(jid, "approval.json").read_text())
        self.assertEqual((approval["via"], approval["draft_id"]), ("card", DYLAN))
        self.assertEqual((self.row(jid)["stage"], self.entries(jid)[0]["draft_id"], self.picks(jid)), ("waiting", DYLAN, ["Send these words"]))
        self.setUp()  # edited words: the new draft is armed, never the old one
        jid = self.asked()
        status, out = self.serve.send_draft("p", self.root, self.row(jid), [], DYLAN, "Hi Dylan, 10am instead.")
        self.assertEqual(status, 200)
        (entry,) = self.entries(jid)
        self.assertNotEqual(entry["draft_id"], DYLAN)
        self.tick(DUE)
        self.assertIn("--text=Hi Dylan, 10am instead.", self.sent[0][0])
        self.assertEqual(self.row(jid)["stage"], "done")

    def test_card_send_that_cannot_arm_behaves_as_before(self):
        for why, sends in (("no send time", [self.entry(send_at=None)]), ("too late", [self.entry(stale_after="2027-01-15T06:00:00-08:00")]),
                           ("another draft's time", [self.entry(CALLIE)])):
            with self.subTest(why):
                self.setUp()
                jid = self.asked(*sends)
                status, _ = self.serve.send_draft("p", self.root, self.row(jid), [], DYLAN, WORDS)
                self.assertEqual((status, self.path(jid, "approval.json").exists(), self.path(jid).exists()), (409, False, False))
                with self.cool():
                    self.assertEqual(self.serve.send_draft("p", self.root, self.row(jid), [], DYLAN, WORDS), (409, {"error": board.COOLDOWN_CHAT}))
                with mock.patch.object(self.serve, "resume_refusal", return_value=None):
                    status, out = self.serve.send_draft("p", self.root, self.row(jid), [], DYLAN, WORDS)
                self.assertEqual((status, out["command"], self.started), (202, "resume", [None]))
                self.assertEqual(json.loads(self.path(jid, "approval.json").read_text())["via"], "card")

    def test_noted_pick_still_resumes(self):
        def resumes(why, jid, **kw):
            with self.subTest(why), mock.patch.object(self.serve, "resume_refusal", return_value=None):
                self.started.clear()
                status, out = self.pick(jid, **kw)
                self.assertEqual((status, out["command"], len(self.started)), (202, "resume", 1))
                self.assertEqual((self.path(jid).exists(), self.path(jid, "approval.json").exists()), (False, False))
                self.assertEqual(self.picks(jid), ["Send these words"])  # logged once
        resumes("a note", self.asked(), note="send it at 8 instead")
        resumes("picked by the watchdog", self.asked(), auto=True, by="auto-answer")
        resumes("no send_at", self.asked(self.entry(send_at=None)))
        resumes("no draft_id", self.asked(self.entry(None)))
        resumes("one entry without", self.asked(self.entry(), self.entry(CALLIE, send_at=None)))
        resumes("a bad time", self.asked(self.entry(send_at="7am")))
        jid = self.asked()  # the watchdog picked first: approve-sends records no yes, and an older approval does not stand in
        with board.locked_board(self.root):
            board.questions_log(self.root, {"job": jid, "pick": "Try again", "auto": True})
        self.approve(jid)
        kept = self.path(jid, "approval.json").read_text()
        with mock.patch.object(self.serve, "resume_refusal", return_value=None):
            self.assertEqual(self.pick(jid)[1]["command"], "resume")
        self.assertEqual((self.path(jid).exists(), self.path(jid, "approval.json").read_text()), (False, kept))
        late = self.asked()
        self.clock = DUE + 121 * MIN
        resumes("past its latest time", late)
        self.clock = DUE - 3600
        jid = self.asked()
        with mock.patch.object(self.serve, "approve_job", return_value=True) as approve:
            status, out = self.pick(jid, "b")
        self.assertEqual((status, out["command"], approve.call_count, self.path(jid).exists()), (202, "approve", 1, False))
        jid = self.asked(self.entry(send_at="7am"))
        self.assertEqual(self.pick(jid)[0], 409)  # refused as before, and no yes is left behind
        self.assertEqual((self.path(jid, "approval.json").exists(), self.picks(jid)), (False, []))

    def test_a_second_pick_on_an_answered_job_arms_nothing(self):
        """Two clicks at once: the second still holds the needs-human row while the first already started a session."""
        jid = self.asked()
        row = self.row(jid)
        board.cmd_set(self.root, jid, ["stage=build"])
        with mock.patch.object(self.serve, "resume_refusal", return_value=None):
            self.assertEqual(self.serve.answer_job("p", self.root, row, [], "a"), (409, {"error": self.serve.NOT_WAITING}))
        self.assertEqual((self.row(jid)["stage"], self.path(jid).exists(), self.path(jid, "approval.json").exists()), ("build", False, False))

    def test_card_send_is_never_widened_to_the_other_sends(self):
        """The card shows one draft: its Send approves that one, and approve-sends may not add the ask's others to it."""
        self.draft(CALLIE, person="Callie", text="Hi Callie.")
        jid = self.asked(self.entry(), self.entry(CALLIE, recipient="Callie", message="Hi Callie."))
        with mock.patch.object(self.serve, "resume_refusal", return_value=None):
            status, out = self.serve.send_draft("p", self.root, self.row(jid), [], DYLAN, WORDS)
        self.assertEqual((status, out["command"]), (202, "resume"))
        kept = self.path(jid, "approval.json").read_text()
        self.assertEqual(board.cmd_approve_sends(self.root, jid)["recorded"], 0)
        self.assertEqual(self.path(jid, "approval.json").read_text(), kept)
        board.cmd_set(self.root, jid, ["stage=build"])
        with self.assertRaises(SystemExit):
            board.cmd_send_at(self.root, jid, CALLIE, AT)
        self.assertFalse(self.path(jid).exists())
        self.clock += MIN  # asked again with both: a yes to that newer question covers both
        board.cmd_ask(self.root, jid, "Send both?", [f"Send these words=resume {jid}", f"Approve=approve {jid}"], title="BUILDER_BLOCKED")
        self.assertEqual(board.cmd_approve_sends(self.root, jid)["recorded"], 2)
        self.assertEqual(board.cmd_approve_sends(self.root, jid)["recorded"], 2)  # its own file never stands in the way
        self.path(jid, "approval.json").write_text("[]")
        self.assertEqual(board.cmd_approve_sends(self.root, jid)["recorded"], 2)

    def test_edited_card_words_survive_approve_sends(self):
        jid = self.asked(self.entry(stale_after="2027-01-15T06:00:00-08:00"))  # cannot arm, so a session starts
        with mock.patch.object(self.serve, "resume_refusal", return_value=None):
            status, out = self.serve.send_draft("p", self.root, self.row(jid), [], DYLAN, "Hi Dylan, 10am instead.")
        self.assertEqual((status, out["command"]), (202, "resume"))
        self.assertEqual(board.cmd_approve_sends(self.root, jid)["recorded"], 0)
        approval = json.loads(self.path(jid, "approval.json").read_text())
        self.assertEqual((approval["via"], approval["message"]), ("card", "Hi Dylan, 10am instead."))
        board.cmd_set(self.root, jid, ["stage=build"])
        board.cmd_send_at(self.root, jid, approval["draft_id"], AT)
        self.tick(DUE)
        self.assertIn("--text=Hi Dylan, 10am instead.", self.sent[0][0])

    def test_two_picks_at_once_arm_one_send_and_keep_the_approval(self):
        jid = self.asked()
        row, real, both, replies = self.row(jid), board.cmd_approve_sends, threading.Barrier(2), []

        def slow(*args):  # with no lock both clicks get here before either arms
            out = real(*args)
            with contextlib.suppress(threading.BrokenBarrierError):
                both.wait(2)
            return out

        def click():
            try:
                replies.append(self.serve.answer_job("p", self.root, row, [], "a")[0])
            except SystemExit:
                replies.append(409)
        with mock.patch.object(board, "cmd_approve_sends", side_effect=slow):
            threads = [threading.Thread(target=click) for _ in range(2)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(60)
        self.assertEqual(sorted(replies), [200, 409])
        self.assertTrue(self.path(jid, "approval.json").exists())
        self.assertEqual([e["status"] for e in self.entries(jid)], ["armed"])
        self.tick(DUE)
        self.assertEqual((len(self.sent), self.row(jid)["stage"]), (1, "done"))

    def test_card_send_and_a_pick_at_once_leave_one_yes(self):
        """The pick waits for the card's Send: it never arms the draft whose words the Send is replacing."""
        jid = self.asked()
        row, real, both, replies = self.row(jid), board.edit_draft, threading.Barrier(2), {}

        def meet():
            with contextlib.suppress(threading.BrokenBarrierError):
                both.wait(2)

        def slow_edit(*args):
            started.set()
            meet()  # with no shared lock the pick arms the old draft here
            return real(*args)
        started = threading.Event()

        def click():
            started.wait(60)
            replies["pick"] = self.serve.answer_job("p", self.root, row, [], "a")[0]
            meet()
        other = threading.Thread(target=click)
        other.start()
        with mock.patch.object(board, "edit_draft", side_effect=slow_edit):
            replies["card"] = self.serve.send_draft("p", self.root, row, [], DYLAN, "Hi Dylan, 10am instead.")[0]
        both.abort()
        other.join(60)
        self.assertEqual(replies, {"card": 200, "pick": 409})
        self.tick(DUE)
        self.assertIn("--text=Hi Dylan, 10am instead.", self.sent[0][0])

    def test_a_pick_that_crosses_a_second_is_still_covered(self):
        """The pick and its timer entry carry one time, so edited card words are never read as an unarmed approval."""
        jid = self.asked()

        def ticking():
            self.clock += 1
            return datetime.fromtimestamp(self.clock, timezone.utc).isoformat(timespec="seconds")
        with mock.patch.object(board, "now", side_effect=ticking):
            self.assertEqual(self.serve.send_draft("p", self.root, self.row(jid), [], DYLAN, "Hi Dylan, 10am instead.")[0], 200)
        self.tick(DUE)
        self.tick(DUE + 6 * MIN)
        self.assertEqual((len(self.sent), self.texts, self.row(jid)["stage"]), (1, [], "done"))

    def test_an_unreadable_draft_id_falls_back(self):
        jid = self.asked(self.entry(["x"]))
        with mock.patch.object(self.serve, "resume_refusal", return_value=None):
            self.assertEqual(self.pick(jid)[1]["command"], "resume")

    def test_dashboard_never_reads_a_timed_job_as_held(self):
        jid = self.asked()
        self.pick(jid)
        row = self.row(jid)
        self.assertIsNone(self.serve.held_by(self.root, row, {jid: "waiting"}))
        self.assertEqual(self.serve.held_by(self.root, {**row, "sendAt": None}, {jid: "waiting"}), self.serve.NO_HOLD_TEXT)
        parent = {"id": "900-all", "stage": "running", "lane": "runall"}
        child = {**row, "parent": "900-all"}
        self.assertEqual(self.serve.held_work("p", [parent, child]), [])
        self.assertEqual(self.serve.held_work("p", [parent, {**child, "sendAt": None}]), [{**child, "sendAt": None}])


class ServeTimerTest(TimerBase):
    def setUp(self):
        super().setUp()
        import serve
        self.serve = serve

    def test_tick_runs_every_project_and_one_raising_does_not_stop_the_rest(self):
        other = self.tmp / "other"
        (other / "scrum" / "jobs").mkdir(parents=True)
        (other / "scrum" / "board.json").write_text("{nope")
        (self.tmp / "projects.json").write_text(json.dumps([str(other), str(self.repo)]))
        jid = self.armed()
        self.clock = DUE
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.serve.timed_send_tick(run=self.run_fake, alert=self.alert)
        self.assertEqual((len(self.sent), self.row(jid)["stage"]), (1, "done"))
        self.assertIn("other", err.getvalue())

    def test_texts_go_through_message_send(self):
        self.armed()
        self.clock = DUE + 180 * MIN
        with mock.patch.object(self.serve, "message_send", side_effect=self.alert):
            self.serve.timed_send_tick(run=self.run_fake)
        self.assertEqual(len(self.texts), 1)

    def test_loop_survives_a_bad_tick_and_is_guarded(self):
        class Stop(BaseException):
            pass
        ticks = mock.Mock(side_effect=[RuntimeError("boom"), SystemExit("x"), None])
        naps = mock.Mock(side_effect=[None, None, Stop])
        with mock.patch.object(self.serve, "timed_send_tick", ticks), mock.patch.object(self.serve.time, "sleep", naps), \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(Stop):
            self.serve.timed_send_loop()
        self.assertEqual((ticks.call_count, naps.call_args[0]), (3, (20,)))
        self.assertIs(self.serve.LOOP_LOOPS["timed sends"], self.serve.timed_send_loop)  # loop_guard restarts it
        self.assertIn('start_loop("timed sends")', (ROOT / "skills" / "trevskills-scrum" / "serve.py").read_text())

    def test_serve_reloads_when_the_timer_changes(self):
        self.assertIn("send_timer.py", [f.name for f in self.serve.SELF_FILES])
