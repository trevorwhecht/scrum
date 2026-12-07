"""Closed chats (job 1832): serve.py stores unresolved idle chats the closer reports, lists them, resumes or dismisses
them; dashboard.html shows them in a header block."""
import json, os, shlex, shutil, subprocess, sys, tempfile, threading, time, unittest, urllib.error, urllib.request
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum"
sys.path.insert(0, str(SKILL))
import serve  # noqa: E402

S1 = "11111111-2222-3333-4444-555555555555"
S2 = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.cwd = self.home / "proj"
        self.cwd.mkdir()
        home = mock.patch.object(Path, "home", return_value=self.home)
        play = mock.patch.object(serve.board, "play")
        home.start()
        self.play = play.start()
        self.addCleanup(home.stop)
        self.addCleanup(play.stop)
        self.store = self.home / ".claude" / "trevskills-scrum" / "closed-chats.json"

    def body(self, **kw):
        return {"session": S1, "configDir": str(self.home / ".claude"), "cwd": str(self.cwd), "status": "question",
                "first": "do the thing", "end": "which one?", "idleSince": 100, **kw}


class Post(Base):
    def test_stores_plays_and_replaces(self):
        self.assertEqual(serve.add_closed_chat(self.body())[0], 200)
        self.assertEqual(serve.add_closed_chat(self.body(end="changed"))[0], 200)
        rows = json.loads(self.store.read_text())
        self.assertEqual([(r["session"], r["end"]) for r in rows], [(S1, "changed")])
        self.assertEqual(self.play.call_count, 2)

    def test_rejects_bad_fields_and_stores_nothing(self):
        for bad in ({"session": "nope"}, {"session": 5}, {"configDir": str(self.home / ".claude-other")},
                    {"configDir": "/tmp"}, {"cwd": str(self.home / "missing")}, {"cwd": None},
                    {"cwd": str(self.cwd / "f")}):
            (self.cwd / "f").write_text("x")
            self.assertEqual(serve.add_closed_chat(self.body(**bad))[0], 400, bad)
        self.assertFalse(self.store.exists())
        self.play.assert_not_called()


class Get(Base):
    def test_newest_first(self):
        serve.add_closed_chat(self.body(idleSince=100))
        serve.add_closed_chat(self.body(session=S2, idleSince=200))
        self.assertEqual([r["session"] for r in serve.read_closed_chats()], [S2, S1])


class Dismiss(Base):
    def test_removes_and_lists_in_continue_done(self):
        serve.add_closed_chat(self.body())
        self.assertEqual(serve.dismiss_closed_chat(S1)[0], 200)
        self.assertEqual(serve.read_closed_chats(), [])
        self.assertEqual((self.home / ".claude" / "trevskills-scrum" / "continue-done.txt").read_text(), S1 + "\n")
        self.assertEqual(serve.dismiss_closed_chat(S1)[0], 404)


