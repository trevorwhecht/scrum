"""Closed chats (job 1832): serve.py stores unresolved idle chats the closer reports, lists them, resumes or dismisses
them; dashboard.html shows them in a header block."""
import json, shutil, subprocess, sys, tempfile, unittest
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
    def run_resume(self, **kw):
        serve.add_closed_chat(self.body(**kw))
        with mock.patch.object(serve, "run_terminal", return_value=(200, {"message": "m"})) as rt:
            res = serve.resume_closed_chat(S1)
        return res, rt.call_args.args[0][0][0] if rt.called else None

    def test_main_account_has_no_config_dir(self):
        res, argv = self.run_resume()
        self.assertEqual(res[0], 200)
        self.assertEqual(argv[-2:], ["--resume", S1])
        self.assertIn(str(self.cwd), argv)
        self.assertFalse([w for w in argv if w.startswith("CLAUDE_CONFIG_DIR=")])
        self.assertEqual(serve.read_closed_chats(), [])

    def test_owa_passes_config_dir(self):
        owa = str(self.home / ".claude-owa")
        _, argv = self.run_resume(configDir=owa)
        self.assertIn(f"CLAUDE_CONFIG_DIR={owa}", argv)
        self.assertEqual(argv[-2:], ["--resume", S1])

    def test_unknown_is_404_and_failed_open_keeps_entry(self):
        self.assertEqual(serve.resume_closed_chat(S1)[0], 404)
        serve.add_closed_chat(self.body())
        with mock.patch.object(serve, "run_terminal", return_value=(500, {"error": "x"})):
            self.assertEqual(serve.resume_closed_chat(S1)[0], 500)
        self.assertEqual(len(serve.read_closed_chats()), 1)


class Dashboard(unittest.TestCase):
    def test_render(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not on PATH")
        text = (SKILL / "dashboard.html").read_text()
        src = text[text.index("function closedChatsHtml("):text.index("function renderClosedChats(")]
        script = ("const esc = s => String(s ?? '').replace(/[&<>\"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','\"':'&quot;',\"'\":'&#39;'}[c]));"
                  "let closedErr = '';" + src +
                  "console.log(JSON.stringify([closedChatsHtml([]), closedChatsHtml([{session:'s1',status:'question',first:'<b>ask</b>',end:'which?',idleSince:100}])]));")
        none, one = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(none, "")
        self.assertIn("&lt;b&gt;ask&lt;/b&gt;", one)
        for want in ('data-act="resume">Resume<', 'data-act="dismiss">Dismiss<', "which?", "question", "idle since"):
            self.assertIn(want, one)


if __name__ == "__main__":
    unittest.main()
