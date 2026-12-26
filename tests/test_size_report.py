import io, json, os, sys, tempfile, time, unittest  # noqa: E401
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parents[1] / "skills" / "trevskills-scrum"
sys.path.insert(0, str(SKILL))
import board  # noqa: E402

DAY = 86400
SIZES = ("direct", "quick", "build")


class Base(unittest.TestCase):
    """Temp repos, registry and transcripts; no worker env vars."""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = Path(t.name).resolve()
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for name in ("SCRUM_SHOP", "CLAUDE_CODE_REMOTE", "SCRUM_API_WORKER", "SCRUM_DIRECT_TASKS"):
            os.environ.pop(name, None)
        os.environ["SCRUM_REGISTRY"] = str(self.tmp / "projects.json")
        os.environ["SCRUM_TRANSCRIPTS"] = str(self.tmp / "transcripts")
        self.now = time.time()
        self.boards = {}
        self.dir = self.tmp / "own" / "scrum"
        self.add_project("alpha")

    def add_project(self, name):
        (self.tmp / name / "scrum" / "runs").mkdir(parents=True)
        self.boards[name] = []
        self.save(name)
        (self.tmp / "projects.json").write_text(json.dumps([str(self.tmp / n) for n in self.boards]))

    def save(self, name):
        (self.tmp / name / "scrum" / "board.json").write_text(json.dumps({"jobs": self.boards[name]}))

    def iso(self, epoch):
        return datetime.fromtimestamp(epoch, timezone.utc).isoformat()

    def job(self, job_id, ask="Size: build\nThing", project="alpha", ago=1.0, wait=None, run=None, tokens=None, **entry):
        """A done job ended `ago` days back; with wait and run (secs) its feature.md and start log say so."""
        scrum = self.tmp / project / "scrum"
        done = self.now - ago * DAY
        folder = scrum / "jobs" / job_id
        folder.mkdir(parents=True)
        (folder / "feature.md").write_text(ask + "\n")
        created = done - (wait or 0) - (run or 0)
        os.utime(folder / "feature.md", (created, created))
        if wait is not None:
            stamp = datetime.fromtimestamp(created + wait, timezone.utc).strftime("%Y%m%d-%H%M%S")
            (scrum / "runs" / f"{stamp}-start-{job_id}.log").write_text("")
        if tokens is not None:
            self.transcript(job_id, project, tokens, done)
        self.boards[project].append({"id": job_id, "stage": "done", "updatedAt": self.iso(done), **entry})
        self.save(project)

    def transcript(self, job_id, project, tokens, at):
        d = self.tmp / "transcripts" / "p"
        d.mkdir(parents=True, exist_ok=True)
        row = {"type": "assistant", "timestamp": self.iso(at - 1),
               "cwd": str(self.tmp / project / ".claude" / "worktrees" / f"scrum-{job_id}"),
               "message": {"id": f"m-{job_id}", "usage": {"input_tokens": tokens}, "model": "claude-sonnet-5-6"}}
        (d / f"{job_id}.jsonl").write_text(json.dumps(row) + "\n")

    def report(self, **kw):
        return board.cmd_size_report(self.dir, now=self.now, **kw)

    def table(self, out):
        """{(size, row name): (before, after)}"""
        got, size = {}, None
        for line in out.splitlines():
            words = line.split()
            if words and words[0] in SIZES:
                size = words[0]
            elif size and line.startswith("  ") and words[:1] in (["jobs"], ["median"]):
                got[size, " ".join(words[:-2])] = tuple(words[-2:])
        return got


class ScopeTest(Base):
    def test_report_all_projects_by_size(self):
        self.add_project("beta")
        self.job("1-a", "Size: direct\nx")
        self.job("2-b", "Size: quick\nx")
        self.job("3-c", "Size: build\nx", project="beta")
        self.job("4-d", "Size: build\nx")
        before = sorted((p, p.stat().st_mtime_ns) for p in self.tmp.rglob("*"))
        out = self.report()
        self.assertRegex(out.splitlines()[0], r"since \d{4}-\d\d-\d\d, split ")
        self.assertEqual([w[0] for w in (line.split() for line in out.splitlines()) if w and w[0] in SIZES],
                         ["direct", "quick", "build"])
        t = self.table(out)
        self.assertEqual(list(t)[:4], [("direct", "jobs"), ("direct", "median wait"), ("direct", "median run"),
                                       ("direct", "median tokens")])
        self.assertEqual([sum(int(v) for v in t[s, "jobs"] if v != "-") for s in SIZES], [1, 1, 2])
        self.assertEqual(before, sorted((p, p.stat().st_mtime_ns) for p in self.tmp.rglob("*")))

    def test_report_skips_other_stages_lanes_and_old_jobs(self):
        self.job("1-a")
        for n, stage in enumerate(("waiting", "spec", "build", "check", "running", "cloud", "needs-human", "aborted")):
            self.job(f"2{n}-b", stage=stage)
        self.job("3-c", lane="runall")
        self.job("4-d", lane="bigboy")
        self.job("5-e", ago=31)
        self.assertEqual(sorted(self.table(self.report())["build", "jobs"]), ["-", "1"])

    def test_report_skips_broken_board(self):
        self.add_project("beta")
        (self.tmp / "beta" / "scrum" / "board.json").write_text("{nope")
        self.job("1-a")
        err = io.StringIO()
        with redirect_stderr(err):
            out = self.report()
        self.assertEqual(sorted(self.table(out)["build", "jobs"]), ["-", "1"])
        self.assertEqual(len(err.getvalue().splitlines()), 1)
        self.assertIn("beta", err.getvalue())

    def test_cli_prints_the_report(self):
        self.job("1-a")
        out = io.StringIO()
        with redirect_stdout(out):
            board.main(["--dir", str(self.dir), "size-report"])
        self.assertIn("median tokens", out.getvalue())


if __name__ == "__main__":
    unittest.main()
