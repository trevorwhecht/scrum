"""mcp_bridge.py: the secret gate, the MCP handshake, and that tool calls reach serve.py's JSON API as the dashboard
buttons send them (localhost Host, JSON body, no Origin). A fake dashboard stands in for serve.py."""
import http.client, io, json, os, re, shutil, time, subprocess, sys, tempfile, threading, unittest, unittest.mock, urllib.error, urllib.request  # noqa: E401
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum"))
sys.path.insert(0, str(Path(__file__).resolve().parent))  # test_claude_map's make_home, under `-m unittest tests.x` too
import board  # noqa: E402
import mcp_bridge  # noqa: E402
from test_drafts import DRAFT, make_root, task_job  # noqa: E402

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


class FakeHelper:
    """Stands in for message_helper: draft writes a draft file, send marks it sent; every argv is kept."""

    def __init__(self, drafts):
        self.drafts, self.calls, self.made = drafts, [], 0
        self.reply = None  # a dict to answer instead, or an exception to raise
        self.on_draft = None

    def __call__(self, argv, **kw):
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
                      "text": f"Draft number {self.made}", "created": time.time()}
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


class FakeDashboard(BaseHTTPRequestHandler):
    seen = []
    hang = threading.Event()
    add_reply = None  # when set, the reply to a backlog add POST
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
        if self.path == "/api/projects":
            return self.send_json(200, FakeDashboard.projects)
        if self.path == "/api/machine":
            return self.send_json(200, MACHINE)
        if self.path in ("/p/alpha/board.json", "/p/beta/board.json"):
            return self.send_json(200, STATUS_BOARDS[self.path.split("/")[2]])
        if self.path == "/p/slow/board.json":
            FakeDashboard.hang.wait(10)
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
        if self.path.endswith("/jobs/102/approve"):
            return self.send_json(409, {"error": "job isn't waiting on you, or is already running"})
        if self.path.endswith("/backlog") and FakeDashboard.add_reply is not None:
            return self.send_json(200, FakeDashboard.add_reply)
        self.send_json(202, {"ok": True})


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
        FakeDashboard.seen.clear()
        mcp_bridge.WAITING_CACHE.update(at=None, line="")  # job 3134: the opening text's waiting line is cached
        for name in ("projects", "boards", "board_delay"):  # a test that changes one gets the default back
            self.addCleanup(setattr, FakeDashboard, name, getattr(FakeDashboard, name))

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
            with self.assertRaises(RuntimeError):
                mcp_bridge.call_tool("boom_x", {})
        self.assertEqual(mcp_bridge.inflight_count(), 0)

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
                self.assertEqual(r["content"][0]["text"], text)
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
                self.assertEqual((r["isError"], r["content"][0]["text"]), (is_error, str(answer)))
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
        self.assertEqual(sorted(props), ["color", "defect", "order", "size"])  # no file path from a chat
        self.assertEqual(sorted(tool["inputSchema"]["required"]), ["color", "defect", "order", "size"])
        self.assertEqual({k: v["type"] for k, v in props.items()},
                         {"order": "integer", "color": "string", "size": "string", "defect": "string"})
        self.assertEqual(tool["annotations"], {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False})
        self.assertIn("save_defect_photo saves", mcp_bridge.__doc__)
        line = next(ln for ln in (Path(mcp_bridge.__file__).resolve().parents[2] / "README.md").read_text().splitlines()
                    if "`scrum_waiting`" in ln)
        self.assertIn("`save_defect_photo` (saves", line)
        params = {"order": "560", "color": "heather grey", "size": "M", "defect": "hole"}
        cases = [(["/p/a.jpg", "/p/a-2.jpg"], "Saved: /p/a.jpg, /p/a-2.jpg", False),
                 (defect_photo.DefectPhotoError("no photo yet"), "Nothing was saved: no photo yet", True)]
        for answer, text, is_error in cases:
            with self.subTest(text), unittest.mock.patch.object(defect_photo, "save_defect_photo",
                                                                side_effect=[answer]) as save:
                r = self.call("act", {"action": "save_defect_photo", "params": {**params, "file": "/etc/passwd"}})
                self.assertEqual((r["isError"], r["content"][0]["text"]), (is_error, text))
                self.assertEqual(save.call_args, unittest.mock.call(560, "heather grey", "M", "hole"))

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
        return (result["isError"], result["content"][0]["text"]), sent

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
        with unittest.mock.patch.object(mcp_bridge, "project_names", return_value=["slow", "vanguard"]), \
                unittest.mock.patch.object(mcp_bridge, "BOARDS_WAIT", 1):
            out = json.loads(self.call("scrum_waiting")["content"][0]["text"])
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
        raw = edit("x1")
        self.assertLess(len(raw), 2000)
        self.assertNotIn("zebra", raw)
        self.assertEqual(json.loads(raw), {"edited": True, "id": "x1", "text": "new words", "points": 3})
        self.assertEqual(json.loads(edit("x2")), {"edited": True, "id": "x2", "text": "no estimate", "points": None})
        self.assertEqual(json.loads(edit("gone")), {"edited": True, "id": "gone"})

    def test_backlog_edit_forwards_by_id(self):
        FakeDashboard.seen.clear()
        self.assertFalse(self.call("scrum_backlog_edit", {"project": "vanguard", "id": "x1", "text": "new words"})["isError"])
        self.assertFalse(self.call("scrum_backlog_edit", {"project": "vanguard", "id": "x1", "text": "t", "points": 3})["isError"])
        self.assertEqual([x[3] for x in FakeDashboard.seen],
                         [{"op": "edit", "id": "x1", "text": "new words"}, {"op": "edit", "id": "x1", "text": "t", "points": 3}])
        r = self.call("scrum_backlog_edit", {"project": "vanguard", "id": "x1", "text": "t"})
        self.assertEqual(json.loads(r["content"][0]["text"]), {"ok": True})  # a reply that is not a list passes through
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
        return r["isError"], r["content"][0]["text"]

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
        rule = next(ln for ln in (Path(mcp_bridge.__file__).parent / "phone-chat-rules.md").read_text().splitlines()
                    if ln.startswith("18. "))
        for phrase in ("call take_note for each one as he says it", "never holding them for later",
                       "save true when he says save", "A later correction goes to take_note too",
                       "missing or failing", "never drop a detail"):
            self.assertIn(phrase, rule)
        # Job 3114: the note taker's queue replaced job 3083's hold-and-batch rule.
        for phrase in ("in your head", "about 10 notes", "1,800 characters"):
            self.assertNotIn(phrase, rule)

    def test_phone_rules_no_cannot_remove(self):
        text = (Path(mcp_bridge.__file__).parent / "phone-chat-rules.md").read_text()
        self.assertNotIn("cannot be removed", text)

    def test_phone_rules_notes_copy(self):
        """Job 3162: rule 58, under Who does what, says when a chat reads the GitHub copy of the notes."""
        text = (Path(mcp_bridge.__file__).parent / "phone-chat-rules.md").read_text()
        lines = text.splitlines()
        rule = next(l for l in lines if l.startswith("58. "))
        for phrase in ("claude-notes", "index.md", "ask the Mac first", "an hour old", "say you are reading the copy"):
            self.assertIn(phrase, rule)
        at = lines.index(rule)
        self.assertLess(lines.index("## Who does what"), at)
        self.assertLess(at, lines.index("## Act or ask"))
        self.assertLess(len(lines), 150)

    def test_add_and_backlog(self):
        self.assertFalse(self.call("scrum_add", {"project": "vanguard", "text": "csv export", "urgency": "next"})["isError"])
        self.assertEqual(FakeDashboard.seen[-1][3], {"op": "add", "text": "csv export (via phone chat)", "urgency": "next"})
        self.assertTrue(self.call("scrum_add", {"project": "vanguard", "text": "x", "urgency": "asap"})["isError"])
        items = json.loads(self.call("scrum_backlog", {"project": "vanguard"})["content"][0]["text"])
        self.assertEqual([i["text"] for i in items], ["a", "Vanguard dark mode toggle"])

    def test_add_lilguy_refuses_read(self):
        """Job 3014: a Gmail-reading lilguy task comes back as a tool error naming a Claude chat; a send-only one is sent."""
        r = self.call("scrum_add", {"project": "vanguard", "text": "read my unread Gmail and summarize it", "lane": "lilguy"})
        self.assertTrue(r["isError"])
        self.assertIn("Claude chat", r["content"][0]["text"])
        r = self.call("scrum_add", {"project": "vanguard", "text": "text Nick the order is ready", "lane": "lilguy"})
        self.assertFalse(r["isError"])

    def test_add_lilguy_lane(self):
        """Job 2976: lane=lilguy queues a Lilguy lane task (`Lane: task. `), started now unless an urgency is passed."""
        text = "text Nick that the order is ready"
        self.assertFalse(self.call("scrum_add", {"project": "vanguard", "text": text, "lane": "lilguy"})["isError"])
        self.assertEqual(FakeDashboard.seen[-1][3], {"op": "add", "text": f"Lane: task. {text}", "urgency": "now"})
        self.call("scrum_add", {"project": "vanguard", "text": text, "lane": "lilguy", "urgency": "later"})
        self.assertEqual(FakeDashboard.seen[-1][3], {"op": "add", "text": f"Lane: task. {text}", "urgency": "later"})
        for args in ({"lane": "scrum"}, {}):
            self.call("scrum_add", {"project": "vanguard", "text": text, **args})
            self.assertEqual(FakeDashboard.seen[-1][3], {"op": "add", "text": f"{text} (via phone chat)", "urgency": "later"})
        posts = len([s for s in FakeDashboard.seen if s[0] == "POST"])
        out = json.loads(self.call("scrum_add", {"project": "vanguard", "text": "add a dark mode toggle", "lane": "lilguy"})
                         ["content"][0]["text"])
        self.assertEqual((out["added"], out["matches"][0]["id"]), (False, "x1"))
        self.assertEqual(len([s for s in FakeDashboard.seen if s[0] == "POST"]), posts)
        self.call("scrum_add", {"project": "vanguard", "text": "add a dark mode toggle", "lane": "lilguy", "force": True})
        self.assertEqual(FakeDashboard.seen[-1][3], {"op": "add", "text": "Lane: task. add a dark mode toggle", "urgency": "now"})
        tools = by_action(self.post({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})[1]["result"]["tools"])
        self.assertEqual(tools["scrum_add"]["inputSchema"]["properties"]["lane"]["enum"], ["lilguy", "scrum"])
        self.assertIn('Trevor says "task"', tools["scrum_add"]["description"])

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
                         "Lane: simple \u2014 knowledge save. A. Also: add a line to docs/b.md saying B")

    def test_note_merge_respects_urgency(self):
        """Job 3126: a note edit merged into the open note line still starts it (now) or moves it to the top (next)."""
        item = {"id": "n7", "text": "Lane: simple \u2014 knowledge save. A."}
        posts = lambda: [s[3] for s in FakeDashboard.seen if s[0] == "POST"]
        listing = [{"text": "x", "done": True, "id": "d1"}, {"text": "y", "done": False, "id": "o1"},
                   {"text": item["text"], "done": False, "id": "n7"}]
        args = {"project": "vanguard", "lane": "lilguy", "text": "add a line to docs/b.md saying B"}
        merged = "Lane: simple \u2014 knowledge save. A. Also: add a line to docs/b.md saying B"
        real = mcp_bridge.call_dashboard

        def fake(method, path, body=None):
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
            try:
                out = json.loads(self.call("scrum_add", {**args, "urgency": "now"})["content"][0]["text"])
            finally:
                FakeDashboard.add_reply = None
            self.assertFalse(out["started"])
            self.assertEqual(out["merged"], "into the open note job, queued, not started yet")
            self.assertIn("Queued, not started", out["say"])
            start = len(posts())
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

        def fake(method, path, body=None):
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
        """Job 3064: a lilguy repo note edit is queued as a docs-only scrum job, keeping urgency, dupe check and the read refusal."""
        text = "add a line to skills/trevskills-scrum/phone-chat-rules.md saying X"
        out = json.loads(self.call("scrum_add", {"project": "vanguard", "text": text, "lane": "lilguy"})["content"][0]["text"])
        self.assertEqual(FakeDashboard.seen[-1][3], {"op": "add", "text": f"Lane: simple \u2014 knowledge save. {text}", "urgency": "now"})
        self.assertEqual(out["routed"], "docs-only scrum job")
        posts = len([s for s in FakeDashboard.seen if s[0] == "POST"])
        dupe = json.loads(self.call("scrum_add", {"project": "vanguard", "text": "add a dark mode toggle to the README", "lane": "lilguy"})
                          ["content"][0]["text"])
        self.assertFalse(dupe["added"])
        self.assertEqual(len([s for s in FakeDashboard.seen if s[0] == "POST"]), posts)
        r = self.call("scrum_add", {"project": "vanguard", "text": "read my unread Gmail and save a summary to notes.md", "lane": "lilguy"})
        self.assertTrue(r["isError"])

    def test_add_lilguy_home_note_not_routed(self):
        for text, extra in (("add a line to ~/Developer/home/CLAUDE.md saying X", {}),
                            ("save a note to memory about the docs", {}),
                            ("update the skill file in the home repo", {}),
                            ("update me when it is done", {}),
                            ("run the Spotify skill and save this playlist", {}),
                            ("add a line to notes.md saying X", {"for_later": True})):
            out = json.loads(self.call("scrum_add", {"project": "vanguard", "text": text, "lane": "lilguy", **extra})["content"][0]["text"])
            self.assertNotIn("routed", out, text)
            self.assertTrue(FakeDashboard.seen[-1][3]["text"].startswith("Lane: task. "), text)
        self.assertFalse(mcp_bridge.repo_note_edit("text Nick the docs are ready"))
        self.assertTrue(mcp_bridge.repo_note_edit("Run it. Then write the rules file entry"))

    def test_phone_rules_note_routing(self):
        rules = (Path(mcp_bridge.__file__).resolve().parent / "phone-chat-rules.md").read_text()
        self.assertEqual(rules.count("routes it to a docs-only scrum job"), 1)
        self.assertEqual(rules.count("sent to the Lilguy lane is routed to a docs-only scrum job"), 1)
        tools = by_action(self.post({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})[1]["result"]["tools"])
        self.assertIn("routed for him to a docs-only scrum job", tools["scrum_add"]["description"])

    def add_with_reply(self, reply, **args):
        FakeDashboard.add_reply = reply
        try:
            r = self.call("scrum_add", {"project": "vanguard", "text": "brand new zebra task", **args})
        finally:
            FakeDashboard.add_reply = None
        self.assertFalse(r["isError"])
        return r["content"][0]["text"]

    def test_add_returns_only_new_item(self):
        items = [{"id": "i1", "text": "first old SECRET1"}, {"id": "i2", "text": "second old SECRET2"},
                 {"id": "i3", "text": "brand new zebra task"}]
        raw = self.add_with_reply(items)
        self.assertEqual(json.loads(raw), {"added": True, "id": "i3", "text": "brand new zebra task", "started": False,
                                           "say": "On the backlog, not started."})
        self.assertNotIn("SECRET", raw)

    def test_add_next_returns_first_item(self):
        items = [{"id": "i1", "text": "brand new zebra task"}, {"id": "i2", "text": "old SECRET2"}]
        raw = self.add_with_reply(items, urgency="next")
        self.assertEqual(json.loads(raw), {"added": True, "id": "i1", "text": "brand new zebra task", "started": False,
                                           "say": "On the backlog, not started."})

    def test_add_now_reports_started(self):
        raw = self.add_with_reply({"id": "3060", "feature": "do the zebra thing"}, urgency="now")
        self.assertEqual(json.loads(raw), {"added": True, "id": "3060", "text": "do the zebra thing", "started": True,
                                           "say": "Started."})

    def test_add_now_held_reports_held_not_started(self):
        """Job 3100: a start serve.py queued answers held and the words to say, never started."""
        raw = self.add_with_reply({"id": "3060", "feature": "x", "held": "hard_stop: owa at 98%"}, urgency="now")
        self.assertEqual(json.loads(raw), {"added": True, "id": "3060", "text": "x", "started": False,
                                           "held": "hard_stop: owa at 98%",
                                           "say": "Queued, not started: held by hard_stop: owa at 98%."})
        raw = self.add_with_reply({"id": "3061", "feature": "y", "held": "queued, not started"}, urgency="now")
        self.assertEqual(json.loads(raw), {"added": True, "id": "3061", "text": "y", "started": False,
                                           "held": "queued, not started", "say": "Queued, not started."})
        raw = self.add_with_reply({"id": "3062", "feature": "z", "held": "Hard stop until 9:00 PM."}, urgency="now")
        self.assertEqual(json.loads(raw)["say"], "Queued, not started: held by Hard stop until 9:00 PM.")

    def test_add_now_passes_main_only_note(self):
        """Job 3106: the dashboard's main-only note reaches the chat."""
        note = "Main Mac only: task jobs run only here. It starts when this Mac has room."
        raw = self.add_with_reply({"id": "3070", "feature": "x", "held": "hot_mac", "note": note}, urgency="now")
        self.assertEqual(json.loads(raw).get("note"), note)

    def test_add_unknown_reply_shape(self):
        for reply in (None, [], {"weird": "SECRET"}):
            raw = self.add_with_reply(reply)
            self.assertEqual(json.loads(raw), {"added": True, "started": False})
        self.assertEqual(json.loads(self.add_with_reply({"queued": True, "id": "q9"})),
                         {"added": True, "id": "q9", "started": False, "say": "On the backlog, not started."})

    def test_phone_rules_drop_whole_backlog_gap(self):
        rules = (Path(mcp_bridge.__file__).resolve().parent / "phone-chat-rules.md").read_text()
        self.assertNotIn("scrum_add returns the whole backlog", rules)
        self.assertNotIn("cannot be removed from here", rules)
        self.assertIn("scrum_job_action abort removes a parked or paused job", rules)

    def test_add_for_later_marks_text(self):
        """Job 2987: for_later=true with lane=lilguy writes the `{for-later}` marker after the Lane prefix."""
        r = self.call("scrum_add", {"project": "vanguard", "text": "draft a New Year note to Nick", "lane": "lilguy", "for_later": True})
        self.assertFalse(r["isError"])
        self.assertEqual(FakeDashboard.seen[-1][3], {"op": "add", "text": "Lane: task. {for-later} draft a New Year note to Nick",
                                                      "urgency": "now"})
        tools = by_action(self.post({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})[1]["result"]["tools"])
        self.assertEqual(tools["scrum_add"]["inputSchema"]["properties"]["for_later"]["type"], "boolean")

    def test_add_without_for_later_has_no_marker(self):
        for extra in ({}, {"for_later": False}):
            self.call("scrum_add", {"project": "vanguard", "text": "draft a New Year note to Nick", "lane": "lilguy", **extra})
            self.assertEqual(FakeDashboard.seen[-1][3]["text"], "Lane: task. draft a New Year note to Nick")

    def test_add_for_later_needs_lilguy_lane(self):
        posts = lambda: len([s for s in FakeDashboard.seen if s[0] == "POST"])
        before = posts()
        for args in ({}, {"lane": "scrum"}):
            r = self.call("scrum_add", {"project": "vanguard", "text": "draft a note", "for_later": True, **args})
            self.assertTrue(r["isError"])
            self.assertIn("for_later needs lane=lilguy", r["content"][0]["text"])
        self.assertEqual(posts(), before)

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
        self.assertEqual(body, {"op": "add", "text": "Lane: task. text Nick the order is ready", "urgency": "now",
                                "approved_by_trevor": APPROVAL})
        self.call("scrum_add", {"project": "vanguard", "text": "csv export", "urgency": "now", "approved_by_trevor": None})
        self.assertEqual(FakeDashboard.seen[-1][3], {"op": "add", "text": "csv export (via phone chat)", "urgency": "now"})

    def test_scrum_add_approval_needs_now(self):
        posts = lambda: len([s for s in FakeDashboard.seen if s[0] == "POST"])
        before = posts()
        write_draft(self)
        for args in ({"urgency": "later"}, {"urgency": "next"}, {"lane": "scrum"}, {"lane": "lilguy", "urgency": "later"}):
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
        self.assertEqual(FakeDashboard.seen[-1][3], {"op": "add", "text": "Lane: task. text Nick", "urgency": "now",
                                                      "approved_by_trevor": APPROVAL})

    def add_approved(self, approval):
        return self.call("scrum_add", {"project": "vanguard", "text": "text Nick", "urgency": "now",
                                       "approved_by_trevor": approval})

    def test_chat_written_message_refused(self):
        posts = lambda: len([s for s in FakeDashboard.seen if s[0] == "POST"])
        before = posts()
        drafts = write_draft(self)
        write_draft(self, "1111111111111111", sent=time.time())
        write_draft(self, "2222222222222222", created=time.time() - 3700)
        (drafts / "3333333333333333.json").write_text("{not json")
        cases = {"chat wrote the words": {**APPROVAL, "message": "Hey Nick, come grab your order."},
                 "old shape": {"recipient": "Nick Poma", "message": "Your order is ready for pickup."},
                 "path as id": {**APPROVAL, "draft_id": str(drafts / DRAFT_ID)},
                 "upper case id": {**APPROVAL, "draft_id": DRAFT_ID.upper()},
                 "no such draft": {**APPROVAL, "draft_id": "4444444444444444"},
                 "sent": {**APPROVAL, "draft_id": "1111111111111111"},
                 "expired": {**APPROVAL, "draft_id": "2222222222222222"},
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
        posts = len([s for s in FakeDashboard.seen if s[0] == "POST"])
        for lane in ("fast", "task", "", 3):
            with self.subTest(lane=lane):
                self.assertTrue(self.call("scrum_add", {"project": "vanguard", "text": "x y", "lane": lane})["isError"])
        self.assertEqual(len([s for s in FakeDashboard.seen if s[0] == "POST"]), posts)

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

        def fake(method, path, body=None):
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

    def test_add_refuses_duplicates_unless_forced(self):
        out = json.loads(self.call("scrum_add", {"project": "vanguard", "text": "add a dark mode toggle"})["content"][0]["text"])
        self.assertFalse(out["added"])
        self.assertEqual(out["matches"][0]["id"], "x1")
        self.assertFalse(any(s[0] == "POST" for s in FakeDashboard.seen))
        out = json.loads(self.call("scrum_add", {"project": "vanguard", "text": "Fix the vanguard LOGIN"})["content"][0]["text"])
        self.assertEqual(out["matches"][0]["id"], "101")  # an open job, not only the backlog
        self.call("scrum_add", {"project": "vanguard", "text": "add a dark mode toggle", "force": True})
        self.assertEqual(FakeDashboard.seen[-1][0], "POST")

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
                      unittest.mock.patch.object(mcp_bridge.subprocess, "run", fake),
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
                "message": draft["message"], **over}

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
        for over, word in (({"sent": time.time()}, "sent"), ({"sent": None, "created": time.time() - 3700}, "expired")):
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

    def test_message_send_needs_read_or_right_away(self):
        fake = self.helper()
        self.job_draft(fake)  # the connector never showed it
        args = {"draft_id": "abcdefabcdefabcd", "person": "Nick Poma", "channel": "text",
                "message": "Your order is ready for pickup."}
        for words in (None, "", "send it", "yes"):
            with self.subTest(words=words):
                said = self.refused("message_send", {**args, **({"send_right_away": words} if words is not None else {})})
                self.assertIn("message_draft", said)
        self.assertEqual(fake.calls, [])
        with unittest.mock.patch("sys.stderr", new_callable=io.StringIO) as log:
            out = self.ok("message_send", {**args, "send_right_away": "Just SEND it to him"})
        self.assertIn("Just SEND it to him", log.getvalue())
        self.assertEqual(out["message"], "Your order is ready for pickup.")
        other = self.new_draft()
        path = fake.drafts / f"{other['draft_id']}.json"
        path.write_text(json.dumps({**json.loads(path.read_text()), "text": "Changed after he heard it"}))
        self.assertIn("message_draft", self.refused("message_send", self.send_args(other, message="Changed after he heard it")))
        self.ok("message_send", self.send_args(self.new_draft(), send_right_away="send it right away"))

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
        """Job 3100: the in queue and ready orders sit straight after the know-this part, the tool hints and the other
        open orders after them; the phone rules note still ends with the whole block."""
        import open_order
        cache = Path(tempfile.mkdtemp(dir=self.tmp.name)) / "digest.json"
        cache.write_text(json.dumps({"at": time.time(), "ok": True, "orders": [
            {"id": 12, "stateId": 3, "stateName": "In production", "nickname": "Necessity", "firstName": "Jane",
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
        know = init.split("\n\n", 1)[0]
        printing = init[len(know) + 2:].split("\n\n", 1)[0]
        self.assertRegex(printing, r"^Open orders, read at .*\n#12 \"Necessity\" Jane Doe: In production, no due date, 50 pieces$")
        self.assertTrue(init.endswith('\n\nAlso open (in review, quoted or picked up):\n#13 "Banner" Bo Ray: 8 pieces'), init[-200:])
        self.assertLess(init.index(printing), init.index("This connector has three tools"))
        self.assertLess(init.index("This connector has three tools"), init.index("Also open (in review"))

    def init_text(self, orders=None, waiting=False, **data):
        """The initialize instructions with the "Open orders" cache holding `orders` and `data`; neither: no cache file.
        The "Waiting on you" line (job 3134) is left out unless `waiting`."""
        if not waiting:
            mcp_bridge.WAITING_CACHE.update(at=time.monotonic(), line="")
        env = {"SCRUM_ORDERS_DIGEST_CACHE": ""}
        if orders is not None or data:
            cache = Path(tempfile.mkdtemp(dir=self.tmp.name)) / "digest.json"
            cache.write_text(json.dumps({"at": time.time(), "ok": True, "orders": orders or [], **data}))
            env["SCRUM_ORDERS_DIGEST_CACHE"] = str(cache)
        with unittest.mock.patch.dict(os.environ, env):
            return mcp_bridge.rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})["result"]["instructions"]

    def test_opening_text_know_this_part(self):
        """Job 3100: the instructions open with what every new chat must know, in order, before any order or tool hint;
        a missing cache, an empty list and a failed read still say so straight after it."""
        init = self.init_text(waiting=True)  # no cache file
        self.assertTrue(init.startswith("Know this already"), init[:80])
        know = init.split("\n\n", 1)[0]
        self.assertLessEqual(len(know), 1800)
        opened = init.index("Open orders")
        waiting = init[len(know) + 2:opened - 2]  # job 3134: its own paragraph between the know-this part and the orders
        self.assertEqual(waiting, "Waiting on you: 2 (vanguard Vanguard login, owner/repo Vanguard login)")
        self.assertEqual(opened, len(know) + 2 + len(waiting) + 2)
        for phrase in ("Message Helper", "print notes", "sonos_next", "OWA"):
            self.assertLess(init.index(phrase), 1800, phrase)
            self.assertLess(init.index(phrase), opened, phrase)
        at = [know.index(p) for p in ("read aloud", "line to Scrum", "Message Helper", "connector's reply", '"print notes"',
                                      "three parts", "sonos_next", 'scrum_map note "phone rules"')]
        self.assertEqual(at, sorted(at))
        for phrase in ("sonos_play", "sonos_pause", "sonos_resume", "sonos_volume", "room OWA is the shop group",
                       "never the separate Sonos app", "never name an employee", "one save"):
            self.assertIn(phrase, know)
        self.assertTrue(know.endswith("A scrum task is never a little guy, and only fast is called quick."), know[-120:])
        self.assertEqual(init.count("Scrum words ("), 1)  # job 3084's lane glossary, once, before the cut
        self.assertTrue(init[opened:].startswith("Open orders: not loaded yet. Say so"), init[opened:opened + 80])
        empty = self.init_text([])
        self.assertRegex(empty[len(know) + 2:], r"^Open orders, read at [^\n]*\(Pacific\)\nNo open orders\. ")
        failed = self.init_text(ok=False, error="boom")
        self.assertRegex(failed[len(know) + 2:], r"^Open orders, read at [^\n]*\nopen orders could not be read at .*: boom\n")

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
                reply = {"items": [{"id": "n1", "text": "brand new zebra task (via phone chat)"}], "replaced": replied}
                raw = self.add_with_reply(reply, text="brand new zebra task", replaces=ref)
                out = json.loads(raw)
                self.assertEqual((out["id"], out["replaced"]), ("n1", "3134-old-zebra"))
                self.assertIn(say, out["say"])
                self.assertEqual(FakeDashboard.seen[-1][3], {"op": "add", "text": "brand new zebra task (via phone chat)",
                                                              "urgency": "later", "replaces": "3134-old-zebra"})
        raw = self.add_with_reply({"id": "5", "feature": "x", "replaced": old}, urgency="now", replaces="3134")  # a started job
        self.assertEqual(json.loads(raw)["say"], "Started. Old job 3134-old-zebra is paused and replaced by 5.")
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
        self.assertEqual(posts[1]["text"], mcp_bridge.KNOWLEDGE_SAVE + " earlier Also: add a rule to CLAUDE.md about tabs")
        self.assertNotIn("replaces", posts[1])
        self.assertIn("merged", merged["content"][0]["text"])
        tools = by_action(self.post({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})[1]["result"]["tools"])
        self.assertEqual(tools["scrum_add"]["inputSchema"]["properties"]["replaces"]["type"], "string")

    def waiting_boards(self, n, project="vanguard"):
        return {"jobs": [{"id": f"{i}-w", "title": f"Waiting job number {i} " + "long " * 12, "stage": "needs-human"} for i in range(n)]}

    def test_opening_text_waiting_line(self):
        """Job 3134: one paragraph straight after the know-this part, the count of needs-human jobs that are not paused
        (the scrum_waiting collector), whole entries cut to 300 characters ending `+<k> more`, inside OPENING_KEEP."""
        FakeDashboard.boards = {"vanguard": {"jobs": [
            {"id": "1", "title": "Short one", "stage": "needs-human"},
            {"id": "2", "title": "Held by a replace", "stage": "needs-human", "paused": True},
            {"id": "3", "title": "Building", "stage": "build"}]},
            "owner%2Frepo": {"jobs": [{"id": "4", "title": "Title   with\n\nspaces " + "x" * 80, "stage": "needs-human"}]}}
        init = self.init_text(waiting=True)
        know = init.split("\n\n", 1)[0]
        line = init[len(know) + 2:].split("\n\n", 1)[0]
        self.assertEqual(line, "Waiting on you: 2 (vanguard Short one, owner/repo Title with spaces " + "x" * 21 + "\u2026)")
        out = json.loads(self.call("scrum_waiting")["content"][0]["text"])
        self.assertEqual(sorted(j["id"] for j in out), ["1", "4"])  # the same collector: the paused job is in neither
        # many jobs: whole entries dropped, the count stays whole, at most 300 characters
        FakeDashboard.boards = {"vanguard": self.waiting_boards(30), "owner%2Frepo": self.waiting_boards(5)}
        mcp_bridge.WAITING_CACHE.update(at=None, line="")
        line = self.init_text(waiting=True).split("\n\n", 2)[1]
        self.assertTrue(line.startswith("Waiting on you: 35 (vanguard Waiting job number 0 "), line)
        self.assertRegex(line, r", \+\d+ more\)$")
        self.assertLessEqual(len(line), 300)
        kept = line.count("Waiting job number")
        self.assertEqual(int(re.search(r"\+(\d+) more", line)[1]), 35 - kept)
        # the orders are cut so know-this, the line and the orders end by OPENING_KEEP
        big = ["Open orders, read at now", *[f"#{i} \"Name\" Jane Doe: In production, due Dec 30, 100 pieces" + "x" * 150 for i in range(40)]]
        mcp_bridge.WAITING_CACHE.update(at=None, line="")
        with unittest.mock.patch.object(mcp_bridge, "orders_parts", return_value=(big[0], big[1:], [])):
            init = self.init_text(waiting=True)
        know, line, orders = init.split("\n\n", 3)[:3]
        self.assertLessEqual(len(know) + 2 + len(line) + 2 + len(orders), 3500)
        self.assertTrue(orders.endswith(mcp_bridge.MORE_ORDERS), orders[-80:])
        self.assertGreater(len(orders.splitlines()), 5)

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
            self.assertTrue(self.init_text(waiting=True).startswith("Know this already"))
            self.assertNotIn("Waiting on you", self.init_text(waiting=True))
        # a board that hangs: the answer comes in time, from the other, and says so
        FakeDashboard.hang.clear()
        self.addCleanup(FakeDashboard.hang.set)
        FakeDashboard.projects = [{"name": "slow"}, {"name": "vanguard"}]
        FakeDashboard.boards = {"vanguard": self.waiting_boards(1)}
        mcp_bridge.WAITING_CACHE.update(at=None, line="")
        with unittest.mock.patch.object(mcp_bridge, "WAITING_WAIT", 0.5):
            started = time.monotonic()
            line = self.init_text(waiting=True).split("\n\n", 2)[1]
        self.assertLess(time.monotonic() - started, 3)
        self.assertTrue(line.startswith("Waiting on you: 1 (vanguard Waiting job number 0"), line)
        self.assertTrue(line.endswith("some boards unread"), line)
        # the whole read is bounded, even for a dashboard that hangs on the project list
        mcp_bridge.WAITING_CACHE.update(at=None, line="")
        with unittest.mock.patch.object(mcp_bridge, "WAITING_WAIT", 0.3), \
                unittest.mock.patch.object(mcp_bridge, "project_names", side_effect=lambda: FakeDashboard.hang.wait(5) and []):
            started = time.monotonic()
            self.assertNotIn("Waiting on you", self.init_text(waiting=True))
        self.assertLess(time.monotonic() - started, 3)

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
                self.assertEqual((out["routed"], out["started"], out["say"]), ("Message Helper task in messageManager", True, "Started."))
                posts = [x for x in FakeDashboard.seen if x[0] == "POST"]
                self.assertEqual([(x[1], x[3]) for x in posts],
                                 [("/api/p/messageManager/backlog", {"op": "add", "text": f"Lane: task. {text}", "urgency": "now"})])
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
        self.assertEqual(FakeDashboard.seen[-1][3], {"op": "add", "text": "Lane: task. text Nick Poma hi", "urgency": "now", "replaces": "9"})

    def test_add_send_only_not_routed(self):
        """Job 3134: an explicit lane, a repo path, a change or behaviour request, a missing messageManager, a replace on
        another project and "Email signature is wrong on quotes" file as they did."""
        FakeDashboard.projects = [{"name": "vanguard"}, {"name": "messageManager"}]
        cases = [("lane scrum", {"lane": "scrum"}, "text Nick hi"), ("lane lilguy", {"lane": "lilguy"}, "text Nick hi"),
                 ("path", {}, "text Nick about skills/trevskills-scrum/board.py"), ("file", {}, "text Nick the notes.md file"),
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
                if r["isError"]:
                    self.assertEqual(posts, [])
                    continue
                self.assertEqual(posts[-1][1], "/api/p/vanguard/backlog")
                self.assertNotIn("routed", json.loads(r["content"][0]["text"]))
                self.assertEqual(posts[-1][3]["text"], f"Lane: task. {text}" if extra.get("lane") == "lilguy" else f"{text} (via phone chat)")
        FakeDashboard.projects = [{"name": "vanguard"}]  # messageManager is not a project here
        FakeDashboard.seen.clear()
        self.add_with_reply({"id": "7", "feature": "x"}, text="text Nick Poma hi")
        self.assertEqual(FakeDashboard.seen[-1][1:2] + (FakeDashboard.seen[-1][3]["text"],),
                         ("/api/p/vanguard/backlog", "text Nick Poma hi (via phone chat)"))

    def test_opening_text_survives_a_broken_digest(self):
        """Job 3100: when the digest code itself fails, the chat still starts, saying so straight after the know-this part."""
        import open_order
        with unittest.mock.patch.object(open_order, "orders_digest_parts", side_effect=RuntimeError("bad cache")):
            init = self.init_text()
        know = init.split("\n\n", 1)[0]
        self.assertTrue(init[len(know) + 2:].startswith(
            "Open orders: could not be loaded (RuntimeError). Say so; never guess at an order.\n\nThis connector has three tools"),
            init[len(know):len(know) + 200])

    def test_opening_text_keeps_printing_orders_under_the_cut(self):
        """Job 3100: the know-this part and the in queue and ready orders end by character 3,500; Garments and Prints
        lines go first from the latest due order, then whole orders, named by one line. The phone rules note is uncut."""
        import open_order
        self.assertEqual(mcp_bridge.OPENING_KEEP, 3500)

        def order(n):
            return {"id": 600 + n, "stateId": 3, "stateName": "Order In Queue", "nickname": f"Run {n}", "firstName": "Ann",
                    "lastName": "Lee", "company": None, "due": f"{('Jan', 'Feb', 'Mar')[n // 28]} {n % 28 + 1}, 2027",
                    "totalQty": 50, "items": [{"style": "Gildan 5000", "color": c, "qty": 10}
                                              for c in ("Black", "White", "Navy", "Red", "Sand")],
                    "prints": [{"location": "front", "colorCount": 2, "inkType": "plastisol"}]}
        init = self.init_text([order(n) for n in range(1, 13)])
        cut = init.index("\n\nThis connector has three tools")
        self.assertLessEqual(cut, 3500)
        for n in range(1, 13):
            self.assertLess(init.index(f"#{600 + n} "), cut, n)
        self.assertIn('#601 "Run 1" Ann Lee: Order In Queue, due Jan 2, 2027, 50 pieces\n  Garments: 10 Gildan 5000 Black;', init)
        self.assertIn('#612 "Run 12" Ann Lee: Order In Queue, due Jan 13, 2027, 50 pieces\n\nThis connector', init)
        self.assertNotIn("more orders", init)
        self.assertNotIn("Also open", init)  # no other open order: no label line and no empty part after the hints
        self.assertTrue(init.endswith('the full rule is scrum_map note "what lives where".\n\n' + mcp_bridge.action_index()), init[-80:])
        many = self.init_text([order(n) for n in range(1, 81)])
        cut = many.index("\n\nThis connector has three tools")
        self.assertLessEqual(cut, 3500)
        self.assertEqual(many.index("\nmore orders: read scrum_map note phone rules\n\n") + 45, cut)
        self.assertLess(many.index("#601 "), cut)
        self.assertNotIn("#680 ", many)
        cache = Path(tempfile.mkdtemp(dir=self.tmp.name)) / "digest.json"
        cache.write_text(json.dumps({"at": time.time(), "ok": True, "orders": [order(n) for n in range(1, 81)]}))
        with unittest.mock.patch.dict(os.environ, {"SCRUM_ORDERS_DIGEST_CACHE": str(cache)}):
            note = self.call("scrum_map", {"note": "phone rules"})["content"][0]["text"]
            self.assertTrue(note.endswith(open_order.orders_digest_text()))
        self.assertIn('#680 "Run 80" Ann Lee: Order In Queue, due Mar 25, 2027, 50 pieces\n  Garments: 10 Gildan 5000 Black;', note)
        self.assertNotIn("more orders", note)

    def test_phone_rules_read_aloud_and_right_away(self):
        """Job 3130: the chat drafts with message_draft, reads the words aloud, and only then sends."""
        here = Path(mcp_bridge.__file__).resolve().parent
        rules = (here / "phone-chat-rules.md").read_text()
        rule = {l.split(". ")[0]: l for l in rules.splitlines() if re.match(r"\d+\. ", l)}
        for phrase in ("never write the wording", "message_draft", "with the draft id",
                       "check it against everything he said about that message", "how he wants the person to feel",
                       "redraft what is missing", "Read the exact words aloud and get his yes after that",
                       "a summary or text on a screen does not count", "changed words are read again",
                       "right away", "then tell him what went out", "is not right away",
                       "Texts and emails to Trevor himself stay allowed"):
            self.assertIn(phrase, rule["10"], phrase)
        self.assertIn("unless he said to send that one right away (rule 10)", rule["25"])
        self.assertIn("draft he heard and said yes to", rule["27"])
        self.assertIn("message_send", rule["48"])
        self.assertIn("a message draft or send (rule 10)", rule["7"])
        self.assertNotIn("Message Helper job", rules)
        self.assertNotIn("(a text to a customer)", rules)
        self.assertIn("with the words he said yes to", rule["31"])
        handoff = (here / "phone-chat-handoff.md").read_text()
        for text in (handoff, mcp_bridge.__doc__):
            self.assertIn("message_draft", text)
            self.assertIn("message_send", text)
            self.assertNotIn("Message Helper job", text)
            self.assertNotIn("a scrum job that writes it", text)
        self.assertIn("draft_id, person, channel, message", mcp_bridge.__doc__)
        self.assertIn("goes through Message Helper", mcp_bridge.tool_list()[1]["description"])
        readme = (Path(__file__).resolve().parents[1] / "README.md").read_text()
        line = next(l for l in readme.splitlines() if "Add custom connector" in l)
        for phrase in ("`message_draft`", "`message_send`", "`{draft_id, person, channel, message}`", "--to <person>"):
            self.assertIn(phrase, line)
        self.assertNotIn("{recipient, message}", line)

    def test_phone_rules_note_and_instruction_lines(self):
        import open_order
        rules = (Path(mcp_bridge.__file__).resolve().parent / "phone-chat-rules.md").read_text()
        self.assertLess(len(rules.splitlines()), 150)
        for name in ("phone rules", "Phone Rules", "phone-chat-rules"):  # no structure map is needed to serve it
            with unittest.mock.patch.dict(sys.modules, {"claude_map": None}):
                self.assertEqual(self.call("scrum_map", {"note": name})["content"][0]["text"],
                                 rules + "\n\n" + open_order.orders_digest_text())
        init = self.post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})[1]["result"]["instructions"]
        for phrase in ('scrum_map note "phone rules"', "at most one question", "queued, blocked or done",
                       "never lane=lilguy", "need his spoken yes", "his corrections go into that file"):
            self.assertIn(phrase, init)
        for phrase in ("never loosened", "Sends, buys, merges", "under 100 words", "Message Helper", "UTC",
                       "A new correction goes in here"):
            self.assertIn(phrase, rules)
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
        code = ("import http.server, json, runpy, sys\n"
                "http.server.ThreadingHTTPServer.serve_forever = lambda self: None\n"
                f"sys.argv = ['mcp_bridge.py', '--port', '0']; sys.path.insert(0, {str(skill)!r})  # as a script run\n"
                f"g = runpy.run_path({str(skill / 'mcp_bridge.py')!r}, run_name='__main__')\n"
                "print(json.dumps(g['call_tool']('notes_search', {'query': 'the a'})))\n")
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120,
                           env={**os.environ, "HOME": self.tmp.name, "SCRUM_REGISTRY": str(Path(self.tmp.name) / "none.json")})
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(out, {"content": [{"type": "text", "text": "query needs at least one real word"}], "isError": True})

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

    def test_scrum_messages_runs_recent_activity_read_only(self):
        calls = []

        class R:
            returncode, stdout, stderr = 0, '{"people": []}', ""
        orig, orig_uv = mcp_bridge.subprocess.run, mcp_bridge._find_uv
        mcp_bridge.subprocess.run = lambda argv, **kw: calls.append((argv, kw)) or R()
        mcp_bridge._find_uv = lambda: "/x/uv"
        try:
            r = self.call("scrum_messages", {})
            self.assertFalse(r["isError"])
            self.assertEqual(r["content"][0]["text"], '{"people": []}')
            argv, kw = calls[-1]
            self.assertEqual(argv[0], "/x/uv")
            self.assertIn("message_manager.core.recent_activity", argv)
            self.assertEqual(argv[-2:], ["--days", "7"])
            self.assertEqual(kw["cwd"], mcp_bridge.CONTACTS_DIR)
            self.call("scrum_messages", {"days": 2})
            self.assertEqual(calls[-1][0][-2:], ["--days", "2"])
            self.call("scrum_messages", {"days": "3"})  # digits as text: params carries no types (job 3144)
            self.assertEqual(calls[-1][0][-2:], ["--days", "3"])
            for bad in (0, 31, "31", "-1", "three", True, 1.5):
                self.assertTrue(self.call("scrum_messages", {"days": bad})["isError"])
            self.assertEqual(len(calls), 3)
            R.returncode, R.stdout = 1, '{"error": "denied"}'
            self.assertIn("denied", self.call("scrum_messages", {})["content"][0]["text"])
        finally:
            mcp_bridge.subprocess.run = orig
            mcp_bridge._find_uv = orig_uv
        tool = next(t for t in mcp_bridge.tool_list() if t["name"] == mcp_bridge.group_of("scrum_messages"))
        self.assertEqual(tool["name"], "read")
        self.assertTrue(tool["annotations"]["readOnlyHint"])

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
            self.assertEqual(r["content"][0]["text"], "got hi False")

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
        rows = [{"t": 1000, "gates": []}, {"t": 1100, "gates": ["cpu_busy"], "guard": "x"},
                {"t": 1160, "gates": ["cpu_busy"], "guard": "y"},
                {"t": 1400, "gates": ["cpu_busy"], "guard": "CPU busy 92% (> 90%)", "u5h": 61, "u7d": 22}]
        pulse.write_text("\n".join(json.dumps(r) for r in rows) + "\nnot json\n")
        self.env(SCRUM_PULSE=str(pulse), SCRUM_REGISTRY=str(Path(self.tmp.name) / "p.json"))
        out = self.status()
        g = out["gates"][0]
        self.assertEqual((g["gate"], g["held_for_min"], g["guard"]), ("cpu_busy", 5, "CPU busy 92% (> 90%)"))
        self.assertEqual((out["usage"]["u5h"], out["usage"]["u7d"]), (61, 22))
        self.assertIn({"gate": "claim_hold", "project": "alpha", "text": "cooling down"}, out["gates"])
        self.assertEqual(len(out["gates"]), 2)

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
        with unittest.mock.patch.object(mcp_bridge, "BOARDS_WAIT", 1):
            out = self.status(("slow", "alpha"))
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
                       "scrum_drafts"}
    WRITE_TOOLS = {"scrum_answer", "scrum_job_action", "scrum_add", "scrum_backlog_edit", "memory_save", "take_note", "send_me_text", "sonos_play",
                   "sonos_pause", "sonos_resume", "sonos_next", "sonos_volume", "spotify_play", "spotify_transfer",
                   "spotify_pause", "spotify_resume", "spotify_next", "spotify_previous", "spotify_volume",
                   "spotify_save_current", "sonos_shuffle", "spotify_shuffle", "print_ink_label", "open_order", "scrum_run_next", "message_draft", "message_send",
                   "sessions_send", "sessions_watch", "owa_order_discount", "save_defect_photo"}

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
            "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
            "open(os.environ['PIDFILE'], 'w').write(str(child.pid))\ntime.sleep(60)")
        pidfile = folder / "pid"
        started = time.monotonic()
        with unittest.mock.patch.dict(os.environ, PIDFILE=str(pidfile)), \
                unittest.mock.patch.object(mcp_bridge, "PHOTOS_SECONDS", 3):
            r = mcp_bridge.call_tool("read", {"action": "photos_search", "params": {}})
        self.assertTrue(r["isError"])
        self.assertIn("took too long", r["content"][0]["text"])
        self.assertLess(time.monotonic() - started, 30)  # not the child's 60 s
        self.assertFalse(Path((folder / "seen").read_text()).exists())
        child = int(pidfile.read_text())
        deadline = time.monotonic() + 30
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

    def test_phone_rules_check_open_agents_first(self):
        rules = (Path(mcp_bridge.__file__).resolve().parent / "phone-chat-rules.md").read_text()
        self.assertLess(len(rules.splitlines()), 150)
        rule = next((ln for ln in rules.splitlines() if "sessions_search" in ln), "")
        self.assertRegex(rule, r"^\d+\. ")
        self.assertIn("an agent open in his terminal", rule)
        self.assertIn("instead of filing a second job", rule)
        act = rules.split("## Act or ask", 1)[1].split("\n## ", 1)[0]
        self.assertIn(rule, act)

    def test_phone_rules_2026_12_21_corrections(self):
        """Job 3080: nine voice corrections of 2026-12-21 live in phone-chat-rules.md."""
        lines = (Path(mcp_bridge.__file__).resolve().parent / "phone-chat-rules.md").read_text().splitlines()
        self.assertLess(len(lines), 150)

        def rule(n):
            return next((ln for ln in lines if ln.startswith(f"{n}. ")), "")

        def having(word):
            return next((ln for ln in lines if word in ln and ln[:1].isdigit()), "")
        for n in (9, 16):
            self.assertIn("what he wants and why in his words", rule(n))
            self.assertIn("never how to build it", rule(n))
            self.assertIn("what already exists", rule(n))
        r18 = rule(18)
        for phrase in ("never holding them for later", "finishes the run"):  # job 3114: take_note queues each note
            self.assertIn(phrase, r18)
        names = having("little guy")
        self.assertIn('"Scrum task" means only the full pipeline', names)
        stop = having("ask nothing")
        self.assertIn("says stop or that he is thinking, stop talking", stop)
        self.assertIn("send_me_text", stop)
        self.assertIn("Record only what he said", having("Record only"))
        timing = having("three parts")
        for phrase in ("start, stop and pause only on his words", "one embellishment at a time", "lining up, printing, finishing"):
            self.assertIn(phrase, timing)
        self.assertIn("one short sentence", having("unasked feedback"))
        perm = having("Permissions page")
        for phrase in ("no Always allow", "2026-12-21", "11:56 pm", "new or renamed tool"):
            self.assertIn(phrase, perm)
        self.assertEqual(having("cannot type"), "")
        sess = rule(43)
        act = "\n".join(lines).split("## Act or ask", 1)[1].split("\n## ", 1)[0]
        self.assertIn(sess, act)
        for phrase in ("sessions_send", "only when he asks for that send aloud", "only as the reply says it",
                       "never an approval", "cannot answer a permission prompt", "he does that in the window",
                       "texted when that chat finishes or stops to ask", "sessions_watch for a chat he did not send to"):
            self.assertIn(phrase, sess)

    def test_phone_rules_2026_12_22_checks(self):
        """Job 3100: one check per phone chat mistake of 2026-12-22 opens phone-chat-rules.md."""
        text = (Path(mcp_bridge.__file__).resolve().parent / "phone-chat-rules.md").read_text()
        self.assertIn("\n## Before you speak or act\n", text)
        self.assertLess(text.index("## Before you speak or act"), text.index("## How you talk"))
        section = text.split("## Before you speak or act", 1)[1].split("\n## ", 1)[0]
        numbered = [ln for ln in section.splitlines() if re.match(r"\d+\. ", ln)]
        self.assertTrue(1 <= len(numbered) <= 12, numbered)
        self.assertTrue(all(int(ln.split(".", 1)[0]) >= 46 for ln in numbered), numbered)
        for check, phrase in (("a", "line to Scrum"), ("b", "The moment you make a mistake"),
                              ("c", "which also writes the wording"), ("d", "who must NOT get it"),
                              ("d", '"text them yourself now"'), ("e", 'never "under way", "pushed" or "flagged"'),
                              ("f", '"not on the order yet"'), ("g", "Build first, he looks, then the message"),
                              ("h", "fix or cancel the old job"), ("i", "on the label, in the notes"),
                              ("j", "Answer what he just asked first"), ("k", "exactly as he said it"),
                              ("l", '"not yet, Scrum has it"')):
            self.assertIn(phrase, section, check)

    def test_phone_rules_let_the_chat_set_an_order_discount(self):
        """Job 3243: the no-order-edits rule, its pasted copy and the do-it-now list all allow owa_order_discount."""
        here = Path(mcp_bridge.__file__).resolve().parent
        rules = {ln.split(". ", 1)[0]: ln for ln in (here / "phone-chat-rules.md").read_text().splitlines()}
        for phrase in ("except a discount or credit with owa_order_discount", "save only after his spoken yes"):
            self.assertIn(phrase, rules["57"])
        self.assertIn("a discount or credit on a One With Arts order (owa_order_discount, rule 57)", rules["7"])
        self.assertIn("except a discount or credit with owa_order_discount", (here / "phone-chat-handoff.md").read_text())

    def test_phone_rules_defect_photo(self):
        """Job 3103: a bad shirt's photo is saved with the order, or he hears that it was not."""
        lines = (Path(mcp_bridge.__file__).resolve().parent / "phone-chat-rules.md").read_text().splitlines()
        self.assertLess(len(lines), 150)
        rule = next((ln for ln in lines if ln.startswith("61. ")), "")
        for phrase in ("photo of a bad shirt, deal with the photo before anything else",
                       "cannot save a photo to the Mac", "say so right then", "text it to himself",
                       "save_defect_photo with order, color, size and defect", "saved only after it returns a path",
                       "The supplier is told every time, the same day", "Message Helper draft naming the saved path",
                       "sent only on his yes", 'says "photo attached" unless that saved file exists',
                       "message_send attaches no file: tell him so before his yes",
                       "a draft it sends says the photo follows, never that it is attached",
                       "he attaches the saved path himself"):
            self.assertIn(phrase, rule)

    def test_phone_rules_numbers_are_unique_and_merged(self):
        """Job 3100: no rule number twice, and the new corrections live in the rule that already covered them."""
        lines = (Path(mcp_bridge.__file__).resolve().parent / "phone-chat-rules.md").read_text().splitlines()
        self.assertLess(len(lines), 150)
        nums = [m[1] for ln in lines if (m := re.match(r"(\d+)\. ", ln))]
        self.assertEqual(sorted(n for n in set(nums) if nums.count(n) > 1), [])

        def rule(n):
            return next((ln for ln in lines if ln.startswith(f"{n}. ")), "")
        self.assertIn("sessions_send", rule(43))
        self.assertIn("never write the rule's wording", rule(35))
        self.assertIn("cleanup", rule(38))
        self.assertIn("never a new tool name", rule(45))
        self.assertLessEqual(len([ln for ln in lines if re.match(r"\d+\. ", ln) and "Message Helper" in ln]), 3)

    def test_phone_chat_handoff_parts(self):
        """Job 3100: the short text for each place a Claude app chat can see, ready to paste."""
        text = (Path(mcp_bridge.__file__).resolve().parent / "phone-chat-handoff.md").read_text()
        heads = re.findall(r"^## (.+)$", text, re.M)
        self.assertEqual(heads, ["Claude app personal preferences", "Claude app memory", "Connector opening text"])
        prefs, memory, opening = (text.split(f"## {h}\n", 1)[1].split("\n## ", 1)[0] for h in heads)
        block = re.search(r"```text\n(.*?)\n```", prefs, re.S).group(1)
        self.assertLessEqual(len(block), 1400)
        self.assertIn("Message Helper", block[:200])
        for check, phrase in (("scope", "When the Scrum phone connector is connected"),
                              ("note", "read scrum_map note phone rules first"), ("a", "line to Scrum"),
                              ("c", "which also writes the wording"), ("e", "only as the connector's reply says it"),
                              ("l", '"not yet, Scrum has it"')):
            self.assertIn(phrase, block, check)
        self.assertNotRegex(block, r"\w-\w|—|–")  # texted to Trevor whole: no dashes, no hyphenated words
        pointer = re.search(r"```text\n(.*?)\n```", memory, re.S).group(1)
        self.assertEqual(len(re.findall(r"[.!?](\s|$)", pointer)), 1, pointer)
        self.assertIn("phone rules", pointer)
        self.assertIn("mcp_bridge.py", opening)
        self.assertIn("needs no paste", opening)


class ActionLogTest(unittest.TestCase):
    """Job 3140: call_tool appends one JSON line per call to mcp-actions.log, never any text."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.log = self.dir / "mcp-actions.log"
        patch = unittest.mock.patch.dict(os.environ, {"SCRUM_MCP_ACTIONS_LOG": str(self.log)})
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
            with self.assertRaises(RuntimeError):
                mcp_bridge.call_tool("scrum_waiting", {})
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


if __name__ == "__main__":
    unittest.main()