class Resume(Base):
    """Resume opens a 2x2 Ghostty grid (ghostty-grid.applescript); an entry leaves the list only once its pane printed ok."""
    ALL_OK = "ok 1\nok 2\nok 3\nok 4"

    def setUp(self):
        super().setUp()
        rows = [[name, str(self.home / d), None] for name, d in (("main", ".claude"), ("owa", ".claude-owa"))]
        for _, d, _ in rows:
            Path(d).mkdir(exist_ok=True)
        env = mock.patch.dict(os.environ, {"SCRUM_ACCOUNTS": json.dumps(rows)})
        env.start()
        self.addCleanup(env.stop)
        pick = mock.patch.object(serve.board, "pick_account", return_value=(None, None))  # no room: the chat's own
        self.pick = pick.start()
        self.addCleanup(pick.stop)

    def grid(self, outs):
        """Patches run_terminal; each call answers with the next of outs (a stdout string, or a (code, obj) failure)."""
        calls, outs = [], iter(outs)

        def run(tries):
            calls.append(tries[0][0])
            o = next(outs)
            return o if isinstance(o, tuple) else (200, {"message": tries[0][1], "out": o})
        return mock.patch.object(serve, "run_terminal", side_effect=run), calls

    def chat_line(self, cwd, session, config=None):
        env = ["env", *([] if config else ["-u", "CLAUDE_CONFIG_DIR"]), "CLAUDE_NOTIFIER_DISABLE=1", "FORCE_COLOR=2",
               "COLORTERM=", *([f"CLAUDE_CONFIG_DIR={config}"] if config else [])]
        return ["cd", "--", str(cwd), "&&", *env, serve.CLAUDE, "--resume", session]

    def shells(self, n):
        return [str(self.home / "Developer" / "home"), ""] * n

    def assert_grid(self, argv, chats, pad):
        """argv is the grid script with these (cwd, session, config) chats in pane order, then pad login shells."""
        self.assertEqual(argv[:2], ["osascript", str(SKILL / "ghostty-grid.applescript")])
        groups = argv[2:]
        self.assertEqual(len(groups), 8)
        for i, (cwd, session, config) in enumerate(chats):
            self.assertEqual(groups[2 * i], str(cwd))
            self.assertEqual(shlex.split(groups[2 * i + 1]), self.chat_line(cwd, session, config))
        self.assertEqual(groups[2 * len(chats):], self.shells(pad))

    def test_resume_grid_one_chat(self):
        serve.add_closed_chat(self.body())
        patch, calls = self.grid([self.ALL_OK])
        with patch:
            self.assertEqual(serve.resume_closed_chat(S1), (200, {"message": "Chat reopened in a new Ghostty window."}))
        self.assertEqual(len(calls), 1)
        self.assert_grid(calls[0], [(self.cwd, S1, None)], 3)  # main account: no CLAUDE_CONFIG_DIR
        self.assertEqual(serve.read_closed_chats(), [])
        owa = str(self.home / ".claude-owa")
        serve.add_closed_chat(self.body(configDir=owa))
        patch, calls = self.grid(["ok 1"])
        with patch:
            self.assertEqual(serve.resume_closed_chat(S1)[0], 200)
        self.assert_grid(calls[0], [(self.cwd, S1, owa)], 3)
        self.assertEqual(serve.read_closed_chats(), [])

    def test_resume_takes_the_account_with_room(self):
        owa = str(self.home / ".claude-owa")
        for last_ran, picked, want in ((owa, "main", None), (str(self.home / ".claude"), "owa", owa)):
            self.pick.return_value = (picked, None)
            serve.add_closed_chat(self.body(configDir=last_ran))
            patch, calls = self.grid(["ok 1"])
            with patch:
                self.assertEqual(serve.resume_closed_chat(S1)[0], 200)
            self.assert_grid(calls[0], [(self.cwd, S1, want)], 3)

    def test_no_room_skips_an_own_account_that_is_limited(self):
        owa = self.home / ".claude-owa"
        (owa / "limit_until").write_text(str(int(time.time()) + 3600))
        serve.add_closed_chat(self.body(configDir=str(owa)))
        patch, calls = self.grid(["ok 1"])
        with patch:
            self.assertEqual(serve.resume_closed_chat(S1)[0], 200)
        self.assert_grid(calls[0], [(self.cwd, S1, None)], 3)

    def test_resume_quotes_odd_cwd(self):
        odd = self.home / "it's $(x) -n"
        odd.mkdir()
        serve.add_closed_chat(self.body(cwd=str(odd)))
        patch, calls = self.grid(["ok 1"])
        with patch:
            serve.resume_closed_chat(S1)
        self.assertEqual(shlex.split(calls[0][3])[:4], ["cd", "--", str(odd), "&&"])

    def test_resume_failure_keeps_entry(self):
        self.assertEqual(serve.resume_closed_chat(S1), (404, {"error": "no such closed chat"}))
        serve.add_closed_chat(self.body())
        patch, _ = self.grid([(500, {"error": "couldn't open the terminal"}), "ok 2\nok 3\nok 4", "ok 11"])
        with patch:
            self.assertEqual(serve.resume_closed_chat(S1), (500, {"error": "couldn't open the terminal"}))
            self.assertEqual(serve.resume_closed_chat(S1), (500, {"error": "The chat didn't open; it stays listed."}))
            self.assertEqual(serve.resume_closed_chat(S1)[0], 500)
        self.assertEqual([r["session"] for r in serve.read_closed_chats()], [S1])

    def five(self, n=5):
        """n chats, each in its own folder, the newest (pane 1) first. Returns [(cwd, session, config)] in pane order."""
        out = []
        for i in range(n):
            cwd = self.home / f"p{i}"
            cwd.mkdir()
            session = f"{i:08d}-2222-3333-4444-555555555555"
            config = str(self.home / ".claude-owa") if i % 2 else None
            serve.add_closed_chat(self.body(session=session, cwd=str(cwd), idleSince=1000 - i,
                                            configDir=config or str(self.home / ".claude")))
            out.append((cwd, session, config))
        return out

    def test_resume_all_five_chats_two_windows(self):
        chats = self.five()
        patch, calls = self.grid([self.ALL_OK, self.ALL_OK])
        with patch:
            self.assertEqual(serve.resume_all_closed_chats(), (200, {"message": "5 chats reopened in 2 Ghostty windows."}))
        self.assertEqual(len(calls), 2)
        self.assert_grid(calls[0], chats[:4], 0)
        self.assert_grid(calls[1], chats[4:], 3)
        self.assertEqual(serve.read_closed_chats(), [])

    def test_resume_all_partial_failure(self):
        chats = self.five(6)
        patch, calls = self.grid(["ok 1\nok 3\nok 4", (500, {"error": "couldn't open the terminal"})])
        with patch:
            self.assertEqual(serve.resume_all_closed_chats(), (500, {"error": "3 of 6 chats didn't open; they stay listed."}))
        self.assertEqual(len(calls), 2)
        self.assertEqual([r["session"] for r in serve.read_closed_chats()], [chats[1][1], chats[4][1], chats[5][1]])

    def test_resume_all_empty(self):
        with mock.patch.object(serve, "run_terminal") as rt:
            self.assertEqual(serve.resume_all_closed_chats(), (404, {"error": "no closed chats"}))
        rt.assert_not_called()

    def test_resume_all_route(self):
        server = serve.make_server(0)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)

        def post():
            r = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}/api/closed-chats/resume-all", method="POST",
                                       data=b"{}", headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(r, timeout=60) as res:
                    return res.status, json.loads(res.read())
            except urllib.error.HTTPError as e:
                with e:
                    return e.code, json.loads(e.read())
        self.assertEqual(post(), (404, {"error": "no closed chats"}))
        serve.add_closed_chat(self.body())
        patch, calls = self.grid(["ok 1"])
        with patch:
            self.assertEqual(post(), (200, {"message": "1 chat reopened in 1 Ghostty window."}))
        self.assertEqual(len(calls), 1)
        self.assertEqual(serve.read_closed_chats(), [])


