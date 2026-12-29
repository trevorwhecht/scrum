"""Closed chats triage (job 3259): serve.py sorts every stored closed chat once a day, duplicates by code, the rest by
Jev, then one Claude call files a backlog item; every dismiss is logged and can be restored."""
import json, os, re, subprocess, sys, tempfile, threading, unittest
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum"
sys.path.insert(0, str(SKILL))
import serve  # noqa: E402

SESSIONS = [f"{i:08d}-2222-3333-4444-555555555555" for i in range(1, 11)]
REAL_ASK = serve.ask_closed_claude
NOW = 1_800_000_000.0
DAY = 24 * 3600


def scores(**kw):
    """What jev.ask_many returns: every question answered, each score 0 unless given."""
    return {k: (kw.get(k, 0.0), {}) for k in serve.CLOSED_JEV_QUESTIONS}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.cwd = self.home / "proj"
        self.cwd.mkdir()
        self.repo = self.home / "repo"
        (self.repo / "scrum").mkdir(parents=True)
        (self.repo / "scrum" / "backlog.md").write_text("# Backlog\n")
        (self.home / ".claude").mkdir()
        self.dir = self.home / ".claude" / "trevskills-scrum"
        rows = [["main", str(self.home / ".claude"), None]]
        for p in (mock.patch.object(Path, "home", return_value=self.home), mock.patch.object(serve.board, "play"),
                  mock.patch.dict(os.environ, {"SCRUM_ACCOUNTS": json.dumps(rows)}),
                  mock.patch.object(serve.board, "projects", return_value={"repo": self.repo}),
                  mock.patch.object(serve.board, "pick_account", return_value=("main", None)),
                  mock.patch.object(serve, "open_chat_sessions", return_value=set())):
            p.start()
            self.addCleanup(p.stop)
        ask = mock.patch.object(serve.jev, "ask_many", return_value=scores())
        self.ask_many = ask.start()
        self.addCleanup(ask.stop)
        claude = mock.patch.object(serve, "ask_closed_claude", return_value=json.dumps({"project": "repo", "item": "Finish the thing"}))
        self.claude = claude.start()
        self.addCleanup(claude.stop)

    def chat(self, n, first=None, idle=None, user=("do it",), summary="## Summary\nall done", **kw):
        """Store chat SESSIONS[n] and write its transcript (user messages, one assistant summary)."""
        session = SESSIONS[n]
        first = first or f"do job number {n} for the shop please"
        body = {"session": session, "configDir": str(self.home / ".claude"), "cwd": str(self.cwd), "status": "question",
                "first": first, "end": "**Action Needed**", "idleSince": idle if idle is not None else 1000 + n, **kw}
        self.assertEqual(serve.add_closed_chat(body)[0], 200)
        if user is not None:
            folder = self.home / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(self.cwd))
            folder.mkdir(parents=True, exist_ok=True)
            recs = [{"type": "user", "message": {"content": u}} for u in user]
            recs.append({"type": "user", "message": {"content": [{"type": "tool_result", "content": "TOOL RESULT TEXT"}]}})
            if summary:
                recs.append({"type": "assistant", "message": {"content": [{"type": "text", "text": summary}]}})
            (folder / f"{session}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in recs))
        return session

    def row(self, session):
        return next((r for r in serve.read_closed_chats() if r["session"] == session), None)

    def log(self):
        path = self.dir / "closed-triage.log"
        return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []

    def backlog(self):
        return (self.repo / "scrum" / "backlog.md").read_text()


class Tick(Base):
    def test_tick_once_a_day(self):
        ran = threading.Event()
        gate = threading.Event()

        def run():
            ran.set()
            gate.wait(60)
        self.assertEqual(serve.closed_triage_tick(NOW), False, "under unittest nothing starts without a runner")
        self.assertFalse((self.dir / "closed-triage.json").exists())
        self.assertTrue(serve.closed_triage_tick(NOW, run=run))
        self.assertTrue(ran.wait(30))
        self.assertEqual(json.loads((self.dir / "closed-triage.json").read_text())["last_try"], NOW)
        self.assertFalse(serve.closed_triage_tick(NOW + 2 * DAY, run=run), "still running: no second start")
        gate.set()
        serve.CLOSED_TRIAGE_THREADS[0].join(30)
        state = json.loads((self.dir / "closed-triage.json").read_text())
        self.assertEqual(state["last_start"], NOW)
        self.assertGreater(state["last_done"], 0)
        self.assertFalse(serve.closed_triage_tick(NOW + DAY - 1, run=lambda: None), "under 24 h")
        self.assertTrue(serve.closed_triage_tick(NOW + DAY, run=lambda: None), "24 h later")
        serve.CLOSED_TRIAGE_THREADS[0].join(30)
        self.assertTrue(serve.closed_triage_tick(NOW - 5 * DAY, run=lambda: None), "last_try in the future is due")
        serve.CLOSED_TRIAGE_THREADS[0].join(30)
        (self.dir / "closed-triage.json").write_text("not json")
        self.assertTrue(serve.closed_triage_tick(NOW, run=lambda: None), "a bad file is due")
        serve.CLOSED_TRIAGE_THREADS[0].join(30)

    def test_watchdog_calls_the_tick(self):
        src = (SKILL / "serve.py").read_text()
        self.assertIn("        closed_triage_tick()\n", src[src.index("def watchdog_tick():"):])

    def test_open_and_sorted_rows_skipped(self):
        opened, done, fresh, replaced = (self.chat(0, first="open one"), self.chat(1, first="sorted one"),
                                         self.chat(2, first="fresh one"), self.chat(3, first="replaced one"))
        serve.write_closed_chats([{**r, "sorted": True, "reason": "Needs you: spends money"} if r["session"] == done else r
                                  for r in serve.read_closed_chats()])
        with mock.patch.object(serve, "open_chat_sessions", return_value={opened}):
            serve.closed_triage_run()
        self.assertEqual(self.ask_many.call_count, 2)  # fresh and replaced only
        self.assertIsNotNone(self.row(opened))
        self.assertNotIn("reason", self.row(opened))
        self.assertEqual(self.row(done)["reason"], "Needs you: spends money")
        self.assertEqual({e["session"] for e in self.log()}, {fresh, replaced})
        self.chat(3, first="replaced one")  # the closer posts it again: a fresh row, judged again
        self.assertNotIn("sorted", self.row(replaced))


class Duplicates(Base):
    maxDiff = None

    def test_duplicates_keep_newest(self):
        a = self.chat(0, first="Fix the [Image #1]  shipping   label ON the order page", idle=100)
        b = self.chat(1, first="fix the shipping label on the order page [Image #2]", idle=300)
        c = self.chat(2, first="look at 1832-closed-chats now", idle=200)
        d = self.chat(3, first="check what happened with 1832-closed-chats today", idle=400)
        e = self.chat(4, first="why is this stuck? https://x.test/order/48213 please", idle=150)
        f = self.chat(5, first="see ?orderId=48213 and tell me", idle=250)
        g = self.chat(6, first="customer wrote about order #1234 and wants a refund", idle=120)
        h = self.chat(7, first="Order #1234: what is the state of it, is it shipped?", idle=130)
        long = "same long ask words " * 4 + "tail one"
        i = self.chat(8, first=long, idle=50)
        j = self.chat(9, first=long.replace("tail one", "tail two"), idle=60)
        self.assertEqual(serve.closed_chat_keys(self.row(i)) & serve.closed_chat_keys(self.row(j)), set(), "different tails differ")
        serve.write_closed_chats([{**r, "first": long} if r["session"] in (i, j) else r for r in serve.read_closed_chats()])
        self.ask_many.return_value = scores(hands=0.9)
        serve.closed_triage_run()
        gone = {e["session"]: e["reason"] for e in self.log()}
        self.assertEqual(gone, {
            a: "Duplicate of a newer chat: fix the shipping label on the order page [Image #2]",
            c: "Duplicate of a newer chat: check what happened with 1832-closed-chats today",
            e: "Duplicate of a newer chat: see ?orderId=48213 and tell me",
            g: "Duplicate of a newer chat: Order #1234: what is the state of it, is it shipped?",
            i: "Duplicate of a newer chat: " + "same long ask words " * 3})
        self.assertEqual({r["session"] for r in serve.read_closed_chats()}, {b, d, f, h, j})
        self.assertEqual(self.ask_many.call_count, 5)

    def test_short_first_ask_not_grouped(self):
        self.chat(0, first="owa", idle=100)
        self.chat(1, first="OWA", idle=200)
        self.chat(2, first="fix the thing", idle=300)
        self.chat(3, first="fix  the thing", idle=400)
        self.assertEqual([len(v) for _, v in serve.closed_chat_groups(serve.read_closed_chats())], [0, 0, 0, 0])
        serve.closed_triage_run()
        self.assertEqual(self.log()[0]["reason"].startswith("Filed to repo"), True)
        self.assertEqual(len(self.log()), 4)  # each judged on its own and filed, none dismissed as a duplicate
        self.assertFalse(any(e["reason"].startswith("Duplicate") for e in self.log()))

    def test_restored_row_is_never_dismissed_as_a_duplicate(self):
        old = self.chat(0, first="fix the shipping label on the order page", idle=100)
        serve.write_closed_chats([{**self.row(old), "sorted": True, "reason": serve.RESTORED_REASON}])
        self.chat(1, first="fix the shipping label on the order page", idle=200)
        serve.closed_triage_run()
        self.assertEqual(self.row(old)["reason"], serve.RESTORED_REASON)
        self.assertNotIn("Duplicate", json.dumps(self.log()))


class Judge(Base):
    def test_resolved_is_dismissed(self):
        s = self.chat(0)
        self.ask_many.return_value = scores(resolved=0.8, money=0.9)
        serve.closed_triage_run()
        self.assertIsNone(self.row(s))
        self.claude.assert_not_called()
        self.assertEqual(self.backlog(), "# Backlog\n")
        self.assertEqual([e["session"] for e in self.log()], [s])
        self.assertEqual(self.ask_many.call_count, 1)
        s2 = self.chat(1)
        self.ask_many.return_value = scores(resolved=0.79)
        serve.closed_triage_run()
        self.assertIsNone(self.row(s2))  # 0.79 resolved goes on to the Claude call and is filed
        self.assertEqual(self.claude.call_count, 1)

    def test_needs_him_left_with_reason(self):
        s = self.chat(0)
        self.ask_many.return_value = scores(money=0.3, words=0.5, rule=0.29)
        serve.closed_triage_run()
        row = self.row(s)
        self.assertEqual((row["reason"], row["sorted"]), ("Needs you: spends money, sends words under your name", True))
        self.claude.assert_not_called()
        self.assertEqual(self.log(), [])
        for key, label in (("rule", "changes a price or business rule"), ("hands", "needs your hands")):
            t = self.chat(1)
            self.ask_many.return_value = scores(**{key: 0.3})
            serve.closed_triage_run()
            self.assertEqual(self.row(t)["reason"], "Needs you: " + label)
            serve.write_closed_chats([r for r in serve.read_closed_chats() if r["session"] != t])
        before = self.ask_many.call_count
        serve.closed_triage_run()
        self.assertEqual(self.ask_many.call_count, before, "a judged row is not sent to Jev again")

    def test_state_is_redacted_and_capped(self):
        secret = "sk-ant-api03-" + "a1B2c3D4" * 5
        long = "L" * 1500 + "M" * 3000 + "N" * 4500
        s = self.chat(0, user=(f"use key {secret} now", long), summary="early words\n## Summary\nfirst\nno\n## Summary\nthe end " + secret)
        serve.closed_triage_run()
        state, questions = self.ask_many.call_args[0]
        self.assertNotIn(secret, state)
        self.assertIn("[redacted]", state)
        self.assertNotIn("TOOL RESULT TEXT", state)
        self.assertNotIn("early words", state)
        self.assertIn("the end [redacted]", state)
        self.assertIn("L" * 1500 + "\n[...]\n" + "N" * 4500, state)
        self.assertNotIn("M", state.replace("MESSAGE", ""))
        self.assertEqual(set(questions), {"resolved", "money", "rule", "words", "hands"})
        self.assertEqual(self.ask_many.call_count, 1)
        self.assertIsNone(self.row(s))
        # no Summary heading: the last 1500 characters of the last assistant text
        words = serve.closed_chat_words(self.row(self.chat(1, summary="A" * 900 + "B" * 1500)))
        self.assertEqual(words[1], "B" * 1500)


class Filing(Base):
    def test_backlog_item_added_then_dismissed(self):
        s = self.chat(0)
        serve.closed_triage_run()
        self.assertIn("- [ ] Finish the thing", self.backlog())
        self.assertNotIn("{by:", self.backlog())
        self.assertIsNone(self.row(s))
        rec = self.log()[0]
        self.assertEqual((rec["session"], rec["project"], rec["item"], rec["reason"]),
                         (s, "repo", "Finish the thing", "Filed to repo: Finish the thing"))
        self.assertEqual(rec["row"]["first"], "do job number 0 for the shop please")
        self.assertEqual((self.dir / "continue-done.txt").read_text(), s + "\n")
        prompt = self.claude.call_args[0][0]
        self.assertIn("do it", prompt)
        self.assertIn("exactly one of: repo", prompt)

    def test_claude_call_flags(self):
        calls = []
        acc = serve.board.accounts()[0]

        def fake(argv, **kw):
            calls.append((argv, kw))
            return subprocess.CompletedProcess(argv, 0, stdout='{"project": "repo", "item": "x"}', stderr="")
        with mock.patch.object(serve.subprocess, "run", side_effect=fake):
            self.assertEqual(REAL_ASK("the prompt", acc), '{"project": "repo", "item": "x"}')
        argv, kw = calls[0]
        self.assertEqual(argv, [serve.CLAUDE, "-p", "the prompt", "--model", "sonnet", "--tools", "", *serve.board.SLIM_FLAGS])
        self.assertEqual((kw["timeout"], kw["stdin"], kw["env"]["CLAUDE_NOTIFIER_DISABLE"]), (180, subprocess.DEVNULL, "1"))
        self.assertNotIn("CLAUDE_CONFIG_DIR", kw["env"])  # the first account reads ~/.claude.json
        for bad in (subprocess.CompletedProcess([], 1, stdout="x", stderr=""), subprocess.CompletedProcess([], 0, stdout=" ", stderr="")):
            with mock.patch.object(serve.subprocess, "run", return_value=bad):
                self.assertIsNone(REAL_ASK("p", acc))
        with mock.patch.object(serve.subprocess, "run", side_effect=subprocess.TimeoutExpired("claude", 180)):
            self.assertIsNone(REAL_ASK("p", acc))

    def test_existing_item_not_added_twice(self):
        (self.repo / "scrum" / "backlog.md").write_text("# Backlog\n- [ ] Finish the thing for the shop\n")
        s = self.chat(0)
        with mock.patch.object(serve.jev, "rank", return_value=[0.95]):
            serve.closed_triage_run()
        self.assertEqual(self.backlog(), "# Backlog\n- [ ] Finish the thing for the shop\n")
        self.assertIsNone(self.row(s))
        rec = self.log()[0]
        self.assertEqual((rec["reason"], rec["project"], rec["item"]),
                         ("Already on the repo board: Finish the thing for the shop", "repo", "Finish the thing for the shop"))
        t = self.chat(1)  # a different task is added
        with mock.patch.object(serve.jev, "rank", return_value=[0.2]):
            serve.closed_triage_run()
        self.assertIn("- [ ] Finish the thing {#", self.backlog())
        self.assertIsNone(self.row(t))


class Failures(Base):
    def test_failures_keep_chat_listed(self):
        # retried tomorrow: Jev error, no account, Claude fails, no JSON
        s = self.chat(0)
        self.ask_many.side_effect = serve.jev.JevError("timed out after 90s")
        serve.closed_triage_run()
        self.assertTrue(self.row(s)["reason"].startswith("Jev didn't answer"))
        self.assertNotIn("sorted", self.row(s))
        self.ask_many.side_effect = None
        with mock.patch.object(serve.board, "pick_account", return_value=(None, None)):
            serve.closed_triage_run()
        self.assertEqual(self.row(s)["reason"], "No account has room; tried again tomorrow.")
        self.assertNotIn("sorted", self.row(s))
        for answer in (None, "no json here", '{"project": "repo"}'):
            self.claude.return_value = answer
            serve.closed_triage_run()
            self.assertEqual(self.row(s)["reason"], "Claude gave no usable answer; tried again tomorrow.")
            self.assertNotIn("sorted", self.row(s))
        # kept and not retried
        for answer, reason in ((json.dumps({"project": "none", "item": "x"}), "No registered project fits this chat"),
                               (json.dumps({"project": "other", "item": "x"}), "No registered project fits this chat"),
                               (json.dumps({"project": "repo", "item": "x" * 2001}),
                                "The board refused the item: backlog item text is 2001 characters, over the 2000 cap; shorten it"),
                               (json.dumps({"project": "repo", "item": "Manual check: look at it"}),
                                "The board refuses an item that starts Manual check:"),
                               (json.dumps({"project": "repo", "item": "Done"}), "The board refused the item")):
            self.claude.return_value = answer
            t = self.chat(1)
            with mock.patch.object(serve.board, "flag_item", side_effect=lambda i: i == "Done"):
                serve.closed_triage_run()
            self.assertTrue(self.row(t)["reason"].startswith(reason[:40]), (answer, self.row(t)))
            self.assertTrue(self.row(t)["sorted"])
            serve.write_closed_chats([r for r in serve.read_closed_chats() if r["session"] != t])
        self.assertEqual(self.backlog(), "# Backlog\n")
        self.assertEqual(self.log(), [])
        # no transcript, or no user message
        u = self.chat(2, user=None)
        v = self.chat(3, user=())
        serve.closed_triage_run()
        self.assertEqual((self.row(u)["reason"], self.row(u)["sorted"]), ("Its transcript is missing.", True))
        self.assertEqual((self.row(v)["reason"], self.row(v)["sorted"]), ("The chat holds no message from you.", True))
        self.assertEqual(self.log(), [])

    def test_row_changed_mid_run_untouched(self):
        s = self.chat(0)
        t = self.chat(1)
        u = self.chat(2)

        def meanwhile(prompt, acc):
            sess = re.search(r"Trevor's messages", prompt) and self.current
            if sess == s:
                serve.dismiss_closed_chat(s)  # Trevor dismisses it while Claude works
            elif sess == t:
                self.chat(1, first="posted again by the closer", idle=9999)
            return json.dumps({"project": "repo", "item": f"Item for {sess[:8]}"})
        order = []
        real = serve.closed_triage_one

        def one(row):
            self.current = row["session"]
            order.append(row["session"])
            return real(row)
        self.claude.side_effect = meanwhile
        with mock.patch.object(serve, "closed_triage_one", side_effect=one):
            serve.closed_triage_run()
        self.assertEqual(set(order), {s, t, u})
        text = self.backlog()
        self.assertNotIn(f"Item for {s[:8]}", text)
        self.assertNotIn(f"Item for {t[:8]}", text)
        self.assertIn(f"Item for {u[:8]}", text)
        self.assertIsNone(self.row(s))
        self.assertEqual(self.row(t)["first"], "posted again by the closer")
        self.assertNotIn("reason", self.row(t))
        self.assertEqual(sorted(e["session"] for e in self.log()), sorted([s, u]))
        # a judged-then-changed row gets no verdict either
        w = self.chat(3)

        def jev_then_change(state, questions):
            self.chat(3, first="a different ask now, posted by the closer")
            return scores(money=0.9)
        self.ask_many.side_effect = jev_then_change
        serve.closed_triage_run()
        self.assertNotIn("reason", self.row(w))
        self.ask_many.side_effect = None
        # dismissed mid-run through the resolved path: not dropped twice
        x = self.chat(4)

        def resolved_then_gone(state, questions):
            serve.dismiss_closed_chat(x)
            return scores(resolved=0.9)
        self.ask_many.side_effect = resolved_then_gone
        serve.closed_triage_run()
        self.assertEqual([e["reason"] for e in self.log() if e["session"] == x], ["Dismissed by request"])


class Restore(Base):
    def test_every_dismiss_logged(self):
        s, t = self.chat(0, idle=10), self.chat(1, idle=20)
        row = self.row(s)
        self.assertEqual(serve.dismiss_closed_chat(s), (200, {"ok": True}))
        self.assertEqual(serve.dismiss_closed_chat(s)[0], 404)
        rec = self.log()[0]
        self.assertEqual((rec["session"], rec["reason"], rec["row"]), (s, "Dismissed by request", row))
        self.assertNotIn("project", rec)
        self.assertTrue(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d", rec["time"]))
        # the dismiss route
        server = serve.make_server(0)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        import urllib.request
        req = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}/api/closed-chats/dismiss", method="POST",
                                     data=json.dumps({"session": t}).encode(), headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as res:
            self.assertEqual(res.status, 200)
        self.assertEqual([e["reason"] for e in self.log()], ["Dismissed by request"] * 2)
        # triage dismisses through the same log
        u = self.chat(2)
        self.ask_many.return_value = scores(resolved=1.0)
        serve.closed_triage_run()
        self.assertEqual(self.log()[-1]["session"], u)

    def test_parked_chat_is_listed_at_once_and_never_judged(self):
        s = self.chat(0)
        row = self.row(s)
        self.assertEqual(serve.add_closed_chat({**row, "reason": " Parked: the smog plan "})[0], 200)
        self.assertEqual(self.row(s), {**row, "reason": "Parked: the smog plan", "sorted": True})
        self.ask_many.reset_mock()
        serve.closed_triage_run()
        self.ask_many.assert_not_called()
        self.assertEqual(self.row(s)["reason"], "Parked: the smog plan")
        serve.add_closed_chat({**row, "reason": " "})  # no reason: triage judges it as before
        self.assertEqual(self.row(s), row)

    def test_restore_brings_back_and_stays(self):
        s = self.chat(0)
        row = self.row(s)
        serve.dismiss_closed_chat(s)
        (self.dir / "continue-done.txt").write_text("other\n" + s + "\n")
        self.assertEqual(serve.restore_closed_chat(SESSIONS[7])[0], 404)
        self.assertEqual(serve.restore_closed_chat(5)[0], 404)
        self.assertEqual(serve.restore_closed_chat(s), (200, {"ok": True}))
        self.assertEqual(self.row(s), {**row, "sorted": True, "reason": "You brought it back"})
        self.assertEqual((self.dir / "continue-done.txt").read_text(), "other\n")
        self.assertEqual(serve.restore_closed_chat(s), (200, {"ok": True}))
        self.assertEqual(len([r for r in serve.read_closed_chats() if r["session"] == s]), 1)
        self.ask_many.reset_mock()
        serve.closed_triage_run()
        self.ask_many.assert_not_called()
        self.assertEqual(self.row(s)["reason"], "You brought it back")
        self.assertEqual(len(self.log()), 1)
        server = serve.make_server(0)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        import urllib.request
        req = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}/api/closed-chats/restore", method="POST",
                                     data=json.dumps({"session": SESSIONS[7]}).encode(), headers={"Content-Type": "application/json"})
        with self.assertRaises(Exception) as ctx:
            urllib.request.urlopen(req, timeout=60)
        self.assertEqual(ctx.exception.code, 404)
        ctx.exception.close()

    def test_dismissed_list(self):
        """Job 3444: one entry per dismissed session, its latest log line, newest first; a listed chat is left out."""
        s, t, u = (self.chat(n, idle=10 + n) for n in range(3))
        serve.drop_closed_chat(self.row(s), "first reason")
        serve.drop_closed_chat(self.row(t), "Filed to repo: Finish it", "repo", "Finish it")
        serve.restore_closed_chat(s)
        serve.drop_closed_chat(self.row(s), "second reason")
        serve.drop_closed_chat(self.row(u), "gone for u")
        serve.restore_closed_chat(u)
        before = {p.name: p.read_bytes() for p in self.dir.iterdir()}
        server = serve.make_server(0)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        import urllib.request
        with urllib.request.urlopen(f"http://127.0.0.1:{server.server_address[1]}/api/closed-chats/dismissed", timeout=60) as res:
            got = json.loads(res.read())
        stamps = [r["time"] for r in self.log()]
        self.assertEqual(got, [
            {"session": s, "dismissedAt": stamps[2], "reason": "second reason", "first": "do job number 0 for the shop please",
             "end": "**Action Needed**", "cwd": str(self.cwd)},
            {"session": t, "dismissedAt": stamps[1], "reason": "Filed to repo: Finish it",
             "first": "do job number 1 for the shop please", "end": "**Action Needed**", "cwd": str(self.cwd),
             "project": "repo", "item": "Finish it"}])
        self.assertEqual({p.name: p.read_bytes() for p in self.dir.iterdir()}, before)

    def test_dismissed_list_empty_and_bad_lines(self):
        self.assertEqual(serve.read_dismissed_chats(), [])
        self.dir.mkdir(parents=True, exist_ok=True)
        good = {"time": "2026-12-01T10:00:00", "session": SESSIONS[0], "reason": "ok", "row": {"session": SESSIONS[0]}}
        bad = ["not json", "[1]", '"text"', json.dumps({**good, "session": 5}), json.dumps({**good, "session": SESSIONS[1], "row": "x"}),
               json.dumps({**good, "session": SESSIONS[2], "row": {"first": "no session"}}),
               json.dumps({**good, "reason": "later but unusable", "row": {"session": 7}})]
        (self.dir / "closed-triage.log").write_text("\n".join([json.dumps(good), *bad]) + "\n")
        self.assertEqual(serve.read_dismissed_chats(), [{"session": SESSIONS[0], "dismissedAt": "2026-12-01T10:00:00",
                                                         "reason": "ok", "first": None, "end": None, "cwd": None}])


