import io, json, os, re, shlex, subprocess, sys, tempfile, threading, time, unittest  # noqa: E401
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parents[1] / "skills" / "trevskills-scrum"
sys.path.insert(0, str(SKILL))
import jev, mcp_bridge, task_size  # noqa: E401,E402


class Base(unittest.TestCase):
    """Every test stubs jev.ask, so none reaches the real Jev: self.asked holds the calls, self.score the answer."""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.asked, self.score = [], 0.1
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for name in ("SCRUM_SIZE_JEV", "SCRUM_DIRECT_TASKS"):
            os.environ.pop(name, None)

        def fake(state, questions, timeout=jev.TIMEOUT, key=None):
            self.asked.append((state, questions, timeout))
            if isinstance(self.score, BaseException):
                raise self.score
            return {q: {"type": "noul", "noul": self.score} for q in questions}
        patch = mock.patch.object(jev, "ask", side_effect=fake)
        patch.start()
        self.addCleanup(patch.stop)

    def size(self, text, **kw):
        return task_size.sort_ask(self.root, text, **kw)[0]


class RiskTest(Base):
    def assert_risk(self, *texts):
        self.score = 0.99
        for text in texts:
            with self.subTest(text=text):
                self.assertEqual(task_size.sort_ask(self.root, text), ("build", None, {}))
        self.assertEqual(self.asked, [])

    def test_risk_schema(self):
        self.assert_risk("play Schema by Pink Floyd on spotify", "check the migration on order 560",
                         "show the Prisma models", "list the database tables", "add a db column", "what are the DB indexes",
                         "Migrate the orders", "count the database fields", "which database indices exist",
                         "Lane: task\nrun the migrations")

    def test_risk_money(self):
        self.assert_risk("play Money by Pink Floyd on spotify", "check the refund on order 560", "show payments",
                         "did Sam pay", "list prices", "what is our pricing", "count payouts", "find the Stripe fee",
                         "show invoices", "list charges", "is checkout up")

    def test_risk_auth(self):
        self.assert_risk("play Password by Nobody on spotify", "check the login on order 560", "why can't Sam log in",
                         "did Sam sign in", "list auth errors", "show authentication", "who has authorization",
                         "find the OAuth app", "list permissions", "Sign-in is down")

    def test_risk_customer_page(self):
        self.assert_risk("play Storefront by Nobody on spotify", "check the website for order 560",
                         "is the customer-facing page up", "show the public pages", "look up the home page",
                         "count landing pages", "open the product page", "is onewitharts.com up", "show websites")

    def test_risk_whole_words_only(self):
        self.score = 0.99
        self.assertEqual(self.size("list the books by that author"), "quick")


REGISTRY = SKILL / "direct-tasks.json"


def connector_names():
    return [n for n in mcp_bridge.TOOLS if n in ("print_ink_label", "open_order") or n.startswith(("sonos_", "spotify_"))]


class RegistryTest(Base):
    def test_registry_matches_connector_tools(self):
        entries = json.loads(REGISTRY.read_text())
        names = [e["name"] for e in entries]
        self.assertEqual(len(names), len(set(names)))
        covered = set()
        for e in entries:
            with self.subTest(entry=e["name"]):
                self.assertTrue(e["patterns"])
                for pattern in e["patterns"]:
                    re.compile(pattern)
                self.assertTrue(0 < e["timeout"] <= 15)
                self.assertTrue(all(isinstance(c, str) for c in e["command"]))
                self.assertEqual(e["command"][:3], ["{python}", "{here}/task_size.py", "tool"])
                tool = e["command"][3]
                covered.add(tool)
                _, _, properties, required, _ = mcp_bridge.TOOLS[tool]
                keys = dict(c.split("=", 1) for c in e["command"][4:])
                self.assertLessEqual(set(keys), set(properties))
                self.assertLessEqual(set(required), set(keys))
                for key in required:
                    self.assertNotIn("?}", keys[key])
        self.assertIn("sonos_pause", connector_names())
        self.assertEqual(covered, set(connector_names()))


class ToolRunnerTest(Base):
    def run_tool(self, tool, *pairs, stub=None):
        out, err = io.StringIO(), io.StringIO()
        patched = {tool: (stub, *mcp_bridge.TOOLS[tool][1:])} if stub else {}
        with mock.patch.dict(mcp_bridge.TOOLS, patched), redirect_stdout(out), redirect_stderr(err):
            code = task_size.main(["tool", tool, *pairs])
        return code, out.getvalue(), err.getvalue()

    def test_tool_runner(self):
        got = []

        def stub(a):
            got.append(a)
            return "set."
        self.assertEqual(self.run_tool("sonos_volume", "room=Living Room", "level=20", stub=stub)[:2], (0, "set.\n"))
        self.assertEqual(got, [{"room": "Living Room", "level": 20}])
        self.assertIs(type(got[0]["level"]), int)
        code, out, _ = self.run_tool("sonos_rooms", stub=lambda a: [{"room": "Office"}])
        self.assertEqual((code, json.loads(out)), (0, [{"room": "Office"}]))

        def refuse(a):
            raise mcp_bridge.ToolError("no room 'x'")
        self.assertEqual(self.run_tool("sonos_pause", "room=x", stub=refuse), (1, "", "no room 'x'\n"))
        code, _, err = self.run_tool("sonos_volume", "room=a", "level=loud", stub=stub)
        self.assertEqual((code, len(got)), (1, 1))
        self.assertIn("whole number", err)
        self.run_tool("open_order", "order=560", "mac=Shop", stub=stub)
        self.assertEqual(got[-1], {"order": "560", "mac": "shop"})
        for name in ("message_send", "send_me_text", "scrum_add"):
            with self.subTest(name=name):
                sent = []
                self.assertEqual(self.run_tool(name, "message=hi", stub=lambda a: sent.append(a) or "")[0], 2)
                self.assertEqual(sent, [])
        self.assertEqual(self.run_tool("sonos_nope")[0], 2)

    def test_tool_runner_as_a_script(self):
        def run(*args):
            return subprocess.run([sys.executable, str(SKILL / "task_size.py"), *args], capture_output=True, text=True,
                                  timeout=60)
        self.assertEqual(run("tool", "message_send", "message=hi").returncode, 2)
        done = run("tool", "sonos_volume", "room=a", "level=loud")
        self.assertEqual((done.returncode, done.stderr), (1, "level must be a whole number\n"))


if __name__ == "__main__":
    unittest.main()
