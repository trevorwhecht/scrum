"""board.py e2e-weekly (job 2346): Check gate E2E runs and the scrum-review-e2e cost per job, the week before job 2334's
fast-lane E2E merge vs the week ending now, across every registered project."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum"))
import board  # noqa: E402

DAY = 86400
SINCE = 1_700_000_000  # 2023-11-14T22:13:20Z
NOW = SINCE + 10 * DAY  # after window: [SINCE + 3d, SINCE + 10d)


def row(agent, project, job, tokens):
    """A transcript_tokens row on opus with `tokens` input tokens and nothing else: $4 per million (PRICES_USD_PER_MTOK)."""
    return {"ts": 0, "input_tokens": tokens, "output_tokens": 0, "cache_read_input_tokens": 0,
            "cache_creation_input_tokens": 0, "model": "claude-opus-4", "project": project, "job": job,
            "agent": agent, "skill": None, "round": 0, "prompt_job": job, "transcript": "x"}


class E2eWeeklyTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.repo_a, self.repo_b = self.tmp / "a", self.tmp / "b"
        for r in (self.repo_a, self.repo_b):
            (r / "scrum" / "jobs").mkdir(parents=True)
        reg = self.tmp / "projects.json"
        reg.write_text(json.dumps([str(self.repo_a), str(self.repo_b)]))
        p = mock.patch.dict(os.environ, {"SCRUM_REGISTRY": str(reg)})
        p.start()
        self.addCleanup(p.stop)

    def check(self, repo, job, rnd, text, mtime):
        path = repo / "scrum" / "jobs" / job / f"round-{rnd}" / "check.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        os.utime(path, (mtime, mtime))
        return path

    def test_e2e_ran_cases(self):
        for text in ("CHECK: PASS\nE2E: exit 0, 5 passed\n", "CHECK: FAIL\nE2E: over budget, 3 passed, 2 not run\n",
                     "CHECK: PASS\nE2E: pre-existing, 1 failed on main\n", "Unit: ok. E2E: exit 0, 2 passed\n",
                     "- E2E: exit 0\n"):
            self.assertTrue(board.e2e_ran(text), text)
        for text in ("CHECK: PASS\nE2E: skipped, fast lane\n", "CHECK: PASS\nE2E: Skipped (no UI)\n",
                     "CHECK: PASS\nE2E: not run, no specs\n", "CHECK: PASS\nE2E: NOT RUN\n", "CHECK: PASS\nTest: ok\n",
                     "", "Unit: ok. E2E: skipped\n", "CHECK: PASS\nXE2E: exit 0\n",
                     "CHECK: PASS\nCheck: reused from round 1, HEAD unchanged\nE2E: exit 0, 5 passed\n"):
            self.assertFalse(board.e2e_ran(text), text)

    def test_before_and_after_counts(self):
        ran, skip = "CHECK: PASS\nE2E: exit 0, 3 passed\n", "CHECK: PASS\nE2E: skipped, fast lane\n"
        self.check(self.repo_a, "0001-x", 0, ran, SINCE - 2 * DAY)  # before
        self.check(self.repo_a, "0001-x", 1, ran, SINCE - 1)  # before (last second)
        self.check(self.repo_b, "0002-y", 0, ran, SINCE - 6 * DAY)  # before, other project
        self.check(self.repo_b, "0002-y", 1, skip, SINCE - 3 * DAY)  # skipped: not counted
        self.check(self.repo_a, "0003-z", 0, ran, SINCE - 8 * DAY)  # older than the before week
        self.check(self.repo_a, "0003-z", 1, ran, SINCE + DAY)  # between weeks: neither
        self.check(self.repo_a, "0004-w", 0, ran, NOW - DAY)  # after
        self.check(self.repo_a, "0004-w", 1, "CHECK: PASS\nCheck: reused from round 0, HEAD unchanged\nE2E: exit 0\n",
                   NOW - DAY)  # reuse: not counted twice
        self.check(self.repo_a, "0005-v", 0, ran, NOW + 60)  # in the future: not in [now - 7d, now)
        legacy = self.repo_a / "scrum" / "jobs" / "0004-w" / "check.md"  # legacy top-level: out of scope
        legacy.write_text(ran)
        os.utime(legacy, (NOW - DAY, NOW - DAY))
        before_rows = [row("scrum-review-e2e", "a", "0001-x", 1_000_000), row("scrum-review-e2e", "a", "0001-x", 500_000),
                       row("scrum-review-e2e", "b", "0002-y", 250_000), row("scrum-review-e2e", "a", None, 9_000_000),
                       row("scrum-builder", "a", "0001-x", 9_000_000)]
        after_rows = [row("scrum-review-e2e", "a", "0004-w", 1_000_000)]

        def tokens(start, end):
            return {(SINCE - 7 * DAY, SINCE): before_rows, (NOW - 7 * DAY, NOW): after_rows}[(start, end)]
        with mock.patch.object(board, "transcript_tokens", side_effect=tokens):
            out = board.cmd_e2e_weekly(now=NOW, since=SINCE)
        self.assertTrue(out["ready"])
        self.assertEqual(out["since"], SINCE)
        self.assertEqual(out["before"], {"start": "2023-11-07T22:13Z", "end": "2023-11-14T22:13Z", "e2e_runs": 3,
                                         "review_e2e_jobs": 2, "review_e2e_usd_per_job": 3.5})
        self.assertEqual(out["after"], {"start": "2023-11-17T22:13Z", "end": "2023-11-24T22:13Z", "e2e_runs": 1,
                                        "review_e2e_jobs": 1, "review_e2e_usd_per_job": 4.0})

    def test_line_text(self):
        self.check(self.repo_a, "0001-x", 0, "E2E: exit 0\n", SINCE - DAY)
        self.check(self.repo_b, "0002-y", 0, "E2E: exit 0\n", NOW - DAY)
        self.check(self.repo_b, "0002-y", 1, "E2E: exit 0\n", NOW - 2 * DAY)

        def tokens(start, end):
            if start < SINCE:
                return [row("scrum-review-e2e", "a", "0001-x", 1_000_000), row("scrum-review-e2e", "b", "0009-q", 333_333)]
            return [row("scrum-review-e2e", "b", "0002-y", 125_000)]
        with mock.patch.object(board, "transcript_tokens", side_effect=tokens):
            out = board.cmd_e2e_weekly(now=NOW, since=SINCE)
        self.assertEqual(out["line"], "E2E before/after fast-lane E2E: before 1 runs, $2.67 a review-e2e job over 2 jobs; "
                                      "after 2 runs, $0.50 a review-e2e job over 1 jobs")

    def test_week_without_transcripts(self):
        def tokens(start, end):
            return [] if start < SINCE else [row("scrum-builder", "a", "0001-x", 1_000_000)]
        with mock.patch.object(board, "transcript_tokens", side_effect=tokens):
            out = board.cmd_e2e_weekly(now=NOW, since=SINCE)
        self.assertIsNone(out["before"]["review_e2e_usd_per_job"])
        self.assertEqual(out["after"]["review_e2e_jobs"], 0)
        self.assertEqual(out["line"], "E2E before/after fast-lane E2E: before 0 runs, cost unknown (no transcripts); "
                                      "after 0 runs, no review-e2e jobs")
        self.assertNotIn("$0.00", out["line"])

    def test_frozen_before_week_reads_no_transcripts(self):
        frozen = {"start": "S", "end": "E", "e2e_runs": 49, "review_e2e_jobs": 10, "review_e2e_usd_per_job": 0.38,
                  "line": "49 runs, $0.38 a review-e2e job over 10 jobs"}
        since = board.FAST_E2E_SINCE
        calls = []

        def tokens(start, end):
            calls.append((start, end))
            return []
        with mock.patch.object(board, "E2E_BEFORE", frozen), mock.patch.object(board, "transcript_tokens", side_effect=tokens):
            out = board.cmd_e2e_weekly(now=since + 10 * DAY, since=since)
        self.assertEqual(out["before"], {k: v for k, v in frozen.items() if k != "line"})
        self.assertEqual(calls, [(since + 3 * DAY, since + 10 * DAY)])  # only the live after week
        self.assertIn("before 49 runs, $0.38 a review-e2e job over 10 jobs; after 0 runs", out["line"])

    def test_waits_for_a_week(self):
        with mock.patch.object(board, "transcript_tokens") as tt:
            out = board.cmd_e2e_weekly(now=SINCE + 7 * DAY - 1, since=SINCE)
        tt.assert_not_called()
        self.assertEqual(out, {"since": SINCE, "ready": False, "before": None, "after": None,
                               "line": "E2E before/after fast-lane E2E: waits until 2023-11-21T22:13Z"})
        with mock.patch.object(board, "transcript_tokens", return_value=[]) as tt:
            self.assertTrue(board.cmd_e2e_weekly(now=SINCE + 7 * DAY, since=SINCE)["ready"])
        self.assertEqual(tt.call_count, 2)

    def run_cli(self, *args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = board.main(["--dir", str(self.tmp / "nowhere"), "e2e-weekly", *args])
        return code or 0, json.loads(buf.getvalue())

    def test_cli_live_exit_codes(self):
        waiting = {"since": SINCE, "ready": False, "before": None, "after": None, "line": "w"}
        ready = {**waiting, "ready": True, "line": "r"}
        with mock.patch.object(board, "cmd_e2e_weekly", return_value=waiting):
            self.assertEqual(self.run_cli("--live"), (75, waiting))
            self.assertEqual(self.run_cli(), (0, waiting))
        with mock.patch.object(board, "cmd_e2e_weekly", return_value=ready):
            self.assertEqual(self.run_cli("--live"), (0, ready))
            self.assertEqual(self.run_cli(), (0, ready))

    def test_unreadable_check_md_skipped(self):
        if os.geteuid() == 0:
            self.skipTest("root reads any file")
        self.check(self.repo_a, "0001-x", 0, "E2E: exit 0\n", NOW - DAY)
        bad = self.check(self.repo_a, "0002-y", 0, "E2E: exit 0\n", NOW - DAY)
        bad.chmod(0)
        self.check(self.repo_b, "0003-z", 0, "E2E: exit 0\n", NOW - DAY)
        jobs_b = self.repo_b / "scrum" / "jobs"
        jobs_b.chmod(0)
        self.addCleanup(jobs_b.chmod, 0o755)
        self.addCleanup(bad.chmod, 0o644)
        with mock.patch.object(board, "transcript_tokens", return_value=[]):
            out = board.cmd_e2e_weekly(now=NOW, since=SINCE)
        self.assertEqual(out["after"]["e2e_runs"], 1)

    def test_usage_line(self):
        self.assertIn("  board.py e2e-weekly [--live]", board.__doc__)


if __name__ == "__main__":
    unittest.main()
