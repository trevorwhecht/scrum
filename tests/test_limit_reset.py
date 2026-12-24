"""Job 3115: limit_reset.use_free_reset drives `/limit-reset` in an interactive claude on a pty. A fake claude script
replays tests/fixture/limit-reset-dialog.txt (sections `=== name`) in a real pty and records the keys it receives."""
import json, os, sys, tempfile, textwrap, time, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "trevskills-scrum"))
os.environ["SCRUM_MUTE"] = "1"
import board  # noqa: E402
import limit_reset  # noqa: E402

FIXTURE = ROOT / "tests" / "fixture" / "limit-reset-dialog.txt"
FAKE = textwrap.dedent('''
    import json, os, sys, time, tty
    tty.setraw(0)
    mode, log, fixture, pidfile = sys.argv[1:5]
    open(pidfile, "w").write(str(os.getpid()))
    sections, name = {}, None
    for line in open(fixture, encoding="utf-8").read().splitlines():
        if line.startswith("==="):
            name = line[3:].strip(); sections[name] = []
        elif name:
            sections[name].append(line)
    show = lambda n: (sys.stdout.write("\\r\\n".join(sections[n]) + "\\r\\n"), sys.stdout.flush())
    def key(n):
        k = os.read(0, 100).decode()
        if n == 1 and k == "/limit-reset":
            k += os.read(0, 10).decode()
        open(log, "a").write(json.dumps(k) + "\\n")
        return k
    if mode == "trust":
        print("Do you trust this folder?\\n 1. Yes, I trust this folder"); sys.stdout.flush(); time.sleep(30)
    if mode == "closed":
        sys.exit(0)
    show("prompt")
    if mode == "hang":
        time.sleep(300)
    key(1)
    if mode == "other":
        print("Delete every file?\\n 1. Yes, delete\\n 2. No"); sys.stdout.flush(); time.sleep(30)
    if mode == "noweekly":
        sections["picker"] = [l for l in sections["picker"] if "Weekly" not in l]
    if mode == "fable":
        sections["confirm"] = [l.replace("weekly reset", "Fable reset") for l in sections["confirm"]]
    show("picker")
    key(2)
    show("confirm")
    key(3)
    show("used")
    time.sleep(30)
''')


class UseFreeResetTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "fake.py").write_text(FAKE)
        self.log, self.pidfile = self.tmp / "keys.log", self.tmp / "pid"
        self.acc = board.Account("main", self.tmp / ".claude", None)
        p = mock.patch.object(limit_reset.board, "account_env", return_value=dict(os.environ))
        p.start()
        self.addCleanup(p.stop)
        q = mock.patch.object(limit_reset, "IDLE_S", 1.0)
        q.start()
        self.addCleanup(q.stop)

    def run_fake(self, mode, timeout=60):
        argv = [sys.executable, str(self.tmp / "fake.py"), mode, str(self.log), str(FIXTURE), str(self.pidfile)]
        return limit_reset.use_free_reset(self.acc, argv=argv, timeout=timeout)

    def keys(self):
        return [json.loads(l) for l in self.log.read_text().splitlines()] if self.log.exists() else []

    def gone(self):
        pid = int(self.pidfile.read_text())
        deadline = time.time() + 30
        while time.time() < deadline:
            try:
                os.kill(pid, 0)
            except OSError:
                return True
            time.sleep(0.1)
        return False

    def test_use_free_reset_walks_the_dialog_fixture(self):
        self.assertIsNone(self.run_fake("ok"))
        self.assertEqual(self.keys(), ["/limit-reset\r", "1", "1"])
        self.assertTrue(self.gone())

    def test_use_free_reset_unknown_screen_never_confirms(self):
        cases = {"trust": "folder trust", "other": "unknown screen", "noweekly": "no weekly", "fable": "not the weekly",
                 "closed": "closed"}
        for mode, word in cases.items():
            with self.subTest(mode=mode):
                self.log.unlink(missing_ok=True)
                why = self.run_fake(mode)
                self.assertIn(word, why)
                if mode in ("trust", "closed"):
                    self.assertEqual(self.keys(), [])
                if mode == "noweekly":
                    self.assertEqual(self.keys(), ["/limit-reset\r"])
                if mode == "fable":
                    self.assertEqual(self.keys(), ["/limit-reset\r", "1"])
                if self.pidfile.exists():
                    self.assertTrue(self.gone())

    def test_use_free_reset_timeout_kills_child(self):
        why = self.run_fake("hang", timeout=2)
        self.assertIn("timed out", why)
        self.assertEqual(self.keys(), [])
        self.assertTrue(self.gone())

    def test_use_free_reset_refuses_real_claude_under_unittest(self):
        self.assertIn("refused", limit_reset.use_free_reset(self.acc))

    def test_squash_strips_ansi_and_whitespace(self):
        self.assertEqual(limit_reset.squash("\x1b[1mReset\x1b[0m \n used"), "Resetused")


if __name__ == "__main__":
    unittest.main()
