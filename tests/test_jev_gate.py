import importlib.util, io, json, os, sys, tempfile, time, unittest
from datetime import datetime
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "trevskills-scrum"
sys.path.insert(0, str(SKILL))
import board, jev  # noqa: E402

REAL_ASK = jev.ask

KEY = "sk-secret-test"
SECURITY_Q = "This diff needs a security review"
UI_Q = "This diff needs a UI review"
APPROVER_Q = "This diff changes payment, pricing, billing, authentication, session, role or permission logic"
DUPE_Q = "Item {i} is the same task as the query"
CRITICAL_Q = "This ticket reports data loss, wrong money or pricing, broken production, or a security hole"
PROD_ERROR_Q = ("Does this output show the run failed, crashed, or lost or corrupted data, rather than a problem the script "
                "reported and worked around (skipped, kept, retried)?")
BACKLOG = ("# Backlog\n\n- [ ] [3] Add dark mode {#ab12} → 012-dark <!-- big -->\n- [x] Done thing\n"
           "- [ ] Fix login bug\n")


def load_gate():
    spec = importlib.util.spec_from_file_location("jev_gate", SKILL / "jev-gate.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def noul_ask(value):
    return lambda state, questions, timeout=jev.TIMEOUT, key=None: {q: {"type": "noul", "noul": value} for q in questions}


class JevGateTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.job = self.root / "jobs" / "001-x"
        self.job.mkdir(parents=True)
        env = mock.patch.dict(os.environ, {"TYPESAFE_API_KEY": KEY})
        env.start()
        self.addCleanup(env.stop)
        self.sent = []

    def run_gate(self, argv, stdin="", ask=None):
        """Run main in-process with jev.ask stubbed. ask: callable, an exception to raise, REAL_ASK (the real client),
        or None (must not be called)."""
        def fake(state, questions, timeout=jev.TIMEOUT, key=None):
            self.sent.append((state, questions))
            if ask is None:
                raise AssertionError("Jev was called")
            if ask is REAL_ASK:
                return REAL_ASK(state, questions, timeout, key)
            if isinstance(ask, BaseException):
                raise ask
            return ask(state, questions, timeout, key)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(jev, "ask", side_effect=fake), mock.patch.object(sys, "stdin", io.StringIO(stdin) if isinstance(stdin, str) else stdin), \
                redirect_stdout(out), redirect_stderr(err):
            code = load_gate().main(argv)
        return code, out.getvalue(), err.getvalue()

    def log(self):
        p = self.job / "jev.log"
        return p.read_text().splitlines() if p.exists() else []

    def gate(self, step, stdin="", ask=None):
        """Run one step; assert the shared contract and return (stdout line, the one log line's fields)."""
        code, out, err = self.run_gate([step, str(self.job)], stdin, ask)
        self.assertEqual(code, 0, err)
        self.assertEqual(out.count("\n"), 1, out)
        lines = self.log()
        self.assertEqual(len(lines), 1, lines)
        fields = lines[0].split("\t")
        self.assertEqual(len(fields), 6, fields)
        (self.job / "jev.log").unlink()
        return out.rstrip("\n"), fields

    def test_log_line_shape(self):
        out, f = self.gate("reviewer-ui", "a\tdiff\nsummary", noul_ask(0.9))
        self.assertEqual(out, "add")
        self.assertRegex(f[0], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d$")
        self.assertEqual(f[1:5], ["reviewer-ui", UI_Q, '{"type":"noul","noul":0.9}', "add"])
        self.assertRegex(f[5], r"^\d+\.\d\d$")
        # tabs and newlines inside a field become spaces
        out, f = self.gate("promote", "CHECK:\tFAIL\nmore\n")
        self.assertEqual(f[1:5], ["promote", "-", "CHECK: FAIL more", "opus"])
        # appends, never truncates
        self.gate("promote", "x")
        self.run_gate(["promote", str(self.job)], "one")
        self.run_gate(["promote", str(self.job)], "two")
        self.assertEqual([l.split("\t")[3] for l in self.log()], ["one", "two"])

    def test_unknown_step_exits_nonzero(self):
        for argv in (["nope", str(self.job)], ["model"], ["model", str(self.job), "extra"], ["spec-model"], []):
            with self.subTest(argv=argv):
                code, out, err = self.run_gate(argv)
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertIn("usage: jev-gate.py", err)
                self.assertEqual(self.log(), [])

    def test_kind_step_prints_decision(self):
        (self.job / "feature.md").write_text("Run the backfill\nRun: npm run x:prod\n")
        by_question = lambda data, content: (lambda state, qs, timeout=jev.TIMEOUT, key=None: {
            q: {"type": "noul", "noul": data if "data script" in qs[q]["instructions"] else content} for q in qs})
        for data, content, want in ((0.9, 0.1, "ops-data"), (0.1, 0.8, "ops-content"), (0.9, 0.9, "code"),
                                    (0.5, 0.5, "code"), (0.69, 0.1, "code")):
            with self.subTest(data=data, content=content):
                out, f = self.gate("kind", ask=by_question(data, content))
                self.assertEqual((out, f[1], f[4]), (want, "kind", want))
        out, f = self.gate("kind", ask=RuntimeError("boom"))
        self.assertEqual((out, f[4]), ("code", "code"))
        code, _, err = self.run_gate(["nope", str(self.job)])
        self.assertIn("runs-on kind)", load_gate().__doc__)
        self.assertIn("|kind>", err)

    def test_low_cpu_step_prints_decision(self):
        (self.job / "feature.md").write_text("Audit the pricing docs")
        (self.job / "spec.md").write_text("Write findings to a report")
        q = "Does this job only read, audit, research, review or write documents, with no code build or test run"
        for score, want in ((0.9, "yes"), (0.7, "yes"), (0.69, "no")):
            with self.subTest(score=score):
                out, f = self.gate("low-cpu", ask=noul_ask(score))
                self.assertEqual((out, f[1], f[2], f[4]), (want, "low-cpu", q, want))
        self.assertIn("Audit the pricing docs\n\nWrite findings to a report", self.sent[-1][0])
        out, f = self.gate("low-cpu", ask=RuntimeError("boom"))
        self.assertEqual((out, f[3], f[4]), ("no", "RuntimeError: boom", "no"))
        (self.job / "feature.md").write_text("  \n")
        (self.job / "spec.md").unlink()
        out, f = self.gate("low-cpu")  # ask=None: a Jev call would raise
        self.assertEqual((out, f[2], f[3]), ("no", "-", "-"))

    def test_fallbacks(self):
        (self.job / "feature.md").write_text("# Feature\nDo a thing")
        (self.root / "backlog.md").write_text(BACKLOG)
        bad = {"model": {"q": {"score": 7}}, "spec-model": {"q": {"score": 7}}, "dupe": {"q0": {"noul": "high"}, "q1": {"noul": 0.1}},
               "approver": {"q": {"noul": "high"}}, "reviewer-security": {"q": {"noul": 1.5}},
               "reviewer-ui": {"q": {"noul": "high"}}, "prod-error": {"q": {"noul": "high"}}}
        fallback = {"model": "opus", "spec-model": "opus", "dupe": "add", "approver": "opus", "reviewer-security": "skip",
                    "reviewer-ui": "skip", "prod-error": "real"}
        for step, want in fallback.items():
            kinds = {"nokey": (None, "JevError: no key"), "timeout": (TimeoutError("timed out"), "TimeoutError: timed out"),
                     "other": (RuntimeError("boom"), "RuntimeError: boom"),
                     "unparseable": (lambda *a, b=bad[step]: b, "JevError: ")}
            for kind, (ask, raw) in kinds.items():
                with self.subTest(step=step, kind=kind):
                    if kind == "nokey":
                        with mock.patch.dict(os.environ, {"TYPESAFE_API_KEY": ""}), \
                                mock.patch.object(jev, "api_key", side_effect=jev.JevError("no key")), \
                                mock.patch("jev.urllib.request.urlopen", side_effect=AssertionError("network")):
                            out, f = self.gate(step, "new item text", REAL_ASK)
                    else:
                        out, f = self.gate(step, "new item text", ask)
                    self.assertEqual(out, want)
                    self.assertEqual((f[1], f[4]), (step, want))
                    if kind == "unparseable":
                        self.assertTrue(f[3].startswith(raw) and len(f[3]) > len(raw), f[3])
                    else:
                        self.assertEqual(f[3], raw)

    def test_decide_fails_before_jev_call_logs_dash(self):
        (self.job / "feature.md").mkdir()  # exists but unreadable as text
        out, f = self.gate("model")
        self.assertEqual((out, f[1], f[2], f[4]), ("opus", "model", "-", "opus"))
        self.assertTrue(f[3].startswith("IsADirectoryError: ") and "feature.md" in f[3], f[3])
        with mock.patch.object(board, "read_backlog", side_effect=OSError("denied")):
            out, f = self.gate("dupe", "new item text")
        self.assertEqual((out, f[1:5]), ("add", ["dupe", "-", "OSError: denied", "add"]))
        self.assertEqual(self.sent, [])

    def test_error_logs_type_and_message(self):
        (self.job / "feature.md").write_text("# Feature\nDo a thing")
        with self.subTest("missing key"):
            with mock.patch.dict(os.environ, {"TYPESAFE_API_KEY": ""}), \
                    mock.patch.object(jev, "api_key", side_effect=jev.JevError("no key")), \
                    mock.patch("jev.urllib.request.urlopen", side_effect=AssertionError("network")):
                out, f = self.gate("model", ask=REAL_ASK)
            self.assertEqual((out, f[3], f[4]), ("opus", "JevError: no key", "opus"))
        with self.subTest("key masked"):
            with mock.patch.dict(os.environ, {"TYPESAFE_API_KEY": "sk-secret-test"}):
                code, out, err = self.run_gate(["model", str(self.job)], ask=jev.JevError("HTTP 401 bad key sk-secret-test"))
            line = (self.job / "jev.log").read_text()
            (self.job / "jev.log").unlink()
            self.assertEqual(line.split("\t")[3], "JevError: HTTP 401 bad key ***")
            self.assertNotIn("sk-secret-test", line)
        with self.subTest("capped at 200"):
            out, f = self.gate("model", ask=RuntimeError("x" * 500))
            self.assertEqual(len(f[3]), 200)
            self.assertTrue(f[3].startswith("RuntimeError: xxx"), f[3])
            self.assertEqual(out, "opus")
        with self.subTest("key across the cut is masked first"):
            out, f = self.gate("model", ask=RuntimeError("x" * 180 + "sk-secret-test" + "y" * 50))
            self.assertNotIn("sk-sec", f[3])
            self.assertEqual(f[3], "RuntimeError: " + "x" * 180 + "***" + "y" * 3)
        with self.subTest("tab and newline"):
            out, f = self.gate("model", ask=RuntimeError("a\tb\r\nc"))
            self.assertEqual(f[3], "RuntimeError: a b  c")
        with self.subTest("empty message"):
            out, f = self.gate("model", ask=TimeoutError())
            self.assertEqual(f[3], "TimeoutError")

    def test_model_cutoffs(self):
        (self.job / "feature.md").write_text("# Feature\nAdd a button")
        for score, want in ((0, "sonnet"), (1, "sonnet"), (2, "sonnet"), (2.18, "sonnet"), (2.3, "opus"), (3, "opus")):
            with self.subTest(score=score):
                self.sent.clear()
                out, f = self.gate("model", ask=lambda s, q, *a, v=score: {"q": {"type": "score", "score": v}})
                self.assertEqual(out, want)
                self.assertEqual(f[4], want)
                state, questions = self.sent[0]
                self.assertEqual(state, "# Feature\nAdd a button")
                self.assertEqual(questions["q"]["type"], "score")
                self.assertEqual(len(questions["q"]["criteria"]), 4)

    def test_spec_model_cutoffs(self):
        (self.job / "feature.md").write_text("# Feature\nAdd a button")
        for score, want in ((0, "sonnet"), (1, "sonnet"), (2, "sonnet"), (2.1, "sonnet"), (2.3, "sonnet"), (2.39, "sonnet"), (2.4, "sonnet"), (2.5, "sonnet"), (2.59, "sonnet"), (2.75, "opus"), (3, "opus")):
            with self.subTest(score=score):
                out, f = self.gate("spec-model", ask=lambda s, q, *a, v=score: {"q": {"type": "score", "score": v}})
                self.assertEqual((out, f[1], f[4]), (want, "spec-model", want))

    def test_spec_model_own_question_and_levels(self):
        full = "# Feature\nFix x in `a.py` (cause: y), tests in `tests/test_a.py`."
        open_ = "# Feature\nMake the dashboard faster"
        for text, score, want in ((full, 0.5, "sonnet"), (open_, 3, "opus")):
            with self.subTest(want=want):
                self.sent.clear()
                (self.job / "feature.md").write_text(text)
                out, f = self.gate("spec-model", ask=lambda s, q, *a, v=score: {"q": {"type": "score", "score": v}})
                self.assertEqual(out, want)
                crit = self.sent[0][1]["q"]
                self.assertEqual(len(crit["criteria"]), 4)
                self.assertIn("spec writer", f[2])
                self.assertNotIn("implement", f[2])
                self.assertIn("fully specified", str(crit["criteria"]))
        self.sent.clear()
        self.gate("model", ask=lambda s, q, *a: {"q": {"type": "score", "score": 1}})
        self.assertNotIn("fully specified", str(self.sent[0][1]["q"]["criteria"]))

    def test_spec_model_bigboy_child_skips_jev(self):
        (self.job / "feature.md").write_text("# Feature\nAdd a button")
        for parent_lane, want in (("bigboy", "sonnet"), ("runall", "opus")):
            with self.subTest(parent_lane=parent_lane):
                (self.root / "board.json").write_text(json.dumps({"jobs": [
                    {"id": "000-p", "lane": parent_lane}, {"id": "001-x", "parent": "000-p"}]}))
                if want == "sonnet":
                    out, f = self.gate("spec-model")
                    self.assertEqual((out, f[2], f[3], f[4]), ("sonnet", "-", "BigBoy child", "sonnet"))
                else:
                    out, f = self.gate("spec-model", ask=lambda s, q, *a: {"q": {"type": "score", "score": 3}})
                    self.assertEqual(out, "opus")

    def test_spec_model_prod_error_skips_jev(self):
        (self.job / "feature.md").write_text("Prod error on `/api/x`: boom\n\n## Detail\nmore")
        out, f = self.gate("spec-model")
        self.assertEqual((out, f[2], f[3], f[4]), ("sonnet", "-", "Prod error", "sonnet"))
        self.assertEqual(self.sent, [])
        for text in ("# Feature\nProd error on `/api/x`", "Spec writer ... Prod error on `/api/x`"):
            with self.subTest(text=text):
                (self.job / "feature.md").write_text(text)
                out, f = self.gate("spec-model", ask=lambda s, q, *a: {"q": {"type": "score", "score": 3}})
                self.assertEqual(out, "opus")
        self.sent.clear()
        (self.job / "feature.md").write_text("Prod error on `/api/x`: boom")
        with self.subTest(step="model"):
            self.gate("model", ask=lambda s, q, *a: {"q": {"type": "score", "score": 3}})
            self.assertTrue(self.sent)

    def test_spec_model_missing_feature(self):
        out, f = self.gate("spec-model")
        self.assertEqual((out, f[1], f[2], f[3], f[4]), ("opus", "spec-model", "-", "-", "opus"))
        (self.job / "feature.md").write_text(" \n")
        out, f = self.gate("spec-model")
        self.assertEqual((out, f[4]), ("opus", "opus"))
        self.assertEqual(self.sent, [])

    def test_model_missing_feature(self):
        out, f = self.gate("model")
        self.assertEqual((out, f[2], f[3], f[4]), ("opus", "-", "-", "opus"))
        (self.job / "feature.md").write_text(" \n")
        out, f = self.gate("model")
        self.assertEqual((out, f[2], f[3], f[4]), ("opus", "-", "-", "opus"))
        self.assertEqual(self.sent, [])

    def test_model_complex_no_skips_jev(self):
        (self.job / "feature.md").write_text("# Feature\nComplex: no\n\n## Body\nAdd a button")
        out, f = self.gate("model")
        self.assertEqual((out, f[1], f[2], f[3], f[4]), ("sonnet", "model", "-", "Complex: no (feature.md)", "sonnet"))
        self.assertEqual(self.sent, [])

    def test_model_lane_fast_skips_jev(self):
        (self.job / "feature.md").write_text("# Feature\nLane: fast\n\n## Body\nAdd a button")
        out, f = self.gate("model")
        self.assertEqual((out, f[1], f[2], f[3], f[4]), ("sonnet", "model", "-", "Lane: fast (feature.md)", "sonnet"))
        self.assertEqual(self.sent, [])

    def test_model_lane_fast_complex_yes_still_asks(self):
        (self.job / "feature.md").write_text("# Feature\nLane: fast\nComplex: yes\n\n## Body\nAdd a button")
        out, f = self.gate("model", ask=lambda s, q, *a: {"q": {"type": "score", "score": 3}})
        self.assertEqual((out, f[4]), ("opus", "opus"))
        self.assertEqual(len(self.sent), 1)

    def test_model_no_lane_line_still_asks(self):
        (self.job / "feature.md").write_text("# Feature\n\n## Body\nAdd a button")
        out, f = self.gate("model", ask=lambda s, q, *a: {"q": {"type": "score", "score": 3}})
        self.assertEqual((out, f[4]), ("opus", "opus"))
        self.assertEqual(len(self.sent), 1)

    def test_model_complex_yes_still_asks(self):
        (self.job / "feature.md").write_text("# Feature\nComplex: yes\n\n## Body\nAdd a button")
        out, f = self.gate("model", ask=lambda s, q, *a: {"q": {"type": "score", "score": 3}})
        self.assertEqual((out, f[4]), ("opus", "opus"))
        self.assertEqual(len(self.sent), 1)

    def test_model_complex_no_below_heading_asks(self):
        (self.job / "feature.md").write_text("# Feature\n\n## Body\nComplex: no\nAdd a button")
        out, f = self.gate("model", ask=lambda s, q, *a: {"q": {"type": "score", "score": 3}})
        self.assertEqual((out, f[4]), ("opus", "opus"))
        self.assertEqual(len(self.sent), 1)

    def test_model_spec_complex_no_skips_jev(self):
        (self.job / "feature.md").write_text("# Feature\n\n## Body\nAdd a button")
        (self.job / "spec.md").write_text("# Spec\nComplex: no\n\n## Problem\nx")
        out, f = self.gate("model")
        self.assertEqual((out, f[2], f[3], f[4]), ("sonnet", "-", "Complex: no (spec.md)", "sonnet"))
        self.assertEqual(self.sent, [])

    def test_model_feature_yes_beats_spec_no(self):
        (self.job / "feature.md").write_text("# Feature\nComplex: yes\n\n## Body\nAdd a button")
        (self.job / "spec.md").write_text("# Spec\nComplex: no\n\n## Problem\nx")
        out, f = self.gate("model", ask=lambda s, q, *a: {"q": {"type": "score", "score": 3}})
        self.assertEqual((out, f[4]), ("opus", "opus"))
        self.assertEqual(len(self.sent), 1)

    def test_model_spec_complex_yes_still_asks(self):
        (self.job / "feature.md").write_text("# Feature\n\n## Body\nAdd a button")
        (self.job / "spec.md").write_text("# Spec\nComplex: yes\n\n## Problem\nx")
        out, f = self.gate("model", ask=lambda s, q, *a: {"q": {"type": "score", "score": 3}})
        self.assertEqual((out, f[4]), ("opus", "opus"))
        self.assertEqual(len(self.sent), 1)

    def test_model_spec_complex_no_below_heading_asks(self):
        (self.job / "feature.md").write_text("# Feature\n\n## Body\nAdd a button")
        (self.job / "spec.md").write_text("# Spec\n\n## Problem\nComplex: no\n")
        out, f = self.gate("model", ask=lambda s, q, *a: {"q": {"type": "score", "score": 3}})
        self.assertEqual((out, f[4]), ("opus", "opus"))
        self.assertEqual(len(self.sent), 1)

    def test_spec_model_complex_no_in_feature_skips_jev(self):
        (self.job / "feature.md").write_text("# Feature\nComplex: no\n\n## Body\nAdd a button")
        out, f = self.gate("spec-model")
        self.assertEqual((out, f[1], f[2], f[3], f[4]), ("sonnet", "spec-model", "-", "Complex: no (feature.md)", "sonnet"))
        self.assertEqual(self.sent, [])

    def test_spec_model_still_asks_jev(self):
        ask = lambda s, q, *a: {"q": {"type": "score", "score": 2.9}}
        for name, text in (("yes", "# Feature\nComplex: yes\n\n## Body\nAdd a button"),
                           ("below heading", "# Feature\n\n## Body\nComplex: no\nAdd a button")):
            with self.subTest(name):
                self.sent.clear()
                (self.job / "feature.md").write_text(text)
                out, f = self.gate("spec-model", ask=ask)
                self.assertEqual((out, f[4]), ("opus", "opus"))
                self.assertEqual(len(self.sent), 1)

    def test_spec_model_ignores_spec_md_complex(self):
        (self.job / "feature.md").write_text("# Feature\n\n## Body\nAdd a button")
        (self.job / "spec.md").write_text("# Spec\nComplex: no\n")
        out, f = self.gate("spec-model", ask=lambda s, q, *a: {"q": {"type": "score", "score": 2.9}})
        self.assertEqual(out, "opus")
        self.assertEqual(len(self.sent), 1)

    def test_promote_logs_reason(self):
        out, f = self.gate("promote", "  VERDICT: CHANGES\n")
        self.assertEqual((out, f[1], f[2], f[3], f[4]), ("opus", "promote", "-", "VERDICT: CHANGES", "opus"))
        out, f = self.gate("promote", "  \n")
        self.assertEqual((out, f[3]), ("opus", "-"))
        self.assertEqual(self.sent, [])

    def test_dupe_cutoffs(self):
        (self.root / "backlog.md").write_text(BACKLOG)
        for top, want in ((0.8, "dupe Add dark mode"), (0.79, "add")):
            with self.subTest(top=top):
                self.sent.clear()
                out, f = self.gate("dupe", "dark theme toggle\n",
                                   lambda s, q, *a, v=top: {"q0": {"noul": v}, "q1": {"noul": 0.1}})
                self.assertEqual(out, want)
                self.assertEqual((f[2], f[4]), (DUPE_Q, want))
                self.assertEqual(self.sent, [({"query": "dark theme toggle", "items": {"0": "Add dark mode",
                                                                                       "1": "Fix login bug"}},
                                              {"q0": {"type": "noul", "instructions": "Item 0 is the same task as the query"},
                                               "q1": {"type": "noul", "instructions": "Item 1 is the same task as the query"}})])
        # the top item wins even when it is not first
        out, _ = self.gate("dupe", "login", lambda s, q, *a: {"q0": {"noul": 0.2}, "q1": {"noul": 0.95}})
        self.assertEqual(out, "dupe Fix login bug")

    def _board(self, jobs):
        for jid, stage, age_days, text in jobs:
            d = self.root / "jobs" / jid
            d.mkdir(parents=True, exist_ok=True)
            (d / "feature.md").write_text(text)
        at = lambda days: datetime.fromtimestamp(time.time() - days * 86400).isoformat(timespec="seconds")
        (self.root / "board.json").write_text(json.dumps({"jobs": [
            {"id": jid, "stage": stage, "updatedAt": at(age)} for jid, stage, age, _ in jobs]}))

    def test_same_job_picks_top_live_recent_job(self):
        self._board([("001-x", "build", 0, "mine"), ("002-a", "build", 1, "other a"), ("003-b", "done", 2, "other b"),
                     ("004-old", "done", 4, "too old"), ("005-gone", "aborted", 0, "aborted")])
        (self.job / "feature.md").write_text("mine")
        out, f = self.gate("same-job", "", lambda s, q, *a: {"q0": {"noul": 0.2}, "q1": {"noul": 0.9}})
        self.assertEqual(out, "dupe 003-b")
        self.assertEqual(self.sent[0][0], {"query": "mine", "items": {"0": "other a", "1": "other b"}})

    def test_same_job_does_not_read_stdin(self):
        reads = []

        class OpenStdin(io.StringIO):  # an open pipe nobody writes to: any read would hang
            def read(self, *a):
                reads.append("read")
                return ""

            def readline(self, *a):
                reads.append("readline")
                return ""

        self._board([("001-x", "build", 0, "mine"), ("002-a", "build", 1, "other a")])
        out, _ = self.gate("same-job", OpenStdin(), noul_ask(0.9))
        self.assertEqual((out, reads), ("dupe 002-a", []))

    def test_same_job_below_cut_and_no_candidates(self):
        self._board([("001-x", "build", 0, "mine"), ("002-a", "build", 1, "other a")])
        out, _ = self.gate("same-job", "", noul_ask(0.79))
        self.assertEqual(out, "add")
        self._board([("001-x", "build", 0, "mine"), ("004-old", "done", 4, "x"), ("005-gone", "aborted", 0, "x")])
        self.sent.clear()
        out, f = self.gate("same-job")
        self.assertEqual((out, f[3]), ("add", "-"))
        self.assertEqual(self.sent, [])

    def test_dupe_empty_backlog_no_call(self):
        out, f = self.gate("dupe", "anything")  # no backlog.md
        self.assertEqual((out, f[2], f[3]), ("add", "-", "-"))
        (self.root / "backlog.md").write_text("# Backlog\n- [x] Done thing\n")
        self.assertEqual(self.gate("dupe", "anything")[0], "add")
        (self.root / "backlog.md").write_text(BACKLOG)
        self.assertEqual(self.gate("dupe", " \n")[0], "add")
        self.assertEqual(self.sent, [])

    def test_dupe_leaves_backlog_untouched(self):
        p = self.root / "backlog.md"
        p.write_bytes(BACKLOG.encode())
        self.gate("dupe", "dark", lambda s, q, *a: {"q0": {"noul": 0.9}, "q1": {"noul": 0.1}})
        self.gate("dupe", "dark", RuntimeError("boom"))
        self.assertEqual(p.read_bytes(), BACKLOG.encode())

    def test_approver_cutoffs(self):
        for v, want in ((0.29, "sonnet"), (0.3, "opus")):
            with self.subTest(v=v):
                self.sent.clear()
                out, f = self.gate("approver", "3 files changed\nspec: thing", noul_ask(v))
                self.assertEqual((out, f[2]), (want, APPROVER_Q))
                self.assertEqual(self.sent[0][0], "3 files changed\nspec: thing")

    def test_reviewer_cutoffs(self):
        for step, q in (("reviewer-security", SECURITY_Q), ("reviewer-ui", UI_Q)):
            for v, want in ((0.7, "add"), (0.69, "skip")):
                with self.subTest(step=step, v=v):
                    out, f = self.gate(step, "diff summary", noul_ask(v))
                    self.assertEqual((out, f[2]), (want, q))

    def test_key_never_leaks(self):
        (self.job / "feature.md").write_text("feature")
        (self.root / "backlog.md").write_text(BACKLOG)
        good = {"model": lambda s, q, *a: {"q": {"score": 1, "echo": KEY}},
                "spec-model": lambda s, q, *a: {"q": {"score": 1, "echo": KEY}},
                "dupe": lambda s, q, *a: {"q0": {"noul": 0.1, "echo": KEY}, "q1": {"noul": 0.2}},
                "approver": noul_ask(0.5), "reviewer-security": noul_ask(0.9), "reviewer-ui": noul_ask(0.1),
                "promote": None}
        for step, ok in good.items():
            for ask in (ok, jev.JevError(f"HTTP 401 bad key {KEY}"), RuntimeError(f"boom {KEY}")):
                with self.subTest(step=step, ask=ask):
                    code, out, err = self.run_gate([step, str(self.job)], f"summary {KEY}" if step == "promote" else "x",
                                                   ask)
                    self.assertEqual(code, 0)
                    for text in (out, err, (self.job / "jev.log").read_text()):
                        self.assertNotIn(KEY, text)


    # --- rank ---
    def rank_ask(self, importance=2, necessity=2, progress=0.9, kind="bug", necessity_confidence=None):
        conf = {} if necessity_confidence is None else {"confidence": necessity_confidence}
        return lambda s, q, *a: {"importance": {"type": "score", "score": importance},
                                 "necessity": {"type": "score", "score": necessity, **conf},
                                 "progress": {"type": "noul", "noul": progress},
                                 "kind": {"type": "choice", "choice": kind}}

    def test_rank_prints_priority_and_kind(self):
        (self.root / "roadmap.md").write_text("ROADMAP: x\nGoal: Ship the billing page\n\n## P1 a\n")
        out, f = self.gate("rank", "  Fix the refund rounding bug\n", self.rank_ask(3.8, 2, 0.9, "bug"))
        self.assertEqual(out, "p5 bug")
        self.assertEqual((f[1], f[4]), ("rank", "p5 bug"))
        self.assertEqual(len(self.sent), 1)
        state, qs = self.sent[0]
        self.assertEqual(state, {"ticket": "Fix the refund rounding bug", "goal": "Ship the billing page"})
        self.assertEqual(sorted(qs), ["importance", "kind", "necessity", "progress"])
        self.assertEqual(qs["importance"]["type"], "score")
        self.assertEqual([c.split(" (")[0] for c in qs["importance"]["criteria"]],
                         ["Trivial", "Minor", "Moderate", "High", "Critical"])
        self.assertEqual(qs["necessity"]["type"], "score")
        self.assertEqual([c.split(" (")[0] for c in qs["necessity"]["criteria"]],
                         ["Unnecessary", "Optional", "Should do eventually", "Needed"])
        self.assertEqual(qs["progress"], {"type": "noul", "instructions":
                         "Doing this ticket moves the project meaningfully closer to completing its stated goal / "
                         "current roadmap, rather than being side work"})
        self.assertEqual(qs["kind"]["type"], "choice")
        self.assertEqual(qs["kind"]["criteria"], ["bug", "security", "feature", "ui-polish", "ux-a11y", "refactor-dedupe",
                                                  "dead-code-lint", "tests", "docs-rules", "ops-manual"])

    def test_rank_mapping(self):
        (self.root / "project.md").write_text("- Notes: Make the app fast\n")
        cases = [((3.8, 2, 0.9, "bug"), "p5 bug"), ((0.2, 0.4, 0.9, "bug"), "p1 bug"),
                 ((2, 2, 0.2, "ui-polish"), "p2 ui-polish"), ((2, 2, 0.2, "feature"), "p3 feature"),
                 ((2, 0.5, 0.2, "dead-code-lint"), "p2 dead-code-lint"), ((4, 3, 0.1, "ux-a11y"), "p4 ux-a11y"),
                 ((1, 3, 0.6, "ux-a11y"), "p2 ux-a11y"), ((3.8, 0.3, 0.9, "bug"), "p1 bug")]
        for args, want in cases:
            with self.subTest(args=args):
                self.assertEqual(self.gate("rank", "ticket", self.rank_ask(*args))[0], want)

    def test_rank_necessity_needs_confidence(self):
        (self.root / "project.md").write_text("- Notes: Make the app fast\n")
        for conf, want in ((0.4, "p3 bug"), (0.59, "p3 bug"), (0.6, "p1 bug"), (0.9, "p1 bug")):
            with self.subTest(conf=conf):
                ask = self.rank_ask(2, 0.3, 0.9, "bug", necessity_confidence=conf)
                self.assertEqual(self.gate("rank", "ticket", ask)[0], want)

    def test_rank_goal_source_fallback(self):
        (self.root / "project.md").write_text("# Project\n- Stack: x\n- Notes: Notes goal here\n")
        for roadmap, want in ((None, "Notes goal here"), ("ROADMAP: r\nGoal:   \n## P1 a\n", "Notes goal here"),
                              ("ROADMAP: r\n## P1 a\n", "Notes goal here"),
                              ("ROADMAP: r\nGoal: Roadmap goal\n## P1 a\n", "Roadmap goal")):
            with self.subTest(roadmap=roadmap):
                (self.root / "roadmap.md").unlink(missing_ok=True)
                if roadmap is not None:
                    (self.root / "roadmap.md").write_text(roadmap)
                self.sent.clear()
                self.assertEqual(self.gate("rank", "ticket", self.rank_ask())[0], "p3 bug")
                self.assertEqual(self.sent[0][0]["goal"], want)

    def test_rank_none_fallback(self):
        (self.root / "project.md").write_text("- Notes: The goal\n")
        for stdin in ("", " \n\t"):
            with self.subTest(stdin=stdin):
                out, f = self.gate("rank", stdin)  # ask=None: a Jev call fails the test
                self.assertEqual((out, f[1], f[2], f[4]), ("none", "rank", "-", "none"))
        bad = {"timeout": TimeoutError("t"), "jeverror": jev.JevError("x"),
               "importance": self.rank_ask(importance=4.5), "necessity": self.rank_ask(necessity=-1),
               "progress": self.rank_ask(progress=1.2), "kind": self.rank_ask(kind="chore"),
               "missing": lambda s, q, *a: {"importance": {"score": 2}}}
        for name, ask in bad.items():
            with self.subTest(case=name):
                out, f = self.gate("rank", "ticket", ask)
                self.assertEqual((out, f[4]), ("none", "none"))
        n = len(self.sent)
        for project in ("- Notes:   \n", "# no notes\n", None):
            with self.subTest(project=project):
                (self.root / "project.md").unlink(missing_ok=True)
                if project is not None:
                    (self.root / "project.md").write_text(project)
                self.assertEqual(self.gate("rank", "ticket")[0], "none")
        self.assertEqual(len(self.sent), n)

    def test_usage_lists_rank(self):
        code, out, err = self.run_gate([])
        self.assertEqual(code, 2)
        self.assertIn("rank", err.split("<")[1])
        self.assertIn("critical", err.split("<")[1].split(">")[0].split("|"))
        self.assertIn("prod-error", err.split("<")[1].split(">")[0].split("|"))

    # --- safe-pick ---
    SAFE_Q = ("Does taking the recommended option spend money, change a business or pricing rule, or put words out under "
              "Trevor's name?")
    SAFE_IN = "001-a\nQ one\nResume | resume 001-a\nwhy one\n---\n002-b\nQ two\nApprove | approve 002-b\nwhy two\n"

    def test_safe_pick_all_no(self):
        out, f = self.gate("safe-pick", self.SAFE_IN, noul_ask(0))
        self.assertEqual(out, "001-a 002-b")
        self.assertEqual(f[1:3], ["safe-pick", self.SAFE_Q])
        self.assertEqual(len(self.sent), 1)
        state, questions = self.sent[0]
        self.assertEqual(set(state), {"001-a", "002-b"})
        self.assertIn("approve 002-b", state["002-b"])
        self.assertEqual(set(questions), {"001-a", "002-b"})

    def test_safe_pick_yes_leaves_it_out(self):
        self.assertEqual(self.gate("safe-pick", self.SAFE_IN, noul_ask(1))[0], "")
        ask = lambda state, questions, timeout=jev.TIMEOUT, key=None: {
            q: {"type": "noul", "noul": 0.9 if q == "001-a" else 0.4} for q in questions}
        self.assertEqual(self.gate("safe-pick", self.SAFE_IN, ask)[0], "002-b")

    def test_safe_pick_error_prints_empty_line(self):
        out, f = self.gate("safe-pick", self.SAFE_IN, RuntimeError("boom"))
        self.assertEqual((out, f[4]), ("", ""))
        self.assertEqual(self.gate("safe-pick", self.SAFE_IN, lambda *a: {"001-a": {"noul": 0}})[0], "")  # an answer missing

    def test_safe_pick_no_blocks_asks_nothing(self):
        self.assertEqual(self.gate("safe-pick", "  \n")[0], "")
        self.assertEqual(self.sent, [])

    # --- design-pick (job 3552) ---
    DESIGN_Q = ("Are these design options clearly different directions (a new brand look, a whole page layout), or does "
                "taking one spend money, change a business or pricing rule, or put public words out?")
    DESIGN_IN = "DESIGN PICK: a) sheet b) drawer c) card\nRecommended: Answer, because b keeps the list in view"

    def test_design_pick_own_only_on_a_clear_no(self):
        out, f = self.gate("design-pick", self.DESIGN_IN, noul_ask(0.2))
        self.assertEqual(out, "own")
        self.assertEqual(f[1:3], ["design-pick", self.DESIGN_Q])
        self.assertIn("b keeps the list in view", self.sent[0][0])
        for value in (0.31, 0.5, 0.9):
            with self.subTest(value=value):
                self.assertEqual(self.gate("design-pick", self.DESIGN_IN, noul_ask(value))[0], "ask")

    def test_design_pick_error_or_empty_asks(self):
        out, f = self.gate("design-pick", self.DESIGN_IN, RuntimeError("boom"))
        self.assertEqual((out, f[2]), ("ask", self.DESIGN_Q))
        self.sent.clear()
        self.assertEqual(self.gate("design-pick", "  \n")[0], "ask")
        self.assertEqual(self.sent, [])

    # --- small-tweak ---
    TWEAK_NOTE = "## 2026-12-17\nbuild a new hero\n\n## 2026-12-18\nlooks good, smooth the last frames\n"

    def test_small_tweak_auto_approve_line_skips_jev(self):
        (self.job / "rework.md").write_text("## 2026-12-18\nlooks good\nAuto approve: yes\n")
        out, f = self.gate("small-tweak")
        self.assertEqual((out, f[1], f[4]), ("yes", "small-tweak", "yes"))

    def test_small_tweak_no_rework_or_empty_section_prints_no(self):
        self.assertEqual(self.gate("small-tweak")[0], "no")
        (self.job / "rework.md").write_text("## 2026-12-18\n\n")
        self.assertEqual(self.gate("small-tweak")[0], "no")

    def test_small_tweak_cutoff_and_newest_section_only(self):
        (self.job / "rework.md").write_text(self.TWEAK_NOTE)
        for v, want in ((0.5, "yes"), (0.49, "no")):
            out, f = self.gate("small-tweak", ask=noul_ask(v))
            self.assertEqual(out, want)
            self.assertNotIn("build a new hero", str(self.sent[-1][0]))
            self.assertIn("smooth the last frames", str(self.sent[-1][0]))

    def test_small_tweak_jev_error_prints_no(self):
        (self.job / "rework.md").write_text(self.TWEAK_NOTE)
        self.assertEqual(self.gate("small-tweak", ask=RuntimeError("boom"))[0], "no")

    # --- critical ---
    def test_critical_step(self):
        for v, want in ((0.7, "critical"), (0.69, "normal")):
            with self.subTest(v=v):
                self.sent.clear()
                out, f = self.gate("critical", "  Critical: refunds charge twice\n", noul_ask(v))
                self.assertEqual((out, f[1], f[2], f[4]), (want, "critical", CRITICAL_Q, want))
                self.assertEqual(len(self.sent), 1)
                self.assertEqual(self.sent[0][0], "Critical: refunds charge twice")

    def test_critical_fallback(self):
        for stdin in ("", " \n\t"):
            with self.subTest(stdin=stdin):
                out, f = self.gate("critical", stdin)  # ask=None: a Jev call fails the test
                self.assertEqual((out, f[2], f[4]), ("normal", "-", "normal"))
        for ask in (TimeoutError("t"), jev.JevError("x"), RuntimeError("boom"), lambda *a: {"q": {"noul": "high"}}):
            with self.subTest(ask=ask):
                out, f = self.gate("critical", "Critical: prod is down", ask)
                self.assertEqual((out, f[2], f[4]), ("normal", CRITICAL_Q, "normal"))

    # --- prod-error ---
    def test_prod_error_step(self):
        for v, want in ((0.3, "real"), (0.29, "handled")):
            with self.subTest(v=v):
                self.sent.clear()
                out, f = self.gate("prod-error", "Error: boom\nrow 1\n", noul_ask(v))
                self.assertEqual((out, f[1], f[2], f[4]), (want, "prod-error", PROD_ERROR_Q, want))
                self.assertEqual(len(self.sent), 1)
                self.assertEqual(self.sent[0][0], "Error: boom\nrow 1")

    def test_prod_error_empty_stdin_no_call(self):
        for stdin in ("", " \n\t"):
            with self.subTest(stdin=stdin):
                out, f = self.gate("prod-error", stdin)  # ask=None: a Jev call fails the test
                self.assertEqual((out, f[1], f[2], f[4]), ("real", "prod-error", "-", "real"))

    def test_prod_error_reported_outputs_handled(self):
        imessage = "iMessage skipped: Contacts read failed: execution error: ... Application isn't running"
        cloudinary = "error: { message: 'Request Timeout', http_code: 499 }"
        for line, tail in ((imessage, "Sent 3 emails\nDry run: 0 files would change\n"),
                           (cloudinary, "Mirrored 1,074 photos to Cloudinary\nDone.\n")):
            with self.subTest(line=line):
                self.sent.clear()
                out, f = self.gate("prod-error", f"{line}\n{tail}", noul_ask(0.0))
                self.assertEqual((out, f[4]), ("handled", "handled"))
                self.assertEqual(len(self.sent), 1)
                self.assertIn(line, self.sent[0][0])

if __name__ == "__main__":
    unittest.main()
