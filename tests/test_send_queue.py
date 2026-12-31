"""send_queue.py (job 3599): the phone connector's scheduled texts, against a stub message_manager package with the real
one's names and signatures (Store, scheduledsend.parse_when, daemon.load_policy, message_helper's checks), so it runs
where messageManager is absent. RealStoreTest runs the same commands against the real package on a temp database."""
import contextlib, io, json, os, sqlite3, subprocess, sys, tempfile, textwrap, time, unittest, unittest.mock  # noqa: E401
from datetime import datetime, timedelta
from pathlib import Path
from unittest import skipUnless
from zoneinfo import ZoneInfo

SKILL = Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum"
sys.path.insert(0, str(SKILL))
import mcp_bridge  # noqa: E402
import send_queue  # noqa: E402

PACIFIC = ZoneInfo("America/Los_Angeles")
STUB = {
    "message_manager/__init__.py": "",
    "message_manager/core/__init__.py": "",
    "message_manager/core/store.py": '''
        import json, os

        def _load():
            with open(os.environ["SEND_QUEUE_STUB_DB"]) as f:
                return json.load(f)

        def _save(db):
            with open(os.environ["SEND_QUEUE_STUB_DB"], "w") as f:
                json.dump(db, f)

        class Store:
            def __init__(self, db_path):
                assert str(db_path) == os.environ["SEND_QUEUE_STUB_DB"], db_path

            def get_scheduled(self, send_id):
                return next((r for r in _load()["rows"] if r["id"] == send_id), None)

            def pending_scheduled(self):
                return sorted((r for r in _load()["rows"] if r["status"] == "pending"),
                              key=lambda r: (r["send_at"], r["id"]))

            def add_queued_send(self, handle, body, send_at, claim):
                db = _load()
                if claim in db["flags"]:
                    return None
                db["flags"][claim] = "1"
                row = {"id": len(db["rows"]) + 1, "handle": handle, "chat_guid": "", "draft_id": 0, "body": body,
                       "send_at": send_at, "status": "pending"}
                db["rows"].append(row)
                _save(db)
                return row["id"]

            def _change(self, send_id, frm, **new):
                db = _load()
                rows = [r for r in db["rows"] if r["id"] == send_id and r["status"] == frm]
                for r in rows:
                    r.update(new)
                _save(db)
                return bool(rows)

            def set_scheduled_time(self, send_id, send_at):
                return self._change(send_id, "pending", send_at=send_at)

            def set_scheduled_status(self, send_id, status, frm="pending"):
                return self._change(send_id, frm, status=status)

            def set_flag(self, key, value, if_unset=False):
                db = _load()
                if value is None:
                    db["flags"].pop(key, None)
                else:
                    db["flags"][key] = value
                _save(db)
                return True

            def get_flag(self, key):
                return _load()["flags"].get(key)
    ''',
    "message_manager/core/imessage.py": '''
        import os
        AGENT_DB = os.environ["SEND_QUEUE_STUB_DB"]
    ''',
    "message_manager/handlers/__init__.py": "",
    "message_manager/handlers/scheduledsend.py": '''
        import re
        from datetime import datetime
        from zoneinfo import ZoneInfo

        def parse_when(text, now, typed=None):
            pacific = ZoneInfo("America/Los_Angeles")
            if re.fullmatch("tomorrow .*", text):
                return now + 86400  # the real one takes words like these too
            try:
                naive = datetime.strptime(text, "%Y-%m-%d %H:%M")
            except ValueError:
                return None
            at = naive.replace(tzinfo=pacific).timestamp()
            if datetime.fromtimestamp(at, pacific).replace(tzinfo=None) != naive:
                return None
            return at if at > now else None
    ''',
    "message_manager/core/daemon.py": '''
        import re

        def load_policy(path):
            with open(path) as f:
                return dict(re.findall(r"^([a-z0-9_]+):\\s*(.+)$", f.read(), re.M))
    ''',
    "message_manager/core/message_helper.py": '''
        import json, os
        from pathlib import Path

        POLICY = Path(os.environ["SEND_QUEUE_STUB_DB"]).with_name("policy.md")
        ORDER_CHECKS = []

        def _needs_proof(record):
            if record.get("group") or record.get("channel") != "text":
                return False
            return "@" not in str(record.get("to") or "") and not record.get("proof")

        def _has_link(text):
            return "https://" in text

        def _order_check(kind, person_phones, order=None, person_emails=None):
            ORDER_CHECKS.append([kind, person_phones, order, person_emails])
            return json.loads(os.environ.get("SEND_QUEUE_STUB_ORDER", "null")) or {"status": "ok", "order": order}

        def _rewrite(fh, record):
            fh.seek(0)
            fh.truncate()
            json.dump(record, fh, ensure_ascii=False)
            fh.flush()
            os.fsync(fh.fileno())
    ''',
}
ON = "scheduled_enabled: true\nscheduled_dry_run: false\n"


