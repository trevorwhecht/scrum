"""Closed chats (job 1832): serve.py stores unresolved idle chats the closer reports, lists them, resumes or dismisses
them; the Chats dialog's Open top 4 opens the 4 Jev ranks highest among the chats left for Trevor (jobs 2412, 3259)."""
import json, os, shlex, subprocess, sys, tempfile, threading, time, unittest, urllib.error, urllib.request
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

    def leave(self, *sessions, reason="Needs you: spends money"):
        """Give the stored rows (all, or the named sessions) a triage reason, as closed_triage leaves a chat for Trevor."""
        rows = serve.read_closed_chats()
        serve.write_closed_chats([{**r, "reason": reason, "sorted": True} if not sessions or r["session"] in sessions else r
                                  for r in rows])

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


class GridBase(Base):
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

    def five(self, n=5):
        """n chats, each in its own folder, the newest (pane 1) first. Returns [(cwd, session, config)] in pane order."""
        out = []
        for i in range(n):
            cwd = self.home / f"p{i}"
            cwd.mkdir()
            session = f"{i:08d}-2222-3333-4444-555555555555"
            config = str(self.home / ".claude-owa") if i % 2 else None
            serve.add_closed_chat(self.body(session=session, cwd=str(cwd), idleSince=1000 - i, first=f"ask {i}", end=f"end {i}",
                                            configDir=config or str(self.home / ".claude")))
            out.append((cwd, session, config))
        self.leave()
        return out


class Resume(GridBase):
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


QUERY = "Which unfinished chat does Trevor most need to get back to now"
INSTRUCTION = ("Item {i} has something waiting on Trevor that matters: a customer, an order, money owed or due, a deadline, "
               "or a decision or question he asked that is still unanswered")


def post_route(server, route):
    r = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}{route}", method="POST",
                               data=b"{}", headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=60) as res:
            return res.status, json.loads(res.read())
    except urllib.error.HTTPError as e:
        with e:
            return e.code, json.loads(e.read())


class ResumeTop(GridBase):
    """The dashboard's Chats button (job 2412): Jev ranks the stored chats and the top 4 open in one 2x2 window."""

    def rank(self, **kw):
        patch = mock.patch.object(serve.jev, "rank", **kw)
        rank = patch.start()
        self.addCleanup(patch.stop)
        return rank

    def test_top_four_by_jev_score(self):
        chats = self.five(6)
        rank = self.rank(return_value=[0.1, 0.9, 0.5, 0.9, 0.2, 0.7])  # chats 1 and 3 tie: 1 is newer
        patch, calls = self.grid([self.ALL_OK])
        with patch:
            self.assertEqual(serve.resume_top_closed_chats(), (200, {"message": "4 chats reopened in 1 Ghostty window."}))
        self.assertEqual(len(calls), 1)
        self.assert_grid(calls[0], [chats[i] for i in (1, 3, 5, 2)], 0)
        self.assertEqual([r["session"] for r in serve.read_closed_chats()], [chats[0][1], chats[4][1]])
        self.assertEqual(rank.call_count, 1)
        self.assertEqual(rank.call_args, mock.call(QUERY, [f"question\nask {i}\nend {i}" for i in range(6)], INSTRUCTION))

    def test_jev_error_falls_back_to_newest(self):
        chats = self.five(6)
        self.rank(side_effect=serve.jev.JevError("timed out after 90s"))
        patch, calls = self.grid([self.ALL_OK])
        with patch:
            self.assertEqual(serve.resume_top_closed_chats(),
                             (200, {"message": "4 chats reopened in 1 Ghostty window. (Jev unavailable: newest 4)"}))
        self.assertEqual(len(calls), 1)
        self.assert_grid(calls[0], chats[:4], 0)
        self.assertEqual([r["session"] for r in serve.read_closed_chats()], [chats[4][1], chats[5][1]])

    def test_fewer_than_four_one_window(self):
        chats = self.five(2)
        self.rank(return_value=[0.2, 0.8])
        patch, calls = self.grid(["ok 1\nok 2"])
        with patch:
            self.assertEqual(serve.resume_top_closed_chats(), (200, {"message": "2 chats reopened in 1 Ghostty window."}))
        self.assertEqual(len(calls), 1)
        self.assert_grid(calls[0], [chats[1], chats[0]], 2)
        self.assertEqual(serve.read_closed_chats(), [])

    def test_partial_failure_keeps_chat(self):
        chats = self.five(6)
        self.rank(return_value=[0.6, 0.5, 0.4, 0.3, 0.2, 0.1])
        patch, calls = self.grid(["ok 1\nok 3\nok 4"])
        with patch:
            self.assertEqual(serve.resume_top_closed_chats(), (500, {"error": "1 of 4 chats didn't open; they stay listed."}))
        self.assertEqual(len(calls), 1)
        self.assertEqual([r["session"] for r in serve.read_closed_chats()], [chats[1][1], chats[4][1], chats[5][1]])

    def test_route_empty_and_one(self):
        server = serve.make_server(0)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        rank = self.rank(return_value=[0.5])
        with mock.patch.object(serve, "run_terminal") as rt:
            self.assertEqual(post_route(server, "/api/closed-chats/resume-top"), (404, {"error": "no closed chats"}))
        rt.assert_not_called()
        rank.assert_not_called()
        serve.add_closed_chat(self.body())
        with mock.patch.object(serve, "run_terminal") as rt:  # stored but not triaged yet: no reason, never opened
            self.assertEqual(post_route(server, "/api/closed-chats/resume-top"), (404, {"error": "no closed chats"}))
        rt.assert_not_called()
        self.leave()
        patch, calls = self.grid(["ok 1"])
        with patch:
            self.assertEqual(post_route(server, "/api/closed-chats/resume-top"),
                             (200, {"message": "1 chat reopened in 1 Ghostty window."}))
        self.assertEqual(len(calls), 1)
        self.assertEqual(serve.read_closed_chats(), [])

    def test_rows_without_a_reason_are_never_ranked_or_opened(self):
        chats = self.five(3)
        serve.add_closed_chat(self.body(idleSince=5000))  # newest, not triaged yet
        patch, calls = self.grid(["ok 1\nok 2\nok 3"])
        with patch, mock.patch.object(serve.jev, "rank", return_value=[0.1, 0.2, 0.3]) as rank:
            self.assertEqual(serve.resume_top_closed_chats()[0], 200)
        self.assertEqual(len(rank.call_args[0][1]), 3)
        self.assert_grid(calls[0], [chats[2], chats[1], chats[0]], 1)
        self.assertEqual([r["session"] for r in serve.read_closed_chats()], [S1])

    def test_resume_all_removed(self):
        self.assertFalse(hasattr(serve, "resume_all_closed_chats"))
        server = serve.make_server(0)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        serve.add_closed_chat(self.body())
        with mock.patch.object(serve, "run_terminal") as rt:
            self.assertEqual(post_route(server, "/api/closed-chats/resume-all")[0], 404)
        rt.assert_not_called()
        self.assertEqual(len(serve.read_closed_chats()), 1)


