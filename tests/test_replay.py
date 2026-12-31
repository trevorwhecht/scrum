"""Job 2628: replay.py freezes past jobs into cases, replays the code reviewer prompt on them, compares prompt versions
and runs the digest's replay gate. Every claude session is an injected fake; git runs on temp repos."""
import hashlib, io, json, os, subprocess, sys, tempfile, threading, time, unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum"))
os.environ["SCRUM_MUTE"] = "1"
os.environ["SCRUM_PULSE"] = os.path.join(tempfile.mkdtemp(), "pulse.log")
import board  # noqa: E402
import replay  # noqa: E402


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


SENDBACK = """VERDICT: CHANGES
## Findings
1. [blocking] (confidence 90) a.py:2 — empty input — crashes — guard it
2. [minor] (confidence 60) a.py:3 — style — rename
3. [blocking] (confidence 85) a.py:4 — two calls — double count — dedupe
## Notes
- 4. [blocking] in a note is no finding
"""
CLEAN = "VERDICT: PASS\n## Findings\n1. [minor] (confidence 50) a.py:1 — nit — nit\n## Notes\n"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp()))
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", str(self.tmp)]))
        self.repo = self.tmp / "reg"
        self.scrum = self.repo / "scrum"
        self.scrum.mkdir(parents=True)
        (self.tmp / "projects.json").write_text(json.dumps([str(self.repo)]))
        env = mock.patch.dict(os.environ, SCRUM_REGISTRY=str(self.tmp / "projects.json"),
                              SCRUM_REPLAY_DIR=str(self.tmp / "replay"))
        env.start()
        self.addCleanup(env.stop)
        self.rdir = self.tmp / "replay"
        self.git("init", "-q", "-b", "main")
        (self.repo / ".git" / "info" / "exclude").write_text("scrum/\n")
        for k, v in (("user.name", "t"), ("user.email", "t@t"), ("commit.gpgsign", "false")):
            self.git("config", k, v)
        (self.repo / "a.py").write_text("one\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")
        self.base = self.git("rev-parse", "HEAD").strip()

    def git(self, *args):
        r = subprocess.run(["git", "-C", str(self.repo), *args], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def snapshot(self):
        """Everything a replay must leave alone in the project checkout."""
        return (self.git("for-each-ref"), self.git("worktree", "list", "--porcelain"), self.git("status", "--porcelain"),
                self.git("rev-parse", "HEAD"))


class FreezeTest(Base):
    def setUp(self):
        super().setUp()
        self.gh_calls = []
        # two PR commits: round 1's (before the review) and a later round's
        self.git("checkout", "-q", "-b", "feature")
        (self.repo / "a.py").write_text("one\nround one\n")
        self.git("commit", "-q", "-am", "r1")
        self.c1 = self.git("rev-parse", "HEAD").strip()
        (self.repo / "a.py").write_text("one\nround one\nround two\n")
        self.git("commit", "-q", "-am", "r2")
        self.c2 = self.git("rev-parse", "HEAD").strip()
        self.git("checkout", "-q", "main")
        (self.repo / "b.py").write_text("main moved on\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "main later")
        self.main = self.git("rev-parse", "HEAD").strip()

    def job(self, title, stage="done", pr=True, review=SENDBACK, codex=None, mtime=None):
        job_id = board.cmd_new(self.scrum, title)
        data = json.loads((self.scrum / "board.json").read_text())
        for j in data["jobs"]:
            if j["id"] == job_id:
                j["stage"], j["pr"] = stage, "https://github.com/o/r/pull/7" if pr else None
        (self.scrum / "board.json").write_text(json.dumps(data))
        d = self.scrum / "jobs" / job_id
        (d / "round-1").mkdir(parents=True, exist_ok=True)
        (d / "spec.md").write_text(f"spec of {title}\n")
        (d / "build.md").write_text("STATUS: READY\n")
        (d / "round-1" / "check.md").write_text("CHECK: PASS\n")
        if codex:
            (d / "round-1" / "codex-review.md").write_text(codex)
        if review is not None:
            f = d / "round-1" / "review-code.md"
            f.write_text(review)
            if mtime is not None:
                os.utime(f, (mtime, mtime))
        return job_id

    def gh(self, args, cwd):
        self.gh_calls.append(args)
        self.assertEqual(Path(cwd), self.repo)
        mtime = max(p.stat().st_mtime for p in self.scrum.glob("jobs/*/round-1/review-code.md"))
        return json.dumps({"baseRefOid": self.main, "commits": [
            {"oid": self.c1, "committedDate": iso(mtime - 100)}, {"oid": self.c2, "committedDate": iso(mtime + 3600)}]})

    def test_freezes_sendback_and_clean(self):
        sent = self.job("sent back", codex="codex said P1\n")
        clean = self.job("clean", review=CLEAN)
        self.assertIsNone(replay.freeze_job("reg", self.scrum, sent, gh=self.gh))
        self.assertIsNone(replay.freeze_job("reg", self.scrum, clean, gh=self.gh))
        self.assertEqual(self.gh_calls[0], ["pr", "view", "https://github.com/o/r/pull/7", "--json", "commits,baseRefOid"])
        case = self.rdir / "cases" / f"reg-{sent}"
        self.assertEqual(json.loads((case / "case.json").read_text()), {
            "project": "reg", "job": sent, "kind": "sendback", "base_sha": self.base, "head_sha": self.c1,
            "expected": ["[blocking] (confidence 90) a.py:2 — empty input — crashes — guard it",
                         "[blocking] (confidence 85) a.py:4 — two calls — double count — dedupe"]})
        self.assertEqual(sorted(p.name for p in case.iterdir()),
                         ["build.md", "case.json", "check.md", "codex-review.md", "diff.patch", "spec.md"])
        patch = (case / "diff.patch").read_text()
        self.assertIn("+round one", patch)
        self.assertNotIn("round two", patch)
        self.assertNotIn("main moved on", patch)
        self.assertEqual((case / "spec.md").read_text(), "spec of sent back\n")
        self.assertEqual((case / "check.md").read_text(), "CHECK: PASS\n")
        self.assertEqual((case / "codex-review.md").read_text(), "codex said P1\n")
        ccase = self.rdir / "cases" / f"reg-{clean}"
        meta = json.loads((ccase / "case.json").read_text())
        self.assertEqual((meta["kind"], meta["expected"], meta["head_sha"]), ("clean", [], self.c1))
        self.assertFalse((ccase / "codex-review.md").exists())
        self.assertEqual(replay.case_count(), 2)

    def test_replay_dir_defaults_beside_weekly(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("SCRUM_REPLAY_DIR")
            self.assertEqual(replay.replay_dir(), self.tmp / "replay")
            self.assertEqual(replay.replay_dir(), board.weekly_dir().parent / "replay")

    def test_skips_not_done_and_unlabelled(self):
        jobs = {self.job(f"in {stage}", stage=stage): f"stage {stage}, not done"
                for stage in ("aborted", "needs-human", "build", "review", "check", "merging", "spec")}
        jobs[self.job("no pr", pr=False)] = "no pr"
        jobs[self.job("no review", review=None)] = "no round-1/review-code.md"
        jobs[self.job("changes no blocking", review="VERDICT: CHANGES\n## Findings\n1. [minor] x\n")] = \
            "VERDICT: CHANGES with no [blocking] finding"
        jobs[self.job("pass with blocking", review="VERDICT: PASS\n## Findings\n1. [blocking] x\n")] = \
            "VERDICT: PASS with a [blocking] finding"
        gone = self.job("gone commits")

        def bad_gh(args, cwd):
            return json.dumps({"baseRefOid": self.main, "commits": [{"oid": "f" * 40, "committedDate": iso(0)}]})
        for job_id, why in jobs.items():
            buf = io.StringIO()
            with redirect_stdout(buf):
                self.assertFalse(replay.freeze_one("reg", self.scrum, job_id, gh=self.gh))
            self.assertEqual(buf.getvalue(), f"skipped reg {job_id}: {why}\n")
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertFalse(replay.freeze_one("reg", self.scrum, gone, gh=bad_gh))
        self.assertTrue(buf.getvalue().startswith(f"skipped reg {gone}: commits cannot be resolved: "), buf.getvalue())
        self.assertEqual(len(buf.getvalue().splitlines()), 1)
        self.assertEqual(self.gh_calls, [])  # every other skip is decided before gh
        self.assertFalse((self.rdir / "cases").exists() and any((self.rdir / "cases").iterdir()))

    def test_refreeze_keeps_case(self):
        sent = self.job("sent back")
        replay.freeze_job("reg", self.scrum, sent, gh=self.gh)
        case = self.rdir / "cases" / f"reg-{sent}"
        before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in case.iterdir()}
        (self.scrum / "jobs" / sent / "round-1" / "review-code.md").write_text(CLEAN)
        (self.scrum / "jobs" / sent / "spec.md").write_text("changed\n")
        calls = len(self.gh_calls)
        self.assertIsNone(replay.freeze_job("reg", self.scrum, sent, gh=self.gh))
        self.assertEqual({p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in case.iterdir()}, before)
        self.assertEqual(len(self.gh_calls), calls)

    def test_window_balances_kinds(self):
        inside = time.mktime((2026, 12, 12, 12, 0, 0, 0, 0, -1))
        outside = time.mktime((2026, 12, 20, 12, 0, 0, 0, 0, -1))
        sent = [self.job(f"s{i}", mtime=inside + i) for i in range(3)]
        late = self.job("late send-back", mtime=outside)
        clean = [self.job(f"c{i}", review=CLEAN, mtime=inside + 10 + i) for i in range(5)]
        aborted = self.job("aborted", stage="aborted", mtime=inside)

        def gh(args, cwd):
            return json.dumps({"baseRefOid": self.main, "commits": [{"oid": self.c1, "committedDate": iso(inside - 100)}]})
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(replay.freeze_window("2026-12-10", "2026-12-17", 4, gh=gh), 4)
        frozen = sorted(p.name for p in (self.rdir / "cases").iterdir())
        self.assertEqual(frozen, sorted([f"reg-{sent[2]}", f"reg-{sent[1]}", f"reg-{clean[4]}", f"reg-{clean[3]}"]))
        self.assertNotIn(f"reg-{late}", frozen)
        out = buf.getvalue().splitlines()
        self.assertIn(f"skipped reg {aborted}: stage aborted, not done", out)
        self.assertEqual(out[-2:], ["2 send-backs, 2 clean passes", "fewer than 20 cases"])


class CaseBase(Base):
    def make_case(self, name="reg-1", kind="sendback", expected=("[blocking] bug A", "[blocking] bug B"), codex=True):
        d = self.rdir / "cases" / name
        d.mkdir(parents=True)
        self.git("checkout", "-q", "-b", f"tmp-{name}")
        (self.repo / "a.py").write_text("one\nchanged\n")
        self.git("commit", "-q", "-am", "change")
        patch = self.git("diff", "--binary", self.base, "HEAD")
        self.git("checkout", "-q", "main")
        self.git("branch", "-q", "-D", f"tmp-{name}")
        (d / "case.json").write_text(json.dumps({"project": "reg", "job": name, "kind": kind, "base_sha": self.base,
                                                 "head_sha": "0" * 40, "expected": list(expected)}))
        (d / "diff.patch").write_text(patch)
        for f in ("spec.md", "build.md", "check.md"):
            (d / f).write_text(f"{f} body\n")
        if codex:
            (d / "codex-review.md").write_text("codex output\n")
        return d

    def fake(self, review, cost=0.4, judge='{"pairs": [[2, 1]]}', judge_cost=0.1, seen=None):
        seen = [] if seen is None else seen

        def run(argv, cwd, timeout):
            self.assertEqual(argv[0], "claude")
            if "--agent" in argv:
                prompt = argv[2]
                job_dir = Path(next(l for l in prompt.splitlines() if l.startswith("JOB_DIR="))[8:])
                seen.append({"kind": "review", "argv": argv, "cwd": cwd, "job_dir": job_dir,
                             "files": sorted(str(p.relative_to(job_dir)) for p in job_dir.rglob("*") if p.is_file()),
                             "a.py": (Path(cwd) / "a.py").read_text(),
                             "status": subprocess.run(["git", "-C", str(cwd), "status", "--porcelain"], capture_output=True, text=True).stdout,
                             "head": subprocess.run(["git", "-C", str(cwd), "symbolic-ref", "-q", "HEAD"], capture_output=True, text=True).returncode})
                if isinstance(review, Exception):
                    raise review
                (job_dir / "round-1" / "review-code.md").write_text(review)
                return subprocess.CompletedProcess(argv, 0, json.dumps({"result": "done", "total_cost_usd": cost}), "")
            seen.append({"kind": "judge", "argv": argv, "cwd": cwd})
            return subprocess.CompletedProcess(argv, 0, json.dumps({"result": judge, "total_cost_usd": judge_cost}), "")
        return run, seen

    def assert_clean(self, before, seen):
        self.assertEqual(self.snapshot(), before)
        for s in seen:
            self.assertFalse(Path(s["cwd"]).exists(), s["cwd"])
            if "job_dir" in s:
                self.assertFalse(s["job_dir"].exists())


NEW_REVIEW = """VERDICT: CHANGES
## Findings
1. [blocking] (confidence 90) a.py:2 — bug B again
2. [blocking] (confidence 80) a.py:9 — something new
3. [minor] (confidence 50) a.py:1 — nit
"""


class RunCaseTest(CaseBase):
    def test_scores_sendback_with_judge(self):
        case = self.make_case()
        before = self.snapshot()
        run, seen = self.fake(NEW_REVIEW)
        res = replay.run_case(case, "---\nname: scrum-review-code\ntools: Read, Bash\nmodel: sonnet\n---\nREVIEW BODY\n", run=run)
        self.assertEqual(res["blocking"], ["[blocking] (confidence 90) a.py:2 — bug B again",
                                           "[blocking] (confidence 80) a.py:9 — something new"])
        self.assertEqual(res["matched"], ["[blocking] bug B"])
        self.assertEqual((res["false_positives"], res["extra"], res["error"]), (0, 1, None))
        self.assertAlmostEqual(res["cost_usd"], 0.5)
        review, judge = seen
        self.assertEqual(review["files"], ["build.md", "round-1/check.md", "round-1/codex-review.md", "spec.md"])
        self.assertEqual((review["a.py"], review["status"], review["head"]), ("one\nchanged\n", "", 1))  # committed, detached
        prompt = review["argv"][2]
        self.assertIn(f"BASE={self.base}\nROUND=1\n", prompt)
        self.assertIn("run no Codex command and no route.py call", prompt)
        self.assertIn("Use JOB_DIR/round-1/codex-review.md", prompt)
        agents = json.loads(review["argv"][review["argv"].index("--agents") + 1])
        self.assertEqual(agents, {"replay-review-code": {"description": "replayed code reviewer", "prompt": "REVIEW BODY\n",
                                                         "tools": ["Read", "Bash"], "model": "sonnet"}})
        self.assertEqual(review["argv"][review["argv"].index("--max-budget-usd") + 1], "1.50")
        self.assertEqual(judge["argv"][-3:], ["--strict-mcp-config", "--settings", '{"disableAllHooks": true}'])
        self.assertEqual(judge["argv"][judge["argv"].index("--max-turns") + 1], "1")
        self.assertEqual(judge["argv"][judge["argv"].index("--tools") + 1], "")
        self.assertIn("1. [blocking] bug A\n2. [blocking] bug B", judge["argv"][2])
        self.assert_clean(before, seen)

    def test_clean_case_counts_false_positives(self):
        case = self.make_case(kind="clean", expected=(), codex=False)
        before = self.snapshot()
        run, seen = self.fake(NEW_REVIEW)
        res = replay.run_case(case, "plain prompt", run=run)
        self.assertEqual((res["false_positives"], res["matched"], res["extra"], res["error"]), (2, [], 0, None))
        self.assertEqual([s["kind"] for s in seen], ["review"])  # no judge on a clean case
        self.assertIn("No Codex output was kept for this job", seen[0]["argv"][2])
        self.assertEqual(seen[0]["files"], ["build.md", "round-1/check.md", "spec.md"])
        self.assert_clean(before, seen)

    def test_cleans_up_on_error(self):
        case = self.make_case()
        before = self.snapshot()
        for boom, why in ((RuntimeError("boom"), "RuntimeError: boom"),
                          (subprocess.TimeoutExpired("claude", 900), "timeout after 900 s")):
            run, seen = self.fake(boom)
            res = replay.run_case(case, "plain prompt", run=run)
            self.assertEqual(res["error"], why)
            self.assert_clean(before, seen)
        bad = self.rdir / "cases" / "reg-bad"
        bad.mkdir()
        (bad / "case.json").write_text(json.dumps({"project": "reg", "kind": "clean", "base_sha": self.base, "expected": []}))
        (bad / "diff.patch").write_text("not a patch\n")
        run, seen = self.fake(NEW_REVIEW)
        res = replay.run_case(bad, "plain prompt", run=run)
        self.assertTrue(res["error"].startswith("git apply failed"), res["error"])
        self.assertEqual(seen, [])
        self.assertEqual(self.snapshot(), before)

    def test_verdictless_review_is_an_error_not_a_score(self):
        clean = self.make_case("reg-c", kind="clean", expected=(), codex=False)
        send = self.make_case("reg-s")
        for case, text in ((clean, ""), (clean, "## Findings\n"), (send, "## Findings\n1. [blocking] a.py:2 — bug B\n")):
            run, seen = self.fake(text)
            res = replay.run_case(case, "plain prompt", run=run)
            self.assertEqual(res["error"], "review-code.md has no VERDICT line", text)
            self.assertEqual([s["kind"] for s in seen], ["review"])  # no judge on a half-written review
        calls = []

        def run(argv, cwd, timeout):
            calls.append(argv)
            job_dir = Path(next(l for l in argv[2].splitlines() if l.startswith("JOB_DIR="))[8:])
            (job_dir / "round-1" / "review-code.md").write_text("")
            return subprocess.CompletedProcess(argv, 0, json.dumps({"result": "ok", "total_cost_usd": 0.2}), "")
        for _ in range(2):  # a verdict-less result is never reused from the cache
            res, = replay.run_set([clean], "plain prompt", run, 12.0, [0.0])
            self.assertEqual(res["error"], "review-code.md has no VERDICT line")
        self.assertEqual(len(calls), 2)

    def test_session_error_is_kept_even_with_a_review(self):
        case = self.make_case("reg-c", kind="clean", expected=(), codex=False)

        def reviewer_errs(argv, cwd, timeout):
            job_dir = Path(next(l for l in argv[2].splitlines() if l.startswith("JOB_DIR="))[8:])
            (job_dir / "round-1" / "review-code.md").write_text("VERDICT: PASS\n## Findings\n")
            return subprocess.CompletedProcess(argv, 1, json.dumps({"result": "budget hit", "is_error": True,
                                                                    "total_cost_usd": 1.5}), "")
        res = replay.run_case(case, "plain prompt", run=reviewer_errs)
        self.assertEqual(res["error"], "claude exited 1: budget hit")
        send = self.make_case("reg-s")
        base, _ = self.fake(NEW_REVIEW)

        def judge_errs(argv, cwd, timeout):
            if "--agent" in argv:
                return base(argv, cwd, timeout)
            return subprocess.CompletedProcess(argv, 1, json.dumps({"result": '{"pairs": [[2, 1]]}', "is_error": True}), "")
        res = replay.run_case(send, "plain prompt", run=judge_errs)
        self.assertEqual((res["error"], res["matched"]), ('claude exited 1: {"pairs": [[2, 1]]}', []))


def result(kind, matched=0, fp=0, error=None, known=2):
    return {"case": "c", "kind": kind, "known": known if kind == "sendback" else 0, "blocking": [],
            "matched": ["x"] * matched, "false_positives": fp, "extra": 0, "cost_usd": 0.1, "error": error}


class VerdictTest(unittest.TestCase):
    def test_fewer_known_bugs_fails(self):
        base = [result("sendback", 2), result("sendback", 1, known=3), result("clean")]
        cand = [result("sendback", 1), result("sendback", 1, known=3), result("clean")]
        self.assertEqual(replay.verdict(base, cand),
                         ("fail", "replay: found 2 of 5 known bugs (was 3), 0 false positives (was 0)"))

    def test_more_false_positives_fails(self):
        base = [result("sendback", 1), result("clean", fp=1)]
        cand = [result("sendback", 2), result("clean", fp=2)]
        self.assertEqual(replay.verdict(base, cand),
                         ("fail", "replay: found 2 of 2 known bugs (was 1), 2 false positives (was 1)"))

    def test_equal_passes(self):
        base = [result("sendback", 1), result("clean", fp=1)]
        self.assertEqual(replay.verdict(base, [dict(r) for r in base]),
                         ("pass", "replay: found 1 of 2 known bugs (was 1), 1 false positives (was 1)"))

    def test_case_error_is_inconclusive(self):
        base = [result("sendback", 1), result("clean")]
        cand = [result("sendback", 2), result("clean", error="budget")]
        self.assertEqual(replay.verdict(base, cand),
                         ("inconclusive", "replay inconclusive: 1 of 4 case runs errored (budget)"))


class CompareTest(CaseBase):
    def prompts_repo(self):
        """A repo holding agents/scrum-review-code.md at tags v1 (OLD) and v2 (NEW)."""
        p = self.tmp / "prompts"
        p.mkdir()
        g = lambda *a: subprocess.run(["git", "-C", str(p), *a], check=True, capture_output=True, text=True)
        g("init", "-q", "-b", "main")
        g("config", "user.name", "t")
        g("config", "user.email", "t@t")
        g("config", "commit.gpgsign", "false")
        (p / "agents").mkdir()
        for tag, body in (("v1", "OLD prompt\n"), ("v2", "NEW prompt, longer\n")):
            (p / "agents" / "scrum-review-code.md").write_text(body)
            g("add", "-A")
            g("commit", "-q", "-m", tag)
            g("tag", tag)
        return p

    def counting(self, calls):
        """OLD finds bug B on the send-back and nothing on the clean case; NEW finds nothing on the send-back and one
        false positive on the clean case."""
        def run(argv, cwd, timeout):
            if "--agent" not in argv:
                return subprocess.CompletedProcess(argv, 0, json.dumps({"result": '{"pairs": [[2, 1]]}', "total_cost_usd": 0.05}), "")
            calls.append(argv)
            body = json.loads(argv[argv.index("--agents") + 1])["replay-review-code"]["prompt"]
            job_dir = Path(next(l for l in argv[2].splitlines() if l.startswith("JOB_DIR="))[8:])
            clean = "kind=clean" in (job_dir / "spec.md").read_text()
            text = ("VERDICT: CHANGES\n## Findings\n1. [blocking] bug B\n" if "OLD" in body and not clean else
                    "VERDICT: CHANGES\n## Findings\n1. [blocking] noise\n" if "NEW" in body and clean else "VERDICT: PASS\n## Findings\n")
            (job_dir / "round-1" / "review-code.md").write_text(text)
            return subprocess.CompletedProcess(argv, 0, json.dumps({"result": "ok", "total_cost_usd": 0.25}), "")
        return run

    def two_cases(self):
        self.make_case("reg-1")
        c = self.make_case("reg-2", kind="clean", expected=())
        (c / "spec.md").write_text("kind=clean\n")

    def test_report_rows_for_both_versions(self):
        p = self.prompts_repo()
        self.two_cases()
        now = datetime(2026, 12, 17, 9, 0, tzinfo=timezone.utc).timestamp()
        buf = io.StringIO()
        with redirect_stdout(buf):
            report = replay.compare("agents/scrum-review-code.md", "v1", "v2", n=None, run=self.counting([]), now=now, repo=p)
        self.assertEqual(report, self.rdir / "reports" / "2026-12-17-v1-vs-v2.md")
        text = report.read_text()
        self.assertIn("| v1 | 11 | 2 | 1 of 2 | 0 | 0 | 0 | $0.55 |\n", text)
        self.assertIn("| v2 | 19 | 2 | 0 of 2 | 1 | 0 | 0 | $0.50 |\n", text)
        self.assertIn("replay: found 0 of 2 known bugs (was 1), 1 false positives (was 0)", text)
        self.assertIn("| v1 | 11 | 2 | 1 of 2 |", buf.getvalue())

    def test_cached_result_not_rerun(self):
        p = self.prompts_repo()
        self.two_cases()
        calls = []
        with redirect_stdout(io.StringIO()):
            replay.compare("agents/scrum-review-code.md", "v1", "v2", n=None, run=self.counting(calls), repo=p)
        self.assertEqual(len(calls), 4)
        import hashlib
        key = hashlib.sha256(b"OLD prompt\n").hexdigest()[:12]
        self.assertTrue((self.rdir / "results" / key / "reg-1.json").is_file())
        errored = self.rdir / "results" / key / "reg-2.json"
        errored.write_text(json.dumps({**json.loads(errored.read_text()), "error": "timeout after 900 s"}))
        calls.clear()
        with redirect_stdout(io.StringIO()):
            replay.compare("agents/scrum-review-code.md", "v1", "v2", n=None, run=self.counting(calls), repo=p)
        self.assertEqual(len(calls), 1)  # only the errored cached result ran again
        self.assertIn('"OLD prompt\\n"', calls[0][calls[0].index("--agents") + 1])

    def test_rejects_dash_ref(self):
        with self.assertRaises(SystemExit):
            replay.compare("agents/scrum-review-code.md", "--output=/tmp/x", "v2", run=lambda *a: None, repo=self.repo)


class CostCapTest(CaseBase):
    def test_stops_at_gate_budget(self):
        cases = [self.make_case(f"reg-{i}", kind="clean", expected=()) for i in range(5)]
        run, seen = self.fake("VERDICT: PASS\n## Findings\n", cost=5.0)
        with mock.patch.object(replay, "REPLAY_PARALLEL", 1):
            res = replay.run_set(cases, "prompt", run, 12.0, [0.0])
        self.assertEqual(len(seen), 3)  # 5, 10, 15: past 12 after the third, so no fourth session
        self.assertEqual([r["error"] for r in res], [None, None, None, "budget", "budget"])

    def test_sample_is_half_and_half_and_stable_within_week(self):
        for i in range(10):
            for kind in ("sendback", "clean"):
                d = self.rdir / "cases" / f"{kind}-{i}"
                d.mkdir(parents=True)
                (d / "case.json").write_text(json.dumps({"kind": kind}))
        cases = replay.all_cases()
        monday = datetime(2026, 12, 14, 1, 0, tzinfo=timezone.utc).timestamp()
        picked = replay.sample(cases, 6, replay.week_seed(monday))
        self.assertEqual(sorted(p.name.split("-")[0] for p in picked), ["clean"] * 3 + ["sendback"] * 3)
        self.assertEqual(replay.week_seed(monday), "2026-W51")
        for later in (monday + 86400, monday + 6 * 86400):
            self.assertEqual(replay.sample(cases, 6, replay.week_seed(later)), picked)
        self.assertEqual(replay.week_seed(monday + 7 * 86400), "2026-W52")

    def test_day_max(self):
        now = time.time()
        self.rdir.mkdir(parents=True, exist_ok=True)
        (self.rdir / "gates.log").write_text(f"{now - 2 * 86400:.0f}\told\n{now - 3600:.0f}\ta\n{now - 60:.0f}\tb\n")
        self.assertEqual(replay.gates_today(now), 2)
        d = self.scrum / "digests" / "001"
        d.mkdir(parents=True)
        (d / "proposals.json").write_text("{}")
        run, seen = self.fake("VERDICT: PASS\n")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(replay.gate(d, run=run, now=now), 1)
        self.assertEqual(seen, [])
        self.assertFalse((d / "replay.json").exists())
        self.assertEqual(replay.gates_today(now), 2)
        self.assertFalse((self.rdir / "gate.lock").exists())

    def test_no_real_launch_under_unittest(self):
        marker = self.tmp / "launched"
        with self.assertRaises(replay.LaunchRefused):
            replay.launch(["touch", str(marker)], str(self.tmp), 5)
        self.assertFalse(marker.exists())
        case = self.make_case(kind="clean", expected=())
        res = replay.run_case(case, "prompt")
        self.assertEqual((res["error"], res["cost_usd"]), ("real claude launch refused under unittest", 0.0))


class GateTest(CaseBase):
    def add_origin(self):
        """Commit the checkout and push it to a bare origin, so the gate can read origin/main."""
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "agent")
        bare = self.tmp / "origin.git"
        subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True, capture_output=True)
        self.git("remote", "add", "origin", str(bare))
        self.git("push", "-q", "origin", "main")

    def held_agent(self, text="keep\nold rule\n"):
        agent = self.repo / "agents" / "scrum-review-code.md"
        agent.parent.mkdir()
        agent.write_text(text)
        d = self.scrum / "digests" / "002"
        d.mkdir(parents=True)
        (d / "proposals.json").write_text(json.dumps({"proposals": [{
            "id": "p1", "target": str(agent), "why": "w", "old": "old rule", "new": "new rule",
            "status": "queued", "reason": "replay pending"}]}))
        return agent, d

    def test_gate_reads_origin_not_checkout(self):
        agent, d = self.held_agent()
        self.make_case("reg-1")
        self.add_origin()
        agent.write_text("keep\nold rule\nlocal only\n")  # edited, unpushed
        run = lambda argv, cwd, timeout: subprocess.CompletedProcess(argv, 1, "", "stop")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(replay.gate(d, run=run), 0)
        res = json.loads((d / "replay.json").read_text())["agents/scrum-review-code.md"]
        self.assertEqual(res["baseline"], hashlib.sha256(b"keep\nold rule\n").hexdigest())
        self.assertEqual(res["candidate"], hashlib.sha256(b"keep\nnew rule\n").hexdigest())

    def test_gate_inconclusive_when_origin_unreadable(self):
        agent, d = self.held_agent()
        self.make_case("reg-1")  # no origin remote: the fetch fails
        run = lambda argv, cwd, timeout: subprocess.CompletedProcess(argv, 1, "", "stop")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(replay.gate(d, run=run), 0)
        res = json.loads((d / "replay.json").read_text())["agents/scrum-review-code.md"]
        self.assertEqual(res["verdict"], "inconclusive")
        self.assertTrue(res["reason"].startswith("replay inconclusive: agents/scrum-review-code.md unreadable at origin: "), res["reason"])
        self.assertNotIn("baseline", res)
        self.assertNotIn("candidate", res)

    def test_gate_writes_verdict_for_held_target(self):
        agent = self.repo / "agents" / "scrum-review-code.md"
        agent.parent.mkdir()
        agent.write_text("keep\nold rule\n")
        self.add_origin()
        self.make_case("reg-1")
        d = self.scrum / "digests" / "002"
        d.mkdir(parents=True)
        held = lambda pid, **kw: {"id": pid, "target": str(agent), "why": "w", "old": "old rule", "new": "new rule",
                                  "status": "queued", "reason": "replay pending", **kw}
        (d / "proposals.json").write_text(json.dumps({"proposals": [held("p1"), held("p2", status="skipped")]}))
        prompts = []

        def run(argv, cwd, timeout):
            if "--agent" not in argv:
                return subprocess.CompletedProcess(argv, 0, json.dumps({"result": '{"pairs": [[1, 1]]}', "total_cost_usd": 0.1}), "")
            body = json.loads(argv[argv.index("--agents") + 1])["replay-review-code"]["prompt"]
            prompts.append(body)
            job_dir = Path(next(l for l in argv[2].splitlines() if l.startswith("JOB_DIR="))[8:])
            text = "VERDICT: CHANGES\n## Findings\n1. [blocking] bug A\n" if "old rule" in body else "VERDICT: PASS\n"
            (job_dir / "round-1" / "review-code.md").write_text(text)
            return subprocess.CompletedProcess(argv, 0, json.dumps({"result": "ok", "total_cost_usd": 0.2}), "")
        now = time.time()
        with redirect_stdout(io.StringIO()):
            self.assertEqual(replay.gate(d, run=run, now=now), 0)
        self.assertEqual(sorted(prompts), ["keep\nnew rule\n", "keep\nold rule\n"])
        self.assertEqual(json.loads((d / "replay.json").read_text()), {"agents/scrum-review-code.md": {
            "verdict": "fail", "reason": "replay: found 0 of 2 known bugs (was 1), 0 false positives (was 0)", "pids": ["p1"],
            "baseline": hashlib.sha256(b"keep\nold rule\n").hexdigest(),
            "candidate": hashlib.sha256(b"keep\nnew rule\n").hexdigest()}})
        self.assertEqual(replay.gates_today(now), 1)
        self.assertFalse((self.rdir / "gate.lock").exists())

    def test_gate_refuses_while_another_runs(self):
        self.rdir.mkdir(parents=True)
        other = subprocess.Popen(["sleep", "60"])
        self.addCleanup(lambda: (other.kill(), other.wait()))
        (self.rdir / "gate.lock").write_text(f"{other.pid}\n")
        d = self.scrum / "digests" / "001"
        d.mkdir(parents=True)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(replay.gate(d, run=lambda *a: None), 1)
        self.assertTrue(replay.gate_alive())
        self.assertEqual((self.rdir / "gate.lock").read_text(), f"{other.pid}\n")
        self.assertFalse((self.rdir / "gates.log").exists())

    def test_gate_accepts_lock_naming_itself(self):
        self.rdir.mkdir(parents=True)
        (self.rdir / "gate.lock").write_text(f"{os.getpid()}\n")
        d = self.scrum / "digests" / "001"
        d.mkdir(parents=True)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(replay.gate(d, run=lambda *a: None), 0)
        self.assertEqual(len((self.rdir / "gates.log").read_text().splitlines()), 1)

    def test_gate_waits_for_handover_from_parent(self):
        self.rdir.mkdir(parents=True)
        (self.rdir / "gate.lock").write_text(f"{os.getppid()}\n")
        d = self.scrum / "digests" / "001"
        d.mkdir(parents=True)
        threading.Timer(0.3, replay.write_lock, args=(os.getpid(),)).start()
        with redirect_stdout(io.StringIO()):
            self.assertEqual(replay.gate(d, run=lambda *a: None), 0)

    def test_two_gates_one_slot(self):
        """Two gates at once with one slot left under REPLAY_DAY_MAX log one start: the lock is held across check and append."""
        now = time.time()
        self.rdir.mkdir(parents=True)
        (self.rdir / "gates.log").write_text(f"{int(now) - 60}\ta\n")
        d = self.scrum / "digests" / "001"
        d.mkdir(parents=True)
        other = subprocess.Popen(["sleep", "60"])
        self.addCleanup(lambda: (other.kill(), other.wait()))
        pids, codes, barrier = [os.getpid(), other.pid], [], threading.Barrier(2)
        orig = replay.take_lock

        def take(_pid):  # each thread plays one gate process
            return orig(pids[int(threading.current_thread().name)])

        def run_gate(i):
            threading.current_thread().name = str(i)
            barrier.wait()
            codes.append(replay.gate(d, run=lambda *a: None, now=now, out=lambda *_: None))
        with mock.patch.object(replay, "take_lock", side_effect=take), \
                mock.patch.object(replay, "gates_today", side_effect=lambda n, g=replay.gates_today: (time.sleep(0.2), g(n))[1]):
            ts = [threading.Thread(target=run_gate, args=(i,)) for i in range(2)]
            for t in ts:
                t.start()
            for t in ts:
                t.join(60)
        self.assertEqual(sorted(codes), [0, 1])
        self.assertEqual(len((self.rdir / "gates.log").read_text().splitlines()), 2)