def later(days=2, hour=9, minute=30):
    """A Pacific "YYYY-MM-DD HH:MM" some days from the real now."""
    d = datetime.now(PACIFIC) + timedelta(days=days)
    return f"{d:%Y-%m-%d} {hour:02d}:{minute:02d}"


def epoch(at):
    return datetime.strptime(at, "%Y-%m-%d %H:%M").replace(tzinfo=PACIFIC).timestamp()


def use_package(case, folder):
    """message_manager imports from folder until the test ends."""
    def forget():
        for name in [n for n in sys.modules if n == "message_manager" or n.startswith("message_manager.")]:
            del sys.modules[name]
    forget()
    sys.path.insert(0, str(folder))
    case.addCleanup(lambda: (sys.path.remove(str(folder)), forget()))


def stub_store(root):
    """The stub's Store on this test's queue."""
    return __import__("message_manager.core.store", fromlist=["Store"]).Store(root / "queue.json")


def stub_mm(case):
    """The stub message_manager package in a temp folder on sys.path, a temp queue, drafts folder and an on policy.
    Returns the temp folder."""
    tmp = tempfile.TemporaryDirectory()
    case.addCleanup(tmp.cleanup)
    root = Path(tmp.name)
    for rel, body in STUB.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(textwrap.dedent(body))
    (root / "drafts").mkdir()
    (root / "queue.json").write_text('{"rows": [], "flags": {}}')
    (root / "policy.md").write_text(ON)
    env = unittest.mock.patch.dict(os.environ, {"SEND_QUEUE_STUB_DB": str(root / "queue.json"),
                                                "MESSAGE_HELPER_DRAFTS": str(root / "drafts")})
    env.start()
    case.addCleanup(env.stop)

    use_package(case, root)
    return root