class OpenChats(GridBase):
    """A stored chat already open in another pane is never opened a second time (job 2442)."""

    def setUp(self):
        super().setUp()
        self.commands = {}  # pid -> what ps says it runs
        ps = mock.patch.object(serve.subprocess, "run", side_effect=lambda argv, **kw: subprocess.CompletedProcess(
            argv, 0, stdout=self.commands.get(int(argv[-1]), "") + "\n"))
        ps.start()
        self.addCleanup(ps.stop)

    def open_session(self, session, config=".claude", kind="interactive", command="/opt/homebrew/bin/claude", pid=None):
        """A session file under the mocked home; pid defaults to this test process, which is alive."""
        pid = pid or os.getpid()
        d = self.home / config / "sessions"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{session}.json").write_text(json.dumps({"pid": pid, "sessionId": session, "kind": kind}))
        self.commands[pid] = command

    def test_helper_counts_only_live_interactive_claude(self):
        self.open_session(S1, ".claude")
        self.open_session(S2, ".claude-owa")
        self.assertEqual(serve.open_chat_sessions(), {S1, S2})
        self.open_session(S1, kind="sdk-cli")
        self.assertEqual(serve.open_chat_sessions(), {S2})
        self.open_session(S1, pid=os.getppid(), command="/bin/zsh")  # pid reused by another program
        self.assertEqual(serve.open_chat_sessions(), {S2})
        self.open_session(S1, pid=2 ** 22 + 12345)  # no such pid
        self.assertEqual(serve.open_chat_sessions(), {S2})

    def test_resume_of_an_open_chat_is_409_and_opens_nothing(self):
        serve.add_closed_chat(self.body())
        self.open_session(S1)
        patch, calls = self.grid([self.ALL_OK])
        with patch:
            self.assertEqual(serve.resume_closed_chat(S1), (409, {"error": "That chat is already open in another window."}))
        self.assertEqual(calls, [])
        self.assertEqual([r["session"] for r in serve.read_closed_chats()], [S1])

    def test_resume_top_skips_open_chats_and_keeps_them_listed(self):
        chats = self.five(3)
        self.open_session(chats[0][1])
        patch, calls = self.grid(["ok 1\nok 2"])
        with patch, mock.patch.object(serve.jev, "rank", return_value=[0.5, 0.9]) as rank:
            self.assertEqual(serve.resume_top_closed_chats(), (200, {"message": "2 chats reopened in 1 Ghostty window."}))
        self.assert_grid(calls[0], [chats[2], chats[1]], 2)
        self.assertEqual([r["session"] for r in serve.read_closed_chats()], [chats[0][1]])
        self.assertEqual(len(rank.call_args[0][1]), 2)

    def test_resume_top_with_every_chat_open_is_409_before_jev(self):
        for _, session, _ in self.five(2):
            self.open_session(session)
        with mock.patch.object(serve.jev, "rank") as rank, mock.patch.object(serve, "run_terminal") as rt:
            self.assertEqual(serve.resume_top_closed_chats(), (409, {"error": "Every listed chat is already open."}))
        rank.assert_not_called()
        rt.assert_not_called()
        self.assertEqual(len(serve.read_closed_chats()), 2)


if __name__ == "__main__":
    unittest.main()
