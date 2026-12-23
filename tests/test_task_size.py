import io, json, os, re, shlex, subprocess, sys, tempfile, threading, time, unittest  # noqa: E401
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parents[1] / "skills" / "trevskills-scrum"
sys.path.insert(0, str(SKILL))
import jev, task_size  # noqa: E401,E402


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


if __name__ == "__main__":
    unittest.main()