class CheckScript(unittest.TestCase):
    """closed_triage_check.py, the live check: 75 before the first finished run, 1 when a chat idle before it is unsorted."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        sys.path.insert(0, str(SKILL))
        import closed_triage_check
        self.check = closed_triage_check

    def write(self, state=None, rows=None):
        if state is not None:
            (self.folder / "closed-triage.json").write_text(json.dumps(state))
        if rows is not None:
            (self.folder / "closed-chats.json").write_text(json.dumps(rows))

    def test_exit_codes(self):
        run = lambda: self.check.main(now=NOW, folder=self.folder)
        self.assertEqual(run(), 75)
        self.write({"last_try": NOW - 100}, [])
        self.assertEqual(run(), 75, "a started run that has not finished is not yet")
        state = {"last_start": NOW - 3600, "last_done": NOW - 3000}
        self.write(state, [{"session": "a", "idleSince": NOW - 7200, "sorted": True}, {"session": "b", "idleSince": NOW - 100}])
        self.assertEqual(run(), 0, "a chat closed after the run started is not due yet")
        self.write(state, [{"session": "c", "idleSince": NOW - 7200, "reason": "retry tomorrow"}])
        self.assertEqual(run(), 1)
        self.write({"last_start": NOW - 3 * DAY, "last_done": NOW - 3 * DAY + 60}, [])
        self.assertEqual(run(), 1, "no run for over 48 h")


if __name__ == "__main__":
    unittest.main()