class Dashboard(unittest.TestCase):
    def test_render(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not on PATH")
        text = (SKILL / "dashboard.html").read_text()
        src = text[text.index("function closedChatsHtml("):text.index("function renderClosedChats(")]
        script = ("const esc = s => String(s ?? '').replace(/[&<>\"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','\"':'&quot;',\"'\":'&#39;'}[c]));"
                  "let closedErr = ''; const closedBusy = new Set();" + src +
                  "console.log(JSON.stringify([closedChatsHtml([]), closedChatsHtml([{session:'s1',status:'question',first:'<b>ask</b>',end:'which?',idleSince:100}])]));")
        none, one = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(none, "")
        self.assertIn("&lt;b&gt;ask&lt;/b&gt;", one)
        for want in ('data-act="resume">Resume<', 'data-act="dismiss">Dismiss<', "which?", "question", "idle since"):
            self.assertIn(want, one)

    def test_failed_click_reenables_button(self):
        """A failed Resume or Dismiss whose error leaves the markup unchanged re-enables its button (job 1833)."""
        node = shutil.which("node")
        if not node:
            self.skipTest("node not on PATH")
        text = (SKILL / "dashboard.html").read_text()
        start = text.index('$("closedChats")?.addEventListener("click"')
        src = text[start:text.index("async function loadRouting(", start)]
        script = ("let handler; const $ = () => ({addEventListener: (t, f) => { handler = f; }});"
                  "let closedErr = '', renders = 0; const closedBusy = new Set();"
                  "const post = async () => { const e = new Error('boom'); e.status = 500; throw e; };"
                  "const getJson = async () => [{session: 's1'}];"
                  "const renderClosedChats = () => { renders++; };" + src +
                  "const card = {dataset: {session: 's1'}};"
                  "const b = {dataset: {act: 'resume'}, disabled: false, closest: () => card};"
                  "(async () => { await handler({target: {closest: () => b}});"
                  "console.log(JSON.stringify({disabled: b.disabled, err: closedErr, renders})); })();")
        out = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, {"disabled": False, "err": "boom", "renders": 1})


if __name__ == "__main__":
    unittest.main()
