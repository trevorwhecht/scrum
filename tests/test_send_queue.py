"""send_queue.py (job 3599): the phone connector's scheduled texts, against a stub message_manager package that stands
in for messageManager's Store, scheduledsend.parse_when, policy and message_helper checks (the real repo is not here)."""
import contextlib, io, json, os, subprocess, sys, tempfile, textwrap, time, unittest, unittest.mock  # noqa: E401
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

SKILL = Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum"
sys.path.insert(0, str(SKILL))
import send_queue  # noqa: E402

PACIFIC = ZoneInfo("America/Los_Angeles")
STUB = {
    "message_manager/__init__.py": "",
    "message_manager/core/__init__.py": "",
    "message_manager/core/store.py": '''
        import json, os

        def _load():
            try:
                with open(os.environ["SEND_QUEUE_STUB_DB"]) as f:
                    return json.load(f)
            except FileNotFoundError:
                return {"rows": [], "flags": {}}

        def _save(db):
            if os.environ.get("SEND_QUEUE_STUB_READONLY"):
                raise OSError("read only")
            with open(os.environ["SEND_QUEUE_STUB_DB"], "w") as f:
                json.dump(db, f)

        class Store:
            def get_queued_send(self, send_id):
                return next((r for r in _load()["rows"] if r["id"] == send_id), None)

            def list_queued_sends(self, status=None):
                return [r for r in _load()["rows"] if status is None or r["status"] == status]

            def add_queued_send(self, to, text, send_at, draft_id=0):
                db = _load()
                row = {"id": len(db["rows"]) + 1, "to": to, "text": text, "send_at": send_at, "status": "pending",
                       "draft_id": draft_id}
                db["rows"].append(row)
                _save(db)
                return row["id"]

            def set_scheduled_time(self, send_id, send_at):
                db = _load()
                for r in db["rows"]:
                    if r["id"] == send_id:
                        r["send_at"] = send_at
                _save(db)

            def set_scheduled_status(self, send_id, status):
                db = _load()
                for r in db["rows"]:
                    if r["id"] == send_id:
                        r["status"] = status
                _save(db)

            def set_flag(self, key, value):
                db = _load()
                db["flags"][key] = value
                _save(db)

            def get_flag(self, key):
                return _load()["flags"].get(key)
    ''',
    "message_manager/core/scheduledsend.py": '''
        from datetime import datetime
        from zoneinfo import ZoneInfo

        def parse_when(text):
            pacific = ZoneInfo("America/Los_Angeles")
            try:
                naive = datetime.strptime(text, "%Y-%m-%d %H:%M")
            except ValueError:
                raise ValueError("use YYYY-MM-DD HH:MM")
            when = naive.replace(tzinfo=pacific, fold=0)
            if when.astimezone(ZoneInfo("UTC")).astimezone(pacific).replace(tzinfo=None) != naive:
                raise ValueError("that time is skipped by the clock change")
            return when
    ''',
    "message_manager/core/policy.py": '''
        import json, os

        def load_policy():
            return json.loads(os.environ.get("SEND_QUEUE_STUB_POLICY", "{}"))
    ''',
    "message_manager/core/message_helper.py": '''
        def _needs_proof(record):
            return bool(record.get("needs_proof"))

        def _order_check(record):
            return record.get("order_check", "ok")
    ''',
}
ON = {"scheduled_enabled": True, "scheduled_dry_run": False}


def later(days=2, hour=9, minute=30):
    """A Pacific "YYYY-MM-DD HH:MM" some days from the real now."""
    d = datetime.now(PACIFIC) + timedelta(days=days)
    return f"{d:%Y-%m-%d} {hour:02d}:{minute:02d}"


def epoch(at):
    return datetime.strptime(at, "%Y-%m-%d %H:%M").replace(tzinfo=PACIFIC).timestamp()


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
    env = unittest.mock.patch.dict(os.environ, {"SEND_QUEUE_STUB_DB": str(root / "queue.json"),
                                                "SEND_QUEUE_STUB_POLICY": json.dumps(ON),
                                                "MESSAGE_HELPER_DRAFTS": str(root / "drafts")})
    env.start()
    case.addCleanup(env.stop)

    def forget():
        for name in [n for n in sys.modules if n == "message_manager" or n.startswith("message_manager.")]:
            del sys.modules[name]
    forget()
    sys.path.insert(0, str(root))
    case.addCleanup(lambda: (sys.path.remove(str(root)), forget()))
    return root


