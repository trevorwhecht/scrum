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
        self.now = int(time.time())  # run log names carry whole seconds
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

    def job(self, job_id, ask="Thing", project="alpha", ago=1.0, wait=None, run=None, tokens=None, **entry):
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


class TimingTest(Base):
    def row(self, out, size, name):
        return self.table(out)[size, name]

    def test_medians_from_timing_row(self):
        self.job("1-a", wait=60, run=120, tokens=1000)
        self.job("2-b", wait=120, run=600, tokens=3000)
        self.job("3-c", wait=30, run=45, tokens=20000, ago=2)
        self.job("4-h", "check x", wait=600, run=900)
        questions = self.tmp / "alpha" / "scrum" / "questions.log"
        done = self.now - DAY
        with questions.open("w") as f:  # asked for 300 s of the 900, inside 4-h
            f.write(json.dumps({"date": self.iso(done - 400), "job": "4-h", "options": []}) + "\n")
            f.write(json.dumps({"date": self.iso(done - 100), "job": "4-h", "kind": "answer"}) + "\n")
        out = self.report()
        self.assertEqual(self.row(out, "build", "median wait"), ("1m", "-"))
        self.assertEqual(self.row(out, "build", "median run"), ("2m", "-"))
        self.assertEqual(self.row(out, "build", "median tokens"), ("3,000", "-"))
        self.assertEqual(self.row(out, "quick", "median wait"), ("10m", "-"))
        self.assertEqual(self.row(out, "quick", "median run"), ("10m", "-"))

    def test_unknown_values_are_not_zero(self):
        self.job("1-a", wait=50, run=40, tokens=500)
        self.job("2-b")  # no start log: no wait, no run time; no transcript rows
        out = self.report()
        self.assertEqual(self.row(out, "build", "jobs"), ("2", "-"))
        self.assertEqual(self.row(out, "build", "median wait"), ("50s", "-"))
        self.assertEqual(self.row(out, "build", "median run"), ("40s", "-"))
        self.assertEqual(self.row(out, "build", "median tokens"), ("500", "-"))
        self.assertEqual(self.row(out, "quick", "median wait"), ("-", "-"))

    def test_run_time_is_never_below_zero(self):
        self.job("1-a", wait=60, run=10)
        done = self.now - DAY
        lines = [{"date": self.iso(done - 70), "job": "1-a", "options": []},
                 {"date": self.iso(done), "job": "1-a", "kind": "answer"}]
        (self.tmp / "alpha" / "scrum" / "questions.log").write_text("".join(json.dumps(x) + "\n" for x in lines))
        self.assertEqual(self.row(self.report(), "build", "median run"), ("0s", "-"))

    def test_direct_runs(self):
        lines = [{"at": self.iso(self.now - DAY), "entry": "e", "seconds": 4, "ok": True},
                 {"at": self.iso(self.now - DAY), "entry": "e", "seconds": 8, "ok": True},
                 {"at": self.iso(self.now - DAY), "entry": "e", "seconds": 900, "ok": False},
                 {"at": self.iso(self.now - 40 * DAY), "entry": "e", "seconds": 900, "ok": True},
                 {"entry": "e", "seconds": 900, "ok": True},
                 {"at": self.iso(self.now - DAY), "entry": "e", "ok": True}]
        (self.tmp / "alpha" / "scrum" / "direct-runs.jsonl").write_text(
            "".join(json.dumps(x) + "\n" for x in lines) + "not json\n")
        out = self.report()
        self.assertEqual(self.row(out, "direct", "jobs"), ("2", "-"))
        self.assertEqual(self.row(out, "direct", "median wait"), ("0s", "-"))
        self.assertEqual(self.row(out, "direct", "median run"), ("6s", "-"))
        self.assertEqual(self.row(out, "direct", "median tokens"), ("0", "-"))