def run_queue(*argv):
    """send_queue.main in this process: (exit code, the JSON it printed)."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), unittest.mock.patch.object(sys, "path", list(sys.path)):
        code = send_queue.main(list(argv))
    return code, json.loads(out.getvalue())


def queue_rows(root):
    return json.loads((root / "queue.json").read_text())["rows"]


def queue_flags(root):
    return json.loads((root / "queue.json").read_text())["flags"]


def write_draft(root, draft_id="00000000000000aa", **over):
    record = {"id": draft_id, "person": "Kevin Mclogan", "channel": "text", "to": "+15555550142",
              "text": "Your screens are ready.", "created": time.time(), "sent": None,
              "phones": ["+15555550142"], "proof": {"source": "tag"}, **over}
    (root / "drafts" / f"{draft_id}.json").write_text(json.dumps(record))
    return draft_id


def read_draft(root, draft_id="00000000000000aa"):
    return json.loads((root / "drafts" / f"{draft_id}.json").read_text())


class SendQueueTest(unittest.TestCase):
    def setUp(self):
        self.root = stub_mm(self)

    def test_add_schedules_one_row_and_marks_the_draft(self):
        draft_id, at = write_draft(self.root), later()
        code, out = run_queue("add", draft_id, f"--at={at}")
        self.assertEqual(code, 0)
        self.assertEqual((out["status"], out["id"], out["text"], out["row_status"]),
                         ("scheduled", 1, "Your screens are ready.", "pending"))
        self.assertEqual(queue_flags(self.root),
                         {"connector_sched:00000000000000aa": "#1", "connector_sched_name:1": "Kevin Mclogan"})
        self.assertEqual(queue_rows(self.root), [{"id": 1, "handle": "+15555550142", "chat_guid": "", "draft_id": 0,
                                                  "body": "Your screens are ready.", "send_at": epoch(at), "status": "pending"}])
        record = read_draft(self.root)
        self.assertEqual(record["scheduled"], 1)
        self.assertIsNotNone(record["sent"])
        again = run_queue("add", draft_id, f"--at={at}")[1]
        self.assertEqual((again["status"], again["id"], again["existing"]), ("scheduled", 1, True))
        other = run_queue("add", draft_id, f"--at={later(days=3)}")[1]
        self.assertEqual(other["status"], "refused")
        self.assertIn("use message_move", other["reason"])
        self.assertEqual(len(queue_rows(self.root)), 1)

    def test_add_refusals_write_no_row(self):
        at = later()
        spring = datetime(datetime.now(PACIFIC).year + 1, 3, 1, tzinfo=PACIFIC)
        spring += timedelta(days=(6 - spring.weekday()) % 7 + 7)  # the second Sunday of March: 2:00 to 3:00 is skipped
        kind = {"order_kind": "pickup", "order": 41}
        refused = {"status": "refused", "reason": "several orders for this person"}
        cases = [
            ({"channel": "gmail"}, at, ON, None, "only a text can be scheduled"),
            ({}, "next tuesday", ON, None, "use YYYY-MM-DD HH:MM"),
            ({}, "tomorrow 09:00", ON, None, "use YYYY-MM-DD HH:MM"),
            ({}, "2027-02-30 09:00", ON, None, "does not exist"),
            ({}, (datetime.now(PACIFIC) - timedelta(days=1)).strftime("%Y-%m-%d %H:%M"), ON, None, "in the past"),
            ({}, f"{spring:%Y-%m-%d} 02:30", ON, None, "the clock change skips it"),
            ({}, at, "scheduled_enabled: false\nscheduled_dry_run: false\n", None, "knowledge/policy.md would not send it"),
            ({}, at, "scheduled_enabled: true\nscheduled_dry_run: true\n", None, "knowledge/policy.md would not send it"),
            ({}, at, "scheduled_enabled: true\n", None, "knowledge/policy.md would not send it"),
            ({}, at, "scheduled_enabled: True\nscheduled_dry_run: false\n", None, "knowledge/policy.md would not send it"),
            ({"proof": None}, at, ON, None, "no proof of the number"),
            ({"sending": {"at": time.time(), "floor": 1}}, at, ON, None, "may have gone out"),
            ({"sending": {"at": None, "floor": 1}, "text": "Pay here https://x.com/1"}, at, ON, None, "may have gone out"),
            (kind, at, ON, refused, "order check says no: several orders for this person"),
            (kind, at, ON, {"status": "unavailable", "order": 41}, "order check says no: the order could not be read"),
            ({"sent": time.time()}, at, ON, None, "already sent"),
            ({"retired": "00000000000000bb"}, at, ON, None, "already sent, replaced or retired"),
            ({"to": "iMessage;+;chat123", "proof": {"source": "tag"}}, at, ON, None, "no number or email"),
            ({"to": "iMessage;-;kevin@example.com"}, at, ON, None, "no number or email"),
            ({"to": None}, at, ON, None, "no number or email"),
            # a group draft as message_helper writes it: no person and no to, and the daemon's queue sends to one handle
            ({"person": None, "to": None, "group": "Shop crew", "from": "me", "guid": "iMessage;+;chat123"}, at, ON, None,
             "unreadable"),
        ]
        for over, when, policy, order, want in cases:
            with self.subTest(want=want, over=over, when=when, policy=policy):
                draft_id = write_draft(self.root, **over)
                before = read_draft(self.root)
                (self.root / "policy.md").write_text(policy)
                with unittest.mock.patch.dict(os.environ, {"SEND_QUEUE_STUB_ORDER": json.dumps(order)}):
                    out = run_queue("add", draft_id, f"--at={when}")[1]
                self.assertEqual(out["status"], "refused")
                self.assertIn(want, out["reason"])
                self.assertEqual((queue_rows(self.root), queue_flags(self.root)), ([], {}))
                self.assertEqual(read_draft(self.root), before)
        (self.root / "policy.md").write_text(ON)
        for n, over in enumerate((kind, {"to": "kevin@example.com", "proof": None}, {"sending": {"at": None, "floor": 1}}), 1):
            with self.subTest(over=over):  # an ok order check, an Apple ID email (no proof needed) and a try that surely failed
                draft_id = write_draft(self.root, f"00000000000001{n:02d}", text=f"Words {n}", **over)
                self.assertEqual(run_queue("add", draft_id, f"--at={at}")[1]["status"], "scheduled")
        dup = write_draft(self.root, "00000000000000cc", text="Words 1")
        out = run_queue("add", dup, f"--at={later(days=4)}")[1]
        self.assertEqual(out, {"status": "refused", "reason": "#1 already holds the same number and words"})
        self.assertEqual(len(queue_rows(self.root)), 3)
        self.assertIsNone(read_draft(self.root, dup)["sent"])
        self.assertNotIn("connector_sched:00000000000000cc", queue_flags(self.root))
        for n, over in enumerate(({"to": "+15555550143", "text": "Words 1"}, {"text": "Words 1, changed"}), 4):
            with self.subTest(over=over):  # another number, or other words, is no duplicate
                draft_id = write_draft(self.root, f"00000000000001{n:02d}", **over)
                self.assertEqual(run_queue("add", draft_id, f"--at={at}")[1]["status"], "scheduled")

    def test_order_check_gets_the_drafts_own_order_and_a_retired_one_retires_it(self):
        fields = {"order_kind": "invoice", "order": 41, "phones": ["+15555550142"], "emails": ["k@example.com"]}
        write_draft(self.root, **fields)
        gone = json.dumps({"status": "retired", "order": 41, "reason": "order 41 paid"})
        with unittest.mock.patch.dict(os.environ, {"SEND_QUEUE_STUB_ORDER": gone}):
            out = run_queue("add", "00000000000000aa", f"--at={later()}")[1]
        self.assertEqual(out, {"status": "refused", "reason": "the order check says no: order 41 paid"})
        self.assertEqual(sys.modules["message_manager.core.message_helper"].ORDER_CHECKS,
                         [["invoice", ["+15555550142"], 41, ["k@example.com"]]])
        self.assertEqual((read_draft(self.root)["retired"], read_draft(self.root)["sent"]), ("order 41 paid", None))
        self.assertEqual(queue_rows(self.root), [])
        write_draft(self.root, "00000000000000ab")  # no order_kind: never asked
        self.assertEqual(run_queue("add", "00000000000000ab", f"--at={later()}")[1]["status"], "scheduled")
        self.assertEqual(len(sys.modules["message_manager.core.message_helper"].ORDER_CHECKS), 1)
        write_draft(self.root, "00000000000000ac", text="No phones kept", order_kind="pickup", order=42, phones=None)
        self.assertEqual(run_queue("add", "00000000000000ac", f"--at={later()}")[1]["status"], "scheduled")
        self.assertEqual(sys.modules["message_manager.core.message_helper"].ORDER_CHECKS[1], ["pickup", [], 42, None])

    def test_a_missing_queue_is_refused_and_never_made(self):
        write_draft(self.root)
        (self.root / "queue.json").unlink()
        for argv in (("list",), ("add", "00000000000000aa", f"--at={later()}"), ("cancel", "1")):
            with self.subTest(argv=argv):
                self.assertEqual(run_queue(*argv)[1], {"status": "refused", "reason": "messageManager's agent.db is missing"})
        self.assertFalse((self.root / "queue.json").exists())

    def test_add_cancels_row_when_mark_fails(self):
        draft_id, at = write_draft(self.root), later()
        with unittest.mock.patch.object(send_queue, "_mark", side_effect=OSError("disk full")):
            out = run_queue("add", draft_id, f"--at={at}")[1]
        self.assertEqual(out["status"], "refused")
        self.assertIn("could not be marked (OSError: disk full); row #1 was cancelled", out["reason"])
        self.assertEqual([r["status"] for r in queue_rows(self.root)], ["cancelled"])
        self.assertIsNone(read_draft(self.root)["sent"])
        out = run_queue("add", draft_id, f"--at={at}")[1]  # still unsent, so it can be scheduled again
        self.assertEqual((out["status"], out["id"]), ("scheduled", 2))

    def test_add_after_the_row_finished_refuses(self):
        draft_id, at = write_draft(self.root), later()
        run_queue("add", draft_id, f"--at={at}")
        run_queue("cancel", "1")
        out = run_queue("add", draft_id, f"--at={at}")[1]
        self.assertEqual(out, {"status": "refused", "reason": "that draft was scheduled as #1, now cancelled: draft it again"})
        self.assertEqual(len(queue_rows(self.root)), 1)

    def test_add_cancels_a_row_that_does_not_read_back(self):
        draft_id = write_draft(self.root)
        real = send_queue._row
        for n, bad in enumerate((lambda row: None, lambda row: {**row, "text": "garbled"}, lambda row: {**row, "to": "+1"},
                                 lambda row: {**row, "status": "failed"}, lambda row: {**row, "send_at": row["send_at"] + 60}), 1):
            with self.subTest(n=n), unittest.mock.patch.object(send_queue, "_row", lambda store, i: bad(real(store, i))):
                out = run_queue("add", draft_id, f"--at={later()}")[1]
                self.assertEqual(out, {"status": "refused", "reason": f"the row did not read back as written; row #{n} was cancelled"})
                self.assertEqual(queue_rows(self.root)[-1]["status"], "cancelled")
                self.assertIsNone(read_draft(self.root)["sent"])
        out = run_queue("add", draft_id, f"--at={later()}")[1]  # the claim was cleared, so it can be scheduled again
        self.assertEqual((out["status"], out["id"]), ("scheduled", 6))

    def test_add_retry_finds_a_lost_row_or_mark(self):
        draft_id, at = write_draft(self.root), later()
        run_queue("add", draft_id, f"--at={at}")
        write_draft(self.root)  # the mark was lost after the row was made: unsent again, no scheduled
        out = run_queue("add", draft_id, f"--at={at}")[1]
        self.assertEqual((out["status"], out["id"], out["existing"]), ("scheduled", 1, True))
        self.assertEqual((read_draft(self.root)["scheduled"], read_draft(self.root)["sent"] is not None), (1, True))
        write_draft(self.root, sent=5.0)  # sent by hand after its mark was lost: the row would send it again
        out = run_queue("add", draft_id, f"--at={at}")[1]
        self.assertEqual(out, {"status": "refused",
                               "reason": "that draft was already sent, and #1 still holds it: message_cancel #1"})
        self.assertEqual(read_draft(self.root)["sent"], 5.0)
        (self.root / "queue.json").write_text(json.dumps({"rows": [], "flags": queue_flags(self.root)}))
        out = run_queue("add", draft_id, f"--at={at}")[1]
        self.assertEqual(out, {"status": "refused", "reason": "that draft was scheduled as #1, now gone: draft it again"})

    def test_add_retry_after_dying_before_the_id_was_kept(self):
        """add_queued_send's own commit leaves the claim "1", which is not row #1: the retry finds the row by its words."""
        draft_id, at, store = write_draft(self.root), later(), stub_store(self.root)
        store.add_queued_send("+15555550199", "Somebody else's", epoch(at), "other")
        with unittest.mock.patch.object(send_queue, "_keep", side_effect=OSError("killed")), self.assertRaises(OSError):
            run_queue("add", draft_id, f"--at={at}")
        self.assertEqual((queue_flags(self.root)["connector_sched:" + draft_id], read_draft(self.root)["sent"]), ("1", None))
        out = run_queue("add", draft_id, f"--at={at}")[1]
        self.assertEqual((out["status"], out["id"], out["existing"]), ("scheduled", 2, True))
        self.assertEqual(queue_flags(self.root), {"other": "1", "connector_sched:" + draft_id: "#2",
                                                  "connector_sched_name:2": "Kevin Mclogan"})
        self.assertEqual((len(queue_rows(self.root)), read_draft(self.root)["scheduled"]), (2, 2))
        store.set_flag("connector_sched:" + draft_id, "1")
        store.set_scheduled_status(2, "sent")
        for over in ({"handle": "+15555550199"}, {"body": "Other words"}, {"draft_id": 7}):
            db = json.loads((self.root / "queue.json").read_text())
            db["rows"][0] = {**db["rows"][1], "id": 1, "status": "pending", **over}  # near misses are not its row
            (self.root / "queue.json").write_text(json.dumps(db))
            with self.subTest(over=over):
                out = run_queue("add", draft_id, f"--at={at}")[1]
                self.assertEqual(out["status"], "refused")
                self.assertIn("no longer waiting, so it may have gone out: check the thread", out["reason"])

    def test_add_same_call_after_its_time_still_finds_the_row(self):
        draft_id = write_draft(self.root)
        run_queue("add", draft_id, f"--at={later()}")
        past = (datetime.now(PACIFIC) - timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M")
        stub_store(self.root).set_scheduled_time(1, epoch(past))
        out = run_queue("add", draft_id, f"--at={past}")[1]  # due, not sent yet
        self.assertEqual((out["status"], out["id"], out["existing"]), ("scheduled", 1, True))

    def test_a_row_the_daemon_takes_first_is_never_called_changed(self):
        """The daemon can send a row between the check and the change, whose update then matches no pending row."""
        draft_id = write_draft(self.root)
        run_queue("add", draft_id, f"--at={later()}")
        store = stub_store(self.root)
        real = send_queue._still_pending
        for argv in (("move", "1", f"--at={later(days=6)}"), ("cancel", "1")):
            store._change(1, queue_rows(self.root)[0]["status"], status="pending")
            calls = []

            def taken(s, i):
                calls.append(i)
                row = real(s, i)
                if len(calls) == 1:
                    s.set_scheduled_status(i, "sent")
                return row
            with self.subTest(argv=argv), unittest.mock.patch.object(send_queue, "_still_pending", taken):
                self.assertEqual(run_queue(*argv)[1], {"status": "refused", "reason": "#1 is already sent; nothing changed"})
        other = write_draft(self.root, "00000000000000ab", text="Other words")

        def sent_then_fail(f, record):
            store.set_scheduled_status(2, "sent")
            raise OSError("disk full")
        with unittest.mock.patch.object(send_queue, "_mark", sent_then_fail):
            out = run_queue("add", other, f"--at={later()}")[1]
        self.assertIn("row #2 could not be cancelled: check message_scheduled and the thread", out["reason"])
        self.assertEqual(queue_flags(self.root)["connector_sched:" + other], "#2")  # still claimed: never a second row

    def test_add_never_takes_a_claim_another_run_holds(self):
        draft_id = write_draft(self.root)
        with unittest.mock.patch.object(sys.modules.get("message_manager.core.store") or __import__(
                "message_manager.core.store", fromlist=["Store"]), "Store") as fake:
            fake.return_value.get_flag.return_value = None
            fake.return_value.pending_scheduled.return_value = []
            fake.return_value.add_queued_send.return_value = None
            out = run_queue("add", draft_id, f"--at={later()}")[1]
        self.assertEqual(out, {"status": "refused", "reason": "that draft is already claimed: check message_scheduled"})
        self.assertIsNone(read_draft(self.root)["sent"])

    def test_add_writes_a_whole_draft_file(self):
        """message_helper may write its draft indented: the mark replaces the file whole, never leaving its tail."""
        draft_id = "00000000000000aa"
        record = {"id": draft_id, "person": "Kevin Mclogan", "channel": "text", "to": "+15555550142",
                  "text": "Your screens are ready.", "created": time.time(), "sent": None, "proof": {"source": "tag"},
                  "facts": ["x" * 40] * 8}
        (self.root / "drafts" / f"{draft_id}.json").write_text(json.dumps(record, indent=4))
        self.assertEqual(run_queue("add", draft_id, f"--at={later()}")[1]["status"], "scheduled")
        self.assertEqual(read_draft(self.root)["scheduled"], 1)

    def test_add_waits_for_the_draft_lock(self):
        """Job 3599: the checks, the row and the mark run under message_helper's flock on the draft file."""
        import fcntl, threading  # noqa: E401
        draft_id = write_draft(self.root)
        done = []
        with open(self.root / "drafts" / f"{draft_id}.json") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            worker = threading.Thread(target=lambda: done.append(run_queue("add", draft_id, f"--at={later()}")))
            worker.start()
            worker.join(1)
            self.assertTrue(worker.is_alive())
            self.assertEqual(queue_rows(self.root), [])
        worker.join(60)
        self.assertEqual(done[0][1]["status"], "scheduled")

    def test_move_and_cancel_say_so_when_the_row_does_not_read_back(self):
        draft_id, new = write_draft(self.root), later(days=6)
        run_queue("add", draft_id, f"--at={later()}")
        real = send_queue._row
        for bad in (lambda row: None, lambda row: {**row, "status": "failed"}, lambda row: {**row, "send_at": 5.0}):
            calls = []

            def row(store, i, bad=bad):
                calls.append(i)
                return real(store, i) if len(calls) == 1 else bad(real(store, i))
            with self.subTest(bad=bad), unittest.mock.patch.object(send_queue, "_row", row):
                with self.assertRaisesRegex(RuntimeError, "#1 did not read back at the new time: check message_scheduled"):
                    run_queue("move", "1", f"--at={new}")
        store = stub_store(self.root)
        for bad in (lambda row: None, lambda row: {**row, "status": "pending"}):
            calls = []
            store.set_scheduled_status(1, "pending", frm="cancelled")  # the run before did cancel it

            def row(store, i, bad=bad):
                calls.append(i)
                return real(store, i) if len(calls) == 1 else bad(real(store, i))
            with self.subTest(bad=bad), unittest.mock.patch.object(send_queue, "_row", row):
                with self.assertRaisesRegex(RuntimeError, "#1 did not read back as cancelled: check message_scheduled"):
                    run_queue("cancel", "1")

    def test_list_is_soonest_first_with_due_rows(self):
        self.assertEqual(run_queue("list"), (0, {"status": "ok", "rows": []}))
        s = stub_store(self.root)
        s.add_queued_send("+15555550199", "From a script", time.time() + 7200, "a")
        s.add_queued_send("+15555550142", "Late one", time.time() - 60, "b")
        s.add_queued_send("+15555550100", "Gone", time.time() + 60, "c")
        s.add_queued_send("+15555550177", "Approved by self-text", time.time() + 9000, "d")
        db = json.loads((self.root / "queue.json").read_text())
        db["rows"][3]["draft_id"] = 88
        (self.root / "queue.json").write_text(json.dumps(db))
        s.set_flag("draft_name:88", "Dana Reed")
        s.set_flag("draft_name:0", "Nobody")
        s.set_scheduled_status(3, "sent")
        s.set_flag("connector_sched_name:2", "Kevin Mclogan")
        rows = run_queue("list")[1]["rows"]
        self.assertEqual([(r["id"], r["who"], r["text"], r["due"]) for r in rows],
                         [(2, "Kevin Mclogan", "Late one", True), (1, "+15555550199", "From a script", False),
                          (4, "Dana Reed", "Approved by self-text", False)])
        self.assertRegex(rows[0]["send_at"], r"^\d{4}-\d\d-\d\d \d{1,2}:\d\d [ap]m P[SD]T$")

    def test_move_and_cancel_only_change_pending_rows(self):
        draft_id = write_draft(self.root)
        run_queue("add", draft_id, f"--at={later()}")
        new = later(days=5, hour=14, minute=5)
        out = run_queue("move", "1", f"--at={new}")[1]
        self.assertEqual((out["status"], out["id"]), ("ok", 1))
        self.assertEqual(queue_rows(self.root)[0]["send_at"], epoch(new))
        self.assertEqual(run_queue("move", "1", "--at=nope")[1]["status"], "refused")
        self.assertEqual(run_queue("cancel", "1")[1], {"status": "ok", "id": 1, "state": "cancelled"})
        for argv in (("cancel", "1"), ("move", "1", f"--at={later()}")):
            self.assertEqual(run_queue(*argv)[1], {"status": "refused", "reason": "#1 is already cancelled; nothing changed"})
        self.assertEqual(run_queue("cancel", "9")[1], {"status": "refused", "reason": "there is no scheduled text #9"})
        self.assertEqual(queue_rows(self.root)[0]["send_at"], epoch(new))
        self.assertIsNotNone(read_draft(self.root)["sent"])  # a cancelled row's draft stays closed

    def test_cli_loads_message_manager_from_its_cwd(self):
        env = {k: v for k, v in os.environ.items()}
        r = subprocess.run([sys.executable, str(SKILL / "send_queue.py"), "list"], cwd=self.root, env=env,
                           capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, json.loads(r.stdout)), (0, {"status": "ok", "rows": []}), r.stderr)


