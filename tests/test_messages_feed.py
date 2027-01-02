"""messages_feed.py (job 3566): the saved 7-day message list, against a stub message_manager package with the real one's
names and signatures, so it runs where messageManager is absent. RealReadTest holds the list to what the real
recent_activity.read_activity returns, on temp databases."""
import contextlib, fcntl, io, json, os, sqlite3, subprocess, sys, tempfile, textwrap, threading, unittest, unittest.mock  # noqa: E401
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import skipUnless

SKILL = Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum"
sys.path.insert(0, str(SKILL))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import mcp_bridge  # noqa: E402
import messages_feed  # noqa: E402
from test_send_queue import use_package  # noqa: E402

NOW = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)
WAIT_S = 60
ANN, BOB, CAT = "+16195550142", "+16195550143", "+16195550144"
CONTACTS = "1\tAnn\tLee\t(619) 555-0142\n2\tBob\t\t619-555-0143\n3\tCat\tRay\t6195550144\n"
FILES = ["messages-list.json", "messages-list.json.lock"]
STUB = {
    "message_manager/__init__.py": "",
    "message_manager/core/__init__.py": "",
    "message_manager/core/imessage.py": '''
        import json, logging, os

        def last10(handle):
            return "".join(c for c in handle if c.isdigit())[-10:]

        def note(line):
            with open(os.environ["FEED_STUB"] + ".log", "a") as f:
                f.write(line + "\\n")

        def data():
            with open(os.environ["FEED_STUB"]) as f:
                return json.load(f)

        def _contacts_stdout(args=()):
            note("contacts")
            if data().get("logs"):
                logging.getLogger(__name__).error("SECRET WORDS")
            if data()["contacts"] == "raise":
                raise OSError("SECRET WORDS")
            return data()["contacts"]

        def lookup_contact(handle, read=None):
            key = last10(handle)
            if len(key) < 10:
                return None
            out = (read or _contacts_stdout)()
            if out is None:
                return None
            return [p for p in (line.split("\\t") for line in out.splitlines()) if key == last10(p[3])]
    ''',
    "message_manager/core/recent_activity.py": '''
        import functools
        from datetime import timedelta, timezone
        from message_manager.core import imessage
        UNAVAILABLE_REASONS = {"text": "no text", "calls": "no calls", "whatsapp": "no whatsapp", "instagram": "no instagram"}

        def _iso(dt):
            return dt.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")

        def _key(handle):
            k = imessage.last10(handle)
            return k if len(k) >= 10 and not handle.startswith("instagram:") else handle

        def _reader(name):
            def read(since, path):
                imessage.note(f"{name} {_iso(since)}")
                data = imessage.data()
                if name in data["fail"]:
                    raise OSError(f"{name} with SECRET WORDS in it")
                return [(h, i) for h, i in data[name] if i["at"] >= _iso(since)]
            return read

        _texts, _whatsapp, _instagram, _calls = map(_reader, ("text", "whatsapp", "instagram", "calls"))

        def _name(handle, read):
            found = imessage.lookup_contact(handle, read)
            return " ".join(filter(None, found[0][1:3])) if found else None

        def read_activity(days=7, now=None):
            since, people, handles = now - timedelta(days=days), {}, {}
            for name, fn in (("text", _texts), ("whatsapp", _whatsapp), ("instagram", _instagram), ("calls", _calls)):
                for handle, item in fn(since, name):
                    key = _key(handle)
                    handles.setdefault(key, handle)
                    p = people.setdefault(key, {"key": key, "name": None, "messages": [], "calls": []})
                    p["calls" if name == "calls" else "messages"].append(item)
            read_contacts = functools.cache(imessage._contacts_stdout)
            for key, p in people.items():
                p["last_at"] = max(i["at"] for i in p["messages"] + p["calls"])
                p["name"] = None if key.startswith("instagram:") else _name(handles[key], read_contacts)
            return {"since": _iso(since), "people": sorted(people.values(), key=lambda p: p["last_at"], reverse=True),
                    "unavailable": []}
    ''',
}


def iso(dt):
    return dt.isoformat(timespec="microseconds").replace("+00:00", "Z")


def msg(handle, at, text, channel="text"):
    return [handle, {"channel": channel, "from": "them", "at": iso(at), "text": text}]


def call(handle, at):
    return [handle, {"at": iso(at), "direction": "in", "answered": True}]


class StubFeedTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for rel, body in STUB.items():
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.root / rel).write_text(textwrap.dedent(body))
        self.stub = self.root / "stub.json"
        self.log = Path(str(self.stub) + ".log")
        for patch in (unittest.mock.patch.dict(os.environ, {"FEED_STUB": str(self.stub)}),
                      unittest.mock.patch.object(sys, "dont_write_bytecode", True)):
            patch.start()
            self.addCleanup(patch.stop)
        use_package(self, self.root)
        self.store = self.root / "state" / "messages-list.json"
        self.data = {"text": [], "whatsapp": [], "instagram": [], "calls": [], "fail": [], "contacts": CONTACTS}

    def run_at(self, seconds=0, fresh=False):
        """(the saved list, the stub's log lines of this pass) of one pass at NOW plus seconds."""
        self.stub.write_text(json.dumps(self.data))
        self.log.write_text("")
        messages_feed.run_pass(self.store, fresh=fresh, now=NOW + timedelta(seconds=seconds))
        return json.loads(self.store.read_text()), self.log.read_text().splitlines()

    @staticmethod
    def texts(saved):
        return sorted(m["text"] for p in saved["people"] for m in p["messages"])

    def files(self):
        return sorted(p.name for p in self.store.parent.iterdir())

    def test_messages_feed_reads_only_what_is_new(self):
        day = timedelta(days=1)
        self.data["text"] = [msg(ANN, NOW - 6 * day, "old"), msg(ANN, NOW - 2 * day, "mid"), msg(ANN, NOW - day / 2, "late")]
        self.data["instagram"] = [msg("instagram:pat", NOW - 3 * day, "dm one", "instagram")]
        self.data["calls"] = [call(BOB, NOW - 2 * day)]
        saved, log = self.run_at()
        week = "2026-12-13T12:00:00.000000Z"
        self.assertEqual(sorted(x for x in log if x != "contacts"),
                         [f"calls {week}", f"instagram {week}", f"text {week}", f"whatsapp {week}"])
        self.assertEqual((saved["as_of"], saved["since"], saved["unavailable"]), ("2026-12-20T12:00:00.000000Z", week, []))
        self.assertEqual(self.texts(saved), ["dm one", "late", "mid", "old"])
        self.assertEqual([(p["key"], p["name"]) for p in saved["people"]],
                         [("6195550142", "Ann Lee"), ("6195550143", "Bob"), ("instagram:pat", None)])

        # 30 s on: one new text, the one under 24 h old edited, and the source's older rows gone (they are not read again)
        self.data["text"] = [msg(ANN, NOW - day / 2, "late, edited"), msg(ANN, NOW + timedelta(seconds=10), "new")]
        self.data["instagram"] = [msg("instagram:pat", NOW, "dm two", "instagram")]
        saved, log = self.run_at(30)
        since = dict(x.split() for x in log)
        self.assertEqual(sorted(since), ["calls", "text", "whatsapp"])  # Instagram was read 30 s ago
        for name, at in since.items():
            self.assertTrue("2026-12-19T11:59:00" < at <= "2026-12-19T12:00:00.000000Z", (name, at))
        self.assertEqual(self.texts(saved), ["dm one", "late, edited", "mid", "new", "old"])
        self.assertEqual(self.texts(self.run_at(60)[0]), ["dm one", "late, edited", "mid", "new", "old"])  # nothing doubled

        self.assertNotIn("instagram", " ".join(self.run_at(299)[1]))
        saved, log = self.run_at(300)
        self.assertIn("instagram 2026-12-13T12:05:00.000000Z", log)
        self.assertEqual(self.texts(saved), ["dm two", "late, edited", "mid", "new", "old"])  # a good read replaces them all
        self.assertIn("instagram 2026-12-13T12:05:01.000000Z", self.run_at(301, fresh=True)[1])

        saved, _ = self.run_at(86400 + 10)  # a day on, "old" is over 7 days old
        self.assertEqual(self.texts(saved), ["dm two", "late, edited", "mid", "new"])

    def test_messages_feed_reads_rows_at_the_24_hour_edge_once(self):
        """A row's `at` is its time rounded to microseconds, so a read from exactly the edge could miss one beside it."""
        edge = NOW - timedelta(days=1)
        self.data["text"] = [msg(ANN, edge - timedelta(microseconds=1), "under"), msg(ANN, edge, "on")]
        self.run_at()
        saved, log = self.run_at(0)
        self.assertIn("text 2026-12-19T11:59:59.000000Z", log)
        self.assertEqual(self.texts(saved), ["on", "under"])

    def test_messages_feed_starts_over_from_a_malformed_list(self):
        self.data["text"] = [msg(ANN, NOW - timedelta(days=6), "old")]
        good, _ = self.run_at()

        def broken(change):
            bad = json.loads(json.dumps(good))
            change(bad)
            return json.dumps(bad)
        for bad in ("", "{", "[]", "null", "{}", broken(lambda b: b["sources"].pop("calls")),
                    broken(lambda b: b["sources"]["text"]["items"][0][1].pop("from")),
                    broken(lambda b: b["sources"]["text"].update(read_at="soon")),
                    broken(lambda b: b["sources"]["text"].update(items=[3])), broken(lambda b: b.update(names=[])),
                    broken(lambda b: b.update(version=0)),
                    broken(lambda b: b.update(names_at="soon")),
                    broken(lambda b: b["sources"]["instagram"].pop("failed")),
                    broken(lambda b: b["sources"]["text"]["items"][0].__setitem__(0, 3)),
                    broken(lambda b: b["sources"]["text"]["items"][0][1].update(at=3))):
            self.store.write_text(bad)
            saved, log = self.run_at(30)
            self.assertIn("text 2026-12-13T12:00:30.000000Z", log, bad)
            self.assertEqual(self.texts(saved), ["old"], bad)

    def test_messages_feed_keeps_up_after_the_clock_goes_back(self):
        self.run_at(10 * 86400)
        self.data["text"] = [msg(ANN, NOW - timedelta(hours=1), "hello")]
        saved, log = self.run_at()
        self.assertEqual(self.texts(saved), ["hello"])
        self.assertIn("instagram 2026-12-13T12:00:00.000000Z", log)

    def test_messages_feed_keeps_a_failed_source(self):
        self.data["text"] = [msg(ANN, NOW - timedelta(hours=1), "hi")]
        self.data["instagram"] = [msg("instagram:pat", NOW - timedelta(hours=2), "dm", "instagram")]
        self.run_at()
        self.data["fail"] = ["text", "instagram"]
        self.assertEqual(self.run_at(30)[0]["unavailable"], [{"source": "text", "reason": "no text"}])
        saved, _ = self.run_at(3 * 86400)
        both = [{"source": "text", "reason": "no text"}, {"source": "instagram", "reason": "no instagram"}]
        self.assertEqual((saved["unavailable"], self.texts(saved)), (both, ["dm", "hi"]))
        self.assertEqual(saved["as_of"], "2026-12-23T12:00:00.000000Z")
        self.data["fail"] = []
        self.data["text"].append(msg(ANN, NOW + timedelta(hours=1), "sent while it failed"))
        saved, log = self.run_at(3 * 86400 + 30)
        self.assertIn("text 2026-12-19T11:59:59.000000Z", log)  # its last good read minus 24 h, not the failed ones'
        self.assertNotIn("instagram", " ".join(log))  # a failed read waits its 300 s too, and stays listed
        self.assertEqual(saved["unavailable"], both[1:])
        self.assertEqual(self.texts(saved), ["dm", "hi", "sent while it failed"])
        self.assertEqual(self.run_at(3 * 86400 + 300)[0]["unavailable"], [])

    def test_messages_feed_runs_contacts_once(self):
        def names(saved):
            return {p["key"][-3:]: p["name"] for p in saved["people"]}
        self.data["text"] = [msg(ANN, NOW, "a"), msg(BOB, NOW, "b"), msg("262966", NOW, "code")]
        saved, log = self.run_at()
        self.assertEqual((log.count("contacts"), names(saved)), (1, {"142": "Ann Lee", "143": "Bob", "966": None}))
        self.data["contacts"] = CONTACTS.replace("Lee", "Lim")
        saved, log = self.run_at(3599)
        self.assertEqual((log.count("contacts"), names(saved)["142"]), (0, "Ann Lee"))
        saved, log = self.run_at(3600)  # an hour old: read again, once
        self.assertEqual((log.count("contacts"), names(saved)["142"]), (1, "Ann Lim"))

        self.data["text"].append(msg(CAT, NOW, "c"))
        for bad, at in ((None, 3630), ("", 3660), ("raise", 3690)):  # a failed run, one that printed nothing, no binary
            self.data["contacts"] = bad
            saved, log = self.run_at(at)
            self.assertEqual((log.count("contacts"), names(saved)),
                             (1, {"142": "Ann Lim", "143": "Bob", "966": None, "144": None}))
        saved, log = self.run_at(7300)  # every name is due and the run fails: the saved ones stay
        self.assertEqual((log.count("contacts"), names(saved)["142"]), (1, "Ann Lim"))
        self.data["contacts"] = CONTACTS
        saved, log = self.run_at(7330)
        self.assertEqual((log.count("contacts"), names(saved)),
                         (1, {"142": "Ann Lee", "143": "Bob", "966": None, "144": "Cat Ray"}))
        self.assertEqual(self.run_at(7360)[1].count("contacts"), 0)

    def test_messages_feed_file_is_private_and_locked(self):
        lock_path = self.store.with_name("messages-list.json.lock")
        seen = []

        def held(step):
            with open(lock_path) as f:  # another open file, so this process's own lock refuses it too
                try:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    return seen.append(step)
            seen.append(f"{step} unlocked")
        import message_manager.core.recent_activity as ra
        load, texts, replace = messages_feed._load, ra._texts, os.replace

        def swap(src, dst):
            held("write")
            self.assertEqual((os.stat(src).st_mode & 0o777, Path(src).parent), (0o600, self.store.parent))
            replace(src, dst)
        self.data["text"] = [msg(ANN, NOW, "SECRET WORDS")]
        with unittest.mock.patch.object(messages_feed, "_load", lambda p: held("load") or load(p)), \
                unittest.mock.patch.object(ra, "_texts", lambda *a: held("read") or texts(*a)), \
                unittest.mock.patch.object(os, "replace", swap):
            old = os.umask(0)
            try:
                self.run_at()
            finally:
                os.umask(old)
        self.assertEqual(seen, ["load", "read", "write"])
        self.assertEqual(self.store.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.files(), FILES)

        # a pass that cannot write leaves the file as it was, no temp file, and says only what kind of error it was
        before, err, out = self.store.read_bytes(), io.StringIO(), io.StringIO()
        with unittest.mock.patch.object(os, "replace", side_effect=OSError("SECRET WORDS")), \
                contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
            self.assertEqual(messages_feed.main(["--store", str(self.store)]), 1)
        self.assertEqual((err.getvalue(), out.getvalue()), ("messages_feed: OSError\n", ""))
        self.assertEqual(self.store.read_bytes(), before)
        self.assertEqual(self.files(), FILES)

    def test_messages_feed_clears_a_killed_pass_temp_file(self):
        self.store.parent.mkdir()
        left = self.store.with_name("messages-list.json.tmp")
        left.write_text("SECRET WORDS")
        left.chmod(0o644)
        self.run_at()
        self.assertEqual(self.files(), FILES)
        self.assertEqual(self.store.stat().st_mode & 0o777, 0o600)

    def test_messages_feed_waits_for_the_pass_before_it(self):
        self.run_at()
        asked, flock = threading.Event(), fcntl.flock
        with open(self.store.with_name("messages-list.json.lock")) as mine:
            flock(mine, fcntl.LOCK_EX)
            failed = []

            def second():
                try:
                    messages_feed.run_pass(self.store, now=NOW + timedelta(seconds=30))
                except Exception as e:  # noqa: BLE001
                    failed.append(e)
            with unittest.mock.patch.object(fcntl, "flock", lambda *a: asked.set() or flock(*a)):
                t = threading.Thread(target=second, daemon=True)
                t.start()
                self.assertTrue(asked.wait(WAIT_S))
                self.data["text"] = [msg(ANN, NOW, "came while it waited")]
                self.stub.write_text(json.dumps(self.data))
                flock(mine, fcntl.LOCK_UN)
                t.join(WAIT_S)
        self.assertEqual((t.is_alive(), failed), (False, []))
        self.assertEqual(self.texts(json.loads(self.store.read_text())), ["came while it waited"])

    def test_cli_loads_message_manager_from_its_cwd_and_says_nothing(self):
        now = datetime.now(timezone.utc)
        self.data["text"] = [msg(ANN, now - timedelta(hours=1), "SECRET WORDS")]
        self.data["fail"], self.data["logs"] = ["calls"], True
        self.stub.write_text(json.dumps(self.data))
        r = subprocess.run([sys.executable, str(SKILL / "messages_feed.py"), "--store", str(self.store), "--fresh"],
                           cwd=self.root, capture_output=True, text=True, timeout=WAIT_S)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        saved = json.loads(self.store.read_text())
        self.assertEqual(self.texts(saved), ["SECRET WORDS"])
        self.assertLess(abs(datetime.fromisoformat(saved["as_of"]) - now), timedelta(seconds=WAIT_S * 2))