class SplitTest(Base):
    def day(self, ago):
        return datetime.fromtimestamp(self.now - ago * DAY).strftime("%Y-%m-%d")

    def test_split_flag(self):
        self.job("1-a", ago=10)
        self.job("2-b", ago=3)
        self.job("3-c", ago=1)
        (self.tmp / "alpha" / "scrum" / "direct-runs.jsonl").write_text(
            json.dumps({"at": self.iso(self.now - 3 * DAY), "seconds": 2, "ok": True}) + "\n")
        out = self.report(split=self.day(3))
        self.assertIn("split " + self.day(3), out.splitlines()[0])
        self.assertEqual(self.table(out)["build", "jobs"], ("1", "2"))
        self.assertEqual(self.table(out)["direct", "jobs"], ("-", "1"))

    def test_split_default_earliest_size_header(self):
        self.add_project("beta")
        self.job("1-a", ago=10, ask="x")
        self.job("2-b", ago=5, ask="Size: huge\nx")
        self.job("3-c", ago=4, ask="Size: quick\nx", project="beta")
        self.job("4-d", ago=2, ask="Size: quick\nx")
        self.job("5-e", ago=6, ask="Size: build\nx", stage="aborted", project="beta")
        out = self.report()
        self.assertIn("split " + self.day(6), out.splitlines()[0])
        self.assertEqual(self.table(out)["quick", "jobs"], ("-", "2"))

    def test_split_date_is_feature_mtime_not_updated(self):
        self.job("1-a", ago=1, wait=3 * DAY, run=1)
        self.assertEqual(self.table(self.report(split=self.day(2)))["build", "jobs"], ("1", "-"))

    def test_job_without_feature_md(self):
        self.job("1-a", ago=1)
        folder = self.tmp / "alpha" / "scrum" / "jobs" / "1-a"
        (folder / "feature.md").unlink()
        (folder / "spec.md").write_text("Play music\n")
        self.assertEqual(self.table(self.report(split=self.day(2)))["build", "jobs"], ("-", "1"))
        out = self.report()
        self.assertIn("split none", out.splitlines()[0])
        self.assertEqual(self.table(out)["build", "jobs"], ("1", "-"))
        self.assertEqual(out.splitlines()[-2:], ["Costliest for the least work:", "  none"])

    def test_split_uses_local_dates_across_daylight_saving(self):
        with mock.patch.dict(os.environ, {"TZ": "America/Los_Angeles"}):
            tzset = getattr(time, "tzset", lambda: None)  # this Python build may lack tzset
            tzset()
            self.addCleanup(tzset)
            for split, before, after in (("2026-03-08", (2026, 3, 7, 23, 30), (2026, 3, 8, 23, 30)),
                                         ("2026-11-01", (2026, 10, 31, 23, 30), (2026, 11, 1, 23, 30))):
                with self.subTest(split=split):
                    self.now = int(datetime(*after[:3]).timestamp()) + 3 * DAY
                    at = [self.iso(datetime(*t).timestamp()) for t in (before, after)]
                    (self.tmp / "alpha" / "scrum" / "direct-runs.jsonl").write_text(
                        "".join(json.dumps({"at": a, "seconds": 1, "ok": True}) + "\n" for a in at))
                    self.assertEqual(self.table(self.report(split=split))["direct", "jobs"], ("1", "1"))
        tzset()

    def test_split_none_leaves_after_empty(self):
        self.job("1-a", ask="x", wait=60, run=60, tokens=100)
        out = self.report()
        self.assertIn("split none", out.splitlines()[0])
        t = self.table(out)
        self.assertEqual([v[1] for v in t.values()], ["-"] * 12)
        self.assertEqual(t["build", "jobs"], ("1", "-"))

    def test_split_bad_date(self):
        for bad in ("2026-13-01", "2026-1-5", "20260105", "soon", ""):
            with self.subTest(bad=bad):
                with self.assertRaises(SystemExit) as e:
                    self.report(split=bad)
                self.assertEqual(str(e.exception), "size-report: --split must be YYYY-MM-DD, got " + repr(bad))


class TypeTest(Base):
    def listed(self, out):
        lines = out.splitlines()
        rest = lines[lines.index("Costliest for the least work:") + 1:]
        return [line.strip() for line in rest if line.startswith("  ")]

    def test_task_types(self):
        cases = (
            ("label printing", "Reprint the shipping label for the blue hoodies"),
            ("label printing", "Print two labels for the ink shelf"),
            ("saving a shop note", "Lane: simple \u2014 knowledge save. Red ink needs a second flash"),
            ("saving a shop note", "Mixing tip: stir the base first"),
            ("film and print files", "Make the gang sheet for Friday"),
            ("film and print files", "VectorCraft the logo"),
            ("sending a text", "Send Sam a text that the shirts are ready"),
            ("sending a text", "Task, run right away: text Sam that we are closed"),
            ("sending a text", "# Lane: task. Send this with iMessage to Sam"),
            ("sending a text", "# text Sam that we are closed"),
            ("sending a text", "Lane: task. text Sam that we are closed"),
            ("order lookup", "Pull up the Hernandez order"),
            ("order lookup", "Size: quick\nLane: task\nCan you find that order from May"),
            ("music", "Put on a Spotify playlist in the shop and keep it going"),
            ("status question", "How long until the dryer is free"),
            ("status question", "Give me an ETA on the banners"),
            ("job board changes", "Put the hats on the live board"),
            ("job board changes", "Move the Smith job to Friday"),
            (None, "Sweep the floor"),
            (None, "Fix the text on the page"),
            (None, "Sweep the floor " * 14 + "then play music"),
        )
        for n, (kind, ask) in enumerate(cases):
            with self.subTest(ask=ask):
                self.boards["alpha"] = []
                self.job(f"{n}-t", "Size: build\n" + ask if "Size:" not in ask else ask)
                got = self.listed(self.report())
                self.assertEqual(got, ["none"] if kind is None else [kind + ": 1 job, median run -, median tokens -"])

    def test_types_exclude_pr_registry_match_and_direct(self):
        self.job("1-a", "Size: build\nCheck the order for Sam", pr="https://x/pull/1")
        self.job("2-b", "Size: build\nopen order 560")
        self.job("3-c", "Size: direct\nCheck the order for Sam")
        self.job("4-d", "Size: quick\nCheck the order for Sam", stage="spec")
        self.assertEqual(self.listed(self.report()), ["none"])
        self.job("5-e", "Size: quick\nCheck the order for Sam", wait=60, run=120, tokens=1500)
        self.assertEqual(self.listed(self.report()),
                         ["order lookup: 1 job, median run 2m, median tokens 1,500"])

    def test_type_ranking_and_top_five(self):
        self.add_project("beta")
        self.job("1-a", "Play some music tonight please", wait=1, run=60, tokens=100)
        self.job("2-b", "Put a song on", project="beta", wait=1, run=60, tokens=900)
        self.job("3-c", "Mixing tip: stir", wait=1, run=600, tokens=500)
        self.job("4-d", "Make the gang sheet", wait=1, run=30, tokens=500)
        self.job("5-e", "Print the label", wait=1, run=30, tokens=500)
        self.job("6-f", "Put it on the live board", wait=1, run=10, tokens=20)
        self.job("7-g", "How long is the queue", wait=1, run=900)
        self.assertEqual(self.listed(self.report()), [
            "music: 2 jobs, median run 1m, median tokens 500",
            "saving a shop note: 1 job, median run 10m, median tokens 500",
            "film and print files: 1 job, median run 30s, median tokens 500",
            "label printing: 1 job, median run 30s, median tokens 500",
            "job board changes: 1 job, median run 10s, median tokens 20"])