@skipUnless((mcp_bridge.CONTACTS_DIR / "message_manager" / "core" / "store.py").is_file(), "messageManager is not here")
class RealStoreTest(unittest.TestCase):
    """The same commands on messageManager's own code, with a temp agent.db, drafts folder and policy.md. Nothing here can
    send: only the daemon sends, and it reads the real agent.db, which _guard proves is never opened."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "drafts").mkdir()
        for patch in (unittest.mock.patch.object(sys, "dont_write_bytecode", True),
                      unittest.mock.patch.dict(os.environ, {"MESSAGE_HELPER_DRAFTS": str(self.root / "drafts")})):
            patch.start()
            self.addCleanup(patch.stop)
        use_package(self, mcp_bridge.CONTACTS_DIR)
        from message_manager.core import imessage, message_helper
        from message_manager.core.store import Store
        self.db, policy = self.root / "agent.db", self.root / "policy.md"
        policy.write_text("# notes\n" + ON)
        connect = sqlite3.connect

        def guard(path, *a, **k):
            assert str(path) == str(self.db), f"opened {path}"
            return connect(path, *a, **k)
        for patch in (unittest.mock.patch.object(imessage, "AGENT_DB", self.db),
                      unittest.mock.patch.object(message_helper, "POLICY", policy),
                      unittest.mock.patch.object(message_helper, "_owa_api", lambda: None),  # no order is ever read
                      unittest.mock.patch.object(sqlite3, "connect", guard),
                      unittest.mock.patch.object(subprocess, "run", side_effect=AssertionError("ran a command"))):
            patch.start()
            self.addCleanup(patch.stop)
        self.store = Store(self.db)
        self.addCleanup(self.store.conn.close)

    def test_add_list_move_cancel_on_the_real_store(self):
        self.assertEqual(run_queue("list")[1], {"status": "ok", "rows": []})
        draft_id, at, new = write_draft(self.root), later(), later(days=5, hour=14, minute=5)
        for _ in range(2):  # the same call again finds its row
            out = run_queue("add", draft_id, f"--at={at}")[1]
            self.assertEqual((out["status"], out["id"], out["to"], out["text"], out["row_status"]),
                             ("scheduled", 1, "+15555550142", "Your screens are ready.", "pending"))
        row = self.store.get_scheduled(1)
        self.assertEqual({k: row[k] for k in ("handle", "chat_guid", "draft_id", "body", "send_at", "status")},
                         {"handle": "+15555550142", "chat_guid": "", "draft_id": 0, "body": "Your screens are ready.",
                          "send_at": epoch(at), "status": "pending"})
        self.assertEqual((read_draft(self.root)["scheduled"], read_draft(self.root)["sent"] is not None), (1, True))
        self.assertEqual([(r["id"], r["who"]) for r in run_queue("list")[1]["rows"]], [(1, "Kevin Mclogan")])
        self.assertEqual(run_queue("move", "1", f"--at={new}")[1]["status"], "ok")
        self.assertEqual(self.store.get_scheduled(1)["send_at"], epoch(new))
        self.assertEqual(run_queue("cancel", "1")[1], {"status": "ok", "id": 1, "state": "cancelled"})
        self.assertEqual(self.store.pending_scheduled(), [])
        self.assertIn("#1 is already cancelled", run_queue("move", "1", f"--at={at}")[1]["reason"])

    def test_refusals_and_a_cancelled_claim_on_the_real_store(self):
        spring = datetime(datetime.now(PACIFIC).year + 1, 3, 1, tzinfo=PACIFIC)
        spring += timedelta(days=(6 - spring.weekday()) % 7 + 7)
        yesterday = (datetime.now(PACIFIC) - timedelta(days=1)).strftime("%Y-%m-%d %H:%M")
        for over, at, want in (({}, "tomorrow 09:00", "is not a time"), ({}, yesterday, "in the past"),
                               ({}, f"{spring:%Y-%m-%d} 02:30", "clock change skips it"),
                               ({"proof": None}, later(), "no proof of the number"),
                               ({"sending": {"at": None}, "text": "See https://example.com/a"}, later(), "may have gone out"),
                               ({"order_kind": "pickup", "order": 41}, later(), "the order could not be read")):
            with self.subTest(want=want):
                out = run_queue("add", write_draft(self.root, **over), f"--at={at}")[1]
                self.assertEqual(out["status"], "refused")
                self.assertIn(want, out["reason"])
                self.assertEqual(self.store.pending_scheduled(), [])
        draft_id = write_draft(self.root)
        with unittest.mock.patch.object(send_queue, "_mark", side_effect=OSError("disk full")):
            self.assertIn("row #1 was cancelled", run_queue("add", draft_id, f"--at={later()}")[1]["reason"])
        self.assertEqual(run_queue("add", draft_id, f"--at={later()}")[1]["id"], 2)  # the real claim flag was freed


if __name__ == "__main__":
    unittest.main()