@skipUnless((mcp_bridge.CONTACTS_DIR / "message_manager" / "core" / "recent_activity.py").is_file(), "messageManager is not here")
class RealReadTest(unittest.TestCase):
    """The saved list equals recent_activity.read_activity on the same temp databases, pass after pass."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        bytecode = unittest.mock.patch.object(sys, "dont_write_bytecode", True)
        bytecode.start()
        self.addCleanup(bytecode.stop)
        use_package(self, mcp_bridge.CONTACTS_DIR)
        from message_manager.core import imessage, recent_activity, whatsapp
        self.ra = recent_activity
        env = self.root / "env"
        env.write_text("INSTAGRAM_ACCESS_TOKEN=x\nINSTAGRAM_PAGE_ID=111\n")
        self.dms, self.contacts = [], 0

        def contacts(args=()):
            self.contacts += 1
            return CONTACTS

        def graph(path, params, token):
            return {"data": [{"participants": {"data": [{"id": "111"}, {"id": "222", "username": "pat_ig"}]},
                              "messages": {"data": [{"message": t, "created_time": at.strftime("%Y-%m-%dT%H:%M:%S+0000"),
                                                     "from": {"id": who, "username": "pat_ig" if who == "222" else "owa"}}
                                                    for who, at, t in self.dms]}}]}
        connect = sqlite3.connect

        def guard(path, *a, **k):
            assert str(self.root) in str(path), f"opened {path}"
            return connect(path, *a, **k)
        for patch in (unittest.mock.patch.object(imessage, "CHAT_DB", self.root / "chat.db"),
                      unittest.mock.patch.object(imessage, "CALL_DB", self.root / "calls.db"),
                      unittest.mock.patch.object(whatsapp, "DB_PATH", self.root / "wa.db"),
                      unittest.mock.patch.dict(os.environ, {"OWA_ENV_LOCAL": str(env)}),
                      unittest.mock.patch.object(imessage, "_contacts_stdout", contacts),
                      unittest.mock.patch.object(recent_activity, "_graph_get", graph),
                      unittest.mock.patch.object(sqlite3, "connect", guard),
                      unittest.mock.patch.object(subprocess, "run", side_effect=AssertionError("ran a command"))):
            patch.start()
            self.addCleanup(patch.stop)
        self.sql("chat.db", """
            CREATE TABLE chat (ROWID INTEGER PRIMARY KEY, guid TEXT, chat_identifier TEXT);
            CREATE TABLE message (ROWID INTEGER PRIMARY KEY, is_from_me INTEGER, date INTEGER, text TEXT,
              attributedBody BLOB, associated_message_type INTEGER);
            CREATE TABLE chat_message_join (chat_id INTEGER, message_id INTEGER);""")
        self.sql("wa.db", """
            CREATE TABLE ZWACHATSESSION (Z_PK INTEGER PRIMARY KEY, ZCONTACTJID TEXT, ZPARTNERNAME TEXT);
            CREATE TABLE ZWAGROUPMEMBER (Z_PK INTEGER PRIMARY KEY, ZMEMBERJID TEXT, ZCONTACTNAME TEXT, ZFIRSTNAME TEXT);
            CREATE TABLE ZWAPROFILEPUSHNAME (Z_PK INTEGER PRIMARY KEY, ZJID TEXT, ZPUSHNAME TEXT);
            CREATE TABLE ZWAMESSAGE (Z_PK INTEGER PRIMARY KEY, ZCHATSESSION INTEGER, ZGROUPMEMBER INTEGER,
              ZISFROMME INTEGER, ZTEXT TEXT, ZMESSAGETYPE INTEGER, ZMESSAGEDATE REAL);""")
        self.sql("calls.db", """
            CREATE TABLE ZCALLRECORD (Z_PK INTEGER PRIMARY KEY, ZADDRESS BLOB, ZDATE REAL, ZORIGINATED INTEGER,
              ZANSWERED INTEGER);""")
        self.store, self.n = self.root / "messages-list.json", 0

    def sql(self, db, script, args=None):
        conn = sqlite3.connect(self.root / db)
        if args is None:
            conn.executescript(script)
        else:
            conn.execute(script, args)
        conn.commit()
        conn.close()

    def add(self, source, handle, at, mine=0, text="hi"):
        self.n += 1
        secs = at.timestamp() - 978307200
        if source == "text":
            self.sql("chat.db", "INSERT INTO chat VALUES (?, ?, ?)", (self.n, f"iMessage;-;{handle}", handle))
            self.sql("chat.db", "INSERT INTO message VALUES (?, ?, ?, ?, NULL, 0)", (self.n, mine, int(secs * 10**9), text))
            self.sql("chat.db", "INSERT INTO chat_message_join VALUES (?, ?)", (self.n, self.n))
        elif source == "whatsapp":
            self.sql("wa.db", "INSERT INTO ZWACHATSESSION VALUES (?, ?, 'P')", (self.n, handle))
            self.sql("wa.db", "INSERT INTO ZWAMESSAGE VALUES (?, ?, NULL, ?, ?, 0, ?)", (self.n, self.n, mine, text, secs))
        else:
            self.sql("calls.db", "INSERT INTO ZCALLRECORD (ZADDRESS, ZDATE, ZORIGINATED, ZANSWERED) VALUES (?, ?, ?, 1)",
                     (handle.encode(), secs, mine))

    def check(self, now):
        """One pass at now, then the real read of the same data."""
        messages_feed.run_pass(self.store, now=now)
        saved, want = json.loads(self.store.read_text()), self.ra.read_activity(now=now)
        self.assertEqual({k: saved[k] for k in want}, want)
        return want

    def test_list_equals_a_real_read(self):
        def ago(**k):
            return NOW - timedelta(**k)
        for source, handle, at, mine in (
                ("text", ANN, ago(days=6, hours=23), 0), ("text", "(619) 555-0142", ago(days=3), 1),
                ("text", "262966", ago(hours=30), 0), ("text", "pat@example.com", ago(hours=5), 1),
                ("text", BOB, ago(days=1), 0), ("whatsapp", "16195550143@s.whatsapp.net", ago(days=2), 1),
                ("whatsapp", "16195550144@s.whatsapp.net", ago(hours=2), 0), ("calls", ANN, ago(days=3), 0),
                ("calls", "+16195550199", ago(days=5), 1)):
            self.add(source, handle, at, mine, f"{source} {handle}")
        self.dms = [("222", ago(days=4), "dm"), ("111", ago(hours=3), "our reply")]
        first = self.check(NOW)
        self.assertEqual([(p["key"], p["name"], p["last_from"]) for p in first["people"]],
                         [("6195550144", "Cat Ray", "them"), ("instagram:pat_ig", None, "me"), ("pat@example.com", None, "me"),
                          ("6195550143", "Bob", "them"), ("262966", None, "them"), ("6195550142", "Ann Lee", "me"),
                          ("6195550199", None, "me")])
        self.check(NOW + timedelta(seconds=30))
        self.add("text", ANN, NOW + timedelta(seconds=40), 0, "back again")
        self.add("calls", BOB, NOW + timedelta(seconds=45), 1)
        self.add("whatsapp", "16195550142@s.whatsapp.net", NOW - timedelta(hours=20), 0, "synced late")
        second = self.check(NOW + timedelta(seconds=60))
        self.assertEqual([p["key"] for p in second["people"]][:2], ["6195550143", "6195550142"])
        self.check(NOW + timedelta(days=2))
        self.assertEqual(len(self.check(NOW + timedelta(days=6, hours=12))["people"]), 5)

        self.contacts = 0
        messages_feed.run_pass(self.store, now=NOW + timedelta(days=6, hours=14))
        self.assertEqual(self.contacts, 1)

    def test_a_missing_database_is_listed_with_its_reason(self):
        self.add("text", ANN, NOW - timedelta(hours=1))
        for db in ("wa.db", "calls.db"):
            (self.root / db).unlink()
        want = self.check(NOW)
        self.assertEqual([u["source"] for u in want["unavailable"]], ["whatsapp", "calls"])


if __name__ == "__main__":
    unittest.main()