class BacklogTest(Base):
    MUSIC = ("Direct script for music: 1 quick or build asks in 30 days with no repo diff, median run 2m, "
             "median tokens 1,500; add a script and a direct-tasks.json entry in skills/trevskills-scrum/")

    def items(self):
        return board.backlog_items(self.dir)

    def music(self, job_id="1-a"):
        self.job(job_id, "Put some music on in the shop please thanks", wait=60, run=120, tokens=1500)

    def filed(self):
        return self.report(file_backlog=True).splitlines()[-1]

    def test_dedupe_same_type_twice(self):
        self.music()
        first = self.filed()
        [item] = self.items()
        self.assertEqual(item["text"], self.MUSIC)
        self.assertEqual(first, "music: #" + item["id"] + " added")
        self.assertEqual(self.filed(), "music: #" + item["id"] + " already on the backlog")
        self.assertEqual(len(self.items()), 1)

    def test_dedupe_two_types(self):
        self.music()
        self.job("2-b", "Make the gang sheet")
        out = self.report(file_backlog=True).splitlines()
        self.assertEqual(len(self.items()), 2)
        self.assertEqual([line.split(":")[0] for line in out[-2:]], ["music", "film and print files"])
        self.assertTrue(all(line.endswith(" added") for line in out[-2:]))
        self.assertIn("median run -, median tokens -; add", self.items()[1]["text"])

    def test_dedupe_changed_counts(self):
        self.music()
        self.filed()
        self.music("2-b")
        self.assertIn(" already on the backlog", self.filed())
        self.assertEqual([i["text"] for i in self.items()], [self.MUSIC])

    def test_dedupe_claimed_and_ticked_items(self):
        self.music()
        self.dir.mkdir(parents=True)
        path = self.dir / "backlog.md"
        for line in ("- [x] Direct script for music: old {#abcd} \u2192 900-job", "- [x] Direct script for music: old {#abcd}",
                     "- [ ] Direct script for music: old {#abcd}"):
            with self.subTest(line=line):
                path.write_text("# Backlog\n" + line + "\n")
                self.assertEqual(self.filed(), "music: #abcd already on the backlog")
                self.assertEqual(path.read_text(), "# Backlog\n" + line + "\n")

    def test_unless_any_writes_nothing(self):
        board.backlog_op(self.dir, "add", text="Direct script for music: one")
        before = (self.dir / "backlog.md").read_text()
        self.assertIsNone(board.backlog_op(self.dir, "add", text="two", unless_any="for music:"))
        self.assertEqual((self.dir / "backlog.md").read_text(), before)

    def test_cli_files_the_backlog(self):
        self.music()
        out = io.StringIO()
        with redirect_stdout(out):
            board.main(["--dir", str(self.dir), "size-report", "--file-backlog"])
        self.assertIn(" added", out.getvalue())
        self.assertEqual(len(self.items()), 1)


class WorkerTest(Base):
    def test_file_backlog_refused_on_worker(self):
        self.job("1-a", "Play music")
        for name, value in (("SCRUM_SHOP", "1"), ("CLAUDE_CODE_REMOTE", "true"), ("SCRUM_API_WORKER", "1")):
            with self.subTest(name=name), mock.patch.dict(os.environ, {name: value}):
                with self.assertRaises(SystemExit) as e:
                    self.report(file_backlog=True)
                self.assertEqual(str(e.exception), "size-report: --file-backlog runs only on the main Mac")
                self.assertFalse(self.dir.exists())
                self.assertIn("median tokens", self.report())


if __name__ == "__main__":
    unittest.main()