class LockTest(Base):
    def dead_pid(self):
        p = subprocess.Popen(["true"])
        p.wait()
        return p.pid

    def lock(self):
        return self.rdir / "gate.lock"

    def test_free_lock_is_created(self):
        self.assertIsNone(replay.take_lock(os.getpid()))
        self.assertEqual(self.lock().read_text(), f"{os.getpid()}\n")

    def test_live_other_pid_keeps_lock(self):
        self.rdir.mkdir()
        other = subprocess.Popen(["sleep", "60"])
        self.addCleanup(lambda: (other.kill(), other.wait()))
        self.lock().write_text(f"{other.pid}\n")
        self.assertEqual(replay.take_lock(os.getpid()), other.pid)
        self.assertEqual(self.lock().read_text(), f"{other.pid}\n")

    def test_dead_pid_is_taken_over(self):
        self.rdir.mkdir()
        self.lock().write_text(f"{self.dead_pid()}\n")
        self.assertIsNone(replay.take_lock(os.getpid()))
        self.assertEqual(self.lock().read_text(), f"{os.getpid()}\n")

    def test_garbage_lock_is_taken_over(self):
        self.rdir.mkdir()
        self.lock().write_text("junk\n")
        self.assertIsNone(replay.take_lock(os.getpid()))
        self.assertEqual(self.lock().read_text(), f"{os.getpid()}\n")

    def test_own_pid_counts_as_held(self):
        self.rdir.mkdir()
        self.lock().write_text(f"{os.getpid()}\n")
        self.assertIsNone(replay.take_lock(os.getpid()))
        self.assertEqual(self.lock().read_text(), f"{os.getpid()}\n")

    def test_race_over_dead_lock_has_one_winner(self):
        self.rdir.mkdir()
        other = subprocess.Popen(["sleep", "60"])
        self.addCleanup(lambda: (other.kill(), other.wait()))
        for _ in range(20):
            self.lock().write_text(f"{self.dead_pid()}\n")
            ids, got, barrier = [os.getpid(), other.pid], {}, threading.Barrier(2)

            def run(i):
                barrier.wait()
                got[i] = replay.take_lock(ids[i])
            ts = [threading.Thread(target=run, args=(i,)) for i in range(2)]
            for t in ts:
                t.start()
            for t in ts:
                t.join(60)
            winners = [i for i in (0, 1) if got[i] is None]
            self.assertEqual(len(winners), 1, got)
            self.assertEqual(got[1 - winners[0]], ids[winners[0]])
            self.assertEqual(self.lock().read_text(), f"{ids[winners[0]]}\n")

    def test_candidate_text_swaps_only_unique_old(self):
        props = [{"old": "a", "new": "A"}, {"old": "b", "new": "B"}, {"old": "gone", "new": "X"}]
        self.assertEqual(replay.candidate_text("a b b\n", props), "A b b\n")


class WriteTextTest(unittest.TestCase):
    def test_write_text_utf8_atomic(self):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", str(d)]))
        text = "Caf\u00e9 \U0001F916\n"
        replay.write_text(d / "a.txt", text)
        self.assertEqual((d / "a.txt").read_text(encoding="utf-8"), text)
        # an ASCII locale must not change the stored bytes
        here = str(Path(replay.__file__).resolve().parent)
        code = (f"import sys; sys.path.insert(0, {here!r}); import replay; from pathlib import Path; "
                f"replay.write_text(Path({str(d / 'b.txt')!r}), {ascii(text)})")
        env = {**os.environ, "LC_ALL": "C", "LANG": "C", "PYTHONUTF8": "0", "PYTHONCOERCECLOCALE": "0"}
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((d / "b.txt").read_bytes(), b"Caf\xc3\xa9 \xf0\x9f\xa4\x96\n")
        self.assertEqual(sorted(p.name for p in d.iterdir()), ["a.txt", "b.txt"])


if __name__ == "__main__":
    unittest.main()
