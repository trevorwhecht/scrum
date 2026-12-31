"""Job 3476: an approved message with a send time goes out from send_timer.py, with no session and no launch gate."""
import contextlib, io, json, os, shutil, subprocess, sys, tempfile, unittest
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
        self.assertEqual((self.row(jid)["stage"], self.row(parent)["stage"]), ("waiting", "running"))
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