def run_queue(*argv):
    """send_queue.main in this process: (exit code, the JSON it printed)."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), unittest.mock.patch.object(sys, "path", list(sys.path)):
        code = send_queue.main(list(argv))
    return code, json.loads(out.getvalue())


def queue_rows(root):
    path = root / "queue.json"
    return json.loads(path.read_text())["rows"] if path.exists() else []


def write_draft(root, draft_id="00000000000000aa", **over):
    record = {"id": draft_id, "person": "Kevin Mclogan", "channel": "text", "to": "+15555550142",
              "text": "Your screens are ready.", "created": time.time(), "sent": None, **over}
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
        self.assertEqual(json.loads((self.root / "queue.json").read_text())["flags"],
                         {"connector_sched:00000000000000aa": "1", "connector_sched_name:1": "Kevin Mclogan"})
        self.assertEqual(queue_rows(self.root), [{"id": 1, "to": "+15555550142", "text": "Your screens are ready.",
                                                  "send_at": epoch(at), "status": "pending", "draft_id": 0}])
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
        cases = [
            ({"channel": "gmail"}, at, None, "only a text can be scheduled"),
            ({}, "tomorrow at 9", None, "use YYYY-MM-DD HH:MM"),
            ({}, (datetime.now(PACIFIC) - timedelta(days=1)).strftime("%Y-%m-%d %H:%M"), None, "in the past"),
            ({}, f"{spring:%Y-%m-%d} 02:30", None, "skipped by the clock change"),
            ({}, at, {"scheduled_enabled": False, "scheduled_dry_run": False}, "knowledge/policy.md would not send it"),
            ({}, at, {"scheduled_enabled": True, "scheduled_dry_run": True}, "knowledge/policy.md would not send it"),
            ({}, at, {"scheduled_enabled": True}, "knowledge/policy.md would not send it"),
            ({"needs_proof": True}, at, None, "no proof of the number"),
            ({"sending": {"at": time.time()}}, at, None, "may have gone out"),
            ({"order_kind": "pickup", "order_check": "order moved on"}, at, None, "order check says no: order moved on"),
            ({"sent": time.time()}, at, None, "already sent"),
            ({"retired": "00000000000000bb"}, at, None, "already sent, replaced or retired"),
            ({"to": ""}, at, None, "the draft has no number"),
        ]
        for over, when, policy, want in cases:
            with self.subTest(want=want, over=over, when=when):
                draft_id = write_draft(self.root, **over)
                before = read_draft(self.root)
                with unittest.mock.patch.dict(os.environ, {"SEND_QUEUE_STUB_POLICY": json.dumps(policy or ON)}):
                    out = run_queue("add", draft_id, f"--at={when}")[1]
                self.assertEqual(out["status"], "refused")
                self.assertIn(want, out["reason"])
                self.assertEqual(queue_rows(self.root), [])
                self.assertEqual(read_draft(self.root), before)
        for n, over in enumerate(({"order_kind": "pickup", "order_check": "ok"}, {"order_kind": "pickup", "order_check": True},
                                  {"order_check": "not an order draft, never asked"}), 1):
            with self.subTest(over=over):  # an ok order check, or none for a draft with no order_kind, passes
                draft_id = write_draft(self.root, f"00000000000001{n:02d}", text=f"Words {n}", **over)
                self.assertEqual(run_queue("add", draft_id, f"--at={at}")[1]["status"], "scheduled")
        dup = write_draft(self.root, "00000000000000cc", text="Words 1")
        out = run_queue("add", dup, f"--at={later(days=4)}")[1]
        self.assertEqual(out, {"status": "refused", "reason": "#1 already holds the same number and words"})
        self.assertEqual(len(queue_rows(self.root)), 3)
        self.assertIsNone(read_draft(self.root, dup)["sent"])
        for n, over in enumerate(({"to": "+15555550143", "text": "Words 1"}, {"text": "Words 1, changed"}), 4):
            with self.subTest(over=over):  # another number, or other words, is no duplicate
                draft_id = write_draft(self.root, f"00000000000001{n:02d}", **over)
                self.assertEqual(run_queue("add", draft_id, f"--at={at}")[1]["status"], "scheduled")

    def test_add_cancels_row_when_mark_fails(self):
        draft_id, at = write_draft(self.root), later()
        with unittest.mock.patch.object(send_queue, "_mark", side_effect=OSError("disk full")):
            out = run_queue("add", draft_id, f"--at={at}")[1]
        self.assertEqual(out["status"], "refused")
        self.assertIn("could not be marked (OSError: disk full), so row #1 was cancelled", out["reason"])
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
                self.assertEqual(out, {"status": "refused", "reason": f"row #{n} did not read back as written, so it was cancelled"})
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
        (self.root / "queue.json").write_text(json.dumps({**json.loads((self.root / "queue.json").read_text()), "rows": []}))
        out = run_queue("add", draft_id, f"--at={at}")[1]
        self.assertEqual(out, {"status": "refused", "reason": "that draft was scheduled as #1, now gone: draft it again"})

    def test_add_writes_a_whole_draft_file(self):
        """message_helper may write its draft indented: the mark replaces the file whole, never leaving its tail."""
        draft_id = "00000000000000aa"
        record = {"id": draft_id, "person": "Kevin Mclogan", "channel": "text", "to": "+15555550142",
                  "text": "Your screens are ready.", "created": time.time(), "sent": None, "facts": ["x" * 40] * 8}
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
        store = __import__("message_manager.core.store", fromlist=["Store"]).Store()
        for bad in (lambda row: None, lambda row: {**row, "status": "pending"}):
            calls = []
            store.set_scheduled_status(1, "pending")  # the run before did cancel it

            def row(store, i, bad=bad):
                calls.append(i)
                return real(store, i) if len(calls) == 1 else bad(real(store, i))
            with self.subTest(bad=bad), unittest.mock.patch.object(send_queue, "_row", row):
                with self.assertRaisesRegex(RuntimeError, "#1 did not read back as cancelled: check message_scheduled"):
                    run_queue("cancel", "1")

    def test_list_is_soonest_first_with_due_rows(self):
        self.assertEqual(run_queue("list"), (0, {"status": "ok", "rows": []}))
        store = sys.modules.get("message_manager.core.store") or __import__("message_manager.core.store", fromlist=["Store"])
        s = store.Store()
        s.add_queued_send("+15555550199", "From a script", time.time() + 7200)
        s.add_queued_send("+15555550142", "Late one", time.time() - 60)
        s.add_queued_send("+15555550100", "Gone", time.time() + 60)
        s.set_scheduled_status(3, "sent")
        s.set_flag("connector_sched_name:2", "Kevin Mclogan")
        rows = run_queue("list")[1]["rows"]
        self.assertEqual([(r["id"], r["who"], r["text"], r["due"]) for r in rows],
                         [(2, "Kevin Mclogan", "Late one", True), (1, "+15555550199", "From a script", False)])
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


if __name__ == "__main__":
    unittest.main()
