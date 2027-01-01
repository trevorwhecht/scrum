"""session_send.py (job 3207): the voice chat's sessions_send and sessions_watch, over a made-up home whose open chats are
registered on this test's own pid and whose inboxes are fake unix sockets. The shop Mac's ssh and the text to Trevor
are always faked; record shapes are copied from Claude Code 2.1.357's transcripts."""
import hashlib, json, os, socket, subprocess, sys, tempfile, threading, time, unittest, unittest.mock  # noqa: E401
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum"))
import mcp_bridge  # noqa: E402
import session_send  # noqa: E402
import sessions  # noqa: E402
import shop  # noqa: E402

YELLOW, INK, SHOP = "aaaa1111-0000-4000", "bbbb2222-0000-4000", "5a5a5a5a-0000-4000"
OWN_PID = os.getpid()


def stamp(ts=None):
    t = datetime.fromtimestamp(time.time() if ts is None else ts, timezone.utc)
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


def slug(cwd):
    return "".join(c if c.isalnum() else "-" for c in cwd)


class Inbox:
    """One fake session inbox: keeps every line it receives, and (as `mode` says) writes what Claude Code would write
    to the transcript, or answers held or refused to the sender's own address."""

    def __init__(self, case, path, transcript, mode):
        self.lines, self.path, self.transcript, self.mode = [], path, transcript, mode
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.bind(str(path))
        self.sock.listen(8)
        self.done = False
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()
        case.addCleanup(self.stop)

    def stop(self):
        if not self.done:
            self.done = True
            poke = socket.socket(socket.AF_UNIX)
            poke.connect(str(self.path))
            poke.close()
            self.thread.join(30)
            self.sock.close()

    def serve(self):
        while not self.done:
            conn, _ = self.sock.accept()
            data = b""
            with conn:
                while chunk := conn.recv(65536):
                    data += chunk
            for frame in [json.loads(ln) for ln in data.decode().splitlines()]:
                self.lines.append(frame)
                if frame["type"] == "user":
                    self.got(frame)

    def write(self, *recs):
        with self.transcript.open("a") as f:
            f.write("".join(json.dumps(r) + "\n" for r in recs))

    def read_by_chat(self, frame):
        content = frame["message"]["content"]
        self.write({"type": "user", "isMeta": True, "timestamp": stamp(), "origin": {"kind": "peer", "msg_id": frame["msg_id"]},
                    "message": {"role": "user", "content": f"Another Claude session sent a message:\n{content}\n\nThis came "
                                                           "from another Claude session."}})

    def got(self, frame):
        content = frame["message"]["content"]
        enqueue = {"type": "queue-operation", "operation": "enqueue", "timestamp": stamp(), "content": content}
        if self.mode == "idle":
            self.write(enqueue)
            self.read_by_chat(frame)
        elif self.mode == "busy":
            self.write(enqueue)
        elif self.mode == "absorbed":
            self.write({"type": "attachment", "timestamp": stamp(), "attachment": {
                "type": "queued_command", "prompt": content, "isMeta": True, "origin": {"kind": "peer"}}})
        elif self.mode in ("held", "dropped"):
            if self.mode == "held":
                self.write({"type": "system", "subtype": "informational", "timestamp": stamp(),
                            "content": f"Held peer message, preview: «{content[60:240]}», not delivered to Claude (1 held)."})
            back = socket.socket(socket.AF_UNIX)
            back.connect(frame["from"].removeprefix("uds:"))
            for orig in ("another-send", frame["msg_id"]):
                back.sendall((json.dumps({"type": "control", "action": "peer_message_status", "status": self.mode,
                                          "reason": f"why for {orig == frame['msg_id']}", "orig_msg_id": orig}) + "\n").encode())
            back.close()

    @property
    def texts(self):
        return [f["message"]["content"] for f in self.lines if f["type"] == "user"]


class SendCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir="/tmp")  # a unix socket path has room for 103 characters
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home, self.shop_home = self.root / "home", self.root / "shop"
        self.home.mkdir()
        self.shop_home.mkdir()
        (self.root / "secret").write_text("s3cr3t-" * 6)
        self.texts, self.text_error, self.shop_calls, self.boxes = [], None, [], {}
        for p in (unittest.mock.patch.dict(os.environ, {"HOME": str(self.home), "SCRUM_MCP_SECRET_FILE": str(self.root / "secret"),
                                                          "SCRUM_REGISTRY": str(self.root / "projects.json"),
                                                         "SCRUM_MCP_PUBLIC_URL_FILE": str(self.root / "none")}),
                  unittest.mock.patch.object(mcp_bridge, "tailnet_name", return_value=None),
                  unittest.mock.patch.object(mcp_bridge, "t_text", side_effect=self.text),
                  unittest.mock.patch.object(session_send, "WAIT", 1.0),
                  unittest.mock.patch.object(session_send, "GRACE", 0.2),
                  unittest.mock.patch.object(shop, "run", side_effect=self.shop_down)):
            p.start()
            self.addCleanup(p.stop)

    def text(self, a):
        if self.text_error:
            raise mcp_bridge.ToolError(self.text_error)
        self.texts.append(a["message"])
        return "Sent."

    def shop_down(self, cmd, timeout, input=None, alias="shopmac"):
        self.shop_calls.append((cmd, input))
        return subprocess.CompletedProcess(["ssh"], 255, "", "ssh: connect to host shopmac: Operation timed out")

    def shop_up(self, cmd, timeout, input=None, alias="shopmac"):
        """This same session_send.py in a child whose home is the shop's, as ssh would run it there."""
        self.shop_calls.append((cmd, input))
        self.assertTrue(cmd.startswith(session_send.SHOP_CMD), cmd)
        verb = cmd[len(session_send.SHOP_CMD):]
        r = subprocess.run([sys.executable, session_send.__file__, "--json", verb], input=input, capture_output=True,
                           text=True, timeout=60, env={**os.environ, "HOME": str(self.shop_home)})
        return subprocess.CompletedProcess(["ssh"], r.returncode, r.stdout, r.stderr)

    def proc_start(self):
        """This process's start as Claude Code writes procStart: UTC."""
        out = subprocess.run(["ps", "-o", "lstart=", "-p", str(OWN_PID)], capture_output=True, text=True,
                             env={**os.environ, "LC_ALL": "C"}).stdout
        t = time.mktime(time.strptime(" ".join(out.split()), "%a %b %d %H:%M:%S %Y"))
        return time.strftime("%a %b %d %H:%M:%S %Y", time.gmtime(t))

    def chat(self, sid, name=None, mode="idle", home=None, config=".claude-owa", cwd=None, first="hello there", token=None,
             **reg):
        """An open terminal chat with a fake inbox; returns the inbox."""
        home = home or self.home
        cwd = cwd or str(home / "Developer" / "home")
        t = home / config / "projects" / slug(cwd) / f"{sid}.jsonl"
        t.parent.mkdir(parents=True, exist_ok=True)
        t.write_text(json.dumps({"type": "user", "cwd": cwd, "entrypoint": "cli", "timestamp": stamp(),
                                 "message": {"role": "user", "content": first}}) + "\n")
        folder = home / config / "sessions"
        folder.mkdir(parents=True, exist_ok=True)
        path = self.root / f"{sid[:8]}.sock"
        inbox = Inbox(self, path, t, mode)
        inbox.file = folder / f"{sid[:8]}.json"
        inbox.reg = {"pid": OWN_PID, "sessionId": sid, "cwd": cwd, "startedAt": int(time.time() * 1000), "kind": "interactive",
                     "procStart": self.proc_start(), "entrypoint": "cli", "messagingSocketPath": str(path), "status": "idle",
                     "statusUpdatedAt": int((time.time() - 60) * 1000), **({"name": name} if name else {}), **reg}
        inbox.file.write_text(json.dumps(inbox.reg))
        inbox.token = token or f"token-of-{sid[:8]}"
        inbox.key = folder / f"{OWN_PID}.{hashlib.sha256(str(path).encode()).hexdigest()}.key"
        inbox.key.write_text(json.dumps({"peerToken": inbox.token, "procStart": inbox.reg["procStart"], "pidDomain": "darwin"}))
        self.boxes[sid] = inbox
        return inbox

    def status(self, inbox, status, at=None, **reg):
        """The chat's registry entry as Claude Code rewrites it when its status changes."""
        inbox.reg.update(status=status, statusUpdatedAt=int((at or time.time()) * 1000), **reg)
        inbox.file.write_text(json.dumps(inbox.reg))

    def said(self, inbox, text):
        inbox.write({"type": "assistant", "timestamp": stamp(), "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}})

    def call(self, name, **args):
        r = mcp_bridge.rpc({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                            "params": {"name": "act", "arguments": {"action": name, "params": args}}})["result"]
        if r["isError"]:
            return True, r["content"][0]["text"]
        out = json.loads(r["content"][0]["text"])  # job 3158: an act reply is {say, reply}; this is the handler's text
        return False, out["reply"] if "reply" in out else out["say"].rsplit(" At ", 1)[0]

    def send(self, session, message="make it brighter"):
        return self.call("sessions_send", session=session, message=message)

    def wait_lines(self, inbox, n):
        end = time.monotonic() + 30
        while len(inbox.texts) < n and time.monotonic() < end:
            time.sleep(0.02)
        self.assertEqual(len(inbox.texts), n)

    def nothing_written(self):
        """No inbox got a line: each one is stopped first, so a late connection would show."""
        for box in self.boxes.values():
            box.stop()
            self.assertEqual(box.lines, [])


class SendTest(SendCase):
    # ---- criterion 1: which chat ----

    def test_sessions_send_resolves_plain_name(self):
        yellow = self.chat(YELLOW, "Sourpus print yellow show-through",
                           formerNames=[{"name": "Scrum edit selection and feedback", "until": 1}])
        ink = self.chat(INK, "Ink reorder", first="order twelve tubs of maroon")
        self.chat("cccc3333-0000-4000", first="why does the label print twice")
        for n, ask in enumerate(("the Sourpuss chat", "SOURPUS", "yellow print", "the edit selection chat", YELLOW, "aaaa11",
                                 "AAAA1111"), 1):
            err, text = self.send(ask, f"words {n}")
            self.assertFalse(err, (ask, text))
            self.assertIn('"Sourpus print yellow show-through"', text)
            self.wait_lines(yellow, n)
        self.assertEqual(ink.lines, [])
        self.assertFalse(self.send("maroon tubs")[0])
        self.wait_lines(ink, 1)
        self.assertFalse(self.send("the label chat")[0])
        self.wait_lines(self.boxes["cccc3333-0000-4000"], 1)

    def test_sessions_send_resolves_shop_name(self):
        box = self.chat(SHOP, "Printer queue", home=self.shop_home)
        shop.run.side_effect = self.shop_up
        err, text = self.send("the printer queue chat", "-n is the flag 🎉")
        self.assertFalse(err, text)
        self.assertIn('Delivered to "Printer queue" on the shop Mac', text)
        self.assertTrue(box.texts[0].endswith("\n-n is the flag 🎉\n</cross-session-message>"), box.texts)
        self.assertEqual([c for c, _ in self.shop_calls if "flag" in c], [])  # the text only ever goes over stdin

    def test_sessions_send_ambiguous_or_unknown_sends_nothing(self):
        self.chat(YELLOW, "Sourpus print yellow show-through")
        self.chat("aaaa1122-0000-4000", "Sourpuss invoice")
        self.chat(INK, "Ink reorder 3207")
        err, text = self.send("the sourpuss chat")
        self.assertFalse(err, text)
        self.assertTrue(text.startswith("Nothing was sent: 2 open chats match"), text)
        self.assertIn("Sourpus print yellow show-through | idle | last active", text)
        self.assertIn(f"session {YELLOW}", text)
        self.assertIn("session aaaa1122-0000-4000", text)
        self.assertNotIn(INK, text)
        self.assertIn("2 open chats match", self.send("aaaa11")[1])
        for ask in ("zebra", "ink 3208", "ink sourpus", "the chat", "pink"):
            err, text = self.send(ask)
            self.assertTrue(text.startswith("Nothing was sent: "), (ask, text))
            for sid in (YELLOW, "aaaa1122-0000-4000", INK):
                self.assertIn(f"session {sid}", text, ask)
        self.nothing_written()

    def test_sessions_send_same_name_on_both_macs_sends_nothing(self):
        self.chat(YELLOW, "Printer queue")
        self.chat(SHOP, "Printer queue", home=self.shop_home)
        shop.run.side_effect = self.shop_up
        text = self.send("printer queue")[1]
        self.assertIn("2 open chats match", text)
        self.assertIn("shop | ~/Developer/home | Printer queue | idle", text)
        self.nothing_written()

    # ---- criterion 2: the inbox, the key, the shop ----

    def test_sessions_send_writes_to_session_socket(self):
        owa = self.chat(YELLOW, "Yellow", token="owa-token")
        main = self.chat(INK, "Ink", config=".claude", token="main-token")
        self.assertFalse(self.send("yellow")[0])
        self.assertFalse(self.send("ink")[0])
        self.assertEqual(owa.lines[0], {"type": "auth", "token": "owa-token"})
        self.assertEqual(main.lines[0], {"type": "auth", "token": "main-token"})
        self.assertEqual([len(owa.lines), len(main.lines)], [2, 2])
        self.assertEqual([p.name for p in self.root.glob("*-*.sock")], [])  # its own reply address is gone again

    def test_sessions_send_unusable_inbox_says_not_sent(self):
        box = self.chat(YELLOW, "Yellow")
        key = box.key.read_text()
        box.key.write_text(json.dumps({"peerToken": "old", "procStart": "Mon Jan  1 00:00:00 2001"}))
        err, text = self.send("yellow")
        self.assertTrue(err)
        self.assertIn("Nothing was sent", text)
        box.key.unlink()
        self.assertIn("Nothing was sent", self.send("yellow")[1])
        box.key.write_text(key)
        self.nothing_written()
        box.path.unlink()
        err, text = self.send("yellow")
        self.assertTrue(err)
        self.assertIn("Nothing was sent: its inbox did not answer", text)
        # none of the three counts as the send: once the inbox works, the same words go
        again = Inbox(self, box.path, box.transcript, "idle")
        self.assertIn("Delivered to", self.send("yellow")[1])
        self.assertEqual(len(again.texts), 1)

    def test_sessions_send_shop_down_says_not_sent(self):
        self.chat(YELLOW, "Yellow")
        for ask in (SHOP, "the printer chat"):
            err, text = self.send(ask)
            self.assertTrue(err, text)
            self.assertIn("Nothing was sent", text)
            self.assertIn("shop Mac asleep or unreachable", text)
        shop.run.side_effect = lambda *a, **k: subprocess.CompletedProcess(["ssh"], 3, "", "its checkout has no session_send.py")
        err, text = self.send(SHOP)
        self.assertTrue(err)
        self.assertIn("Nothing was sent", text)
        self.assertIn("its checkout has no session_send.py", text)
        self.nothing_written()
        # a chat on this Mac is still reachable, and the reply says the shop was not checked
        self.boxes.clear()
        self.chat(INK, "Ink")
        err, text = self.send("ink")
        self.assertFalse(err, text)
        self.assertIn("its chats were not checked", text)

    def test_sessions_send_shop_lost_mid_send_is_not_confirmed(self):
        self.chat(SHOP, "Printer queue", home=self.shop_home)
        ends = {}

        def lost(cmd, timeout, input=None, alias="shopmac"):
            if cmd.endswith("send"):
                return subprocess.CompletedProcess(["ssh"], *ends["how"])
            return self.shop_up(cmd, timeout, input)
        shop.run.side_effect = lost
        for how in ((124, "", "ssh shopmac timed out after 60 s"), (255, "", "Connection closed"), (0, "not json", "")):
            ends["how"] = how
            err, text = self.send("printer queue", f"words {how[0]}")
            self.assertFalse(err, text)
            self.assertIn("Not confirmed", text)
            self.assertIn("Do not say it was delivered", text)
        for how in ((3, "", "its checkout has no session_send.py"), (255, "", "ssh: connect to host shopmac: No route"),
                    (255, "", "worker marked down")):
            ends["how"] = how
            err, text = self.send("printer queue")
            self.assertTrue(err, text)
            self.assertIn("Nothing was sent", text)

    # ---- criterion 3: refusals and exact text ----

    def test_sessions_send_refuses_closed_headless_empty_long(self):
        self.chat(YELLOW, "Yellow")
        self.chat(INK, "Ink", entrypoint="sdk-cli")
        job = str(self.home / "r" / ".claude" / "worktrees" / "scrum-3207-voice")
        self.chat("cccc3333-0000-4000", "Builder", cwd=job)
        self.chat("dddd4444-0000-4000", "Reused", procStart="Mon Jan  1 00:00:00 2001")
        for ask, why in ((INK, "headless"), ("cccc3333", "scrum job 3207"), ("dddd4444", "closed"), ("dddd4444-0000-4000", "closed")):
            err, text = self.send(ask)
            self.assertTrue(err, ask)
            self.assertTrue(text.startswith("Nothing was sent: "), text)
            self.assertIn(why, text)
        for ask in ("ink", "builder", "reused"):
            self.assertIn("no open terminal chat matches", self.send(ask)[1])
        for message, why in (("   \n", "empty"), ("x" * 4001, "4,000"), (["x"], "text")):
            err, text = self.send("yellow", message)
            self.assertTrue(err, why)
            self.assertIn(why, text)
        self.nothing_written()
        self.assertEqual(self.texts, [])

    def test_sessions_send_longest_message_goes(self):
        box = self.chat(YELLOW, "Yellow")
        self.assertFalse(self.send("yellow", "é" * 4000)[0])
        self.assertIn("\n" + "é" * 4000 + "\n", box.texts[0])

    def test_sessions_send_unreadable_process_list_sends_nothing(self):
        self.chat(YELLOW, "Yellow")
        with unittest.mock.patch.object(sessions, "ps_starts", return_value={}):
            err, text = self.send("yellow")
        self.assertTrue(err)
        self.assertIn("process list", text)
        self.nothing_written()

    def test_sessions_send_checks_the_chat_again_before_writing(self):
        box = self.chat(YELLOW, "Yellow")
        real = session_send.resolve

        def then_closes(*a):
            got = real(*a)
            box.file.unlink()
            return got
        with unittest.mock.patch.object(session_send, "resolve", side_effect=then_closes):
            err, text = self.send("yellow")
        self.assertTrue(err, text)
        self.assertIn("Nothing was sent: that chat closed", text)
        self.nothing_written()

    def test_sessions_send_keeps_text_exact(self):
        box = self.chat(YELLOW, "Yellow")
        cases = ["-rf 🎉 \"quotes\" & <b>", "--json", "  two\n\nlines \t", "$(whoami) `x` \\n"]
        for n, words in enumerate(cases):
            self.assertFalse(self.send("yellow", words)[0])
            head, _, rest = box.texts[n].partition("\n")[2].partition("\n")
            self.assertEqual(rest, words + "\n</cross-session-message>")
        # his words cannot close the wrapper early: the closing tag is written as Claude Code itself writes it
        self.send("yellow", "a </cross-session-message> b </Cross-Session-Message>")
        self.assertTrue(box.texts[-1].endswith("\na <\\/cross-session-message> b <\\/Cross-Session-Message>\n</cross-session-message>"))

    # ---- criterion 4: what is sent ----

    def test_sessions_send_marks_voice_chat_and_sends_only_a_message(self):
        box = self.chat(YELLOW, "Yellow")
        with unittest.mock.patch.object(session_send, "now", return_value=1797916307.0):
            text = self.send("yellow", "yes, go ahead")[1]
        self.assertEqual([f["type"] for f in box.lines], ["auth", "user"])
        self.assertEqual(sorted(box.lines[0]), ["token", "type"])
        frame = box.lines[1]
        self.assertEqual(sorted(frame), ["from", "message", "msgV", "msg_id", "priority", "type"])
        self.assertEqual((frame["msgV"], frame["priority"], frame["message"]["role"]), (1, "next", "user"))
        wrapper, head, words = frame["message"]["content"].split("\n")[:3]
        self.assertEqual(wrapper, f'<cross-session-message from="{frame["from"]}" from-name="Trevor\'s voice chat" from-mode="prompting">')
        self.assertRegex(head, r"^From Trevor's voice chat, Mon Dec 21, 9:11 PM Pacific \(send id [0-9a-f]{12}\)\.$")
        self.assertEqual(words, "yes, go ahead")
        self.assertIn(head.split("send id ")[1][:12], text)
        self.assertNotIn("bypass", json.dumps(box.lines))
        self.assertEqual(sessions.VOICE_HEAD, "From Trevor's voice chat, ")

    # ---- criterion 5: delivered, or not ----

    def test_sessions_send_delivered_only_when_in_transcript(self):
        box = self.chat(YELLOW, "Yellow")
        self.assertTrue(self.send("yellow", "one")[1].startswith('Delivered to "Yellow"'))
        for mode, start, reason in (("silent", "Not confirmed", ""), ("held", "Held", "why for True"),
                                    ("dropped", "Refused", "why for True")):
            box.mode = mode
            err, text = self.send("yellow", mode)
            self.assertFalse(err, text)
            self.assertTrue(text.startswith(start), text)
            self.assertIn(reason, text)
            self.assertIn("Do not say it was delivered", text)
            self.assertNotIn("Delivered", text)
        # words that only quote the send id are not the message: Claude's own, a tool result, a compaction summary
        box.mode = "silent"
        real = Inbox.got

        def quoted(inbox, frame):
            c = frame["message"]["content"]
            inbox.write({"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": c}]}},
                        {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "content": c}]}},
                        {"type": "user", "isCompactSummary": True, "message": {"role": "user", "content": c}},
                        {"type": "queue-operation", "operation": "remove", "content": c})
            real(inbox, frame)
        with unittest.mock.patch.object(Inbox, "got", quoted):
            self.assertTrue(self.send("yellow", "quoted")[1].startswith("Not confirmed"))
        box.mode = "absorbed"
        self.assertTrue(self.send("yellow", "absorbed")[1].startswith("Delivered"))

    def test_sessions_send_reply_carries_its_receipt_state(self):
        box = self.chat(YELLOW, "Yellow")
        for sid, name in (("aaaa1122-0000-4000", "Sourpuss print"), (INK, "Sourpuss invoice")):
            self.chat(sid, name)
        self.assertEqual(session_send.send("sourpuss", "one").state, "not done")
        self.assertEqual(session_send.send("yellow", "two").state, "done")
        box.mode = "busy"
        self.assertEqual(session_send.send("yellow", "three").state, "done")
        for mode in ("silent", "held", "dropped"):
            box.mode = mode
            self.assertEqual((mode, session_send.send("yellow", mode).state), (mode, "unknown"))

    def test_sessions_send_busy_chat_is_queued(self):
        box = self.chat(YELLOW, "Yellow", mode="busy", status="busy")
        self.assertIn("delivered, queued as its next message", self.send("yellow", "one")[1])
        box.mode = "absorbed"
        self.assertIn("delivered, queued as its next message", self.send("yellow", "two")[1])
        self.status(box, "waiting")
        box.mode = "busy"
        text = self.send("yellow", "three")[1]
        self.assertIn("delivered, queued as its next message", text)
        self.assertIn("waiting on him in its window; this message does not answer that", text)

    def test_sessions_send_retry_does_not_send_twice(self):
        box = self.chat(YELLOW, "Yellow", mode="silent")
        self.chat(INK, "Ink")
        clock = [time.time()]
        with unittest.mock.patch.object(session_send, "now", side_effect=lambda: clock[0]):
            self.assertTrue(self.send("yellow")[1].startswith("Not confirmed"))
            clock[0] += 599
            text = self.send("yellow")[1]
            self.assertTrue(text.startswith("Not sent again"), text)
            self.assertIn("Not confirmed", text)
            box.read_by_chat(box.lines[1])  # it lands late
            text = self.send(YELLOW)[1]
            self.assertTrue(text.startswith("Not sent again"), text)
            self.assertIn('Delivered to "Yellow"', text)
            self.assertEqual(len(box.texts), 1)
            self.assertFalse(self.send("ink")[1].startswith("Not sent again"))  # another chat
            box.mode = "idle"
            self.assertFalse(self.send("yellow", "other words")[1].startswith("Not sent again"))
            clock[0] += 2
            self.assertTrue(self.send("yellow")[1].startswith("Delivered"))
            self.assertEqual(len(box.texts), 3)
        self.assertNotIn("brighter", (self.home / ".claude/trevskills-scrum/session-sends.json").read_text())

    def test_sessions_send_retry_keeps_why_it_was_held(self):
        box = self.chat(YELLOW, "Yellow", mode="held")
        self.send("yellow")
        text = self.send("yellow")[1]
        self.assertIn("Held", text)
        self.assertIn("why for True", text)
        self.assertEqual(len(box.texts), 1)

    def test_sessions_send_two_at_once_write_once(self):
        box = self.chat(YELLOW, "Yellow")
        gate, real, out = threading.Barrier(6), session_send.resolve, []

        def together(*a):
            got = real(*a)
            gate.wait(30)
            return got
        with unittest.mock.patch.object(session_send, "resolve", side_effect=together):
            threads = [threading.Thread(target=lambda: out.append(session_send.send("yellow", "make it brighter"))) for _ in range(6)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(60)
        self.assertEqual(len(out), 6)
        self.assertEqual(sum(t.startswith("Not sent again") for t in out), 5, out)
        self.assertEqual(len(box.texts), 1)


class WatchTest(SendCase):
    """Criterion 6."""

    def setUp(self):
        super().setUp()
        self.clock = time.time()
        p = unittest.mock.patch.object(session_send, "now", side_effect=lambda: self.clock)
        p.start()
        self.addCleanup(p.stop)

    def tick(self, n=1, secs=16):
        for _ in range(n):
            self.clock += secs
            session_send.watch_tick()

    def saved(self):
        f = self.home / ".claude" / "trevskills-scrum" / "session-watches.json"
        return [w for w in json.loads(f.read_text()) if "texted" not in w] if f.is_file() else []

    def test_sessions_watch_texts_once_when_finished_or_asking(self):
        key = "sk-ant-api03-" + "Q" * 40
        box = self.chat(YELLOW, "Yellow")
        self.assertIn("He gets one text when it finishes or stops to ask", self.send("yellow")[1])
        self.tick()  # still marked idle from before: it has not started on the message
        self.assertEqual(self.texts, [])
        self.status(box, "busy")
        self.tick()
        self.assertEqual(self.texts, [])
        self.said(box, f"All done,\nsee https://x.example/a?b=1 and {key} " + "w" * 900)
        self.status(box, "idle")
        self.tick(3)
        self.assertEqual(len(self.texts), 1)
        self.assertTrue(self.texts[0].startswith('Your chat "Yellow" finished. Last said: All done, see [link] and [redacted'), self.texts)
        self.assertLess(len(self.texts[0]), 300)
        self.assertNotIn(key, self.texts[0])
        # sessions_watch, twice for one chat: one text, when it stops to ask
        self.status(box, "busy")
        for _ in range(2):
            err, text = self.call("sessions_watch", session="the yellow chat")
            self.assertFalse(err, text)
        self.assertIn('Watching "Yellow" on the main Mac (working now)', text)
        self.tick()
        self.assertEqual(len(self.texts), 1)
        self.said(box, "Which blue?")
        self.status(box, "waiting")
        self.tick(3)
        self.assertEqual(self.texts[1:], ['Your chat "Yellow" stopped and is waiting on you. Last said: Which blue?'])
        self.assertEqual(self.saved(), [])

    def test_sessions_watch_waits_for_the_next_finish(self):
        box = self.chat(YELLOW, "Yellow")
        self.call("sessions_watch", session="yellow")
        self.tick(2)
        self.assertEqual(self.texts, [])  # idle all along: nothing finished
        self.status(box, "idle", at=time.time() + 5)  # a whole turn between two looks
        self.tick()
        self.assertEqual(len(self.texts), 1)
        self.status(box, "waiting")
        self.call("sessions_watch", session="yellow")
        self.tick(2)
        self.assertEqual(len(self.texts), 1)  # the prompt he was already told of

    def test_sessions_watch_queued_message_is_not_a_finish(self):
        box = self.chat(YELLOW, "Yellow", mode="busy", status="busy")
        self.send("yellow")
        self.status(box, "idle")  # the turn before it ended; the message is still in the queue
        self.tick(2)
        self.assertEqual(self.texts, [])
        box.read_by_chat(box.lines[1])
        self.tick()
        self.assertEqual(self.texts, [])
        self.status(box, "idle", at=time.time() + 5)
        self.tick(2)
        self.assertEqual(len(self.texts), 1)

    def test_sessions_watch_without_status_times(self):
        box = self.chat(YELLOW, "Yellow", statusUpdatedAt=None)
        self.send("yellow")
        self.tick()
        self.assertEqual(self.texts, [])
        self.said(box, "Did it.")
        self.tick()
        self.assertEqual(self.texts, ['Your chat "Yellow" finished. Last said: Did it.'])

    def test_sessions_watch_closed_chat_and_which_sends_are_watched(self):
        box = self.chat(YELLOW, "Yellow", mode="held")
        self.send("yellow", "held one")
        self.assertEqual(self.saved(), [])
        box.mode = "silent"
        self.assertIn("He gets one text", self.send("yellow", "unconfirmed one")[1])
        self.assertEqual(len(self.saved()), 1)
        kept = box.file.read_text()
        box.file.write_text(kept[:20])  # caught half written: not closed
        self.tick()
        box.file.write_text(kept)
        self.tick()
        box.file.unlink()
        self.tick()
        self.assertEqual(self.texts, [])
        self.tick(3)
        self.assertEqual(self.texts, ['Your chat "Yellow" closed.'])

    def test_sessions_watch_message_helper_chat_shows_no_customer_words(self):
        box = self.chat(YELLOW, "Dana Smith refund", cwd=str(self.home / "Developer" / "messageManager"), status="busy",
                        first="refund for Dana Smith", formerNames=[{"name": "Dana Smith"}])
        self.assertIn("no open terminal chat matches", self.send("dana smith")[1])  # nor is it found by them
        text = self.call("sessions_watch", session=YELLOW)[1]
        self.said(box, "Dana Smith wants a refund")
        self.status(box, "idle", at=time.time() + 5)
        self.tick(2)
        self.assertEqual(self.texts, ['Your chat "Message Helper session" finished. Last said: [customer messages left out]'])
        self.assertNotIn("Dana", text + self.send("nobody")[1])

    def test_sessions_watch_survives_restart_and_retries_failed_text(self):
        box = self.chat(YELLOW, "Yellow", status="busy")
        self.call("sessions_watch", session="yellow")
        self.assertEqual(oct((self.home / ".claude/trevskills-scrum/session-watches.json").stat().st_mode & 0o777), "0o600")
        self.said(box, "Did it.")
        self.status(box, "idle")
        self.text_error = "Messages refused the send"
        self.tick(2)
        self.text_error = None
        self.assertEqual(len(self.saved()), 1)
        # the connector starts again: a new process, only the file to go on
        code = ("import sys, json; sys.path.insert(0, sys.argv[1]); import mcp_bridge, session_send as s; "
                "mcp_bridge.tailnet_name = lambda: None; mcp_bridge.t_text = lambda a: print(a['message']); "
                "s.now = lambda: float(sys.argv[2]); s.watch_tick(); s.watch_tick()")
        r = subprocess.run([sys.executable, "-c", code, str(Path(session_send.__file__).parent), str(self.clock + 3600)],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.stdout, 'Your chat "Yellow" finished. Last said: Did it.\n', r.stderr)
        self.assertEqual(self.saved(), [])
        self.tick(2, secs=200)
        self.assertEqual(self.texts, [])

    def test_sessions_watch_failed_text_backs_off_and_rechecks(self):
        box = self.chat(YELLOW, "Yellow", status="busy")
        self.call("sessions_watch", session="yellow")
        self.status(box, "idle", at=time.time() + 5)
        self.text_error = "no"
        mcp_bridge.t_text.reset_mock()
        self.tick(60)  # 16 minutes
        self.assertTrue(3 <= mcp_bridge.t_text.call_count <= 8, mcp_bridge.t_text.call_count)
        self.text_error = None
        self.status(box, "busy", at=time.time() + 9)  # he went on in the window
        self.tick(5, secs=1000)
        self.assertEqual(self.texts, [])
        self.assertEqual(len(self.saved()), 1)

    def test_sessions_watch_state_changed_while_getting_ready_sends_nothing(self):
        box = self.chat(YELLOW, "Yellow", status="busy")
        self.call("sessions_watch", session="yellow")
        self.status(box, "idle", at=time.time() + 5)
        real = session_send.claim

        def busy_again(*a):
            got = real(*a)
            self.status(box, "busy", at=time.time() + 6)
            return got
        with unittest.mock.patch.object(session_send, "claim", side_effect=busy_again):
            self.tick()
        self.assertEqual(self.texts, [])
        self.status(box, "idle", at=time.time() + 9)
        self.tick()
        self.assertEqual(len(self.texts), 1)

    def test_sessions_watch_two_connectors_text_once(self):
        box = self.chat(YELLOW, "Yellow", status="busy")
        self.call("sessions_watch", session="yellow")
        self.status(box, "idle", at=time.time() + 5)
        mcp_bridge.t_text.side_effect = lambda a: (session_send.watch_tick(), self.text(a))[1]
        self.tick()
        self.assertEqual(len(self.texts), 1)

    def test_sessions_watch_new_send_during_the_text_keeps_its_watch(self):
        box = self.chat(YELLOW, "Yellow", status="busy")
        self.call("sessions_watch", session="yellow")
        self.status(box, "idle", at=time.time() + 5)
        mcp_bridge.t_text.side_effect = lambda a: (self.send("yellow", "next job"), self.text(a))[1]
        self.tick()
        self.assertEqual(len(self.texts), 1)
        self.assertEqual(len(self.saved()), 1)

    def test_sessions_watch_retried_send_is_not_texted_again(self):
        box = self.chat(YELLOW, "Yellow")
        self.send("yellow")
        self.status(box, "idle", at=time.time() + 5)
        self.tick()
        self.assertEqual(len(self.texts), 1)
        self.send("yellow")
        self.assertEqual(self.saved(), [])
        self.status(box, "idle", at=time.time() + 9)
        self.tick(2)
        self.assertEqual(len(self.texts), 1)

    def test_sessions_watch_retry_adds_a_watch_a_restart_lost(self):
        self.chat(YELLOW, "Yellow", status="busy", mode="busy")
        with unittest.mock.patch.object(session_send, "add_watch", side_effect=RuntimeError("killed here")):
            self.assertEqual(self.send("yellow"), (True, "sessions_send failed (RuntimeError)"))
        self.assertEqual(self.saved(), [])
        self.send("yellow")
        self.assertEqual(len(self.saved()), 1)

    def test_sessions_watch_shop_down_keeps_it_and_a_day_drops_it(self):
        box = self.chat(SHOP, "Printer queue", home=self.shop_home, status="busy")
        self.chat("5b5b5b5b-0000-4000", "Second one", home=self.shop_home, status="busy")
        shop.run.side_effect = self.shop_up
        self.assertIn('Watching "Printer queue" on the shop Mac', self.call("sessions_watch", session="printer queue")[1])
        self.call("sessions_watch", session="second one")
        self.said(box, "Fixed.")
        self.status(box, "idle", at=time.time() + 5)
        shop.run.side_effect = self.shop_down
        self.shop_calls.clear()
        self.tick(2)
        self.assertEqual(len(self.shop_calls), 2)  # one ask a tick while it is down, not one per watch
        self.assertEqual((self.texts, len(self.saved())), ([], 2))
        shop.run.side_effect = self.shop_up
        self.tick(2)
        self.assertEqual(self.texts, ['Your chat "Printer queue" finished. Last said: Fixed.'])
        self.tick(secs=24 * 3600)
        self.assertEqual(self.saved(), [])
        self.assertEqual(len(self.texts), 1)

    def test_sessions_watch_refuses_what_it_cannot_watch(self):
        self.chat(YELLOW, "Yellow", entrypoint="sdk-cli")
        err, text = self.call("sessions_watch", session=YELLOW)
        self.assertTrue(err)
        self.assertIn("Nothing is watched: ", text)
        self.assertIn("headless", text)
        self.assertIn("Nothing is watched: ", self.call("sessions_watch", session="zebra")[1])
        self.assertEqual(self.saved(), [])

    def test_no_watch_reads_no_registry(self):
        with unittest.mock.patch.object(sessions, "registry", side_effect=AssertionError("polled with no watch")):
            session_send.watch_tick()

    def test_connector_main_starts_the_watch(self):
        ran = threading.Event()
        with unittest.mock.patch.object(session_send, "watch_loop", side_effect=ran.set), \
                unittest.mock.patch.object(mcp_bridge, "messages_refresh_loop", lambda: None), \
                unittest.mock.patch.object(mcp_bridge, "make_server") as server:
            server.return_value.serve_forever.side_effect = lambda: ran.wait(30)
            mcp_bridge.main(["--port", "1"])
        self.assertTrue(ran.is_set())

    def test_watch_loop_outlives_an_error(self):
        ran, calls = threading.Event(), []

        def tick():
            calls.append(1)
            if len(calls) == 1:
                raise OSError("disk full")
            ran.set()
        with unittest.mock.patch.object(session_send, "watch_tick", side_effect=tick), \
                unittest.mock.patch.object(session_send, "TICK", 0.01):
            threading.Thread(target=session_send.watch_loop, args=(ran,), daemon=True).start()
            self.assertTrue(ran.wait(30))


if __name__ == "__main__":
    unittest.main()
