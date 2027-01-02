"""mcp_bridge.py: the secret gate, the MCP handshake, and that tool calls reach serve.py's JSON API as the dashboard
buttons send them (localhost Host, JSON body, no Origin). A fake dashboard stands in for serve.py."""
import contextlib, http.client, io, json, os, re, shutil, signal, time, subprocess, sys, tempfile, threading, unittest, unittest.mock, urllib.error, urllib.request  # noqa: E401
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum"))
sys.path.insert(0, str(Path(__file__).resolve().parent))  # test_claude_map's make_home, under `-m unittest tests.x` too
import board  # noqa: E402
import jev  # noqa: E402
import mcp_bridge  # noqa: E402
from test_drafts import DRAFT, make_root, task_job  # noqa: E402

PHONE_RULES_FILE = Path(mcp_bridge.__file__).resolve().parent / "phone-chat-rules.md"
VENDOR_BULLET = ("- Exception to rules 6, 7 and 22: a reply to a vendor's email (supplier rep, support desk, integration team, "
                 "SanMar included) needs no yes (Trevor 2026-11-16: \"For emails with vendors I give you full permission to "
                 "respond on your own.\"). Draft it with message_draft, send it with message_send right away, then tell him "
                 "what went out; a waiting draft that is such a reply goes the same way. His yes is still needed for a "
                 "customer, any other message, and anything that buys, orders or commits money. Mike Flores is never "
                 "covered: Trevor talks to him.")
BOARD = {"jobs": [
    {"id": "101", "title": "Vanguard login", "stage": "needs-human", "reason": "Which auth?", "stopTitle": "AUTH",
     "question": "Which auth?", "options": [{"key": "a", "label": "Approve", "command": "approve 101"},
                                            {"key": "b", "label": "Rework", "command": "rework 101 \"x\""}]},
    {"id": "102", "title": "Footer", "stage": "build"},
    {"id": "100", "title": "Old", "stage": "done"}]}


MACHINE = {"free_ram_pct": 40, "swap_pct": 5, "cpu_load_pct": 50, "cpu_busy_pct": 92, "max_cpu_busy_pct": 90,
           "max_cpu_load_pct": 80, "verdict": "CPU busy 92% (> 90%)", "cooldown": False, "eta_at": None, "sessions": 2,
           "usage": {"accounts": [{"name": "a", "seven_day_pct": 30, "resets_at": 99, "stale": False, "extra": 1}],
                     "allowance": 50, "hold_until": 123},
           "shop": [{"name": "shopmac", "free_ram_pct": 22, "cpu_load_pct": 71, "cooldown": True, "eta_at": 1700}]}
STATUS_BOARDS = {"alpha": {"jobs": [{"id": "1", "title": "A", "stage": "build", "worker": "shopmac"},
                                    {"id": "2", "title": "B", "stage": "check"},
                                    {"id": "3", "title": "P", "stage": "build", "paused": True},
                                    {"id": "5", "title": "L", "stage": "build", "worker": "shopmac",
                                     "limitResetAt": time.time() + 3600},
                                    {"id": "6", "title": "Q", "stage": "build", "worker": "shopmac", "queued_launch": {"at": 1}},
                                    {"id": "7", "title": "E", "stage": "build", "limitResetAt": 1},
                                    {"id": "4", "title": "I", "stage": "backlog"}], "claimHold": "cooling down"},
                 "beta": {"jobs": [], "claimHold": None}}



def utc(at):
    """at as recent_activity writes a time."""
    return at.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


DRAFT_ID = "0123456789abcdef"


def write_draft(case, draft_id=DRAFT_ID, **over):
    """A Message Helper draft file in a temp MESSAGE_HELPER_DRAFTS dir set for this test; returns the dir."""
    if "MESSAGE_HELPER_DRAFTS" not in os.environ or not getattr(case, "drafts", None):
        tmp = tempfile.TemporaryDirectory()
        case.addCleanup(tmp.cleanup)
        case.drafts = Path(tmp.name)
        patch = unittest.mock.patch.dict(os.environ, {"MESSAGE_HELPER_DRAFTS": tmp.name})
        patch.start()
        case.addCleanup(patch.stop)
    record = {"id": draft_id, "person": "Nick Poma", "channel": "text", "to": "+15555550100",
              "text": "Your order is ready for pickup.", "created": time.time(), "sent": None, **over}
    (case.drafts / f"{draft_id}.json").write_text(json.dumps(record))
    return case.drafts


APPROVAL = {"draft_id": DRAFT_ID, "person": "Nick Poma", "channel": "text", "message": "Your order is ready for pickup."}


TAG = mcp_bridge.PHONE_TAG
REAL_RUN_HELPER = mcp_bridge._run_helper  # the tests below patch it with FakeHelper


class FakeHelper:
    """Stands in for message_helper: draft writes a draft file, send marks it sent; every argv is kept."""

    def __init__(self, drafts):
        self.drafts, self.calls, self.made = drafts, [], 0
        self.reply = None  # a dict to answer instead, or an exception to raise
        self.on_draft = None
        self.timeouts, self.groups = [], []

    def __call__(self, argv, timeout=None, group=False):
        self.timeouts.append(timeout)
        self.groups.append(group)
        args = argv[argv.index("message_manager.core.message_helper") + 1:]
        self.calls.append(args)
        if isinstance(self.reply, Exception):
            raise self.reply
        if isinstance(self.reply, subprocess.CompletedProcess):
            return self.reply
        if self.reply is not None:
            out = self.reply
        elif args[0] == "draft":
            self.made += 1
            draft_id = f"{self.made:016x}"
            record = {"id": draft_id, "person": "Nick Poma", "channel": args[1].split("=", 1)[1], "to": "+1555",
                      "text": f"Draft number {self.made}", "created": time.time(), "proof": {"source": "tag"}}
            record.update({k[2:].split("=")[0]: k.split("=", 1)[1] for k in args if k.startswith("--subject=")})
            (self.drafts / f"{draft_id}.json").write_text(json.dumps({**record, "sent": None}))
            if self.on_draft:
                self.on_draft()
            out = {"status": "drafted", **record}
        else:
            path = self.drafts / f"{args[1]}.json"
            path.write_text(json.dumps({**json.loads(path.read_text()), "sent": time.time()}))
            out = {"status": "sent", "reason": ""}
        return subprocess.CompletedProcess(argv, 0, json.dumps(out), "")


def by_action(tools):
    """Per-action view: each entry of the "actions" read action, with its tool's annotations from tools/list."""
    ann = {t["name"]: t["annotations"] for t in tools}
    return {e["action"]: {"name": e["action"], "description": e["description"], "annotations": ann[e["tool"]],
                          "inputSchema": {"type": "object", "properties": e["params"], "required": e["required"],
                                          "additionalProperties": False}}
            for e in json.loads(mcp_bridge.t_actions({}))}

# the test client's deadline for one bridge reply: longer than the bridge's own BOARDS_WAIT, so a loaded full run
# waits for the reply instead of raising TimeoutError
REPLY_DEADLINE = 30
# job 3481: a hung handler stays blocked (until cleanup releases it) longer than any retry of until_answered
HANG_SECONDS = 120
RETRY_DEADLINE = 60
UNBOUNDED = 25  # one read taking longer had no bound: under the 30 s HTTP timeout and HANG_SECONDS, far above load noise


class FakeDashboard(BaseHTTPRequestHandler):
    seen = []
    hang = threading.Event()
    add_reply = None  # when set, the reply to a backlog add POST
    gets = {}  # path -> (code, obj) it answers a GET with
    projects = [{"name": "vanguard"}, {"name": "owner/repo"}]
    boards = {}  # project -> the board.json it answers, else BOARD
    board_delay = 0  # seconds a board.json GET waits

    def log_message(self, *a):
        pass

    def send_json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        FakeDashboard.seen.append(("GET", self.path, dict(self.headers), None))
        if self.path in FakeDashboard.gets:
            return self.send_json(*FakeDashboard.gets[self.path])
        if self.path == "/api/projects":
            return self.send_json(200, FakeDashboard.projects)
        if self.path == "/api/machine":
            return self.send_json(200, MACHINE)
        if self.path in ("/p/alpha/board.json", "/p/beta/board.json"):
            return self.send_json(200, STATUS_BOARDS[self.path.split("/")[2]])
        if self.path == "/p/slow/board.json":
            FakeDashboard.hang.wait(HANG_SECONDS)
        if self.path == "/p/nope/board.json":
            return self.send_json(404, {"error": "no such project"})
        if self.path.endswith("/board.json"):
            time.sleep(FakeDashboard.board_delay)
            return self.send_json(200, FakeDashboard.boards.get(self.path.split("/")[2], BOARD))
        if self.path.endswith("/backlog"):
            return self.send_json(200, [{"text": "a", "done": False}, {"text": "b", "done": True},
                                        {"text": "Vanguard dark mode toggle", "done": False, "id": "x1"}])
        self.send_json(404, {"error": "not found"})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        FakeDashboard.seen.append(("POST", self.path, dict(self.headers), body))
        if self.path.endswith("/backlog") and (why := board.chat_only_reason(body.get("text") or "")):  # serve.py's own refusal
            return self.send_json(400, {"error": why})
        if self.path == "/api/closed-chats/restore":  # serve.py's two answers
            if body.get("session") == "known-session":
                return self.send_json(200, {"ok": True})
            return self.send_json(404, {"error": "no such dismissed chat"})
        if self.path.endswith("/jobs/102/approve"):
            return self.send_json(409, {"error": "job isn't waiting on you, or is already running"})
        if self.path.endswith("/backlog") and FakeDashboard.add_reply is not None:
            return self.send_json(200, FakeDashboard.add_reply)
        self.send_json(202, {"ok": True})


def setUpModule():
    """Job 3652: no test reads the real database. With no onewitharts checkout the order lookup fails before it runs."""
    patch = unittest.mock.patch.dict(os.environ, {"SCRUM_OWA_DIR": os.path.join(os.sep, "nonexistent", "onewitharts")})
    patch.start()
    unittest.addModuleCleanup(patch.stop)


class BridgeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        os.environ["SCRUM_MCP_SECRET_FILE"] = str(Path(cls.tmp.name) / "mcp-secret")
        cls.dash = ThreadingHTTPServer(("127.0.0.1", 0), FakeDashboard)
        threading.Thread(target=cls.dash.serve_forever, daemon=True).start()
        os.environ["SCRUM_DASHBOARD_URL"] = f"http://127.0.0.1:{cls.dash.server_address[1]}"
        cls.secret = mcp_bridge.load_secret()
        cls.srv = mcp_bridge.make_server(0, cls.secret)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.dash.shutdown()
        cls.tmp.cleanup()
        os.environ.pop("SCRUM_MCP_SECRET_FILE", None)
        os.environ.pop("SCRUM_DASHBOARD_URL", None)

    def setUp(self):
        home = tempfile.TemporaryDirectory()  # job 3156: initialize reads, and may create, the left off note under HOME
        self.addCleanup(home.cleanup)
        registry = str(Path(home.name) / ".claude" / "trevskills-scrum" / "projects.json")  # other modules set one per shard at import, so recent adds leaked between tests (job 3504)
        patch = unittest.mock.patch.dict(os.environ, {"HOME": home.name, "SCRUM_REGISTRY": registry, "SCRUM_CHEAT_SHEET": ""})  # no press cheat sheet (job 3242)
        patch.start()
        self.addCleanup(patch.stop)
        import notes
        notes.memory_dir().mkdir(parents=True)
        FakeDashboard.seen.clear()
        mcp_bridge.WAITING_CACHE.update(at=None, line="")  # job 3134: the opening text's waiting line is cached
        for name in ("projects", "boards", "board_delay"):  # a test that changes one gets the default back
            self.addCleanup(setattr, FakeDashboard, name, getattr(FakeDashboard, name))
        patch = unittest.mock.patch.object(mcp_bridge, "WAITING_WAIT", 20)  # a loaded run still reads the line in time
        patch.start()
        self.addCleanup(patch.stop)

    def post(self, msg, path=None, headers=None):
        req = urllib.request.Request(self.base + (path or f"/mcp/{self.secret}"), data=json.dumps(msg).encode(),
                                     method="POST", headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=REPLY_DEADLINE) as r:
                raw = r.read()
                return r.status, json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            return e.code, None

    def call(self, name, args=None):
        code, r = self.post({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args or {}}})
        self.assertEqual(code, 200)
        return r["result"]

    def until_answered(self, name, wait, read, answered):
        """(read(), its seconds) with mcp_bridge.<name> = wait, doubled until answered(result): a healthy board slowed by
        load is waited for, a hung one stays unread."""
        deadline = time.monotonic() + RETRY_DEADLINE
        while True:
            mcp_bridge.WAITING_CACHE.update(at=None, line="")
            with unittest.mock.patch.object(mcp_bridge, name, wait):
                started = time.monotonic()
                result = read()
                took = time.monotonic() - started
            if answered(result) or time.monotonic() > deadline:
                return result, took
            wait = min(wait * 2, 16)  # stays under REPLY_DEADLINE

    def test_secret_file_is_private_and_stable(self):
        p = Path(os.environ["SCRUM_MCP_SECRET_FILE"])
        self.assertEqual(p.stat().st_mode & 0o777, 0o600)
        self.assertGreaterEqual(len(self.secret), 32)
        self.assertEqual(mcp_bridge.load_secret(), self.secret)

    def test_connector_url_uses_public_url_file_when_present(self):
        p = Path(self.tmp.name) / "mcp-public-url"
        os.environ["SCRUM_MCP_PUBLIC_URL_FILE"] = str(p)
        try:
            p.write_text("https://scrum-phone.vercel.app\n")
            self.assertEqual(mcp_bridge.connector_url(), f"https://scrum-phone.vercel.app/mcp/{self.secret}")
        finally:
            os.environ.pop("SCRUM_MCP_PUBLIC_URL_FILE", None)

    def test_connector_url_falls_back_to_tailnet_without_public_url_file(self):
        os.environ["SCRUM_MCP_PUBLIC_URL_FILE"] = str(Path(self.tmp.name) / "no-such-file")
        try:
            with unittest.mock.patch.object(mcp_bridge, "tailnet_name", return_value="mac.tail1.ts.net"):
                self.assertEqual(mcp_bridge.connector_url(), f"https://mac.tail1.ts.net:8443/mcp/{self.secret}")
        finally:
            os.environ.pop("SCRUM_MCP_PUBLIC_URL_FILE", None)

    def test_wrong_or_missing_secret_is_404(self):
        ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
        self.assertEqual(self.post(ping, "/mcp/nope")[0], 404)
        self.assertEqual(self.post(ping, "/mcp")[0], 404)
        self.assertEqual(self.post(ping, "/")[0], 404)
        self.assertEqual(self.post(ping, "/mcp", {"Authorization": "Bearer nope"})[0], 404)
        self.assertEqual(self.post(ping, "/mcp", {"Authorization": f"Bearer {self.secret}"})[0], 200)

    def test_inflight_counts_running_call(self):
        started, release = threading.Event(), threading.Event()
        def slow(_a):
            started.set()
            release.wait(30)
            return "done"
        self.assertEqual(mcp_bridge.inflight_count(), 0)
        with unittest.mock.patch.dict(mcp_bridge.TOOLS, {"slow_x": (slow, "d", {}, [], mcp_bridge.RO)}):
            t = threading.Thread(target=self.call, args=("slow_x",))
            t.start()
            try:
                self.assertTrue(started.wait(30))
                self.assertEqual(mcp_bridge.inflight_count(), 1)
                code, r = self.post({"jsonrpc": "2.0", "id": 2, "method": "scrum/inflight"})
                self.assertEqual((code, r["result"]), (200, {"inflight": 1}))
            finally:
                release.set()
                t.join(30)
        self.assertEqual(mcp_bridge.inflight_count(), 0)

    def test_inflight_released_on_error(self):
        def boom(_a):
            raise RuntimeError("x")
        with unittest.mock.patch.dict(mcp_bridge.TOOLS, {"boom_x": (boom, "d", {}, [], mcp_bridge.RO)}):
            self.assertTrue(mcp_bridge.call_tool("boom_x", {})["isError"])
        self.assertEqual(mcp_bridge.inflight_count(), 0)

    def test_tool_exception_is_error_result(self):
        """Job 3109: an exception in a tool answers HTTP 200 with isError, naming no argument, path or secret."""
        for error in (RuntimeError("SECRET /Users/x/key"), SystemExit("SECRET /Users/x/key"), AttributeError("SECRET")):
            def boom(_a, error=error):
                raise error
            with unittest.mock.patch.dict(mcp_bridge.TOOLS, {"boom_x": (boom, "d", {}, [], mcp_bridge.RO)}):
                code, reply = self.post({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                         "params": {"name": "boom_x", "arguments": {"note": "SECRET arg"}}})
            self.assertEqual(code, 200)
            self.assertEqual(reply["result"], {"content": [{"type": "text", "text": f"boom_x failed ({type(error).__name__})"}],
                                               "isError": True})
        code, reply = self.post({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": ["boom_x"]})
        self.assertEqual((code, reply["result"]["isError"]), (200, True))

    def test_non_string_message_query(self):
        """Job 3109: a message find or read with a query that is not text says so and runs nothing."""
        with unittest.mock.patch.object(mcp_bridge, "_message_helper", return_value="RAN") as helper:
            for name in ("scrum_message_find", "scrum_message_read"):
                for query in (5, 2.5, True, ["Sam"], {"name": "Sam"}):
                    r = self.call(name, {"query": query})
                    self.assertEqual((r["isError"], r["content"][0]["text"]), (True, "query must be text"), (name, query))
                    r = self.call("read", {"action": name, "params": {"query": query}})
                    self.assertEqual((r["isError"], r["content"][0]["text"]), (True, "query must be text"), (name, query))
            self.assertFalse(helper.called)
            self.assertFalse(self.call("scrum_message_find", {"query": "560"})["isError"])

    def test_tool_call_logged_without_args(self):
        """Job 3109: each tools/call leaves one line with the action, the time taken and ok or error, never arguments."""
        def boom(_a):
            raise RuntimeError("SECRET body")

        log = Path(tempfile.mkdtemp()) / "mcp-actions.log"
        self.addCleanup(shutil.rmtree, log.parent, True)
        tools = {"boom_x": (boom, "d", {}, [], mcp_bridge.RO), "fine_x": (lambda _a: "ok", "d", {}, [], mcp_bridge.RO)}
        with unittest.mock.patch.dict(os.environ, {"SCRUM_MCP_ACTIONS_LOG": str(log)}), \
                unittest.mock.patch.dict(mcp_bridge.TOOLS, tools):
            self.call("fine_x", {"note": "SECRET arg"})
            self.call("boom_x", {"note": "SECRET arg"})
        lines = [json.loads(ln) for ln in log.read_text().splitlines()]
        self.assertEqual([(x["action"], x["outcome"]) for x in lines], [("fine_x", "ok"), ("boom_x", "error")])
        self.assertTrue(all(isinstance(x["ms"], int) for x in lines))
        self.assertNotIn("SECRET", log.read_text())

    def test_inflight_method_needs_secret(self):
        msg = {"jsonrpc": "2.0", "id": 1, "method": "scrum/inflight"}
        self.assertEqual(self.post(msg, "/mcp/nope")[0], 404)
        self.assertEqual(self.post(msg, "/mcp")[0], 404)

    def test_foreign_origin_is_refused(self):
        ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
        self.assertEqual(self.post(ping, headers={"Origin": "https://evil.example"})[0], 403)
        self.assertEqual(self.post(ping, headers={"Origin": "https://claude.ai"})[0], 200)

    def test_initialize_and_list(self):
        code, r = self.post({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                             "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t"}}})
        self.assertEqual(r["result"]["protocolVersion"], "2025-06-18")
        self.assertIn("tools", r["result"]["capabilities"])
        self.assertEqual(self.post({"jsonrpc": "2.0", "method": "notifications/initialized"})[0], 202)
        names = set(by_action(self.post({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})[1]["result"]["tools"]))
        self.assertEqual(names, set(mcp_bridge.TOOLS))

        ann = {n: t["annotations"] for n, t in by_action(self.post({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})[1]["result"]["tools"]).items()}
        self.assertTrue(ann["sonos_rooms"]["readOnlyHint"])
        for n in ("sonos_play", "sonos_pause", "sonos_resume", "sonos_next", "sonos_volume"):
            self.assertFalse(ann[n]["readOnlyHint"])
            self.assertFalse(ann[n]["destructiveHint"])
        self.assertIn("sonos_play", mcp_bridge.__doc__)
        init = self.post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})[1]["result"]["instructions"]
        self.assertIn("sonos_play", init)

    def test_sonos_link_described(self):
        self.assertIn("a Spotify playlist link as name, whatever kind says", mcp_bridge.TOOLS["sonos_play"][1])
        resume = mcp_bridge.TOOLS["sonos_resume"][1]
        self.assertIn("starts the speaker's queue or the last playlist link", resume)
        self.assertIn("fails when nothing is heard", resume)
        init = self.post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})[1]["result"]["instructions"]
        rule = ('"Play music" with nothing named is sonos_resume, and a Spotify playlist link goes to sonos_play.')
        self.assertIn(rule, init)
        self.assertNotIn(rule, init[init.index("Know this already."):].split("\n\n", 1)[0])

    def test_print_ink_label_listed_with_schema(self):
        tools = by_action(self.post({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})[1]["result"]["tools"])
        tool = tools["print_ink_label"]
        self.assertEqual(tool["inputSchema"], {
            "type": "object", "required": [], "additionalProperties": False,
            "properties": {
                "ink": {"type": "string", "description": tool["inputSchema"]["properties"]["ink"]["description"]},
                "tub": {"type": "integer", "description": tool["inputSchema"]["properties"]["tub"]["description"]},
                "copies": {"type": "integer", "minimum": 1, "maximum": 5, "default": 1},
                "printer": {"type": "string", "enum": ["upstairs", "downstairs"], "default": "upstairs",
                            "description": tool["inputSchema"]["properties"]["printer"]["description"]},
                "order_name": {"type": "string", "description": tool["inputSchema"]["properties"]["order_name"]["description"]}}})
        self.assertEqual(tool["annotations"], {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False})
        self.assertIn("Knaon_Printer_1", tool["inputSchema"]["properties"]["printer"]["description"])
        self.assertIn("print_ink_label prints", mcp_bridge.__doc__)
        init = self.post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})[1]["result"]["instructions"]
        self.assertIn("Print an ink label with print_ink_label", init)

    def test_print_ink_label_relays_result_and_errors(self):
        import ink_label
        base = {"ink": "6218 C Grey", "ink_id": 139, "tub_id": 121, "grams": 800, "order_name": "Compa Coffee",
                "copies": 1, "printer": "downstairs", "queue": "Knaon_Printer_1", "result": "printed",
                "job": "Knaon_Printer_1-7", "detail": "CUPS lists Knaon_Printer_1-7 as completed.", "choices": [],
                "pdf": None, "seconds": 3.2}
        waiting = {**base, "copies": 2, "result": "waiting", "detail": "the job is still in the queue after 10 s; "
                   "lpstat -p says: printer Knaon_Printer_1 is idle.  enabled since Mon Dec 21 09:00:00 2026"}
        choices = {**base, "ink": None, "ink_id": None, "tub_id": None, "grams": None, "order_name": None,
                   "result": "choices", "job": None, "detail": "2 inks match 'grey'. Call again with one ink id or tub id.",
                   "choices": [{"ink_id": 139, "name": "6218 C Grey", "tubs": [{"tub_id": 121, "grams": 800}]},
                               {"ink_id": 140, "name": "Cool Grey 9", "tubs": []}]}
        seen = []
        cases = [
            (base, {"tub": 121, "printer": "downstairs"}, False,
             "Printed 1 copy of the 6218 C Grey label (800 g, order Compa Coffee) on downstairs (Knaon_Printer_1), "
             "CUPS job Knaon_Printer_1-7."),
            (waiting, {"tub": 121, "copies": 2, "printer": "downstairs"}, False,
             "Sent 2 copies of the 6218 C Grey label (800 g, order Compa Coffee) to downstairs (Knaon_Printer_1) as "
             "CUPS job Knaon_Printer_1-7, but it is not printed yet: the job is still in the queue after 10 s; "
             "lpstat -p says: printer Knaon_Printer_1 is idle.  enabled since Mon Dec 21 09:00:00 2026"),
            (choices, {"ink": "grey", "order_name": "Compa"}, False,
             "2 inks match 'grey'. Call again with one ink id or tub id.\n- ink 139 6218 C Grey: tubs 121 (800 g)\n"
             "- ink 140 Cool Grey 9: no tub\nNothing printed."),
            (ink_label.LabelError("POLONO_PL60 is disabled (printer POLONO_PL60 disabled since Mon). Nothing printed."),
             {"tub": 121}, True, "POLONO_PL60 is disabled (printer POLONO_PL60 disabled since Mon). Nothing printed."),
        ]
        for answer, args, is_error, text in cases:
            with self.subTest(args):
                def fake(**kw):
                    seen.append(kw)
                    if isinstance(answer, Exception):
                        raise answer
                    return answer
                with unittest.mock.patch.object(ink_label, "print_ink_label", fake):
                    r = self.call("print_ink_label", args)
                self.assertEqual(r["isError"], is_error)
                self.assertEqual(r["content"][0]["text"] if is_error else relayed(r["content"][0]["text"]), text)
        self.assertEqual(seen, [
            {"ink": None, "tub": 121, "copies": 1, "printer": "downstairs", "order_name": None},
            {"ink": None, "tub": 121, "copies": 2, "printer": "downstairs", "order_name": None},
            {"ink": "grey", "tub": None, "copies": 1, "printer": "upstairs", "order_name": "Compa"},
            {"ink": None, "tub": 121, "copies": 1, "printer": "upstairs", "order_name": None}])

    def test_open_order_listed_with_schema(self):
        import open_order
        tools = by_action(self.post({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})[1]["result"]["tools"])
        tool = tools["open_order"]
        props = tool["inputSchema"]["properties"]
        self.assertEqual(tool["inputSchema"], {
            "type": "object", "required": ["order", "mac"], "additionalProperties": False,
            "properties": {
                "order": {"type": "string", "description": props["order"]["description"]},
                "mac": {"type": "string", "enum": ["main", "shop"], "description": props["mac"]["description"]}}})
        self.assertEqual(props["mac"]["enum"], list(open_order.MACS))
        self.assertEqual(tool["annotations"], {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False})
        self.assertIn("customer name", props["order"]["description"])
        self.assertIn("open_order puts a One With Arts order", mcp_bridge.__doc__)
        init = self.post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})[1]["result"]["instructions"]
        self.assertIn("Put an order on a Mac's screen with open_order", init)
        readme = (Path(__file__).resolve().parents[1] / "README.md").read_text()
        line = next(l for l in readme.splitlines() if "Add custom connector" in l)
        self.assertIn("`open_order` (puts a One With Arts order", line)
        self.assertIn("`python3 skills/trevskills-scrum/open_order.py --dry-run --order 560 --mac shop`", line)

    def test_open_order_relays_answer_and_errors(self):
        import open_order
        seen = []
        cases = [
            ("Opened order #560 (Compa Coffee, Jane Doe) on the shop Mac: Admin Dashboard - One With Arts",
             {"order": "560", "mac": "shop"}, False),
            (open_order.OrderError("The shop Mac is asleep or not reachable (ssh: Operation timed out)."),
             {"order": "compa", "mac": "shop"}, True),
        ]
        for answer, args, is_error in cases:
            with self.subTest(args):
                def fake(order, mac):
                    seen.append((order, mac))
                    if isinstance(answer, Exception):
                        raise answer
                    return answer
                with unittest.mock.patch.object(open_order, "open_order", fake):
                    r = self.call("open_order", args)
                self.assertEqual((r["isError"], r["content"][0]["text"] if is_error else relayed(r["content"][0]["text"])),
                                 (is_error, str(answer)))
        self.assertEqual(seen, [("560", "shop"), ("compa", "shop")])

    def test_owa_orders_listed_read_only(self):
        entries = {e["action"]: e for e in json.loads(self.call("read", {"action": "actions"})["content"][0]["text"])}
        entry = entries["owa_orders"]
        self.assertEqual(entry["tool"], "read")
        self.assertEqual(list(entry["params"]), ["column"])
        self.assertEqual(entry["params"]["column"]["type"], "string")
        self.assertEqual(entry["required"], [])
        for title in ("Needs Review", "Awaiting Payment", "Print Ready", "Pick Up Ready", "Payment Needed"):
            self.assertIn(title, entry["description"])
        self.assertIn("The answer for live orders by column (due date, pieces, garments, prints)", entry["description"])
        self.assertIn("owa_orders lists One With Arts' live orders", mcp_bridge.__doc__)
        init = self.post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})[1]["result"]["instructions"]
        self.assertIn("call owa_orders", init)
        readme = (Path(__file__).resolve().parents[1] / "README.md").read_text()
        line = next(l for l in readme.splitlines() if "Add custom connector" in l)
        self.assertIn("`owa_orders` (read-only: One With Arts' live orders", line)

    def test_save_defect_photo_listed_and_relays_result(self):
        import defect_photo
        tool = by_action(self.post({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})[1]["result"]["tools"])["save_defect_photo"]
        props = tool["inputSchema"]["properties"]
        self.assertEqual(sorted(props), ["color", "defect", "fine", "garment", "order", "size"])  # no file path from a chat
        self.assertEqual(sorted(tool["inputSchema"]["required"]), ["color", "garment", "order", "size"])
        self.assertEqual({k: v["type"] for k, v in props.items()},
                         {"order": "integer", "garment": "string", "color": "string", "size": "string", "defect": "string",
                          "fine": "boolean"})
        self.assertEqual(tool["annotations"], {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False})
        self.assertIn("save_defect_photo saves", mcp_bridge.__doc__)
        line = next(ln for ln in (Path(mcp_bridge.__file__).resolve().parents[2] / "README.md").read_text().splitlines()
                    if "`scrum_waiting`" in ln)
        self.assertIn("`save_defect_photo` (saves", line)
        params = {"order": "560", "garment": "tee", "color": "heather grey", "size": "M", "defect": "hole", "fine": True}
        cases = [(["/p/a.jpg", "/p/a-2.jpg"], "Saved: /p/a.jpg, /p/a-2.jpg", False),
                 (defect_photo.DefectPhotoError("no photo yet"), "Nothing was saved: no photo yet", True)]
        for answer, text, is_error in cases:
            with self.subTest(text), unittest.mock.patch.object(defect_photo, "save_defect_photo",
                                                                side_effect=[answer]) as save:
                r = self.call("act", {"action": "save_defect_photo", "params": {**params, "file": "/etc/passwd"}})
                self.assertEqual((r["isError"], r["content"][0]["text"] if is_error else relayed(r["content"][0]["text"])),
                                 (is_error, text))
                self.assertEqual(save.call_args, unittest.mock.call(560, "tee", "heather grey", "M", "hole", fine=True))

    def test_owa_read_actions_listed_read_only(self):
        entries = {e["action"]: e for e in json.loads(self.call("read", {"action": "actions"})["content"][0]["text"])}
        top, tables, query = (entries[n] for n in ("owa_top_customers", "owa_schema", "owa_query"))
        self.assertEqual([e["tool"] for e in (top, tables, query)], ["read"] * 3)
        self.assertEqual({k: v["type"] for k, v in top["params"].items()},
                         {"group_by": "string", "sort": "string", "from": "string", "to": "string",
                          "min_order_total": "number", "min_order_pieces": "integer", "max_difficulty": "integer",
                          "limit": "integer"})
        self.assertEqual((top["required"], tables["required"], query["required"]), ([], [], ["sql"]))
        self.assertEqual((list(tables["params"]), list(query["params"])), (["table"], ["sql"]))
        for words in ("One SELECT", 'such as "User"', "give each output column a distinct name", "rows are customers",
                      "User.difficultyScore, User.difficultyTrend",
                      "Lead.difficultyScore, Lead.difficultyTrend, Lead.difficultyEdited"):
            self.assertIn(words, query["description"])
        init = self.post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})[1]["result"]["instructions"]
        readme = (Path(__file__).resolve().parents[1] / "README.md").read_text()
        line = next(ln for ln in readme.splitlines() if "Add custom connector" in ln)
        for name in ("owa_top_customers", "owa_schema", "owa_query"):
            self.assertIn(name, mcp_bridge.__doc__)
            self.assertIn(name, init)
            self.assertIn(f"`{name}` (read-only: ", line)
            r = self.call("act", {"action": name, "params": {"sql": "SELECT 1"}})
            self.assertEqual((r["isError"], r["content"][0]["text"]),
                             (True, f"{name} is an action of the read tool, not act"))

    def test_owa_order_detail_says_it_lists_sizes(self):
        entries = {e["action"]: e for e in json.loads(self.call("read", {"action": "actions"})["content"][0]["text"])}
        self.assertIn("each line's style, color, sizes and counts", entries["owa_order_detail"]["description"])

    def test_owa_read_actions_relay_answer_and_errors(self):
        import owa_read
        everything = {"group_by": "business", "sort": "orders", "from": "2026-01-01", "to": "2026-02-01",
                      "min_order_total": 50.5, "min_order_pieces": 12, "max_difficulty": 7, "limit": 10}
        cases = [("owa_top_customers", "top_customers", {}, ({},)),
                 ("owa_top_customers", "top_customers", everything, (everything,)),
                 ("owa_schema", "schema", {}, (None,)), ("owa_schema", "schema", {"table": "User"}, ("User",)),
                 ("owa_query", "query", {"sql": "SELECT 1"}, ("SELECT 1",)),
                 ("owa_customer", "customer", {"name": "Jane"}, ({"name": "Jane"},)),
                 ("owa_order_detail", "order_detail", {"order": 12}, ({"order": 12},)),
                 ("owa_recent_quotes", "recent_quotes", {"limit": 5, "state": 1}, ({"limit": 5, "state": 1},))]
        for action, function, params, given in cases:
            for answer, is_error in (("the answer", False), (owa_read.OwaReadError("the reason"), True)):
                with self.subTest(action, params=params, is_error=is_error):
                    seen = []

                    def fake(*args):
                        seen.append(args)
                        if is_error:
                            raise answer
                        return answer
                    with unittest.mock.patch.object(owa_read, function, fake):
                        r = self.call("read", {"action": action, "params": params})
                    self.assertEqual((r["isError"], r["content"][0]["text"]), (is_error, str(answer)))
                    self.assertEqual(seen, [given])

    def test_owa_orders_relays_answer_and_errors(self):
        import open_order
        seen = []
        cases = [("Print Ready: no orders.", {"column": "print ready"}, False),
                 ("Every column.", {}, False),
                 (open_order.OrderError("column must be one of Needs Review, not 'x'."), {"column": "x"}, True)]
        for answer, params, is_error in cases:
            with self.subTest(params):
                def fake(column=None):
                    seen.append(column)
                    if isinstance(answer, Exception):
                        raise answer
                    return answer
                with unittest.mock.patch.object(open_order, "orders_by_column", fake):
                    r = self.call("read", {"action": "owa_orders", "params": params})
                self.assertEqual((r["isError"], r["content"][0]["text"]), (is_error, str(answer)))
        self.assertEqual(seen, ["print ready", None, "x"])
        r = self.call("act", {"action": "owa_orders", "params": {}})
        self.assertEqual((r["isError"], r["content"][0]["text"]),
                         (True, "owa_orders is an action of the read tool, not act"))
        self.assertEqual(len(seen), 3)

    def discount(self, params, *answers, env_prod='AGENT_API_TOKEN="tok-123"\n'):
        """(reply, sent) for owa_order_discount against a fake app answering (status, body) in turn; no network."""
        sent, queue = [], list(answers)

        def fake(req, timeout=None):
            sent.append((req.full_url, dict(req.header_items()), json.loads(req.data)))
            answer = queue.pop(0)
            if isinstance(answer, Exception):
                raise answer
            status, body = answer
            raw = io.BytesIO(json.dumps(None if isinstance(body, Exception) else body).encode())
            if isinstance(body, Exception):  # the status arrives, then the body breaks off
                raw.read = unittest.mock.Mock(side_effect=body)
            if status >= 400:
                raise urllib.error.HTTPError(req.full_url, status, "refused", {}, raw)
            raw.status = status
            return raw

        with tempfile.TemporaryDirectory() as owa:
            if env_prod is not None:
                (Path(owa) / ".env.prod").write_text(env_prod)
            self.env(SCRUM_OWA_DIR=owa, SCRUM_OWA_URL="http://owa.test")
            with unittest.mock.patch.object(mcp_bridge.urllib.request, "urlopen", fake):
                result = mcp_bridge._call_tool("act", {"action": "owa_order_discount", "params": params})
        text = result["content"][0]["text"]
        return (result["isError"], text if result["isError"] else relayed(text)), sent

    DISCOUNT = {"orderId": 560, "nickname": "Spring tees", "customerName": "Cara Customer", "stateTitle": "Print Ready",
                "field": "discountMistake", "note": "2 holes", "discountBefore": 0, "discountAfter": 30,
                "totalBefore": 2925.5, "totalAfter": 2895.5, "balanceBefore": 1075, "balanceAfter": 1045,
                "applied": False, "replayed": False}
    ASK = {"order": "560", "amount": 30, "reason": "2 holes"}
    CONFIRM = {"totalBefore": 2925.5, "totalAfter": 2895.5}

    def test_owa_order_discount_previews_without_confirm(self):
        (error, text), sent = self.discount(self.ASK, (200, self.DISCOUNT))
        self.assertFalse(error, text)
        for words in ("PREVIEW, nothing saved", "Order 560, Spring tees (Print Ready)", "Cara Customer", "Note: 2 holes",
                      "$0.00 -> $30.00", "$2,925.50 -> $2,895.50", "$1,075.00 -> $1,045.00", "spoken yes",
                      'confirm={"totalBefore": 2925.5, "totalAfter": 2895.5}'):
            self.assertIn(words, text)
        self.assertNotIn("tok-123", text)
        (url, headers, body), = sent
        self.assertEqual(url, "http://owa.test/api/orders/agent/discount")
        self.assertEqual(headers["Authorization"], "Bearer tok-123")
        self.assertTrue(1 <= len(headers["Idempotency-key"]) <= 200)
        self.assertEqual(body, {"orderId": 560, "amount": 30.0, "reason": "2 holes"})

    def test_owa_order_discount_applies_with_confirm(self):
        saved = {**self.DISCOUNT, "applied": True, "version": 4, "undoVersion": 3}
        (error, text), sent = self.discount({**self.ASK, "confirm": self.CONFIRM}, (200, saved))
        self.assertFalse(error, text)
        self.assertIn("SAVED. Nothing was sent to the customer.", text)
        self.assertIn("restore version 3", text)
        self.assertEqual(sent[0][2]["confirm"], self.CONFIRM)

    def test_owa_order_discount_409_reads_the_changed_numbers_and_asks_again(self):
        changed = {**self.DISCOUNT, "totalBefore": 3000, "totalAfter": 2970}
        (error, text), sent = self.discount(
            {**self.ASK, "confirm": self.CONFIRM},
            (409, {"error": "The order changed", "totalBefore": 3000, "totalAfter": 2970}), (200, changed))
        self.assertFalse(error, text)
        self.assertIn("NOT saved: the numbers changed", text)
        self.assertIn('confirm={"totalBefore": 3000, "totalAfter": 2970}', text)
        self.assertEqual(["confirm" in body for _, _, body in sent], [True, False])

    def test_owa_order_discount_refusals(self):
        (error, text), _ = self.discount(self.ASK, (409, {"error": "Order 560 is Completed"}))
        self.assertEqual((error, text), (True, "Order 560 is Completed"))
        for params in ({"order": 560, "amount": 30}, {**self.ASK, "amount": -1}, {**self.ASK, "confirm": "yes"}):
            (error, text), sent = self.discount(params)
            self.assertTrue(error, params)
            self.assertEqual(sent, [], params)

    def test_owa_order_discount_without_a_token_sends_nothing(self):
        for env_prod in ("OTHER=1\n", None):  # None: no .env.prod file at all
            (error, text), sent = self.discount(self.ASK, env_prod=env_prod)
            self.assertTrue(error)
            self.assertIn("AGENT_API_TOKEN is not set", text)
            self.assertEqual(sent, [])

    def test_owa_order_discount_no_answer_says_whether_it_may_have_saved(self):
        for params, words in ((self.ASK, "Nothing was saved"),
                              ({**self.ASK, "confirm": self.CONFIRM}, "It may or may not have saved")):
            (error, text), _ = self.discount(params, urllib.error.URLError("down"))
            self.assertTrue(error, text)
            self.assertIn("One With Arts didn't answer (URLError). " + words, text)

    UNSURE = "It may or may not have saved: run it again without confirm and read the discount back."

    def test_owa_order_discount_server_error_after_confirm_may_have_saved(self):
        for status in (500, 504):
            (error, text), _ = self.discount({**self.ASK, "confirm": self.CONFIRM}, (status, {"error": "Reward sync failed"}))
            self.assertEqual((error, text), (True, f"One With Arts returned {status}: Reward sync failed. {self.UNSURE}"))
            (error, text), _ = self.discount(self.ASK, (status, {"error": "Reward sync failed"}))
            self.assertEqual((error, text), (True, f"One With Arts returned {status}: Reward sync failed. Nothing was saved."))

    def test_owa_order_discount_200_with_no_order_is_never_a_preview(self):
        for body in ("<html>", {}):
            (error, text), _ = self.discount({**self.ASK, "confirm": self.CONFIRM}, (200, body))
            self.assertEqual((error, text), (True, f"One With Arts returned 200 with no order in it. {self.UNSURE}"))
            (error, text), _ = self.discount(self.ASK, (200, body))
            self.assertEqual((error, text), (True, "One With Arts returned 200 with no order in it. Nothing was saved."))

    def test_owa_order_discount_reply_that_breaks_off_may_have_saved(self):
        for status in (200, 500):
            for params, words in ((self.ASK, "Nothing was saved."), ({**self.ASK, "confirm": self.CONFIRM}, self.UNSURE)):
                (error, text), _ = self.discount(params, (status, http.client.IncompleteRead(b"")))
                self.assertEqual((error, text), (True, f"One With Arts didn't answer (IncompleteRead). {words}"))

    def test_owa_order_discount_invalid_request_says_what_to_change(self):
        details = {"formErrors": ["Body is odd"], "fieldErrors": {"reason": ["reason takes at most 500 characters"],
                                                                  "amount": ["amount takes at most 2 decimals"]}}
        (error, text), _ = self.discount(self.ASK, (400, {"error": "Invalid discount request", "details": details}))
        self.assertEqual((error, text), (True, "Invalid discount request: Body is odd; reason takes at most 500 characters; "
                                               "amount takes at most 2 decimals"))

    def test_owa_order_discount_409_with_totals_on_a_preview_is_the_apps_refusal(self):
        (error, text), sent = self.discount(self.ASK, (409, {"error": "The order changed", "totalBefore": 3000, "totalAfter": 2970}))
        self.assertEqual((error, text, len(sent)), (True, "The order changed", 1))

    def test_owa_order_discount_replay_says_nothing_changed(self):
        (error, text), _ = self.discount({**self.ASK, "confirm": self.CONFIRM}, (200, {**self.DISCOUNT, "replayed": True}))
        self.assertFalse(error, text)
        self.assertIn("Already saved before, nothing changed now.", text)
        self.assertNotIn("PREVIEW", text)

    def test_owa_order_discount_refuses_an_amount_that_is_not_dollars(self):
        for amount in (True, "thirty", float("inf")):
            (error, text), sent = self.discount({**self.ASK, "amount": amount})
            self.assertTrue(error, amount)
            self.assertEqual(sent, [], amount)

    def test_owa_order_discount_409_without_totals_after_confirm_is_the_apps_refusal(self):
        (error, text), sent = self.discount({**self.ASK, "confirm": self.CONFIRM}, (409, {"error": "Order 560 is Completed"}))
        self.assertEqual((error, text, len(sent)), (True, "Order 560 is Completed", 1))

    def test_owa_order_discount_reply_that_is_not_an_object_is_an_error(self):
        (error, text), _ = self.discount(self.ASK, (502, "Bad gateway"))
        self.assertEqual((error, text), (True, "One With Arts returned 502. Nothing was saved."))

    def test_launchagent_runs_interactive(self):
        # An Interactive agent keeps the bridge (and the label renderer it starts) off macOS's background CPU cap.
        import plistlib
        import shutil
        home = Path(tempfile.mkdtemp(prefix="bridge-home-"))
        self.addCleanup(shutil.rmtree, home, True)
        with unittest.mock.patch.object(mcp_bridge.Path, "home", return_value=home), \
                unittest.mock.patch.object(mcp_bridge.subprocess, "run"), \
                unittest.mock.patch("builtins.print"):
            mcp_bridge.install_launchagent(8787)
        plist = plistlib.loads((home / "Library" / "LaunchAgents" / "com.trevskills.scrum-mcp.plist").read_bytes())
        self.assertEqual(plist["ProcessType"], "Interactive")
        self.assertEqual((plist["RunAtLoad"], plist["KeepAlive"], plist["ProgramArguments"][-2:]), (True, True, ["--port", "8787"]))

    def test_sonos_missing_soco_is_a_tool_error(self):
        with unittest.mock.patch.dict(sys.modules, {"soco": None}):
            for n, a in [("sonos_rooms", {}), ("sonos_play", {"room": "a", "kind": "favorite", "name": "b"}),
                         ("sonos_pause", {"room": "a"}), ("sonos_resume", {"room": "a"}), ("sonos_next", {"room": "a"}),
                         ("sonos_volume", {"room": "a", "level": 5}), ("sonos_shuffle", {"room": "a", "on": True}),
                         ("sonos_play", {"room": "a", "kind": "playlist", "name": "b", "shuffle": True})]:
                r = self.call(n, a)
                self.assertTrue(r["isError"], n)
                self.assertIn("python3 -m pip install --user soco", r["content"][0]["text"])
        self.assertFalse(self.call("scrum_projects")["isError"])

    def test_spotify_tool_annotations(self):
        ann = {n: t["annotations"] for n, t in by_action(self.post({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})[1]["result"]["tools"]).items()}
        for n in ("spotify_devices", "spotify_now_playing"):
            self.assertTrue(ann[n]["readOnlyHint"], n)
        for n in ("spotify_play", "spotify_transfer", "spotify_pause", "spotify_resume", "spotify_next",
                  "spotify_previous", "spotify_volume", "spotify_save_current"):
            self.assertFalse(ann[n]["readOnlyHint"], n)
            self.assertFalse(ann[n]["destructiveHint"], n)
        self.assertIn("spotify_play", mcp_bridge.__doc__)
        init = self.post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})[1]["result"]["instructions"]
        self.assertIn("spotify_play", init)

    def test_shuffle_actions_listed_as_writes(self):
        tools = by_action(self.post({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})[1]["result"]["tools"])
        for n, required in (("sonos_shuffle", ["room", "on"]), ("spotify_shuffle", ["on"])):
            self.assertIs(tools[n]["annotations"]["readOnlyHint"], False, n)
            self.assertIs(tools[n]["annotations"]["destructiveHint"], False, n)
            self.assertEqual(tools[n]["inputSchema"]["properties"]["on"]["type"], "boolean", n)
            self.assertEqual(tools[n]["inputSchema"]["required"], required, n)
        for n in ("sonos_play", "spotify_play"):
            self.assertEqual(tools[n]["inputSchema"]["properties"]["shuffle"]["type"], "boolean", n)
            self.assertNotIn("shuffle", tools[n]["inputSchema"]["required"], n)
        init = self.post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})[1]["result"]["instructions"]
        for text in (mcp_bridge.__doc__, init):
            for phrase in ("sonos_shuffle", "spotify_shuffle", "named Spotify playlist plays with spotify_play, kind playlist"):
                self.assertIn(phrase, text)
        import sonos
        import spotify
        got = unittest.mock.Mock(return_value="ok")
        for module, fn, action, params, want in (
                (sonos, "shuffle", "sonos_shuffle", {"room": "OWA", "on": "true"}, unittest.mock.call("OWA", True)),
                (spotify, "shuffle", "spotify_shuffle", {"on": False, "device": "OWA"}, unittest.mock.call(False, "OWA")),
                (sonos, "play", "sonos_play", {"room": "OWA", "kind": "playlist", "name": "m", "shuffle": "false"},
                 unittest.mock.call("OWA", "playlist", "m", False)),
                (spotify, "play", "spotify_play", {"query": "beam me up", "kind": "playlist", "shuffle": True},
                 unittest.mock.call("beam me up", "playlist", None, True))):
            with self.subTest(action=action), unittest.mock.patch.object(module, fn, got):
                self.assertFalse(self.call("act", {"action": action, "params": params})["isError"])
                self.assertEqual(repr(got.call_args), repr(want))
        got.reset_mock()
        with unittest.mock.patch.object(sonos, "shuffle", got), unittest.mock.patch.object(spotify, "shuffle", got):
            for action, params in (("sonos_shuffle", {"room": "OWA", "on": "maybe"}), ("spotify_shuffle", {"on": 2})):
                r = self.call("act", {"action": action, "params": params})
                self.assertEqual((r["isError"], r["content"][0]["text"]), (True, "on must be true or false"), action)
        got.assert_not_called()

    def test_spotify_missing_config_is_a_tool_error(self):
        with tempfile.TemporaryDirectory() as d, unittest.mock.patch.dict(os.environ, {
                "SPOTIFY_ENV_FILE": d + "/none.env", "SPOTIFY_TOKEN_FILE": d + "/none.json"}):
            calls = [("spotify_devices", {}), ("spotify_play", {"query": "x"}), ("spotify_transfer", {"device": "a"}),
                     ("spotify_pause", {}), ("spotify_resume", {}), ("spotify_next", {}), ("spotify_previous", {}),
                     ("spotify_volume", {"level": 5}), ("spotify_now_playing", {}), ("spotify_save_current", {}),
                     ("spotify_shuffle", {"on": True}), ("spotify_play", {"query": "x", "kind": "playlist", "shuffle": False})]
            for n, a in calls:
                r = self.call(n, a)
                self.assertTrue(r["isError"], n)
                self.assertIn("none.env", r["content"][0]["text"], n)
            Path(d, "ok.env").write_text("SPOTIFY_CLIENT_ID=a\nSPOTIFY_CLIENT_SECRET=b\n")
            os.environ["SPOTIFY_ENV_FILE"] = d + "/ok.env"
            for n, a in calls:
                r = self.call(n, a)
                self.assertTrue(r["isError"], n)
                self.assertIn("python3 skills/trevskills-scrum/spotify.py login", r["content"][0]["text"], n)
        self.assertFalse(self.call("scrum_projects")["isError"])

    def test_unknown_method(self):
        r = self.post({"jsonrpc": "2.0", "id": 3, "method": "nope"})[1]
        self.assertEqual(r["error"]["code"], -32601)

    def test_waiting_lists_needs_human_with_options(self):
        out = json.loads(self.call("scrum_waiting", {"project": "vanguard"})["content"][0]["text"])
        self.assertEqual([j["id"] for j in out], ["101"])
        self.assertEqual(out[0]["question"], "Which auth?")
        self.assertEqual(out[0]["options"], [{"key": "a", "label": "Approve"}, {"key": "b", "label": "Rework"}])

    def test_waiting_answers_from_the_boards_that_replied_and_names_the_slow_one(self):
        FakeDashboard.hang.clear()
        self.addCleanup(FakeDashboard.hang.set)
        with unittest.mock.patch.object(mcp_bridge, "project_names", return_value=["slow", "vanguard"]):
            out, _ = self.until_answered("BOARDS_WAIT", 1,
                                         lambda: json.loads(self.call("scrum_waiting")["content"][0]["text"]),
                                         lambda out: out["found"])
        self.assertEqual([j["id"] for j in out["found"]], ["101"])
        self.assertEqual(out["not answered"], ["slow did not answer in time, ask again"])

    def test_waiting_one_failed_board_is_a_tool_error_not_a_timeout(self):
        res = self.call("scrum_waiting", {"project": "nope"})
        self.assertTrue(res["isError"])
        self.assertNotIn("did not answer", res["content"][0]["text"])

    def test_board_hides_done_and_quotes_slash_names(self):
        out = json.loads(self.call("scrum_board", {"project": "owner/repo"})["content"][0]["text"])
        self.assertEqual([j["id"] for j in out], ["101", "102"])
        self.assertEqual(FakeDashboard.seen[-1][1], "/p/owner%2Frepo/board.json")

    def test_answer_forwards_like_a_click(self):
        r = self.call("scrum_answer", {"project": "vanguard", "job_id": "101", "key": "b", "note": "use magic links"})
        self.assertFalse(r["isError"])
        method, path, headers, body = FakeDashboard.seen[-1]
        self.assertEqual((method, path), ("POST", "/api/p/vanguard/jobs/101/answer"))
        self.assertEqual(body, {"key": "b", "manual": True, "note": "use magic links"})
        self.assertEqual(headers["Host"], "localhost:8765")
        self.assertIn("application/json", headers["Content-Type"])
        self.assertNotIn("Origin", headers)

    def test_dashboard_refusal_is_a_tool_error(self):
        r = self.call("scrum_job_action", {"project": "vanguard", "job_id": "102", "action": "approve"})
        self.assertTrue(r["isError"])
        self.assertIn("isn't waiting", r["content"][0]["text"])

    def test_rework_needs_feedback_and_bad_action_refused(self):
        self.assertTrue(self.call("scrum_job_action", {"project": "vanguard", "job_id": "101", "action": "rework"})["isError"])
        self.assertTrue(self.call("scrum_job_action", {"project": "vanguard", "job_id": "101", "action": "delete"})["isError"])
        self.assertEqual(FakeDashboard.seen, [])

    def test_abort_needs_human_job(self):
        FakeDashboard.seen.clear()
        r = self.call("scrum_job_action", {"project": "vanguard", "job_id": "101", "action": "abort"})
        self.assertFalse(r["isError"])
        post = [x for x in FakeDashboard.seen if x[0] == "POST"]
        self.assertEqual([(x[1], x[3]) for x in post], [("/api/p/vanguard/jobs/101/abort", {"manual": True})])
        self.assertIn("ok", r["content"][0]["text"])

    def test_abort_refused_unless_parked_or_paused(self):
        board = {"jobs": [{"id": "201", "stage": "build", "paused": True}, {"id": "202", "stage": "build"},
                          {"id": "203", "stage": "done"}]}
        with unittest.mock.patch.object(mcp_bridge, "board_of", return_value=board):
            FakeDashboard.seen.clear()
            self.assertFalse(self.call("scrum_job_action", {"project": "vanguard", "job_id": "201", "action": "abort"})["isError"])
            self.assertEqual([x[1] for x in FakeDashboard.seen], ["/api/p/vanguard/jobs/201/abort"])
            FakeDashboard.seen.clear()
            for jid in ("202", "203", "999"):
                self.assertTrue(self.call("scrum_job_action", {"project": "vanguard", "job_id": jid, "action": "abort"})["isError"])
            self.assertEqual(FakeDashboard.seen, [])

    def test_backlog_edit_returns_only_the_edited_item(self):
        """Job 3277: the dashboard answers an edit with the whole backlog; only the edited item goes back."""
        others = [{"id": f"o{i:03d}", "text": "zebra " * 300, "points": 2, "done": False} for i in range(40)]
        FakeDashboard.add_reply = others + [{"id": "x1", "text": "new words", "points": 3, "done": False, "needs": []},
                                            {"id": "x2", "text": "no estimate", "done": False}]
        self.addCleanup(setattr, FakeDashboard, "add_reply", None)

        def edit(item_id):
            r = self.call("scrum_backlog_edit", {"project": "vanguard", "id": item_id, "text": "new words"})
            self.assertFalse(r["isError"], r)
            return r["content"][0]["text"]
        raw = unstamped(edit("x1"))
        self.assertLess(len(raw), 2000)
        self.assertNotIn("zebra", raw)
        self.assertEqual(json.loads(raw), {"edited": True, "id": "x1", "text": "new words", "points": 3, "say": "Done."})
        self.assertEqual(json.loads(unstamped(edit("x2"))),
                         {"edited": True, "id": "x2", "text": "no estimate", "points": None, "say": "Done."})
        self.assertEqual(json.loads(unstamped(edit("gone"))), {"edited": True, "id": "gone", "say": "Done."})

    def test_backlog_edit_forwards_by_id(self):
        FakeDashboard.seen.clear()
        self.assertFalse(self.call("scrum_backlog_edit", {"project": "vanguard", "id": "x1", "text": "new words"})["isError"])
        self.assertFalse(self.call("scrum_backlog_edit", {"project": "vanguard", "id": "x1", "text": "t", "points": 3})["isError"])
        self.assertEqual([x[3] for x in FakeDashboard.seen],
                         [{"op": "edit", "id": "x1", "text": "new words"}, {"op": "edit", "id": "x1", "text": "t", "points": 3}])
        r = self.call("scrum_backlog_edit", {"project": "vanguard", "id": "x1", "text": "t"})
        self.assertEqual(json.loads(unstamped(r["content"][0]["text"])), {"ok": True, "say": "Done."})  # a reply that is not a list passes through
        FakeDashboard.seen.clear()
        for args in ({"id": "x1", "text": "  "}, {"text": "t"}, {"id": "", "text": "t"}):
            self.assertTrue(self.call("scrum_backlog_edit", {"project": "vanguard", **args})["isError"])
        self.assertEqual(FakeDashboard.seen, [])

    def notes_folder(self):
        folder = Path(tempfile.mkdtemp(dir=self.tmp.name)) / "notes"
        patch = unittest.mock.patch.dict(os.environ, {"SCRUM_NOTES_DIR": str(folder)})
        patch.start()
        self.addCleanup(patch.stop)
        FakeDashboard.seen.clear()
        return folder

    def take(self, **args):
        r = self.call("take_note", args)
        return r["isError"], (r["content"][0]["text"] if r["isError"] else relayed(r["content"][0]["text"]))

    def test_take_note_queues_and_creates_no_job(self):
        folder = self.notes_folder()
        self.assertEqual(self.take(text="Red ink takes 2 passes, $22.50 a tub " + "x" * 500), (False, "queued"))
        self.assertEqual(self.take(text="Blue ink too", save=True), (False, "queued, and saving now"))
        rows = [json.loads(ln) for ln in (folder / "queue.jsonl").read_text().splitlines()]
        self.assertEqual([r["text"] for r in rows], ["Red ink takes 2 passes, $22.50 a tub " + "x" * 500, "Blue ink too"])
        self.assertEqual({r["source"] for r in rows}, {"phone"})
        self.assertEqual(self.take(text="blue ink TOO"), (False, "already queued"))
        self.assertTrue((folder / "save-request").exists())
        self.assertEqual(FakeDashboard.seen, [])  # no board job, no backlog item

    def test_take_note_empty_refused(self):
        folder = self.notes_folder()
        for args in ({}, {"text": ""}, {"text": " \n "}, {"text": "", "save": False}, {"text": ["x"]}, {"text": ["x"], "save": True},
                     {"text": "x", "save": "yes"}):
            with self.subTest(args):
                self.assertTrue(self.take(**args)[0])
        self.assertFalse(folder.exists())

    def test_take_note_refuses_a_secret(self):
        folder = self.notes_folder()
        error, said = self.take(text="the wifi password: hunter22", save=True)
        self.assertTrue(error)
        self.assertNotIn("hunter22", said)
        self.assertFalse(folder.exists())
        self.assertEqual(self.take(text="The key colour is black, 2 screens"), (False, "queued"))

    def test_take_note_save_only(self):
        folder = self.notes_folder()
        self.assertEqual(self.take(save=True), (False, "saving what is queued now"))
        self.assertFalse((folder / "queue.jsonl").exists())
        self.assertTrue((folder / "save-request").exists())

    def test_take_note_asks_the_oldest_question(self):
        import note_contradiction
        folder = self.notes_folder()
        for new in ("Blue ink: 2 passes", "Red ink: 3 passes"):
            note_contradiction.queue_question(folder / "questions.json", "old", new, f"Is it {new}?")
        for args, first in (({"text": "Order more tape"}, "queued"), ({"save": True}, "saving what is queued now")):
            self.assertEqual(self.take(**args), (False, first + "\nAsk Trevor: Is it Blue ink: 2 passes?"))
        (folder / "questions.json").write_text("{")  # a question that can't be read never loses the note
        self.assertEqual(self.take(text="Order more film"), (False, "queued"))

    def test_take_note_schema_and_instructions(self):
        handler, about, params, required, hint = mcp_bridge.TOOLS["take_note"]
        self.assertEqual(({k: v["type"] for k, v in params.items()}, required, hint),
                         ({"text": "string", "save": "boolean"}, [], mcp_bridge.RW))
        self.assertIn("never a password or key", about)
        self.assertIn("already answered in this chat", about)
        self.assertIn("take_note", mcp_bridge.TOOL_HINTS)

    def test_rules_file_has_27_unique_rules_under_150_lines(self):
        """Job 3156: the 27 rules Trevor approved on 2026-12-22, one a line under their six headings."""
        lines = PHONE_RULES_FILE.read_text().splitlines()
        self.assertLess(len(lines), 150)
        rules = [ln for ln in lines if re.match(r"\d+\. ", ln)]
        self.assertEqual([ln.split(". ", 1)[0] for ln in rules], [str(n) for n in range(1, 29)])
        self.assertEqual(len({ln.split(". ", 1)[1] for ln in rules}), 28)
        found = []
        for ln in lines:
            if ln.startswith("## "):
                found.append([ln, 0])
            elif re.match(r"\d+\. ", ln):
                found[-1][1] += 1
        self.assertEqual(found, [["## Your job", 3], ["## Messages", 5], ["## The truth", 3], ["## While he prints", 6],
                                 ["## Notes, timers, where we left off", 4], ["## Deciding", 7], ["## Newer than the 27", 0]])
        for n, phrase in enumerate((
                '"You\'re my communication to Scrum. And Scrum handles things."',
                'never a second.',
                '"OWA now", "in OWA asap", "OWA and Billmeez".',
                'before you read him any.',
                'every point he asked for.',
                'A yes to the idea is not one.',
                'One yes, one send.',
                'only when he asks for that one by email.',
                'before checking the actions.',
                'tell him if it has not started.',
                'One log, never a new job.',
                'about his job first in one short sentence.',
                'save it beside the real one.',
                'Hold them till he asks.',
                'then one text.',
                'not a new ask.',
                'stay quiet till he speaks.',
                'never one per note.',
                'or a count the order has.',
                'never to resend.',
                '"where did we leave off" from it.',
                'not to something else.',
                '"High, just not next" is not low.',
                'add it right"',
                'found no job.',
                'through Message Helper.',
                'pass its test.'), 1):
            self.assertTrue(rules[n - 1].endswith(phrase), rules[n - 1])
        self.assertNotRegex("\n".join(rules), r"\b(code|new)$|<|&\w+;")  # no chip or markup left from the page

    def test_rules_file_holds_the_seven_voice_corrections(self):
        """Job 3234: each correction of 12-23 and 24 sits inside the rule it belongs to."""
        rules = dict(ln.split(". ", 1) for ln in PHONE_RULES_FILE.read_text().splitlines() if re.match(r"\d+\. ", ln))
        for number, words in (("4", "Message Helper drafts from his words as said, before you read him any"),
                              ("13", "Before a time estimate, read run notes and piece counts (all in that ink, provided too)"),
                              ("13", "use real times, save it beside the real one"),
                              ("19", "3 passes is hit, flood, hit, flood, hit; read strokes back once, in his order"),
                              ("19", "Any words that he started or moved on start the next timer"),
                              ("19", "never ask a set phrase, a start he gave or a count the order has"),
                              ("11", "or him repeating himself"),
                              ("11", "log it at once with the rule that would have stopped it"),
                              ("9", "Never say can't before checking the actions"),
                              ("17", "\"Turn the music on\" is sonos_resume in room OWA"),
                              ("12", "Know the Print Ready jobs, match an odd name to them first, and answer about his job first"),
                              ("10", "His print today goes first unasked; tell him if it has not started")):
            self.assertIn(words, rules[number], number)

    def edit_world(self, kind, git="none"):
        """One registered edit board; Jev's kind pick is stubbed."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        repo = Path(tmp.name)
        (repo / "scrum").mkdir()
        (repo / "scrum" / "project.md").write_text(f"- Git: {git}\n")
        pick = unittest.mock.Mock(side_effect=kind if isinstance(kind, Exception) else None, return_value=(kind, {}))
        for patch in (unittest.mock.patch.object(board, "projects", return_value={"vanguard": repo}),
                      unittest.mock.patch.object(jev, "choice", pick)):
            patch.start()
            self.addCleanup(patch.stop)
        return pick

    def filed(self, text):
        self.assertFalse(self.call("scrum_add", {"project": "vanguard", "text": text, "force": True})["isError"])
        return FakeDashboard.seen[-1][3]["text"]

    def test_add_to_edit_board_writes_the_kind_line(self):
        self.edit_world("edit-vector")
        text = self.filed("new back print for the surf shop")
        self.assertEqual(text, "Kind: edit-vector new back print for the surf shop" + TAG)
        self.assertEqual(board.edit_kind(board.feature_text(text)), "edit-vector")

    def test_add_without_a_picked_kind_has_no_kind_line(self):
        for n, answer in enumerate(("none", jev.JevError("down"))):
            with self.subTest(answer=answer):
                self.edit_world(answer)
                self.assertEqual(self.filed(f"do the zebra thing {n}"), f"do the zebra thing {n}" + TAG)

    def test_add_keeps_a_kind_the_chat_wrote_and_skips_git_boards(self):
        for git, text in (("none", "Kind: edit-photo make a back photo"), ("yes", "add a csv export of the order list")):
            with self.subTest(git=git):
                pick = self.edit_world("edit-vector", git)
                self.assertEqual(self.filed(text), text + TAG)
                pick.assert_not_called()

    def test_routed_note_on_an_edit_board_is_kind_knowledge(self):
        pick = self.edit_world("edit-vector")
        ask = "add a line to docs/a.md saying X"
        head = "Kind: knowledge Lane: simple \u2014 knowledge save. "
        text = self.filed(ask)
        self.assertEqual(text, head + ask + TAG)
        pick.assert_not_called()
        self.assertTrue(board.KNOWLEDGE_ITEM_RE.match(text))
        self.assertIn("\nLane: simple \u2014 knowledge save.", board.feature_text(text))
        listing = [{"text": text, "done": False, "id": "n7"}]
        job = {"id": "7-x", "title": board.short_title(text), "stage": "building"}
        with unittest.mock.patch.object(mcp_bridge, "call_dashboard", return_value=(200, listing)), \
                unittest.mock.patch.object(mcp_bridge, "jobs_of", return_value=[job]):
            self.assertEqual(mcp_bridge.open_note_item("vanguard")["id"], "n7")
            self.assertEqual([d["kind"] for d in mcp_bridge.open_work("vanguard", ask)], ["job", "backlog"])

    def test_merge_gives_an_older_open_note_the_knowledge_kind(self):
        self.edit_world("edit-vector")
        item = {"id": "n7", "text": "Lane: simple \u2014 knowledge save. A."}
        with unittest.mock.patch.object(mcp_bridge, "open_note_item", return_value=item):
            self.call("scrum_add", {"project": "vanguard", "text": "add a line to docs/b.md saying B", "urgency": "later"})
        self.assertEqual(FakeDashboard.seen[-1][3]["text"],
                         "Kind: knowledge Lane: simple \u2014 knowledge save. A. Also: add a line to docs/b.md saying B" + TAG)

    def test_open_work_finds_a_cut_title_that_leads_with_a_kind(self):
        ask = "new back print for the surf shop with the old lighthouse, the two boards and the summer dates under it"
        job = {"id": "8-y", "title": board.short_title(f"Kind: edit-vector {ask}"), "stage": "building"}
        with unittest.mock.patch.object(mcp_bridge, "call_dashboard", return_value=(200, [])), \
                unittest.mock.patch.object(mcp_bridge, "jobs_of", return_value=[job]):
            self.assertEqual([d["id"] for d in mcp_bridge.open_work("vanguard", ask)], ["8-y"])

    def test_the_phone_tag_is_left_out_of_duplicate_matching(self):
        item = {"id": "n3", "text": "print the tags" + TAG, "done": False}
        job = {"id": "9-z", "title": "print the tags [FROM PHONE: no access to home rules/MD\u2026", "stage": "building"}
        other = {"id": "10-w", "title": "labels", "stage": "building"}
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        repo = Path(tmp.name)
        (repo / "scrum" / "jobs" / "10-w").mkdir(parents=True)
        (repo / "scrum" / "jobs" / "10-w" / "feature.md").write_text("print the labels" + TAG + "\n")
        with unittest.mock.patch.object(board, "projects", return_value={"vanguard": repo}), \
                unittest.mock.patch.object(mcp_bridge, "call_dashboard", return_value=(200, [item])), \
                unittest.mock.patch.object(mcp_bridge, "jobs_of", return_value=[job, other]):
            for query in ("fix the MD files", "update the rules files", "phone home screen"):
                with self.subTest(query=query):
                    self.assertEqual(mcp_bridge.open_work("vanguard", query), [])
            self.assertEqual([d["id"] for d in mcp_bridge.open_work("vanguard", "print the tags")], ["9-z", "n3"])
        self.assertFalse(mcp_bridge.matches("phone chat", "order the labels (via phone chat)"))  # the older mark

    def test_a_tagged_item_does_not_swallow_an_unrelated_add(self):
        listing = [{"id": "n3", "text": "print the tags" + TAG, "done": False}]
        real = mcp_bridge.call_dashboard

        def fake(method, path, body=None, timeout=30):
            return (200, listing) if method == "GET" and path.endswith("/backlog") else real(method, path, body)

        with unittest.mock.patch.object(mcp_bridge, "call_dashboard", side_effect=fake):
            self.assertFalse(self.call("scrum_add", {"project": "vanguard", "text": "fix the MD files"})["isError"])
            self.assertEqual(FakeDashboard.seen[-1][3]["op"], "add")
            found = self.call("scrum_find", {"project": "vanguard", "query": "update the rules files"})["content"][0]["text"]
            self.assertEqual(found, "No open job or backlog item matches.")

    def test_merge_into_an_open_item_on_an_edit_board_gives_it_a_kind(self):
        ask = "new back print for the surf shop"
        for n, (old, saved) in enumerate((
                ("surf shop back print", "Kind: edit-vector surf shop back print"),
                ("Kind: edit-photo surf shop back print", "Kind: edit-photo surf shop back print"),
                ("Lane: task. surf shop back print", "Lane: task. surf shop back print"),
                ("Lane: simple \u2014 knowledge save. surf shop back print",
                 "Kind: knowledge Lane: simple \u2014 knowledge save. surf shop back print"))):
            with self.subTest(old=old):
                self.edit_world("edit-vector")
                self.forget_adds()
                found = [{"kind": "backlog", "id": "n3", "text": old}]
                with unittest.mock.patch.object(mcp_bridge, "open_work", return_value=found):
                    self.call("scrum_add", {"project": "vanguard", "text": ask})
                self.assertEqual(FakeDashboard.seen[-1][3], {"op": "edit", "id": "n3", "text": f"{saved} Also: {ask}" + TAG})

    def test_a_job_title_leaves_the_phone_tag_off(self):
        self.assertEqual(board.short_title("csv export" + TAG), "csv export")
        self.assertEqual(board.short_title("csv export" + TAG + " {needs #s37g}"), "csv export {needs #s37g}")

    def test_a_lane_clause_still_pins_before_the_phone_tag(self):
        for ask in ("fix the header, Lane: simple", "fix the header Lane: simple"):
            self.assertEqual(board.feature_text(ask + mcp_bridge.PHONE_TAG).splitlines()[1:], ["Lane: simple"], ask)

    def test_a_lane_qualifier_leaves_the_phone_tag_out_of_the_header_line(self):
        for ask in ("fix the header. Lane: simple \u2014 mechanical", "fix the header, Lane: simple \u2014 mechanical"):
            self.assertEqual(board.feature_text(ask + mcp_bridge.PHONE_TAG).splitlines()[1:], ["Lane: simple \u2014 mechanical"], ask)

    def test_merged_words_carry_one_tag(self):
        self.assertEqual(mcp_bridge.tagged("old (via phone chat) Also: new"), "old Also: new" + TAG)
        self.assertEqual(mcp_bridge.tagged(f"old{TAG} Also: new"), "old Also: new" + TAG)

    def test_rules_file_keeps_newer_corrections(self):
        """Job 3156: what was added to the old rules after the approval stays, one bullet each, without a number."""
        self.assertIn("Read a job's question and options to him and confirm before scrum_answer, approve or run. "
                      "A design pick with an artifact link: say only to open it, then wait.", mcp_bridge.TOOL_HINTS)
        newer = PHONE_RULES_FILE.read_text().split("\n## Newer than the 27\n", 1)[1].splitlines()
        self.assertEqual([ln[:2] for ln in newer], ["- "] * 19)
        for bullet, phrases in zip(newer, (
                ("Exception to rules 1 and 27: a discount or credit with owa_order_discount.",
                 "save only after his spoken yes to them"),
                ("When a reply says a draft is waiting, or `scrum_drafts` lists one",),
                ("When he sends a photo of a bad shirt",),
                ("remind him to wear a mask only when", "polyester = yellow with the pink filters"),
                ("that is his overall pace for the run",),
                ("claude-notes", "index.md", "ask the Mac first", "an hour old", "say you are reading the copy"),
                ("sessions_send", "only when he asks for that send aloud", "only as the reply says it",
                 "never an approval", "cannot answer a permission prompt", "sessions_watch for a chat he did not send to"),
                ("one call per note as he says it", "save true when he says save", "A later correction goes to take_note too",
                 "missing or failing", "never drop a detail"),
                ("replaces=<old job id> so the old one is paused",),
                ("without `OWA now: yes` in its text", "in the words of rule 3"),
                ("Quotes: give a total or say a quote is ready only from a quote that exists on the dashboard",
                 "say its order number", "with none, say there is no quote yet",
                 "builds the real quote unsent right away", "asks any open question after, with its link",
                 "only sending it needs his yes", "A change goes on that same quote, never a second",
                 "(Trevor 2026-12-27)"),
                ("Answer what he just asked first",),
                ("when he asks to empty the Trash", "`empty_trash`"),
                ("When a reply carries a SanMar notice, say it first", "It adds no new yes"),
                ("A text for later is `message_draft`",),
                ("run `call_status`",),
                ("Before you file an idea, ask about its few likeliest edge cases, one question at a time",
                 "put the answers in the ticket", "later today",
                 "While a timer runs or he prints, do not ask (rule 14): file it as he said it.",
                 "If he says just file it or does not answer, file it anyway.",
                 "I really always want you to try to find those edge cases"),
                (VENDOR_BULLET,),
                ("Whenever you make an artifact, say only to open it, then wait: never read out or explain the options or the page.",
                 "This beats reading a job's question and options aloud.",
                 "A design pick whose question has no artifact link: first make the artifact, every option drawn side by side under its letter, show it, then ask",
                 "Please don't explain it line by line.")), strict=True):
            for phrase in phrases:
                self.assertIn(phrase, bullet)

    def test_phone_rule_55_press_question_first(self):
        """Job 3242: a press question comes before every lookup, save and filing (rule 55 of the old numbering)."""
        rules = PHONE_RULES_FILE.read_text().splitlines()
        self.assertLess(len(rules), 150)
        rule = next((ln for ln in rules if "Answer what he just asked first" in ln), "")
        for phrase in ("A question asked while he is on press is answered first, on its own, before any other lookup, save or filing",
                       "from the press cheat sheet when it covers it"):
            self.assertIn(phrase, rule)

    def test_phone_rules_vendor_reply_needs_no_yes(self):
        """Job 3394: the vendor-reply carve-out is a bullet word for word (second to last since job 3390 added the artifact bullet); rules 6, 7 and 22 stay."""
        rules = PHONE_RULES_FILE.read_text()
        self.assertEqual(rules.rstrip("\n").splitlines()[-2], VENDOR_BULLET)
        self.assertIn("22. Sends, buys, merges, price and live data changes need his spoken yes to that exact thing, not to something else.", rules)

    def test_vendor_reply_exception_in_connector_text(self):
        """Job 3394: the hint and the message_send description name the vendor-reply exception."""
        src = Path(mcp_bridge.__file__).read_text()
        self.assertIn("Sends, buys and merges need his spoken yes; a reply to a vendor's email needs none.", src)
        self.assertIn("Send a Message Helper draft to its person, only after he said yes to the words message_draft showed; "
                      "a reply to a vendor's email needs no yes.", mcp_bridge.TOOLS["message_send"][1])

    def test_phone_rules_no_cannot_remove(self):
        text = (Path(mcp_bridge.__file__).parent / "phone-chat-rules.md").read_text()
        self.assertNotIn("cannot be removed", text)

    def test_add_and_backlog(self):
        self.assertFalse(self.call("scrum_add", {"project": "vanguard", "text": "csv export", "urgency": "next"})["isError"])
        self.assertEqual(FakeDashboard.seen[-1][3], {"op": "add", "text": "csv export [FROM PHONE: no access to home rules/MD files] (via phone chat)", "urgency": "next"})
        self.assertTrue(self.call("scrum_add", {"project": "vanguard", "text": "x", "urgency": "asap"})["isError"])
        items = json.loads(self.call("scrum_backlog", {"project": "vanguard"})["content"][0]["text"])
        self.assertEqual([i["text"] for i in items], ["a", "Vanguard dark mode toggle"])

    def test_add_task_refuses_read(self):
        """Job 3014/3157: a Gmail-reading task (for_later makes it one) comes back as a tool error naming a Claude chat; a send-only one is sent."""
        r = self.call("scrum_add", {"project": "vanguard", "text": "read my unread Gmail and summarize it", "for_later": True})
        self.assertTrue(r["isError"])
        self.assertIn("Claude chat", r["content"][0]["text"])
        r = self.call("scrum_add", {"project": "vanguard", "text": "text Nick the order is ready"})
        self.assertFalse(r["isError"])

    def test_now_add_waits_for_a_slow_direct_run(self):
        """Job 3421: a quote edit run as a direct task can take 60 s, so a Now add waits 120 s for the dashboard; a later add keeps 30 s."""
        waits = []
        real = mcp_bridge.call_dashboard

        def spy(method, path, body=None, timeout=30):
            if path.endswith("/backlog") and method == "POST":
                waits.append((body["urgency"], timeout))
            return real(method, path, body, timeout)

        with unittest.mock.patch.object(mcp_bridge, "call_dashboard", spy):
            self.forget_adds()
            self.call("scrum_add", {"project": "vanguard", "text": "swap the back art on quote 598 to /tmp/a.png", "urgency": "now"})
            self.call("scrum_add", {"project": "vanguard", "text": "csv export of the order list", "urgency": "later"})
        self.assertEqual(waits, [("now", 120), ("later", 30)])

    def test_add_lane_ignored_and_picked(self):
        """Job 3157: lane is accepted and ignored with any value; the connector picks `Lane: task.` for a one-off task
        (now) and the normal pipeline for anything else or any doubt (later)."""
        task = {"op": "add", "text": "Lane: task. check the printer ink levels" + TAG, "urgency": "now"}
        for lane in ("lilguy", "scrum", "bogus", "", 3, None):
            with self.subTest(lane=lane):
                self.forget_adds()
                r = self.call("scrum_add", {"project": "vanguard", "text": "check the printer ink levels", "lane": lane})
                self.assertFalse(r["isError"], r)
                self.assertEqual(FakeDashboard.seen[-1][3], task)
        self.forget_adds()
        self.call("scrum_add", {"project": "vanguard", "text": "check the printer ink levels", "urgency": "later"})
        self.assertEqual(FakeDashboard.seen[-1][3], {**task, "urgency": "later"})
        for lane in ("lilguy", "task", None):
            self.forget_adds()
            self.call("scrum_add", {"project": "vanguard", "text": "csv export of the order list", "lane": lane})
            self.assertEqual(FakeDashboard.seen[-1][3], {"op": "add", "text": "csv export of the order list [FROM PHONE: no access to home rules/MD files] (via phone chat)", "urgency": "later"})
        self.forget_adds()  # unsure is scrum: a task word with a change request, and a run with no skill
        for text in ("check that the quote total is right and fix it", "run the quote page again"):
            self.call("scrum_add", {"project": "vanguard", "text": text})
            self.assertEqual(FakeDashboard.seen[-1][3]["text"], f"{text} [FROM PHONE: no access to home rules/MD files] (via phone chat)")
        self.forget_adds()
        self.call("scrum_add", {"project": "vanguard", "text": "run the Spotify skill and save this playlist"})
        self.assertEqual(FakeDashboard.seen[-1][3]["text"], "Lane: task. run the Spotify skill and save this playlist" + TAG)
        self.forget_adds()
        tools = by_action(self.post({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})[1]["result"]["tools"])
        self.assertEqual(tools["scrum_add"]["inputSchema"]["properties"]["lane"]["enum"], ["lilguy", "scrum"])
        self.assertNotIn("lane", tools["scrum_add"]["inputSchema"].get("required", []))

    def test_add_description_says_no_lane(self):
        """Job 3157: the scrum_add description and the opening text tell the chat never to pass a lane. The fixed `act`
        tool text is pinned byte for byte (test_tools_list_never_changes), so it is left alone."""
        tools = by_action(self.post({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})[1]["result"]["tools"])
        self.assertIn("Never pass lane", tools["scrum_add"]["description"])
        self.assertIn("Never pass a lane to scrum_add", self.init_text())

    def test_glossary_names_every_lane_and_notes_merge(self):
        """Job 3084: initialize instructions carry a lane glossary naming every `## <name> lane` of SKILL.md; a note edit
        joins the project's open note job instead of making another."""
        init = self.post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})[1]["result"]["instructions"]
        skill = (Path(mcp_bridge.__file__).resolve().parent / "SKILL.md").read_text()
        lanes = [m.group(1).split()[0].lower() for m in re.finditer(r"^## (.+) lane$", skill, re.M)]
        for lane in [l for l in lanes if l not in ("edit", "ops")] + ["standard", "little guy"]:
            self.assertIn(lane, init.lower(), lane)
        self.assertIn("never a little guy", init)
        with unittest.mock.patch.object(mcp_bridge, "open_note_item", return_value={"id": "n7", "text": "Lane: simple \u2014 knowledge save. A."}):
            out = json.loads(self.call("scrum_add", {"project": "vanguard", "lane": "lilguy", "urgency": "later",
                                                     "text": "add a line to docs/b.md saying B"})["content"][0]["text"])
        self.assertEqual(out["id"], "n7")
        self.assertEqual(FakeDashboard.seen[-1][3]["op"], "edit")
        self.assertEqual(FakeDashboard.seen[-1][3]["text"],
                         "Lane: simple \u2014 knowledge save. A. Also: add a line to docs/b.md saying B" + TAG)

    def test_note_merge_respects_urgency(self):
        """Job 3126: a note edit merged into the open note line still starts it (now) or moves it to the top (next)."""
        item = {"id": "n7", "text": "Lane: simple \u2014 knowledge save. A."}
        posts = lambda: [s[3] for s in FakeDashboard.seen if s[0] == "POST"]
        listing = [{"text": "x", "done": True, "id": "d1"}, {"text": "y", "done": False, "id": "o1"},
                   {"text": item["text"], "done": False, "id": "n7"}]
        args = {"project": "vanguard", "lane": "lilguy", "text": "add a line to docs/b.md saying B"}
        merged = "Lane: simple \u2014 knowledge save. A. Also: add a line to docs/b.md saying B" + TAG
        real = mcp_bridge.call_dashboard

        def fake(method, path, body=None, timeout=30):
            return (200, listing) if method == "GET" and path.endswith("/backlog") else real(method, path, body)
        with unittest.mock.patch.object(mcp_bridge, "open_note_item", return_value=item), \
                unittest.mock.patch.object(mcp_bridge, "call_dashboard", fake):
            FakeDashboard.add_reply = {"id": "9", "feature": merged}
            try:
                start = len(posts())
                out = json.loads(self.call("scrum_add", {**args, "urgency": "now"})["content"][0]["text"])
            finally:
                FakeDashboard.add_reply = None
            self.assertEqual(posts()[start:], [{"op": "add", "text": merged, "urgency": "now"}, {"op": "delete", "index": 2}])
            self.assertEqual((out["started"], out["id"], out["merged"]), (True, "9", "into the open note job, started now"))
            FakeDashboard.add_reply = {"id": "10", "feature": merged, "held": "hard_stop: owa at 98%"}
            self.forget_adds()
            try:
                out = json.loads(self.call("scrum_add", {**args, "urgency": "now"})["content"][0]["text"])
            finally:
                FakeDashboard.add_reply = None
            self.assertFalse(out["started"])
            self.assertEqual(out["merged"], "into the open note job, queued, not started yet")
            self.assertIn("Queued, not started", out["say"])
            start = len(posts())
            self.forget_adds()
            out = json.loads(self.call("scrum_add", {**args, "urgency": "next"})["content"][0]["text"])
            self.assertEqual(posts()[start:], [{"op": "edit", "id": "n7", "text": merged}, {"op": "move", "index": 2, "to": 1}])
            self.assertIn("top of the backlog", out["merged"])

    def test_note_merges_do_not_overwrite_each_other(self):
        """Job 3126: two note edits sent at once both land in the open note line."""
        state = {"text": "Lane: simple \u2014 knowledge save. A."}

        def item(project):
            text = state["text"]
            time.sleep(0.05)  # the read-to-edit gap two simultaneous calls would both sit in
            return {"id": "n7", "text": text}

        def fake(method, path, body=None, timeout=30):
            if method == "POST" and body["op"] == "edit":
                state["text"] = body["text"]
            return 200, []
        with unittest.mock.patch.object(mcp_bridge, "open_note_item", item), \
                unittest.mock.patch.object(mcp_bridge, "call_dashboard", fake):
            threads = [threading.Thread(target=mcp_bridge.t_add, args=({"project": "vanguard", "lane": "lilguy", "urgency": "later", "force": True,
                                                                           "text": f"add a line to docs/{n}.md saying X"},)) for n in "bc"]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertIn("docs/b.md", state["text"])
        self.assertIn("docs/c.md", state["text"])

    def test_add_lilguy_repo_note_routes_to_docs_job(self):
        """Job 3064/3157: a repo note edit is queued as a docs-only scrum job with no lane passed, keeping urgency and the read
        refusal; an open unstarted backlog item that matches takes his words (an edit) instead of a second item."""
        text = "add a line to skills/trevskills-scrum/phone-chat-rules.md saying X"
        out = json.loads(self.call("scrum_add", {"project": "vanguard", "text": text})["content"][0]["text"])
        self.assertEqual(FakeDashboard.seen[-1][3], {"op": "add", "text": f"Lane: simple \u2014 knowledge save. {text}" + TAG, "urgency": "now"})
        self.assertEqual(out["routed"], "docs-only scrum job")
        dupe = json.loads(self.call("scrum_add", {"project": "vanguard", "text": "add a dark mode toggle to the README"})
                          ["content"][0]["text"])
        self.assertEqual((dupe["added"], dupe["id"]), (True, "x1"))
        self.assertEqual(FakeDashboard.seen[-1][3], {"op": "edit", "id": "x1", "text": "Vanguard dark mode toggle Also: add a dark mode toggle to the README" + TAG})
        r = self.call("scrum_add", {"project": "vanguard", "text": "read my unread Gmail and save a summary to notes.md"})
        self.assertFalse(json.loads(r["content"][0]["text"]).get("routed"))

    def test_add_lilguy_home_note_not_routed(self):
        for text, extra in (("add a line to ~/Developer/home/CLAUDE.md saying X", {}),
                            ("save a note to memory about the docs", {}),
                            ("update the skill file in the home repo", {}),
                            ("update me when it is done", {}),
                            ("run the Spotify skill and save this playlist", {}),
                            ("add a line to notes.md saying X", {"for_later": True})):
            self.forget_adds()
            out = json.loads(self.call("scrum_add", {"project": "vanguard", "text": text, **extra})["content"][0]["text"])
            self.assertNotIn("routed", out, text)
            self.assertFalse(FakeDashboard.seen[-1][3]["text"].startswith("Lane: simple"), text)
            lilguy = "Spotify" in text or extra
            self.assertEqual(FakeDashboard.seen[-1][3]["text"].startswith("Lane: task. "), bool(lilguy), text)
        self.assertFalse(mcp_bridge.repo_note_edit("text Nick the docs are ready"))
        self.assertTrue(mcp_bridge.repo_note_edit("Run it. Then write the rules file entry"))

    def test_phone_rules_note_routing(self):
        tools = by_action(self.post({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})[1]["result"]["tools"])
        self.assertIn("routed for him to a docs-only scrum job", tools["scrum_add"]["description"])

    def closed(self, left, dismissed, **args):
        """closed_chats against a dashboard holding these two lists; the parsed reply (the tool result on an error)."""
        FakeDashboard.gets = {"/api/closed-chats": (200, left), "/api/closed-chats/dismissed": (200, dismissed)}
        self.addCleanup(setattr, FakeDashboard, "gets", {})
        r = self.call("read", {"action": "closed_chats", "params": args})
        return r if r["isError"] else json.loads(r["content"][0]["text"])

    def test_closed_chats_lists_left_and_dismissed(self):
        """Job 3444: the sorted rows left for him, the unsorted count and the dismissed ones, redacted, cut and in
        Pacific time (1:59 am PST and 3:00 am PDT around the 2027 spring change)."""
        key = "ghp_" + "a" * 36
        left = [{"session": "s-new", "first": "x" * 180 + " " + key, "end": "password: hunter2", "reason": "needs money",
                 "cwd": "/Users/t/Developer/repos/onewitharts", "idleSince": 1805018400},
                {"session": "s-old", "first": "f" * 300, "end": "bye", "reason": "asks a question", "cwd": "/tmp/billmeez/",
                 "idleSince": 1805018340},
                {"session": "s-unsorted", "first": "new", "end": "e", "cwd": "/tmp/a", "idleSince": 1}]
        dismissed = [{"session": "d-filed", "dismissedAt": "2027-03-14T09:59:00+00:00", "reason": "Filed to repo: Finish it",
                      "first": key, "end": None, "cwd": "/tmp/scrum", "project": "repo", "item": "Finish it"},
                     {"session": "d-plain", "dismissedAt": "2027-03-14T10:00:00+00:00", "reason": "Dismissed by request",
                      "first": "f", "end": "e", "cwd": "/tmp/scrum"}]
        out = self.closed(left, dismissed)
        self.assertEqual(out["left"], [
            {"session": "s-new", "first": "x" * 180 + " [redacted]", "end": "password: [redacted]", "reason": "needs money",
             "project": "onewitharts", "idle_since": "2027-03-14 3:00 am PDT"},
            {"session": "s-old", "first": "f" * 200, "end": "bye", "reason": "asks a question", "project": "billmeez",
             "idle_since": "2027-03-14 1:59 am PST"}])
        self.assertEqual(out["dismissed"], [
            {"session": "d-filed", "first": "[redacted]", "end": "", "reason": "Filed to repo: Finish it", "project": "scrum",
             "dismissed_at": "2027-03-14 1:59 am PST", "board": "repo", "item": "Finish it"},
            {"session": "d-plain", "first": "f", "end": "e", "reason": "Dismissed by request", "project": "scrum",
             "dismissed_at": "2027-03-14 3:00 am PDT"}])
        self.assertEqual((out["not_sorted"], out["left_total"], out["dismissed_total"]), (1, 2, 2))
        self.assertEqual([m for m, *_ in FakeDashboard.seen if m != "GET"], [])

    def test_closed_chats_query_before_cap(self):
        """Job 3444: the query (any of first, end, reason, folder, item; any case) filters before the cap of 20, and the
        totals count the matches; not_sorted ignores it."""
        def row(n, **kw):
            return {"session": f"s{n}", "first": "plain", "end": "plain", "reason": "plain", "cwd": "/tmp/plain",
                    "idleSince": 100 - n, "dismissedAt": "2026-12-01T18:30:00+00:00", **kw}
        rows = [row(n) for n in range(25)] + [row(25, first="NEEDLE"), row(26, end="a needle"), row(27, reason="Needle"),
                                              row(28, cwd="/tmp/needle-repo"), row(29, item="the needle")]
        out = self.closed(rows + [row(30, reason="")], rows, query="needle")
        want = ["s25", "s26", "s27", "s28"]
        self.assertEqual([e["session"] for e in out["left"]], want)  # an item is only a dismissed row's
        self.assertEqual([e["session"] for e in out["dismissed"]], [*want, "s29"])
        self.assertEqual((out["left_total"], out["dismissed_total"], out["not_sorted"]), (4, 5, 1))
        out = self.closed(rows, rows)
        self.assertEqual(([e["session"] for e in out["left"]], len(out["dismissed"])), ([f"s{n}" for n in range(20)], 20))
        self.assertEqual((out["left_total"], out["dismissed_total"]), (30, 30))

    def test_closed_chats_missing_fields_read_blank(self):
        out = self.closed([], [{"session": "d", "first": None, "end": None, "reason": None, "cwd": None, "dismissedAt": None}])
        self.assertEqual(out["dismissed"], [{"session": "d", "first": "", "end": "", "reason": "", "project": "",
                                             "dismissed_at": None}])

    def test_closed_chats_non_list_is_an_error(self):
        FakeDashboard.gets = {"/api/closed-chats": (200, []), "/api/closed-chats/dismissed": (200, {"ok": True})}
        self.addCleanup(setattr, FakeDashboard, "gets", {})
        r = self.call("closed_chats", {})
        self.assertTrue(r["isError"], r)
        self.assertEqual(r["content"][0]["text"], "the dashboard gave no list for /api/closed-chats/dismissed")

    def test_closed_chats_dashboard_error(self):
        for bad in ("/api/closed-chats", "/api/closed-chats/dismissed"):
            with self.subTest(bad=bad):
                FakeDashboard.gets = {"/api/closed-chats": (200, []), "/api/closed-chats/dismissed": (200, []),
                                      bad: (500, {"error": "dashboard broke"})}
                self.addCleanup(setattr, FakeDashboard, "gets", {})
                r = self.call("closed_chats", {})
                self.assertTrue(r["isError"], r)
                self.assertEqual(r["content"][0]["text"], "dashboard broke")

    def test_closed_chat_restore(self):
        with unittest.mock.patch.object(mcp_bridge, "_now", return_value=1805018400):
            r = self.call("act", {"action": "closed_chat_restore", "params": {"session": "known-session"}})
        self.assertFalse(r["isError"], r)
        self.assertEqual(json.loads(r["content"][0]["text"])["say"], "It's back in closed chats. At 2027-03-14 3:00 am PDT.")
        self.assertEqual([(path, body) for m, path, _, body in FakeDashboard.seen if m == "POST"],
                         [("/api/closed-chats/restore", {"session": "known-session"})])

    def test_closed_chat_restore_unknown_and_blank(self):
        r = self.call("closed_chat_restore", {"session": "nope"})
        self.assertTrue(r["isError"])
        self.assertEqual(r["content"][0]["text"], "no such dismissed chat")
        FakeDashboard.seen.clear()
        for blank in ({"session": ""}, {"session": "   "}, {}):
            self.assertTrue(self.call("closed_chat_restore", blank)["isError"], repr(blank))
        self.assertEqual(FakeDashboard.seen, [])

    def backlog_posts(self):
        return [(path, body) for m, path, _, body in FakeDashboard.seen if m == "POST"]

    def reply_adds_with(self, reply):
        FakeDashboard.add_reply = reply
        self.addCleanup(setattr, FakeDashboard, "add_reply", None)

    def test_direct_ask_defaults_to_now(self):
        """Job 3444: an ask a direct command answers is posted now, with no lane or kind lead and no reroute."""
        import serve
        self.reply_adds_with({"direct": "label", "ok": True, "say": "black label sent"})
        posted = []
        with unittest.mock.patch.object(mcp_bridge, "kindless_edit_board", return_value=True), \
                unittest.mock.patch.object(mcp_bridge, "owa_route", return_value=(("billmeez", None), False)):
            for text in ("print ink label black", "list open orders", "save a shop note: mix it well",
                         "save a shop note: add it to the README"):
                for task_like, extra in ((False, {}), (True, {}), (False, {"urgency": "now"}),
                                         (False, {"urgency": "", "customer_waiting": True, "machine": "best"})):
                    with self.subTest(text=text, task_like=task_like, extra=extra), \
                            unittest.mock.patch.object(mcp_bridge, "task_like", return_value=task_like):
                        FakeDashboard.seen.clear()
                        out = self.add_json(text, **extra)
                        want = {"op": "add", "text": text + TAG, "urgency": "now"}
                        if extra.get("machine"):
                            want.update(customer_waiting=True, machine="best")
                        self.assertEqual(self.backlog_posts(), [("/api/p/vanguard/backlog", want)])
                        self.assertEqual((out["direct"], out["ok"]), ("label", True))
                        self.assertTrue(out["say"].startswith("black label sent. At "), out["say"])
                        posted.append(want["text"])
        for text in posted:
            self.assertEqual(serve.now_size(None, text, None)[0], "direct", text)

    def test_add_merged_words_are_remembered(self):
        """Job 3444: words added into an open item or note job are a repeat for the next 10 minutes."""
        self.assertIn("merged", self.add_json("Vanguard dark mode toggle"))
        self.assertIs(self.add_json("Vanguard dark mode toggle")["added"], False)
        note = "add a line to docs/b.md saying B"
        with unittest.mock.patch.object(mcp_bridge, "open_note_item", return_value={"id": "n7", "text": "Lane: simple \u2014 knowledge save. A."}):
            self.assertIn("merged", self.add_json(note, urgency="later"))
            self.assertIs(self.add_json(note, urgency="later")["added"], False)

    def test_add_send_only_keeps_for_later_note_and_replace_rules(self):
        """Job 3134's rules beside the direct gate: for_later is never a Message Helper task, a replace on
        messageManager is one, and a send that reads as a note edit stays a send."""
        FakeDashboard.projects = [{"name": "vanguard"}, {"name": "messageManager"}]
        self.add_json("text Nick Poma hi", for_later=True, force=True)
        self.assertEqual(self.backlog_posts()[-1][0], "/api/p/vanguard/backlog")
        out = self.add_json("text Nick Poma hi", project="messageManager", replaces="101", force=True)
        self.assertEqual(out["routed"], "Message Helper task in messageManager")
        out = self.add_json("text Nick the note in the docs is ready", force=True)
        self.assertEqual(out["routed"], "Message Helper task in messageManager")
        self.assertEqual(self.backlog_posts()[-1], ("/api/p/messageManager/backlog",
                         {"op": "add", "text": "Lane: task. text Nick the note in the docs is ready" + TAG, "urgency": "now"}))

    def test_direct_ask_is_no_message_helper_task(self):
        """Job 3444: a direct command whose words read as a send stays on its project, with no lead."""
        registry = Path(os.environ["HOME"]) / "direct.json"
        registry.write_text(json.dumps([{"name": "ping", "patterns": ["text Nick ping"], "command": ["true"]}]))
        self.reply_adds_with({"direct": "ping", "ok": True, "say": "sent"})
        FakeDashboard.projects = [{"name": "vanguard"}, {"name": "messageManager"}]
        with unittest.mock.patch.dict(os.environ, {"SCRUM_DIRECT_TASKS": str(registry)}):
            self.add_json("text Nick ping")
        self.assertEqual(self.backlog_posts(), [("/api/p/vanguard/backlog",
                                                 {"op": "add", "text": "text Nick ping" + TAG, "urgency": "now"})])

    def test_direct_ask_ignores_open_work(self):
        """Job 3444: an open job or backlog item with the same words neither absorbs nor refuses a direct ask."""
        FakeDashboard.gets = {"/api/p/vanguard/backlog": (200, [{"id": "x2", "text": "print ink label black", "done": False},
                                                               {"id": "n7", "text": "Lane: simple \u2014 knowledge save. A.", "done": False}])}
        self.addCleanup(setattr, FakeDashboard, "gets", {})
        FakeDashboard.boards = {"vanguard": {"jobs": [{"id": "301", "title": "Print ink label black", "stage": "build"}]}}
        out = self.add_json("print ink label black")
        self.assertNotIn("add_to", out)
        self.add_json("save a shop note: add it to the README")
        self.assertEqual([b["text"] for _, b in self.backlog_posts()],
                         ["print ink label black" + TAG, "save a shop note: add it to the README" + TAG])

    def test_failed_direct_not_refiled_and_other_count_runs(self):
        """Job 3444: a direct command serve.py turned into a job is not run again by the same ask (case, spacing and end
        punctuation aside), while another count, which words() drops, runs."""
        self.reply_adds_with({"id": "900", "feature": "print 2 box labels for order 5", "direct_failed": "boom"})
        self.assertTrue(self.add_json("print 2 box labels for order 5")["added"])
        out = self.add_json("Print  2 box labels for order 5 !?.,:")
        self.assertIs(out["added"], False)
        self.assertIn("as 900", out["say"])
        self.assertEqual(len(self.backlog_posts()), 1)
        self.assertTrue(self.add_json("print 3 box labels for order 5")["added"])
        self.assertTrue(self.add_json("print 2 box labels for order 5", force=True)["added"])
        self.assertEqual(len(self.backlog_posts()), 3)

    def test_timed_out_direct_not_rerun(self):
        """Job 3444: a direct run that timed out may have gone through, so the same ask is held for 10 minutes."""
        self.reply_adds_with({"direct": "box-labels", "ok": False, "say": "The command timed out and may already have gone through."})
        ask = "print 2 box labels for order 5"
        with unittest.mock.patch.object(mcp_bridge, "_now", return_value=1805018340):
            self.assertIn("timed out", self.add_json(ask)["say"])
        with unittest.mock.patch.object(mcp_bridge, "_now", return_value=1805018400):
            out = self.add_json(ask.upper() + ".")
            self.assertEqual((out["added"], out["say"]),
                             (False, "That command timed out at 2027-03-14 1:59 am PST and may have gone through, "
                                     "so it was not run again. At 2027-03-14 3:00 am PDT."))
            self.assertEqual(len(self.backlog_posts()), 1)
            self.add_json(ask, urgency="later")  # nothing was filed, so a backlog line is not a repeat
            self.assertEqual(self.backlog_posts()[-1][1]["urgency"], "later")
            self.add_json(ask, force=True)
            self.assertEqual(len(self.backlog_posts()), 3)
        self.forget_adds()
        with unittest.mock.patch.object(mcp_bridge, "_now", return_value=1805018340):
            self.add_json(ask)
        with unittest.mock.patch.object(mcp_bridge, "_now", return_value=1805018340 + 601):
            self.add_json(ask)
        self.assertEqual(len(self.backlog_posts()), 5)

    def test_non_direct_adds_unchanged(self):
        """Job 3444: everything that is not a direct ask is posted as before."""
        import task_size
        ask = "print ink label black"
        write_draft(self)
        approval = APPROVAL
        plain = {"op": "add", "text": ask + TAG}
        cases = [(ask, {"urgency": "later"}, {**plain, "urgency": "later"}),
                 (ask, {"urgency": "next"}, {**plain, "urgency": "next"}),
                 (ask, {"for_later": True}, {"op": "add", "text": "Lane: task. {for-later} " + ask + TAG, "urgency": "now"}),
                 (ask, {"replaces": "101"}, {**plain, "urgency": "later", "replaces": "101"}),
                 (ask, {"urgency": "now", "approved_by_trevor": approval},
                  {**plain, "urgency": "now", "approved_by_trevor": approval}),
                 *((text, {}, {"op": "add", "text": text + TAG, "urgency": "later"}) for text in
                   ("pause the music", "print ink label black\nthen tell me", "Print ink label black. Then tell me."))]
        for text, extra, want in cases:
            with self.subTest(text=text, extra=extra):
                self.forget_adds()
                FakeDashboard.seen.clear()
                self.assertTrue(self.add_json(text, **extra)["added"])
                self.assertEqual(self.backlog_posts(), [("/api/p/vanguard/backlog", want)])
        FakeDashboard.boards = {"vanguard": {"jobs": [{"id": "301", "title": "Print ink label black", "stage": "build"}]}}
        for urgency in ("later", "next"):  # an explicit urgency keeps the open work check
            with self.subTest(open_work=urgency):
                self.forget_adds()
                self.assertEqual(self.add_json(ask, urgency=urgency)["add_to"], "301")
        FakeDashboard.boards = {}
        FakeDashboard.seen.clear()
        self.assertTrue(self.add_json(ask, approved_by_trevor=approval)["isError"])  # urgency left out: still later
        self.assertEqual(self.backlog_posts(), [])
        for error in (ValueError("broken registry"), SystemExit("refused")):
            with self.subTest(error=error), unittest.mock.patch.object(task_size, "sort_ask", side_effect=error), \
                    contextlib.redirect_stderr(io.StringIO()) as log:
                self.forget_adds()
                FakeDashboard.seen.clear()
                self.assertTrue(self.add_json(ask)["added"])
                self.assertIn(f"sorting failed, so not direct: {error}", log.getvalue())
                self.assertEqual(self.backlog_posts(), [("/api/p/vanguard/backlog", {**plain, "urgency": "later"})])

    def test_closed_chat_and_direct_descriptions(self):
        tools = by_action(self.post({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})[1]["result"]["tools"])
        add = tools["scrum_add"]
        self.assertIn("With urgency left out, an ask a direct command answers runs at once", add["description"])
        self.assertIn("an ask a direct command answers runs at once",
                      add["inputSchema"]["properties"]["urgency"]["description"])
        self.assertIn("before closed_chat_restore", tools["closed_chats"]["description"])
        self.assertIn("with closed_chats first", tools["closed_chat_restore"]["description"])

    def forget_adds(self):
        """Job 3157: drop the recent-adds record, so a test may file the same words again."""
        (mcp_bridge.state_dir() / "recent-adds.json").unlink(missing_ok=True)

    def add_with_reply(self, reply, **args):
        self.forget_adds()
        FakeDashboard.add_reply = reply
        try:
            r = self.call("scrum_add", {"project": "vanguard", "text": "brand new zebra task", **args})
        finally:
            FakeDashboard.add_reply = None
        self.assertFalse(r["isError"])
        return unstamped(r["content"][0]["text"])

    def test_add_returns_only_new_item(self):
        items = [{"id": "i1", "text": "first old SECRET1"}, {"id": "i2", "text": "second old SECRET2"},
                 {"id": "i3", "text": "brand new zebra task"}]
        raw = self.add_with_reply(items)
        self.assertEqual(json.loads(raw), {"added": True, "id": "i3", "text": "brand new zebra task", "started": False,
                                           "say": SCRUM + "On the backlog, not started."})
        self.assertNotIn("SECRET", raw)

    def test_add_next_returns_first_item(self):
        items = [{"id": "i1", "text": "brand new zebra task"}, {"id": "i2", "text": "old SECRET2"}]
        raw = self.add_with_reply(items, urgency="next")
        self.assertEqual(json.loads(raw), {"added": True, "id": "i1", "text": "brand new zebra task", "started": False,
                                           "say": SCRUM + "On the backlog, not started."})

    def test_add_now_reports_started(self):
        raw = self.add_with_reply({"id": "3060", "feature": "do the zebra thing"}, urgency="now")
        self.assertEqual(json.loads(raw), {"added": True, "id": "3060", "text": "do the zebra thing", "started": True,
                                           "say": SCRUM + "Started."})

    def test_add_say_names_phase(self):
        """Job 3391: the say for a backlog line, a job started or queued now, an async queued add and words merged into
        an open item names the phase the dashboard reply gives, with the closest reason when there is one."""
        two = {"phase": 2, "phaseWhy": "", "phaseLabel": "Phase 2: signup and isolation"}
        five = {"phase": 5, "phaseWhy": "no phase clearly covers it", "phaseLabel": "Phase 5: AI builder"}
        out = json.loads(self.add_with_reply([{"id": "i1", "text": "old"}, {"id": "i3", "text": "brand new zebra task", **two}]))
        self.assertEqual(out["say"], SCRUM + "On the backlog, not started. Phase 2: signup and isolation.")
        self.assertEqual(out["phase"], "Phase 2: signup and isolation")
        out = json.loads(self.add_with_reply({"id": "3060", "feature": "x", **five}, urgency="now"))
        self.assertEqual(out["say"], SCRUM + "Started. Phase 5: AI builder (closest: no phase clearly covers it).")
        out = json.loads(self.add_with_reply({"id": "3061", "feature": "y", "held": "queued, not started", **two}, urgency="now"))
        self.assertEqual(out["say"], SCRUM + "Queued, not started. Phase 2: signup and isolation.")
        out = json.loads(self.add_with_reply({"queued": True, "id": "ab12", **two}))
        self.assertEqual(out["say"], SCRUM + "On the backlog, not started. Phase 2: signup and isolation.")
        self.forget_adds()
        FakeDashboard.add_reply = [{"id": "x1", "text": "Vanguard dark mode toggle Also: add a dark mode toggle", "phase": 3,
                                    "phaseWhy": "", "phaseLabel": "Phase 3: theming and storefront sections"}]
        try:
            out = json.loads(unstamped(self.call("scrum_add", {"project": "vanguard", "text": "add a dark mode toggle"})["content"][0]["text"]))
        finally:
            FakeDashboard.add_reply = None
        self.assertEqual(out["say"], SCRUM + "Added to backlog item x1, which has not started. Phase 3: theming and storefront sections.")
        out = json.loads(self.add_with_reply([{"id": "i3", "text": "brand new zebra task"}]))  # an unphased project
        self.assertEqual(out["say"], SCRUM + "On the backlog, not started.")
        self.assertNotIn("phase", out)

    def test_add_now_held_reports_held_not_started(self):
        """Job 3100: a start serve.py queued answers held and the words to say, never started."""
        raw = self.add_with_reply({"id": "3060", "feature": "x", "held": "hard_stop: owa at 98%"}, urgency="now")
        self.assertEqual(json.loads(raw), {"added": True, "id": "3060", "text": "x", "started": False,
                                           "held": "hard_stop: owa at 98%",
                                           "say": SCRUM + "Queued, not started: held by hard_stop: owa at 98%."})
        raw = self.add_with_reply({"id": "3061", "feature": "y", "held": "queued, not started"}, urgency="now")
        self.assertEqual(json.loads(raw), {"added": True, "id": "3061", "text": "y", "started": False,
                                           "held": "queued, not started", "say": SCRUM + "Queued, not started."})
        raw = self.add_with_reply({"id": "3062", "feature": "z", "held": "Hard stop until 9:00 PM."}, urgency="now")
        self.assertEqual(json.loads(raw)["say"], SCRUM + "Queued, not started: held by Hard stop until 9:00 PM.")

    def test_add_now_passes_main_only_note(self):
        """Job 3106: the dashboard's main-only note reaches the chat."""
        note = "Main Mac only: task jobs run only here. It starts when this Mac has room."
        raw = self.add_with_reply({"id": "3070", "feature": "x", "held": "hot_mac", "note": note}, urgency="now")
        self.assertEqual(json.loads(raw).get("note"), note)

    def test_add_reports_direct_result(self):
        """Job 3168: a direct run answers its say and claims no job."""
        for say, ok in (("black label sent", True),
                        ("The command timed out and may already have gone through.", False)):
            raw = self.add_with_reply({"direct": "label", "ok": ok, "output": "x", "seconds": 1.0, "say": say},
                                      urgency="now")
            self.assertEqual(json.loads(raw), {"direct": "label", "ok": ok, "say": say.rstrip(".") + "."})
        raw = self.add_with_reply({"direct": "label", "ok": True, "say": "black label sent",
                                   "replaced": {"id": "3050", "held": True}}, urgency="now")
        self.assertEqual(json.loads(raw)["say"], "black label sent. Old job 3050 is on hold.")

    def test_add_reports_direct_failed(self):
        raw = self.add_with_reply({"id": "3060", "feature": "flash the lamp", "direct_failed": "lamp not found"},
                                  urgency="now")
        self.assertEqual(json.loads(raw), {"added": True, "id": "3060", "text": "flash the lamp", "started": True,
                                           "say": SCRUM + "The command failed, so a task session has it. Started."})

    def test_direct_run_can_repeat(self):
        self.forget_adds()
        FakeDashboard.add_reply = {"direct": "label", "ok": True, "say": "black label sent"}
        self.addCleanup(setattr, FakeDashboard, "add_reply", None)
        for _ in range(2):
            r = self.call("scrum_add", {"project": "vanguard", "text": "print ink label black", "urgency": "now"})
            self.assertIn("black label sent", r["content"][0]["text"])
        self.assertEqual([m for m, path, _, _ in FakeDashboard.seen if m == "POST"], ["POST", "POST"])

    def test_add_unknown_reply_shape(self):
        for reply in (None, [], {"weird": "SECRET"}):
            raw = self.add_with_reply(reply)
            self.assertEqual(json.loads(raw), {"added": True, "started": False, "say": "Queued."})  # job 3158: act_say's word
        self.assertEqual(json.loads(self.add_with_reply({"queued": True, "id": "q9"})),
                         {"added": True, "id": "q9", "started": False, "say": SCRUM + "On the backlog, not started."})

    def test_add_for_later_marks_text(self):
        """Job 2987: for_later=true with lane=lilguy writes the `{for-later}` marker after the Lane prefix."""
        r = self.call("scrum_add", {"project": "vanguard", "text": "draft a New Year note to Nick", "lane": "lilguy", "for_later": True})
        self.assertFalse(r["isError"])
        self.assertEqual(FakeDashboard.seen[-1][3], {"op": "add", "text": "Lane: task. {for-later} draft a New Year note to Nick" + TAG,
                                                      "urgency": "now"})
        tools = by_action(self.post({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})[1]["result"]["tools"])
        self.assertEqual(tools["scrum_add"]["inputSchema"]["properties"]["for_later"]["type"], "boolean")

    def test_add_without_for_later_has_no_marker(self):
        for extra in ({}, {"for_later": False}):
            self.forget_adds()
            self.call("scrum_add", {"project": "vanguard", "text": "check the New Year hours sign", "lane": "lilguy", **extra})
            self.assertEqual(FakeDashboard.seen[-1][3]["text"], "Lane: task. check the New Year hours sign" + TAG)

    def test_add_for_later_implies_lilguy(self):
        """Job 3157: for_later no longer needs a lane: it files a task with the marker, with any lane passed."""
        for args in ({}, {"lane": "scrum"}):
            self.forget_adds()
            r = self.call("scrum_add", {"project": "vanguard", "text": "draft a note", "for_later": True, **args})
            self.assertFalse(r["isError"], r)
            self.assertEqual(FakeDashboard.seen[-1][3], {"op": "add", "text": "Lane: task. {for-later} draft a note" + TAG, "urgency": "now"})

    def test_scrum_add_schema_has_approval(self):
        tools = by_action(self.post({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})[1]["result"]["tools"])
        schema = tools["scrum_add"]["inputSchema"]
        field = schema["properties"]["approved_by_trevor"]
        self.assertEqual(field["type"], "object")
        self.assertEqual({k: v["type"] for k, v in field["properties"].items()},
                         {"draft_id": "string", "person": "string", "channel": "string", "message": "string"})
        self.assertEqual(sorted(field["required"]), ["channel", "draft_id", "message", "person"])
        self.assertNotIn("approved_by_trevor", schema["required"])
        self.assertIn("only the id of a Message Helper draft (message_draft) Trevor heard", tools["scrum_add"]["description"])

    def test_scrum_add_forwards_approval(self):
        write_draft(self)
        r = self.call("scrum_add", {"project": "vanguard", "text": "text Nick the order is ready", "lane": "lilguy",
                                    "approved_by_trevor": dict(APPROVAL)})
        self.assertFalse(r["isError"], r)
        method, path, _, body = FakeDashboard.seen[-1]
        self.assertEqual((method, path), ("POST", "/api/p/vanguard/backlog"))
        self.assertEqual(body, {"op": "add", "text": "Lane: task. text Nick the order is ready" + TAG, "urgency": "now",
                                "approved_by_trevor": APPROVAL})
        self.call("scrum_add", {"project": "vanguard", "text": "csv export", "urgency": "now", "approved_by_trevor": None})
        self.assertEqual(FakeDashboard.seen[-1][3], {"op": "add", "text": "csv export [FROM PHONE: no access to home rules/MD files] (via phone chat)", "urgency": "now"})

    def test_scrum_add_approval_needs_now(self):
        posts = lambda: len([s for s in FakeDashboard.seen if s[0] == "POST"])
        before = posts()
        write_draft(self)
        for args in ({"urgency": "later"}, {"urgency": "next"}, {"lane": "lilguy", "urgency": "later"}):
            with self.subTest(args=args):
                r = self.call("scrum_add", {"project": "vanguard", "text": "text Nick", "approved_by_trevor": APPROVAL, **args})
                self.assertTrue(r["isError"])
                self.assertIn("approved_by_trevor needs urgency now", r["content"][0]["text"])
        for bad in ("Nick Poma", ["Nick Poma"], {}, {**APPROVAL, "person": " "}, {**APPROVAL, "message": ""},
                    {**APPROVAL, "message": 5}):
            with self.subTest(bad=bad):
                r = self.call("scrum_add", {"project": "vanguard", "text": "text Nick", "urgency": "now", "approved_by_trevor": bad})
                self.assertTrue(r["isError"])
                self.assertIn("approved_by_trevor", r["content"][0]["text"])
        self.assertEqual(posts(), before)
        # job 3134: with no lane, "text Nick" is a send-only text that routes to messageManager at urgency now
        FakeDashboard.projects = [{"name": "vanguard"}, {"name": "messageManager"}]
        r = self.call("scrum_add", {"project": "vanguard", "text": "text Nick", "approved_by_trevor": APPROVAL})
        self.assertFalse(r["isError"], r)
        self.assertEqual(FakeDashboard.seen[-1][3], {"op": "add", "text": "Lane: task. text Nick" + TAG, "urgency": "now",
                                                      "approved_by_trevor": APPROVAL})

    def add_approved(self, approval):
        return self.call("scrum_add", {"project": "vanguard", "text": "text Nick", "urgency": "now",
                                       "approved_by_trevor": approval})

    def test_chat_written_message_refused(self):
        posts = lambda: len([s for s in FakeDashboard.seen if s[0] == "POST"])
        before = posts()
        drafts = write_draft(self)
        write_draft(self, "1111111111111111", sent=time.time())
        (drafts / "3333333333333333.json").write_text("{not json")
        cases = {"chat wrote the words": {**APPROVAL, "message": "Hey Nick, come grab your order."},
                 "old shape": {"recipient": "Nick Poma", "message": "Your order is ready for pickup."},
                 "path as id": {**APPROVAL, "draft_id": str(drafts / DRAFT_ID)},
                 "upper case id": {**APPROVAL, "draft_id": DRAFT_ID.upper()},
                 "no such draft": {**APPROVAL, "draft_id": "4444444444444444"},
                 "sent": {**APPROVAL, "draft_id": "1111111111111111"},
                 "unreadable": {**APPROVAL, "draft_id": "3333333333333333"},
                 "other person": {**APPROVAL, "person": "Mike"},
                 "other channel": {**APPROVAL, "channel": "gmail"}}
        for name, approval in cases.items():
            with self.subTest(name):
                r = self.add_approved(approval)
                self.assertTrue(r["isError"], r)
                text = r["content"][0]["text"]
                for phrase in ("approved_by_trevor", "message_draft", "read it to him", "pass its id"):
                    self.assertIn(phrase, text)
        self.assertEqual(posts(), before)

    def test_approved_draft_recorded(self):
        write_draft(self)
        r = self.add_approved({**APPROVAL, "message": " Your order is  ready for pickup.\n"})
        self.assertFalse(r["isError"], r)
        # the draft's exact words go on, not the chat's respaced copy
        self.assertEqual(FakeDashboard.seen[-1][3]["approved_by_trevor"], APPROVAL)
        record = board.approval_record(dict(APPROVAL))
        self.assertLess(abs(datetime.fromisoformat(record.pop("at")).timestamp() - time.time()), 120)
        self.assertEqual(record, {**APPROVAL, "approved_by": "trevor"})

    def test_readme_names_approval(self):
        readme = (Path(__file__).resolve().parents[1] / "README.md").read_text()
        line = next(l for l in readme.splitlines() if "Add custom connector" in l)
        self.assertIn("`approved_by_trevor`", line)
        self.assertIn("approval.json", line)

    def test_add_bad_lane(self):
        """Job 3157: a lane value that was an error is ignored now."""
        for lane in ("fast", "task", "", 3):
            with self.subTest(lane=lane):
                self.forget_adds()
                self.assertFalse(self.call("scrum_add", {"project": "vanguard", "text": "x y", "lane": lane})["isError"])
                self.assertEqual(FakeDashboard.seen[-1][3]["text"], "x y [FROM PHONE: no access to home rules/MD files] (via phone chat)")

    def test_add_refuses_a_long_request_whose_job_is_open(self):
        """Job 3277: a job's title is cut to 60 characters, so a long request is compared with the whole cut title."""
        tail = " small sticker for the screen with the order number, the ink colour and the mesh count" * 12
        long = ("Screen stickers: when Trevor prints a film, also print a" + tail)[:1000]
        spaced = "Screen   stickers: when Trevor\nprints a film,\n\nalso  print a" + tail
        plain = "Screen stickers: when Trevor prints a film, also print a\u2026"
        task = "Lane: task. Screen stickers: when Trevor prints a film\u2026"

        def job(title, stage="build"):
            FakeDashboard.boards = {"vanguard": {"jobs": [{"id": "301-screen-stickers", "title": title, "stage": stage}]}}

        def add(text, **args):
            FakeDashboard.seen.clear()
            self.forget_adds()
            r = self.call("scrum_add", {"project": "vanguard", "text": text, **args})
            self.assertFalse(r["isError"], r)
            return json.loads(r["content"][0]["text"]), sum(s[0] == "POST" for s in FakeDashboard.seen)

        for title, text, args in ((plain, long, {}), (plain.upper(), long, {}), (task, long, {"lane": "lilguy"}),
                                  (plain, long, {"lane": "lilguy"}), (plain, spaced, {})):
            with self.subTest(title=title, args=args, text=text[:30]):
                job(title)
                out, posts = add(text, **args)
                self.assertEqual((out.get("added"), [m["id"] for m in out.get("matches", [])], posts),
                                 (False, ["301-screen-stickers"], 0))
        for stage in ("done", "aborted"):
            with self.subTest(stage=stage):
                job(plain, stage)
                self.assertEqual(add(long)[1], 1)
        job(plain)
        self.assertEqual(add(long, replaces="301-screen-stickers")[1], 1)
        self.assertEqual(add(long, force=True)[1], 1)

        first = "Trevor by voice 2026-12-23: print a sticker for every screen" + tail
        second = "Trevor by voice 2026-12-23: email the customer a proof link" + tail
        job("Trevor by voice 2026-12-23: print a sticker for every\u2026")
        self.assertEqual(add(first)[1], 0)
        self.assertEqual(add(second)[1], 1)

        for lead in ("Lane: task. {for-later} ", "Lane: simple \u2014 knowledge save. "):  # job 3302
            with self.subTest(lead=lead):
                import board  # mcp_bridge put its folder on sys.path
                job(board.short_title(lead + long))
                self.assertEqual(add(long, lane="lilguy")[1], 0)

    def test_two_identical_adds_at_once_add_once(self):
        """Job 3302: the duplicate check and the add are one step."""
        items = []

        def fake(method, path, body=None, timeout=30):
            if method == "POST":
                items.append({"id": "n1", "text": body["text"]})
                return 200, list(items)
            seen = list(items)
            time.sleep(0.05)  # the check-to-add gap two simultaneous calls would both sit in
            return 200, seen
        with unittest.mock.patch.object(mcp_bridge, "jobs_of", lambda _p: []), \
                unittest.mock.patch.object(mcp_bridge, "call_dashboard", fake):
            args = {"project": "vanguard", "text": "add a dark mode toggle", "urgency": "later"}
            threads = [threading.Thread(target=mcp_bridge.t_add, args=(args,)) for _ in range(2)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(len(items), 1)

    T_A = 1800050400  # 2027-01-15 2:00 pm Pacific

    def add_json(self, text, **args):
        r = self.call("scrum_add", {"project": "vanguard", "text": text, **args})
        return json.loads(r["content"][0]["text"]) if not r["isError"] else r

    def posts(self):
        return [s for s in FakeDashboard.seen if s[0] == "POST"]

    def test_add_matches_feature_text_says_add_to_job(self):
        """Job 3157: an open job whose title lacks the words but whose feature.md names them: nothing is filed."""
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "repo" / "scrum" / "jobs" / "301-phone-edits"
            folder.mkdir(parents=True)
            (folder / "feature.md").write_text("Edit phone-chat-rules.md so the chat looks first.\n")
            FakeDashboard.boards = {"vanguard": {"jobs": [{"id": "301-phone-edits", "title": "Phone edits", "stage": "build"}]}}
            with unittest.mock.patch.object(board, "projects", return_value={"vanguard": Path(tmp) / "repo"}):
                out = self.add_json("Fix the chat rules")
                self.assertEqual((out["added"], out["add_to"]), (False, "301-phone-edits"))
                self.assertIn("add to job 301-phone-edits", out["say"])
                self.assertEqual(self.posts(), [])
                FakeDashboard.boards = {"vanguard": {"jobs": [{"id": "301-phone-edits", "title": "Phone edits", "stage": "done"}]}}
                self.assertTrue(self.add_json("Fix the chat rules")["added"])  # a done job holds nothing open
            with unittest.mock.patch.object(board, "projects", side_effect=OSError("no registry")):  # unreadable: title only
                FakeDashboard.boards = {"vanguard": {"jobs": [{"id": "301-phone-edits", "title": "Phone edits", "stage": "build"}]}}
                self.forget_adds()
                self.assertTrue(self.add_json("Fix the chat rules")["added"])

    def test_add_same_words_twice(self):
        """Job 3157: the same words for the same project inside 10 minutes file once; the second says when the first was filed."""
        with unittest.mock.patch.object(mcp_bridge, "_now", return_value=self.T_A):
            self.assertTrue(self.add_json("brand new zebra task")["added"])
        with unittest.mock.patch.object(mcp_bridge, "_now", return_value=self.T_A + 300):
            out = self.add_json("Brand new  zebra task!")
        self.assertIs(out["added"], False)
        self.assertIn("2027-01-15 2:00 pm PST", out["say"])
        self.assertEqual(len(self.posts()), 1)

    def test_add_same_words_after_window(self):
        with unittest.mock.patch.object(mcp_bridge, "_now", return_value=self.T_A):
            self.add_json("brand new zebra task")
        with unittest.mock.patch.object(mcp_bridge, "_now", return_value=self.T_A + 601):
            self.assertTrue(self.add_json("brand new zebra task")["added"])
        self.assertEqual(len(self.posts()), 2)
        with unittest.mock.patch.object(mcp_bridge, "_now", return_value=self.T_A + 2 * 86400):  # old entries are dropped
            self.add_json("another quite different thing")
        record = json.loads((mcp_bridge.state_dir() / "recent-adds.json").read_text())
        self.assertEqual([e["words"] for e in record["vanguard"]], [["another", "different", "quite", "thing"]])

    def test_add_failed_post_not_recorded(self):
        args = {"project": "vanguard", "text": "read my unread Gmail and summarize it", "for_later": True}
        for _ in range(2):  # the dashboard refuses it both times: the second is a refused POST, never a repeat
            self.assertTrue(self.call("scrum_add", args)["isError"])
        self.assertEqual(len(self.posts()), 2)
        self.assertFalse((mcp_bridge.state_dir() / "recent-adds.json").exists() and
                         json.loads((mcp_bridge.state_dir() / "recent-adds.json").read_text()).get("vanguard"))

    def file_state(self):
        """A stateful dashboard for the one-file-one-day test: a backlog and a board that the POSTs change."""
        state = {"items": [], "jobs": []}
        real = mcp_bridge.call_dashboard

        def fake(method, path, body=None, timeout=30):
            if method == "GET" and path.endswith("/backlog"):
                return 200, [dict(i) for i in state["items"]]
            if method == "GET" and path.endswith("/board.json"):
                return 200, {"jobs": state["jobs"]}
            if method == "POST" and body["op"] == "add":
                state["items"].append({"id": "n7", "text": body["text"], "done": False})
                return 200, [dict(i) for i in state["items"]]
            if method == "POST" and body["op"] == "edit":
                next(i for i in state["items"] if i["id"] == body["id"])["text"] = body["text"]
                return 200, [dict(i) for i in state["items"]]
            return real(method, path, body)
        return state, unittest.mock.patch.object(mcp_bridge, "call_dashboard", fake)

    NOTES = ("add a section to guide.md about screen washout", "write the mesh count table into guide.md",
             "put the squeegee angle rule in Guide.md", "append the flash time chart to guide.md")

    def test_add_same_file_same_day_one_job(self):
        """Job 3157: notes naming one file the same Pacific day are one item, then one job."""
        state, patch = self.file_state()
        with patch, unittest.mock.patch.object(mcp_bridge, "_now", return_value=self.T_A):
            first = self.add_json(self.NOTES[0], urgency="later")
            second = self.add_json(self.NOTES[1], urgency="later")  # still unstarted: merged
            self.assertEqual((first["id"], second["id"], len(state["items"])), ("n7", "n7", 1))
            self.assertIn("also: write the mesh count table", state["items"][0]["text"].lower())
            state["items"][0].update(job="301-guide", done=True)  # it started
            state["jobs"].append({"id": "301-guide", "title": "knowledge save", "stage": "build"})
            third = self.add_json(self.NOTES[2], urgency="later")
            self.assertEqual((third["added"], third["add_to"]), (False, "301-guide"))
            self.assertEqual(len(state["items"]), 1)
            state["jobs"][0]["stage"] = "done"  # a done job: a new item
            state["items"][0]["done"] = True
            fourth = self.add_json(self.NOTES[3], urgency="later")
            self.assertEqual(fourth["added"], True)
            self.assertEqual(len(state["items"]), 2)

    def test_add_same_file_next_day_new_job(self):
        state, patch = self.file_state()
        with patch:
            with unittest.mock.patch.object(mcp_bridge, "_now", return_value=self.T_A):
                self.add_json(self.NOTES[0], urgency="later")
            state["items"][0].update(job="301-guide", done=True)
            state["jobs"].append({"id": "301-guide", "title": "knowledge save", "stage": "build"})
            with unittest.mock.patch.object(mcp_bridge, "_now", return_value=self.T_A + 12 * 3600):  # 2:00 am Pacific, the next day
                out = self.add_json(self.NOTES[1], urgency="later")
            self.assertIs(out["added"], True)
            self.assertNotIn("add_to", out)
            self.assertEqual(len(state["items"]), 2)

    def owa_world(self, kind):
        """Two registered repos: vanguard sends features to billmeez with a {needs #s37g} marker. jev_rank_kind is stubbed."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        repos = {"vanguard": Path(tmp.name) / "owa-repo", "billmeez": Path(tmp.name) / "billmeez"}
        for r in repos.values():
            (r / "scrum").mkdir(parents=True)
        (repos["vanguard"] / "scrum" / "project.md").write_text("- Stack: x\n- Features to: billmeez {needs #s37g}\n")
        FakeDashboard.projects = [{"name": "vanguard"}, {"name": "billmeez"}]
        rank = unittest.mock.Mock(return_value=kind)
        for patch in (unittest.mock.patch.object(board, "projects", return_value=repos),
                      unittest.mock.patch.object(board, "jev_rank_kind", rank)):
            patch.start()
            self.addCleanup(patch.stop)
        return rank

    def test_add_owa_feature_goes_to_billmeez(self):
        rank = self.owa_world("feature")
        out = self.add_json("add a csv export of the order list")
        self.assertEqual(rank.call_count, 1)
        self.assertEqual([(s[1], s[3]) for s in self.posts()],
                         [("/api/p/billmeez/backlog", {"op": "add", "text": "add a csv export of the order list [FROM PHONE: no access to home rules/MD files] (via phone chat) {needs #s37g}",
                                                      "urgency": "later"})])
        self.assertIs(out["added"], True)
        self.assertIn("takes only bugs, data fixes and what he names for it", out["say"])
        self.assertIn("billmeez", out["say"])
        self.forget_adds()
        self.add_json("add a csv export of the shirt list", urgency="next")
        self.assertEqual(FakeDashboard.seen[-1][3]["urgency"], "next")

    def test_add_refuses_a_second_quote(self):
        """Job 3652: a change names the customer's quote or nothing is filed; force does not skip it, "to compare" does."""
        import open_order
        bo = {"firstName": "Bo", "lastName": "Ray", "company": "Banner Co"}
        rows = [{**bo, "id": 13, "stateId": 2}, {**bo, "id": 9, "stateId": 3}]  # 9 is paid, so not a quote
        FakeDashboard.projects = [{"name": "onewitharts"}]
        with unittest.mock.patch.object(open_order, "_lookup", return_value=rows):
            for text in ("make a quote for Bo Ray, 50 tees", "change Bo's quote to navy", "Banner Co wants 60 on the quote"):
                out = mcp_bridge.second_quote("onewitharts", text)
                self.assertIn("quote #13 (Banner Co).", out["say"], text)
            r = self.call("scrum_add", {"project": "onewitharts", "text": "change Bo's quote to navy", "force": True})
            self.assertFalse(json.loads(r["content"][0]["text"])["added"])
            self.assertEqual(self.posts(), [])
            for text in ("change quote #13 for Bo Ray to navy", "make a second quote for Bo Ray to compare",
                         "make a quote for Bo Lee", "make a quote for Ann", "what is the total on Bo's quote",
                         "change Bo's order to navy", "Bo wants to know the total on his quote"):
                self.assertIsNone(mcp_bridge.second_quote("onewitharts", text), text)
            self.assertIsNone(mcp_bridge.second_quote("vanguard", "change Bo's quote to navy"))
            for text in ("Bo wants to know if we can change his quote to navy", "Bo wants the quote in navy"):
                self.assertIsNotNone(mcp_bridge.second_quote("onewitharts", text), text)

    def second_quote_rows(self, *rows):
        """mcp_bridge.second_quote read over these (id, first, last, company) unpaid quotes."""
        import open_order
        found = [{"id": i, "firstName": f, "lastName": l, "company": c, "stateId": 2} for i, f, l, c in rows]
        patch = unittest.mock.patch.object(open_order, "_lookup", return_value=found)
        patch.start()
        self.addCleanup(patch.stop)
        return lambda text: mcp_bridge.second_quote("onewitharts", text)

    def test_add_second_quote_reads_how_a_change_is_said(self):
        check = self.second_quote_rows((13, "Bo", "Ray", "Banner Co"))
        for text in ("Bo wants 60 shirts instead on his quote", "Bo needs the quote changed to navy",
                     "bo said change the quote to navy", "Bo asked for navy on the quote", "Bo changed the quote to 60",
                     "Bo says make the quote navy", "change Banner quote to navy", "make a quote for bo",
                     "Change the quote for Bo Friday to navy", "change the quote for bo to navy",
                     "change the quote for Bo, navy", "add to the quote for Bo XL tees",
                     "make Bo a quote for 50 tees", "make Bo another quote", "quote Bo 50 tees",
                     "Bo also wants hats on the quote", "Bo just said he wants the quote in navy",
                     "give Bo a new quote with 60 shirts"):
            self.assertIsNotNone(check(text), text)
        for text in ("make a quote for bo lee", "make a quote for Bo Lee", "make a banner quote for Ann",
                     "make Bo Lee a quote"):
            self.assertIsNone(check(text), text)

    def test_add_second_quote_ordinary_word_first_names(self):
        check = self.second_quote_rows((13, "Will", "Ray", ""), (20, "Art", "Fox", ""))
        for text in ("make a quote for Ann, she will need 50", "make a quote for Ann, the art needs a redo",
                     "make an art quote for Ann"):
            self.assertIsNone(check(text), text)
        self.assertIsNotNone(check("Will wants the quote in navy"))

    def test_add_second_quote_lets_a_separate_order_through(self):
        check = self.second_quote_rows((13, "Bo", "Ray", ""))
        for text in ("make a new quote for Bo Ray, separate order of hoodies for a different event",
                     "quote Bo Ray 20 hats, a different order"):
            self.assertIsNone(check(text), text)
        out = check("make another quote for Bo Ray")
        self.assertIn("quote #13 (Bo Ray).", out["say"])
        self.assertIn("write 'separate order'", out["reason"])

    def test_add_second_quote_asks_which_of_two_customers(self):
        check = self.second_quote_rows((13, "Bo", "Ray", "Banner Co"), (20, "Bo", "Smith", ""))
        out = check("change Bo's quote to navy")
        self.assertIn("#13 (Banner Co), #20 (Bo Smith)", out["say"])
        self.assertIn("Ask Trevor which", out["reason"])
        self.assertNotIn("#", out["reason"])

    def test_add_second_quote_skips_asks_that_build_no_quote(self):
        self.second_quote_rows((13, "Bo", "Ray", ""))
        FakeDashboard.projects = [{"name": "onewitharts"}, {"name": "messageManager"}]
        for text, extra in (("text Bo Ray his new quote link", {}),
                            ("add a line to docs/b.md saying Bo's quote wants navy", {}),
                            ("make a quote for Bo Ray", {"for_later": True})):
            before = len(self.posts())
            self.add_json(text, project="onewitharts", force=True, **extra)
            self.assertEqual(len(self.posts()), before + 1, text)

    def test_add_second_quote_blank_name_parts_match_nothing(self):
        """A missing or too short part of a name is never matched on its own."""
        check = self.second_quote_rows((13, "Anna", None, None), (20, None, "Smith", None), (30, None, None, "Jo Co"))
        for text in ("make a quote like Anna (navy)", "make a quote for Ann, Smith style", "make a Jo quote for Ann"):
            self.assertIsNone(check(text), text)
        self.assertIsNotNone(check("make a quote for Anna"))

    def test_add_second_quote_check_failing_files_the_ask(self):
        import open_order
        with unittest.mock.patch.object(open_order, "_lookup", side_effect=open_order.OrderError("down")), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertIsNone(mcp_bridge.second_quote("onewitharts", "change Bo's quote to navy"))

    def test_add_owa_bug_stays(self):
        self.owa_world("bug")
        self.add_json("the quote total is wrong")
        self.assertEqual([(s[1], s[3]["text"]) for s in self.posts()], [("/api/p/vanguard/backlog", "the quote total is wrong [FROM PHONE: no access to home rules/MD files] (via phone chat)")])

    def test_add_owa_unknown_kind_stays(self):
        for kind in (None, "data"):
            self.forget_adds()
            FakeDashboard.seen.clear()
            self.owa_world(kind)
            self.add_json("the quote total is wrong")
            self.assertEqual(self.posts()[0][1], "/api/p/vanguard/backlog")

    def test_add_owa_words_keep_and_carry_owa_now(self):
        rank = self.owa_world("feature")
        for text, filed in (("add a csv export in OWA asap", "add a csv export in OWA asap OWA now. [FROM PHONE: no access to home rules/MD files] (via phone chat)"),
                            ("add a csv export of tags, OWA and Billmeez", "add a csv export of tags, OWA and Billmeez OWA now. [FROM PHONE: no access to home rules/MD files] (via phone chat)"),
                            ("add a csv export of sizes, OWA now", "add a csv export of sizes, OWA now [FROM PHONE: no access to home rules/MD files] (via phone chat)"),
                            ("add a csv export of dates, owa now please", "add a csv export of dates, owa now please OWA now. [FROM PHONE: no access to home rules/MD files] (via phone chat)")):
            self.forget_adds()
            self.add_json(text)
            self.assertEqual((self.posts()[-1][1], self.posts()[-1][3]["text"]), ("/api/p/vanguard/backlog", filed))
        rank.assert_not_called()

    def test_add_refuses_duplicates_unless_forced(self):
        """Job 3157: an open job that matches files nothing and says add to it; an unstarted backlog item that matches gets
        his words (an edit); force files a new item."""
        out = json.loads(self.call("scrum_add", {"project": "vanguard", "text": "Fix the vanguard LOGIN"})["content"][0]["text"])
        self.assertEqual((out["added"], out["add_to"], out["matches"][0]["id"]), (False, "101", "101"))  # an open job
        self.assertIn("add to job 101", out["say"])
        self.assertFalse(any(s[0] == "POST" for s in FakeDashboard.seen))

    def test_add_merges_into_open_backlog_item(self):
        out = json.loads(self.call("scrum_add", {"project": "vanguard", "text": "add a dark mode toggle"})["content"][0]["text"])
        self.assertEqual((out["added"], out["id"]), (True, "x1"))
        self.assertIn("merged", out)
        posts = [s[3] for s in FakeDashboard.seen if s[0] == "POST"]
        self.assertEqual(posts, [{"op": "edit", "id": "x1", "text": "Vanguard dark mode toggle Also: add a dark mode toggle" + TAG}])

    def test_add_force_still_files(self):
        self.call("scrum_add", {"project": "vanguard", "text": "add a dark mode toggle", "force": True})
        self.assertEqual(FakeDashboard.seen[-1][3], {"op": "add", "text": "add a dark mode toggle [FROM PHONE: no access to home rules/MD files] (via phone chat)", "urgency": "later"})
        self.forget_adds()
        self.call("scrum_add", {"project": "vanguard", "text": "Fix the vanguard LOGIN", "force": True})
        self.assertEqual(FakeDashboard.seen[-1][3]["op"], "add")

    def test_find_skips_done_work_and_searches_all_projects(self):
        out = json.loads(self.call("scrum_find", {"query": "dark mode"})["content"][0]["text"])
        self.assertEqual({m["project"] for m in out}, {"vanguard", "owner/repo"})
        self.assertEqual(self.call("scrum_find", {"query": "old"})["content"][0]["text"], "No open job or backlog item matches.")
        self.assertTrue(self.call("scrum_find", {"query": "the a"})["isError"])

    def test_find_takes_a_number(self):
        for query in (603, 0):
            with self.subTest(query=query):
                r = self.call("scrum_find", {"query": query})
                text = r["content"][0]["text"]
                if query:
                    self.assertFalse(r["isError"], r)
                    self.assertEqual(text, "No open job or backlog item matches.")
                else:
                    self.assertIn("at least one real word", text)

    def helper(self):
        """A temp drafts dir and connector state, with message_helper faked."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        drafts = Path(tmp.name) / "drafts"
        drafts.mkdir()
        fake = FakeHelper(drafts)
        for patch in (unittest.mock.patch.dict(os.environ, {"MESSAGE_HELPER_DRAFTS": str(drafts),
                                                            "SCRUM_REGISTRY": str(Path(tmp.name) / "projects.json")}),
                      unittest.mock.patch.object(mcp_bridge, "_run_helper", fake),
                      unittest.mock.patch.object(mcp_bridge, "_find_uv", lambda: "/x/uv")):
            patch.start()
            self.addCleanup(patch.stop)
        return fake

    def stored(self, fake, draft_id):
        return json.loads((fake.drafts / f"{draft_id}.json").read_text())

    def ok(self, name, args):
        r = self.call(name, args)
        self.assertFalse(r["isError"], r)
        return json.loads(r["content"][0]["text"])

    def refused(self, name, args):
        r = self.call(name, args)
        self.assertTrue(r["isError"], r)
        return r["content"][0]["text"]

    def new_draft(self, about="order is ready"):
        return self.ok("message_draft", {"query": "nick", "channel": "text", "about": about})

    def send_args(self, draft, **over):
        return {"draft_id": draft["draft_id"], "person": draft["person"], "channel": draft["channel"],
                "message": draft["message"], "his_yes": "Yes, send it", **over}

    def job_draft(self, fake, draft_id="abcdefabcdefabcd"):
        record = {"id": draft_id, "person": "Nick Poma", "channel": "text", "to": "+1555",
                  "text": "Your order is ready for pickup.", "created": time.time(), "sent": None}
        (fake.drafts / f"{draft_id}.json").write_text(json.dumps(record))

    def test_message_draft_creates_and_shows(self):
        fake = self.helper()
        out = self.new_draft()
        self.assertEqual((out["draft_id"], out["person"], out["channel"], out["message"]),
                         ("0000000000000001", "Nick Poma", "text", "Draft number 1"))
        self.assertEqual(fake.calls[-1], ["draft", "--channel=text", "--about=order is ready", "--", "nick"])
        shown = self.ok("message_draft", {"draft_id": out["draft_id"]})
        self.assertEqual((shown["person"], shown["channel"], shown["message"]), ("Nick Poma", "text", "Draft number 1"))
        self.assertNotIn("note", shown)
        for over, word in (({"sent": time.time()}, "sent"), ({"replaced": 1, "superseded": "ffffffffffffffff"}, "replaced")):
            with self.subTest(word):
                path = fake.drafts / f"{out['draft_id']}.json"
                path.write_text(json.dumps({**self.stored(fake, out["draft_id"]), **over}))
                self.assertIn(word, self.ok("message_draft", {"draft_id": out["draft_id"]})["note"])
        self.assertEqual(len(fake.calls), 1)  # showing drafts nothing
        for reply, reason in (({"status": "refused", "reason": "Nick Poma has no Gmail thread"}, "has no Gmail thread"),
                              ({"status": "failed", "reason": "draft failed (Timeout)"}, "draft failed")):
            fake.reply = reply
            self.assertIn(reason, self.refused("message_draft", {"query": "nick", "channel": "gmail", "about": "hi"}))
        for bad in ({}, {"query": "nick"}, {"query": "nick", "channel": "text"}, {"about": "x"},
                    {"query": "nick", "channel": "sms", "about": "x"}, {"draft_id": "../x"}):
            with self.subTest(bad=bad):
                self.refused("message_draft", bad)

    def test_message_draft_new_email_passes_subject_and_send_repeats_it(self):
        """Job 3181: a new email draft passes --new, --subject, --to and --body; send repeats --subject."""
        fake = self.helper()
        table = "| a | b |\n| 1 | 2 |"
        out = self.ok("message_draft", {"query": "nick", "channel": "gmail", "subject": "Hello", "to": "n@x.com",
                                        "body": table})
        self.assertEqual(fake.calls[-1], ["draft", "--channel=gmail", "--new", "--subject=Hello", "--to=n@x.com",
                                          f"--body={table}", "--", "nick"])
        shown = self.ok("message_draft", {"draft_id": out["draft_id"]})
        self.assertEqual(shown["subject"], "Hello")
        self.ok("message_draft", {"query": "nick", "channel": "gmail", "subject": "S2", "body": "b", "about": "x"})
        again = self.ok("message_draft", {"query": "nick", "channel": "gmail", "subject": "S3", "body": "b", "about": "x"})
        self.assertIn("own words", self.refused("message_draft", {"draft_id": again["draft_id"], "about": "more"}))
        self.ok("message_send", self.send_args(out))
        self.assertEqual(fake.calls[-1][-2:], ["--subject=Hello", "--yes"])

    def test_message_draft_new_email_refusals_and_reply_unchanged(self):
        fake = self.helper()
        for bad in ({"channel": "text", "subject": "S", "body": "b"}, {"channel": "gmail", "subject": "S"},
                    {"channel": "gmail", "body": "b"}, {"channel": "gmail", "to": "a@b.c", "about": "x"}):
            with self.subTest(bad):
                self.assertIn("new email needs", self.refused("message_draft", {"query": "nick", **bad}))
        self.assertEqual(fake.calls, [])
        reply = self.ok("message_draft", {"query": "nick", "channel": "gmail", "about": "hi"})
        self.assertNotIn("subject", reply)
        self.ok("message_send", self.send_args(reply))
        self.assertNotIn("--subject", " ".join(fake.calls[-1]))

    def test_message_draft_no_vector_is_passed_and_kept_on_redraft(self):
        fake = self.helper()
        first = self.ok("message_draft", {"query": "nick", "channel": "text", "about": "quote", "no_vector": True})
        self.assertIn("--no-vector", fake.calls[-1])
        self.ok("message_draft", {"draft_id": first["draft_id"], "about": "friday"})
        self.assertIn("--no-vector", fake.calls[-1])
        plain = self.new_draft()
        self.assertNotIn("--no-vector", fake.calls[-1])
        self.ok("message_draft", {"draft_id": plain["draft_id"], "about": "has no vector", "no_vector": True})
        self.assertIn("--no-vector", fake.calls[-1])
        self.ok("message_draft", {"query": "nick", "channel": "gmail", "subject": "S", "body": "b", "no_vector": True})
        self.assertIn("--no-vector", fake.calls[-1])

    def test_message_draft_passes_helper_notes_through(self):
        fake = self.helper()
        fake.reply = {"status": "drafted", "id": "0000000000000009", "person": "Nick Poma", "channel": "text",
                      "text": "Quote is ready", "note": "art on file", "vector_note": "vector unconfirmed"}
        out = self.new_draft()
        self.assertEqual(out["note"], "art on file; vector unconfirmed")
        (fake.drafts / "0000000000000009.json").write_text(json.dumps({**fake.reply, "to": "+1555", "created": time.time(),
                                                                      "sent": time.time()}))
        self.assertEqual(self.ok("message_draft", {"draft_id": out["draft_id"]})["note"],
                         "already sent; art on file; vector unconfirmed")
        fake.reply = {**fake.reply, "note": True}
        self.assertEqual(self.new_draft()["note"], "vector unconfirmed")

    def test_message_draft_revision_keeps_all_facts_and_retires_old(self):
        fake = self.helper()
        first = self.new_draft("came out sick")
        second = self.ok("message_draft", {"draft_id": first["draft_id"], "about": "get him stoked"})
        self.assertEqual(fake.calls[-1], ["draft", "--channel=text", "--about=came out sick\nget him stoked", "--", "nick"])
        self.assertEqual(second["message"], "Draft number 2")
        old = self.stored(fake, first["draft_id"])
        self.assertEqual(old["superseded"], second["draft_id"])
        self.assertIsNotNone(old["sent"])
        self.assertIsNotNone(old["text"])
        self.assertIn("replaced", self.refused("message_send", self.send_args(first)))
        self.assertIn(second["draft_id"], self.refused("message_draft", {"draft_id": first["draft_id"], "about": "x"}))
        third = self.ok("message_draft", {"draft_id": second["draft_id"], "about": "tomorrow"})
        self.assertIn("--about=came out sick\nget him stoked\ntomorrow", fake.calls[-1])
        fake.reply = {"status": "failed", "reason": "draft failed (Timeout)"}
        self.assertIn("draft failed", self.refused("message_draft", {"draft_id": third["draft_id"], "about": "more"}))
        fake.reply = None
        self.assertIsNone(self.stored(fake, third["draft_id"])["sent"])  # the old one is still usable

        def send_while_writing():
            path = fake.drafts / f"{third['draft_id']}.json"
            path.write_text(json.dumps({**json.loads(path.read_text()), "sent": time.time()}))
        fake.on_draft = send_while_writing
        said = self.refused("message_draft", {"draft_id": third["draft_id"], "about": "late fact"})
        self.assertIn("was sent", said)
        self.assertNotIn("superseded", self.stored(fake, third["draft_id"]))
        fourth = self.new_draft()

        def replaced_while_writing():
            path = fake.drafts / f"{fourth['draft_id']}.json"
            path.write_text(json.dumps({**json.loads(path.read_text()), "sent": time.time(),
                                        "superseded": "ffffffffffffffff"}))
        fake.on_draft = replaced_while_writing
        self.assertIn("replaced by ffffffffffffffff",
                      self.refused("message_draft", {"draft_id": fourth["draft_id"], "about": "late"}))
        fake.on_draft = None
        calls = len(fake.calls)
        self.assertIn("was sent", self.refused("message_draft", {"draft_id": third["draft_id"], "about": "again"}))
        self.job_draft(fake)
        self.assertIn("all the facts", self.refused("message_draft", {"draft_id": "abcdefabcdefabcd", "about": "x"}))
        self.assertEqual(len(fake.calls), calls)

    def test_message_draft_bad_state_is_logged_and_mixed_args_refused(self):
        fake = self.helper()
        state = Path(os.environ["SCRUM_REGISTRY"]).parent / "message-drafts.json"
        for text in ("{half", "[]"):
            with self.subTest(text):
                state.write_text(text)
                with unittest.mock.patch("sys.stderr", new_callable=io.StringIO) as log:
                    draft = self.new_draft()
                self.assertIn("message-drafts.json is unreadable", log.getvalue())
                self.assertIn(draft["draft_id"], json.loads(state.read_text()))
        calls = len(fake.calls)
        for bad in ({"query": "nick"}, {"channel": "text"}):
            with self.subTest(bad=bad):
                self.assertIn("draft_id alone", self.refused("message_draft", {"draft_id": draft["draft_id"],
                                                                               "about": "x", **bad}))
        self.assertEqual(len(fake.calls), calls)

    def test_message_send_never_skips_the_read_back(self):
        fake = self.helper()
        self.job_draft(fake)  # the connector never showed it
        args = {"draft_id": "abcdefabcdefabcd", "person": "Nick Poma", "channel": "text",
                "message": "Your order is ready for pickup."}
        for words in ("just send it", "send it right away", "Yes"):
            for extra in ({}, {"send_right_away": "just send it"}):
                with self.subTest(words=words, extra=extra):
                    self.assertIn("these words were not shown here",
                                  self.refused("message_send", {**args, "his_yes": words, **extra}))
        self.assertEqual(fake.calls, [])
        other = self.new_draft()
        path = fake.drafts / f"{other['draft_id']}.json"
        path.write_text(json.dumps({**json.loads(path.read_text()), "text": "Changed after he heard it"}))
        self.assertIn("message_draft", self.refused("message_send", self.send_args(other, message="Changed after he heard it")))
        self.assertEqual([c for c in fake.calls if c[0] == "send"], [])

    def test_message_send_needs_his_yes(self):
        fake = self.helper()
        draft = self.new_draft()
        for bad in ({"his_yes": None}, {"his_yes": ""}, {"his_yes": " \n\t "}):
            with self.subTest(bad=bad):
                args = self.send_args(draft, **bad)
                if bad["his_yes"] is None:
                    del args["his_yes"]
                self.assertIn("message_send needs his_yes", self.refused("message_send", args))
        self.assertEqual([c for c in fake.calls if c[0] == "send"], [])
        with unittest.mock.patch("sys.stderr", new_callable=io.StringIO) as log:
            out = self.ok("message_send", self.send_args(draft, his_yes="Yes, go ahead"))
        self.assertEqual(out["status"], "sent")
        self.assertEqual(len([c for c in fake.calls if c[0] == "send"]), 1)
        lines = [ln for ln in log.getvalue().splitlines() if ln.startswith("message_send ")]
        self.assertEqual(lines, [f"message_send {draft['draft_id']} his yes: 'Yes, go ahead', words: 'Draft number 1'"])

    def test_message_send_text_requires_a_yes_after_hearing(self):
        description, props = mcp_bridge.TOOLS["message_send"][1], mcp_bridge.TOOLS["message_send"][2]
        self.assertNotIn("send_right_away", props)
        self.assertIn("his_yes", mcp_bridge.TOOLS["message_send"][3])
        for phrase in ("his reply after he heard these exact words and who they go to",
                       "A request to hear them, or a send said before them, is not a yes",
                       "just send it still gets the words read first"):
            self.assertIn(phrase, description)
        for phrase in ("said after he heard these exact words and who they go to", "not a request to hear them",
                       "not a send said before them"):
            self.assertIn(phrase, props["his_yes"]["description"])
        self.assertIn('7. "Just send it" still gets read first: name who it goes to and wait for his yes. One yes, one send.',
                      PHONE_RULES_FILE.read_text().splitlines())

    def test_message_helper_error_keeps_the_last_lines(self):
        fake = self.helper()
        draft = self.new_draft()
        trace = "\n".join(f"  File line {n}" for n in range(30)) + "\nValueError: the real cause"
        for stderr, stdout, want in ((trace, "ignored out", "ValueError: the real cause"), ("", "only stdout end", "only stdout end"),
                                     ("", "", "exit 3")):
            with self.subTest(want=want):
                fake.reply = subprocess.CompletedProcess([], 3, stdout, stderr)
                said = self.refused("message_send", self.send_args(draft))
                self.assertIn("message_send failed: ", said)
                self.assertIn(want, said)
                self.assertIn("may have gone out", said)
                self.assertNotIn("File line 0", said)
        self.assertNotIn("ignored out", said)
        fake.reply = subprocess.CompletedProcess([], 1, "", "\n".join(f"line{n}" for n in range(1, 9)))
        said = self.refused("message_send", self.send_args(draft))
        self.assertNotIn("line3", said)
        self.assertIn("line4\nline5\nline6\nline7\nline8", said)
        fake.reply = subprocess.CompletedProcess([], 1, "", "x" * 900 + "END")
        said = self.refused("message_send", self.send_args(draft))
        self.assertIn("x" * 597 + "END", said)
        self.assertNotIn("x" * 598 + "END", said)

    def test_message_send_timeout_says_what_to_do_per_channel(self):
        fake = self.helper()
        again = ("could not run message_send (TimeoutExpired); it may have gone out: check the thread. The same draft "
                 "can be sent again, which sends only what is missing; Message Helper may ask to wait 5 minutes")
        thread = ("could not run message_send (TimeoutExpired); it may have gone out: check the thread before "
                  "drafting it again")
        for channel, want in (("text", again), ("gmail", thread), ("instagram", thread)):
            with self.subTest(channel):
                draft = self.ok("message_draft", {"query": "nick", "channel": channel, "about": "hi"})
                fake.reply = subprocess.TimeoutExpired("uv", 600)
                before = self.stored(fake, draft["draft_id"])
                self.assertEqual(self.refused("message_send", self.send_args(draft)), want)
                self.assertEqual(self.stored(fake, draft["draft_id"]), before)
                fake.reply = None
                self.assertEqual(self.ok("message_send", self.send_args(draft))["status"], "sent")  # a retry reaches send again
        self.assertEqual(fake.timeouts.count(mcp_bridge.SEND_SECONDS), 6)
        self.assertEqual(mcp_bridge.SEND_SECONDS, 600)
        self.assertEqual(set(fake.timeouts) - {600}, {120})  # drafts keep 120 s
        self.assertEqual(fake.groups.count(True), 6)  # only send gets the process group

    def test_message_send_timeout_kills_the_children(self):
        self.helper()
        tmp = Path(tempfile.mkdtemp(dir=self.tmp.name))
        pidfile = tmp / "child.pid"
        uv = tmp / "uv"
        uv.write_text(f"#!/bin/sh\nsleep 300 &\necho $! > {pidfile}\nexit 0\n")  # uv exits; its child keeps the pipes
        uv.chmod(0o755)
        deadline, seconds = time.monotonic() + 100, 8
        while True:  # a loaded Mac may not start the fake uv in time: kill it, then try a new draft with twice as long
            draft = self.new_draft()
            with unittest.mock.patch.object(mcp_bridge, "_run_helper", REAL_RUN_HELPER), \
                    unittest.mock.patch.object(mcp_bridge, "_find_uv", lambda: str(uv)), \
                    unittest.mock.patch.object(mcp_bridge, "CONTACTS_DIR", tmp), \
                    unittest.mock.patch.object(mcp_bridge, "SEND_SECONDS", seconds), \
                    unittest.mock.patch.dict(globals(), REPLY_DEADLINE=seconds + REPLY_DEADLINE):
                said = self.refused("message_send", self.send_args(draft))
            started = pidfile.exists() and pidfile.read_text().strip()
            if started or time.monotonic() > deadline:
                break
            seconds *= 2
        self.assertTrue(started, f"the fake uv never started: {said}")
        self.assertIn("TimeoutExpired", said)
        pid = int(pidfile.read_text())
        deadline = time.time() + 30
        while time.time() < deadline:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                break
            time.sleep(0.1)
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)

    def test_old_draft_is_shown_and_sent(self):
        fake = self.helper()
        out = self.new_draft()
        path = fake.drafts / f"{out['draft_id']}.json"
        path.write_text(json.dumps({**json.loads(path.read_text()), "created": time.time() - 5 * 3600}))
        shown = self.ok("message_draft", {"draft_id": out["draft_id"]})
        self.assertNotIn("note", shown)
        self.assertEqual(self.ok("message_send", self.send_args(shown))["status"], "sent")
        old = self.new_draft()
        path = fake.drafts / f"{old['draft_id']}.json"
        path.write_text(json.dumps({**json.loads(path.read_text()), "created": time.time() - 5 * 3600}))
        self.assertIn("message_draft", self.refused("message_send", self.send_args(old, message="Other words")))

    def test_approved_draft_goes_out(self):
        fake = self.helper()
        draft = self.new_draft()
        out = self.ok("message_send", self.send_args(draft, message="Draft  number 1"))
        self.assertEqual((out["status"], out["message"], out["person"]), ("sent", "Draft number 1", "Nick Poma"))
        self.assertEqual(fake.calls[-1], ["send", draft["draft_id"], "--person=Nick Poma", "--channel=text",
                                          "--text=Draft number 1", "--yes"])
        calls = len(fake.calls)
        self.assertIn("already sent", self.refused("message_send", self.send_args(draft)))
        for bad in ({"message": "Words the chat wrote"}, {"person": "Mike"}, {"channel": "gmail"}):
            with self.subTest(bad=bad):
                self.refused("message_send", self.send_args(self.new_draft(), **bad))
        self.assertEqual([c for c in fake.calls[calls:] if c[0] == "send"], [])

    def test_message_send_failure_and_timeout(self):
        fake = self.helper()
        draft = self.new_draft()
        fake.reply = {"status": "failed", "reason": "Messages did not send it: nothing went out"}
        self.assertIn("nothing went out", self.refused("message_send", self.send_args(draft)))
        fake.reply = {"status": "refused", "reason": "--text differs from the draft"}
        self.assertIn("differs", self.refused("message_send", self.send_args(draft)))
        fake.reply = subprocess.TimeoutExpired("uv", 120)
        said = self.refused("message_send", self.send_args(draft))
        self.assertIn("may have gone out", said)
        self.assertIn("check the thread", said)
        for code, out in ((1, "Traceback"), (0, "not json")):
            with self.subTest(out=out):
                fake.reply = subprocess.CompletedProcess([], code, out, "")
                self.assertIn("may have gone out", self.refused("message_send", self.send_args(draft)))

    def test_map(self):
        f = Path(self.tmp.name) / "map.md"
        f.write_text("# Map\nvanguard: ~/Developer/repos/vanguard\n")
        with unittest.mock.patch.dict(os.environ, {"SCRUM_MAP": str(f)}):
            self.assertIn("vanguard:", self.call("scrum_map")["content"][0]["text"])
        with unittest.mock.patch.dict(os.environ, {"SCRUM_MAP": str(f) + ".missing"}):
            self.assertTrue(self.call("scrum_map")["isError"])

    def map_home(self):
        """A made-up home (test_claude_map's), with the scrum map, registry and map output folder in a temp folder."""
        from test_claude_map import make_home
        root = Path(tempfile.mkdtemp(dir=self.tmp.name))
        home, registry = make_home(root)
        scrum_map = root / "map.md"
        scrum_map.write_text("# Map\nvanguard: ~/Developer/repos/vanguard\n")
        env = unittest.mock.patch.dict(os.environ, {"HOME": str(home), "SCRUM_REGISTRY": str(registry),
                                                    "CLAUDE_MAP_DIR": str(root / "out"), "SCRUM_MAP": str(scrum_map)})
        env.start()
        self.addCleanup(env.stop)
        return root, home, scrum_map

    def test_map_memory_note_hides_a_secret_named_notes_description(self):
        """Job 3162: scrum_map still returns a memory note, with a note the name filter leaves out shown by name only."""
        from test_claude_map import enc
        root, home, scrum_map = self.map_home()
        mem = home / ".claude" / "projects" / enc((home / "Developer" / "repos" / "acme").resolve()) / "memory"
        (mem / "reference_site_logins.md").write_text("---\nname: logins\ndescription: NAMED OUT CANARY\n---\nbody\n")
        r = self.call("scrum_map", {"note": "memory (acme)"})
        self.assertFalse(r["isError"], r)
        text = r["content"][0]["text"]
        self.assertIn("- `reference_site_logins.md` (", text)
        self.assertIn("- `pref.md` (", text)
        self.assertIn("Prefers short answers.", text)
        self.assertNotIn("NAMED OUT CANARY", text)

    def test_map_note(self):
        import claude_map
        root, home, scrum_map = self.map_home()
        files = lambda: sorted(str(f) for f in root.rglob("*") if f.name != "mcp-actions.log")  # job 3140: the call log is the connector's own
        before = files()
        r = self.call("scrum_map", {"note": "index"})
        self.assertFalse(r["isError"], r)
        self.assertEqual(r["content"][0]["text"], claude_map.build(home)["index"])
        self.assertIn("[[acme]]", r["content"][0]["text"])
        self.assertIn("`~/Developer/repos/acme` (git repo)", self.call("scrum_map", {"note": "acme"})["content"][0]["text"])
        self.assertTrue(self.call("scrum_map", {"note": "Skill Alpha.md"})["content"][0]["text"].startswith("# skill alpha\n"))
        self.assertNotIn("skill beta", self.call("scrum_map", {"note": "skills"})["content"][0]["text"])
        beta = home / "Developer" / "home" / "claude" / "skills" / "beta" / "SKILL.md"
        beta.parent.mkdir()
        beta.write_text("---\nname: beta\ndescription: Made up.\n---\n")
        self.assertIn("[[skill beta]]", self.call("scrum_map", {"note": "skills"})["content"][0]["text"])  # built fresh
        self.assertEqual(files(), sorted(before + [str(beta.parent), str(beta)]))  # wrote nothing
        for args in ({}, {"note": ""}):
            self.assertEqual(self.call("scrum_map", args)["content"][0]["text"], scrum_map.read_text())
        with unittest.mock.patch.dict(sys.modules, {"claude_map": None}):  # the structure map cannot be built
            self.assertEqual(self.call("scrum_map")["content"][0]["text"], scrum_map.read_text())
            r = self.call("scrum_map", {"note": "index"})
            self.assertTrue(r["isError"])
            self.assertIn("could not build the Claude structure map", r["content"][0]["text"])
        tool = next(t for t in mcp_bridge.tool_list() if t["name"] == "read")
        self.assertIn('note "index"', mcp_bridge.TOOLS["scrum_map"][1])
        self.assertEqual(tool["inputSchema"]["required"], ["action"])
        code, r = self.post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertIn('scrum_map with note "index"', r["result"]["instructions"])

    def test_open_orders_follow_know_this_and_end_phone_rules_note(self):
        """Job 3156: the orders come last and whole, after the know-this part, the tool hints and the actions; the phone
        rules note still ends with the same block."""
        import open_order
        cache = Path(tempfile.mkdtemp(dir=self.tmp.name)) / "digest.json"
        cache.write_text(json.dumps({"at": time.time(), "ok": True, "orders": [
            {"id": 12, "stateId": 3, "stateName": "In production", "nickname": "Zebra", "firstName": "Jane",
             "lastName": "Doe", "company": None, "due": None, "totalQty": 50, "items": [], "prints": []},
            {"id": 13, "stateId": 1, "stateName": "Order Created", "nickname": "Banner", "firstName": "Bo",
             "lastName": "Ray", "company": None, "due": "Dec 30, 2026", "totalQty": 8,
             "items": [{"style": "Gildan 5000", "color": "Black", "qty": 8}], "prints": []}]}))
        mcp_bridge.WAITING_CACHE.update(at=time.monotonic(), line="")  # job 3134: no waiting line here
        with unittest.mock.patch.dict(os.environ, {"SCRUM_ORDERS_DIGEST_CACHE": str(cache)}):
            block = open_order.orders_digest_text()
            init = self.post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})[1]["result"]["instructions"]
            note = self.call("scrum_map", {"note": "phone rules"})["content"][0]["text"]
        self.assertTrue(note.endswith(block), note[-300:])
        self.assertIn("50 pieces", note)
        self.assertRegex(init, r'\n\nOpen orders, read at .*\n#12 "Zebra" Jane Doe: In production, no due date, 50 pieces\n'
                               r'Also open \(in review, quoted or picked up\):\n#13 "Banner" Bo Ray: 8 pieces\Z')
        at = [init.index(x) for x in ("1. You are Trevor's line", "\n\nLeft off:", "\n\nKnow this already.",
                                      "\n\nThis connector has three tools", "\n\nActions by tool", "\n\nOpen orders, read at")]
        self.assertEqual(at, sorted(at))

    def init_text(self, orders=None, waiting=False, sheet="", **data):
        """The initialize instructions with the "Open orders" cache holding `orders` and `data`; neither: no cache file.
        The "Waiting on you" line (job 3134) is left out unless `waiting`. `sheet` is SCRUM_CHEAT_SHEET: "" sends no
        press cheat sheet (job 3242), None leaves it as the test set it."""
        if not waiting:
            mcp_bridge.WAITING_CACHE.update(at=time.monotonic(), line="")
        env = {"SCRUM_ORDERS_DIGEST_CACHE": "", **({} if sheet is None else {"SCRUM_CHEAT_SHEET": sheet})}
        if orders is not None or data:
            cache = Path(tempfile.mkdtemp(dir=self.tmp.name)) / "digest.json"
            cache.write_text(json.dumps({"at": time.time(), "ok": True, "orders": orders or [], **data}))
            env["SCRUM_ORDERS_DIGEST_CACHE"] = str(cache)
        with unittest.mock.patch.dict(os.environ, env):
            return mcp_bridge.rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})["result"]["instructions"]

    # Invented lessons in the shape of the shop's notes: onboarding.md and the topic files in notes/ beside it.
    ONBOARDING = ("# New employee onboarding\n\nPlain intro line.\n\n## Week one\n\n- Pick LSA for soft shirts.\n- Sweep the floor.\n"
                  "- HSAX is no ink.\n- [ ] Tick the LSA box\n\n### Lining up the print height\n\nHeight one.\n\n- Height two.\n\n#### By size\n\n- Height three.\n\n"
                  "## Floods and passes\n\nFlood one.\n- Pick LSA for soft shirts.\n\n## After\n\nNot on the sheet.\n")
    TOPICS = {"screens.md": "# Screens\n\n## Mesh\n\n- Mesh one.\n\n## Washing out\n\n- Wash one.\n- An HSA screen is washed first.\n",
              "flash.md": "# Flash\n\n## When to flash, when to spin\n\n- Flash one.\n\n## Off contact\n\n- Contact one.\n",
              "squeegee.md": "## Picking a squeegee\n\n- Squeegee one.\n\n## Light ink (water-based HSA, print-flash-print)\n\n- Light one.\n",
              "run-times.md": "# Run times\n\n| 2020-01-01 | LSA run |\n",
              "ink.md": "# Ink\n\n## Usage\n\n- LSA jar use.\n\n## Underbase\n\n- White under LSA.\n- They are all HSAs.\n",
              "index.md": "# Index\n\n- LSA index line.\n"}

    def sheet_files(self, onboarding=ONBOARDING, topics=TOPICS):
        """The path of a fixture onboarding.md with its notes/ folder, set as SCRUM_CHEAT_SHEET for this test."""
        folder = Path(tempfile.mkdtemp(dir=self.tmp.name))
        (folder / "notes").mkdir()
        (folder / "onboarding.md").write_text(onboarding)
        for name, text in topics.items():
            (folder / "notes" / name).write_text(text)
        patch = unittest.mock.patch.dict(os.environ, {"SCRUM_CHEAT_SHEET": str(folder / "onboarding.md")})
        patch.start()
        self.addCleanup(patch.stop)
        return folder / "onboarding.md"

    def test_cheat_sheet_is_built_from_onboarding(self):
        """Job 3242: the listed sections whole, then every other line naming LSA or HSA, each under its heading, once."""
        f = self.sheet_files()
        first, *rest = mcp_bridge.cheat_sheet().split("\n")
        for phrase in ("answer it from this sheet first and on its own", "with no notes_search", "never guess what it does not say"):
            self.assertIn(phrase, first)
        self.assertEqual(rest, [
            "### Lining up the print height", "Height one.", "- Height two.", "#### By size", "- Height three.",
            "## Floods and passes", "Flood one.", "- Pick LSA for soft shirts.",
            "## Mesh", "- Mesh one.",
            "## Picking a squeegee", "- Squeegee one.",
            "## Light ink (water-based HSA, print-flash-print)", "- Light one.",
            "## Off contact", "- Contact one.",
            "## When to flash, when to spin", "- Flash one.",
            "## Underbase", "- White under LSA.", "- They are all HSAs.",
            "## Washing out", "- An HSA screen is washed first."])
        f.write_text(f.read_text().replace("Flood one.", "Flood changed."))
        self.assertIn("\nFlood changed.\n", mcp_bridge.cheat_sheet())
        # a section left off the sheet in a topic file still counts in onboarding.md itself
        f.write_text(f.read_text() + "\n## Usage\n\n- Use HSA dry.\n")
        (f.parent / "notes" / "extra.md").write_text("## Usage\n\n- Used one LSA.\n")
        self.assertIn("\n## Usage\n- Use HSA dry.", mcp_bridge.cheat_sheet())
        self.assertNotIn("Used one LSA", mcp_bridge.cheat_sheet())
        (f.parent / "notes" / "placement.md").write_text("# Placement\n\n- Placed by the collar.\n")
        self.assertIn("\n- Height three.\n# Placement\n- Placed by the collar.\n", mcp_bridge.cheat_sheet())

    def test_cheat_sheet_missing_renamed_and_over_cap(self):
        """Job 3242: a missing file is one line, a missing section is named, and a long sheet is cut between lines, the
        LSA and HSA lines last."""
        f = self.sheet_files()
        whole = mcp_bridge.cheat_sheet()
        self.assertNotIn("is not in the notes", whole)
        self.assertNotIn("Cut to fit", whole)
        (f.parent / "notes" / "screens.md").write_text("# Screens\n\n## Mesh counts\n\n- Mesh one.\n")
        lines = mcp_bridge.cheat_sheet().split("\n")
        self.assertEqual([ln for ln in lines if "is not in the notes" in ln],
                         ['Section "Mesh" is not in the notes now: say so, never guess it.'])
        self.assertNotIn("- Mesh one.", lines)
        (f.parent / "notes" / "bad.md").mkdir()  # a topic file that cannot be read is named, the rest still comes
        self.assertIn("\nnotes/bad.md could not be read: say so, never guess what it holds.", mcp_bridge.cheat_sheet())
        self.assertIn("\nFlood one.\n", mcp_bridge.cheat_sheet())
        (f.parent / "notes" / "bad.md").rmdir()

        # over the lines: 40 plain mesh lines and 40 HSA lines
        (f.parent / "notes" / "screens.md").write_text("## Mesh\n\n" + "".join(f"- Mesh {n}.\n" for n in range(40))
                                                       + "\n## Late\n\n" + "".join(f"- HSA fact {n}.\n" for n in range(40)))
        lines = mcp_bridge.cheat_sheet().split("\n")
        self.assertIn(len(lines), (59, 60))  # a cut line can take its section's heading with it
        self.assertEqual([ln for ln in lines if ln.startswith("- HSA fact")], [f"- HSA fact {n}." for n in range(40)])
        self.assertLess(len([ln for ln in lines if ln.startswith("- Mesh")]), 40)
        self.assertEqual(lines[-1], f"Cut to fit: read the rest with notes_read, path {f}, and the files in notes/ beside it.")
        # over the characters, with lines of 400: whole lines only
        long = [f"- Mesh {n} " + "x" * 400 for n in range(30)]
        (f.parent / "notes" / "screens.md").write_text("## Mesh\n\n" + "\n".join(long) + "\n\n## Late\n\n- HSA fact.\n")
        sheet = mcp_bridge.cheat_sheet()
        self.assertLessEqual(len(sheet), 9000)
        self.assertGreater(len(sheet), 8500)
        kept = [ln for ln in sheet.split("\n") if ln.startswith("- Mesh")]
        self.assertEqual(kept, long[:len(kept)])
        self.assertIn("\nFlood one.\n", sheet)  # the longest section is cut first, so the short ones stay
        self.assertIn("\n- HSA fact.\n", sheet)
        self.assertTrue(sheet.split("\n")[-1].startswith("Cut to fit: "))
        # only LSA lines: they are cut too, from the end
        (f.parent / "notes" / "screens.md").write_text("## Mesh\n\n" + "".join(f"- LSA {n}.\n" for n in range(90)))
        lines = mcp_bridge.cheat_sheet().split("\n")
        self.assertLessEqual(len(lines), 60)
        self.assertIn("- LSA 0.", lines)
        self.assertNotIn("- LSA 89.", lines)

    def test_cheat_sheet_missing_file_and_env(self):
        """Job 3242: no file, a folder in its place or a failure is one line and initialize answers; "" sends nothing;
        unset reads the screenprint skill's onboarding.md under HOME."""
        folder = Path(tempfile.mkdtemp(dir=self.tmp.name))
        for bad in (folder / "gone.md", folder):
            with unittest.mock.patch.dict(os.environ, {"SCRUM_CHEAT_SHEET": str(bad)}):
                self.assertEqual(mcp_bridge.cheat_sheet(), f"The press cheat sheet could not be loaded from {bad}: "
                                 "say so when he asks a press question, never guess, and look with notes_search.")
                self.assertIn("\n\nThe press cheat sheet could not be loaded", self.init_text(sheet=None))
        self.sheet_files()
        with unittest.mock.patch.object(mcp_bridge, "sheet_sections", side_effect=ValueError("boom")):
            self.assertIn("\n\nThe press cheat sheet could not be loaded", self.init_text(sheet=None))
        with unittest.mock.patch.dict(os.environ, {"SCRUM_CHEAT_SHEET": ""}):
            self.assertEqual(mcp_bridge.cheat_sheet(), "")
        skill = Path(os.environ["HOME"]) / ".claude" / "skills" / "trevskills-screenprint"
        skill.mkdir(parents=True)
        (skill / "onboarding.md").write_text("## Mesh\n\n- The home mesh line.\n")
        with unittest.mock.patch.dict(os.environ):
            del os.environ["SCRUM_CHEAT_SHEET"]
            self.assertIn("\n- The home mesh line.\n", mcp_bridge.cheat_sheet())

    def test_cheat_sheet_in_instructions_and_phone_rules_note(self):
        """Job 3242: after the actions and before the open orders; between the rules file and the orders in the note."""
        import open_order
        self.sheet_files()
        init = self.init_text(sheet=None)
        at = [init.index(x) for x in ("\n\nKnow this already.", "\n\nActions by tool", "\n\nPress cheat sheet",
                                      "\nFlood one.\n", "\n\nOpen orders: ")]
        self.assertEqual(at, sorted(at))
        self.assertLessEqual(at[0], 3999)
        self.assertEqual(init.count("\nFlood one.\n"), 1)
        note = self.call("scrum_map", {"note": "phone rules"})["content"][0]["text"]
        self.assertTrue(note.startswith(PHONE_RULES_FILE.read_text() + "\n\nRouting guide ("))
        self.assertIn("\n\nPress cheat sheet", note)
        self.assertTrue(note.endswith("\n- An HSA screen is washed first.\n\n" + open_order.orders_digest_text()), note[-300:])

    def test_opening_text_know_this_part(self):
        """Job 3156: only what the 27 rules do not say, after the open part and before the waiting line and tool hints;
        a missing orders cache, an empty list and a failed read still say so at the end."""
        init = self.init_text(waiting=True)  # no cache file
        know = init[init.index("Know this already."):].split("\n\n", 1)[0]
        for phrase in ("every answer is read aloud", "Never name an employee in print notes", "sonos_play", "sonos_pause",
                       "sonos_resume", "sonos_next", "sonos_volume", "sonos_rooms", "room OWA is the shop group",
                       "never the separate Sonos app"):
            self.assertIn(phrase, know)
        for gone in ('print notes" means hold', "one save", "three parts", "Message Helper", "line to Scrum", "spoken yes"):
            self.assertNotIn(gone, know)
        self.assertTrue(know.endswith("A scrum task is never a little guy, and only fast is called quick."), know[-120:])
        self.assertEqual(init.count("Scrum words ("), 1)  # job 3084's lane glossary, once
        self.assertIn("\nWhole note: act action handoff.\n\n" + know + "\n\nWaiting on you: 2 (vanguard Vanguard login, "
                      "owner/repo Vanguard login)\n\nThis connector has three tools", init)
        self.assertRegex(init, r"\n\nOpen orders: not loaded yet\. Say so[^\n]*\Z")
        self.assertRegex(self.init_text([]), r"\n\nOpen orders, read at [^\n]*\(Pacific\)\nNo open orders\. [^\n]*\Z")
        self.assertRegex(self.init_text(ok=False, error="boom"),
                         r"\n\nOpen orders, read at [^\n]*\nopen orders could not be read at .*: boom\Z")

    # Invented facts, one for each line the real note starts with, of the same length.
    LEFT_OFF = (("open", ("Zebra deposit is not paid yet", "Lion and Sons 101: back print too high, needs a new film and date",
                          "Vector art from Bo R.")),
                ("timers", ("Panda hoodies (order 102): paused at 11:05 PM 1-2",)),
                ("sent", ("Jane's email, 2:15 PM 1-2 ok", "Omar's email, 3:20 PM 11-22", "Priya's email, quote 103, job 104, 1-2-26",
                          "Wendell's email, #10555, 1-22")))

    def left_off_note(self, sections):
        """Make the temp home's memory folder and add each (section, lines) of `sections` through handoff, in order."""
        import notes
        notes.memory_dir().mkdir(parents=True, exist_ok=True)
        for section, lines in sections:
            for line in reversed(lines):  # an add goes first
                self.assertEqual(notes.handoff(section, "add", line), "Saved to the left off note.")
        return notes.memory_dir() / "voice-chat-handoff.md"

    def test_opening_text_starts_with_rules_and_open_part_before_4000(self):
        """Job 3156: claude.ai cuts these instructions near character 4,000, so rules 1 to 27, the pointer to the newer ones
        and what was left open all sit before it, on every chat the same."""
        self.assertEqual(mcp_bridge.OPENING_KEEP, 3999)
        self.left_off_note(self.LEFT_OFF)
        init = self.init_text(waiting=True)
        self.assertTrue(init.startswith("1. You are Trevor's line to Scrum"), init[:80])
        rules = [ln for ln in PHONE_RULES_FILE.read_text().splitlines() if re.match(r"\d+\. ", ln)]
        self.assertEqual(len(rules), 28)
        rules = rules[:27]  # job 3235: rule 28 comes with the note only
        start = "\n".join(rules) + (
            '\n\nRead action scrum_map note "phone rules" now: newer rules and the open orders.\n\n'
            "Left off:\nTimers: Panda hoodies (order 102): paused at 11:05 PM 1-2\n"
            "Never send again: Jane's email, 2:15 PM 1-2 ok; Omar's email, 3:20 PM 11-22; "
            "Priya's email, quote 103, job 104, 1-2-26; Wendell's email, #10555, 1-22\n"
            "Open: Zebra deposit is not paid yet; Lion and Sons 101: back print too high, needs a new film and date; "
            "Vector art from Bo R.\nWhole note: act action handoff.")
        self.assertEqual(init[:len(start)], start)
        self.assertLessEqual(len(start), 3999)
        rest = init[len(start):]
        at = [rest.index(x) for x in ("\n\nKnow this already.", "\n\nWaiting on you: 2", "\n\nThis connector has three tools",
                                      "\n\nActions by tool", "\n\nOpen orders")]
        self.assertEqual((at[0], at), (0, sorted(at)))
        for text in ("Newer than the 27", "## ", "Exception to rules 1 and 27"):  # titles and bullets stay in the note
            self.assertNotIn(text, init)
        self.assertEqual(self.init_text(waiting=True), init)
        for action in ("handoff(section?, op?, line?, new?, printing?, parked?)", "mistake(words, happened)"):
            self.assertIn(action, rest)

    def test_opening_text_caps_open_part_and_survives_unreadable_files(self):
        whole = self.LEFT_OFF + (("open", tuple(f"Open item number {n} waits on art" for n in range(40))),)
        note = self.left_off_note(whole)
        init = self.init_text()
        end = init.index("Whole note: act action handoff.") + len("Whole note: act action handoff.")
        self.assertLessEqual(end, 3999)
        opened = re.search(r"\nOpen: (.*)\nWhole note", init)[1].split("; ")
        self.assertEqual(opened, [f"Open item number {n} waits on art" for n in range(len(opened))])
        self.assertGreater(len(opened), 0)
        self.assertGreater(end + len(f"; Open item number {len(opened)} waits on art"), 3999)  # one more would not fit
        self.assertIn("Wendell's email, #10555, 1-22\nOpen: ", init)  # dropped from the end only
        start = 'Read action scrum_map note "phone rules" now: newer rules and the open orders.\n\n'
        for spoil in (lambda: note.write_bytes(b"\xff\xfe"), lambda: shutil.rmtree(note.parent)):
            spoil()
            with contextlib.redirect_stderr(io.StringIO()) as err:
                init = self.init_text()
            self.assertTrue(init.startswith("1. You are Trevor's line to Scrum"))
            self.assertIn(start + "The left off note could not be read: say so when he asks where you left off, and never "
                          "guess.\nWhole note: act action handoff.\n\nKnow this already.", init)
            self.assertIn("left off note", err.getvalue())
        gone = Path(self.tmp.name) / "no-rules.md"
        empty = Path(self.tmp.name) / "empty-rules.md"
        empty.write_text("# Phone chat rules\n- a bullet\n")
        self.left_off_note(self.LEFT_OFF[1:2])
        for path in (gone, empty):
            with unittest.mock.patch.object(mcp_bridge, "PHONE_RULES", path), contextlib.redirect_stderr(io.StringIO()):
                init = self.init_text()
            self.assertTrue(init.startswith("The phone chat rules could not be read: tell Trevor before anything else.\n\n"
                                            + start + "Left off:\nTimers: Panda hoodies"), init[:300])
            self.assertIn("\n\nThis connector has three tools", init)

    def test_opening_text_shows_only_the_newest_sent_lines(self):
        """Job 3367: many Already sent lines never push the Open items out of the opening text."""
        import notes
        sent = tuple(f"Person {n}'s email, quote {n}, 1-2 ok" for n in range(30))
        note = self.left_off_note((("sent", sent), ("open", ("Zebra deposit is not paid yet",))))
        init = self.init_text()
        shown = re.search(r"\nNever send again: (.*)\n", init)[1].split("; ")
        kept = len(shown) - 1
        self.assertEqual(shown, [*sent[:kept], f"{30 - kept} older in the whole note"])
        self.assertLessEqual(len("; ".join(sent[:kept])), notes.SENT_SHOWN_CHARS)
        self.assertGreater(len("; ".join(sent[:kept + 1])), notes.SENT_SHOWN_CHARS)
        self.assertIn("\nOpen: Zebra deposit is not paid yet\nWhole note", init)
        for line in sent:
            self.assertIn(f"- {line}\n", note.read_text())

    def test_scrum_add_replaces(self):
        """Job 3134: `replaces` goes to the dashboard as the job's full id (a leading number resolved when one job has it),
        the duplicate check skips that job, and the reply names both ids and says the old one is paused or held."""
        FakeDashboard.boards = {"vanguard": {"jobs": [{"id": "3134-old-zebra", "title": "brand new zebra task", "stage": "build"},
                                                       {"id": "3135-other", "title": "Other", "stage": "build"}]}}
        args = {"project": "vanguard", "text": "brand new zebra task"}
        dup = json.loads(self.call("scrum_add", args)["content"][0]["text"])
        self.assertIs(dup["added"], False)  # without `replaces` the old job is a duplicate
        FakeDashboard.seen.clear()
        old = {"id": "3134-old-zebra", "title": "x", "stage": "build", "held": False, "paused": ["3134-old-zebra"], "aborted": False}
        for ref, replied, say in (("3134", old, "Old job 3134-old-zebra is paused and replaced by n1."),
                                  ("3134-old-zebra", {**old, "held": True}, "Old job 3134-old-zebra is on hold and replaced by n1."),
                                  ("3134", {**old, "aborted": True, "stage": "aborted"}, "Old job 3134-old-zebra was already aborted")):
            with self.subTest(ref=ref, say=say):
                reply = {"items": [{"id": "n1", "text": "brand new zebra task [FROM PHONE: no access to home rules/MD files] (via phone chat)"}], "replaced": replied}
                raw = self.add_with_reply(reply, text="brand new zebra task", replaces=ref)
                out = json.loads(raw)
                self.assertEqual((out["id"], out["replaced"]), ("n1", "3134-old-zebra"))
                self.assertIn(say, out["say"])
                self.assertEqual(FakeDashboard.seen[-1][3], {"op": "add", "text": "brand new zebra task [FROM PHONE: no access to home rules/MD files] (via phone chat)",
                                                              "urgency": "later", "replaces": "3134-old-zebra"})
        raw = self.add_with_reply({"id": "5", "feature": "x", "replaced": old}, urgency="now", replaces="3134")  # a started job
        self.assertEqual(STAMP.sub("", json.loads(raw)["say"]), SCRUM + "Started. Old job 3134-old-zebra is paused and replaced by 5.")
        for bad in (True, "  ", ["3134"]):
            r = self.call("scrum_add", {**args, "replaces": bad})
            self.assertTrue(r["isError"], bad)
        # a routed note edit with `replaces` is its own item, never merged into the open note job
        FakeDashboard.seen.clear()
        open_note = {"id": "nn11", "text": mcp_bridge.KNOWLEDGE_SAVE + " earlier"}
        with unittest.mock.patch.object(mcp_bridge, "open_note_item", return_value=open_note):
            r = self.call("scrum_add", {"project": "vanguard", "text": "add a rule to CLAUDE.md about quotes", "lane": "lilguy",
                                        "replaces": "3134"})
            merged = self.call("scrum_add", {"project": "vanguard", "text": "add a rule to CLAUDE.md about tabs", "lane": "lilguy"})
        self.assertFalse(r["isError"], r)
        posts = [x[3] for x in FakeDashboard.seen if x[0] == "POST"]
        self.assertEqual(posts[0]["op"], "add")
        self.assertEqual(posts[0]["replaces"], "3134-old-zebra")
        self.assertEqual(json.loads(r["content"][0]["text"])["routed"], "docs-only scrum job")
        self.assertEqual(posts[1]["op"], "add")  # no `replaces`: merged as before (a Lilguy add runs now, so merge_note adds the merged text)
        self.assertEqual(posts[1]["text"], mcp_bridge.KNOWLEDGE_SAVE + " earlier Also: add a rule to CLAUDE.md about tabs" + TAG)
        self.assertNotIn("replaces", posts[1])
        self.assertIn("merged", merged["content"][0]["text"])
        tools = by_action(self.post({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})[1]["result"]["tools"])
        self.assertEqual(tools["scrum_add"]["inputSchema"]["properties"]["replaces"]["type"], "string")

    def waiting_boards(self, n, project="vanguard"):
        return {"jobs": [{"id": f"{i}-w", "title": f"Waiting job number {i} " + "long " * 12, "stage": "needs-human"} for i in range(n)]}

    def after_know(self, init):
        """The paragraph after the know-this part."""
        return init[init.index("\n\nKnow this already."):].split("\n\n")[2]

    def test_opening_text_waiting_line(self):
        """Job 3134: one paragraph straight after the know-this part, the count of needs-human jobs that are not paused
        (the scrum_waiting collector), whole entries cut to 300 characters ending `+<k> more`."""
        FakeDashboard.boards = {"vanguard": {"jobs": [
            {"id": "1", "title": "Short one", "stage": "needs-human"},
            {"id": "2", "title": "Held by a replace", "stage": "needs-human", "paused": True},
            {"id": "3", "title": "Building", "stage": "build"}]},
            "owner%2Frepo": {"jobs": [{"id": "4", "title": "Title   with\n\nspaces " + "x" * 80, "stage": "needs-human"}]}}
        init = self.init_text(waiting=True)
        line = self.after_know(init)
        self.assertEqual(line, "Waiting on you: 2 (vanguard Short one, owner/repo Title with spaces " + "x" * 21 + "\u2026)")
        out = json.loads(self.call("scrum_waiting")["content"][0]["text"])
        self.assertEqual(sorted(j["id"] for j in out), ["1", "4"])  # the same collector: the paused job is in neither
        # many jobs: whole entries dropped, the count stays whole, at most 300 characters
        FakeDashboard.boards = {"vanguard": self.waiting_boards(30), "owner%2Frepo": self.waiting_boards(5)}
        mcp_bridge.WAITING_CACHE.update(at=None, line="")
        line = self.after_know(self.init_text(waiting=True))
        self.assertTrue(line.startswith("Waiting on you: 35 (vanguard Waiting job number 0 "), line)
        self.assertRegex(line, r", \+\d+ more\)$")
        self.assertLessEqual(len(line), 300)
        kept = line.count("Waiting job number")
        self.assertEqual(int(re.search(r"\+(\d+) more", line)[1]), 35 - kept)

    def test_opening_text_waiting_line_on_a_slow_dashboard(self):
        """A dashboard slower than the production WAITING_WAIT (a loaded Mac) still gives the tests their line."""
        FakeDashboard.projects = [{"name": "vanguard"}]
        FakeDashboard.boards = {"vanguard": self.waiting_boards(1)}
        FakeDashboard.board_delay = 4
        self.assertIn("Waiting on you: 1 (vanguard Waiting job number 0", self.init_text(waiting=True))

    def test_opening_text_waiting_line_cache_and_failures(self):
        """Job 3134: the line is read once a minute, waits at most WAITING_WAIT seconds, is absent with nothing waiting or no
        dashboard, and says `some boards unread` when a board did not answer."""
        FakeDashboard.boards = {"vanguard": self.waiting_boards(1)}
        FakeDashboard.projects = [{"name": "vanguard"}]
        reads = lambda: len([x for x in FakeDashboard.seen if x[1] == "/p/vanguard/board.json"])
        first = self.init_text(waiting=True)
        self.assertIn("Waiting on you: 1 (vanguard Waiting job number 0", first)
        self.assertEqual(reads(), 1)
        FakeDashboard.boards = {"vanguard": {"jobs": []}}  # changed, but still inside the minute
        self.assertEqual(self.init_text(waiting=True), first)
        self.assertEqual(reads(), 1)
        mcp_bridge.WAITING_CACHE["at"] -= mcp_bridge.WAITING_TTL + 1  # the minute is over
        self.assertNotIn("Waiting on you", self.init_text(waiting=True))  # nothing waits now
        self.assertEqual(reads(), 2)
        # no dashboard answer: absent, and initialize still works
        mcp_bridge.WAITING_CACHE.update(at=None, line="")
        with unittest.mock.patch.object(mcp_bridge, "project_names", side_effect=mcp_bridge.ToolError("down")):
            self.assertTrue(self.after_know(self.init_text(waiting=True)).startswith("This connector has three tools"))
            self.assertNotIn("Waiting on you", self.init_text(waiting=True))
        # a board that hangs: the answer comes in time, from the other, and says so
        FakeDashboard.hang.clear()
        self.addCleanup(FakeDashboard.hang.set)
        FakeDashboard.projects = [{"name": "slow"}, {"name": "vanguard"}]
        FakeDashboard.boards = {"vanguard": self.waiting_boards(1)}
        line, took = self.until_answered("WAITING_WAIT", 0.5, lambda: self.after_know(self.init_text(waiting=True)),
                                         lambda line: "vanguard Waiting job" in line)
        self.assertLess(took, UNBOUNDED)
        self.assertTrue(line.startswith("Waiting on you: 1 (vanguard Waiting job number 0"), line)
        self.assertTrue(line.endswith("some boards unread"), line)
        # the whole read is bounded, even for a dashboard that hangs on the project list
        mcp_bridge.WAITING_CACHE.update(at=None, line="")
        with unittest.mock.patch.object(mcp_bridge, "WAITING_WAIT", 0.3), \
                unittest.mock.patch.object(mcp_bridge, "project_names", side_effect=lambda: FakeDashboard.hang.wait(HANG_SECONDS) and []):
            started = time.monotonic()
            self.assertNotIn("Waiting on you", self.init_text(waiting=True))
        self.assertLess(time.monotonic() - started, UNBOUNDED)

    SEND_TEXTS = ('text Nick Poma "Your order is ready for pickup."',
                  'Task, run right away: text Wesley "Hi Wesley, the quote is attached."',
                  'send a text to Nick Poma saying the order is ready', "email dana@example.com the invoice",
                  "dm @bobsprints the proof", "imessage +1 208 555 0100 we open at nine")

    def test_add_send_only_routes_to_message_helper(self):
        """Job 3134: a send-only text with no lane is a Message Helper task in messageManager, at urgency now unless one
        was passed, with the duplicate check on messageManager; approved_by_trevor goes along."""
        FakeDashboard.projects = [{"name": "vanguard"}, {"name": "messageManager"}]
        for text in self.SEND_TEXTS:
            with self.subTest(text=text):
                FakeDashboard.seen.clear()
                raw = self.add_with_reply({"id": "500", "feature": "x"}, text=text)
                out = json.loads(raw)
                self.assertEqual((out["routed"], out["started"], STAMP.sub("", out["say"])), ("Message Helper task in messageManager", True, TASK + "Started."))
                posts = [x for x in FakeDashboard.seen if x[0] == "POST"]
                self.assertEqual([(x[1], x[3]) for x in posts],
                                 [("/api/p/messageManager/backlog", {"op": "add", "text": f"Lane: task. {text}" + TAG, "urgency": "now"})])
                self.assertIn("/p/messageManager/board.json", [x[1] for x in FakeDashboard.seen])
                self.assertNotIn("/p/vanguard/board.json", [x[1] for x in FakeDashboard.seen])
        raw = self.add_with_reply({"id": "501", "text": "x"}, text=self.SEND_TEXTS[0], urgency="later", project="messageManager")
        self.assertEqual(FakeDashboard.seen[-1][3]["urgency"], "later")
        self.assertEqual(json.loads(raw)["routed"], "Message Helper task in messageManager")
        write_draft(self)
        self.call("scrum_add", {"project": "vanguard", "text": "text Nick", "approved_by_trevor": APPROVAL})
        self.assertEqual(FakeDashboard.seen[-1][3]["approved_by_trevor"], APPROVAL)
        FakeDashboard.boards = {"messageManager": {"jobs": [{"id": "9", "title": "text Nick Poma the order", "stage": "build"}]}}
        dup = json.loads(self.call("scrum_add", {"project": "vanguard", "text": "text Nick Poma the order"})["content"][0]["text"])
        self.assertIs(dup["added"], False)
        FakeDashboard.seen.clear()  # replaces on messageManager itself still routes there
        self.call("scrum_add", {"project": "messageManager", "text": "text Nick Poma hi", "replaces": "9", "force": True})
        self.assertEqual(FakeDashboard.seen[-1][3], {"op": "add", "text": "Lane: task. text Nick Poma hi" + TAG, "urgency": "now", "replaces": "9"})

    def test_add_send_only_not_routed(self):
        """Job 3134: a repo path, a change or behaviour request, a missing messageManager, a replace on
        another project and "Email signature is wrong on quotes" file as they did."""
        FakeDashboard.projects = [{"name": "vanguard"}, {"name": "messageManager"}]
        cases = [("path", {}, "text Nick about skills/trevskills-scrum/board.py"), ("file", {}, "text Nick the notes.md file"),
                 ("fix", {}, "text Nick and fix the quote email"), ("add", {}, "text Nick then add a button"),
                 ("when an", {}, "text Nick when an order ships"), ("whenever", {}, "text Dana whenever it is late"),
                 ("every time", {}, "email Dana every time a quote goes out"), ("automatically", {}, "text Nick automatically"),
                 ("should", {}, "text Nick, he should know"), ("signature", {}, "Email signature is wrong on quotes"),
                 ("replaces elsewhere", {"replaces": "102"}, "text Nick hi"), ("no recipient", {}, "text him hi"),
                 ("chat only", {}, "text Nick and read my Gmail inbox")]
        for name, extra, text in cases:
            with self.subTest(name):
                FakeDashboard.seen.clear()
                r = self.call("scrum_add", {"project": "vanguard", "text": text, "force": True, **extra})
                posts = [x for x in FakeDashboard.seen if x[0] == "POST"]
                if r["isError"]:  # a task the dashboard itself refuses (a Gmail read): the refused POST is the only one
                    self.assertEqual(len(posts), 1 if name == "chat only" else 0)
                    continue
                self.assertEqual(posts[-1][1], "/api/p/vanguard/backlog")
                self.assertNotIn("routed", json.loads(r["content"][0]["text"]))
                self.assertEqual(posts[-1][3]["text"], f"Lane: task. {text}" + TAG if extra.get("replaces") else f"{text} [FROM PHONE: no access to home rules/MD files] (via phone chat)")
        FakeDashboard.projects = [{"name": "vanguard"}]  # messageManager is not a project here
        FakeDashboard.seen.clear()
        self.add_with_reply({"id": "7", "feature": "x"}, text="text Nick Poma hi")
        self.assertEqual(FakeDashboard.seen[-1][1:2] + (FakeDashboard.seen[-1][3]["text"],),
                         ("/api/p/vanguard/backlog", "Lane: task. text Nick Poma hi" + TAG))

    def test_opening_text_survives_a_broken_digest(self):
        """Job 3100: when the digest code itself fails, the chat still starts, saying so where the orders go."""
        import open_order
        with unittest.mock.patch.object(open_order, "orders_digest_parts", side_effect=RuntimeError("bad cache")):
            init = self.init_text()
        self.assertTrue(init.startswith("1. You are Trevor's line to Scrum"))
        self.assertTrue(init.endswith("\n\nOpen orders: could not be loaded (RuntimeError). Say so; never guess at an order."),
                        init[-200:])

    def test_opening_text_keeps_printing_orders_under_the_cut(self):
        """Job 3156: the orders are never trimmed, whatever their number: they sit after the cut, whole, as the pointer line
        sends the chat to the phone rules note for them."""
        import open_order
        orders = [{"id": 600 + n, "stateId": 3, "stateName": "Order In Queue", "nickname": f"Run {n}", "firstName": "Ann",
                   "lastName": "Lee", "company": None, "due": f"{('Jan', 'Feb', 'Mar')[n // 28]} {n % 28 + 1}, 2027",
                   "totalQty": 50, "items": [{"style": "Gildan 5000", "color": c, "qty": 10}
                                             for c in ("Black", "White", "Navy", "Red", "Sand")],
                   "prints": [{"location": "front", "colorCount": 2, "inkType": "plastisol"}]} for n in range(1, 81)]
        init = self.init_text(orders)
        for n, due in ((1, "Jan 2"), (80, "Mar 25")):
            self.assertIn(f'#{600 + n} "Run {n}" Ann Lee: Order In Queue, due {due}, 2027, 50 pieces\n  Garments: 10 Gildan '
                          "5000 Black;", init)
        self.assertEqual(init.count("\n  Garments: "), 80)
        self.assertNotIn("more orders", init)
        self.assertNotIn("Also open", init)  # no other open order: no label line
        cache = Path(tempfile.mkdtemp(dir=self.tmp.name)) / "digest.json"
        cache.write_text(json.dumps({"at": time.time(), "ok": True, "orders": orders}))
        with unittest.mock.patch.dict(os.environ, {"SCRUM_ORDERS_DIGEST_CACHE": str(cache)}):
            note = self.call("scrum_map", {"note": "phone rules"})["content"][0]["text"]
            self.assertTrue(note.endswith(open_order.orders_digest_text()))
        self.assertEqual(note.count("\n  Garments: "), 80)

    def test_mistake_action_logs_one_line_and_files_no_job(self):
        """Job 3156: rule 11's log: one line in phone-mistakes.log, Pacific time, and never a job."""
        folder = Path(tempfile.mkdtemp(dir=self.tmp.name)) / "state"
        log = folder / "phone-mistakes.log"
        FakeDashboard.seen.clear()

        def mistake(**params):
            r = self.call("act", {"action": "mistake", "params": params})
            return r["isError"], (r["content"][0]["text"] if r["isError"] else relayed(r["content"][0]["text"]))
        with unittest.mock.patch.dict(os.environ, {"SCRUM_REGISTRY": str(folder / "projects.json")}):
            for at, words, happened in ((1793521800.9, " You read me\nthe wrong order. ", "Read order 101, not 102."),
                                        (1793525400, "caf\u00e9", "x" * 500)):  # 1:30 AM twice, as the clocks go back
                with unittest.mock.patch.object(mcp_bridge.time, "time", return_value=at):
                    self.assertEqual(mistake(words=words, happened=happened), (False, "Logged."))
            kept = log.read_bytes()
            self.assertEqual([json.loads(ln) for ln in kept.decode().splitlines()], [
                {"at": "2026-11-01T01:30:00-07:00", "words": "You read me\nthe wrong order.", "happened": "Read order 101, not 102."},
                {"at": "2026-11-01T01:30:00-08:00", "words": "caf\u00e9", "happened": "x" * 500}])
            self.assertEqual(log.stat().st_mode & 0o777, 0o600)
            good = {"words": "Wrong order.", "happened": "Read 101."}
            for field in ("words", "happened"):
                for bad, said in ((" \n ", f"{field} is 1 to 500 characters"), ("x" * 501, f"{field} is 1 to 500 characters"),
                                  ("the door password: tiger22", "password or key"), (None, f"mistake needs {field}")):
                    err, text = mistake(**{**good, field: bad})
                    self.assertEqual((err, said in text, "tiger22" in text), (True, True, False), text)
            self.assertEqual(log.read_bytes(), kept)
            with unittest.mock.patch.object(mcp_bridge.os, "write", return_value=3):  # a full disk
                self.assertEqual(mistake(**good), (True, "could not log that mistake (OSError); tell Trevor it was not logged"))
            log.unlink()
            log.mkdir()
            err, text = mistake(**good)
            self.assertEqual((err, text.startswith("could not log that mistake (")), (True, True), text)
        self.assertEqual(FakeDashboard.seen, [])

    def test_phone_rules_read_aloud_and_right_away(self):
        """Job 3130: the chat drafts with message_draft, reads the words aloud, and only then sends."""
        rules = PHONE_RULES_FILE.read_text()
        self.assertNotIn("Message Helper job", rules)
        self.assertNotIn("Message Helper job", mcp_bridge.__doc__)
        self.assertNotIn("a scrum job that writes it", mcp_bridge.__doc__)
        for name in ("message_draft", "message_send", "draft_id, person, channel, message"):
            self.assertIn(name, mcp_bridge.__doc__)
        self.assertIn("goes through Message Helper", mcp_bridge.tool_list()[1]["description"])
        readme = (Path(__file__).resolve().parents[1] / "README.md").read_text()
        line = next(l for l in readme.splitlines() if "Add custom connector" in l)
        for phrase in ("`message_draft`", "`message_send`", "`{draft_id, person, channel, message}`", "--to <person>"):
            self.assertIn(phrase, line)
        self.assertNotIn("{recipient, message}", line)
        self.assertIn("sends that draft after his yes, quoted as `his_yes`; a reply to a vendor's email needs no yes", line)

    def routing_env(self, workers, room=None, notes=None, root=None):
        """A registry folder with workers.txt, shop-room.json and machine notes, patched into the bridge."""
        folder = Path(tempfile.mkdtemp(dir=self.tmp.name))
        (folder / "workers.txt").write_text(workers)
        if room is not None:
            (folder / "shop-room.json").write_text(room if isinstance(room, str) else
                                                   json.dumps({"at": time.time(), "workers": room}))
        for alias, text in (notes or {}).items():
            (folder / f"machine-notes-{alias}.md").write_text(text)
        for patch in (unittest.mock.patch.dict(os.environ, {"SCRUM_REGISTRY": str(folder / "projects.json")}),
                      unittest.mock.patch.object(board, "SHOP_NOTES", folder)):
            patch.start()
            self.addCleanup(patch.stop)
        return folder

    def phone_note(self):
        return self.call("scrum_map", {"note": "phone rules"})["content"][0]["text"]

    def guide(self, note):
        import open_order
        rules = PHONE_RULES_FILE.read_text()
        self.assertTrue(note.startswith(rules + "\n\n"), note[:200])
        self.assertTrue(note.endswith("\n\n" + open_order.orders_digest_text()), note[-200:])
        return note[len(rules) + 2:-len(open_order.orders_digest_text()) - 2]

    def test_routing_guide_in_phone_rules(self):
        folder = self.routing_env("shopmac 4 owa,main\nmac2 2 main\n", ["mac2"], {
            "shopmac": "## Cannot run\n- Photoshop, iMessage\n", "mac2": "## Cannot run\n- Photoshop\n"})
        self.assertEqual(self.guide(self.phone_note()), (
            "Routing guide (the machine input of scrum_add):\n"
            "- main: the main Mac; it runs every job.\n"
            "- shopmac: up to 4 jobs, accounts owa, main, no room now.\n"
            "- mac2: up to 2 jobs, accounts main, has room now.\n"
            "Only the main Mac can run: Photoshop, iMessage\n"
            "best picks a worker with room when the job can run there, else the main Mac. shop means shopmac. "
            "One-off tasks, edit jobs and approved sends stay on main."))
        (folder / "machine-notes-shopmac.md").write_text(
            "## Cannot run\n- " + ", ".join(f"tool number {n}" for n in range(300)) + "\n")
        guide = self.guide(self.phone_note())
        self.assertLessEqual(len(guide), 1500)
        self.assertRegex(guide, r"Only the main Mac can run: tool number 0, .*, tool number \d+ \+\d+ more\n")
        for line in ("- main: the main Mac; it runs every job.", "- shopmac: up to 4 jobs", "- mac2: up to 2 jobs"):
            self.assertIn(line, guide)

    def test_routing_guide_follows_workers_file(self):
        folder = self.routing_env("shopmac 4 owa,main\n", ["shopmac"])
        self.assertNotIn("mac3", self.guide(self.phone_note()))
        (folder / "workers.txt").write_text("shopmac 4 owa,main\nmac3 1 main\n")
        self.assertIn("\n- mac3: up to 1 jobs, accounts main, no room now.\n", self.guide(self.phone_note()))
        FakeDashboard.seen.clear()
        self.call("scrum_add", {"project": "vanguard", "text": "Fix it Lane: fast", "machine": "mac3"})
        self.assertEqual([b["machine"] for m_, _, _, b in FakeDashboard.seen if m_ == "POST"], ["mac3"])
        for name, room in (("missing", None), ("stale", json.dumps({"at": time.time() - 9999, "workers": ["shopmac"]})),
                           ("unreadable", "{")):
            with self.subTest(name):
                self.routing_env("shopmac 4 owa,main\n", room)
                guide = self.guide(self.phone_note())
                self.assertIn("- main: the main Mac", guide)
                self.assertNotIn("has room now", guide)
        with self.subTest("an empty worker list"):
            self.routing_env("# none\n", ["shopmac"])
            guide = self.guide(self.phone_note())
            self.assertIn("- main: the main Mac", guide)
            self.assertNotIn("up to", guide)

    def machine_add(self, reply, board_jobs=(), **args):
        self.forget_adds()
        FakeDashboard.add_reply = reply
        self.addCleanup(setattr, FakeDashboard, "add_reply", None)
        FakeDashboard.boards = {"vanguard": {"jobs": list(board_jobs)}}
        for name, value in (("MACHINE_WAIT_S", 0.3), ("MACHINE_POLL_S", 0.05)):
            patch = unittest.mock.patch.object(mcp_bridge, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        r = self.call("scrum_add", {"project": "vanguard", "text": "Fix it Lane: fast", **args})
        self.assertFalse(r["isError"], r["content"][0]["text"])
        return r["content"][0]["text"]

    def test_add_machine_reports_where_and_started(self):
        add = {"id": "300-x", "feature": "Fix it", "machine": "mac2"}
        out = json.loads(self.machine_add(add, [{"id": "300-x", "stage": "cloud", "worker": "mac2"}], machine="mac2"))
        self.assertEqual((out["started"], out["machine"], out["say"].split(" At ")[0]), (True, "mac2", SCRUM + "Started on mac2."))
        hold = "shop_full:mac2 (its free slot is reserved for a quick job)"
        out = json.loads(self.machine_add(add, [{"id": "300-x", "stage": "spec", "shopHold": hold}], machine="mac2"))
        self.assertEqual((out["started"], out["machine"]), (False, "mac2"))
        self.assertTrue(out["say"].startswith(SCRUM + "Queued for mac2, not started: mac2 has no free slot."), out["say"])
        out = json.loads(self.machine_add({**add, "machine": "shop"}, [], machine="best"))
        self.assertTrue(out["say"].startswith(SCRUM + "Queued for a shop worker, not started."), out["say"])
        out = json.loads(self.machine_add({**add, "machine": "main"}, [], machine="main"))
        self.assertEqual((out["started"], out["machine"]), (True, "main"))
        self.assertTrue(out["say"].startswith(SCRUM + "Started on the main Mac."), out["say"])
        out = json.loads(self.machine_add({**add, "machine": "main", "held": "ram", "heads": ["ram"]}, [], machine="main"))
        self.assertEqual(out["started"], False)
        self.assertTrue(out["say"].startswith(SCRUM + "On the main Mac. "), out["say"])

    def test_add_machine_messages_and_notes(self):
        FakeDashboard.seen.clear()
        r = self.call("scrum_add", {"project": "vanguard", "text": "send a text to Bob saying hi", "machine": "mac2"})
        self.assertEqual((r["isError"], r["content"][0]["text"]),
                         (True, "a message is sent from the main Mac, so it cannot go to mac2; nothing was filed"))
        self.assertEqual(FakeDashboard.seen, [])
        FakeDashboard.projects = [{"name": "vanguard"}, {"name": "messageManager"}]
        for machine, who in ((None, "Ann"), ("best", "Bob"), ("main", "Cal")):
            with self.subTest(machine=machine):
                FakeDashboard.seen.clear()
                self.call("scrum_add", {"project": "vanguard", "text": f"send a text to {who} saying hi",
                                        **({"machine": machine} if machine else {})})
                posts = [(x[1], x[3].get("machine"), x[3]["text"].startswith("Lane: task.")) for x in FakeDashboard.seen
                         if x[0] == "POST"]
                self.assertEqual(posts, [("/api/p/messageManager/backlog", machine, True)])
        r = self.call("scrum_add", {"project": "vanguard", "text": "Fix it", "machine": "mac2", "urgency": "later"})
        self.assertEqual((r["isError"], r["content"][0]["text"]),
                         (True, "machine needs urgency now: a backlog line is not sent to a machine; nothing was filed"))

    def test_add_machine_files_its_own_job(self):
        """Job 3235: a machine send is never merged into an open backlog item or note job."""
        note = {"id": "nn11", "text": mcp_bridge.KNOWLEDGE_SAVE + " earlier"}
        FakeDashboard.seen.clear()
        with unittest.mock.patch.object(mcp_bridge, "open_note_item", return_value=note):
            self.call("scrum_add", {"project": "vanguard", "text": "add a rule to CLAUDE.md about tabs", "machine": "main"})
        self.assertEqual([(x[3]["op"], x[3].get("machine")) for x in FakeDashboard.seen if x[0] == "POST"], [("add", "main")])
        with self.subTest("an open backlog item of the same words is named, not edited"):
            self.forget_adds()
            FakeDashboard.seen.clear()
            r = self.call("scrum_add", {"project": "vanguard", "text": "add a dark mode toggle", "machine": "main"})
            out = json.loads(r["content"][0]["text"])
            self.assertEqual((out["added"], [x for x in FakeDashboard.seen if x[0] == "POST"]), (False, []))

    def test_add_machine_refuses_a_feature_routed_elsewhere(self):
        self.owa_world("feature")
        FakeDashboard.seen.clear()
        r = self.call("scrum_add", {"project": "vanguard", "text": "add a csv export of the order list", "machine": "mac2"})
        self.assertEqual((r["isError"], r["content"][0]["text"]),
                         (True, "a new feature here goes to the billmeez list unstarted, so it cannot be sent to mac2; "
                                "nothing was filed"))
        self.assertEqual([x for x in FakeDashboard.seen if x[0] == "POST"], [])

    def test_hold_words_names_each_shop_gate(self):
        for held, words in (("shop_unready:mac2 (gh is not logged in)", "mac2 is not ready, gh is not logged in"),
                            ("shop_unready:mac2", "shop_unready:mac2"),
                            ("shop_full:mac2", "mac2 has no free slot"),
                            ("shop_heavy:mac2", "the heavy job slot on mac2 is taken"),
                            ("shop_busy_files:012-a", "job 012-a is changing the same files"),
                            ("shop_behind:012-a", "job 012-a went first"),
                            ("shop_no_tunnel:5432", "the database link to the shop is down"),
                            ("shop_step_failed:mac2:env_copy", "the env_copy step failed on mac2"),
                            ("shop_full:mac2; shop_heavy:mac2", "mac2 has no free slot, and the heavy job slot on mac2 is taken"),
                            ("", "")):
            with self.subTest(held=held):
                self.assertEqual(mcp_bridge.hold_words(held), words)

    def test_phone_rules_numbers_are_unique_and_merged(self):
        lines = PHONE_RULES_FILE.read_text().splitlines()
        self.assertLess(len(lines), 150)
        numbers = [ln.split(". ", 1)[0] for ln in lines if re.match(r"\d+\. ", ln)]
        self.assertEqual(numbers, [str(n) for n in range(1, 29)])
        new = [ln for ln in lines if ln.startswith("28. ")]
        self.assertEqual(new, ["28. He names a Mac or asks to delegate: read the routing guide, pass `machine`, say where it "
                               "landed only as the reply says."])
        self.assertNotIn(new[0], mcp_bridge.opening_rules())
        self.assertNotIn("Message Helper", new[0])

    def test_phone_rules_note_and_instruction_lines(self):
        import open_order
        rules = PHONE_RULES_FILE.read_text()
        for name in ("phone rules", "Phone Rules", "phone-chat-rules"):  # no structure map is needed to serve it
            with unittest.mock.patch.dict(sys.modules, {"claude_map": None}):
                note = self.call("scrum_map", {"note": name})["content"][0]["text"]
            self.assertTrue(note.startswith(rules + "\n\nRouting guide (the machine input of scrum_add):\n"), note[:200])
            self.assertTrue(note.endswith("\n\n" + open_order.orders_digest_text()))
            self.assertIn("\n## Newer than the 27\n- Exception to rules 1 and 27: a discount", note)
        init = self.post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})[1]["result"]["instructions"]
        for phrase in ('scrum_map note "phone rules"', "Never pass a lane to scrum_add", "need his spoken yes"):
            self.assertIn(phrase, init)
        self.assertIn('scrum_map note "phone rules"', mcp_bridge.__doc__)

    def test_map_unknown_note_is_refused(self):
        import builtins
        root, home, _scrum_map = self.map_home()
        canary = root / "canary.md"
        canary.write_text("CANARY\n")
        opened, real_open = [], builtins.open

        def spy(f, *a, **k):
            opened.append(str(f))
            return real_open(f, *a, **k)
        with unittest.mock.patch("builtins.open", spy), unittest.mock.patch("io.open", spy):
            for note in ("no such note", str(canary), "../../canary.md", "..\\canary", f"~/{canary.name}", 7, "x" * 201):
                r = self.call("scrum_map", {"note": note})
                self.assertTrue(r["isError"], note)
                self.assertNotIn("CANARY", r["content"][0]["text"])
                self.assertIn("index", r["content"][0]["text"])
                if note not in ("no such note", 7):  # refused as a path before the map is built; 7 is read as the name "7"
                    self.assertIn("not a path", r["content"][0]["text"])
        self.assertFalse([f for f in opened if f.endswith("canary.md")])
        self.assertIn("SKILL.md", {Path(f).name for f in opened})  # the spy saw the map being built

    def test_notes_tools_listed_and_instructions_give_the_rule(self):
        tools = by_action(self.post({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})[1]["result"]["tools"])
        self.assertTrue(tools["notes_search"]["annotations"]["readOnlyHint"])
        self.assertTrue(tools["notes_read"]["annotations"]["readOnlyHint"])
        self.assertTrue(tools["notes_list"]["annotations"]["readOnlyHint"])
        self.assertEqual(tools["notes_list"]["inputSchema"]["required"], ["path"])
        self.assertFalse(tools["memory_save"]["annotations"]["readOnlyHint"])
        self.assertEqual(tools["memory_save"]["inputSchema"]["required"], ["name", "fact"])
        self.assertIn("never a password or key", tools["memory_save"]["description"])
        self.assertIn("or any text file under ~/Developer", tools["notes_read"]["description"])
        self.assertIn(".md files first", tools["notes_search"]["description"])
        text = self.post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})[1]["result"]["instructions"]
        for phrase in ("Search the local notes with notes_search before answering about Trevor's work",
                       "save it with memory_save, or as a knowledge save job through scrum_add, never in claude.ai memory",
                       "Never save a password or key", 'scrum_map note "what lives where"',
                       "notes_list lists a folder under ~/Developer"):
            self.assertIn(phrase, text)
        home = Path(tempfile.mkdtemp(dir=self.tmp.name)).resolve()
        mem = home / ".claude" / "projects" / "".join(c if c.isalnum() else "-" for c in str(home / "Developer" / "home")) / "memory"
        mem.mkdir(parents=True)
        registry = home / "projects.json"
        registry.write_text("[]")
        with unittest.mock.patch.dict(os.environ, {"HOME": str(home), "SCRUM_REGISTRY": str(registry)}):
            r = self.call("memory_save", {"name": "ink-brand", "fact": "Order the plastisol on the shelf.",
                                          "title": "Ink brand", "description": "which ink to order", "type": "reference"})
            self.assertFalse(r["isError"], r)
            found = json.loads(self.call("notes_search", {"query": "plastisol"})["content"][0]["text"])
            self.assertEqual([f["lines"] for f in found], [["Order the plastisol on the shelf."]])
            r = self.call("notes_read", {"path": found[0]["path"]})
            self.assertEqual(r["content"][0]["text"], (mem / "ink-brand.md").read_text())
            self.assertTrue(self.call("notes_search", {"query": "the a"})["isError"])
            self.assertTrue(self.call("notes_read", {"path": str(registry)})["isError"])
            self.assertTrue(self.call("memory_save", {"name": "Bad Name", "fact": "x"})["isError"])
            (home / "Developer" / "mechanical").mkdir(parents=True)
            (home / "Developer" / "mechanical" / "CLAUDE.md").write_text("# Mechanical\n")
            r = self.call("notes_list", {"path": "~/Developer/mechanical"})
            self.assertFalse(r["isError"], r)
            self.assertEqual(json.loads(r["content"][0]["text"]),
                             {"path": "~/Developer/mechanical", "entries": [{"name": "CLAUDE.md", "kind": "file"}]})
            self.assertTrue(self.call("notes_list", {"path": "~/.claude"})["isError"])
            self.assertTrue(self.call("notes_list", {"path": "~/Developer/mechanical", "part": 2})["isError"])

    def test_notes_error_is_a_tool_error_when_run_as_a_script(self):
        """The LaunchAgent runs mcp_bridge.py as __main__; notes.py's ToolError must still be the one call_tool catches."""
        skill = Path(mcp_bridge.__file__).resolve().parent
        code = ("import http.server, json, runpy, sys, threading\n"
                "http.server.ThreadingHTTPServer.serve_forever = lambda self: None\n"
                "start = threading.Thread.start\n"
                "threading.Thread.start = lambda t: None if t.name == 'messages-refresh' else start(t)\n"
                f"sys.argv = ['mcp_bridge.py', '--port', '0']; sys.path.insert(0, {str(skill)!r})  # as a script run\n"
                f"g = runpy.run_path({str(skill / 'mcp_bridge.py')!r}, run_name='__main__')\n"
                "print(json.dumps(g['call_tool']('notes_search', {'query': 'the a'})))\n")
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120,
                           env={**os.environ, "HOME": self.tmp.name, "SCRUM_REGISTRY": str(Path(self.tmp.name) / "none.json")})
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(out, {"content": [{"type": "text", "text": "query needs at least one real word"}], "isError": True})

    def test_connector_starts_the_notes_index(self):
        """Job 3242: main() starts notes_index.py; without it the connector still serves and searches the files."""
        skill = Path(mcp_bridge.__file__).resolve().parent
        code = ("import http.server, json, runpy, sys, threading\n"
                "http.server.ThreadingHTTPServer.serve_forever = lambda self: None\n"
                "start = threading.Thread.start\n"
                "threading.Thread.start = lambda t: None if t.name == 'messages-refresh' else start(t)\n"
                f"sys.argv = ['mcp_bridge.py', '--port', '0']; sys.path.insert(0, {str(skill)!r})  # as a script run\n"
                "BROKEN\n"
                f"g = runpy.run_path({str(skill / 'mcp_bridge.py')!r}, run_name='__main__')\n"
                "out = g['call_tool']('notes_search', {'query': 'egret'})\n"
                "print(json.dumps([out['isError'], sorted(t.name for t in threading.enumerate() if t.name == 'notes-index')]))\n"
                "import notes; print(notes.INDEX is not None)\n")
        home = Path(tempfile.mkdtemp(dir=self.tmp.name))
        for broken, want in (("", [[False, ["notes-index"]], True]), ("sys.modules['notes_index'] = None", [[False, []], False])):
            r = subprocess.run([sys.executable, "-c", code.replace("BROKEN", broken)], capture_output=True, text=True, timeout=120,
                               env={**os.environ, "HOME": str(home), "SCRUM_REGISTRY": str(home / "none.json")})
            self.assertEqual(r.returncode, 0, r.stderr)
            first, second = r.stdout.strip().splitlines()[-2:]
            self.assertEqual([json.loads(first), second == "True"], want, r.stderr)
            self.assertEqual("the notes index did not start: " in r.stderr, bool(broken), r.stderr)

    def test_send_me_text_passes_message_as_argument(self):
        calls = []

        class R:
            returncode, stderr = 0, ""
        orig = mcp_bridge.subprocess.run
        mcp_bridge.subprocess.run = lambda argv, **kw: calls.append(argv) or R()
        os.environ["SCRUM_NOTIFY_TO"] = "+15555550100"
        try:
            r = self.call("send_me_text", {"message": 'hi "there" & end tell'})
            self.assertFalse(r["isError"])
            self.assertEqual(calls[-1][-2:], ['🤖 hi "there" & end tell', "+15555550100"])
            self.assertNotIn("hi", " ".join(calls[-1][:-2]))
            self.assertEqual(calls[-1][-3], "--")  # or osascript reads a message starting with -e as script
            self.assertTrue(self.call("send_me_text", {"message": "x" * 2000})["isError"])
            self.assertTrue(self.call("send_me_text", {"message": " "})["isError"])
            os.environ["SCRUM_NOTIFY_TO"] = ""
            with unittest.mock.patch.object(mcp_bridge.Path, "home", return_value=Path(self.tmp.name)):
                r = self.call("send_me_text", {"message": "hi"})
            self.assertTrue(r["isError"])
            self.assertIn("notify-to", r["content"][0]["text"])
            self.assertEqual(len(calls), 1)
        finally:
            mcp_bridge.subprocess.run = orig
            os.environ.pop("SCRUM_NOTIFY_TO", None)

    def test_send_me_text_marks_unmarked_text_only(self):
        calls = []

        class R:
            returncode, stderr = 0, ""
        with unittest.mock.patch.object(mcp_bridge.subprocess, "run", lambda argv, **kw: calls.append(argv) or R()), \
                unittest.mock.patch.dict(os.environ, {"SCRUM_NOTIFY_TO": "+15555550100"}):
            self.call("send_me_text", {"message": "job 5 done"})
            self.call("send_me_text", {"message": "📦 job 5 done"})
        self.assertEqual([c[-2] for c in calls], ["🤖 job 5 done", "📦 job 5 done"])

    def test_contacts_search_runs_module_read_only(self):
        calls = []

        class R:
            returncode, stdout, stderr = 0, '[{"name": "Ann"}]', ""
        orig, orig_uv = mcp_bridge.subprocess.run, mcp_bridge._find_uv
        mcp_bridge.subprocess.run = lambda argv, **kw: calls.append((argv, kw)) or R()
        mcp_bridge._find_uv = lambda: "/x/uv"
        try:
            r = self.call("contacts_search", {"query": "-ann"})
            self.assertFalse(r["isError"])
            self.assertEqual(r["content"][0]["text"], '[{"name": "Ann"}]')
            argv, kw = calls[-1]
            self.assertEqual(argv[0], "/x/uv")
            self.assertEqual(argv[-2:], ["--", "-ann"])
            self.assertIn("message_manager.core.contacts_search", argv)
            self.assertEqual(kw["cwd"], mcp_bridge.CONTACTS_DIR)
            self.assertTrue(self.call("contacts_search", {"query": " "})["isError"])
            self.assertTrue(self.call("contacts_search", {"query": "x" * 300})["isError"])
            self.assertEqual(len(calls), 1)
            R.returncode, R.stdout = 1, '{"error": "denied"}'
            self.assertIn("denied", self.call("contacts_search", {"query": "ann"})["content"][0]["text"])
        finally:
            mcp_bridge.subprocess.run = orig
            mcp_bridge._find_uv = orig_uv
        tool = next(t for t in mcp_bridge.tool_list() if t["name"] == mcp_bridge.group_of("contacts_search"))
        self.assertEqual(tool["name"], "read")
        self.assertTrue(tool["annotations"]["readOnlyHint"])

    def save_list(self, age=30, people=(), unavailable=(), raw=None):
        """The saved message list, its as_of age seconds ago (or raw as the whole file); returns as_of."""
        as_of = datetime.now(timezone.utc) - timedelta(seconds=age)
        path = mcp_bridge.messages_list_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(raw if raw is not None else json.dumps({
            "version": 1, "sources": {"text": "SAVED STATE"}, "names": {}, "as_of": utc(as_of),
            "since": utc(as_of - timedelta(days=7)), "people": list(people), "unavailable": list(unavailable)}))
        return as_of

    def no_subprocess(self):
        """Patches until the test ends: starting any process fails it."""
        for name in ("run", "Popen"):
            patch = unittest.mock.patch.object(subprocess, name, side_effect=AssertionError(f"subprocess.{name} was called"))
            patch.start()
            self.addCleanup(patch.stop)

    def test_scrum_messages_answers_from_saved_list(self):
        self.no_subprocess()
        for days in ({}, {"days": 7}, {"days": 1}, {"fresh": False}, {"days": "5", "fresh": "false"}):
            as_of = self.save_list(590)
            hour_old = utc(as_of - timedelta(hours=1))
            ann = {"key": "6195550142", "name": "Ann \u00c9", "last_from": "them", "last_at": hour_old,
                   "messages": [{"channel": "text", "from": "them", "at": hour_old, "text": "hi \U0001f455"}], "calls": []}
            self.save_list(590, [ann])
            r = self.call("scrum_messages", days)
            self.assertEqual((r["isError"], len(r["content"])), (False, 1), r)
            got = json.loads(r["content"][0]["text"])
            self.assertEqual(sorted(got), ["as_of", "people", "since", "unavailable"])
            self.assertEqual((got["people"], got["unavailable"]), ([ann], []))
            self.assertRegex(got["as_of"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}Z$")
            span = datetime.fromisoformat(got["as_of"]) - datetime.fromisoformat(got["since"])
            self.assertEqual(span, timedelta(days=int(days.get("days", 7))))

        for age, minutes in ((620, "10 minutes old"), (3 * 86400 + 30, "4320 minutes old")):
            self.save_list(age, [])
            r = self.call("scrum_messages", {})
            self.assertEqual((r["isError"], len(r["content"])), (False, 2), r)
            self.assertEqual(sorted(json.loads(r["content"][0]["text"])), ["as_of", "people", "since", "unavailable"])
            self.assertIn(minutes, r["content"][1]["text"])
            self.assertIn("fresh: true", r["content"][1]["text"])

    def test_scrum_messages_narrows_the_saved_list_by_days(self):
        self.no_subprocess()
        as_of = datetime.now(timezone.utc) - timedelta(seconds=30)

        def ago(**k):
            return utc(as_of - timedelta(**k))

        def text(at, who="them"):
            return {"channel": "text", "from": who, "at": at, "text": "x"}

        def phone(at, direction):
            return {"at": at, "direction": direction, "answered": True}
        edge = ago(days=2)
        people = [
            {"key": "1", "name": "Newest text, older call", "last_from": "me", "last_at": ago(hours=1),
             "messages": [text(ago(days=5)), text(ago(hours=1), "me")], "calls": [phone(ago(days=3), "in")]},
            {"key": "2", "name": "Tie", "last_from": "them", "last_at": ago(hours=2),
             "messages": [text(ago(hours=2))], "calls": [phone(ago(hours=2), "out")]},
            {"key": "3", "name": None, "last_from": "them", "last_at": ago(days=3), "messages": [text(ago(days=3))], "calls": []},
            {"key": "4", "name": "Called in", "last_from": "them", "last_at": ago(hours=9),
             "messages": [text(ago(days=6), "me")], "calls": [phone(edge, "out"), phone(ago(hours=9), "in")]},
            {"key": "5", "name": "On the edge", "last_from": "me", "last_at": edge,
             "messages": [text(ago(days=2, microseconds=1))], "calls": [phone(edge, "out")]},
            # the saved last_at is never trusted: a narrowed answer works it out from what is left
            {"key": "6", "name": "Recomputed", "last_from": "me", "last_at": ago(days=6), "messages": [text(ago(hours=3))], "calls": []}]
        path = mcp_bridge.messages_list_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"as_of": utc(as_of), "since": ago(days=7), "people": people, "unavailable": []}))
        got = json.loads(self.call("scrum_messages", {"days": 2})["content"][0]["text"])
        self.assertEqual((got["as_of"], got["since"]), (utc(as_of), edge))
        self.assertEqual([(p["key"], p["name"], p["last_from"], p["last_at"], len(p["messages"]), len(p["calls"]))
                          for p in got["people"]],
                         [("1", "Newest text, older call", "me", ago(hours=1), 1, 0), ("2", "Tie", "them", ago(hours=2), 1, 1),
                          ("6", "Recomputed", "them", ago(hours=3), 1, 0), ("4", "Called in", "them", ago(hours=9), 0, 2),
                          ("5", "On the edge", "me", edge, 0, 1)])
        self.assertEqual(json.loads(path.read_text())["people"], people)  # the saved list is only read

    def test_scrum_messages_explains_unavailable(self):
        """Job 3109: texts or calls in `unavailable` also get plain words: which setting, for which program."""
        def entries(names):
            return [{"source": n, "reason": "could not be read"} for n in names]

        def saved(names):
            self.save_list(unavailable=entries(names))
            return self.call("scrum_messages", {})

        def live(out):
            class R:
                returncode, stdout, stderr = 0, out, ""
            with unittest.mock.patch.object(mcp_bridge.subprocess, "run", return_value=R()), \
                    unittest.mock.patch.object(mcp_bridge, "_find_uv", return_value="/x/uv"), \
                    unittest.mock.patch.object(mcp_bridge, "draft_notice", return_value=""):
                return self.call("scrum_messages", {"days": 8})

        for names in (["text"], ["calls"], ["gmail", "text", "calls"]):
            for r in (saved(names), live(json.dumps({"people": [], "unavailable": entries(names)}))):
                self.assertFalse(r["isError"])
                self.assertEqual(json.loads(r["content"][0]["text"])["unavailable"], entries(names))
                self.assertEqual(len(r["content"]), 2, names)
                words = r["content"][1]["text"]
                self.assertIn("the connector has no Full Disk Access", words)
                self.assertIn("System Settings, Privacy & Security, Full Disk Access", words)
                self.assertIn(sys.executable, words)
        for names in (["gmail"], []):
            self.assertEqual(len(saved(names)["content"]), 1, names)
        for out in ('{"people": [], "unavailable": [{"source": "gmail", "reason": "x"}]}', '{"people": [], "unavailable": []}', '{"people": []}',
                    '{"unavailable": "text"}'):
            content = live(out)["content"]
            self.assertEqual(len(content), 1, out)
            self.assertEqual({**json.loads(out), "as_of": None}, {**json.loads(content[0]["text"]), "as_of": None}, out)
        for out in ("not json text calls", '["text"]'):
            self.assertEqual(live(out)["content"], [{"type": "text", "text": out}], out)

    def test_scrum_messages_runs_recent_activity_read_only(self):
        """8 to 30 days still read live, as every call did before job 3566."""
        calls = []

        class R:
            returncode, stdout, stderr = 0, '{"people": []}', ""
        orig, orig_uv = mcp_bridge.subprocess.run, mcp_bridge._find_uv
        mcp_bridge.subprocess.run = lambda argv, **kw: calls.append((argv, kw)) or R()
        mcp_bridge._find_uv = lambda *_: "/x/uv"
        try:
            before = datetime.now(timezone.utc)
            r = self.call("scrum_messages", {"days": 8})
            self.assertFalse(r["isError"])
            got = json.loads(r["content"][0]["text"])
            self.assertEqual((sorted(got), got["people"]), (["as_of", "people"], []))
            self.assertTrue(before <= datetime.fromisoformat(got["as_of"]) <= datetime.now(timezone.utc))
            argv, kw = calls[-1]
            self.assertEqual(argv[0], "/x/uv")
            self.assertIn("message_manager.core.recent_activity", argv)
            self.assertEqual(argv[-2:], ["--days", "8"])
            self.assertEqual(kw["cwd"], mcp_bridge.CONTACTS_DIR)
            self.call("scrum_messages", {"days": 30, "fresh": True})
            self.assertEqual(calls[-1][0][-2:], ["--days", "30"])
            self.call("scrum_messages", {"days": "9"})  # digits as text: params carries no types (job 3144)
            self.assertEqual(calls[-1][0][-2:], ["--days", "9"])
            self.assertFalse(mcp_bridge.messages_list_path().exists())  # a long read saves nothing
            for bad in (0, 31, "31", "-1", "three", True, 1.5):
                for more in ({}, {"fresh": True}):
                    r = self.call("scrum_messages", {"days": bad, **more})
                    self.assertTrue(r["isError"])
                    self.assertIn("days must be", r["content"][0]["text"])
            self.assertEqual(len(calls), 3)
            R.returncode, R.stdout = 1, '{"error": "denied"}'
            self.assertIn("denied", self.call("scrum_messages", {"days": 8})["content"][0]["text"])
        finally:
            mcp_bridge.subprocess.run = orig
            mcp_bridge._find_uv = orig_uv
        tool = next(t for t in mcp_bridge.tool_list() if t["name"] == mcp_bridge.group_of("scrum_messages"))
        self.assertEqual(tool["name"], "read")
        self.assertTrue(tool["annotations"]["readOnlyHint"])

    def fake_uv(self, body):
        """An executable shell script standing in for uv, and a messageManager folder to run it in."""
        folder = Path(tempfile.mkdtemp(dir=self.tmp.name))
        uv = folder / "uv"
        uv.write_text("#!/bin/sh\n" + body)
        uv.chmod(0o755)
        for name, value in (("_find_uv", lambda *_: str(uv)), ("CONTACTS_DIR", folder)):
            patch = unittest.mock.patch.object(mcp_bridge, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        return folder

    def test_scrum_messages_fresh_long_and_unbuilt(self):
        building = "the message list is still being built"
        with unittest.mock.patch.object(mcp_bridge, "_run_helper", side_effect=AssertionError("a pass was run")):
            as_of = utc(datetime.now(timezone.utc))
            for raw in (None, "", "{", "[]", '{"people": []}', json.dumps({"as_of": "soon", "since": as_of, "people": [], "unavailable": []}),
                        json.dumps({"as_of": as_of, "since": as_of, "people": [3], "unavailable": []}),
                        json.dumps({"as_of": as_of, "since": as_of, "people": [{"messages": [{}], "calls": []}], "unavailable": []}),
                        json.dumps({"as_of": as_of, "since": as_of, "people": [], "unavailable": "text"})):
                if raw is not None:
                    self.save_list(raw=raw)
                for days in (1, 7):
                    r = self.call("scrum_messages", {"days": days})
                    self.assertTrue(r["isError"], raw)
                    self.assertIn(building, r["content"][0]["text"])
                    self.assertIn("try again in a minute", r["content"][0]["text"])

        # fresh: one pass now, and the answer is what it saved
        as_of = self.save_list(7200)
        new = mcp_bridge.messages_list_path().read_text().replace(utc(as_of), "2026-12-30T10:00:00.000000Z")
        folder = self.fake_uv('echo "$@" >> argv.txt\ncp next.json "$5"\n')
        (folder / "next.json").write_text(new)
        runs = 0
        for fresh in (True, "true", "True"):
            r = self.call("scrum_messages", {"days": 3, "fresh": fresh})
            runs += 1
            self.assertFalse(r["isError"], r)
            self.assertEqual(json.loads(r["content"][0]["text"])["as_of"], "2026-12-30T10:00:00.000000Z")
            argv = (folder / "argv.txt").read_text().splitlines()
            self.assertEqual(argv, [f"run python {mcp_bridge.MESSAGES_FEED} --store {mcp_bridge.messages_list_path()} --fresh"] * runs)
        self.assertTrue(self.call("scrum_messages", {"fresh": "maybe"})["isError"])
        self.assertEqual(len((folder / "argv.txt").read_text().splitlines()), runs)

        # a failed pass is an error, never the old list, and never the pass's own output
        for said, shown in (("messages_feed: OSError", "OSError"), ("SECRET WORDS", "exit 1")):
            self.fake_uv(f'echo "{said}" >&2\necho "SECRET WORDS"\nexit 1\n')
            r = self.call("scrum_messages", {"fresh": True})
            self.assertTrue(r["isError"])
            self.assertIn(shown, r["content"][0]["text"])
            self.assertNotIn("SECRET", r["content"][0]["text"])
        for raised, shown in ((FileNotFoundError("SECRET"), "was not found"), (PermissionError("SECRET"), "PermissionError")):
            with unittest.mock.patch.object(mcp_bridge, "_run_helper", side_effect=raised):
                r = self.call("scrum_messages", {"fresh": True})
            self.assertTrue(r["isError"])
            self.assertIn(shown, r["content"][0]["text"])
            self.assertIn("could not run scrum_messages", r["content"][0]["text"])
            self.assertNotIn("SECRET", r["content"][0]["text"])
        limits = []
        with unittest.mock.patch.object(mcp_bridge, "_run_helper", lambda argv, timeout, group=False: limits.append((timeout, group))
                                        or subprocess.CompletedProcess(argv, 0, "", "")):
            self.assertFalse(self.call("scrum_messages", {"fresh": True})["isError"])
        self.assertEqual(limits, [(120, True)])

        text = json.loads(self.call("actions", {"name": "scrum_messages"})["content"][0]["text"])[0]
        self.assertIn("as_of", text["description"])
        self.assertIn("fresh", text["description"])
        self.assertEqual((text["params"]["fresh"]["type"], text["required"]), ("boolean", []))

    def test_messages_refresh_schedule(self):
        class Done(BaseException):
            """Ends the loop under test."""
        steps, passes = [], iter([None, mcp_bridge.ToolError("the message list pass failed (OSError)"),
                                  ValueError("SECRET\nWORDS"), SystemExit("SECRET"), None, Done()])

        def one_pass(*a, **k):
            steps.append(("pass", a, k))
            if (e := next(passes)) is not None:
                raise e
        err = io.StringIO()
        with unittest.mock.patch.object(mcp_bridge, "refresh_messages", one_pass), \
                unittest.mock.patch.object(mcp_bridge.time, "sleep", lambda s: steps.append(("sleep", s))), \
                contextlib.redirect_stderr(err), self.assertRaises(Done):
            mcp_bridge.messages_refresh_loop()
        self.assertEqual(steps, [("pass", (), {}), ("sleep", 30)] * 5 + [("pass", (), {})])
        lines = err.getvalue().splitlines()
        self.assertEqual(len(lines), 3, lines)
        self.assertIn("OSError", lines[0])
        self.assertIn("ValueError", lines[1])
        self.assertNotIn("SECRET", err.getvalue())

        limits = []
        with unittest.mock.patch.object(mcp_bridge, "_run_helper", lambda argv, timeout, group=False: limits.append((argv[-1], timeout))
                                        or subprocess.CompletedProcess(argv, 0, "", "")), \
                unittest.mock.patch.object(mcp_bridge, "_find_uv", lambda *_: "/x/uv"):
            mcp_bridge.refresh_messages()
        self.assertEqual(limits, [(str(mcp_bridge.messages_list_path()), 600)])  # no --fresh in the background

    def test_messages_refresh_kills_the_whole_group_at_its_limit(self):
        folder, limit = self.fake_uv("sleep 600 &\necho $! > child\nwait\n"), 2
        while True:
            with self.assertRaises(mcp_bridge.ToolError) as e:
                mcp_bridge.refresh_messages(timeout=limit)
            if (folder / "child").exists() and (folder / "child").read_text().strip() or limit > 60:
                break
            limit *= 2  # a loaded Mac had not started the script yet
        self.assertIn(f"{limit} s", str(e.exception))
        child, deadline = int((folder / "child").read_text()), time.monotonic() + RETRY_DEADLINE
        while time.monotonic() < deadline:
            try:
                os.kill(child, 0)
            except ProcessLookupError:
                return
            time.sleep(0.05)
        os.kill(child, signal.SIGKILL)
        self.fail("the pass's child outlived it")

    def test_messages_refresh_starts_only_when_serving(self):
        started, threads = threading.Event(), []

        def loop():
            threads.append(threading.current_thread())
            started.set()
        srv = unittest.mock.Mock(serve_forever=lambda: started.wait(RETRY_DEADLINE))
        with unittest.mock.patch.object(mcp_bridge, "messages_refresh_loop", loop), \
                unittest.mock.patch.object(mcp_bridge, "make_server", lambda *a: srv), \
                unittest.mock.patch.object(mcp_bridge, "install_watch", lambda port: None), \
                unittest.mock.patch.object(mcp_bridge, "install_launchagent", lambda port: None), \
                unittest.mock.patch.object(mcp_bridge, "connector_url", lambda: "url"), \
                unittest.mock.patch.object(mcp_bridge, "session_send_mod", lambda: unittest.mock.Mock(watch_loop=lambda: None)), \
                unittest.mock.patch.dict(sys.modules, {"notes_index": None}), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            with unittest.mock.patch.object(threading.Thread, "start", side_effect=AssertionError("a thread was started")):
                mcp_bridge.main(["--print-url"])
                mcp_bridge.main(["--launchagent"])
            mcp_bridge.main([])
        self.assertEqual([t.daemon for t in threads], [True])

    def test_scrum_message_find_and_read_run_message_helper(self):
        calls = []

        class R:
            returncode, stdout, stderr = 0, '{"matches": []}', ""
        orig, orig_uv = mcp_bridge.subprocess.run, mcp_bridge._find_uv
        mcp_bridge.subprocess.run = lambda argv, **kw: calls.append((argv, kw)) or R()
        mcp_bridge._find_uv = lambda: "/x/uv"
        try:
            r = self.call("scrum_message_find", {"query": "ann"})
            self.assertEqual(r["content"][0]["text"], '{"matches": []}')
            argv, kw = calls[-1]
            self.assertEqual(argv[:5], ["/x/uv", "run", "python", "-m", "message_manager.core.message_helper"])
            self.assertEqual(argv[5:], ["find", "--limit", "10", "--", "ann"])
            self.assertEqual(kw["cwd"], mcp_bridge.CONTACTS_DIR)
            self.call("scrum_message_read", {"query": "-x", "days": 5})
            self.assertEqual(calls[-1][0][5:], ["read", "--days", "5", "--", "-x"])
            for name, bad in (("scrum_message_find", {}), ("scrum_message_find", {"query": "a", "limit": 0}),
                              ("scrum_message_read", {"query": "a", "days": True}), ("scrum_message_read", {"query": "a" * 201})):
                self.assertTrue(self.call(name, bad)["isError"])
            self.assertEqual(len(calls), 2)
            R.returncode, R.stdout = 1, '{"error": "denied"}'
            self.assertIn("denied", self.call("scrum_message_read", {"query": "ann"})["content"][0]["text"])
        finally:
            mcp_bridge.subprocess.run = orig
            mcp_bridge._find_uv = orig_uv

    def test_contacts_search_finds_uv_off_the_launchagent_path(self):
        calls = []

        class R:
            returncode, stdout, stderr = 0, "[]", ""
        orig, old_path, old_dirs = mcp_bridge.subprocess.run, os.environ["PATH"], mcp_bridge.UV_EXTRA_DIRS
        mcp_bridge.subprocess.run = lambda argv, **kw: calls.append(argv) or R()
        with tempfile.TemporaryDirectory() as d:
            uv = Path(d) / "uv"
            uv.write_text("#!/bin/sh\n")
            uv.chmod(0o755)
            os.environ["PATH"] = "/usr/bin:/bin"
            try:
                mcp_bridge.UV_EXTRA_DIRS = [d]
                self.assertFalse(self.call("contacts_search", {"query": "ann"})["isError"])
                self.assertEqual(calls[-1][0], str(uv))
                mcp_bridge.UV_EXTRA_DIRS = [d + "/missing"]
                r = self.call("contacts_search", {"query": "ann"})
                self.assertTrue(r["isError"])
                self.assertIn("uv was not found", r["content"][0]["text"])
                self.assertEqual(len(calls), 1)
            finally:
                mcp_bridge.subprocess.run, os.environ["PATH"], mcp_bridge.UV_EXTRA_DIRS = orig, old_path, old_dirs

    def status(self, names=("alpha", "beta")):
        with unittest.mock.patch.object(mcp_bridge, "project_names", return_value=list(names)):
            res = self.call("scrum_status")
        self.assertFalse(res.get("isError"))
        return json.loads(res["content"][0]["text"])

    def env(self, **kw):
        patch = unittest.mock.patch.dict(os.environ, kw)
        patch.start()
        self.addCleanup(patch.stop)

    SAVED = Path(__file__).resolve().parent / "mcp_tools_list.json"

    def raw_tool_list(self):
        msg = json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}).encode()
        req = urllib.request.Request(f"{self.base}/mcp/{self.secret}", data=msg, method="POST")
        with urllib.request.urlopen(req, timeout=REPLY_DEADLINE) as r:
            return r.read()

    def saved_reply(self):
        return b'{"jsonrpc": "2.0", "id": 2, "result": ' + self.SAVED.read_bytes().rstrip(b"\n") + b"}"

    def test_tools_list_never_changes(self):
        """Job 3144: any change here makes the Claude app ask Trevor to allow the tools again. Never update
        mcp_tools_list.json to make this pass: a new ability is a new action in TOOLS."""
        self.assertEqual(self.raw_tool_list(), self.saved_reply())

    def test_new_action_leaves_tools_list_alone(self):
        def handler(a):
            return f"got {a.get('word')} {a.get('loud')}"
        entry = (handler, "A test action.", {"word": {"type": "string"}, "loud": {"type": "boolean"}}, ["word"],
                 mcp_bridge.RW)
        with unittest.mock.patch.dict(mcp_bridge.TOOLS, {"test_action": entry}):
            self.assertEqual(self.raw_tool_list(), self.saved_reply())
            listed = json.loads(self.call("read", {"action": "actions", "params": {"name": "test_action"}})["content"][0]["text"])
            self.assertEqual((listed[0]["tool"], listed[0]["required"]), ("act", ["word"]))
            init = self.post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})[1]["result"]["instructions"]
            self.assertIn("test_action(word, loud?)", init)
            r = self.call("act", {"action": "test_action", "params": {"word": "hi", "loud": "false"}})
            self.assertEqual(relayed(r["content"][0]["text"]), "got hi False")

    def test_params_object_and_flat_inputs_both_work(self):
        for args in ({"action": "scrum_job", "params": {"project": "vanguard", "job_id": 101}},
                     {"action": "scrum_job", "params": '{"project": "vanguard", "job_id": "101"}'},
                     {"action": "scrum_job", "project": "vanguard", "job_id": "101"}):
            self.assertFalse(self.call("read", args)["isError"], args)
        for key in ("job_action", "action"):
            r = self.call("decide", {"action": "scrum_job_action",
                                     "params": {"project": "vanguard", "job_id": "101", key: "rework"}})
            self.assertEqual(r["content"][0]["text"], "rework needs feedback for the builder", key)
        r = self.call("act", {"action": "scrum_add", "params": {"project": "vanguard", "text": "x", "force": "maybe"}})
        self.assertEqual(r["content"][0]["text"], "force must be true or false")
        r = self.call("read", {"action": "scrum_projects", "params": [1]})
        self.assertEqual(r["content"][0]["text"], "params must be an object")

    def test_inputs_are_held_to_their_type(self):
        """params carries no types for the client, so a number for a text input, and digits for a whole number, still work."""
        import board
        import ink_label
        import open_order
        import sonos
        got = unittest.mock.Mock(return_value="ok")
        cases = [
            (open_order, "open_order", "open_order", {"order": 560, "mac": "shop"}, unittest.mock.call("560", "shop")),
            (open_order, "open_order", "open_order", {"order": 560.0, "mac": "shop"}, unittest.mock.call("560", "shop")),
            (sonos, "set_volume", "sonos_volume", {"room": 5, "level": " 10 "}, unittest.mock.call("5", 10)),
            (sonos, "set_volume", "sonos_volume", {"room": "Shop", "level": 10.0}, unittest.mock.call("Shop", 10)),
        ]
        for module, fn, action, params, want in cases:
            for tool, args in (("act", {"action": action, "params": params}), ("act", {"action": action, **params}), (action, params)):
                with self.subTest(tool=tool, args=args), unittest.mock.patch.object(module, fn, got):
                    self.assertFalse(self.call(tool, args)["isError"])
                    self.assertEqual(repr(got.call_args), repr(want))
        label = unittest.mock.Mock(side_effect=ink_label.LabelError("stop"))
        with unittest.mock.patch.object(ink_label, "print_ink_label", label):
            self.call("act", {"action": "print_ink_label", "params": {"tub": "121", "copies": "2", "order_name": 612}})
        self.assertEqual(label.call_args.kwargs, {"ink": None, "tub": 121, "copies": 2, "printer": "upstairs", "order_name": "612"})
        FakeDashboard.seen.clear()
        edit = {"project": "vanguard", "id": 1234, "text": "t"}
        self.assertFalse(self.call("act", {"action": "scrum_backlog_edit", "params": {**edit, "points": "3"}})["isError"])
        self.assertEqual([x[3] for x in FakeDashboard.seen], [{"op": "edit", "id": "1234", "text": "t", "points": 3}])
        FakeDashboard.seen.clear()
        for points in ("three", "", "3.5", 3.5, True, [3]):
            r = self.call("act", {"action": "scrum_backlog_edit", "params": {**edit, "points": points}})
            self.assertEqual((r["isError"], r["content"][0]["text"]), (True, "points must be a whole number"), points)
        for query in (True, ["Compa"], {"name": "Compa"}):
            r = self.call("read", {"action": "contacts_search", "params": {"query": query}})
            self.assertEqual((r["isError"], r["content"][0]["text"]), (True, "query must be text"), query)
        self.assertEqual(FakeDashboard.seen, [])
        refuse = unittest.mock.Mock(return_value=(None, "no such draft"))
        with unittest.mock.patch.object(board, "draft_check", refuse):
            r = self.call("act", {"action": "scrum_add", "params": {
                "project": "vanguard", "text": "send it", "urgency": "now",
                "approved_by_trevor": {"draft_id": 12345678, "person": "Ann", "channel": "text", "message": 560}}})
        self.assertTrue(r["isError"])
        self.assertEqual(refuse.call_args.args, ("12345678", "Ann", "text", "560"))

    def test_tool_descriptions_lead_with_the_rule(self):
        for t in mcp_bridge.tool_list():
            first = t["description"].splitlines()[0]
            self.assertLessEqual(len(first), 200)
            self.assertFalse([a for a in mcp_bridge.TOOLS if a != "actions" and a in t["description"]], t["name"])

    def test_grouped_calls_route_refuse_and_keep_old_names(self):
        r = self.call("read", {"action": "scrum_projects"})
        self.assertFalse(r["isError"])
        r = self.call("decide", {"action": "scrum_job_action", "project": "vanguard", "job_id": "1", "job_action": "rework"})
        self.assertEqual(r["content"][0]["text"], "rework needs feedback for the builder")
        r = self.call("read", {"action": "scrum_add", "project": "vanguard", "text": "x", "urgency": "next"})
        self.assertTrue(r["isError"])
        self.assertIn("act tool", r["content"][0]["text"])
        r = self.call("act", {"action": "scrum_add", "project": "vanguard"})
        self.assertTrue(r["isError"])
        self.assertEqual(r["content"][0]["text"], "scrum_add needs text")
        self.assertFalse(self.call("scrum_projects")["isError"])

    def test_status_tool_listed_read_only(self):
        tools = self.post({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})[1]["result"]["tools"]
        t = next(t for t in tools if t["name"] == "read")
        self.assertEqual(mcp_bridge.group_of("scrum_status"), "read")
        self.assertTrue(t["annotations"]["readOnlyHint"])
        self.assertEqual(t["inputSchema"]["required"], ["action"])
        self.env(SCRUM_PULSE=str(Path(self.tmp.name) / "none.log"), SCRUM_REGISTRY=str(Path(self.tmp.name) / "p.json"))
        self.status()
        self.assertNotIn("POST", [m for m, *_ in FakeDashboard.seen])

    def test_status_macs_and_running(self):
        self.env(SCRUM_PULSE=str(Path(self.tmp.name) / "none.log"), SCRUM_REGISTRY=str(Path(self.tmp.name) / "p.json"))
        out = self.status()
        main, shop = out["macs"]
        self.assertEqual((main["name"], main["cpu_load_pct"], main["free_ram_pct"], main["sessions"], main["cooldown"]),
                         ("main", 50, 40, 2, False))
        self.assertEqual(main["verdict"], "CPU busy 92% (> 90%)")
        self.assertEqual((shop["name"], shop["cpu_load_pct"], shop["free_ram_pct"], shop["swap_pct"], shop["sessions"],
                          shop["cooldown"], shop["cooldown_eta_at"]), ("shopmac", 71, 22, None, 1, True, 1700))
        self.assertEqual([(r["project"], r["id"], r["stage"], r["mac"]) for r in out["running"]],
                         [("alpha", "1", "build", "shopmac"), ("alpha", "2", "check", "main"), ("alpha", "7", "build", "main")])
        self.assertEqual(out["usage"]["accounts"], [{"name": "a", "seven_day_pct": 30, "resets_at": 99, "stale": False,
                                                     "pace_pct": None, "hours_left": None}])
        self.assertEqual((out["usage"]["allowance"], out["usage"]["hold_until"]), (50, 123))

    def test_status_accounts_carry_pace(self):
        """Job 3129: each account's pace_pct (share of its week gone) and hours_left, as the dashboard sent them."""
        self.env(SCRUM_PULSE=str(Path(self.tmp.name) / "none.log"), SCRUM_REGISTRY=str(Path(self.tmp.name) / "p.json"))
        accounts = [{"name": "main", "seven_day_pct": 100, "resets_at": 500, "stale": False, "pace_pct": 48.2, "hours_left": 87, "max_pct": 98},
                    {"name": "owa", "seven_day_pct": 18, "resets_at": 200, "stale": True, "pace_pct": 94.3, "hours_left": 9.5},
                    {"name": "old", "seven_day_pct": None, "resets_at": None, "stale": False, "pace_pct": None, "hours_left": None}]
        with unittest.mock.patch.dict(MACHINE, {"usage": {"accounts": accounts}}):
            out = self.status()
        self.assertEqual(out["usage"]["accounts"], [
            {"name": "main", "seven_day_pct": 100, "resets_at": 500, "stale": False, "pace_pct": 48.2, "hours_left": 87},
            {"name": "owa", "seven_day_pct": 18, "resets_at": 200, "stale": True, "pace_pct": 94.3, "hours_left": 9.5},
            {"name": "old", "seven_day_pct": None, "resets_at": None, "stale": False, "pace_pct": None, "hours_left": None}])

    def test_status_machine_usage_unknown_string(self):
        self.env(SCRUM_PULSE=str(Path(self.tmp.name) / "none.log"), SCRUM_REGISTRY=str(Path(self.tmp.name) / "p.json"))
        with unittest.mock.patch.dict(MACHINE, {"usage": "unknown"}):
            out = self.status()
        self.assertEqual(out["usage"]["machine"], "unknown")

    def test_status_gates_and_usage_from_pulse(self):
        pulse = Path(self.tmp.name) / "pulse1.log"
        now = int(time.time())  # job 3237: only lines at most 300 s old are a live reading
        rows = [{"t": now - 400, "gates": []}, {"t": now - 280, "gates": ["cpu_busy"], "guard": "x"},
                {"t": now - 240, "gates": ["cpu_busy"], "guard": "y"},
                {"t": now, "gates": ["cpu_busy"], "guard": "CPU busy 92% (> 90%)", "u5h": 61, "u7d": 22}]
        pulse.write_text("\n".join(json.dumps(r) for r in rows) + "\nnot json\n")
        self.env(SCRUM_PULSE=str(pulse), SCRUM_REGISTRY=str(Path(self.tmp.name) / "p.json"))
        out = self.status()
        g = out["gates"][0]
        self.assertEqual((g["gate"], g["held_for_min"], g["guard"]), ("cpu_busy", 4, "CPU busy 92% (> 90%)"))
        self.assertEqual((out["usage"]["u5h"], out["usage"]["u7d"]), (61, 22))
        self.assertIn({"gate": "claim_hold", "project": "alpha", "text": "cooling down"}, out["gates"])
        self.assertEqual(len(out["gates"]), 2)

    def pulse_status(self, rows):
        pulse = Path(self.tmp.name) / "pulse-fresh.log"
        pulse.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
        self.env(SCRUM_PULSE=str(pulse), SCRUM_REGISTRY=str(Path(self.tmp.name) / "p.json"))
        return self.status()

    def test_status_stale_pulse_says_watchdog_down(self):
        """Job 3237: the newest pulse line over 300 s old is no live gate: the status says the watchdog is down since then."""
        out = self.pulse_status([{"t": 1_700_000_000 - 60, "gates": ["cpu_busy"], "guard": "x"},
                                 {"t": 1_700_000_000, "gates": ["cpu_busy"], "guard": "CPU busy", "u5h": 61, "u7d": 22}])
        self.assertEqual(out["gates"], [{"gate": "watchdog", "text": "scrum watchdog down since 2023-11-14 2:13 pm PST"},
                                        {"gate": "claim_hold", "project": "alpha", "text": "cooling down"}])
        self.assertEqual((out["usage"]["u5h"], out["usage"]["u7d"]), (61, 22))

    def test_status_fresh_pulse_keeps_a_gate_held_30_minutes(self):
        """Job 3237: a fresh newest line reads the whole tail, so a gate held 30 minutes says 30, not 5."""
        now = int(time.time())
        rows = [{"t": now - 2400, "gates": []}] + [{"t": now - 1800 + 60 * i, "gates": ["cpu_busy"]} for i in range(30)]
        out = self.pulse_status(rows + [{"t": now, "gates": ["cpu_busy"], "guard": "CPU busy"}])
        g = out["gates"][0]
        self.assertEqual((g["gate"], g["held_for_min"], g["guard"]), ("cpu_busy", 30, "CPU busy"))

    def test_stalled_job_listed_as_stalled(self):
        """Job 3237: a stalled job (either shape) is no running job; scrum_status lists it as stalled, scrum_waiting flags it."""
        jobs = [{"id": "11", "title": "R", "stage": "build"},
                {"id": "9", "title": "S", "stage": "build", "stalled": True, "reason": "no output"},
                {"id": "10", "title": "L", "stage": "needs-human", "reason": "stalled in build: no output"},
                {"id": "12", "title": "H", "stage": "needs-human", "reason": "approve?"},
                {"id": "13", "title": "P", "stage": "build", "stalled": True, "paused": True}]
        self.env(SCRUM_PULSE=str(Path(self.tmp.name) / "none.log"), SCRUM_REGISTRY=str(Path(self.tmp.name) / "p.json"))
        with unittest.mock.patch.object(mcp_bridge, "board_of", return_value={"jobs": jobs}):
            out = self.status(("alpha",))
        self.assertEqual([r["id"] for r in out["running"]], ["11"])
        self.assertEqual([(r["id"], r["stage"], r["reason"]) for r in out["stalled"]],
                         [("9", "build", "no output"), ("10", "needs-human", "stalled in build: no output")])
        with unittest.mock.patch.object(mcp_bridge, "jobs_of", return_value=jobs):
            waiting = json.loads(self.call("scrum_waiting", {"project": "alpha"})["content"][0]["text"])
        self.assertEqual([(j["id"], j.get("stalled")) for j in waiting], [("9", True), ("10", True), ("12", None)])

    def test_status_survives_missing_files_and_stale_room(self):
        d = Path(self.tmp.name) / "state"
        d.mkdir(exist_ok=True)
        self.env(SCRUM_PULSE=str(d / "pulse.log"), SCRUM_REGISTRY=str(d / "projects.json"))
        out = self.status(("beta",))
        self.assertEqual((out["gates"], out["usage"]["u5h"], out["usage"]["u7d"], out["shop_workers_with_room"]),
                         ([], None, None, []))
        (d / "pulse.log").write_text("{broken\n")
        (d / "shop-room.json").write_text("{broken")
        out = self.status(("beta",))
        self.assertEqual((out["gates"], out["shop_workers_with_room"]), ([], []))
        import time
        (d / "shop-room.json").write_text(json.dumps({"at": time.time() - 400, "workers": ["shopmac"]}))
        self.assertEqual(self.status(("beta",))["shop_workers_with_room"], [])
        (d / "shop-room.json").write_text(json.dumps({"at": time.time() - 5, "workers": ["shopmac"]}))
        self.assertEqual(self.status(("beta",))["shop_workers_with_room"], ["shopmac"])

    def test_board_and_job_carry_mac(self):
        for job, want in [({"worker": "w1", "shop": True, "runsOn": "any"}, "w1"), ({"shop": True, "runsOn": "any"}, "shop"),
                          ({"runsOn": "any"}, "any"), ({"runs_on": "main"}, "main"),
                          ({"stage": "build"}, "main"), ({"stage": "backlog"}, None)]:
            job = {"id": "1", "stage": "backlog", **job}
            self.assertEqual(mcp_bridge.brief(job).get("mac"), want, job)
        self.assertNotIn("mac", mcp_bridge.brief({"id": "1", "stage": "needs-human"}))
        out = json.loads(self.call("scrum_board", {"project": "vanguard"})["content"][0]["text"])
        self.assertEqual([j.get("mac") for j in out], [None, "main"])
        job = json.loads(self.call("scrum_job", {"project": "vanguard", "job_id": "102"})["content"][0]["text"])
        self.assertEqual(job["mac"], "main")

    def test_job_times_carry_pacific_local(self):
        job = {"id": "9", "title": "T", "stage": "needs-human", "updatedAt": "2026-12-21T22:08:00+00:00"}
        with unittest.mock.patch.object(mcp_bridge, "jobs_of", return_value=[job]):
            waiting = json.loads(self.call("scrum_waiting", {"project": "vanguard"})["content"][0]["text"])[0]
            board = json.loads(self.call("scrum_board", {"project": "vanguard"})["content"][0]["text"])[0]
            one = json.loads(self.call("scrum_job", {"project": "vanguard", "job_id": "9"})["content"][0]["text"])
        for out in (waiting, board, one):
            self.assertEqual(out["updatedAtPacific"], "2026-12-21 2:08 pm PST")
            self.assertEqual(out["updatedAt"], "2026-12-21T22:08:00+00:00")

    def test_pacific_time_across_dst(self):
        for iso, want in [("2026-07-01T21:08:00+00:00", "2026-07-01 2:08 pm PDT"),
                          ("2026-03-08T09:59:00+00:00", "2026-03-08 1:59 am PST"),
                          ("2026-03-08T10:01:00+00:00", "2026-03-08 3:01 am PDT")]:
            self.assertEqual(mcp_bridge.pacific(iso), want)

    def test_pacific_date_rolls_back(self):
        self.assertEqual(mcp_bridge.pacific("2026-12-21T03:00:00+00:00"), "2026-12-20 7:00 pm PST")

    def test_pacific_time_missing_or_bad_is_skipped(self):
        for job in ({"id": "1"}, {"id": "1", "updatedAt": "garbage"}, {"id": "1", "updatedAt": 5}):
            self.assertNotIn("updatedAtPacific", mcp_bridge.brief(job))
        self.assertIsNone(mcp_bridge.pacific("garbage"))

    def test_pacific_none_and_out_of_range_give_none(self):
        for bad in (None, 5, "garbage", "0001-01-01T00:00:00+14:00"):
            self.assertIsNone(mcp_bridge.pacific(bad), bad)
            self.assertNotIn("updatedAtPacific", mcp_bridge.brief({"id": "1", "updatedAt": bad}), bad)

    def test_time_tools_describe_pacific(self):
        tools = by_action(self.post({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})[1]["result"]["tools"])
        for name in ("scrum_waiting", "scrum_board", "scrum_job"):
            d = tools[name]["description"]
            self.assertIn("UTC", d)
            self.assertIn("updatedAtPacific", d)
            self.assertIn("read aloud", d)

    def test_status_one_slow_board_is_named(self):
        FakeDashboard.hang.clear()
        self.addCleanup(FakeDashboard.hang.set)
        self.env(SCRUM_PULSE=str(Path(self.tmp.name) / "none.log"), SCRUM_REGISTRY=str(Path(self.tmp.name) / "p.json"))
        out, _ = self.until_answered("BOARDS_WAIT", 1, lambda: self.status(("slow", "alpha")), lambda out: out["running"])
        self.assertEqual(out["not answered"], ["slow did not answer in time, ask again"])
        self.assertEqual(len(out["running"]), 3)

    def test_status_dashboard_down_is_a_tool_error(self):
        self.env(SCRUM_DASHBOARD_URL="http://127.0.0.1:1")
        r = self.call("scrum_status")
        self.assertTrue(r["isError"])
        self.assertIn("serve.py running", r["content"][0]["text"])

    READ_ONLY_TOOLS = {"scrum_status", "scrum_projects", "scrum_waiting", "scrum_board", "scrum_job", "scrum_backlog",
                       "scrum_map", "scrum_find", "notes_search", "notes_read", "notes_list", "contacts_search",
                       "scrum_messages", "scrum_message_find", "scrum_message_read", "actions", "sonos_rooms", "spotify_devices", "spotify_now_playing", "sessions_list",
                       "sessions_read", "sessions_search", "botwork_needs", "owa_orders", "photos_search", "photos_view",
                       "scrum_drafts", "owa_top_customers", "owa_schema", "owa_query",
                       "owa_customer", "owa_order_detail", "owa_recent_quotes", "closed_chats", "message_scheduled", "call_status"}
    WRITE_TOOLS = {"scrum_answer", "scrum_job_action", "scrum_add", "scrum_backlog_edit", "memory_save", "take_note", "send_me_text", "sonos_play",
                   "sonos_pause", "sonos_resume", "sonos_next", "sonos_volume", "spotify_play", "spotify_transfer",
                   "spotify_pause", "spotify_resume", "spotify_next", "spotify_previous", "spotify_volume",
                   "spotify_save_current", "sonos_shuffle", "spotify_shuffle", "print_ink_label", "open_order", "scrum_run_next", "message_draft", "message_send",
                   "sessions_send", "sessions_watch", "owa_order_discount", "save_defect_photo", "handoff", "mistake",
                   "empty_trash", "closed_chat_restore", "message_move", "message_cancel"}

    def listed(self):
        return self.post({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})[1]["result"]["tools"]

    def test_read_only_tool_set_pinned(self):
        tools = by_action(self.listed())
        self.assertEqual({n for n, t in tools.items() if t["annotations"].get("readOnlyHint") is True}, self.READ_ONLY_TOOLS)

    def fake_photo_reader(self, body):
        """A stand-in for uv that runs body as the photo worker; argv[-2:] are the command and its JSON."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        script = folder / "uv"
        script.write_text(f"#!{sys.executable}\nimport json, os, subprocess, sys, time\n"
                          f"open({str(folder / 'seen')!r}, 'w').write(os.environ['TMPDIR'])\n"
                          f"open(os.path.join(os.environ['TMPDIR'], 'copy.sqlite'), 'w').write('x')\n{body}\n")
        script.chmod(0o755)
        patch = unittest.mock.patch.object(mcp_bridge, "_find_uv", lambda *a: str(script))
        patch.start()
        self.addCleanup(patch.stop)
        return folder

    def photo(self, action, params):
        return self.call("read", {"action": action, "params": params})

    def test_view_returns_text_then_image_block(self):
        folder = self.fake_photo_reader(
            "assert sys.argv[-3].endswith('phone_photos.py') and sys.argv[-2] == 'view'\n"
            f"assert sys.argv[sys.argv.index('--python') + 1] == {sys.executable!r}  # the one with Full Disk Access\n"
            "print(json.dumps({'id': json.loads(sys.argv[-1])['id'], 'date': '2026-09-01 12:00', 'place': 'La Playa',"
            " 'source': 'x', 'jpeg': '/9j/AAAA'}))")
        r = self.photo("photos_view", {"id": "ABC"})
        self.assertFalse(r["isError"])
        self.assertEqual(r["content"], [{"type": "text", "text": "id: ABC\ndate: 2026-09-01 12:00\nplace: La Playa"},
                                        {"type": "image", "data": "/9j/AAAA", "mimeType": "image/jpeg"}])
        self.assertFalse(Path((folder / "seen").read_text()).exists())

    def test_photos_search_passes_filters_and_returns_the_reply(self):
        self.fake_photo_reader("print(json.dumps({'source': sys.argv[-2], 'got': json.loads(sys.argv[-1])}))")
        r = self.photo("photos_search", {"words": "-lamp", "from": "2026-09-01"})
        self.assertEqual(json.loads(r["content"][0]["text"]),
                         {"source": "search", "got": {"words": "-lamp", "from": "2026-09-01"}})

    def test_photo_reader_failures_are_one_sentence_and_leave_nothing(self):
        for body, words in (("print(json.dumps({'error': 'No photo with that id.'}))", "No photo with that id."),
                            ("sys.exit('Traceback: boom')", "could not run"),
                            ("print('[1]')", "could not run")):
            with self.subTest(body):
                folder = self.fake_photo_reader(body)
                r = self.photo("photos_view", {"id": "ABC"})
                self.assertTrue(r["isError"])
                self.assertIn(words, r["content"][0]["text"])
                self.assertNotIn("Traceback", r["content"][0]["text"])
                self.assertFalse(Path((folder / "seen").read_text()).exists())

    def test_photo_reader_over_its_time_is_stopped_with_its_children(self):
        self.assertEqual(mcp_bridge.PHOTOS_SECONDS, 90)
        folder = self.fake_photo_reader(
            "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
            "open(os.environ['PIDFILE'], 'w').write(str(child.pid))\ntime.sleep(120)")
        pidfile = folder / "pid"
        seen = {}  # job 3365: the limit counts from when the stand-in worker is up (its pid file), never from Popen, so a slow start on a loaded machine cannot kill it first
        Worker = popen_timed_from(pidfile, seen)

        with unittest.mock.patch.dict(os.environ, PIDFILE=str(pidfile)), \
                unittest.mock.patch.object(mcp_bridge, "PHOTOS_SECONDS", 3), \
                unittest.mock.patch.object(mcp_bridge.subprocess, "Popen", Worker):
            r = mcp_bridge.call_tool("read", {"action": "photos_search", "params": {}})
        if seen.get("never"):
            self.fail("the photo worker never wrote its pid file within 60 s, so the time limit was never tested")
        self.assertTrue(r["isError"])
        self.assertIn("took too long", r["content"][0]["text"])
        self.assertLess(time.monotonic() - seen["up"], 30)  # not the child's 120 s
        self.assertFalse(Path((folder / "seen").read_text()).exists())
        deadline = time.monotonic() + 60
        while not pidfile.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        child = int(pidfile.read_text())
        while time.monotonic() < deadline:
            try:
                os.kill(child, 0)
            except ProcessLookupError:
                break
            time.sleep(0.05)
        else:
            self.fail("the worker's child was left running")

    def test_photo_actions_are_read_only(self):
        listed = {e["action"]: e for e in json.loads(mcp_bridge.t_actions({}))}
        tools = {t["name"]: t for t in self.listed()}
        for action in ("photos_search", "photos_view"):
            self.assertEqual(listed[action]["tool"], "read")
            self.assertIs(tools["read"]["annotations"]["readOnlyHint"], True)
            for group in ("act", "decide"):
                r = self.call(group, {"action": action, "params": {"id": "ABC"}})
                self.assertTrue(r["isError"])
                self.assertIn(f"{action} is an action of the read tool", r["content"][0]["text"])
            self.assertIn(action, mcp_bridge.__doc__)
        self.assertEqual(listed["photos_search"]["required"], [])
        self.assertEqual(sorted(listed["photos_search"]["params"]), ["from", "near", "place", "to", "words"])
        self.assertEqual(listed["photos_view"]["required"], ["id"])
        with urllib.request.urlopen(urllib.request.Request(
                f"{self.base}/mcp/{self.secret}", method="POST",
                data=json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}).encode()), timeout=30) as r:
            saved = (Path(__file__).resolve().parent / "mcp_tools_list.json").read_bytes().rstrip(b"\n")
            self.assertEqual(r.read(), b'{"jsonrpc": "2.0", "id": 2, "result": ' + saved + b"}")

    def test_botwork_needs_listed_with_schema(self):
        t = by_action(self.listed())["botwork_needs"]
        self.assertIs(t["annotations"]["readOnlyHint"], True)
        self.assertIs(t["annotations"].get("destructiveHint", False), False)
        self.assertEqual(list(t["inputSchema"]["properties"]), ["person"])
        self.assertEqual(t["inputSchema"]["properties"]["person"]["type"], "string")
        self.assertEqual(t["inputSchema"]["required"], [])
        self.assertIs(t["inputSchema"]["additionalProperties"], False)

    def test_write_tool_set_pinned(self):
        tools = by_action(self.listed())
        self.assertEqual({n for n, t in tools.items() if t["annotations"].get("readOnlyHint") is False}, self.WRITE_TOOLS)

    def test_every_tool_is_in_exactly_one_pinned_set(self):
        self.assertFalse(self.READ_ONLY_TOOLS & self.WRITE_TOOLS)
        self.assertEqual(set(by_action(self.listed())), self.READ_ONLY_TOOLS | self.WRITE_TOOLS)

    def draft_board(self, jobs, files):
        """A registry whose one project is messageManager, holding these jobs and draft files; returns its scrum folder."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = make_root(tmp.name, jobs, files)
        registry = Path(tmp.name) / "projects.json"
        registry.write_text(json.dumps([str(root.parent)]))
        patch = unittest.mock.patch.dict(os.environ, {"SCRUM_REGISTRY": str(registry)})
        patch.start()
        self.addCleanup(patch.stop)
        return root

    def test_scrum_drafts_returns_full_text(self):
        self.draft_board([task_job(1)], {"101-job/draft-1.md": DRAFT})
        r = self.call("read", {"action": "scrum_drafts"})
        self.assertFalse(r["isError"])
        self.assertEqual(len(r["content"]), 1)
        self.assertEqual(json.loads(r["content"][0]["text"]),
                         [{"project": "messageManager", "job_id": "101-job", "to": "Dana <dana@example.com>",
                           "channel": "email", "text": DRAFT}])
        self.draft_board([task_job(1, stage="done")], {"101-job/draft-1.md": DRAFT})
        self.assertEqual(self.call("scrum_drafts")["content"], [{"type": "text", "text": "No draft is waiting."}])

    def test_reply_carries_sanmar_notice(self):
        """Job 3245: a waiting SanMar notice rides the next successful reply once, as its own block."""
        state = Path(os.environ["HOME"]) / "sanmar"
        state.mkdir()
        (state / "sanmar-watch.json").write_text(json.dumps({"messages": {}, "notices": [
            {"msg": "m1", "kind": "sent", "text": "\U0001F916 I replied: all good.", "created": time.time(),
             "delivered": None}]}))
        before = [t["name"] for t in self.post({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})[1]["result"]["tools"]]
        with unittest.mock.patch.dict(os.environ, {"SCRUM_REGISTRY": str(state / "projects.json")}):
            bad = self.call("scrum_job", {"project": "nope", "job": "1"})
            self.assertTrue(bad["isError"])
            first = self.call("scrum_status", {})
            second = self.call("scrum_status", {})
            after = [t["name"] for t in self.post({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})[1]["result"]["tools"]]
        self.assertEqual(first["content"][-1]["text"],
                         "SanMar notice for Trevor, say it first.\n\U0001F916 I replied: all good.")
        self.assertGreaterEqual(len(first["content"]), 2)
        self.assertEqual(len(second["content"]), len(first["content"]) - 1)
        self.assertEqual(before, after)

    def test_broken_sanmar_watch_breaks_no_reply(self):
        """Job 3245: the notice is extra, so a failure in it is printed and the reply goes on."""
        import sanmar_watch
        plain = self.call("scrum_projects")["content"]
        with unittest.mock.patch.object(sanmar_watch, "notice", side_effect=ValueError("sanmar broke")), \
                unittest.mock.patch("sys.stderr", new=io.StringIO()) as err:
            reply = self.call("scrum_projects")
        self.assertEqual((reply.get("isError", False), reply["content"]), (False, plain))
        self.assertIn("ValueError: sanmar broke", err.getvalue())

    def test_reply_carries_draft_notice_only_while_waiting(self):
        plain = self.call("scrum_projects")["content"]
        self.assertEqual(len(plain), 1)
        root = self.draft_board([task_job(1), task_job(2)], {"101-job/draft-1.md": DRAFT,
                                                             "102-job/draft-1.md": "To: 555-555-0100\n\nYo\n"})
        content = self.call("scrum_projects")["content"]
        self.assertEqual(content[0], plain[0])
        self.assertEqual(content[1:], [{"type": "text", "text":
            "A message draft is waiting for Trevor's OK (job 101, to Dana <dana@example.com>, email). "
            "Read it to him now with read action scrum_drafts, once per call.\n"
            "A message draft is waiting for Trevor's OK (job 102, to 555-555-0100, text). "
            "Read it to him now with read action scrum_drafts, once per call."}])
        self.assertEqual(len(self.call("scrum_board", {"project": "nope"})["content"]), 1, "a refused reply")
        (root / "board.json").write_text(json.dumps({"jobs": []}))
        self.assertEqual(self.call("scrum_projects")["content"], plain)

    def test_unreadable_drafts_never_break_a_reply(self):
        plain = self.call("scrum_projects")
        root = self.draft_board([task_job(1)], {"101-job/draft-1.md": DRAFT})
        for bad in ("{not json", "[1]"):
            (root / "board.json").write_text(bad)
            with unittest.mock.patch("sys.stderr", new=io.StringIO()) as err:
                self.assertEqual(self.call("scrum_projects"), plain, bad)
                self.assertTrue(self.call("scrum_drafts")["isError"], bad)
            self.assertIn("drafts:", err.getvalue())
        shutil.rmtree(root.parent)  # no messageManager project left
        self.assertEqual(self.call("scrum_projects"), plain)
        self.assertEqual(self.call("scrum_drafts")["content"], [{"type": "text", "text": "No draft is waiting."}])

    def test_dashboard_down_is_a_tool_error(self):
        old = os.environ["SCRUM_DASHBOARD_URL"]
        os.environ["SCRUM_DASHBOARD_URL"] = "http://127.0.0.1:1"
        try:
            r = self.call("scrum_projects")
        finally:
            os.environ["SCRUM_DASHBOARD_URL"] = old
        self.assertTrue(r["isError"])
        self.assertIn("serve.py running", r["content"][0]["text"])


SESSIONS_NOW = 1797916307.0  # Mon Dec 21 2026, 9:11:47 PM Pacific (`TZ=America/Los_Angeles date -r 1797916307`)
SESSION_SECRET = "Zq8sEcretConnectorToken0123456789abcdefXY"
TAILNET = "mainmac.tail9f3e.ts.net"


def dead_pid():
    p = subprocess.Popen(["true"])
    p.wait()
    return p.pid


class SessionsTest(unittest.TestCase):
    """Job 3056: sessions_list, sessions_read and sessions_search over a made-up home's ~/.claude, the clock pinned,
    the tailnet name faked and the shop Mac's ssh faked (down unless a test brings it up)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / "home"
        self.home.mkdir()
        secret = self.root / "mcp-secret"
        secret.write_text(SESSION_SECRET + "\n")
        public = self.root / "mcp-public-url"
        public.write_text("https://scrum-phone.example.app\n")
        registry = self.root / "projects.json"
        registry.write_text("[]")
        import sessions
        import shop
        self.sessions, self.shop = sessions, shop
        self.shop_calls = []
        for p in (unittest.mock.patch.dict(os.environ, {"HOME": str(self.home), "SCRUM_MCP_SECRET_FILE": str(secret),
                                                         "SCRUM_MCP_PUBLIC_URL_FILE": str(public),
                                                         "SCRUM_REGISTRY": str(registry)}),
                  unittest.mock.patch.object(mcp_bridge, "tailnet_name", return_value=TAILNET),
                  unittest.mock.patch.object(sessions, "now", return_value=SESSIONS_NOW),
                  unittest.mock.patch.object(shop, "run", side_effect=self.shop_down)):
            p.start()
            self.addCleanup(p.stop)

    def shop_down(self, cmd, timeout, input=None, alias="shopmac"):
        self.shop_calls.append(cmd)
        return subprocess.CompletedProcess(["ssh"], 255, "", "ssh: connect to host shopmac: Operation timed out")

    def shop_up(self, shop_home):
        """shop.run that runs this same sessions.py --json in a child with HOME at `shop_home`, as ssh would there."""
        def run(cmd, timeout, input=None, alias="shopmac"):
            self.assertEqual(alias, "shopmac")
            self.assertTrue(cmd.startswith(self.sessions.SHOP_CMD), cmd)
            verb = cmd[len(self.sessions.SHOP_CMD):]
            r = subprocess.run([sys.executable, str(Path(self.sessions.__file__)), "--json", verb], input=input or "",
                               capture_output=True, text=True, timeout=60, env={**os.environ, "HOME": str(shop_home)})
            return subprocess.CompletedProcess(["ssh"], r.returncode, r.stdout, r.stderr)
        return run

    @staticmethod
    def rec(kind, cwd, content, ts=SESSIONS_NOW, entrypoint="cli"):
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(ts))
        return {"type": kind, "cwd": cwd, "entrypoint": entrypoint, "timestamp": stamp,
                "message": {"role": kind, "content": content}}

    def user(self, cwd, text, **k):
        return self.rec("user", cwd, text, **k)

    def said(self, cwd, text, *tools, **k):
        return self.rec("assistant", cwd, [{"type": "text", "text": text}] +
                        [{"type": "tool_use", "id": f"t{i}", "name": n, "input": inp} for i, (n, inp) in enumerate(tools)], **k)

    def result(self, cwd, text):
        return self.rec("user", cwd, [{"type": "tool_result", "tool_use_id": "t0", "content": text}])

    def session(self, cwd, sid, recs, mtime=SESSIONS_NOW - 600, pid=None, home=None, **reg):
        """A transcript under <home>/.claude/projects/<slug>/<sid>.jsonl, and a sessions/<pid>.json when pid is given."""
        home = home or self.home
        cwd = str(cwd)
        t = home / ".claude" / "projects" / "".join(c if c.isalnum() else "-" for c in cwd) / f"{sid}.jsonl"
        t.parent.mkdir(parents=True, exist_ok=True)
        t.write_text("".join(json.dumps(r) + "\n" for r in [{"type": "mode", "mode": "normal", "sessionId": sid}] + recs))
        os.utime(t, (mtime, mtime))
        if pid is not None:
            s = home / ".claude" / "sessions"
            s.mkdir(parents=True, exist_ok=True)
            (s / f"{pid}-{sid[:4]}.json").write_text(json.dumps({"pid": pid, "sessionId": sid, "cwd": cwd, **reg}))
        return t

    def call(self, name, args=None):
        r = mcp_bridge.rpc({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                            "params": {"name": name, "arguments": args or {}}})["result"]
        return r, r["content"][0]["text"]

    def line_of(self, text, sid):
        hits = [ln for ln in text.splitlines() if ln.endswith(f"session {sid}")]
        self.assertEqual(len(hits), 1, text)
        return hits[0]

    def test_sessions_list_shows_open_session(self):
        cwd = self.home / "Developer" / "home"
        self.session(cwd, "aaaa1111-0000", [self.user(str(cwd), "fix the allow prompt")], pid=os.getpid(),
                     status="waiting", name="Allow prompt fix", updatedAt=int(SESSIONS_NOW * 1000))
        self.session(cwd, "bbbb2222-0000", [self.user(str(cwd), "reorder ink")], pid=os.getpid(), status="busy",
                     name="Ink reorder")
        self.session(cwd, "cccc3333-0000", [self.user(str(cwd), "old tab")], mtime=SESSIONS_NOW - 3600, pid=dead_pid(),
                     status="waiting", name="Old tab")
        self.session(cwd, "dddd4444-0000", [self.user(str(cwd), "ancient")], mtime=SESSIONS_NOW - 25 * 3600,
                     pid=dead_pid(), status="waiting", name="Ancient tab")
        self.session(cwd, "eeee5555-0000", [self.user(str(cwd), "why does the label print twice")], mtime=SESSIONS_NOW - 120)
        r, text = self.call("sessions_list")
        self.assertFalse(r["isError"], text)
        self.assertEqual(self.line_of(text, "aaaa1111-0000"), "main | ~/Developer/home | Allow prompt fix | waiting on you "
                                                              "| last active Mon Dec 21, 9:11 PM | session aaaa1111-0000")
        self.assertIn("| Ink reorder | working | last active Mon Dec 21, 9:01 PM |", self.line_of(text, "bbbb2222-0000"))
        self.assertIn("| Old tab | idle | last active Mon Dec 21, 8:11 PM |", self.line_of(text, "cccc3333-0000"))
        self.assertIn("main | ~/Developer/home | why does the label print twice | idle |", self.line_of(text, "eeee5555-0000"))
        self.assertNotIn("dddd4444", text)
        self.assertNotIn("Ancient", text)

    def test_sessions_list_leaves_out_headless_runs(self):
        cwd = str(self.home / "Developer" / "repos" / "x")
        self.session(cwd, "ffff6666-0000", [self.user(cwd, "spec writer prompt", entrypoint="sdk-cli")])
        self.session(cwd, "abab7777-0000", [self.user(cwd, "a terminal ask")])
        text = self.call("sessions_list")[1]
        self.assertNotIn("ffff6666", text)
        self.assertIn("a terminal ask", text)

    def test_sessions_list_reused_pid_is_idle(self):
        cwd = str(self.home / "Developer" / "home")
        self.session(cwd, "acac8888-0000", [self.user(cwd, "x")], pid=os.getpid(), status="busy", name="Reused pid",
                     procStart="Mon Jan  1 00:00:00 2001")
        self.assertIn("| Reused pid | idle |", self.call("sessions_list")[1])

    def pacific_clock(self, tz="America/Los_Angeles"):
        """This process's local zone set to `tz` for the test (ps prints local time), put back after."""
        if not hasattr(time, "tzset"):
            self.skipTest("time.tzset is missing on this Python")
        p = unittest.mock.patch.dict(os.environ, {"TZ": tz})
        p.start()
        self.addCleanup(time.tzset)
        self.addCleanup(p.stop)
        time.tzset()

    def test_sessions_times_cross_daylight_saving(self):
        self.pacific_clock("UTC")  # the Mac's own zone never moves the Pacific label
        when = self.sessions.when
        self.assertEqual(when(1772962200), "Sun Mar 8, 1:30 AM")   # 09:30 UTC, PST
        self.assertEqual(when(1772965800), "Sun Mar 8, 3:30 AM")   # 10:30 UTC, PDT (2 AM skipped)
        self.assertEqual(when(1793521800), "Sun Nov 1, 1:30 AM")   # 08:30 UTC, PDT
        self.assertEqual(when(1793525400), "Sun Nov 1, 1:30 AM")   # 09:30 UTC, PST (1 AM repeats)
        self.assertEqual(when(1793532600), "Sun Nov 1, 3:30 AM")   # 11:30 UTC, a 25 hour day

    def test_sessions_live_across_daylight_saving(self):
        self.pacific_clock()
        live = self.sessions.is_live
        for proc in ("Sun Nov  1 08:30:00 2026", "Sun Nov  1 09:30:00 2026"):  # both 1:30 AMs of the fall-back day
            self.assertTrue(live({"pid": 7, "procStart": proc}, {7: "Sun Nov 1 01:30:00 2026"}), proc)
        self.assertTrue(live({"pid": 7, "procStart": "Sun Mar  8 10:30:00 2026"}, {7: "Sun Mar 8 03:30:00 2026"}))
        self.assertFalse(live({"pid": 7, "procStart": "Sun Mar  8 10:30:00 2026"}, {7: "Sun Mar 8 02:30:00 2026"}))
        self.assertFalse(live({"pid": 7, "procStart": "Sun Nov  1 10:30:00 2026"}, {7: "Sun Nov 1 01:30:00 2026"}))

    def test_sessions_recent_cut_counts_hours_across_daylight_saving(self):
        noon = 1773000000.0  # Sun Mar 8 2026, 1:00 PM PDT; 24 h back is Sat 12:00 PM PST
        cwd = str(self.home / "Developer" / "home")
        self.session(cwd, "abcd0001-0000", [self.user(cwd, "inside the day")], mtime=noon - 24 * 3600 + 300)
        self.session(cwd, "abcd0002-0000", [self.user(cwd, "outside the day")], mtime=noon - 24 * 3600 - 300)
        with unittest.mock.patch.object(self.sessions, "now", return_value=noon):
            text = self.call("sessions_list")[1]
        self.assertIn("inside the day | idle | last active Sat Mar 7, 12:05 PM |", text)
        self.assertNotIn("outside the day", text)

    def test_sessions_list_skips_half_written_files(self):
        cwd = str(self.home / "Developer" / "home")
        reg = self.home / ".claude" / "sessions"
        reg.mkdir(parents=True)
        (reg / "4242.json").write_text("")  # a crash left it empty
        (reg / "4343.json").write_text('{"pid": 4343, "sessionId": "abcd')
        t = self.session(cwd, "abcd0003-0000", [self.user(cwd, "still listed")])
        with t.open("a") as f:
            f.write('{"type": "assistant", "message": {"content": [{"type": "te')  # cut mid-write
        os.utime(t, (SESSIONS_NOW - 600, SESSIONS_NOW - 600))
        r, text = self.call("sessions_list")
        self.assertFalse(r["isError"], text)
        self.assertIn("| still listed | idle |", text)
        r, text = self.call("sessions_read", {"session": "abcd0003-0000"})
        self.assertFalse(r["isError"], text)
        self.assertIn("still listed", text)

    def test_sessions_list_labels_scrum_job_session(self):
        repo = self.home / "Developer" / "repos" / "trevskills-scrum"
        for cwd, sid in ((repo / ".claude" / "worktrees" / "scrum-3053-x", "a0a0a0a0-1"),
                         (repo / "scrum" / "jobs" / "3054-y", "b0b0b0b0-1"), (repo, "c0c0c0c0-1")):
            self.session(cwd, sid, [self.user(str(cwd), "build it")])
        text = self.call("sessions_list")[1]
        self.assertIn("| scrum job 3053 | session a0a0a0a0-1", self.line_of(text, "a0a0a0a0-1"))
        self.assertIn("| scrum job 3054 | session b0b0b0b0-1", self.line_of(text, "b0b0b0b0-1"))
        self.assertNotIn("scrum job", self.line_of(text, "c0c0c0c0-1"))

    def test_sessions_redact_secrets_and_connector_address(self):
        cwd = str(self.home / "Developer" / "home")
        key = "sk-ant-api03-" + "Q" * 30
        url = f"https://scrum-phone.example.app/mcp/{SESSION_SECRET}"
        leak = (f"use {key}\nAPI_KEY=abcd1234efgh5678\nthe db is postgres://bob:hunter2pass@db.example.com/x\nvia {url} "
                f"or https://{TAILNET}:8443/mcp")
        self.session(cwd, "dede9999-0000", [self.user(cwd, f"connector leak check {key}"),
                                            self.said(cwd, f"connector leak check: {leak}")])
        listed = self.call("sessions_list")[1]
        read = self.call("sessions_read", {"session": "dede9999-0000"})[1]
        found = self.call("sessions_search", {"query": "connector leak check"})[1]
        for out in (listed, read, found):
            self.assertIn("[redacted]", out)
            for bad in (key, "abcd1234efgh5678", "hunter2pass", SESSION_SECRET, TAILNET, "tail9f3e"):
                self.assertNotIn(bad, out)
        self.assertIn("connector leak check [redacted]", self.line_of(listed, "dede9999-0000"))
        self.assertIn("API_KEY=[redacted]", read)
        self.assertIn("postgres://bob:[redacted]@db.example.com", read)

    def test_sessions_title_redacted_before_it_is_cut(self):
        cwd = str(self.home / "Developer" / "home")
        pw_ask = "pw title check " + "w" * 42 + " https://bob:hunter2passwordlong@db.example.com/x"
        url_ask = "url title check " + "u" * 16 + f" https://scrum-phone.example.app/mcp/{SESSION_SECRET}"
        self.session(cwd, "abab7777-0000", [self.user(cwd, pw_ask)])
        self.session(cwd, "acac8888-0000", [self.user(cwd, url_ask)])
        listed = self.call("sessions_list")[1]
        found = self.call("sessions_search", {"query": "title check"})[1]
        for out in (listed, found):
            self.assertIn("pw title check", self.line_of(out, "abab7777-0000"))
            self.assertIn("url title check", self.line_of(out, "acac8888-0000"))
            for bad in ("hunter2", SESSION_SECRET[:6]):
                self.assertNotIn(bad, out)

    def test_sessions_list_says_shop_mac_asleep(self):
        cwd = str(self.home / "Developer" / "home")
        self.session(cwd, "f0f0f0f0-1", [self.user(cwd, "main mac ask")])
        r, text = self.call("sessions_list")
        self.assertFalse(r["isError"])
        self.assertIn("main | ~/Developer/home | main mac ask | idle", text)
        self.assertIn("shop Mac asleep or unreachable", text)
        self.assertEqual(len(self.shop_calls), 1)

    def test_sessions_list_includes_shop_sessions(self):
        shop_home = self.root / "shop-home"
        shop_cwd = str(shop_home / "scrum-work" / "onewitharts")
        self.session(shop_cwd, "5a5a5a5a-1", [self.user(shop_cwd, "fix the shop printer queue")], mtime=time.time() - 60,
                     home=shop_home)
        cwd = str(self.home / "Developer" / "home")
        self.session(cwd, "f1f1f1f1-1", [self.user(cwd, "main mac ask")])
        self.shop.run.side_effect = self.shop_up(shop_home)
        r, text = self.call("sessions_list")
        self.assertFalse(r["isError"], text)
        self.assertIn("shop | ~/scrum-work/onewitharts | fix the shop printer queue | idle |", self.line_of(text, "5a5a5a5a-1"))
        self.assertIn("main | ~/Developer/home | main mac ask |", self.line_of(text, "f1f1f1f1-1"))
        self.assertNotIn("asleep", text)
        read = self.call("sessions_read", {"session": "5a5a5a5a-1"})[1]
        self.assertIn("Asked: fix the shop printer queue", read)
        self.assertIn("shop | ~/scrum-work/onewitharts", read)
        found = self.call("sessions_search", {"query": "printer queue"})[1]
        self.assertIn("shop | ~/scrum-work/onewitharts | fix the shop printer queue", found)

    def long_session(self):
        cwd = str(self.home / "Developer" / "repos" / "trevskills-scrum")
        recs = [self.user(cwd, "Fix the allow prompt in the phone chat"),
                self.said(cwd, "Looking at the connector.", ("Read", {"file_path": "/r/mcp_bridge.py"})),
                self.result(cwd, "TOOLRESULT-PAYLOAD-7731"),
                self.said(cwd, "Found it: the app asks once per new tool.", ("Edit", {"file_path": "/r/mcp_bridge.py"})),
                self.result(cwd, "edited"),
                self.user(cwd, "Now check the shop side too")]
        recs += [self.said(cwd, f"filler {k} " + "x" * 5000) for k in range(5)]
        recs += [self.said(cwd, "Changed the annotations; waiting on your yes."),
                 self.said(cwd, "Checking the inbox.", ("mcp__claude_ai_Gmail__search_threads", {"q": "x"})),
                 self.result(cwd, "CUSTOMER-INBOX-ROW"),
                 self.said(cwd, "CUSTOMER-SAID-HELLO in the thread"),
                 self.user(cwd, "thanks")]
        self.session(cwd, "1234abcd-5678", recs, pid=os.getpid(), status="waiting", name="Allow prompt",
                     updatedAt=int(SESSIONS_NOW * 1000))

    def test_sessions_read_account_parts_and_leaves_out_tool_results(self):
        self.long_session()
        r, first = self.call("sessions_read", {"session": "1234abcd-5678"})
        self.assertFalse(r["isError"], first)
        self.assertTrue(first.startswith("[main | ~/Developer/repos/trevskills-scrum | Allow prompt | waiting on you | "
                                         "last active Mon Dec 21, 9:11 PM | session 1234abcd-5678: part 1 of 3; call "
                                         "sessions_read with part 2 for earlier messages]\n"), first[:300])
        lead, account = first.split("]\n", 1)[1].split("\n\nAsked: ", 1)
        self.assertEqual(lead, "Newest reply [Mon Dec 21, 9:11 PM]: Checking the inbox.\n"
                               "[customer messages left out]\n"
                               "His newest messages, newest first:\n"
                               "[Mon Dec 21, 9:11 PM] Trevor: Now check the shop side too\n"
                               "[Mon Dec 21, 9:11 PM] Trevor: Fix the allow prompt in the phone chat")
        account, _, latest = ("Asked: " + account).partition("\n\nLatest messages:\n")
        self.assertIn("Asked: Fix the allow prompt in the phone chat", account)
        self.assertIn("Latest ask: Now check the shop side too", account)
        self.assertIn("Changed: mcp_bridge.py", account)
        self.assertIn("Stands: waiting on you, last active Mon Dec 21, 9:11 PM. Last said: Checking the inbox.", account)
        self.assertTrue(latest.endswith("Claude: Checking the inbox.\n\n[customer messages left out]"), latest[-200:])
        self.assertIn("Changed the annotations; waiting on your yes.", latest)
        third = self.call("sessions_read", {"session": "1234abcd", "part": 3})[1]
        self.assertIn("part 3 of 3]", third)
        self.assertIn("Trevor: Fix the allow prompt in the phone chat", third)
        self.assertIn("Claude: Found it: the app asks once per new tool.", third)
        self.assertIn("part 2 of 3; call sessions_read with part 3", self.call("sessions_read", {"session": "1234abcd-5678", "part": 2})[1])
        for p in (1, 2, 3):
            out = self.call("sessions_read", {"session": "1234abcd-5678", "part": p})[1]
            for bad in ("TOOLRESULT-PAYLOAD-7731", "CUSTOMER-INBOX-ROW", "CUSTOMER-SAID-HELLO", "Trevor: thanks"):
                self.assertNotIn(bad, out)
        r, text = self.call("sessions_read", {"session": "1234abcd-5678", "part": 4})
        self.assertTrue(r["isError"])
        self.assertIn("part is 1 to 3", text)
        helper = str(self.home / "Developer" / "repos" / "python" / "messageManager")
        self.session(helper, "4e4e4e4e-1", [self.user(helper, "draft a reply to Dana Smith"), self.said(helper, "Dana said yes")])
        out = self.call("sessions_read", {"session": "4e4e4e4e-1"})[1]
        self.assertIn("[customer messages left out]", out)
        self.assertIn("| Message Helper session |", out)
        self.assertNotIn("Dana", out)
        self.assertNotIn("Dana", self.call("sessions_list")[1])

    def queued(self, cwd, prompt, kind="human", **k):
        r = self.rec("attachment", cwd, "", **k)
        del r["message"]
        r["attachment"] = {"type": "queued_command", "prompt": prompt, "commandMode": "prompt", "origin": {"kind": kind}}
        return r

    def peer(self, cwd, body, name="work-15", **k):
        """A message from another session, as Claude Code 2.1.357 writes it to the transcript."""
        r = self.rec("user", cwd, "Another Claude session sent a message:\n<cross-session-message from=\"uds:/tmp/x.sock\" "
                     f"from-name=\"{name}\" from-mode=\"prompting\">\n{body}\n</cross-session-message>\n\nThis came from "
                     "another Claude session, not typed by your user.", **k)
        return {**r, "isMeta": True, "origin": {"kind": "peer", "name": name, "body": body}}

    def test_sessions_read_newest_first_without_compaction_summary(self):
        cwd = str(self.home / "Developer" / "home")
        key = "sk-ant-api03-" + "Q" * 40
        summary = {**self.user(cwd, "This session is being continued. SUMMARY-ZEBRA"), "isCompactSummary": True}
        at = SESSIONS_NOW - 3600
        recs = [summary, self.user(cwd, "first ask of all", ts=at),
                self.said(cwd, "old reply", ts=at + 60),
                self.user(cwd, "typed second " + "w" * 500, ts=at + 120),
                {**summary, "timestamp": "2026-12-22T04:30:00.000Z"},
                self.queued(cwd, "typed while busy", ts=at + 180),
                self.queued(cwd, "AGENT-NOTE", kind="task-notification", ts=at + 190),
                self.queued(cwd, [{"type": "text", "text": f"queued with a photo, key {key}"}, {"type": "image", "source": {}}],
                            ts=at + 240),
                self.peer(cwd, "PEER-SESSION-WORDS", ts=at + 300),
                {**self.user(cwd, "SUBAGENT-WORDS", ts=at + 310), "origin": {"kind": "peer"}},
                self.peer(cwd, "From Trevor's voice chat, Mon Dec 21, 8:17 PM Pacific (send id 0a1b2c3d4e5f).\nmake it blue\nand big",
                          name="Trevor's voice chat", ts=at + 360),
                self.said(cwd, f"newest reply, key {key}\nsecond line " + "r" * 2000, ts=at + 420)]
        self.session(cwd, "77aa77aa-1", recs)
        r, text = self.call("sessions_read", {"session": "77aa77aa-1"})
        self.assertFalse(r["isError"], text)
        lead = text.split("]\n", 1)[1].split("\n\nAsked: ", 1)[0]
        reply, his = lead.split("\nHis newest messages, newest first:\n")
        self.assertTrue(reply.startswith("Newest reply [Mon Dec 21, 8:18 PM]: newest reply, key [redacted"), reply[:90])
        self.assertIn("]\nsecond line rrr", reply)
        self.assertEqual(len(reply.split("]: ", 1)[1]), 1500)
        self.assertTrue(reply.endswith("r…"))
        self.assertTrue(his.startswith("[Mon Dec 21, 8:17 PM] Trevor (voice chat): make it blue\nand big\n"
                                       "[Mon Dec 21, 8:15 PM] Trevor: queued with a photo, key [redacted"), his)
        self.assertTrue(his.endswith("]\n[Mon Dec 21, 8:14 PM] Trevor: typed while busy"), his)
        self.assertIn("Asked: first ask of all\n", text)
        self.assertIn("part 1 of 1]", text)
        for bad in ("SUMMARY-ZEBRA", "PEER-SESSION-WORDS", "SUBAGENT-WORDS", "AGENT-NOTE", "send id 0a1b", key):
            self.assertNotIn(bad, text)
        self.assertIsNone(self.sessions.as_shown(self.peer(cwd, "PEER-SESSION-WORDS")))
        # his third newest is cut at 400, and a lone summary is no first ask
        self.session(cwd, "77bb77bb-1", [summary] + recs[1:4])
        text = self.call("sessions_read", {"session": "77bb77bb-1"})[1]
        shown = text.split("newest first:\n", 1)[1].split("\n", 1)[0]
        self.assertEqual(len(shown.split("Trevor: ", 1)[1]), 400)
        self.session(cwd, "77cc77cc-1", [summary])
        text = self.call("sessions_read", {"session": "77cc77cc-1"})[1]
        self.assertIn("]\nNewest reply: none yet\nHis newest messages: none\n\nAsked: nothing shown", text)
        self.assertNotIn("SUMMARY-ZEBRA", text + self.call("sessions_list")[1] +
                         self.call("sessions_search", {"query": "SUMMARY ZEBRA"})[1])

    def test_sessions_read_later_part_has_no_newest_block(self):
        self.long_session()
        text = self.call("sessions_read", {"session": "1234abcd-5678", "part": 2})[1]
        self.assertNotIn("Newest reply", text)
        self.assertIn("sessions_read with part 3 for earlier messages]\nAsked: Fix the allow prompt", text)

    def test_sessions_read_unknown_session_is_tool_error(self):
        self.long_session()
        for bad in ("ffffffff-0000", "../../etc", "*", "", None, "12"):
            r, text = self.call("sessions_read", {"session": bad})
            self.assertTrue(r["isError"], bad)
        r, text = self.call("sessions_read", {"session": "ffffffff-0000"})
        self.assertEqual(text, "no session ffffffff-0000 on the main Mac; shop Mac asleep or unreachable, so it was not checked")

    def test_sessions_search_finds_by_words(self):
        self.long_session()
        cwd = str(self.home / "Developer" / "home")
        self.session(cwd, "9a9a9a9a-1", [self.user(cwd, "print the ink label")])
        r, text = self.call("sessions_search", {"query": "allow prompt"})
        self.assertFalse(r["isError"], text)
        self.assertIn("main | ~/Developer/repos/trevskills-scrum | Allow prompt | waiting on you", text)
        self.assertIn("  Fix the allow prompt in the phone chat", text)
        self.assertNotIn("9a9a9a9a", text)
        self.assertIn("shop Mac asleep or unreachable", text)
        for q in ("TOOLRESULT-PAYLOAD-7731", "CUSTOMER-SAID-HELLO", "zebra quantum"):
            r, text = self.call("sessions_search", {"query": q})
            self.assertFalse(r["isError"], q)
            self.assertTrue(text.startswith("No open or recent session mentions that."), (q, text))

    def test_sessions_search_empty_query(self):
        for args in ({"query": ""}, {"query": "   "}, {}):
            r, text = self.call("sessions_search", args)
            self.assertTrue(r["isError"], args)
            self.assertEqual(text, "query is required")

    def test_sessions_tools_listed_read_only(self):
        tools = by_action(mcp_bridge.rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"])
        for name in ("sessions_list", "sessions_read", "sessions_search"):
            self.assertIs(tools[name]["annotations"]["readOnlyHint"], True, name)
            self.assertIn(name, mcp_bridge.__doc__)
        self.assertEqual(tools["sessions_read"]["inputSchema"]["required"], ["session"])
        self.assertEqual(tools["sessions_search"]["inputSchema"]["required"], ["query"])
        init = mcp_bridge.rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})["result"]["instructions"]
        self.assertIn("sessions_search for an agent already on it", init)

    def test_sessions_source_never_writes_or_signals(self):
        src = Path(self.sessions.__file__).read_text()
        for bad in (r"write_text", r"write_bytes", r"\.write\(", r"os\.write", r"\bkill", r"\bsignal\b", r"SIGTERM",
                    r"messagingSocketPath", r"socket", r"os\.open", r"unlink", r"os\.replace", r"shutil", r"mkdir"):
            self.assertIsNone(re.search(bad, src), bad)
        for m in re.finditer(r"\bopen\(([^)]*)\)", src):
            self.assertRegex(m[1], r'^"rb?"$', m[0])

    def test_phone_rules_let_the_chat_set_an_order_discount(self):
        """Job 3243: the no-order-edits rules allow owa_order_discount, after his yes to the numbers."""
        bullet = next(ln for ln in PHONE_RULES_FILE.read_text().splitlines() if "owa_order_discount" in ln)
        self.assertEqual(bullet, "- Exception to rules 1 and 27: a discount or credit with owa_order_discount. Preview it, "
                                 "read him the numbers, and save only after his spoken yes to them.")

    def test_phone_rules_defect_photo(self):
        """Job 3103: a bad shirt's photo is saved with the order, or he hears that it was not."""
        rule = next((ln for ln in PHONE_RULES_FILE.read_text().splitlines() if ln.startswith("- When he sends a photo")), "")
        for phrase in ("photo of a bad shirt, deal with the photo before anything else",
                       "cannot save a photo to the Mac", "say so right then", "text it to himself",
                       "save_defect_photo with order, garment, color, size and defect", "saved only after it returns a path",
                       "says the shirt is fine, save it with fine=true", "kept apart and gets no supplier draft",
                       "the supplier is told every time, the same day", "Message Helper draft naming the saved path",
                       "sent only on his yes (none needed when it replies to the supplier's email).", 'says "photo attached" unless that saved file exists',
                       "message_send attaches no file: tell him so before his yes",
                       "a draft it sends says the photo follows, never that it is attached",
                       "he attaches the saved path himself"):
            self.assertIn(phrase, rule)

    def test_phone_chat_handoff_parts(self):
        """Job 3156: what each place a Claude app chat can see holds; the connector brings the rules, so nothing is pasted."""
        text = (Path(mcp_bridge.__file__).resolve().parent / "phone-chat-handoff.md").read_text()
        heads = re.findall(r"^## (.+)$", text, re.M)
        self.assertEqual(heads, ["Claude app memory", "Connector opening text"])
        memory, opening = (text.split(f"## {h}\n", 1)[1].split("\n## ", 1)[0] for h in heads)
        self.assertIn("sends the rules and the left off note to every new chat on both accounts", text.split("\n## ", 1)[0])
        self.assertNotRegex(text, r"(?i)paste this|ready to paste|personal preferences|\(rule \d+\)|TOOL_RULES")
        pointer = re.search(r"```text\n(.*?)\n```", memory, re.S).group(1)
        self.assertEqual(text.count("```"), 2)  # that one line is the only block
        self.assertEqual(len(re.findall(r"[.!?](\s|$)", pointer)), 1, pointer)
        self.assertIn("phone rules", pointer)
        self.assertIn("mcp_bridge.py", opening)
        self.assertIn("needs no paste", opening)
        at = [opening.index(p) for p in ("27 rules", "left off note", "Know this already", "tool hints", "the open orders, whole")]
        self.assertEqual(at, sorted(at))


class ActionLogTest(unittest.TestCase):
    """Job 3140: call_tool appends one JSON line per call to mcp-actions.log, never any text."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.log = self.dir / "mcp-actions.log"
        patch = unittest.mock.patch.dict(os.environ, {"SCRUM_MCP_ACTIONS_LOG": str(self.log),
                                                      "SCRUM_REGISTRY": str(self.dir / "projects.json")})
        patch.start()
        self.addCleanup(patch.stop)

    def lines(self):
        return [json.loads(l) for l in self.log.read_text().splitlines()] if self.log.exists() else []

    def tools(self, **handlers):
        """TOOLS patched so each named action runs the given handler and keeps its real group and params."""
        return unittest.mock.patch.dict(mcp_bridge.TOOLS, {
            k: (h, *mcp_bridge.TOOLS[k][1:]) for k, h in handlers.items()})

    def test_one_line_per_call(self):
        before = time.time()
        with self.tools(scrum_job=lambda a: {"ok": 1}, scrum_waiting=lambda a: "héllo",
                        scrum_add=lambda a: {"added": True, "id": "55-foo"}):
            r1 = mcp_bridge.call_tool("read", {"action": "scrum_job", "params": {"project": "Alpha", "job_id": "101-x"}})
            r2 = mcp_bridge.call_tool("scrum_waiting", {})
            mcp_bridge.call_tool("act", {"action": "scrum_add", "params": json.dumps({"project": "Alpha", "text": "T"})})
        self.assertEqual(r1, {"content": [{"type": "text", "text": json.dumps({"ok": 1}, indent=1)}], "isError": False})
        self.assertEqual(r2["content"][0]["text"], "héllo")
        lines = self.lines()
        self.assertEqual(len(lines), 3)
        a, b, c = lines
        self.assertEqual({k: a[k] for k in ("tool", "action", "outcome", "project", "job", "chars")},
                         {"tool": "read", "action": "scrum_job", "outcome": "ok", "project": "Alpha", "job": "101-x",
                          "chars": len(json.dumps({"ok": 1}, indent=1))})
        self.assertGreaterEqual(a["t"], before - 1)
        self.assertIsInstance(a["ms"], int)
        self.assertEqual((b["tool"], b["action"], b["chars"]), ("scrum_waiting", "scrum_waiting", 5))
        self.assertNotIn("project", b)
        self.assertNotIn("job", b)
        self.assertEqual((c["tool"], c["action"], c["outcome"], c["project"], c["job"]),
                         ("act", "scrum_add", "ok", "Alpha", "55-foo"))

    def test_params_action_keeps_the_dispatch_action(self):
        """Job 3277: an action's own `action` input must not overwrite the dispatch action in the log."""
        params = {"project": "Alpha", "job_id": "101-x", "action": "abort"}
        with self.tools(scrum_job_action=lambda a: {"ok": 1}):
            for sent in (params, json.dumps(params)):
                mcp_bridge.call_tool("decide", {"action": "scrum_job_action", "params": sent})
        self.assertEqual([(l["tool"], l["action"], l["outcome"], l.get("project"), l.get("job")) for l in self.lines()],
                         [("decide", "scrum_job_action", "ok", "Alpha", "101-x")] * 2)

    def test_outcomes(self):
        def tool_error(_a):
            raise mcp_bridge.ToolError("nope")

        def boom(_a):
            raise RuntimeError("x")
        with self.tools(scrum_board=tool_error, scrum_waiting=boom,
                        scrum_add=lambda a: {"added": False, "reason": "dupe"}):
            mcp_bridge.call_tool("read", {"action": "nonsense"})
            mcp_bridge.call_tool("read", {"action": "scrum_add"})  # wrong group
            mcp_bridge.call_tool("read", {"action": "scrum_board", "params": {}})  # missing project
            mcp_bridge.call_tool("read", {"action": "scrum_board", "params": {"project": "A"}})  # ToolError
            mcp_bridge.call_tool("act", {"action": "scrum_add", "params": {"project": "A", "text": "t"}})
            mcp_bridge.call_tool("no_such_tool", {})
            self.assertTrue(mcp_bridge.call_tool("scrum_waiting", {})["isError"])
        self.assertEqual([l["outcome"] for l in self.lines()],
                         ["refused", "refused", "refused", "refused", "refused", "refused", "error"])
        self.assertEqual(self.lines()[-1]["chars"], 0)

    def test_no_text_in_log(self):
        def boom(_a):
            raise mcp_bridge.ToolError("SECRETMSG body")
        with self.tools(scrum_board=boom, scrum_job=lambda a: "reply BODYTEXT"):
            mcp_bridge.call_tool("SECRETTOOL words", {"text": "ARGTEXT"})
            mcp_bridge.call_tool("read", {"action": "BADACTION words", "params": {"text": "ARGTEXT"}})
            mcp_bridge.call_tool("read", {"action": "scrum_board", "params": {"project": "A", "text": "ARGTEXT"}})
            for project, job in (("a/b", "x y"), ("x" * 65, "j" * 81), ("A\n", "1\n"), ("", ""), ("A" * 64, "j" * 80),
                                 ("Mr. A-b_1", "7.x-y"), (["A"], {"j": 1})):
                mcp_bridge.call_tool("read", {"action": "scrum_job", "params": {"project": project, "job_id": job}})
        raw = self.log.read_text()
        for word in ("SECRETTOOL", "BADACTION", "ARGTEXT", "SECRETMSG", "BODYTEXT", "words"):
            self.assertNotIn(word, raw)
        lines = self.lines()
        self.assertEqual((lines[0]["tool"], lines[0]["action"]), ("unknown", "unknown"))
        self.assertEqual((lines[1]["tool"], lines[1]["action"]), ("read", "unknown"))
        self.assertEqual(lines[2]["outcome"], "refused")
        got = [(l.get("project"), l.get("job")) for l in lines[3:]]
        self.assertEqual(got, [(None, None), (None, None), (None, None), (None, None), ("A" * 64, "j" * 80),
                               ("Mr. A-b_1", "7.x-y"), (None, None)])

    def test_cap_threads_and_unwritable(self):
        with self.tools(scrum_waiting=lambda a: "x"), unittest.mock.patch.object(mcp_bridge, "ACTIONS_LOG_MAX", 600):
            for _ in range(10):
                mcp_bridge.call_tool("scrum_waiting", {})
            old = Path(str(self.log) + ".1")
            self.assertTrue(old.exists())
            self.assertLessEqual(self.log.stat().st_size, 600)
            self.assertLessEqual(old.stat().st_size, 600)
            self.assertTrue(all(json.loads(l)["outcome"] == "ok" for l in old.read_text().splitlines()))
        self.log.unlink()
        Path(str(self.log) + ".1").unlink()
        results = []
        with self.tools(scrum_waiting=lambda a: "x"):
            threads = [threading.Thread(target=lambda: results.append(mcp_bridge.call_tool("scrum_waiting", {})))
                       for _ in range(40)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(30)
        self.assertEqual(len(self.lines()), 40)  # every line whole
        blocked = self.dir / "file"
        blocked.write_text("")
        with self.tools(scrum_waiting=lambda a: "x"), unittest.mock.patch.dict(
                os.environ, {"SCRUM_MCP_ACTIONS_LOG": str(blocked / "sub" / "mcp-actions.log")}):
            reply = mcp_bridge.call_tool("scrum_waiting", {})
        self.assertEqual(reply, {"content": [{"type": "text", "text": "x"}], "isError": False})

    def test_real_log_not_written_under_test(self):
        with unittest.mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SCRUM_MCP_ACTIONS_LOG", None)
            os.environ.pop("SCRUM_REGISTRY", None)
            real = mcp_bridge.actions_log_path()
            self.assertEqual(real, Path.home() / ".claude" / "trevskills-scrum" / "mcp-actions.log")
            with unittest.mock.patch("builtins.open") as opened:
                mcp_bridge.log_action({"t": 1})
            opened.assert_not_called()


OLD_NOTE = ('---\nname: voice-chat-handoff\ndescription: "x"\nmetadata:\n  type: project\n---\n\n## Open\n\n## Timers\n\n'
            '## Drafts waiting on his yes\n\n## Already sent, never send again\n')  # a left off note made before job 3158
STAMP = re.compile(r" At \d{4}-\d{2}-\d{2} \d{1,2}:\d{2} [ap]m P[SD]T\.$")  # job 3158: act_say's time on a say
SCRUM, TASK = "Filed as a normal Scrum job. ", "Filed as a Little Guy task. "  # job 3693: every add say opens with its lane


def relayed(text):
    """Job 3158: the text an act action's handler gave, from the reply act_say made of it (its reply, else its say
    without the time)."""
    obj = json.loads(text)
    return obj["reply"] if "reply" in obj else STAMP.sub("", obj["say"])


def unstamped(text):
    """Job 3158: an act action's JSON reply text with the time taken off its say."""
    obj = json.loads(text)
    return json.dumps({**obj, "say": STAMP.sub("", obj["say"])}) if isinstance(obj.get("say"), str) else text


class PhoneStateBase(unittest.TestCase):
    """Job 3158: a temp home (memory folder), state dir, notify-to and drafts dir; call_tool runs in process."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        (self.tmp / "home" / "Developer" / "home").mkdir(parents=True)
        (self.tmp / "drafts").mkdir()
        env = unittest.mock.patch.dict(os.environ, {
            "HOME": str(self.tmp / "home"), "SCRUM_REGISTRY": str(self.tmp / "projects.json"),
            "SCRUM_NOTIFY_TO": "+15555550100", "SCRUM_MCP_ACTIONS_LOG": str(self.tmp / "actions.log"),
            "MESSAGE_HELPER_DRAFTS": str(self.tmp / "drafts")})
        env.start()
        self.addCleanup(env.stop)
        import notes
        self.notes = notes
        notes.memory_dir().mkdir(parents=True)
        self.note = notes.memory_dir() / "voice-chat-handoff.md"
        self.note.write_text(OLD_NOTE)
        for patch in (unittest.mock.patch.object(mcp_bridge, "draft_notice", return_value=""),):
            patch.start()
            self.addCleanup(patch.stop)

    def act(self, action, **params):
        return mcp_bridge.call_tool("act", {"action": action, "params": params})

    def reply(self, r):
        self.assertFalse(r["isError"], r)
        text = r["content"][0]["text"]
        try:
            return json.loads(text)
        except ValueError:
            return text

    def helper(self):
        fake = FakeHelper(self.tmp / "drafts")
        for patch in (unittest.mock.patch.object(mcp_bridge, "_run_helper", fake),
                      unittest.mock.patch.object(mcp_bridge, "_find_uv", lambda: "/x/uv")):
            patch.start()
            self.addCleanup(patch.stop)
        return fake

    def texts(self):
        """Record each osascript send instead of running it; returns the list of messages sent."""
        sent = []

        class R:
            returncode, stderr = 0, ""
        patch = unittest.mock.patch.object(mcp_bridge.subprocess, "run", lambda argv, **kw: sent.append(argv[-2]) or R())
        patch.start()
        self.addCleanup(patch.stop)
        return sent

    def timers(self, *lines):
        text = self.note.read_text()
        self.note.write_text(text.replace("## Timers\n", "## Timers\n" + "".join(f"- {ln}\n" for ln in lines), 1))


class PrintingModeTest(PhoneStateBase):
    def test_gmail_to_self_parked_while_printing(self):
        fake = self.helper()
        self.notes.printing_flag(True)
        out = self.reply(self.act("message_draft", query="me", channel="gmail", subject="Shop list",
                                  body="Order more white ink"))
        self.assertIn("parked until you stop printing", out["say"])
        self.assertEqual(out.get("parked"), True)
        self.assertEqual(fake.calls, [])  # nothing drafted
        self.assertEqual(self.notes.parked_items(), ["Email to you: Shop list: Order more white ink"])
        out = self.reply(self.act("message_draft", query="Trevor", channel="gmail", about="the press needs oil"))
        self.assertIn("parked until you stop printing", out["say"])
        self.assertEqual(fake.calls, [])

    def test_gmail_send_to_self_parked_after_draft_check(self):
        fake = self.helper()
        record = {"id": "abcdefabcdefabcd", "person": "Trevor", "channel": "gmail", "to": "me@example.com",
                  "text": "Reorder the 305 mesh", "subject": "Mesh", "created": time.time(), "sent": None}
        (self.tmp / "drafts" / "abcdefabcdefabcd.json").write_text(json.dumps(record))
        self.notes.printing_flag(True)
        args = {"draft_id": "abcdefabcdefabcd", "person": "Trevor", "channel": "gmail", "message": "Reorder the 305 mesh",
                "his_yes": "yes"}
        with unittest.mock.patch.object(board, "draft_check", wraps=board.draft_check) as check:
            out = self.reply(self.act("message_send", **args))
        check.assert_called_once()  # draft_check still runs first
        self.assertIn("parked until you stop printing", out["say"])
        self.assertEqual(fake.calls, [])  # nothing sent
        self.assertEqual(self.notes.parked_items(), ["Email to you: Mesh: Reorder the 305 mesh"])
        r = self.act("message_send", **{**args, "message": "Other words"})  # a refused draft_check is refused as before
        self.assertTrue(r["isError"])
        self.assertIn("not sent", r["content"][0]["text"])

    def test_gmail_to_another_or_text_to_self_untouched_while_printing(self):
        fake = self.helper()
        self.notes.printing_flag(True)
        out = self.reply(self.act("message_draft", query="nick", channel="gmail", about="his order is ready"))
        self.assertEqual(out["person"], "Nick Poma")
        out = self.reply(self.act("message_draft", query="me", channel="text", about="buy more tape"))
        self.assertEqual(out["channel"], "text")
        self.assertEqual([c[0] for c in fake.calls], ["draft", "draft"])
        self.assertEqual(self.notes.parked_items(), [])

    def test_todo_text_parked_while_printing(self):
        sent = self.texts()
        self.notes.printing_flag(True)
        for msg in ("Buy more plastisol white", "remind me to call Person A (order 1)", "Check the dryer belt"):
            out = self.reply(self.act("send_me_text", message=msg))
            self.assertIn("parked until you stop printing", out["say"], msg)
        self.assertEqual(sent, [])
        self.assertEqual(self.notes.parked_items(), ["Buy more plastisol white", "remind me to call Person A (order 1)",
                                                     "Check the dryer belt"])

    def test_todo_text_with_send_right_away_is_sent(self):
        sent = self.texts()
        self.notes.printing_flag(True)
        out = self.reply(self.act("send_me_text", message="Buy more plastisol white", send_right_away="just send it"))
        self.assertTrue(out["say"].startswith("Sent."), out)
        self.assertEqual(sent, ["\U0001f916 Buy more plastisol white"])
        self.assertEqual(self.notes.parked_items(), [])

    def test_status_text_sent_while_printing(self):
        sent = self.texts()
        self.timers("Person A (order 1): running since 6:08 PM")
        reports = ("Job 3100 is done and merged", "Print done for Person A (order 1)", "Call from Person B (order 2) came in",
                   "Checked the dryer belt, it is fine")
        for msg in reports:
            self.reply(self.act("send_me_text", message=msg))
        self.assertEqual(sent, ["\U0001f916 " + m for m in reports])
        self.assertEqual(self.notes.parked_items(), [])

    def test_send_and_new_email_to_another_or_text_to_self_untouched_while_printing(self):
        fake = self.helper()
        self.notes.printing_flag(True)
        out = self.reply(self.act("message_draft", query="nick", channel="gmail", subject="Proof", body="Here it is"))
        self.assertEqual(out["person"], "Nick Poma")
        record = {"id": "abcdefabcdefabcd", "person": "Trevor", "channel": "text", "to": "+15555550100",
                  "text": "Reorder the 305 mesh", "created": time.time(), "sent": None}
        (self.tmp / "drafts" / "abcdefabcdefabcd.json").write_text(json.dumps(record))
        self.reply(self.act("message_draft", draft_id="abcdefabcdefabcd"))  # shown first: no read back bypass
        out = self.reply(self.act("message_send", draft_id="abcdefabcdefabcd", person="Trevor", channel="text",
                                  message="Reorder the 305 mesh", his_yes="yes"))
        self.assertEqual(out["status"], "sent")
        self.assertEqual([c[0] for c in fake.calls], ["draft", "send"])
        self.assertEqual(self.notes.parked_items(), [])

    def test_own_texts_through_t_text_never_parked(self):
        """serve.py's draft texts and session_send's notices call t_text, not the action: they always go out."""
        sent = self.texts()
        self.notes.printing_flag(True)
        self.assertEqual(mcp_bridge.t_text({"message": "Check the draft for Person A (order 1)"}), "Sent.")
        self.assertEqual(sent, ["\U0001f916 Check the draft for Person A (order 1)"])

    def test_printing_off_sends(self):
        sent, fake = self.texts(), None
        self.timers("Person A (order 1): paused 6:08 PM")
        self.reply(self.act("send_me_text", message="Buy more plastisol white"))
        self.assertEqual(sent, ["\U0001f916 Buy more plastisol white"])
        fake = self.helper()
        self.reply(self.act("message_draft", query="me", channel="gmail", about="the press needs oil"))
        self.assertEqual([c[0] for c in fake.calls], ["draft"])
        self.assertEqual(self.notes.parked_items(), [])


class ParkedFlushTest(PhoneStateBase):
    RUN = "Person A (order 1): running since 6:08 PM"

    def setUp(self):
        super().setUp()
        self.sent = []
        patch = unittest.mock.patch.object(mcp_bridge, "t_text", side_effect=lambda a: self.sent.append(a["message"]) or "Sent.")
        self.t_text = patch.start()
        self.addCleanup(patch.stop)

    def park(self, *items):
        for item in items:
            self.notes.park(item)

    def stop(self, line=RUN, new="Person A (order 1): stopped 7:10 PM"):
        return self.reply(self.act("handoff", section="timers", op="change", line=line, new=new))

    def test_last_timer_stopped_sends_one_text_and_clears(self):
        self.timers(self.RUN)
        self.park("Buy more plastisol white", "Email Person B (order 2) the proof")
        out = self.stop()
        self.assertEqual(self.sent, ["Parked while you printed:\n- Buy more plastisol white\n- Email Person B (order 2) the proof"])
        self.assertEqual(self.notes.parked_items(), [])
        self.assertTrue(STAMP.sub("", out["say"]) == "Saved to the left off note. Sent you the 2 parked items in one text.",
                        out["say"])

    def test_remove_of_last_running_timer_sends(self):
        self.timers(self.RUN)
        self.park("Buy more plastisol white")
        self.reply(self.act("handoff", section="timers", op="remove", line=self.RUN))
        self.assertEqual(len(self.sent), 1)

    def test_another_timer_still_running_sends_nothing(self):
        self.timers(self.RUN, "Person C (order 3): running since 6:30 PM")
        self.park("Buy more plastisol white")
        out = self.stop()
        self.assertEqual(self.sent, [])
        self.assertEqual(self.notes.parked_items(), ["Buy more plastisol white"])
        self.assertEqual(STAMP.sub("", out["say"]), "Saved to the left off note.")

    def test_flag_on_sends_nothing_until_cleared(self):
        self.timers(self.RUN)
        self.park("Buy more plastisol white")
        self.notes.printing_flag(True)
        self.stop()
        self.assertEqual(self.sent, [])
        out = self.reply(self.act("handoff", printing=False))
        self.assertEqual(self.sent, ["Parked while you printed:\n- Buy more plastisol white"])
        self.assertIn("Sent you the 1 parked item in one text.", out["say"])
        self.assertIs(self.notes.printing_flag(), False)

    def test_change_that_keeps_it_running_sends_nothing(self):
        self.timers(self.RUN)
        self.park("Buy more plastisol white")
        self.stop(new="Person A (order 1): running since 6:15 PM")
        self.assertEqual(self.sent, [])

    def test_change_of_a_paused_timer_sends_nothing(self):
        self.timers("Person A (order 1): paused 6:08 PM")
        self.park("Buy more plastisol white")
        self.stop(line="Person A (order 1): paused 6:08 PM", new="Person A (order 1): paused 6:20 PM")
        self.assertEqual(self.sent, [])

    def test_failed_send_keeps_items(self):
        self.timers(self.RUN)
        self.park("Buy more plastisol white")
        self.t_text.side_effect = mcp_bridge.ToolError("Messages refused the send: x")
        out = self.stop()
        self.assertEqual(self.notes.parked_items(), ["Buy more plastisol white"])
        self.assertIn("not sent (Messages refused the send: x); they stay parked", out["say"])

    def test_repeated_printing_false_retries_a_failed_send(self):
        self.park("Buy more plastisol white")
        self.notes.printing_flag(True)
        self.t_text.side_effect = mcp_bridge.ToolError("Messages refused the send: x")
        self.reply(self.act("handoff", printing=False))
        self.assertEqual(self.notes.parked_items(), ["Buy more plastisol white"])
        self.t_text.side_effect = lambda a: self.sent.append(a["message"]) or "Sent."
        out = self.reply(self.act("handoff", printing=False))
        self.assertEqual(self.sent, ["Parked while you printed:\n- Buy more plastisol white"])
        self.assertEqual(self.notes.parked_items(), [])
        self.assertIn("Sent you the 1 parked item in one text.", out["say"])

    def test_printing_false_with_a_timer_running_sends_nothing(self):
        self.timers(self.RUN)
        self.park("Buy more plastisol white")
        self.reply(self.act("handoff", printing=False))
        self.assertEqual(self.sent, [])
        self.assertEqual(self.notes.parked_items(), ["Buy more plastisol white"])

    def test_nothing_parked_sends_nothing(self):
        self.timers(self.RUN)
        self.stop()
        self.assertEqual(self.sent, [])
        self.t_text.assert_not_called()

    def test_two_flushes_at_once_send_once(self):
        self.park("Buy more plastisol white")
        gate = threading.Event()

        def slow(a):
            gate.wait(5)  # the other flush runs meanwhile and must wait on the note's lock
            self.sent.append(a["message"])
            return "Sent."
        self.t_text.side_effect = slow
        threads = [threading.Thread(target=mcp_bridge.flush_parked) for _ in range(2)]
        for t in threads:
            t.start()
        time.sleep(0.2)
        gate.set()
        for t in threads:
            t.join(30)
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.notes.parked_items(), [])

    def test_parked_input_and_printing_input(self):
        out = self.reply(self.act("handoff", printing=True, parked="Call Person D (order 4) back"))
        self.assertIs(self.notes.printing_flag(), True)
        self.assertEqual(self.notes.parked_items(), ["Call Person D (order 4) back"])
        self.assertIn("Printing mode is on.", out["say"])
        before = (self.note.read_text(), self.notes.printing_flag())
        for bad in (1, "maybe", [True]):
            r = self.act("handoff", printing=bad, parked="Other item")
            self.assertTrue(r["isError"], bad)
            self.assertIn("printing", r["content"][0]["text"])
        self.assertTrue(mcp_bridge.call_tool("handoff", {"printing": 1})["isError"])  # a bare call skips _typed's bool form
        self.assertEqual((self.note.read_text(), self.notes.printing_flag()), before)
        r = self.act("handoff", parked="door password: tiger22")
        self.assertTrue(r["isError"])
        self.assertIn("password or key", r["content"][0]["text"])
        self.reply(self.act("handoff", section="parked", op="remove", line="Call Person D (order 4) back"))
        self.assertEqual(self.notes.parked_items(), [])


class SayLineTest(PhoneStateBase):
    WINTER = datetime.fromisoformat("2026-12-21T22:08:00+00:00").timestamp()
    SUMMER = datetime.fromisoformat("2026-07-01T19:05:00+00:00").timestamp()
    VERBS = {"scrum_add": "Queued", "scrum_run_next": "Queued", "take_note": "Queued", "send_me_text": "Sent",
             "message_send": "Sent", "sessions_send": "Sent"}  # every other act action: Done

    def at(self, t):
        return unittest.mock.patch.object(mcp_bridge, "_now", return_value=t)

    def acts(self):
        names = [n for n in mcp_bridge.TOOLS if mcp_bridge.group_of(n) == "act"]
        self.assertIn("handoff", names)
        self.assertIn("mistake", names)
        self.assertGreater(len(names), 30)
        return names

    def test_every_act_action_returns_a_say_with_the_time(self):
        for name in self.acts():
            entry = mcp_bridge.TOOLS[name]
            for reply, want in (("Plain sentence.", "Plain sentence."), ({}, f"{self.VERBS.get(name, 'Done')}."),
                                ({"say": "Its own words."}, "Its own words."), ("Two\nlines", "Two."),
                                (json.dumps({"draft_id": "d1"}), f"{self.VERBS.get(name, 'Done')}."), (["x"], None)):
                with self.subTest(name=name, reply=reply), self.at(self.WINTER), \
                        unittest.mock.patch.dict(mcp_bridge.TOOLS, {name: (lambda _a, r=reply: r, *entry[1:])}):
                    out = self.reply(mcp_bridge.call_tool(name, {}))
                    self.assertEqual(out["say"], f"{want or self.VERBS.get(name, 'Done') + '.'} At 2026-12-21 2:08 pm PST.")
        with self.at(self.SUMMER), unittest.mock.patch.dict(mcp_bridge.TOOLS, {"sonos_pause": (lambda _a: "Paused.", *mcp_bridge.TOOLS["sonos_pause"][1:])}):
            self.assertEqual(self.reply(mcp_bridge.call_tool("sonos_pause", {}))["say"], "Paused. At 2026-07-01 12:05 pm PDT.")

    def test_read_actions_get_no_say(self):
        with unittest.mock.patch.dict(mcp_bridge.TOOLS, {"scrum_projects": (lambda _a: "Plain.", *mcp_bridge.TOOLS["scrum_projects"][1:])}):
            self.assertEqual(mcp_bridge.call_tool("scrum_projects", {})["content"][0]["text"], "Plain.")

    def test_handoff_and_mistake_keep_their_words(self):
        with self.at(self.WINTER):
            out = self.reply(self.act("handoff", section="open", op="add", line="Person A (order 1) proof"))
            self.assertEqual(out["say"], "Saved to the left off note. At 2026-12-21 2:08 pm PST.")
            out = self.reply(self.act("mistake", words="that was wrong", happened="said started"))
            self.assertEqual(out["say"], "Logged. At 2026-12-21 2:08 pm PST.")
            out = self.reply(self.act("handoff"))
            self.assertEqual(out["say"], "Here is the whole left off note. At 2026-12-21 2:08 pm PST.")
            self.assertIn("- Person A (order 1) proof", out["note"])

    def test_load_gate_hold_says_mac_full(self):
        for head in ("cpu_load", "cpu_busy", "ram", "ram_room", "vm_pressure", "swap"):  # heavy_cap: test_held_reply_names_the_hold
            out = mcp_bridge.added_summary({"id": "3060", "feature": "x", "held": f"{head}: held", "heads": [head]}, "now")
            self.assertEqual(out["say"], SCRUM + "Waiting, the Mac is full.", head)
            self.assertEqual(out["started"], False)
        out = mcp_bridge.added_summary({"id": "3060", "feature": "x", "held": "runs alone", "heads": ["runs_alone"]}, "now")
        self.assertEqual(out["say"], SCRUM + "Queued, not started: held by runs alone.")
        out = mcp_bridge.added_summary({"id": "3060", "feature": "x", "held": "queued, not started", "heads": []}, "now")
        self.assertEqual(out["say"], SCRUM + "Queued, not started.")

    def test_held_reply_names_the_hold(self):
        """Job 3398: only a load gate says the Mac is full; every other hold is named, the first matching row winning."""
        full = "Waiting, the Mac is full."
        cap = "Queued, not started: 14 sessions are running and the limit is 14."
        for held, heads, say in (
                ("session_cap(14/14)", ["session_cap"], cap),
                ("session_cap(14/14)", ["session_cap(14/14)"], cap),
                ("14 sessions running (ceiling 14)", ["session_cap"], cap),
                ("session_cap", ["session_cap"], "Queued, not started: the session limit is reached."),
                ("heavy_cap(1/1)", ["heavy_cap"], "Queued, not started: the heavy job limit on this Mac is reached."),
                ("cpu_queue(trevskills-scrum/3560-x)", ["cpu_queue"],
                 "Queued, not started: waiting behind trevskills-scrum job 3560-x."),
                ("cpu_queue", ["cpu_queue"], "Queued, not started: waiting behind another job."),
                ("start_gap", ["start_gap"], "Queued, not started: another job just started; this one goes next."),
                ("start_gap. session_cap(14/14)", ["start_gap", "session_cap"], cap),
                ("session_cap(14/14). ram_room(free=10%,est=3%,min=20%,young=0/2,sessions=14/14). ram_room:900-x",
                 ["session_cap", "ram_room", "ram_room:900-x"], full),
                ("start_gap. heavy_cap(1/1)", ["start_gap", "heavy_cap"],
                 "Queued, not started: the heavy job limit on this Mac is reached."),
                ("runs alone", ["runs_alone"], "Queued, not started: held by runs alone.")):
            with self.subTest(held, heads=heads):
                out = mcp_bridge.added_summary({"id": "3060", "feature": "x", "held": held, "heads": heads}, "now")
                self.assertEqual((out["say"].removeprefix(SCRUM), out["started"], out["held"]), (say, False, held))


class QueuedNotRunningTest(unittest.TestCase):
    def test_play_queued_or_queued_launch_job_is_not_running_in_board_and_job(self):
        jobs = [{"id": "201", "title": "Q", "stage": "build", "play_queued": "2026-12-22T01:00:00Z"},
                {"id": "202", "title": "L", "stage": "build", "queued_launch": {"action": "start"}},
                {"id": "203", "title": "R", "stage": "build"}]
        with unittest.mock.patch.object(mcp_bridge, "jobs_of", return_value=jobs):
            rows = {r["id"]: r for r in mcp_bridge.t_board({"project": "p"})}
            self.assertEqual({i: r.get("mac") for i, r in rows.items()}, {"201": None, "202": None, "203": "main"})
            self.assertNotIn("mac", mcp_bridge.t_job({"project": "p", "job_id": "201"}))
        self.assertFalse(mcp_bridge.is_running(jobs[0]))


class BareJobNumberTest(unittest.TestCase):
    JOBS = [{"id": "3600-phone-fix"}, {"id": "36"}, {"id": "37-a"}, {"id": "37-b"}, {"id": "3105-x"}]

    def found(self, job_id):
        with unittest.mock.patch.object(mcp_bridge, "jobs_of", return_value=self.JOBS):
            return mcp_bridge.t_job({"project": "p", "job_id": job_id})["id"]

    def test_bare_number_finds_its_one_job(self):
        for job_id, want in (("3600", "3600-phone-fix"), ("3105", "3105-x"), (3105, "3105-x")):
            with self.subTest(job_id):
                self.assertEqual(self.found(job_id), want)

    def test_exact_id_wins(self):
        with unittest.mock.patch.object(self, "JOBS", [{"id": "36-other"}, {"id": "36"}]):
            self.assertEqual(self.found("36"), "36")

    def test_shorter_unknown_and_ambiguous_numbers_are_refused(self):
        for job_id in ("360", "9999", "37", "3600-phone", ""):
            with self.subTest(job_id), self.assertRaisesRegex(mcp_bridge.ToolError, "no job"):
                self.found(job_id)


class FakeBoard:
    """Job 3158: stands in for call_dashboard: one project's backlog and jobs, every call kept as (method, path, body)."""
    def __init__(self, items=(), jobs=(), refuse=()):
        self.items, self.jobs, self.calls, self.refuse = [dict(i) for i in items], [dict(j) for j in jobs], [], set(refuse)

    def __call__(self, method, path, body=None, timeout=30):
        self.calls.append((method, path, body))
        op = (body or {}).get("op")
        if path == "/api/projects":
            return 200, [{"name": "vanguard"}]
        if path.endswith("/board.json"):
            return 200, {"jobs": self.jobs}
        if path.endswith("/customer-waiting"):
            job_id = path.split("/")[-2]
            job = next((j for j in self.jobs if j["id"] == job_id and j.get("stage") not in ("done", "aborted")), None)
            return 200, ({"id": job_id, "raised": True} if job else {"id": job_id, "gone": True})
        if method == "GET" and path.endswith("/backlog"):
            return 200, [{**i, "index": n} for n, i in enumerate(self.items)]
        if op in self.refuse:
            return 400, {"error": f"no open backlog item with id {body.get('id')!r}"}
        if op == "add" and body.get("urgency") == "now":
            return 202, {"id": "3200", "feature": body["text"], "held": "CPU load 400%", "heads": ["cpu_load"]}
        if op == "add":
            new = {"id": "nw01", "text": body["text"], "done": False}
            self.items.insert(0, new) if body.get("urgency") == "next" else self.items.append(new)
            return 200, self.items
        return 200, self.items


class CustomerWaitingTest(PhoneStateBase):
    def setUp(self):
        super().setUp()
        for patch in (unittest.mock.patch.object(mcp_bridge, "owa_route", return_value=(None, False)),
                      unittest.mock.patch.object(mcp_bridge, "kind_lead", return_value="")):
            patch.start()
            self.addCleanup(patch.stop)

    def add(self, fake, text="Reprint the shirts for Person A (order 1)", **args):
        with unittest.mock.patch.object(mcp_bridge, "call_dashboard", fake):
            return mcp_bridge.call_tool("act", {"action": "scrum_add", "params": {"project": "vanguard", "text": text, **args}})

    def posts(self, fake, op=None):
        return [(path, body) for method, path, body in fake.calls if method == "POST" and (op is None or (body or {}).get("op") == op)]

    def test_held_task_says_its_lane_and_that_it_starts_by_itself(self):
        """Job 3693: the say opens with the lane really filed, and a held task adds that it needs no refiling."""
        held = {"id": "480", "feature": "print 1 paper copy", "lane": "task", "held": "ram", "heads": ["ram"]}
        self.assertEqual(mcp_bridge.added_summary(held, "now")["say"], TASK + "Waiting, the Mac is full. " + mcp_bridge.TASK_WAITS)
        self.assertEqual(mcp_bridge.added_summary({"id": "480", "feature": "x", "lane": "task"}, "now")["say"], TASK + "Started.")
        self.assertEqual(mcp_bridge.added_summary([{"id": "i1", "text": "Lane: task. text Sam"}], "later")["say"], TASK + mcp_bridge.ON_BACKLOG)
        self.assertEqual(mcp_bridge.added_summary({"queued": True, "id": "q9"}, "later", "Lane: task. text Sam")["say"], TASK + mcp_bridge.ON_BACKLOG)
        sent = {"id": "480", "feature": "x", "lane": "task", "machine": "mac2"}  # a worker with no free slot
        for reply, say in (({**sent, "why": "mac2 has no free slot"}, TASK + "Queued for mac2, not started: mac2 has no free slot. It starts by itself, so never file it again."),
                           ({**sent, "worker": "mac2"}, TASK + "Started on mac2."),
                           ({**sent, "machine": "main"}, TASK + "Started on the main Mac."),
                           ({**sent, "lane": "fast"}, SCRUM + "Queued for mac2, not started.")):
            self.assertEqual(mcp_bridge.added_summary(reply, "now")["say"], say)

    def test_replacing_a_running_task_with_a_reworded_one_files_nothing(self):
        """Job 3693: `replaces` naming a task still running or queued returns that job, unless force is true."""
        jobs = [{"id": "480-print-guide", "title": "Print guide", "stage": "build", "lane": "task"},
                {"id": "481-queued", "title": "Print sign", "stage": "spec", "lane": "task", "play_queued": "2027-01-02T08:00:00Z"}]
        text = "Print 1 copy of the new left chest placement guide on paper, reworded"
        for ref, state in (("480", "running"), ("481", "queued")):
            fake = FakeBoard(jobs=jobs)
            out = self.reply(self.add(fake, text, replaces=ref))
            self.assertEqual((out["added"], out["add_to"], out["job"]["id"]), (False, jobs[ref == "481"]["id"], jobs[ref == "481"]["id"]))
            self.assertIn(f"is {state}, so nothing new was filed. {mcp_bridge.TASK_WAITS}", out["say"])
            self.assertEqual(self.posts(fake), [])
        fake = FakeBoard(jobs=jobs)
        self.assertIs(self.reply(self.add(fake, text, replaces="480", force=True))["added"], True)
        fake = FakeBoard(jobs=[{**jobs[0], "lane": "fast"}])
        self.assertIs(self.reply(self.add(fake, text, replaces="480"))["added"], True, "the old job is no task")
        fake = FakeBoard(jobs=jobs)
        self.assertIs(self.reply(self.add(fake, "add a csv export of the order list", replaces="480"))["added"], True, "the new text is no task")
        fake = FakeBoard(jobs=jobs)
        self.assertIs(self.reply(self.add(fake, "text Sam the pickup", replaces="480"))["added"], False, "a task that prints nothing")
        for code in ("the order list needs a csv export", "change the packing slip so it prints on one page", "fix printing on the sign up page",
                     "make the invoice print two copies"):
            fake = FakeBoard(jobs=jobs)
            self.assertIs(self.reply(self.add(fake, code, replaces="480"))["added"], True, code)
        fake = FakeBoard(jobs=jobs)
        with unittest.mock.patch.object(board, "chat_only_reason", return_value=None):
            out = self.reply(self.add(fake, "Update docs/printing.md with the dryer temp", replaces="480"))
        self.assertEqual((out["added"], out.get("routed")), (True, "docs-only scrum job"), "a note edit is a scrum job")
        for change in ({"stage": "done"}, {"paused": True}, {"stalled": True}):
            fake = FakeBoard(jobs=[{**jobs[0], **change}])
            self.assertIs(self.reply(self.add(fake, text, replaces="480"))["added"], True, change)

    def test_backlog_add_is_filed_urgent_with_the_flag(self):
        fake = FakeBoard(items=[{"id": "old1", "text": "Dark mode", "done": False}])
        out = self.reply(self.add(fake, customer_waiting=True))
        (path, body), = self.posts(fake, "add")
        self.assertEqual((path, body["urgency"], body["customer_waiting"]), ("/api/p/vanguard/backlog", "next", True))
        self.assertEqual(out["id"], "nw01")
        self.assertEqual(STAMP.sub("", out["say"]), SCRUM + "On the backlog, not started. It is first on the backlog, marked critical.")
        fake = FakeBoard()
        self.forget()
        self.reply(self.add(fake, customer_waiting=False))
        (_path, body), = self.posts(fake, "add")
        self.assertEqual(body["urgency"], "later")
        self.assertNotIn("customer_waiting", body)

    def test_customer_waiting_is_a_scrum_add_input_only(self):
        self.assertEqual(mcp_bridge.TOOLS["scrum_add"][2]["customer_waiting"]["type"], "boolean")
        self.assertNotIn("customer_waiting", json.dumps(mcp_bridge.FIXED_TOOLS))
        fake = FakeBoard()
        self.reply(self.add(fake, customer_waiting="true"))  # the open params carry no types: "true" is true
        (_path, body), = self.posts(fake, "add")
        self.assertIs(body["customer_waiting"], True)

    def test_start_now_carries_the_flag_and_says_mac_full(self):
        fake = FakeBoard()
        out = self.reply(self.add(fake, urgency="now", customer_waiting=True))
        (_path, body), = self.posts(fake, "add")
        self.assertEqual((body["urgency"], body["customer_waiting"]), ("now", True))
        self.assertEqual(STAMP.sub("", out["say"]), SCRUM + "Waiting, the Mac is full.")

    def test_not_boolean_refused_with_nothing_filed(self):
        for bad in ("maybe", 1, ["yes"]):
            fake = FakeBoard()
            r = self.add(fake, customer_waiting=bad)
            self.assertTrue(r["isError"], bad)
            self.assertIn("customer_waiting", r["content"][0]["text"])
            self.assertEqual(self.posts(fake), [])
        with self.assertRaisesRegex(mcp_bridge.ToolError, "customer_waiting must be true or false"):
            mcp_bridge.t_add({"project": "vanguard", "text": "Reprint", "customer_waiting": "yes"})

    def test_merge_into_unstarted_item_raises_it(self):
        fake = FakeBoard(items=[{"id": "old1", "text": "Dark mode", "done": False},
                                {"id": "ab12", "text": "Reprint the shirts for Person A", "done": False}])
        out = self.reply(self.add(fake, customer_waiting=True))
        self.assertEqual([op for _p, b in self.posts(fake) for op in [b["op"]]], ["edit", "priority", "move"])
        self.assertEqual(self.posts(fake, "priority")[0][1], {"op": "priority", "id": "ab12", "priority": 5})
        self.assertEqual(self.posts(fake, "move")[0][1], {"op": "move", "index": 1, "to": 0})
        self.assertEqual(STAMP.sub("", out["say"]),
                         SCRUM + "Added to backlog item ab12, which has not started. It is first on the backlog, marked critical.")

    def test_merge_note_raises_the_note_item(self):
        note = mcp_bridge.KNOWLEDGE_SAVE + " Add the proof rule to docs/proofs.md"
        fake = FakeBoard(items=[{"id": "old1", "text": "Dark mode", "done": False}, {"id": "nt01", "text": note, "done": False}])
        with unittest.mock.patch.object(board, "chat_only_reason", return_value=None):
            out = self.reply(self.add(fake, text="Update docs/printing.md with the dryer temp", urgency="later",
                                      customer_waiting=True))
        self.assertEqual([b["op"] for _p, b in self.posts(fake)], ["edit", "priority", "move"])
        self.assertEqual(self.posts(fake, "priority")[0][1], {"op": "priority", "id": "nt01", "priority": 5})
        self.assertEqual(STAMP.sub("", out["say"]), SCRUM + "It is first on the backlog, marked critical.")
        for urgency in ("later", "next"):  # job 3693: a merge with nothing else to say still names the lane
            self.forget()
            with unittest.mock.patch.object(board, "chat_only_reason", return_value=None):
                out = self.reply(self.add(fake, text="Update docs/printing.md with the dryer temp", urgency=urgency))
            self.assertEqual((out["id"], STAMP.sub("", out["say"])), ("nt01", "Filed as a normal Scrum job."), urgency)

    def test_repeat_words_file_nothing_but_raise(self):
        fake = FakeBoard(items=[{"id": "old1", "text": "Dark mode", "done": False}])
        self.reply(self.add(fake))
        fake.calls.clear()
        out = self.reply(self.add(fake, customer_waiting=True))
        self.assertEqual(self.posts(fake, "add"), [])
        self.assertEqual(self.posts(fake, "priority")[0][1], {"op": "priority", "id": "nw01", "priority": 5})
        self.assertIn("nothing new was added. It is first on the backlog, marked critical.", out["say"])

    def test_open_job_match_flags_the_job(self):
        for stage, extra, said in (("build", {}, "Job 301 is already running."),
                                   ("spec", {"play_queued": "2026-12-22T01:00:00Z"}, "Job 301 goes first when the Mac has room.")):
            fake = FakeBoard(jobs=[{"id": "301", "title": "Reprint the shirts for Person A", "stage": stage, **extra}])
            out = self.reply(self.add(fake, customer_waiting=True))
            self.assertEqual(self.posts(fake), [("/api/p/vanguard/jobs/301/customer-waiting", {})])
            self.assertEqual(out["added"], False)
            self.assertIn(said, out["say"])
            self.forget()

    def forget(self):
        (mcp_bridge.state_dir() / "recent-adds.json").unlink(missing_ok=True)

    def test_billmeez_feature_stays_on_that_list_at_the_top(self):
        fake = FakeBoard()
        with unittest.mock.patch.object(mcp_bridge, "owa_route", return_value=(("billmeez", None), False)):
            out = self.reply(self.add(fake, customer_waiting=True))
        (path, body), = self.posts(fake, "add")
        self.assertEqual((path, body["urgency"]), ("/api/p/billmeez/backlog", "next"))
        self.assertNotIn("Started", out["say"])
        self.assertTrue(STAMP.sub("", out["say"]).startswith(SCRUM + "On the backlog, not started on the billmeez list."), out["say"])

    def test_raise_of_started_or_deleted_item_does_not_fail(self):
        items = [{"id": "old1", "text": "Dark mode", "done": False},
                 {"id": "ab12", "text": "Reprint the shirts for Person A", "done": False}]
        fake = FakeBoard(items=items, refuse={"priority"})
        orig = fake.__call__

        def started(method, path, body=None):  # the item became job 3300 between the merge and the raise
            if (body or {}).get("op") == "priority":
                fake.items[1] = {**fake.items[1], "job": "3300"}
                fake.jobs = [{"id": "3300", "title": "Reprint", "stage": "build"}]
            return orig(method, path, body)
        out = self.reply(self.add(started))
        self.forget()
        out = self.reply(self.add(started, text="Reprint the shirts for Person A today", customer_waiting=True))
        self.assertIn("/api/p/vanguard/jobs/3300/customer-waiting", [p for _m, p, _b in fake.calls])
        self.assertIn("Job 3300 is already running.", out["say"])
        fake = FakeBoard(items=items, refuse={"priority"})

        def deleted(method, path, body=None):
            if (body or {}).get("op") == "priority":
                del fake.items[1]
            return fake(method, path, body)
        self.forget()
        out = self.reply(self.add(deleted, customer_waiting=True))
        self.assertIn("That work is gone, so nothing was raised.", out["say"])


def popen_timed_from(pidfile, seen):
    """A Popen whose first time limit counts from when pidfile exists (job 3365): a slow start cannot use it up."""

    class Worker(subprocess.Popen):
        def communicate(self, input=None, timeout=None):
            wait = time.monotonic() + 60  # shorter than the stand-in's own 120 s sleeps
            while not pidfile.exists() and time.monotonic() < wait:
                time.sleep(0.05)
            if not pidfile.exists():
                seen["never"] = True
                os.killpg(self.pid, signal.SIGKILL)
                return super().communicate()
            seen.setdefault("up", time.monotonic())  # called again after a timeout, to collect the output
            return super().communicate(input, timeout)

    return Worker


class EmptyTrashTest(unittest.TestCase):
    """Job 3285: act action empty_trash. Every test points TRASH_SCRIPT at a fake, never the real cleanup script."""

    DONE = ("print('>>> APPLY')\nprint('   removed 4.0K  /t/.Trash/a')\nprint('   removed 1.0G  /t/.Trash/b')\n"
            "print('2 item(s) removed, 1.00 GB')\nprint('Free: 3.00 GB before, 4.00 GB after')")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        patch = unittest.mock.patch.dict(os.environ, {
            "HOME": tmp.name, "SCRUM_REGISTRY": str(self.folder / "projects.json"),
            "SCRUM_MCP_ACTIONS_LOG": str(self.folder / "actions.log"), "SCRUM_DASHBOARD_URL": "http://127.0.0.1:1"})
        patch.start()
        self.addCleanup(patch.stop)
        self.script = self.folder / "cleanup.sh"
        self.pointed = unittest.mock.patch.object(mcp_bridge, "TRASH_SCRIPT", self.script)
        self.pointed.start()
        self.addCleanup(self.pointed.stop)

    def fake(self, body):
        """The stand-in cleanup script: it notes each run's arguments and settings in runs, then runs body."""
        self.script.write_text(f"#!{sys.executable}\nimport json, os, subprocess, sys, time\n"
                               f"open({str(self.folder / 'runs')!r}, 'a').write(json.dumps([sys.argv[1:], "
                               f"os.environ.get('MAC_CLEANUP_VOLUMES')]) + '\\n')\n{body}\n")
        self.script.chmod(0o755)

    def runs(self):
        path = self.folder / "runs"
        return [json.loads(ln) for ln in path.read_text().splitlines()] if path.exists() else []

    def empty(self):
        r = mcp_bridge.call_tool("act", {"action": "empty_trash"})
        return r["isError"], r["content"][0]["text"]

    def test_empty_trash_runs_the_script_without_the_dashboard(self):
        self.fake(self.DONE)
        with unittest.mock.patch.object(board, "machine_ok", side_effect=AssertionError("launch gate read")), \
                unittest.mock.patch.object(board, "cooling_down", side_effect=AssertionError("cool-down read")):
            error, text = self.empty()
        self.assertFalse(error, text)
        self.assertEqual([argv for argv, _ in self.runs()], [["empty-trash", "--apply"]])

    def test_empty_trash_leaves_external_drives_alone(self):
        self.fake(self.DONE)
        self.empty()
        self.assertEqual([volumes for _, volumes in self.runs()], ["/dev/null"])

    def test_empty_trash_listed_as_an_act_action(self):
        entry = json.loads(mcp_bridge.t_actions({"name": "empty_trash"}))[0]
        self.assertEqual((entry["tool"], entry["params"], entry["required"]), ("act", {}, []))
        self.assertIn("Permanently deletes", entry["description"])
        self.assertIn("empty_trash", mcp_bridge.__doc__)

    def failed(self):
        error, text = self.empty()
        self.assertTrue(error, text)
        self.assertTrue(text.startswith("Not done:"), text)
        self.assertEqual(len(self.runs()), 1)  # no retry
        (self.folder / "runs").unlink()
        return text

    def test_empty_trash_unreadable_trash(self):
        self.fake("print('   cannot read /t/.Trash (Operation not permitted): nothing removed from it.')\n"
                  "print('   Open System Settings > Privacy & Security > Full Disk Access, turn on the app.')\n"
                  "print('   removed 4.0K  /t/icloud/a')\nprint('1 item(s) removed, 0.50 GB')\nsys.exit(3)")
        text = self.failed()
        for part in ("cannot read /t/.Trash (Operation not permitted)", "Full Disk Access",
                     "Removed in this run: 1 item(s), 0.50 GB", "removed 4.0K  /t/icloud/a"):
            self.assertIn(part, text)
        self.assertNotIn("item(s) removed", text)  # the script's own summary line is never passed on as a finish
        self.fake("print('   cannot read /t/.Trash (Operation not permitted): nothing removed from it.')\n"
                  "print('0 item(s) removed, 0.00 GB')\nsys.exit(3)")
        self.assertNotIn("Removed in this run", self.failed())

    def test_empty_trash_item_not_removed(self):
        self.fake("for i in range(22):\n    print(f'   [not removed] /t/stuck{i:02}')\n"
                  "sys.stdout.flush()\nsys.stdout.buffer.write(b'   removed 4.0K  /t/odd\\xff\\n')\n"
                  "print('1 item(s) removed, 0.25 GB')\nsys.exit(1)")
        text = self.failed()
        for part in ("[not removed] /t/stuck00", "[not removed] /t/stuck19\nand 2 more",
                     "Removed in this run: 1 item(s), 0.25 GB", "removed 4.0K  /t/odd\ufffd"):
            self.assertIn(part, text)
        self.assertNotIn("stuck20", text)
        self.assertNotIn("item(s) removed", text)

    def test_empty_trash_other_failures(self):
        for body, parts in (
                ("print('boom on stdout')\nsys.exit(2)", ("exit 2", "boom on stdout")),
                ("sys.exit('Traceback: it broke')", ("exit 1", "Traceback: it broke")),
                ("print('   removed 4.0K  /t/a')\nsys.stderr.write('killed midway')\nsys.exit(7)",
                 ("exit 7", "killed midway", "Removed in this run", "removed 4.0K  /t/a")),
                ("print('>>> APPLY')\nprint('halfway there')", ("no result line", "halfway there"))):
            with self.subTest(body):
                self.fake(body)
                text = self.failed()
                for part in parts:
                    self.assertIn(part, text)

    def test_empty_trash_script_missing(self):
        self.script.write_text("#!/bin/sh\n")  # there, but not executable
        for name, path in (("not executable", self.script), ("missing", self.folder / "nowhere.sh")):
            with self.subTest(name), unittest.mock.patch.object(mcp_bridge, "TRASH_SCRIPT", path):
                error, text = self.empty()
                self.assertTrue(error, text)
                self.assertTrue(text.startswith("Not done: nothing was removed."), text)
                self.assertIn(str(path), text)

    def test_empty_trash_times_out_and_kills_the_children(self):
        self.assertEqual(mcp_bridge.TRASH_SECONDS, 300)
        pidfile, seen = self.folder / "pid", {}
        self.fake("if not os.path.exists(sys.argv[0] + '.ran'):\n    open(sys.argv[0] + '.ran', 'w').close()\n"
                  "    print('   removed 4.0K  /t/.Trash/a')\n"  # not flushed: only PYTHONUNBUFFERED gets it out
                  "    child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
                  f"    open({str(pidfile)!r} + '.part', 'w').write(str(child.pid))\n"
                  f"    os.rename({str(pidfile)!r} + '.part', {str(pidfile)!r})\n    time.sleep(120)\n" + self.DONE)
        with unittest.mock.patch.object(mcp_bridge, "TRASH_SECONDS", 1), \
                unittest.mock.patch.dict(os.environ, {"PYTHONUNBUFFERED": ""}), \
                unittest.mock.patch.object(mcp_bridge.subprocess, "Popen", popen_timed_from(pidfile, seen)):
            text = self.failed()
        self.assertNotIn("never", seen)
        self.assertLess(time.monotonic() - seen["up"], 30)  # not the 120 s sleeps
        for part in ("took over 5 minutes", "did not finish", "may have removed some items", "removed 4.0K  /t/.Trash/a"):
            self.assertIn(part, text)
        child, deadline = int(pidfile.read_text()), time.monotonic() + 60
        while time.monotonic() < deadline:
            try:
                os.kill(child, 0)
            except ProcessLookupError:
                break
            time.sleep(0.05)
        else:
            os.kill(child, signal.SIGKILL)
            self.fail("the script's child was left running")
        self.assertFalse(self.empty()[0])  # the lock is free again

    def held_script(self):
        """A fake that runs until the file "release" exists (120 s at most); "up" exists once it runs."""
        self.fake(f"open({str(self.folder / 'up')!r}, 'w').close()\nend = time.monotonic() + 120\n"
                  f"while not os.path.exists({str(self.folder / 'release')!r}) and time.monotonic() < end:\n"
                  "    time.sleep(0.05)\n"
                  + self.DONE)
        self.addCleanup((self.folder / "release").touch)  # never left running

    def wait_for(self, check, what):
        deadline = time.monotonic() + 60
        while not check():
            if time.monotonic() > deadline:
                self.fail(what)
            time.sleep(0.05)

    def refused(self):
        error, text = self.empty()
        self.assertTrue(error, text)
        self.assertIn("already being emptied", text)
        self.assertEqual(len(self.runs()), 1)

    def test_empty_trash_refuses_a_second_run(self):
        self.held_script()
        first = []
        thread = threading.Thread(target=lambda: first.append(self.empty()))
        thread.start()
        self.wait_for((self.folder / "up").exists, "the script never started")
        self.refused()
        (self.folder / "release").touch()
        thread.join(60)
        self.assertFalse(first[0][0], first)
        self.assertFalse(self.empty()[0])
        self.assertEqual(len(self.runs()), 2)
        self.fake("sys.exit(1)")
        self.assertIn("exit 1", self.empty()[1])
        self.fake(self.DONE)
        self.assertFalse(self.empty()[0])  # free again after a failure too

    def test_empty_trash_lock_is_held_by_the_script(self):
        self.held_script()
        connector = subprocess.Popen([sys.executable, "-c",
                                      "import pathlib, sys; sys.path.insert(0, sys.argv[1]); import mcp_bridge; "
                                      "mcp_bridge.TRASH_SCRIPT = pathlib.Path(sys.argv[2]); mcp_bridge.t_empty_trash({})",
                                      str(Path(mcp_bridge.__file__).parent), str(self.script)],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(connector.wait)
        self.addCleanup(connector.kill)
        self.wait_for((self.folder / "up").exists, "the script never started")
        connector.kill()
        connector.wait(60)
        self.refused()  # the connector that started it is gone; the script still holds the lock
        (self.folder / "release").touch()
        self.wait_for(lambda: not self.empty()[0], "the lock was never freed")

    def test_phone_rules_and_readme_name_empty_trash(self):
        rules = PHONE_RULES_FILE.read_text()
        self.assertLess(len(rules.splitlines()), 150)
        newer = rules.split("\n## Newer than the 27\n", 1)[1]
        bullet = next((ln for ln in newer.splitlines() if "`empty_trash`" in ln), "")
        for phrase in ("do it right away", "Trevor asking is the yes", "no dry run and no second yes",
                       "what the reply says was removed and the GB freed, or that it failed"):
            self.assertIn(phrase, bullet)
        readme = (Path(__file__).resolve().parents[1] / "README.md").read_text()
        self.assertIn("`empty_trash` (permanent", readme)

    def test_empty_trash_reports_removed_and_gb(self):
        self.fake("print('   note: /t/.Trash is a symlink; skipped')\n" + self.DONE)
        error, text = self.empty()
        self.assertFalse(error, text)
        said = json.loads(text)
        self.assertTrue(said["say"].startswith("2 item(s) removed, 1.00 GB. Free: 3.00 GB before, 4.00 GB after. At "))
        self.assertEqual(said["reply"], "2 item(s) removed, 1.00 GB. Free: 3.00 GB before, 4.00 GB after\n"
                                        "note: /t/.Trash is a symlink; skipped\n"
                                        "removed 4.0K  /t/.Trash/a\nremoved 1.0G  /t/.Trash/b")

    def test_empty_trash_already_empty(self):
        self.fake("print('>>> APPLY')\nprint('Trash is empty, 0.00 GB')")
        error, text = self.empty()
        self.assertFalse(error, text)
        self.assertTrue(json.loads(text)["say"].startswith("Trash is empty, 0.00 GB. At "), text)

    def test_empty_trash_caps_a_long_list(self):
        self.fake("for i in range(23):\n    print(f'   removed 1.0K  /t/f{i:02}')\n"
                  "print('23 item(s) removed, 0.00 GB')\nprint('Free: 3.00 GB before, 3.00 GB after')")
        lines = json.loads(self.empty()[1])["reply"].splitlines()
        self.assertEqual(len(lines), 22)
        self.assertEqual(lines[20:], ["removed 1.0K  /t/f19", "and 3 more"])


class ScheduledTextTest(PhoneStateBase):
    """Job 3599: message_send with send_at queues a text in messageManager's scheduled_sends (send_queue.py, here
    against test_send_queue's stub message_manager), and message_scheduled, message_move and message_cancel handle it."""
    def setUp(self):
        super().setUp()
        import test_send_queue
        self.sq = test_send_queue
        self.root = test_send_queue.stub_mm(self)
        self.fake = FakeHelper(self.root / "drafts")
        self.queue_calls, self.queue_reply = [], None

        def run(argv, timeout=None, group=False):
            script = next((a for a in argv if a.endswith("send_queue.py")), None)
            if script is None:
                return self.fake(argv, timeout, group)
            args = argv[argv.index(script) + 1:]
            self.queue_calls.append(args)
            if isinstance(self.queue_reply, Exception):
                raise self.queue_reply
            if self.queue_reply is not None:
                return self.queue_reply
            code, out = test_send_queue.run_queue(*args)
            return subprocess.CompletedProcess(argv, code, json.dumps(out), "")
        for patch in (unittest.mock.patch.object(mcp_bridge, "_run_helper", run),
                      unittest.mock.patch.object(mcp_bridge, "_find_uv", lambda: "/x/uv")):
            patch.start()
            self.addCleanup(patch.stop)

    def said(self, at):
        """The Pacific words for "YYYY-MM-DD HH:MM", written out here by hand: '2027-01-04 9:30 am PST'."""
        d = datetime.strptime(at, "%Y-%m-%d %H:%M").replace(tzinfo=self.sq.PACIFIC)
        return f"{d:%Y-%m-%d} {d.hour % 12 or 12}:{d:%M} {'am' if d.hour < 12 else 'pm'} {d.tzname()}"

    def draft(self, channel="text"):
        return self.reply(self.act("message_draft", query="nick", channel=channel, about="screens are ready"))

    def schedule(self, draft, at, **over):
        return self.act("message_send", **{"draft_id": draft["draft_id"], "person": draft["person"],
                                           "channel": draft["channel"], "message": draft["message"],
                                           "his_yes": "Yes, send it then", "send_at": at, **over})

    def error(self, r):
        self.assertTrue(r["isError"], r)
        return r["content"][0]["text"]

    def sends(self):
        return [c for c in self.fake.calls if c[0] == "send"]

    def test_message_send_at_schedules_and_reads_back(self):
        draft, at = self.draft(), self.sq.later()
        with unittest.mock.patch("sys.stderr", new_callable=io.StringIO) as log:
            out = self.reply(self.schedule(draft, at))
        self.assertIn(f"message_send {draft['draft_id']} his yes: 'Yes, send it then', words: 'Draft number 1', at {at!r}",
                      log.getvalue().splitlines())
        when = self.said(at)
        self.assertEqual({k: out[k] for k in ("status", "id", "person", "channel", "message", "send_at")},
                         {"status": "scheduled", "id": 1, "person": "Nick Poma", "channel": "text",
                          "message": "Draft number 1", "send_at": when})
        self.assertTrue(out["say"].startswith(f"Scheduled #1 to Nick Poma for {when}. At "), out["say"])
        self.assertEqual(self.sends(), [])
        self.assertEqual(self.sq.queue_rows(self.root), [{"id": 1, "handle": "+1555", "chat_guid": "", "draft_id": 0,
                                                          "body": "Draft number 1", "send_at": self.sq.epoch(at),
                                                          "status": "pending"}])
        self.assertEqual(self.queue_calls, [["add", draft["draft_id"], f"--at={at}"]])
        now = self.draft()  # without send_at it sends now, as before
        self.assertEqual(self.reply(self.act("message_send", draft_id=now["draft_id"], person=now["person"],
                                             channel="text", message=now["message"], his_yes="Yes"))["status"], "sent")
        self.assertEqual(len(self.sends()), 1)
        self.assertEqual(len(self.queue_calls), 1)
        for bad in ({"status": "ok"}, {"text": "Other words"}, {"row_status": "cancelled"}, {"id": "7"}, {"send_at": ""}):
            with self.subTest(bad=bad):  # each read back field alone
                later_one = self.draft()
                self.queue_reply = subprocess.CompletedProcess([], 0, json.dumps(
                    {"status": "scheduled", "id": 7, "text": later_one["message"], "row_status": "pending",
                     "send_at": "2027-01-04 9:30 am PST", **bad}), "")
                said = self.error(self.schedule(later_one, at))
                self.assertNotIn("Scheduled", said)
                self.assertIn("check message_scheduled before trying again", said)

    def test_message_send_at_keeps_every_send_gate(self):
        draft, at = self.draft(), self.sq.later()
        self.assertIn("message_send needs his_yes", self.error(self.schedule(draft, at, his_yes="  ")))
        self.assertIn("message differs", self.error(self.schedule(draft, at, message="Other words")))
        self.assertIn("person differs", self.error(self.schedule(draft, at, person="Someone Else")))
        unshown = "abcdefabcdefabcd"
        (self.root / "drafts" / f"{unshown}.json").write_text(json.dumps(
            {"id": unshown, "person": "Nick Poma", "channel": "text", "to": "+1555", "text": "Never shown",
             "created": time.time(), "sent": None}))
        self.assertIn("these words were not shown here", self.error(self.schedule(
            {"draft_id": unshown, "person": "Nick Poma", "channel": "text", "message": "Never shown"}, at)))
        self.assertEqual((self.queue_calls, self.sends(), self.sq.queue_rows(self.root)), ([], [], []))
        self.assertIn("there is no draft with that id", self.error(self.schedule(
            {"draft_id": "fedcbafedcbafedc", "person": "Nick Poma", "channel": "text", "message": "Never made"}, at)))
        mail = self.draft("gmail")
        self.assertIn("only a text can be scheduled", self.error(self.schedule(mail, at)))
        with unittest.mock.patch.object(mcp_bridge, "printing_mode", lambda: True), \
                unittest.mock.patch.object(mcp_bridge, "to_self", lambda *names: True):  # an email to him while he prints
            self.assertIn("only a text can be scheduled", self.error(self.schedule(mail, at)))
        self.assertEqual((self.sends(), self.sq.queue_rows(self.root)), ([], []))

    def test_scheduled_draft_is_queued_once_and_not_sent_now(self):
        draft, at = self.draft(), self.sq.later()
        first = self.reply(self.schedule(draft, at))
        again = self.reply(self.schedule(draft, at))
        self.assertEqual((first["id"], again["id"], again["status"]), (1, 1, "scheduled"))
        self.assertIn("use message_move", self.error(self.schedule(draft, self.sq.later(days=3))))
        now = {k: draft[k] for k in ("draft_id", "person", "channel")}
        self.assertIn("scheduled as #1", self.error(self.act("message_send", **now, message=draft["message"], his_yes="Yes")))
        self.assertEqual(self.sends(), [])
        self.assertEqual(len(self.sq.queue_rows(self.root)), 1)
        shown = self.reply(self.act("message_draft", draft_id=draft["draft_id"]))
        self.assertEqual(shown["note"], "scheduled as #1")
        self.assertIn("message_cancel it, then draft again",
                      self.error(self.act("message_draft", draft_id=draft["draft_id"], about="one more fact")))
        stored = json.loads((self.root / "drafts" / f"{draft['draft_id']}.json").read_text())
        self.assertEqual(stored["scheduled"], 1)
        self.assertIsNotNone(stored["sent"])
        maybe = "it may be scheduled: check message_scheduled before trying again"
        for reply in (subprocess.TimeoutExpired("uv", 120), subprocess.CompletedProcess([], 0, "not json", "")):
            with self.subTest(reply=reply):
                self.queue_reply = reply
                said = self.error(self.schedule(self.draft(), at))
                self.assertIn(maybe, said)
                self.assertNotIn("Scheduled", said)

    def test_message_scheduled_lists_pending(self):
        read = mcp_bridge.call_tool("read", {"action": "message_scheduled"})
        self.assertEqual(self.reply(read), "Nothing is scheduled.")
        store = self.sq.stub_store(self.root)
        store.add_queued_send("+15555550199", "Queued by a self-text", time.time() + 7200, "a")
        store.add_queued_send("+15555550142", "Past its time", time.time() - 60, "b")
        store.add_queued_send("+15555550100", "Already gone", time.time() + 60, "c")
        store.set_scheduled_status(3, "sent")
        store.set_flag("connector_sched_name:2", "Kevin Mclogan")
        rows = self.reply(mcp_bridge.call_tool("read", {"action": "message_scheduled"}))
        self.assertEqual([{k: r[k] for k in ("id", "who", "message")} for r in rows],
                         [{"id": 2, "who": "Kevin Mclogan", "message": "Past its time"},
                          {"id": 1, "who": "+15555550199", "message": "Queued by a self-text"}])
        self.assertEqual([r.get("note") for r in rows], ["due, not sent yet", None])
        self.assertRegex(rows[1]["send_at"], r"^\d{4}-\d\d-\d\d \d{1,2}:\d\d [ap]m P[SD]T$")

    def test_message_scheduled_read_failure_is_an_error(self):
        for reply in (subprocess.CompletedProcess([], 1, "", "Traceback\nsqlite3.OperationalError: locked"),
                      subprocess.CompletedProcess([], 0, "garbage", ""),
                      subprocess.CompletedProcess([], 0, json.dumps({"status": "refused", "reason": "x"}), ""),
                      subprocess.CompletedProcess([], 0, json.dumps({"status": "ok"}), ""),
                      subprocess.CompletedProcess([], 0, json.dumps({"status": "refused", "rows": []}), ""),
                      subprocess.CompletedProcess([], 0, json.dumps({"status": "ok", "rows": "none"}), ""),
                      subprocess.TimeoutExpired("uv", 120)):
            with self.subTest(reply=reply):
                self.queue_reply = reply
                r = mcp_bridge.call_tool("read", {"action": "message_scheduled"})
                self.assertRegex(self.error(r), "^(the scheduled texts could not be read|could not run message_scheduled|"
                                                "message_scheduled failed: |message_scheduled gave no result)")

    def test_message_move_and_cancel(self):
        draft = self.draft()
        self.reply(self.schedule(draft, self.sq.later()))
        new = self.sq.later(days=5, hour=14, minute=5)
        self.assertIn("message_move needs his_yes", self.error(self.act("message_move", id=1, send_at=new, his_yes=" ")))
        for bad in ("next tuesday", (datetime.now(self.sq.PACIFIC) - timedelta(days=1)).strftime("%Y-%m-%d %H:%M")):
            with self.subTest(bad=bad):
                self.assertIn("not moved", self.error(self.act("message_move", id=1, send_at=bad, his_yes="yes")))
        (self.root / "policy.md").write_text("scheduled_enabled: false\nscheduled_dry_run: false\n")
        self.assertIn("policy.md", self.error(self.act("message_move", id=1, send_at=new, his_yes="yes")))
        (self.root / "policy.md").write_text(self.sq.ON)
        self.assertNotEqual(self.sq.queue_rows(self.root)[0]["send_at"], self.sq.epoch(new))
        moved = self.reply(self.act("message_move", id="1", send_at=new, his_yes="Yes, make it 2:05"))
        self.assertEqual((moved["status"], moved["id"], moved["send_at"]), ("moved", 1, self.said(new)))
        self.assertTrue(moved["say"].startswith(f"Moved #1 to {self.said(new)}. At "), moved["say"])
        self.assertEqual(self.sq.queue_rows(self.root)[0]["send_at"], self.sq.epoch(new))
        gone = self.reply(self.act("message_cancel", id=1))
        self.assertEqual((gone["status"], gone["id"]), ("cancelled", 1))
        self.assertTrue(gone["say"].startswith("Cancelled #1; it will not be sent. At "), gone["say"])
        self.assertEqual(self.sq.queue_rows(self.root)[0]["status"], "cancelled")
        self.assertTrue(self.act("message_send", **{k: draft[k] for k in ("draft_id", "person", "channel")},
                                 message=draft["message"], his_yes="Yes")["isError"])  # its draft stays closed
        self.assertEqual(self.sends(), [])

    def test_move_and_cancel_leave_finished_rows(self):
        store = self.sq.stub_store(self.root)
        for state in ("sent", "failed", "cancelled"):
            store.add_queued_send("+15555550100", f"Row {state}", time.time() + 3600, state)
        for n, state in enumerate(("sent", "failed", "cancelled"), 1):
            store.set_scheduled_status(n, state)
        before = self.sq.queue_rows(self.root)
        for n, state in enumerate(("sent", "failed", "cancelled"), 1):
            with self.subTest(state=state):
                self.assertIn(f"#{n} is already {state}", self.error(self.act("message_cancel", id=n)))
                self.assertIn(f"#{n} is already {state}", self.error(
                    self.act("message_move", id=n, send_at=self.sq.later(), his_yes="yes")))
        self.assertIn("there is no scheduled text #9", self.error(self.act("message_cancel", id=9)))
        self.assertIn("there is no scheduled text #9", self.error(
            self.act("message_move", id=9, send_at=self.sq.later(), his_yes="yes")))
        self.assertEqual(self.sq.queue_rows(self.root), before)
        for bad in ({}, {"id": 1, "draft_id": "0123456789abcdef"}, {"id": 0}):
            with self.subTest(bad=bad):
                self.assertIn("message_cancel takes", self.error(self.act("message_cancel", **bad)))

    def stale(self, draft_id, hours=25, connector=True, **over):
        record = {"id": draft_id, "person": f"Person {draft_id[-2:]}", "channel": "text", "to": "+1555",
                  "text": f"Words of {draft_id[-2:]}", "created": time.time() - hours * 3600, "sent": None, **over}
        (self.root / "drafts" / f"{draft_id}.json").write_text(json.dumps(record))
        if connector:
            mcp_bridge._draft_state(lambda state: state.setdefault(draft_id, {}).update(query="x"))
        return record

    def test_stale_drafts_show_in_scrum_drafts_and_left_off(self):
        read = mcp_bridge.call_tool("read", {"action": "scrum_drafts"})
        self.assertEqual(self.reply(read), "No draft is waiting.")
        self.assertNotIn("Drafted, not sent", mcp_bridge.opening_left_off(3000))
        self.assertNotIn("Drafted, not sent", json.dumps(self.reply(self.act("handoff"))))
        old = self.stale("00000000000000a1", hours=30)
        newest = self.stale("00000000000000a2", hours=26)
        self.stale("00000000000000a3", hours=23)  # not 24 h old yet
        self.stale("00000000000000a4", sent=time.time())
        self.stale("00000000000000a5", superseded="00000000000000a9", sent=time.time())
        self.stale("00000000000000a6", retired="00000000000000a9")
        self.stale("00000000000000a7", dropped=True)
        self.stale("00000000000000a8", scheduled=4)
        self.stale("00000000000000b1", connector=False)  # a task job's own draft, not this connector's
        third = self.stale("00000000000000b2", hours=40)
        fourth = self.stale("00000000000000b3", hours=50)
        task = {"project": "messageManager", "job_id": "101-job", "to": "Dana", "channel": "email", "text": "Hi"}
        with unittest.mock.patch.object(mcp_bridge, "_waiting_drafts",
                                        lambda: [{k: task[k] for k in ("job_id", "to", "channel", "text")}]):
            rows = self.reply(mcp_bridge.call_tool("read", {"action": "scrum_drafts"}))
        self.assertEqual(rows[0], task)
        self.assertEqual([r["draft_id"] for r in rows[1:]],
                         ["00000000000000a2", "00000000000000a1", "00000000000000b2", "00000000000000b3"])
        d = datetime.fromtimestamp(newest["created"], self.sq.PACIFIC)
        self.assertEqual(rows[1], {"draft_id": "00000000000000a2", "who": "Person a2", "channel": "text",
                                   "drafted": f"{d:%Y-%m-%d} {d.hour % 12 or 12}:{d:%M} {'am' if d.hour < 12 else 'pm'} {d.tzname()}",
                                   "message": "Words of a2", "state": "drafted, not sent"})
        day = {r["created"]: datetime.fromtimestamp(r["created"], self.sq.PACIFIC).strftime("%Y-%m-%d")
               for r in (newest, old, third, fourth)}
        line = (f"Drafted, not sent: 4 (newest: Person a2 {day[newest['created']]}, Person a1 {day[old['created']]}, "
                f"Person b2 {day[third['created']]}); read scrum_drafts.")
        note_before = self.note.read_text()
        whole = self.reply(self.act("handoff"))
        self.assertIn(line, whole["note"])
        opened = mcp_bridge.opening_left_off(3000)
        self.assertTrue(opened.endswith("\n" + line), opened)
        tight = mcp_bridge.opening_left_off(len(line) + 60)
        self.assertLessEqual(len(tight), len(line) + 60)
        self.assertIn(line, tight)
        with unittest.mock.patch.object(mcp_bridge, "waiting_line", lambda: ""), \
                unittest.mock.patch.object(mcp_bridge, "cheat_sheet", lambda: ""):
            self.assertIn(line, mcp_bridge.opening_text()[:mcp_bridge.OPENING_KEEP])
        self.assertEqual(self.note.read_text(), note_before)

    def test_message_cancel_drops_a_stale_draft(self):
        self.stale("00000000000000a1")
        out = self.reply(self.act("message_cancel", draft_id="00000000000000a1"))
        self.assertEqual((out["status"], out["draft_id"]), ("dropped", "00000000000000a1"))
        stored = json.loads((self.root / "drafts" / "00000000000000a1.json").read_text())
        self.assertIs(stored["dropped"], True)
        self.assertIsNotNone(stored["sent"])
        self.assertEqual(self.reply(mcp_bridge.call_tool("read", {"action": "scrum_drafts"})), "No draft is waiting.")
        self.stale("00000000000000a2", sent=time.time())
        self.stale("00000000000000a3", scheduled=5, sent=time.time())
        for draft_id, want in (("00000000000000a2", "already sent"), ("00000000000000a3", "scheduled as #5"),
                               ("00000000000000a1", "already sent")):
            with self.subTest(draft_id=draft_id):
                before = (self.root / "drafts" / f"{draft_id}.json").read_text()
                self.assertIn(want, self.error(self.act("message_cancel", draft_id=draft_id)))
                self.assertEqual((self.root / "drafts" / f"{draft_id}.json").read_text(), before)
        self.assertEqual(self.queue_calls, [])

    def test_a_draft_whose_send_may_have_gone_out_is_never_called_unsent(self):
        tried, failed = {"at": time.time() - 90000, "floor": 5}, {"at": None, "floor": 5}
        maybe = "drafted, a send may have gone out: check the thread"
        cases = (("00000000000000c1", {"sending": tried}, True),
                 ("00000000000000c2", {"sending": failed, "text": "Pay here: https://example.com/pay thanks"}, True),
                 ("00000000000000c3", {"sending": failed, "text": "See onewitharts.com/order/12345?t=a"}, True),
                 ("00000000000000c4", {"sending": tried, "channel": "gmail"}, True),
                 ("00000000000000c5", {"sending": failed}, False),  # no link: surely not out
                 ("00000000000000c6", {"sending": failed, "channel": "gmail", "text": "https://example.com/pay"}, False),
                 ("00000000000000c7", {"text": "https://example.com/pay"}, False))  # never tried
        for draft_id, over, _out in cases:
            self.stale(draft_id, **over)
        rows = self.reply(mcp_bridge.call_tool("read", {"action": "scrum_drafts"}))
        self.assertEqual({r["draft_id"]: r["state"] for r in rows},
                         {draft_id: maybe if out else "drafted, not sent" for draft_id, _over, out in cases})
        for draft_id, _over, out in cases:
            with self.subTest(draft_id=draft_id):
                reply = self.reply(self.act("message_cancel", draft_id=draft_id))
                self.assertEqual(reply["status"], "dropped")
                want = "an earlier send may have gone out, so check the thread" if out else "nothing was sent"
                self.assertIn(f"Dropped the draft to Person {draft_id[-2:]}; {want}", reply["say"])
                self.assertIs(json.loads((self.root / "drafts" / f"{draft_id}.json").read_text())["dropped"], True)

    def test_move_and_cancel_inputs_and_read_back(self):
        new = self.sq.later(days=5)
        for bad, want in (({"id": None, "send_at": new, "his_yes": "yes"}, "message_move takes id"),
                          ({"id": 0, "send_at": new, "his_yes": "yes"}, "message_move takes id"),
                          ({"id": 1, "his_yes": "yes"}, "message_move needs send_at"),
                          ({"id": 1, "send_at": new}, "message_move needs his_yes")):
            with self.subTest(bad=bad), self.assertRaisesRegex(mcp_bridge.ToolError, want):
                mcp_bridge.t_message_move(bad)
        self.assertEqual(self.queue_calls, [])
        for reply in ({"status": "odd", "id": 1, "send_at": "x"}, {"status": "ok", "id": 2, "send_at": "x"},
                      {"status": "ok", "id": 1, "send_at": ""}):
            with self.subTest(reply=reply):
                self.queue_reply = subprocess.CompletedProcess([], 0, json.dumps(reply), "")
                self.assertNotIn("Moved", self.error(self.act("message_move", id=1, send_at=new, his_yes="yes")))
        for reply in ({"status": "odd", "id": 1, "state": "cancelled"}, {"status": "ok", "id": 2, "state": "cancelled"},
                      {"status": "ok", "id": 1, "state": "pending"}):
            with self.subTest(reply=reply):
                self.queue_reply = subprocess.CompletedProcess([], 0, json.dumps(reply), "")
                self.assertNotIn("Cancelled", self.error(self.act("message_cancel", id=1)))

    def test_message_cancel_drop_keeps_the_draft_file_whole_and_waits_for_its_lock(self):
        import fcntl
        record = self.stale("00000000000000a1")
        path = self.root / "drafts" / "00000000000000a1.json"
        path.write_text(json.dumps({**record, "facts": ["x" * 40] * 8}, indent=4))  # message_helper may indent it
        self.reply(self.act("message_cancel", draft_id="00000000000000a1"))
        self.assertIs(json.loads(path.read_text())["dropped"], True)
        self.stale("00000000000000a2", retired="00000000000000a9")
        self.assertIn("already sent, replaced, retired or dropped", self.error(self.act("message_cancel", draft_id="00000000000000a2")))
        self.stale("00000000000000a3")
        done = []
        with open(self.root / "drafts" / "00000000000000a3.json") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            worker = threading.Thread(target=lambda: done.append(self.act("message_cancel", draft_id="00000000000000a3")))
            worker.start()
            worker.join(1)
            self.assertTrue(worker.is_alive())
            self.assertIsNone(json.loads((self.root / "drafts" / "00000000000000a3.json").read_text())["sent"])
        worker.join(60)
        self.assertEqual(self.reply(done[0])["status"], "dropped")

    def test_stale_drafts_skip_a_missing_file_and_say_when_unreadable(self):
        mcp_bridge._draft_state(lambda state: state.setdefault("00000000000000f1", {}).update(query="x"))  # no draft file
        self.stale("00000000000000a1")
        rows = self.reply(mcp_bridge.call_tool("read", {"action": "scrum_drafts"}))
        self.assertEqual([r["draft_id"] for r in rows], ["00000000000000a1"])
        state = Path(os.environ["SCRUM_REGISTRY"]).parent / "message-drafts.json"
        for bad in ("{not json", "[1]"):
            with self.subTest(bad=bad):
                state.write_text(bad)
                self.assertIn("the connector's own drafts can't be read",
                              self.error(mcp_bridge.call_tool("read", {"action": "scrum_drafts"})))
                with unittest.mock.patch("sys.stderr", new_callable=io.StringIO) as err:
                    opened = mcp_bridge.opening_left_off(3000)
                self.assertTrue(opened.endswith("\nDrafted, not sent: could not be read; read scrum_drafts."), opened)
                self.assertIn("stale drafts: can't read message-drafts.json", err.getvalue())

    def test_phone_rules_schedule_a_text(self):
        newer = PHONE_RULES_FILE.read_text().split("\n## Newer than the 27\n", 1)[1].splitlines()
        bullet = next((ln for ln in newer if "`send_at`" in ln), "")
        for phrase in ("A text for later is `message_draft`", "read him the exact words and the Pacific time",
                       "on his yes `message_send` with `send_at`, never a job", "Say scheduled only as the reply says it",
                       "`message_scheduled`, `message_move` and `message_cancel` handle it after",
                       "name a stale draft to him with who and when, and ask: send, schedule or drop"):
            self.assertIn(phrase, bullet)
        self.assertIn("For a print sheet, or a scheduled email or Instagram message, read him the final words first", "\n".join(newer))
        self.assertNotIn("For a scheduled message or a print sheet", "\n".join(newer))
        description = mcp_bridge.TOOLS["message_send"][1]
        self.assertTrue(description.startswith("Send a Message Helper draft to its person, only after he said yes to the words "
                                               "message_draft showed;"))
        for phrase in ("With send_at (YYYY-MM-DD HH:MM, 24 h, Pacific) a text is scheduled for then",
                       "his yes must come after he heard the words and the time"):
            self.assertIn(phrase, description)
        self.assertIn("send_at", mcp_bridge.TOOLS["message_send"][2])
        self.assertNotIn("send_at", mcp_bridge.TOOLS["message_send"][3])


class ReceiptTest(PhoneStateBase):
    """Job 3475: message_send, scrum_answer and scrum_job_action leave a receipt in call-receipts.json that call_status
    reads, so a lost reply is never followed by a second send or answer."""
    PACIFIC = r"\d{4}-\d\d-\d\d \d+:\d\d (am|pm) P[SD]T"

    def setUp(self):
        super().setUp()
        self.mode, self.posts, self.hang = 202, [], threading.Event()
        case = self

        class Dash(FakeDashboard):
            def do_POST(self):
                case.posts.append(self.path)
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if case.mode == "hang":
                    case.hang.wait(HANG_SECONDS)
                if case.mode in ("drop", "hang"):
                    self.close_connection = True
                    return
                self.send_json(case.mode, {"ok": True} if case.mode < 400 else {"error": f"said {case.mode}"})
        dash = ThreadingHTTPServer(("127.0.0.1", 0), Dash)
        dash.daemon_threads = True
        threading.Thread(target=dash.serve_forever, daemon=True).start()
        for undo in (dash.server_close, dash.shutdown, self.hang.set):
            self.addCleanup(undo)
        env = unittest.mock.patch.dict(os.environ, {"SCRUM_DASHBOARD_URL": f"http://127.0.0.1:{dash.server_address[1]}"})
        env.start()
        self.addCleanup(env.stop)
        self.file = self.tmp / "call-receipts.json"

    def rows(self):
        return json.loads(self.file.read_text())

    def states(self, **params):
        """call_status's states, newest first."""
        out = self.reply(mcp_bridge.call_tool("read", {"action": "call_status", "params": params}))
        return [r["state"] for r in out] if isinstance(out, list) else out

    def error(self, r):
        self.assertTrue(r["isError"], r)
        return r["content"][0]["text"]

    def answer(self, job="101-a", key="b"):
        return mcp_bridge.call_tool("decide", {"action": "scrum_answer", "params": {"project": "vanguard", "job_id": job, "key": key}})

    def approve(self, job="102-b", job_action="approve", **more):
        return mcp_bridge.call_tool("decide", {"action": "scrum_job_action", "params": {
            "project": "vanguard", "job_id": job, "job_action": job_action, **more}})

    def draft(self):
        return self.reply(self.act("message_draft", query="nick", channel="text", about="screens are ready"))

    def send(self, d, **over):
        return self.act("message_send", **{"draft_id": d["draft_id"], "person": d["person"], "channel": d["channel"],
                                           "message": d["message"], "his_yes": "Yes, send it", **over})

    def test_receipt_done_not_done_unknown(self):
        self.answer()
        self.assertEqual([(r["call"], r["project"], r["job"], r["key"], r["state"]) for r in self.rows()],
                         [("scrum_answer", "vanguard", "101-a", "b", "done")])
        for mode, want in ((400, "not done"), (409, "not done"), (500, "unknown"), ("drop", "unknown"), (202, "done")):
            self.mode = mode
            self.approve()
            self.assertEqual((mode, self.rows()[-1]["state"]), (mode, want))
        posts = len(self.posts)
        self.approve(job_action="rework")  # its own check: no feedback
        self.assertEqual((self.rows()[-1]["state"], len(self.posts)), ("not done", posts))
        with unittest.mock.patch.dict(os.environ, {"SCRUM_DASHBOARD_URL": "http://127.0.0.1:1"}):
            self.assertIn("serve.py running", self.error(self.answer(key="c")))
        self.assertEqual(self.rows()[-1]["state"], "not done")
        fake = self.helper()
        for reply, want in ((subprocess.TimeoutExpired("uv", 600), "unknown"), (OSError("lost"), "unknown"),
                            (FileNotFoundError("uv"), "not done"),
                            (subprocess.CompletedProcess([], 1, "", "boom"), "unknown"),
                            (subprocess.CompletedProcess([], 0, "not json", ""), "unknown"),
                            ({"status": "refused", "reason": "an order is paid"}, "not done"),
                            ({"status": "failed", "reason": "no page id: nothing went out"}, "not done"),
                            ({"status": "failed", "reason": "timed out; it may have gone out"}, "unknown"),
                            ({"status": "failed", "reason": "part 2 missing; the draft can be sent again"}, "unknown"),
                            (None, "done")):
            fake.reply = None
            d = self.draft()
            fake.reply = reply
            self.send(d)
            self.assertEqual((str(reply), self.rows()[-1]["state"]), (str(reply), want))
        self.assertEqual(self.rows()[-1]["draft"], d["draft_id"])
        self.assertNotIn("Yes, send it", self.file.read_text())
        self.assertNotIn(d["message"], self.file.read_text())

    def test_send_me_text_and_sessions_send_receipts(self):
        def text():
            return mcp_bridge.call_tool("act", {"action": "send_me_text", "params": {"message": "shirts are late"}})
        ok = subprocess.CompletedProcess([], 0, "", "")
        with unittest.mock.patch.object(mcp_bridge, "notify_to", lambda: "+15555550100"):
            for reply, want in ((ok, "done"), (subprocess.CompletedProcess([], 1, "", "no"), "not done"),
                                (subprocess.TimeoutExpired("osascript", 30), "unknown"), (OSError("x"), "not done")):
                with unittest.mock.patch.object(mcp_bridge.subprocess, "run", side_effect=[reply]):
                    said = text()
                self.assertEqual((str(reply), self.states()[0]), (str(reply), want))
                if want == "unknown":
                    self.assertIn("run call_status before trying again", self.error(said))
        for state in ("done", "unknown", "not done"):
            told = mcp_bridge.Told("said", state)
            with unittest.mock.patch.object(mcp_bridge, "session_send_mod") as mod:
                mod.return_value.send.return_value = told
                mcp_bridge.call_tool("act", {"action": "sessions_send",
                                             "params": {"session": "shirt chat", "message": "go ahead"}})
            self.assertEqual(self.states()[0], state)
        with unittest.mock.patch.object(mcp_bridge, "session_send_mod") as mod:
            mod.return_value.send.return_value = mcp_bridge.Told("said", "done")
            mcp_bridge.call_tool("act", {"action": "sessions_send",
                                         "params": {"session": "aaaa1122-0000-4000", "message": "go ahead"}})
        self.assertEqual(self.states(id="aaaa1122-0000-4000"), ["done"])
        kept = self.file.read_text()
        for words in ("shirt", "go ahead"):
            self.assertNotIn(words, kept)

    def text_him(self, message):
        return mcp_bridge.call_tool("act", {"action": "send_me_text", "params": {"message": message}})

    def to_chat(self, session, message):
        return mcp_bridge.call_tool("act", {"action": "sessions_send", "params": {"session": session, "message": message}})

    def test_one_word_sends_are_kept_as_hashes(self):
        with unittest.mock.patch.object(mcp_bridge, "notify_to", lambda: "+15555550100"), \
                unittest.mock.patch.object(mcp_bridge.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "", "")), \
                unittest.mock.patch.object(mcp_bridge, "session_send_mod") as mod:
            mod.return_value.send.return_value = mcp_bridge.Told("said", "done")
            self.text_him("yes")
            self.to_chat("Sourpuss", "go")
        self.assertEqual([(r["call"], r["state"]) for r in self.rows()], [("send_me_text", "done"), ("sessions_send", "done")])
        for word in ("yes", "Sourpuss", "go"):
            self.assertNotIn(word, self.file.read_text())

    def test_call_status_finds_a_chat_by_the_session_it_was_sent_to(self):
        with unittest.mock.patch.object(mcp_bridge, "session_send_mod") as mod:
            mod.return_value.send.return_value = mcp_bridge.Told("said", "done")
            for session in ("aaaa11", "BBBB1122-0000-4000", "Sourpuss", "the shirt chat"):
                self.to_chat(session, "go")
                self.assertEqual((session, self.states(id=session)), (session, ["done"]))
        self.assertEqual(self.states(id=self.rows()[-1]["session"]), ["done"])  # as call_status lists it
        self.assertEqual(self.states(id="Yellow"), "No record of that call on the Mac, so it was not done.")

    def test_only_the_same_words_to_the_same_place_are_still_running(self):
        started, gate = threading.Event(), threading.Event()
        self.addCleanup(gate.set)
        sent = []

        def hold(*what):
            sent.append(what)
            if len(sent) == 1:
                started.set()
                gate.wait(HANG_SECONDS)

        def run(argv, **_kw):
            hold(argv[-2].removeprefix("🤖 "))
            return subprocess.CompletedProcess([], 0, "", "")

        def send(session, message):
            hold(session, message)
            return mcp_bridge.Told("said", "done")
        with unittest.mock.patch.object(mcp_bridge, "notify_to", lambda: "+15555550100"), \
                unittest.mock.patch.object(mcp_bridge.subprocess, "run", side_effect=run), \
                unittest.mock.patch.object(mcp_bridge, "session_send_mod") as mod:
            mod.return_value.send.side_effect = send
            for call, first, others in ((self.text_him, ("yes",), [("no",)]),
                                        (self.to_chat, ("Yellow", "yes"), [("Yellow", "no"), ("Sourpuss", "yes")])):
                sent.clear()
                started.clear()
                gate.clear()
                held = threading.Thread(target=call, args=first)
                held.start()
                self.assertTrue(started.wait(30))
                self.assertEqual(self.error(call(*first)), "still running: run call_status")
                for other in others:
                    self.assertFalse(call(*other).get("isError"), other)
                gate.set()
                held.join(30)
                self.assertEqual(sent, [first, *others])

    def test_receipt_of_a_crash_is_unknown(self):
        with unittest.mock.patch.object(mcp_bridge, "call_dashboard", side_effect=KeyError("x")), \
                unittest.mock.patch("sys.stderr", new_callable=io.StringIO):
            self.assertTrue(self.approve()["isError"])
        self.assertEqual(self.rows()[-1]["state"], "unknown")

    def test_receipt_of_a_parked_email_is_not_done(self):
        self.helper()
        with unittest.mock.patch.object(mcp_bridge, "to_self", lambda *a: True):
            d = self.reply(self.act("message_draft", query="me", channel="gmail", about="ink"))
            self.notes.printing_flag(True)
            self.assertTrue(self.reply(self.send(d))["parked"])
        self.assertEqual(self.rows()[-1]["state"], "not done")

    def test_receipts_hold_ids_not_words(self):
        self.answer(key="tell him the shirts are late")
        self.assertNotIn("shirts", self.file.read_text())
        self.assertEqual(self.states(id="101-a"), ["done"])

    def test_real_receipts_not_touched_under_test(self):
        """HOME is a temp folder here, so the default path is reached without the real one."""
        folder = self.tmp / "home" / ".claude" / "trevskills-scrum"
        with unittest.mock.patch.dict(os.environ):
            os.environ.pop("SCRUM_REGISTRY", None)
            self.assertEqual(mcp_bridge.receipts_path(), folder / "call-receipts.json")
            self.assertIn("nothing was sent or answered", self.error(self.answer()))
        self.assertEqual((list(folder.glob("call-receipts*")), self.posts), ([], []))

    def test_receipts_keep_newest_100(self):
        for n in range(102):
            self.answer(job=f"{n}-x")
        self.assertEqual([len(self.rows()), self.rows()[0]["job"], self.rows()[-1]["job"]], [100, "2-x", "101-x"])

    def test_unwritable_receipt_sends_nothing(self):
        fake = self.helper()
        d = self.draft()
        calls = len(fake.calls)
        (self.tmp / "call-receipts.lock").mkdir()  # cannot be opened as the lock file
        for r in (self.send(d), self.answer(), self.approve()):
            said = self.error(r)
            self.assertIn("nothing was sent or answered", said)
            self.assertIn("could not be written", said)
        (self.tmp / "call-receipts.lock").rmdir()
        self.file.write_text("{broken")
        self.assertIn("nothing was sent or answered", self.error(self.send(d)))
        self.assertEqual(self.file.read_text(), "{broken")
        self.assertEqual((len(fake.calls), self.posts), (calls, []))

    def test_post_timeout_says_may_have_been_done(self):
        for mode in ("drop", "hang"):
            self.mode = mode
            with unittest.mock.patch.object(mcp_bridge, "DASH_WAIT", 1):
                for r in (self.answer(key=mode), self.approve(job=f"1-{mode}")):
                    said = self.error(r)
                    self.assertIn("it may have been done: run call_status before trying again", said)
                    self.assertNotIn("is serve.py running", said)
        self.mode = 500
        self.assertIn("it may have been done: run call_status before trying again", self.error(self.answer(key="z")))
        self.mode = "drop"  # an add has no receipt, so call_status must not be named: it would say it was not done
        said = self.error(self.act("scrum_add", project="vanguard", text="Fix the kiln door hinge", urgency="later"))
        self.assertIn("it may have been done: check the backlog or the board before trying again", said)
        self.assertNotIn("call_status", said)

    def test_get_lost_still_asks_for_serve_py(self):
        """A read changes nothing, so abort's own look at the board never says it may have been done."""
        with unittest.mock.patch.object(mcp_bridge.urllib.request, "urlopen", side_effect=TimeoutError("slow")):
            said = self.error(self.approve(job_action="abort"))
        self.assertIn("is serve.py running on the Mac?", said)
        self.assertEqual(self.rows()[-1]["state"], "not done")

    def test_readback_mismatch_is_unknown(self):
        self.helper()
        d = self.draft()
        with unittest.mock.patch.object(mcp_bridge, "_send_queue", lambda *a, **k: {"status": "scheduled", "text": "other words"}):
            self.assertIn("did not read back", self.error(self.send(d, send_at="2027-01-04 09:30")))
        self.assertEqual(self.rows()[-1]["state"], "unknown")

    def test_concurrent_send_refused(self):
        fake = self.helper()
        d, going, go = self.draft(), threading.Event(), threading.Event()
        self.addCleanup(go.set)

        def slow(argv, timeout=None, group=False):
            going.set()
            go.wait(HANG_SECONDS)
            return fake(argv, timeout, group)
        out = []
        with unittest.mock.patch.object(mcp_bridge, "_run_helper", slow):
            first = threading.Thread(target=lambda: out.append(self.send(d)), daemon=True)
            first.start()
            self.assertTrue(going.wait(HANG_SECONDS))
            self.assertEqual(self.error(self.send(d)), "still running: run call_status")
            self.assertEqual(self.states(id=d["draft_id"]), ["still running"])
            go.set()
            first.join(HANG_SECONDS)
        self.assertFalse(out[0]["isError"], out)
        self.assertEqual(len([c for c in fake.calls if c[0] == "send"]), 1)
        self.assertEqual(self.states(id=d["draft_id"]), ["done"])

    def test_concurrent_answer_and_action_refused(self):
        self.mode = "hang"
        first = [threading.Thread(target=f, daemon=True) for f in (self.answer, self.approve)]
        for t in first:
            t.start()
        end = time.monotonic() + HANG_SECONDS
        while len(self.posts) < 2 and time.monotonic() < end:
            time.sleep(0.02)
        self.assertEqual([self.error(self.answer()), self.error(self.approve())], ["still running: run call_status"] * 2)
        self.mode = 202
        self.assertFalse(self.answer(key="c")["isError"])  # another key, job or action is another call
        self.assertFalse(self.answer(job="9-z")["isError"])
        self.assertFalse(self.approve(job_action="pause")["isError"])
        self.hang.set()
        for t in first:
            t.join(HANG_SECONDS)
        self.assertFalse(self.approve()["isError"])  # and once it ended it may run again

    def test_resend_of_done_draft_says_already_sent(self):
        fake = self.helper()
        d = self.draft()
        self.reply(self.send(d))
        calls = len(fake.calls)
        self.assertRegex(self.error(self.send(d)), rf"^that draft was already sent at {self.PACIFIC}; not sent again$")
        self.assertEqual(len(fake.calls), calls)
        self.assertEqual(self.states(), ["done"])  # the refused repeat never hides the send

    def test_repeat_answer_says_already_recorded(self):
        self.answer()
        self.mode = 409
        said = self.error(self.answer())
        self.assertRegex(said, rf"^said 409; your answer was already recorded at {self.PACIFIC}$")
        self.assertEqual(self.states(id="101-a"), ["done"])
        self.answer(job="8-n")
        self.assertEqual(self.error(self.answer(job="8-n")), "said 409")  # its first was refused, never recorded
        for r in (self.answer(key="c"), self.answer(job="7-q"), self.approve(), self.approve()):
            self.assertEqual(self.error(r), "said 409")  # another key, job or call was never recorded
        self.mode = 400
        self.assertEqual(self.error(self.answer()), "said 400")
        self.mode = 202
        self.approve(job="6-p")
        self.mode = 409
        self.assertEqual(self.error(self.approve(job="6-p")), "said 409")  # an approve is not an answer
        self.mode = 409
        rows = self.rows()
        for r in rows:
            r["end"] -= 601
        self.file.write_text(json.dumps(rows))
        self.assertEqual(self.error(self.answer()), "said 409")

    def test_unknown_text_send_can_retry(self):
        fake = self.helper()
        d = self.draft()
        fake.reply = subprocess.TimeoutExpired("uv", 600)
        self.send(d)
        self.assertEqual(self.states(id=d["draft_id"]), ["unknown"])
        fake.reply = None
        self.assertEqual(self.reply(self.send(d))["status"], "sent")
        self.assertEqual(self.states(id=d["draft_id"])[0], "done")
        self.assertNotIn("note", self.reply(mcp_bridge.call_tool("read", {"action": "call_status"}))[0])  # sent, not scheduled

    def test_call_status_states(self):
        self.answer()
        self.mode = 409
        self.approve()
        self.mode = "drop"
        self.approve(job="1024-c")
        self.assertEqual(self.states(), ["unknown", "not done", "done"])
        self.assertEqual(self.states(id="102-b"), ["not done"])
        self.assertEqual(self.states(id="102"), ["not done"])  # a job number alone, never 1024
        newest = self.reply(mcp_bridge.call_tool("read", {"action": "call_status"}))[0]
        self.assertRegex(newest.pop("at"), f"^{self.PACIFIC}$")
        self.assertEqual(newest, {"call": "scrum_job_action", "project": "vanguard", "job": "1024-c", "action": "approve", "state": "unknown"})
        self.assertIs(mcp_bridge.TOOLS["call_status"][4], mcp_bridge.RO)

    def test_call_status_after_restart(self):
        now = time.time()

        def left(**row):
            self.file.write_text(json.dumps([{"id": "gone", "t": now, "state": "running", **row}]))
        left(call="scrum_answer", project="vanguard", job="101-a", key="b")
        self.assertEqual(self.states(), ["unknown"])
        self.mode = 202
        self.assertFalse(self.answer()["isError"])  # a call a dead bridge left never blocks a new one
        for over, want in (({"sent": now}, "done"), ({"sent": None}, "unknown"),
                           ({"sent": now, "superseded": "f" * 16}, "unknown"), ({"sent": now, "dropped": True}, "unknown"),
                           ({"sent": now, "retired": True}, "unknown"), ({"sent": now, "scheduled": 4}, "unknown")):
            write_draft(self, **over)
            left(call="message_send", draft=DRAFT_ID)
            self.assertEqual((over, self.states(id=DRAFT_ID)), (over, [want]))
        left(call="message_send", draft=DRAFT_ID, later=True)  # it was scheduling, and the draft is scheduled
        self.assertEqual(self.states(id=DRAFT_ID), ["done"])
        left(call="message_send", draft="f" * 16)  # no draft file
        self.assertEqual(self.states(), ["unknown"])

    def test_call_status_no_record_not_done(self):
        none = "No record of that call on the Mac, so it was not done."
        self.assertEqual(self.states(), none)
        self.answer()
        self.assertEqual(self.states(id="999-z"), none)

    def test_call_status_unreadable_is_unknown(self):
        for bad in ("{broken", "{}", "[3]"):
            self.file.write_text(bad)
            said = self.states(id="101-a")
            self.assertTrue(said.startswith("unknown: "), said)
            self.assertNotIn("not done", said)

    def test_scheduled_send_is_never_called_sent(self):
        self.helper()
        d = self.draft()
        reply = {"status": "scheduled", "text": d["message"], "row_status": "pending", "id": 4, "send_at": "2027-01-04 9:30 am PST"}
        with unittest.mock.patch.object(mcp_bridge, "_send_queue", lambda *a, **k: reply):
            self.reply(self.send(d, send_at="2027-01-04 09:30"))
        out = self.reply(mcp_bridge.call_tool("read", {"action": "call_status"}))
        self.assertEqual((out[0]["state"], out[0]["note"]), ("done", "scheduled for later, not sent by this call"))
        write_draft(self, d["draft_id"], text=d["message"], sent=time.time(), scheduled=4)
        self.assertIn("scheduled as #4", self.error(self.send(d)))

    def test_failed_last_write_keeps_the_true_reply(self):
        """The answer went in; a receipt that then cannot be closed reads unknown and blocks nothing."""
        self.mode = "hang"
        out = []
        t = threading.Thread(target=lambda: out.append(self.answer()), daemon=True)
        t.start()
        end = time.monotonic() + HANG_SECONDS
        while not self.posts and time.monotonic() < end:
            time.sleep(0.02)
        self.mode = 202
        lock = self.tmp / "call-receipts.lock"
        lock.unlink()
        lock.mkdir()
        with unittest.mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            self.hang.set()
            t.join(HANG_SECONDS)
        self.assertFalse(out[0]["isError"], out)
        self.assertIn("call-receipts.json", err.getvalue())
        lock.rmdir()
        self.assertEqual(self.states(), ["unknown"])
        self.assertFalse(self.answer()["isError"])

    def test_phone_rules_name_call_status(self):
        newer = PHONE_RULES_FILE.read_text().split("\n## Newer than the 27\n", 1)[1].splitlines()
        bullet = next((ln for ln in newer if "`call_status`" in ln), "")
        for phrase in ("When a send or an answer comes back Bad Gateway or with no reply",
                       "run `call_status` with its draft id or job id before trying again",
                       "Try again only when it says not done"):
            self.assertIn(phrase, bullet)


if __name__ == "__main__":
    unittest.main()
