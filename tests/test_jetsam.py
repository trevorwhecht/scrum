"""Job 2185: jetsam.py reads macOS out-of-memory (JetsamEvent) reports, names the heavy step behind each, and
digest-start lists them under timing.md's `## Out of memory`."""
import io, json, os, shutil, subprocess, sys, tempfile, time, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "trevskills-scrum"
sys.path.insert(0, str(SKILL))
os.environ["SCRUM_MUTE"] = "1"
os.environ.setdefault("SCRUM_REGISTRY", os.path.join(tempfile.mkdtemp(), "projects.json"))
import board  # noqa: E402
import jetsam  # noqa: E402

PAGE = 16384  # this Mac's memoryStatus.pageSize


def utc(*parts):
    return datetime(*parts, tzinfo=timezone.utc).timestamp()


def proc(name, rpages, coalition, age_s=0.0):
    """One `processes` entry of a report; `age` in 24 MHz ticks."""
    return {"name": name, "rpages": rpages, "coalition": coalition, "age": int(age_s * 24_000_000), "pid": 1}


class JetsamTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.reports = self.dir / "reports"
        self.reports.mkdir()
        self.steps_log = self.dir / "machine" / "heavy-steps.log"
        self.steps_log.parent.mkdir()
        env = mock.patch.dict(os.environ, {"SCRUM_JETSAM_DIR": str(self.reports),
                                           "SCRUM_HEAVY_STEPS_LOG": str(self.steps_log),
                                           "SCRUM_MEMORY_HOLDERS_LOG": str(self.dir / "machine" / "memory-holders.log"),
                                           "SCRUM_REGISTRY": str(self.dir / "machine" / "projects.json"),
                                           "SCRUM_PULSE": str(self.dir / "machine" / "pulse.log"),
                                           "SCRUM_FREE_RAM": "80"})
        env.start()
        self.addCleanup(env.stop)

    def report(self, name, date, procs, page=PAGE, body=None):
        """Write reports/JetsamEvent-<name>.ips: a one-line JSON header, then the JSON body."""
        header = json.dumps({"bug_type": "298", "timestamp": date, "os_version": "macOS 15.8.3 (24H241)"})
        if body is None:
            body = json.dumps({"date": date, "memoryStatus": {"pageSize": page}, "processes": procs}, indent=2)
        path = self.reports / f"JetsamEvent-{name}.ips"
        path.write_text(header + "\n" + body)
        return path

    def dec4(self, name="2026-12-04-171135"):
        """Shaped like the 2026-12-04 17:11 event: a 3.4 GB node, 290 s old, in a claude.exe coalition."""
        return self.report(name, "2026-12-04 17:11:35.14 -0800", [
            proc("claude.exe", 30000, 1020), proc("node", 208353, 1020, 290), proc("node", 100000, 7, 9),
            proc("Spotify", 1000, 3)])

    def assertEvent(self, got, at, name, gb, started, node_gb, scrum_node):
        self.assertEqual(sorted(got), ["app", "app_gb", "at", "beside_claude", "gb", "name", "node_gb", "pid", "scrum_node", "started"])
        self.assertEqual((got["name"], got["scrum_node"]), (name, scrum_node))
        for key, want in (("at", at), ("gb", gb), ("started", started), ("node_gb", node_gb)):
            self.assertAlmostEqual(got[key], want, places=4, msg=key)

    def test_line_names_largest_app(self):
        path = self.report("app", "2026-12-17 09:03:00 +0000", [
            proc("Google Chrome Helper (Renderer)", 40000, 1) for _ in range(3)] + [
            proc("com.apple.Virtualization.VirtualMachine", 80000, 2)])
        event = jetsam.read_event(path)
        self.assertEqual(event["name"], "com.apple.Virtualization.VirtualMachine")
        self.assertEqual(event["app"], "Google Chrome")
        self.assertAlmostEqual(event["app_gb"], 1.96608, places=4)
        self.assertIn("largest app Google Chrome 2.0 GB", jetsam.line(event, []))
        own = jetsam.read_event(self.report("own", "2026-12-17 09:03:00 +0000", [
            proc("Google Chrome Helper (Renderer)", 90000, 1), proc("Google Chrome", 1000, 1)]))
        self.assertNotIn("largest app", jetsam.line(own, []))

    # --- criterion 1: events(since) ---
    def test_events_reads_largest_and_scrum_node(self):
        self.dec4("a")
        self.report("0", "2026-12-05 09:28:32.81 -0800", [
            proc("Spotify Helper (Renderer)", 273265, 9, 213828), proc("node", 50000, 1020), proc("claude.exe", 1000, 1020)])
        self.report("z", "2026-12-03 20:56:59.72 -0800", [
            proc("node", 1_000_000, 5, 31), proc("claude.exe", 2000, 6), proc("claude", 10, None)], page=4096)
        self.report("w", "2026-12-06 08:00:00 -0800", [proc("node", 9, None), proc("claude.exe", 1, None)])
        (self.reports / "Other-2026-12-04-171135.ips").write_text(self.dec4("copy").read_text())
        (self.reports / "JetsamEvent-copy.ips").unlink()
        dec3, dec4, dec5 = utc(2026, 12, 4, 4, 56, 59, 720000), utc(2026, 12, 5, 1, 11, 35, 140000), utc(2026, 12, 5, 17, 28, 32, 810000)
        dec6 = utc(2026, 12, 6, 16, 0, 0)
        got = jetsam.events()
        self.assertEqual(len(got), 4, got)  # one per JetsamEvent-*.ips, oldest first; Other-*.ips is not one
        self.assertEvent(got[0], dec3, "node", 4.096, dec3 - 31, 4.096, False)  # claude.exe sits in another coalition
        self.assertEvent(got[1], dec4, "node", 3.413655552, dec4 - 290, 5.052055552, True)
        self.assertEvent(got[2], dec5, "Spotify Helper (Renderer)", 4.47717376, dec5 - 213828, 0.8192, False)
        self.assertEvent(got[3], dec6, "node", 0.000147456, dec6, 0.000147456, False)  # no coalition: never a match
        self.assertEqual([e["at"] for e in jetsam.events(dec4)], [dec4, dec5, dec6])  # at or after since
        self.assertEqual([e["at"] for e in jetsam.events(dec4 + 0.01)], [dec5, dec6])
        self.assertEqual(jetsam.events(dec6 + 1), [])

    def test_events_skips_bad_reports(self):
        good = self.dec4()
        text = good.read_text()
        self.report("truncated", "", [], body=text.split("\n", 1)[1][:400])
        self.report("notjson", "", [], body="this is not json")
        self.report("list", "", [], body="[1, 2]")
        self.report("noprocs", "2026-12-04 17:11:35.14 -0800", [], body=json.dumps(
            {"date": "2026-12-04 17:11:35.14 -0800", "memoryStatus": {"pageSize": PAGE}}))
        self.report("emptyprocs", "2026-12-04 17:11:35.14 -0800", [])
        self.report("strprocs", "2026-12-04 17:11:35.14 -0800", [], body=json.dumps(
            {"date": "2026-12-04 17:11:35.14 -0800", "memoryStatus": {"pageSize": PAGE}, "processes": "node"}))
        self.report("baddate", "yesterday", [proc("node", 5, 1)])
        self.report("nopage", "2026-12-04 17:11:35.14 -0800", [], body=json.dumps(
            {"date": "2026-12-04 17:11:35.14 -0800", "memoryStatus": "x", "processes": [proc("node", 5, 1)]}))
        (self.reports / "JetsamEvent-headeronly.ips").write_text('{"bug_type":"298"}')
        (self.reports / "JetsamEvent-dir.ips").mkdir()  # unreadable: a folder
        (self.reports / "JetsamEvent-gone.ips").symlink_to(self.dir / "missing.ips")  # unreadable: a broken link
        self.report("oddprocs", "2026-12-05 00:00:00.5 +0000", [], body=json.dumps(
            {"date": "2026-12-05 00:00:00.5 +0000", "memoryStatus": {"pageSize": PAGE},
             "processes": ["junk", {"name": "node", "rpages": "many", "coalition": 1}, proc("Finder", 10, 2)]}))
        got = jetsam.events()
        self.assertEqual([(e["name"], e["at"]) for e in got], [("Finder", utc(2026, 12, 5, 0, 0, 0, 500000)),
                                                               ("node", utc(2026, 12, 5, 1, 11, 35, 140000))])
        self.assertAlmostEqual(got[0]["gb"], 0.00016384, places=10)
        self.assertEqual(got[0]["node_gb"], 0)  # a non-number rpages counts as 0 pages, so Finder is the largest
        with mock.patch.dict(os.environ, {"SCRUM_JETSAM_DIR": str(self.dir / "no-such-folder")}):
            self.assertEqual(jetsam.events(), [])
        self.assertEqual(jetsam.reports_dir(), self.reports)
        with mock.patch.dict(os.environ, {"SCRUM_JETSAM_DIR": ""}):
            self.assertEqual(jetsam.reports_dir(), Path("/Library/Logs/DiagnosticReports"))
            self.assertEqual(jetsam.events(), [], "under unittest with no SCRUM_JETSAM_DIR no real report is read")

    # --- criterion 3: steps_at and cause ---
    STRIPE = "scrum-2651-src-services-stripebookingservice-ts-mak"
    VENDOR = "scrum-234-move-vendor-integrations-and-blank-impor"

    def steps(self, *lines):
        self.steps_log.write_text("".join(f"{l}\n" for l in lines))

    def dec4_steps(self, *more):
        """heavy-steps.log around the 2026-12-04 event (01:11:35 UTC; its node started 01:06:45.14)."""
        self.steps(f"2026-12-05T01:13:02Z check {self.STRIPE} wait=91.3s run=378.3s load5=22.28 cores=8",  # 01:06:43.7
                   "garbage",
                   "2026-12-05T01:10:00Z check",
                   "2026-13-45T01:12:00Z check scrum-1-baddate wait=0.1s run=999.0s load5=1.00 cores=8",
                   "2026-12-05T01:12:00Z check scrum-2-badrun wait=0.1s run=abcs load5=1.00 cores=8",
                   f"2026-12-05T01:14:14Z check {self.VENDOR} wait=0.1s run=581.9s load5=20.81 cores=8",  # 01:04:32.1
                   f"2026-12-05T01:19:03Z build {self.VENDOR} wait=0.1s run=281.8s load5=21.82 cores=8",  # after it
                   "2026-12-05T01:11:00Z e2e scrum-3-before wait=0.1s run=60.0s load5=1.00 cores=8",  # ended before it
                   "2026-12-05T01:12:00Z check scrum-77-later wait=0.1s run=240.0s load5=1.00 cores=8",  # 75 s after
                   *more)

    def test_cause_names_the_step_that_started_the_node(self):
        self.dec4()
        self.dec4_steps()
        event = jetsam.events()[0]
        steps = jetsam.steps_at(event["at"])
        self.assertEqual([(s["stem"], s["folder"]) for s in steps],
                         [("check", self.STRIPE), ("check", self.VENDOR), ("check", "scrum-77-later")])
        for s, start in zip(steps, (utc(2026, 12, 5, 1, 6, 43, 700000), utc(2026, 12, 5, 1, 4, 32, 100000),
                                    utc(2026, 12, 5, 1, 8, 0))):
            self.assertEqual(sorted(s), ["folder", "start", "stem"])
            self.assertAlmostEqual(s["start"], start, places=4)
        # both Checks were running; the second took its slot 1.4 s before the node started, so it is named
        self.assertEqual(jetsam.cause(event, steps), f"scrum node in check {self.STRIPE}")
        # a step that began up to 5 s after the node did still started it; 5.06 s after does not
        self.dec4_steps("2026-12-05T01:12:00Z check scrum-99-past wait=0.1s run=309.8s load5=1.00 cores=8",  # +5.06 s
                        "2026-12-05T01:12:00Z check scrum-88-edge wait=0.1s run=309.9s load5=1.00 cores=8")  # +4.96 s
        self.assertEqual(jetsam.cause(event, jetsam.steps_at(event["at"])), "scrum node in check scrum-88-edge")
        # the log cuts a step's end to whole seconds: one logged in the event's own second (01:11:35.14) still held it
        self.steps("2026-12-05T01:11:35Z check scrum-4-same wait=0.1s run=290.0s load5=1.00 cores=8",
                   "2026-12-05T01:11:34Z check scrum-5-prior wait=0.1s run=290.0s load5=1.00 cores=8")
        self.assertEqual(jetsam.cause(event, jetsam.steps_at(event["at"])), "scrum node in check scrum-4-same")
        self.assertEqual([s["folder"] for s in jetsam.steps_at(event["at"])], ["scrum-4-same"])

    def test_cause_outside_any_step(self):
        self.report("2026-12-03-205659", "2026-12-03 20:56:59.72 -0800",
                    [proc("node", 167723, 647, 30.54), proc("claude.exe", 20000, 647)])
        event = jetsam.events()[0]
        self.assertTrue(event["scrum_node"])
        self.assertEqual(jetsam.steps_at(event["at"]), [])  # no heavy-steps.log at all
        self.assertEqual(jetsam.cause(event, []), "scrum node outside any heavy step")
        self.steps("2026-12-04T04:58:00Z check scrum-5-long wait=0.1s run=80.0s load5=1.00 cores=8",  # 04:56:40: +11 s
                   "2026-12-04T04:56:00Z check scrum-6-done wait=0.1s run=80.0s load5=1.00 cores=8")  # ended before
        steps = jetsam.steps_at(event["at"])
        self.assertEqual([s["folder"] for s in steps], ["scrum-5-long"])
        self.assertEqual(jetsam.cause(event, steps), "scrum node outside any heavy step")

    def test_cause_not_scrum(self):
        self.report("2026-12-05-092832", "2026-12-05 09:28:32.81 -0800", [
            proc("Spotify Helper (Renderer)", 273265, 9, 213828), proc("node", 50000, 1020), proc("claude.exe", 1, 1020)])
        self.report("lone-node", "2026-12-06 09:00:00 -0800", [proc("node", 99999, 4, 10), proc("claude.exe", 1, 5)])
        self.steps("2026-12-05T17:30:00Z check scrum-7-any wait=0.1s run=600.0s load5=1.00 cores=8",
                   "2026-12-06T17:00:30Z check scrum-8-any wait=0.1s run=600.0s load5=1.00 cores=8")
        spotify, node = jetsam.events()
        self.assertEqual(jetsam.cause(spotify, jetsam.steps_at(spotify["at"])), "Spotify Helper (Renderer) (not a scrum process)")
        self.assertEqual(jetsam.cause(node, jetsam.steps_at(node["at"])), "node (not a scrum process)")

    def test_cause_beside_a_claude_session(self):
        self.report("py", "2026-12-17 19:19:00 +0000", [
            proc("python3.13", 90000, 30), proc("claude.exe", 1, 30), proc("claude.exe", 1, 31)])
        self.report("alone", "2026-12-17 19:30:00 +0000", [proc("python3.13", 90000, 40), proc("claude.exe", 1, 41)])
        self.report("nocoal", "2026-12-17 19:40:00 +0000", [proc("python3.13", 90000, None), proc("claude.exe", 1, None)])
        py, alone, nocoal = jetsam.events()
        self.assertTrue(py["beside_claude"] and not py["scrum_node"])
        self.assertEqual(jetsam.cause(py, []), "python3.13 beside a claude session (job window or chat)")
        self.assertEqual(jetsam.cause(alone, []), "python3.13 (not a scrum process)")
        self.assertEqual(jetsam.cause(nocoal, []), "python3.13 (not a scrum process)")
        self.holder_log(f"{self.stamp(py['at'] - 5)} 1 python3 /x/tool.py")
        self.assertTrue(jetsam.line(py, []).endswith(
            " · cause: python3.13 beside a claude session (job window or chat) · cmd: python3 /x/tool.py"))

    # --- criterion 2: digest-start writes timing.md's `## Out of memory` ---
    def projects(self):
        """app (this board) and lib, both registered; one done job on app's board. Returns (app scrum, lib scrum)."""
        app, lib = self.dir / "app" / "scrum", self.dir / "lib" / "scrum"
        for root in (app, lib):
            (root / "digests").mkdir(parents=True)
            (root / "runs").mkdir()
        (self.dir / "machine" / "projects.json").write_text(json.dumps([str(app.parent), str(lib.parent)]))
        guard = mock.patch.object(board, "merge_refusal", return_value=None)  # PR-less fixture jobs may go done
        guard.start()
        self.addCleanup(guard.stop)
        return app, lib

    def done_job(self, root, title):
        job_id = board.cmd_new(root, title)
        board.cmd_set(root, job_id, ["stage=done"], internal=True)
        return job_id

    def run_log(self, root, name, end):
        path = root / "runs" / name
        path.write_text("log\n")
        os.utime(path, (end, end))

    def digest_start(self, root):
        with mock.patch("sys.stderr", new=io.StringIO()):
            out = board.cmd_digest_start(root)
        return (root / "digests" / out["id"] / "timing.md").read_text()

    def test_digest_start_writes_out_of_memory(self):
        app, lib = self.projects()
        a, b, c = (self.done_job(app, t) for t in ("oom a", "oom b", "oom c"))
        lib_job = board.cmd_new(lib, "lib job")  # on lib's board, never done here
        self.dec4()
        self.report("2026-12-05-092832", "2026-12-05 09:28:32.81 -0800", [
            proc("Spotify Helper (Renderer)", 273265, 9, 213828), proc("node", 50000, 1020), proc("claude.exe", 1, 1020)])
        self.dec4_steps()
        self.run_log(app, f"20261205-010600-start-{a}.log", utc(2026, 12, 5, 1, 20))  # spans the event
        self.run_log(app, f"20261205-010000-cloud-home-{b}.log", utc(2026, 12, 5, 1, 12))  # a two-word action
        self.run_log(app, f"20261205-005000-resume-{c}.log", utc(2026, 12, 5, 1, 0))  # ended before it
        self.run_log(app, f"20261205-011200-rework-{c}.log", utc(2026, 12, 5, 1, 30))  # began after it
        self.run_log(app, "20261205-010000-run-all-run-all.log", utc(2026, 12, 5, 1, 20))  # no such job
        self.run_log(app, "20261205-010000-start-ui-sweep.log", utc(2026, 12, 5, 1, 20))
        self.run_log(lib, f"20261205-010500-start-{lib_job}.log", utc(2026, 12, 5, 1, 30))
        self.run_log(lib, f"20261205-010900-resume-{lib_job}.log", utc(2026, 12, 5, 1, 15))  # same job again: once
        self.run_log(lib, f"20261305-010000-start-{lib_job}.log", utc(2026, 12, 5, 1, 30))  # no such month
        self.run_log(lib, f"start-{lib_job}.log", utc(2026, 12, 5, 1, 30))  # no time in the name
        text = self.digest_start(app)
        self.assertTrue(text.endswith(
            "## RAM holds\nNone\n\n## Out of memory\n"
            "- 2026-12-05T01:11+00:00 largest node 3.4 GB · node total 5.1 GB"
            f" · steps: check {self.STRIPE}, check {self.VENDOR}, check scrum-77-later"
            f" · jobs: app/{b}, app/{a}, lib/{lib_job} · cause: scrum node in check {self.STRIPE}\n"
            "- 2026-12-05T17:28+00:00 largest Spotify Helper (Renderer) 4.5 GB · node total 0.8 GB"
            " · steps: none · jobs: none · cause: Spotify Helper (Renderer) (not a scrum process)\n"), text)
        empty = self.dir / "no-reports"
        empty.mkdir()
        self.done_job(app, "oom d")
        with mock.patch.dict(os.environ, {"SCRUM_JETSAM_DIR": str(empty)}):
            self.assertTrue(self.digest_start(app).endswith("## RAM holds\nNone\n\n## Out of memory\nNone\n"))

    def test_digest_start_skips_events_already_digested(self):
        app, lib = self.projects()
        self.done_job(app, "oom a")
        self.dec4()  # 2026-12-05T01:11Z
        self.report("2026-12-05-092832", "2026-12-05 09:28:32.81 -0800", [proc("Spotify", 273265, 9)])  # 17:28Z
        for root, name, at in ((app, "001", utc(2026, 12, 5, 1, 0)), (lib, "004", utc(2026, 12, 5, 12, 0))):
            (root / "digests" / name).mkdir()
            (root / "digests" / name / "jobs.txt").write_text("")
            os.utime(root / "digests" / name / "jobs.txt", (at, at))
        text = self.digest_start(app)  # digest 002: lib's digest 004 already covered the 01:11 event
        self.assertTrue(text.endswith(
            "## Out of memory\n- 2026-12-05T17:28+00:00 largest Spotify 4.5 GB · node total 0.0 GB"
            " · steps: none · jobs: none · cause: Spotify (not a scrum process)\n"), text)

    # --- criterion 7: jetsam.py --check ---
    def git_repo(self, name, days_ago):
        """A git repo holding a copy of jetsam.py, added by one commit `days_ago` days before now."""
        repo = self.dir / name
        repo.mkdir()
        shutil.copy(SKILL / "jetsam.py", repo / "jetsam.py")
        at = f"{int(time.time() - days_ago * 86400)} +0000"
        env = {**self.git_env(), "GIT_AUTHOR_DATE": at, "GIT_COMMITTER_DATE": at}
        for args in (["init", "-q"], ["add", "jetsam.py"],
                     ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
                      "commit", "-qm", "add jetsam.py"]):
            subprocess.run(["git", "-C", str(repo), *args], env=env, check=True, capture_output=True, timeout=30)
        return repo / "jetsam.py"

    def git_env(self):
        """This test's SCRUM_* env, with a temp HOME and no system git config: never this Mac's."""
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        (self.dir / "home").mkdir(exist_ok=True)
        return {**env, "HOME": str(self.dir / "home"), "GIT_CONFIG_NOSYSTEM": "1"}

    def check(self, script, **env):
        """`python3 <script> --check`: (exit code, stdout), asserting it wrote no file under the test folder."""
        files = lambda: sorted((str(p), p.stat().st_mtime_ns, p.stat().st_size) for p in self.dir.rglob("*") if p.is_file())
        before = files()
        r = subprocess.run([sys.executable, str(script), "--check"], env={**self.git_env(), **env}, capture_output=True,
                           text=True, timeout=60)
        self.assertEqual(files(), before, "--check writes nothing")
        return r.returncode, r.stdout

    def at(self, days_ago, name, procs):
        """A report dated `days_ago` days before now (UTC); returns its minute as timing.md writes it."""
        when = datetime.fromtimestamp(time.time() - days_ago * 86400, timezone.utc)
        self.report(name, when.strftime("%Y-%m-%d %H:%M:%S.%f")[:-4] + " +0000", procs)
        return when.isoformat(timespec="minutes")

    def test_event_carries_the_largest_pid(self):
        path = self.report("p", "2026-12-04 17:11:35.14 -0800", [
            {**proc("node", 208353, 1020, 290), "pid": 4242}, proc("claude.exe", 30000, 1020)])
        self.assertEqual(jetsam.read_event(path)["pid"], 4242)

    # --- job 2362: the command of the killed process, from serve.py's memory-holders.log ---
    OUTSIDE = "scrum node outside any heavy step"

    def holder_event(self, **kw):
        return {"at": 1_000_000.0, "pid": 42, "name": "node", "gb": 2.7, "node_gb": 2.7, "started": 999_000.0,
                "scrum_node": True, **kw}

    def holder_log(self, *lines):
        jetsam.holder_log().write_text("".join(f"{l}\n" for l in lines))

    def stamp(self, epoch):
        return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def test_line_names_command_outside_heavy_step(self):
        self.holder_log(f"{self.stamp(999_000)} 42 node /old.js", f"{self.stamp(999_900)} 42 node /x/foo.js --a",
                        f"{self.stamp(999_950)} 7 node /other.js", f"{self.stamp(1_000_100)} 42 node /after.js")
        self.assertTrue(jetsam.line(self.holder_event(), []).endswith(
            " · cause: scrum node outside any heavy step · cmd: node /x/foo.js --a"))
        got = jetsam.line(self.holder_event(scrum_node=False, name="Slack", pid=7), [])
        self.assertTrue(got.endswith(" · cause: Slack (not a scrum process) · cmd: node /other.js"), got)

    def test_line_without_logged_command_unchanged(self):
        want = jetsam.line(self.holder_event(), [])
        self.assertTrue(want.endswith("cause: " + self.OUTSIDE), want)  # no log file
        self.holder_log("garbage", f"{self.stamp(999_900)} 42", "notatime 42 node x", f"{self.stamp(999_900)} 9 node y",
                        f"{self.stamp(1_000_100)} 42 node later")
        self.assertEqual(jetsam.line(self.holder_event(), []), want)
        self.assertEqual(jetsam.line(self.holder_event(pid=None), []), want)
        self.assertIsNone(jetsam.holder_command(42, 1_000_000.0))

    def test_line_no_command_inside_heavy_step(self):
        self.holder_log(f"{self.stamp(999_900)} 42 node /x/foo.js")
        steps = [{"stem": "check", "folder": "f", "start": 999_000.0}]
        got = jetsam.line(self.holder_event(), steps)
        self.assertTrue(got.endswith("cause: scrum node in check f"), got)

    def test_command_cut(self):
        self.holder_log(f"{self.stamp(999_900)} 42 " + "a" * 300)
        got = jetsam.line(self.holder_event(), [])
        self.assertTrue(got.endswith(" · cmd: " + "a" * 200), got)

    def test_check_exit_codes(self):
        scrum = [proc("claude.exe", 30000, 1020), proc("node", 208353, 1020, 290), proc("node", 100000, 7, 9)]
        old = self.git_repo("old", 7)  # added 7 days ago
        self.at(8, "before-start", scrum)  # before jetsam.py was added: never counts
        self.at(1, "spotify", [proc("Spotify", 273265, 9), proc("claude.exe", 1, 9)])
        self.assertEqual(self.check(old), (0, "jetsam: no scrum node out of memory in 7.0 days since jetsam.py was added\n"))
        new = self.git_repo("new", 1)  # added 1 day ago: under 6 days, so not yet
        self.assertEqual(self.check(new)[0], 75)
        minute = self.at(0.5, "scrum", scrum)
        line = (f"- {minute} largest node 3.4 GB · node total 5.1 GB · steps: none"
                " · cause: scrum node outside any heavy step\n")
        self.assertEqual(self.check(old), (1, line))
        self.assertEqual(self.check(new), (1, line), "a scrum node fails the check before 6 days too")
        (self.steps_log).write_text(f"{(datetime.now(timezone.utc) + timedelta(days=1)):%Y-%m-%dT%H:%M:%SZ}"
                                    " check scrum-9-big wait=0.1s run=172800.0s load5=1.00 cores=8\n")
        self.assertEqual(self.check(old), (1, line.replace("steps: none", "steps: check scrum-9-big")
                                           .replace("outside any heavy step", "in check scrum-9-big")))
        plain = self.dir / "plain"  # not a git repo: no start time
        plain.mkdir()
        shutil.copy(SKILL / "jetsam.py", plain / "jetsam.py")
        self.assertEqual(self.check(plain / "jetsam.py")[0], 75)
        uncommitted = old.with_name("copy.py")  # in the repo, never committed
        shutil.copy(old, uncommitted)
        self.assertEqual(self.check(uncommitted)[0], 75)
        uncommitted.unlink()
        self.assertEqual(self.check(old, SCRUM_JETSAM_DIR=str(self.dir / "no-such-folder"))[0], 75)
        self.assertEqual(self.check(old, SCRUM_JETSAM_DIR=str(old))[0], 75)  # a file, not a folder
        r = subprocess.run([sys.executable, str(old)], env=self.git_env(), capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (2, "", "usage: jetsam.py --check\n"))


if __name__ == "__main__":
    unittest.main()
